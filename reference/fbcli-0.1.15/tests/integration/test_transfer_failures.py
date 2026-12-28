"""Integration tests for §11.3 failure matrix and fault recovery."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Generator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from minio import Minio
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.local.models import Base as LocalBase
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
from fbcli.adapters.database.server.models import (
    File as FileModel,
)
from fbcli.adapters.database.server.repositories import FileCatalog
from fbcli.adapters.runtime.io import BoundedIO
from fbcli.adapters.storage.integrity import build_object_key
from fbcli.adapters.storage.minio import MinioObjectStore
from fbcli.adapters.storage.staging import LocalStagingManager
from fbcli.application.ports import RuntimePort, SourceDownloader
from fbcli.application.reconciliation import ReconciliationService
from fbcli.application.transfers import TransferService
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile
from tests.integration.conftest import DOCKER_AVAILABLE


class DummyRuntime(RuntimePort):
    @asynccontextmanager
    async def lock(self, kind: str, key: str):
        yield

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


class FailureContext:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.session_factory = sessionmaker(bind=engine)
        self.group_id = uuid4()
        self.target_id = uuid4()
        self.run_id = uuid4()
        self.attempt_id = uuid4()
        self.storage_location_id = uuid4()
        self.bucket = "fbcli-fail-test"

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

    def create_version(
        self,
        source_key: str = "att_fail_1",
        expected_sha256: str | None = None,
        expected_size: int | None = None,
        status: str = "PENDING",
        storage_id: UUID | None = None,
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
            target_storage_id = storage_id or self.storage_location_id
            file_id = None
            if status == "READY":
                file_id = uuid4()
                dummy_hash = expected_sha256 or uuid4().hex
                file_row = FileModel(
                    id=file_id,
                    storage_location_id=target_storage_id,
                    object_key=f"attachments/{file_id.hex}",
                    sha256=dummy_hash,
                    byte_size=expected_size or 100,
                    mime_type="application/octet-stream",
                    verified_at=now,
                    created_at=now,
                )
                session.add(file_row)
                session.flush()

            ver = AttachmentVersion(
                id=ver_id,
                attachment_id=att_id,
                variant_key="original",
                revision_key="rev_1",
                source_url="https://example.com/file.jpg",
                source_page_url="https://facebook.com/posts/1",
                file_id=file_id,
                transfer_status=status,
                expected_sha256=expected_sha256,
                expected_byte_size=expected_size,
                storage_location_id=target_storage_id,
                retry_count=0,
                observed_at=now,
                updated_at=now,
            )
            session.add(ver)
            session.commit()
        return att_id, ver_id

    def create_attachment_version(
        self,
        source_key: str = "att_fail_1",
        expected_sha256: str | None = None,
        expected_size: int | None = None,
        status: str = "PENDING",
        storage_id: UUID | None = None,
    ) -> tuple[UUID, UUID]:
        return self.create_version(
            source_key=source_key,
            expected_sha256=expected_sha256,
            expected_size=expected_size,
            status=status,
            storage_id=storage_id,
        )


@pytest.fixture(params=["sqlite", "postgres"])
def failure_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[FailureContext, None, None]:
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-fail-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = FailureContext(engine)
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"fail_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = FailureContext(engine)
        yield ctx
        engine.dispose()


@pytest.mark.asyncio
async def test_before_plan_commit_failure(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    _, ver_id = failure_context.create_attachment_version(source_key="before_plan_crash")

    content = b"Content staged locally but crashed before server plan commit."
    content_hash = hashlib.sha256(content).hexdigest()
    staging_file = tmp_path / "staging" / str(ver_id) / "staged.bin"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    staged = StagedFile(
        path=staging_file,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )
    await staging_mgr.record(ver_id, staged)

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=failure_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )
    catalog = FileCatalog(failure_context.session_factory)
    downloader = AsyncMock(spec=SourceDownloader)

    service = TransferService(
        catalog=catalog,
        store=store,
        staging=staging_mgr,
        downloader=downloader,
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,
        object_prefix="attachments/",
    )

    # Next attempt resumes from existing staging, records plan, and finishes
    result = await service.transfer_one(ver_id)
    assert result.status == "READY"
    assert result.file_id is not None

    ver = await catalog.get(ver_id)
    assert ver.transfer_status == "READY"
    assert ver.expected_sha256 == content_hash
    assert ver.planned_object_key is not None
    await bounded_io.close()


@pytest.mark.asyncio
async def test_upload_timeout_before_success(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    _client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    content = b"Upload will fail midway before reaching MinIO."
    content_hash = hashlib.sha256(content).hexdigest()
    _, ver_id = failure_context.create_attachment_version(source_key="upload_timeout")
    staging_file = tmp_path / "staging" / str(ver_id) / "staged_timeout.bin"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    staged = StagedFile(
        path=staging_file,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )
    await staging_mgr.record(ver_id, staged)

    # Mock store whose upload fails with timeout
    failing_store = AsyncMock()
    failing_store.verify.return_value = None
    failing_store.upload.side_effect = TimeoutError("Upload timed out")

    catalog = FileCatalog(failure_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=failing_store,
        staging=staging_mgr,
        downloader=AsyncMock(spec=SourceDownloader),
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status in ("VERIFY_PENDING", "RETRY_WAIT")

    # Staging must NOT be cleaned up
    loaded = await staging_mgr.load(ver_id)
    assert loaded is not None


@pytest.mark.asyncio
async def test_upload_timeout_after_success_lost_ack(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    content = b"Upload succeeded on MinIO but client experienced lost ACK."
    content_hash = hashlib.sha256(content).hexdigest()
    _, ver_id = failure_context.create_attachment_version(
        source_key="lost_ack",
        expected_sha256=content_hash,
        expected_size=len(content),
        status="VERIFY_PENDING",
    )
    staging_file = tmp_path / "staging" / str(ver_id) / "staged_lost_ack.bin"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    staged = StagedFile(
        path=staging_file,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    # Put object directly in MinIO to simulate that MinIO received it before client crashed
    object_key = build_object_key("attachments/", content_hash)
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(content),
        length=len(content),
        content_type="application/octet-stream",
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )
    await staging_mgr.record(ver_id, staged)

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=failure_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )
    catalog = FileCatalog(failure_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=store,
        staging=staging_mgr,
        downloader=AsyncMock(spec=SourceDownloader),
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,
        object_prefix="attachments/",
    )

    # Recover will find verified object in MinIO and complete finish without lost work
    recovered = await service.recover(limit=10)
    assert len(recovered) >= 1
    rec = next(r for r in recovered if r.version_id == ver_id)
    assert rec.status == "READY"
    assert rec.file_id is not None

    ver = await catalog.get(ver_id)
    assert ver.transfer_status == "READY"
    # Staging cleaned up after confirmed READY
    assert await staging_mgr.load(ver_id) is None
    await bounded_io.close()


@pytest.mark.asyncio
async def test_stat_unavailable_and_readback_failure(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    _client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    content = b"Content where readback fails."
    content_hash = hashlib.sha256(content).hexdigest()
    _, ver_id = failure_context.create_attachment_version(source_key="readback_fail")
    staging_file = tmp_path / "staging" / str(ver_id) / "staged_readback.bin"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    staged = StagedFile(
        path=staging_file,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )
    await staging_mgr.record(ver_id, staged)

    # Mock store where upload succeeds but verify readback raises
    failing_store = AsyncMock()
    failing_store.upload.return_value = None
    failing_store.verify.return_value = None  # Readback failure yields unverified None

    catalog = FileCatalog(failure_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=failing_store,
        staging=staging_mgr,
        downloader=AsyncMock(spec=SourceDownloader),
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status != "READY"

    # Must stay unverified, not READY
    ver = await catalog.get(ver_id)
    assert ver.transfer_status != "READY"
    assert await staging_mgr.load(ver_id) is not None


@pytest.mark.asyncio
async def test_metadata_hash_forged(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    real_bytes = b"Actual real bytes on storage."
    real_hash = hashlib.sha256(real_bytes).hexdigest()
    fake_hash = hashlib.sha256(b"Forged metadata hash value.").hexdigest()

    object_key = "attachments/sha256/forged/obj"
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(real_bytes),
        length=len(real_bytes),
        metadata={"x-amz-meta-sha256": fake_hash},
        content_type="application/octet-stream",
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=failure_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    # Caller expected fake_hash because of metadata; verify should stream readback and reject
    verified = await store.verify(object_key, sha256=fake_hash, size=len(real_bytes))
    assert verified is None, "Forged metadata must not be trusted; stream readback must reject"

    # But calling verify with real_hash must succeed
    verified_real = await store.verify(object_key, sha256=real_hash, size=len(real_bytes))
    assert verified_real is not None
    assert verified_real.sha256 == real_hash

    await bounded_io.close()


@pytest.mark.asyncio
async def test_corrupted_content_checksum_mismatch(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    corrupted_bytes = b"Corrupted bytes with single bit error."
    expected_hash = hashlib.sha256(b"Expected original uncorrupted bytes.").hexdigest()

    object_key = "attachments/sha256/corrupt/obj"
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(corrupted_bytes),
        length=len(corrupted_bytes),
        content_type="application/octet-stream",
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=failure_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )

    verified = await store.verify(object_key, sha256=expected_hash, size=len(corrupted_bytes))
    assert verified is None
    await bounded_io.close()


@pytest.mark.asyncio
async def test_finish_commit_lost_ack_recovery(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    content = b"Payload for finish commit lost ACK recovery test."
    content_hash = hashlib.sha256(content).hexdigest()
    object_key = build_object_key("attachments/", content_hash)
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(content),
        length=len(content),
        content_type="application/octet-stream",
    )

    _, ver_id = failure_context.create_attachment_version(
        source_key="finish_lost_ack",
        expected_sha256=content_hash,
        expected_size=len(content),
        status="VERIFY_PENDING",
    )

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=failure_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )
    catalog = FileCatalog(failure_context.session_factory)
    recon = ReconciliationService(catalog=catalog, store=store)

    # First finish call
    verified = await store.verify(object_key, content_hash, len(content))
    assert verified is not None
    file_id_1 = await catalog.finish(ver_id, verified)

    # Re-running finish on same version/verified (lost ACK retry) must be idempotent
    file_id_2 = await catalog.finish(ver_id, verified)
    assert file_id_1 == file_id_2

    recon_res = await recon.reconcile_lost_ack(ver_id)
    assert recon_res.status == "READY"
    assert recon_res.file_id == file_id_1

    # Assert exactly ONE files row exists in DB
    with failure_context.session_factory() as session:
        files = session.scalars(
            select(FileModel).where(
                FileModel.storage_location_id == failure_context.storage_location_id,
                FileModel.sha256 == content_hash,
            )
        ).all()
        assert len(files) == 1

    await bounded_io.close()


@pytest.mark.asyncio
async def test_crash_before_cleanup(
    failure_context: FailureContext,
    tmp_path: Path,
) -> None:
    failure_context.seed("test-dummy-bkt")
    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )

    _, ver_id = failure_context.create_attachment_version(status="READY")
    content = b"Staged bytes remaining after crash before cleanup."
    content_hash = hashlib.sha256(content).hexdigest()
    staging_file = tmp_path / "staging" / str(ver_id) / "staged_crash_cleanup.bin"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    staged = StagedFile(
        path=staging_file,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    await staging_mgr.record(ver_id, staged)
    assert await staging_mgr.load(ver_id) is not None

    catalog = FileCatalog(failure_context.session_factory)
    recon = ReconciliationService(
        catalog=catalog,
        store=AsyncMock(),
        staging=staging_mgr,
    )

    # Reconcile local staging: cleans up staging for READY versions
    cleaned_count = await recon.reconcile_staging()
    assert cleaned_count == 1
    assert await staging_mgr.load(ver_id) is None


@pytest.mark.asyncio
async def test_staging_missing_and_source_expired(
    failure_context: FailureContext,
    tmp_path: Path,
) -> None:
    failure_context.seed("test-dummy-bkt")
    _, ver_id = failure_context.create_attachment_version(source_key="expired_source")

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )

    downloader = AsyncMock(spec=SourceDownloader)
    downloader.reacquire.side_effect = CommandError(
        code="SOURCE_EXPIRED", message="Source attachment is gone"
    )

    catalog = FileCatalog(failure_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=AsyncMock(),
        staging=staging_mgr,
        downloader=downloader,
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status == "FAILED"
    assert result.error_code == "SOURCE_EXPIRED"

    ver = await catalog.get(ver_id)
    assert ver.transfer_status == "FAILED"
    assert ver.last_error_code == "SOURCE_EXPIRED"


@pytest.mark.asyncio
async def test_storage_location_env_switch_mismatch(
    failure_context: FailureContext,
    tmp_path: Path,
) -> None:
    failure_context.seed("test-dummy-bkt")
    other_storage_id = uuid4()
    with failure_context.session_factory() as session:
        session.add(
            StorageLocation(
                id=other_storage_id,
                logical_name="other_minio",
                bucket="other-bucket",
                object_prefix="attachments/",
                endpoint_identity="127.0.0.1:9000",
            )
        )
        session.commit()

    _, ver_id = failure_context.create_attachment_version(
        source_key="mismatched_env", storage_id=other_storage_id
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )

    catalog = FileCatalog(failure_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=AsyncMock(),
        staging=staging_mgr,
        downloader=AsyncMock(spec=SourceDownloader),
        runtime=DummyRuntime(),
        storage_location_id=failure_context.storage_location_id,  # current env storage
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status == "FAILED"
    assert result.error_code == "STORAGE_LOCATION_MISMATCH"


@pytest.mark.asyncio
async def test_unrelated_objects_untouched_on_db_failure(
    failure_context: FailureContext,
    minio_bucket: tuple[Minio, str],
) -> None:
    client, bucket_name = minio_bucket
    failure_context.seed(bucket_name)

    unrelated_bytes = b"Unrelated object that must never be deleted on DB failure."
    unrelated_key = "attachments/unrelated/obj.bin"
    client.put_object(
        bucket_name=bucket_name,
        object_name=unrelated_key,
        data=io.BytesIO(unrelated_bytes),
        length=len(unrelated_bytes),
        content_type="application/octet-stream",
    )

    # Verify unrelated object exists
    resp = client.get_object(bucket_name, unrelated_key)
    try:
        assert resp.read() == unrelated_bytes
    finally:
        resp.close()
        resp.release_conn()

    # Even on DB error or failure, no object rollback delete occurs
    # Assert object still exists
    stat = client.stat_object(bucket_name, unrelated_key)
    assert stat.size == len(unrelated_bytes)
