"""Integration tests for FileCatalog, pending attachments, and version lifecycle."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.migration import migrate_server
from fbcli.adapters.database.server.models import (
    AppMetadata,
    ServerBase,
)
from fbcli.adapters.database.server.models import (
    AttachmentVersion as AttachmentVersionModel,
)
from fbcli.adapters.database.server.models import (
    CrawlAttempt as CrawlAttemptModel,
)
from fbcli.adapters.database.server.models import (
    CrawlRun as CrawlRunModel,
)
from fbcli.adapters.database.server.models import (
    CrawlTarget as CrawlTargetModel,
)
from fbcli.adapters.database.server.models import (
    File as FileModel,
)
from fbcli.adapters.database.server.models import (
    Group as GroupModel,
)
from fbcli.adapters.database.server.models import (
    PostObservation as PostObservationModel,
)
from fbcli.adapters.database.server.models import (
    StorageLocation as StorageLocationModel,
)
from fbcli.adapters.database.server.repositories import ContentRepository, FileCatalog
from fbcli.domain.errors import CommandError
from fbcli.domain.observations import AttachmentDraft, Observation, PostDraft
from fbcli.domain.transfers import Version
from tests.integration.conftest import DOCKER_AVAILABLE


class CatalogContext:
    """Context holding server test database fixtures for attachment testing."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.session_factory = sessionmaker(bind=engine)
        self.group_id = uuid4()
        self.target_id = uuid4()
        self.run_id = uuid4()
        self.attempt_id = uuid4()
        self.storage_location_id = uuid4()

    def seed_prerequisites(self) -> None:
        """Seed metadata, group, target, run, attempt, and storage location."""
        now = datetime.now(UTC)
        with self.session_factory() as session:
            session.add(AppMetadata(database_id=uuid4(), created_at=now))
            session.flush()
            session.add(
                GroupModel(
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
                CrawlTargetModel(
                    id=self.target_id,
                    group_id=self.group_id,
                    enabled=True,
                    priority=100,
                    checkpoint={},
                )
            )
            session.flush()
            session.add(
                CrawlRunModel(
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
                CrawlAttemptModel(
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
                StorageLocationModel(
                    id=self.storage_location_id,
                    logical_name="test_minio",
                    bucket="fbcli-bucket",
                    object_prefix="raw/",
                    endpoint_identity="minio.internal:9000",
                )
            )
            session.flush()
            session.commit()


@pytest.fixture(params=["sqlite", "postgres"])
def catalog_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[CatalogContext, None, None]:
    """Yield initialized CatalogContext for SQLite and PostgreSQL backends."""
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-catalog-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = CatalogContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"catalog_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = CatalogContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()


@pytest.mark.asyncio
async def test_none_storage_only_allowed_if_no_versions(
    catalog_context: CatalogContext,
) -> None:
    """None storage is rejected if draft contains attachments, allowed if no attachments."""
    repo = ContentRepository(catalog_context.session_factory)

    # Post with attachment but storage_id=None -> MUST raise CommandError
    draft_with_att = PostDraft(
        external_id="post_att_err",
        permalink="https://facebook.com/groups/test/posts/att_err",
        attachments=(
            AttachmentDraft(
                source_identity_key="media_1",
                identity_confidence="EXACT",
                kind="photo",
                source_url="https://fbcdn.net/1.jpg",
                source_page_url="https://facebook.com/groups/test/posts/att_err",
            ),
        ),
    )

    with pytest.raises(CommandError) as exc_info:
        await repo.ingest_post(
            attempt_id=catalog_context.attempt_id,
            group_id=catalog_context.group_id,
            draft=draft_with_att,
            observation=Observation(content_outcome="FOUND"),
            storage_id=None,
        )
    assert exc_info.value.code == "STORAGE_REQUIRED"

    # Post without attachments and storage_id=None -> succeeds
    draft_clean = PostDraft(
        external_id="post_no_att",
        permalink="https://facebook.com/groups/test/posts/no_att",
    )
    res = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft_clean,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res.inserted is True
    assert len(res.version_ids) == 0


@pytest.mark.asyncio
async def test_pending_version_already_has_storage_id(
    catalog_context: CatalogContext,
) -> None:
    """Persisted attachment version receives storage_location_id and PENDING status."""
    repo = ContentRepository(catalog_context.session_factory)
    now = datetime.now(UTC)

    draft = PostDraft(
        external_id="post_pending_ver",
        permalink="https://facebook.com/groups/test/posts/pending_ver",
        attachments=(
            AttachmentDraft(
                source_identity_key="photo_p1",
                identity_confidence="EXACT",
                kind="photo",
                filename="p1.jpg",
                variant_key="original",
                revision_key="initial",
                source_url="https://fbcdn.net/p1.jpg",
                expires_at=now + timedelta(hours=2),
                source_page_url="https://facebook.com/groups/test/posts/pending_ver",
            ),
        ),
    )

    res = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )

    assert len(res.version_ids) == 1
    ver_id = res.version_ids[0]

    with catalog_context.session_factory() as session:
        ver_row = session.scalars(
            select(AttachmentVersionModel).where(AttachmentVersionModel.id == ver_id)
        ).first()
        assert ver_row is not None
        assert ver_row.storage_location_id == catalog_context.storage_location_id
        assert ver_row.transfer_status == "PENDING"
        assert ver_row.variant_key == "original"
        assert ver_row.revision_key == "initial"
        assert ver_row.source_url == "https://fbcdn.net/p1.jpg"
        assert ver_row.file_id is None


@pytest.mark.asyncio
async def test_file_catalog_due_and_get(
    catalog_context: CatalogContext,
) -> None:
    """FileCatalog.due filters non-retry terminal states; .get returns domain Version."""
    repo = ContentRepository(catalog_context.session_factory)
    catalog = FileCatalog(catalog_context.session_factory)
    now = datetime.now(UTC)

    # Ingest 3 posts with attachments
    draft1 = PostDraft(
        external_id="p_due_1",
        permalink="https://facebook.com/groups/test/posts/due_1",
        attachments=(
            AttachmentDraft(
                source_identity_key="k1",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/k1.jpg",
                source_page_url="https://facebook.com/groups/test/posts/due_1",
            ),
        ),
    )
    draft2 = PostDraft(
        external_id="p_due_2",
        permalink="https://facebook.com/groups/test/posts/due_2",
        attachments=(
            AttachmentDraft(
                source_identity_key="k2",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/k2.jpg",
                source_page_url="https://facebook.com/groups/test/posts/due_2",
            ),
        ),
    )

    res1 = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft1,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )
    res2 = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft2,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )

    ver1_id = res1.version_ids[0]
    ver2_id = res2.version_ids[0]

    # Mutate ver2 to terminal state FAILED
    with catalog_context.session_factory() as session:
        v2 = session.scalars(
            select(AttachmentVersionModel).where(AttachmentVersionModel.id == ver2_id)
        ).first()
        assert v2 is not None
        v2.transfer_status = "FAILED"
        session.commit()

    # Query due versions
    due_list = await catalog.due(now=now + timedelta(seconds=1), limit=10)
    due_ids = [v.id for v in due_list]
    assert ver1_id in due_ids
    assert ver2_id not in due_ids  # Terminal state excluded

    # Test .get
    version_dto: Version = await catalog.get(ver1_id)
    assert version_dto.id == ver1_id
    assert version_dto.storage_location_id == catalog_context.storage_location_id
    assert version_dto.transfer_status == "PENDING"
    assert version_dto.source_url == "https://fbcdn.net/k1.jpg"


