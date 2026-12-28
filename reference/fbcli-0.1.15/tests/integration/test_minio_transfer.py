"""Integration tests for MinIO transfer, verification, and version identity."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Generator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from minio import Minio
from minio.versioningconfig import ENABLED, VersioningConfig
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.migration import migrate_server
from fbcli.adapters.database.server.models import (
    AppMetadata,
    Attachment,
    AttachmentVersion,
    CrawlAttempt,
    CrawlRun,
    CrawlTarget,
    Group,
    Post,
    ServerBase,
    StorageLocation,
)
from fbcli.adapters.database.server.repositories import FileCatalog
from fbcli.adapters.runtime.io import BoundedIO
from fbcli.adapters.storage.integrity import build_object_key
from fbcli.adapters.storage.minio import MinioObjectStore
from fbcli.adapters.storage.staging import LocalStagingManager
from fbcli.application.ports import RuntimePort
from fbcli.application.transfers import TransferService
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile, TransferPolicy, Version
from tests.integration.conftest import DOCKER_AVAILABLE


class DummyRuntime(RuntimePort):
    """Minimal runtime port implementation for testing transfers."""

    @asynccontextmanager
    async def lock(self, kind: str, key: str):
        yield

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


class TransferTestContext:
    """Fixture context providing database, catalog, and IDs."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.session_factory = sessionmaker(bind=engine)
        self.group_id = uuid4()
        self.target_id = uuid4()
        self.run_id = uuid4()
        self.attempt_id = uuid4()
        self.storage_location_id = uuid4()
        self.bucket = "fbcli-test"

    def seed(self, bucket: str) -> None:
        self.bucket = bucket
        now = datetime.now(UTC)
        with self.session_factory() as session:
            session.add(AppMetadata(database_id=uuid4(), created_at=now))
            session.flush()
            session.add(
                Group(
                    id=self.group_id,
                    external_group_id=f"grp_{self.group_id.hex[:8]}",
                    name="Test Group",
                    canonical_url="https://facebook.com/groups/test",
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            session.flush()
            session.add(
                CrawlTarget(
                    id=self.target_id,
                    group_id=self.group_id,
                    enabled=True,
                    priority=100,
                    checkpoint={},
                )
            )
            session.flush()
            session.add(
                CrawlRun(
                    id=self.run_id,
                    installation_id="test_install",
                    command="crawl",
                    effective_config={},
                    runtime_status="RUNNING",
                    started_at=now,
                    summary={},
                )
            )
            session.flush()
            session.add(
                CrawlAttempt(
                    id=self.attempt_id,
                    run_id=self.run_id,
                    target_id=self.target_id,
                    attempt_number=1,
                    profile_reference="prof_1",
                    work_kind="DISCOVERY",
                    runtime_status="RUNNING",
                    started_at=now,
                    metrics={},
                )
            )
            session.flush()
            session.add(
                StorageLocation(
                    id=self.storage_location_id,
                    logical_name="test_minio",
                    bucket=bucket,
                    object_prefix="attachments/",
                    endpoint_identity="127.0.0.1:9000",
                )
            )
            session.flush()
            session.commit()

    def create_attachment_version(
        self,
        source_key: str = "att_1",
        expected_sha256: str | None = None,
        expected_size: int | None = None,
        status: str = "PENDING",
    ) -> tuple[UUID, UUID]:
        now = datetime.now(UTC)
        att_id = uuid4()
        ver_id = uuid4()
        post_id = uuid4()
        with self.session_factory() as session:
            post = Post(
                id=post_id,
                group_id=self.group_id,
                external_post_id=f"p_{post_id.hex[:8]}",
                permalink="https://facebook.com/posts/1",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(post)
            session.flush()
            att = Attachment(
                id=att_id,
                post_id=post_id,
                source_identity_key=source_key,
                identity_confidence="EXACT",
                kind="photo",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(att)
            session.flush()
            ver = AttachmentVersion(
                id=ver_id,
                attachment_id=att_id,
                variant_key="original",
                revision_key="rev_1",
                source_url="https://example.com/file.jpg",
                source_page_url="https://facebook.com/posts/1",
                transfer_status=status,
                expected_sha256=expected_sha256,
                expected_byte_size=expected_size,
                storage_location_id=self.storage_location_id,
                retry_count=0,
                observed_at=now,
                updated_at=now,
            )
            session.add(ver)
            session.commit()
        return att_id, ver_id


@pytest.fixture(params=["sqlite", "postgres"])
def transfer_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[TransferTestContext, None, None]:
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-transfer-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = TransferTestContext(engine)
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"transfer_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = TransferTestContext(engine)
        yield ctx
        engine.dispose()


class DummyDownloader:
    """Mock downloader for tests where local file is already staged."""

    async def download(
        self, version: Version, destination: Path, policy: TransferPolicy
    ) -> StagedFile:
        raise NotImplementedError("Not required for pre-staged tests")

    async def reacquire(self, version: Version) -> str:
        return version.source_url or "https://example.com/reacquired.jpg"


@pytest.mark.asyncio
async def test_upload_staged_file_and_verify_key(
    transfer_context: TransferTestContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    transfer_context.seed(bucket_name)

    content = b"Test MinIO content payload for normalized key verification."
    content_hash = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "payload.jpg"
    file_path.write_bytes(content)

    staged = StagedFile(
        path=file_path,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="image/jpeg",
    )

    _, ver_id = transfer_context.create_attachment_version(source_key="img_normal_key")

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=transfer_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    expected_key = build_object_key("attachments/", content_hash)
    assert expected_key == f"attachments/sha256/{content_hash[:2]}/{content_hash}"

    await store.upload(staged, expected_key)

    verified = await store.verify(expected_key, content_hash, len(content))
    assert verified is not None
    assert verified.storage_id == transfer_context.storage_location_id
    assert verified.object_key == expected_key
    assert verified.sha256 == content_hash
    assert verified.byte_size == len(content)

    catalog = FileCatalog(transfer_context.session_factory)
    file_id = await catalog.finish(ver_id, verified)
    assert isinstance(file_id, UUID)

    updated_ver = await catalog.get(ver_id)
    assert updated_ver.transfer_status == "READY"
    assert updated_ver.file_id == file_id
    await bounded_io.close()


@pytest.mark.asyncio
async def test_preexisting_object_verify_and_reuse(
    transfer_context: TransferTestContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    transfer_context.seed(bucket_name)

    content = b"Preexisting MinIO object bytes to verify without re-upload."
    content_hash = hashlib.sha256(content).hexdigest()
    expected_key = build_object_key("attachments/", content_hash)

    # Put object directly into MinIO
    client.put_object(
        bucket_name=bucket_name,
        object_name=expected_key,
        data=io.BytesIO(content),
        length=len(content),
        content_type="image/jpeg",
    )

    _, ver_id = transfer_context.create_attachment_version(
        source_key="img_preexisting",
        expected_sha256=content_hash,
        expected_size=len(content),
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=transfer_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    verified = await store.verify(expected_key, content_hash, len(content))
    assert verified is not None
    assert verified.sha256 == content_hash

    # Verify that transfer_one completes to READY reusing preexisting object
    local_db_path = tmp_path / "staging_local.sqlite"
    local_engine = create_engine(f"sqlite:///{local_db_path}")
    from fbcli.adapters.database.local.models import Base as LocalBase

    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )

    catalog = FileCatalog(transfer_context.session_factory)
    runtime = DummyRuntime()
    service = TransferService(
        catalog=catalog,
        store=store,
        staging=staging_mgr,
        downloader=DummyDownloader(),
        runtime=runtime,
        storage_location_id=transfer_context.storage_location_id,
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status == "READY"
    assert result.file_id is not None

    ver = await catalog.get(ver_id)
    assert ver.transfer_status == "READY"
    await bounded_io.close()


@pytest.mark.asyncio
async def test_presigned_download_url(
    transfer_context: TransferTestContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    transfer_context.seed(bucket_name)

    content = b"Payload for presigned download URL test."
    content_hash = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "url_test.jpg"
    file_path.write_bytes(content)

    staged = StagedFile(
        path=file_path,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="image/jpeg",
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=transfer_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    object_key = build_object_key("attachments/", content_hash)
    await store.upload(staged, object_key)
    verified = await store.verify(object_key, content_hash, len(content))
    assert verified is not None

    url = await store.download_url(verified, expires_seconds=600)
    assert "http" in url

    # Fetch URL
    async with httpx.AsyncClient() as http_client:
        resp = await http_client.get(url)
        downloaded = resp.content
    assert downloaded == content
    await bounded_io.close()


@pytest.mark.asyncio
async def test_bucket_versioning_identity_preservation(
    transfer_context: TransferTestContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    # Enable versioning on bucket
    client.set_bucket_versioning(bucket_name, VersioningConfig(ENABLED))
    transfer_context.seed(bucket_name)

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=transfer_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    # Upload version 1
    content_v1 = b"Original version 1 content."
    hash_v1 = hashlib.sha256(content_v1).hexdigest()
    file_v1 = tmp_path / "v1.bin"
    file_v1.write_bytes(content_v1)
    staged_v1 = StagedFile(
        path=file_v1,
        sha256=hash_v1,
        byte_size=len(content_v1),
        mime_type="application/octet-stream",
    )

    object_key = "attachments/versioned/file.bin"
    await store.upload(staged_v1, object_key)

    verified_v1 = await store.verify(object_key, hash_v1, len(content_v1))
    assert verified_v1 is not None
    assert verified_v1.version_id is not None
    v1_version_id = verified_v1.version_id

    # Upload version 2 at SAME key
    content_v2 = b"Overwritten version 2 content with different bytes."
    hash_v2 = hashlib.sha256(content_v2).hexdigest()
    file_v2 = tmp_path / "v2.bin"
    file_v2.write_bytes(content_v2)
    staged_v2 = StagedFile(
        path=file_v2,
        sha256=hash_v2,
        byte_size=len(content_v2),
        mime_type="application/octet-stream",
    )

    await store.upload(staged_v2, object_key)

    verified_v2 = await store.verify(object_key, hash_v2, len(content_v2))
    assert verified_v2 is not None
    assert verified_v2.version_id is not None
    assert verified_v2.version_id != v1_version_id

    # Verify that targeting original version_id still verifies original content
    verified_orig = await store.verify(
        object_key, hash_v1, len(content_v1), version_id=v1_version_id
    )
    assert verified_orig is not None
    assert verified_orig.version_id == v1_version_id
    assert verified_orig.sha256 == hash_v1

    # Verify that presigned download URL for v1 yields v1 content, not v2
    url_v1 = await store.download_url(verified_v1)
    async with httpx.AsyncClient() as http_client:
        resp = await http_client.get(url_v1)
        downloaded = resp.content
    assert downloaded == content_v1

    await bounded_io.close()


@pytest.mark.asyncio
async def test_no_overwrite_on_hash_mismatch(
    transfer_context: TransferTestContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    transfer_context.seed(bucket_name)

    existing_bytes = b"Existing corrupted data sitting at object key."
    object_key = "attachments/sha256/aa/test_key"
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(existing_bytes),
        length=len(existing_bytes),
        content_type="application/octet-stream",
    )

    new_bytes = b"New bytes that should not overwrite mismatched existing key."
    new_hash = hashlib.sha256(new_bytes).hexdigest()
    file_path = tmp_path / "new.bin"
    file_path.write_bytes(new_bytes)
    staged = StagedFile(
        path=file_path,
        sha256=new_hash,
        byte_size=len(new_bytes),
        mime_type="application/octet-stream",
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=transfer_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    # verify returns None when checksum does not match
    verified = await store.verify(object_key, new_hash, len(new_bytes))
    assert verified is None

    # upload must raise CommandError and refuse overwrite
    with pytest.raises(CommandError) as exc_info:
        await store.upload(staged, object_key)
    assert exc_info.value.code in ("OBJECT_CORRUPTED", "HASH_MISMATCH", "OBJECT_EXISTS_MISMATCH")

    # Ensure existing bytes were not overwritten or deleted
    resp = client.get_object(bucket_name, object_key)
    try:
        assert resp.read() == existing_bytes
    finally:
        resp.close()
        resp.release_conn()

    await bounded_io.close()
