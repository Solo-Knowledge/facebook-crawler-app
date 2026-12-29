"""Integration tests for attachment revisions, deduplication, and SOURCE_CHANGED."""

from __future__ import annotations

import hashlib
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
from fbcli.adapters.storage.minio import MinioObjectStore
from fbcli.adapters.storage.staging import LocalStagingManager
from fbcli.application.ports import RuntimePort, SourceDownloader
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


class RevisionContext:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.session_factory = sessionmaker(bind=engine)
        self.group_id = uuid4()
        self.target_id = uuid4()
        self.run_id = uuid4()
        self.attempt_id = uuid4()
        self.storage_location_id = uuid4()
        self.bucket = "fbcli-rev-test"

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
        source_key: str = "att_rev_1",
        revision_key: str = "rev_1",
        expected_sha256: str | None = None,
        expected_size: int | None = None,
        status: str = "PENDING",
        file_id: UUID | None = None,
    ) -> tuple[UUID, UUID]:
        now = datetime.now(UTC)
        att_id = uuid4()
        ver_id = uuid4()
        post_id = uuid4()
        resolved_file_id = file_id
        if status == "READY" and resolved_file_id is None:
            resolved_file_id = uuid4()
        with self.session_factory() as session:
            if resolved_file_id is not None and status == "READY":
                file_row = session.scalars(
                    select(FileModel).where(FileModel.id == resolved_file_id)
                ).first()
                if file_row is None:
                    session.add(
                        FileModel(
                            id=resolved_file_id,
                            storage_location_id=self.storage_location_id,
                            object_key=f"attachments/{resolved_file_id.hex}.bin",
                            sha256=expected_sha256 or hashlib.sha256(b"dummy").hexdigest(),
                            byte_size=expected_size or 5,
                            mime_type="application/octet-stream",
                            verified_at=now,
                            created_at=now,
                        )
                    )
                    session.flush()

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
                revision_key=revision_key,
                source_url="https://example.com/file.jpg",
                source_page_url="https://facebook.com/posts/1",
                transfer_status=status,
                file_id=resolved_file_id if status == "READY" else None,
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
def revision_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[RevisionContext, None, None]:
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-rev-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = RevisionContext(engine)
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"rev_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = RevisionContext(engine)
        yield ctx
        engine.dispose()