@pytest.mark.asyncio
async def test_file_catalog_record_plan(
    catalog_context: CatalogContext,
) -> None:
    """record_plan saves expected hash/size/key; preserves hash on duplicate; rejects mismatch."""
    repo = ContentRepository(catalog_context.session_factory)
    catalog = FileCatalog(catalog_context.session_factory)

    draft = PostDraft(
        external_id="p_plan",
        permalink="https://facebook.com/groups/test/posts/plan",
        attachments=(
            AttachmentDraft(
                source_identity_key="plan_key",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/plan.jpg",
                source_page_url="https://facebook.com/groups/test/posts/plan",
            ),
        ),
    )

    res = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )
    ver_id = res.version_ids[0]

    sha = "a" * 64
    size = 12345
    obj_key = f"sha256/aa/{sha}"

    # First record_plan succeeds
    v_planned = await catalog.record_plan(ver_id, sha256=sha, size=size, object_key=obj_key)
    assert v_planned.expected_sha256 == sha
    assert v_planned.expected_byte_size == size
    assert v_planned.planned_object_key == obj_key

    # Idempotent call with identical plan succeeds
    v_planned_again = await catalog.record_plan(ver_id, sha256=sha, size=size, object_key=obj_key)
    assert v_planned_again.expected_sha256 == sha

    # Call with different hash must raise error and preserve existing hash
    diff_sha = "b" * 64
    with pytest.raises(CommandError) as exc_info:
        await catalog.record_plan(ver_id, sha256=diff_sha, size=size, object_key=obj_key)
    assert exc_info.value.code == "HASH_MISMATCH"

    # Verify existing hash was preserved
    v_check = await catalog.get(ver_id)
    assert v_check.expected_sha256 == sha