@pytest.mark.asyncio
async def test_same_bytes_concurrent_or_duplicate_versions(
    revision_context: RevisionContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    revision_context.seed(bucket_name)

    content = b"Identical byte payload across two separate attachment versions."
    content_hash = hashlib.sha256(content).hexdigest()

    _, ver_1 = revision_context.create_attachment_version(source_key="dup_att_1")
    _, ver_2 = revision_context.create_attachment_version(source_key="dup_att_2")

    file_1 = tmp_path / "staging" / str(ver_1) / "copy1.bin"
    file_1.parent.mkdir(parents=True, exist_ok=True)
    file_1.write_bytes(content)
    staged_1 = StagedFile(
        path=file_1,
        sha256=content_hash,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    file_2 = tmp_path / "staging" / str(ver_2) / "copy2.bin"
    file_2.parent.mkdir(parents=True, exist_ok=True)
    file_2.write_bytes(content)
    staged_2 = StagedFile(
        path=file_2,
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
    await staging_mgr.record(ver_1, staged_1)
    await staging_mgr.record(ver_2, staged_2)

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=revision_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )
    catalog = FileCatalog(revision_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=store,
        staging=staging_mgr,
        downloader=AsyncMock(spec=SourceDownloader),
        runtime=DummyRuntime(),
        storage_location_id=revision_context.storage_location_id,
        object_prefix="attachments/",
    )

    # Transfer first version
    res_1 = await service.transfer_one(ver_1)
    assert res_1.status == "READY"
    assert res_1.file_id is not None

    # Transfer second version (identical bytes)
    res_2 = await service.transfer_one(ver_2)
    assert res_2.status == "READY"
    assert res_2.file_id is not None

    # Both versions must point to the EXACT SAME file row in database
    assert res_1.file_id == res_2.file_id

    # Exactly ONE file row created
    with revision_context.session_factory() as session:
        files = session.scalars(
            select(FileModel).where(
                FileModel.storage_location_id == revision_context.storage_location_id,
                FileModel.sha256 == content_hash,
            )
        ).all()
        assert len(files) == 1

    await bounded_io.close()


@pytest.mark.asyncio
async def test_source_changed_creates_successor_version(
    revision_context: RevisionContext,
    minio_bucket: tuple[Minio, str],
    tmp_path: Path,
) -> None:
    client, bucket_name = minio_bucket
    revision_context.seed(bucket_name)

    old_content = b"Original expected content A."
    old_hash = hashlib.sha256(old_content).hexdigest()

    new_content = b"Reacquired changed content B."
    new_hash = hashlib.sha256(new_content).hexdigest()

    _, ver_id = revision_context.create_attachment_version(
        source_key="src_changed_att",
        revision_key="rev_orig",
        expected_sha256=old_hash,
        expected_size=len(old_content),
        status="PENDING",
    )

    file_new = tmp_path / "staging" / str(ver_id) / "new_bytes.bin"
    file_new.parent.mkdir(parents=True, exist_ok=True)
    file_new.write_bytes(new_content)
    staged_new = StagedFile(
        path=file_new,
        sha256=new_hash,
        byte_size=len(new_content),
        mime_type="application/octet-stream",
    )

    local_engine = create_engine(f"sqlite:///{tmp_path / 'staging.sqlite'}")
    LocalBase.metadata.create_all(local_engine)
    staging_mgr = LocalStagingManager(
        database_id=uuid4(),
        staging_root=tmp_path / "staging",
        session_factory=sessionmaker(bind=local_engine),
    )

    # Downloader returns changed bytes
    downloader = AsyncMock(spec=SourceDownloader)
    downloader.download.return_value = staged_new
    downloader.reacquire.return_value = "https://example.com/changed.jpg"

    bounded_io = BoundedIO(workers=2, max_inflight=2)
    store = MinioObjectStore(
        client=client,
        bucket=bucket_name,
        storage_id=revision_context.storage_location_id,
        io=bounded_io,
        object_prefix="attachments/",
    )
    catalog = FileCatalog(revision_context.session_factory)
    service = TransferService(
        catalog=catalog,
        store=store,
        staging=staging_mgr,
        downloader=downloader,
        runtime=DummyRuntime(),
        storage_location_id=revision_context.storage_location_id,
        object_prefix="attachments/",
    )

    result = await service.transfer_one(ver_id)
    assert result.status == "READY"
    assert result.file_id is not None

    # Original version must be marked FAILED with SOURCE_CHANGED and keep old expected_sha256
    orig_ver = await catalog.get(ver_id)
    assert orig_ver.transfer_status == "FAILED"
    assert orig_ver.last_error_code == "SOURCE_CHANGED"
    assert orig_ver.expected_sha256 == old_hash

    # New successor version exists, is READY, has new hash
    assert result.version_id != ver_id
    succ_ver = await catalog.get(result.version_id)
    assert succ_ver.transfer_status == "READY"
    assert succ_ver.expected_sha256 == new_hash
    assert succ_ver.file_id == result.file_id

    await bounded_io.close()


@pytest.mark.asyncio
async def test_ready_version_not_modified_by_source_change(
    revision_context: RevisionContext,
    tmp_path: Path,
) -> None:
    revision_context.seed("test-dummy-bkt")

    content = b"Original content that is already confirmed READY."
    content_hash = hashlib.sha256(content).hexdigest()

    fake_file_id = uuid4()
    _, ver_id = revision_context.create_attachment_version(
        source_key="already_ready_att",
        expected_sha256=content_hash,
        expected_size=len(content),
        status="READY",
        file_id=fake_file_id,
    )

    catalog = FileCatalog(revision_context.session_factory)
    different_staged = StagedFile(
        path=tmp_path / "diff.bin",
        sha256=hashlib.sha256(b"diff").hexdigest(),
        byte_size=4,
        mime_type="application/octet-stream",
    )

    with pytest.raises(CommandError) as exc_info:
        await catalog.source_changed(ver_id, different_staged, "https://example.com/new.jpg")
    assert exc_info.value.code in ("VERSION_ALREADY_READY", "INVALID_STATE_TRANSITION")

    # Version remains READY with original file_id and hash
    ver = await catalog.get(ver_id)
    assert ver.transfer_status == "READY"
    assert ver.file_id == fake_file_id
    assert ver.expected_sha256 == content_hash