@pytest.mark.asyncio
async def test_signed_url_refresh_reuses_ready_revision(
    catalog_context: CatalogContext,
) -> None:
    """Ingesting refreshed signed URL updates download source but reuses READY version."""
    repo = ContentRepository(catalog_context.session_factory)
    now = datetime.now(UTC)

    draft = PostDraft(
        external_id="p_ready_refresh",
        permalink="https://facebook.com/groups/test/posts/ready_refresh",
        attachments=(
            AttachmentDraft(
                source_identity_key="att_rot",
                identity_confidence="EXACT",
                kind="photo",
                variant_key="original",
                revision_key="initial",
                source_url="https://fbcdn.net/old_token.jpg",
                expires_at=now + timedelta(minutes=10),
                source_page_url="https://facebook.com/groups/test/posts/ready_refresh",
            ),
        ),
    )

    res1 = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )
    ver_id = res1.version_ids[0]

    # Simulate completed file and READY status in DB
    file_id = uuid4()
    with catalog_context.session_factory() as session:
        file_row = FileModel(
            id=file_id,
            storage_location_id=catalog_context.storage_location_id,
            object_key="sha256/11/1111",
            sha256="1" * 64,
            byte_size=5000,
            mime_type="image/jpeg",
            verified_at=now,
            created_at=now,
        )
        session.add(file_row)
        session.flush()

        v = session.scalars(
            select(AttachmentVersionModel).where(AttachmentVersionModel.id == ver_id)
        ).first()
        assert v is not None
        v.file_id = file_id
        v.transfer_status = "READY"
        session.commit()

    # Later ingest with new rotated signed URL
    new_expires = now + timedelta(hours=5)
    draft_rotated = PostDraft(
        external_id="p_ready_refresh",
        permalink="https://facebook.com/groups/test/posts/ready_refresh",
        attachments=(
            AttachmentDraft(
                source_identity_key="att_rot",
                identity_confidence="EXACT",
                kind="photo",
                variant_key="original",
                revision_key="initial",
                source_url="https://fbcdn.net/new_rotated_token.jpg",
                expires_at=new_expires,
                source_page_url="https://facebook.com/groups/test/posts/ready_refresh",
            ),
        ),
    )

    await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft_rotated,
        observation=Observation(content_outcome="FOUND"),
        storage_id=catalog_context.storage_location_id,
    )

    with catalog_context.session_factory() as session:
        v_after = session.scalars(
            select(AttachmentVersionModel).where(AttachmentVersionModel.id == ver_id)
        ).first()
        assert v_after is not None
        # MUST remain READY and retain file_id
        assert v_after.transfer_status == "READY"
        assert v_after.file_id == file_id
        # Source URL updated to refreshed token
        assert v_after.source_url == "https://fbcdn.net/new_rotated_token.jpg"
        actual_expires = v_after.source_url_expires_at
        if actual_expires is not None and actual_expires.tzinfo is None:
            actual_expires = actual_expires.replace(tzinfo=UTC)
        assert actual_expires == new_expires


@pytest.mark.asyncio
async def test_current_attachment_state_never_rewrites_historical_observation(
    catalog_context: CatalogContext,
) -> None:
    """Historical post_observations remains unmodified when attachment version becomes READY."""
    repo = ContentRepository(catalog_context.session_factory)
    now = datetime.now(UTC)

    draft = PostDraft(
        external_id="p_hist_obs",
        permalink="https://facebook.com/groups/test/posts/hist_obs",
        attachments=(
            AttachmentDraft(
                source_identity_key="att_hist",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/hist.jpg",
                source_page_url="https://facebook.com/groups/test/posts/hist_obs",
            ),
        ),
    )

    obs_initial = Observation(
        content_outcome="FOUND",
        attachments_outcome="PENDING",
        evidence={"observed_files": 1},
    )

    res = await repo.ingest_post(
        attempt_id=catalog_context.attempt_id,
        group_id=catalog_context.group_id,
        draft=draft,
        observation=obs_initial,
        storage_id=catalog_context.storage_location_id,
    )

    # Now simulate version becoming READY with a file
    ver_id = res.version_ids[0]
    with catalog_context.session_factory() as session:
        file_row = FileModel(
            id=uuid4(),
            storage_location_id=catalog_context.storage_location_id,
            object_key="sha256/22/2222",
            sha256="2" * 64,
            byte_size=1000,
            mime_type="image/jpeg",
            verified_at=now,
            created_at=now,
        )
        session.add(file_row)
        session.flush()

        v = session.scalars(
            select(AttachmentVersionModel).where(AttachmentVersionModel.id == ver_id)
        ).first()
        assert v is not None
        v.file_id = file_row.id
        v.transfer_status = "READY"
        session.commit()

    # Verify post_observations is untouched and still says attachments_outcome == "PENDING"
    with catalog_context.session_factory() as session:
        obs_row = session.scalars(
            select(PostObservationModel).where(
                PostObservationModel.attempt_id == catalog_context.attempt_id,
                PostObservationModel.post_id == res.post_id,
            )
        ).first()
        assert obs_row is not None
        assert obs_row.attachments_outcome == "PENDING"
        assert obs_row.evidence == {"observed_files": 1}
