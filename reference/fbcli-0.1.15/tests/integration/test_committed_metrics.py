"""Integration tests for atomic checkpoint updates and committed attempt metrics."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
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
    Group as GroupModel,
)
from fbcli.adapters.database.server.models import (
    Post as PostModel,
)
from fbcli.adapters.database.server.models import (
    PostObservation as PostObservationModel,
)
from fbcli.adapters.database.server.models import (
    StorageLocation as StorageLocationModel,
)
from fbcli.adapters.database.server.repositories import ContentRepository
from fbcli.domain.observations import (
    AttachmentDraft,
    CommentDraft,
    Observation,
    PostDraft,
)
from tests.integration.conftest import DOCKER_AVAILABLE


class MetricsContext:
    """Context holding server test database fixtures for metrics testing."""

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
def metrics_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[MetricsContext, None, None]:
    """Yield initialized MetricsContext for SQLite and PostgreSQL backends."""
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-metrics-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = MetricsContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"metrics_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = MetricsContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()


@pytest.mark.asyncio
async def test_metrics_updated_only_after_confirmed_commit(
    metrics_context: MetricsContext,
) -> None:
    """Metrics in crawl_attempts and checkpoint in crawl_targets update upon commit."""
    repo = ContentRepository(metrics_context.session_factory)
    datetime.now(UTC)

    draft = PostDraft(
        external_id="post_metric_1",
        permalink="https://facebook.com/groups/test/posts/metric_1",
        content="Post for metrics test",
        comments=(
            CommentDraft(
                external_id="comm_m1",
                id_confidence="EXACT",
                content="Comment 1",
                time_confidence="EXACT",
            ),
        ),
        attachments=(
            AttachmentDraft(
                source_identity_key="att_m1",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/m1.jpg",
                source_page_url="https://facebook.com/groups/test/posts/metric_1",
            ),
        ),
    )

    checkpoint = {"cursor": "cursor_m1", "sequence": 1}

    await repo.ingest_post(
        attempt_id=metrics_context.attempt_id,
        group_id=metrics_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=metrics_context.storage_location_id,
        checkpoint=checkpoint,
    )

    with metrics_context.session_factory() as session:
        # Checkpoint confirmed
        target = session.scalars(
            select(CrawlTargetModel).where(CrawlTargetModel.id == metrics_context.target_id)
        ).first()
        assert target is not None
        assert target.checkpoint == checkpoint

        # Metrics confirmed on attempt
        attempt = session.scalars(
            select(CrawlAttemptModel).where(CrawlAttemptModel.id == metrics_context.attempt_id)
        ).first()
        assert attempt is not None
        assert attempt.metrics.get("posts_persisted") == 1
        assert attempt.metrics.get("comments_persisted") == 1
        assert attempt.metrics.get("versions_persisted") == 1


@pytest.mark.asyncio
async def test_injected_failure_rolls_back_everything_cleanly(
    metrics_context: MetricsContext,
) -> None:
    """Injected failure after attachment insert rolls back posts, versions, observations, metrics."""
    repo = ContentRepository(metrics_context.session_factory)

    draft = PostDraft(
        external_id="post_fail_atomic",
        permalink="https://facebook.com/groups/test/posts/fail_atomic",
        attachments=(
            AttachmentDraft(
                source_identity_key="att_fail",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/fail.jpg",
                source_page_url="https://facebook.com/groups/test/posts/fail_atomic",
            ),
        ),
    )

    # Injected error during observation recording or right before commit
    with (
        patch.object(
            ContentRepository,
            "_record_observation",
            side_effect=RuntimeError("Injected crash after attachment insert"),
        ),
        pytest.raises(RuntimeError),
    ):
        await repo.ingest_post(
            attempt_id=metrics_context.attempt_id,
            group_id=metrics_context.group_id,
            draft=draft,
            observation=Observation(content_outcome="FOUND"),
            storage_id=metrics_context.storage_location_id,
            checkpoint={"should": "rollback"},
        )

    # Assert rollback: counts posts=versions=observations=0, checkpoint=None / empty
    with metrics_context.session_factory() as session:
        posts = session.scalars(select(PostModel)).all()
        versions = session.scalars(select(AttachmentVersionModel)).all()
        observations = session.scalars(select(PostObservationModel)).all()
        target = session.scalars(
            select(CrawlTargetModel).where(CrawlTargetModel.id == metrics_context.target_id)
        ).first()
        attempt = session.scalars(
            select(CrawlAttemptModel).where(CrawlAttemptModel.id == metrics_context.attempt_id)
        ).first()

        assert len(posts) == 0
        assert len(versions) == 0
        assert len(observations) == 0
        assert target is not None
        assert target.checkpoint == {}
        assert attempt is not None
        assert attempt.metrics == {}


@pytest.mark.asyncio
async def test_lost_ack_reconciliation_stable_counts(
    metrics_context: MetricsContext,
) -> None:
    """Re-ingesting same post after lost client ACK reconciles cleanly with stable metrics."""
    repo = ContentRepository(metrics_context.session_factory)

    draft = PostDraft(
        external_id="post_lost_ack",
        permalink="https://facebook.com/groups/test/posts/lost_ack",
        comments=(
            CommentDraft(
                external_id="comm_ack_1",
                id_confidence="EXACT",
                content="Comment ack",
                time_confidence="EXACT",
            ),
        ),
        attachments=(
            AttachmentDraft(
                source_identity_key="att_ack",
                identity_confidence="EXACT",
                source_url="https://fbcdn.net/ack.jpg",
                source_page_url="https://facebook.com/groups/test/posts/lost_ack",
            ),
        ),
    )

    checkpoint = {"cursor": "cur_ack_1"}

    # First attempt (simulated server commit succeeds, client loses ACK)
    res1 = await repo.ingest_post(
        attempt_id=metrics_context.attempt_id,
        group_id=metrics_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=metrics_context.storage_location_id,
        checkpoint=checkpoint,
    )
    assert res1.inserted is True

    # Client retries exact same ingest
    res2 = await repo.ingest_post(
        attempt_id=metrics_context.attempt_id,
        group_id=metrics_context.group_id,
        draft=draft,
        observation=Observation(content_outcome="FOUND"),
        storage_id=metrics_context.storage_location_id,
        checkpoint=checkpoint,
    )
    assert res2.inserted is False
    assert res2.post_id == res1.post_id

    # Verify metrics in DB did not double-count
    with metrics_context.session_factory() as session:
        posts = session.scalars(select(PostModel)).all()
        assert len(posts) == 1

        attempt = session.scalars(
            select(CrawlAttemptModel).where(CrawlAttemptModel.id == metrics_context.attempt_id)
        ).first()
        assert attempt is not None
        assert attempt.metrics.get("posts_persisted") == 1
        assert attempt.metrics.get("comments_persisted") == 1
        assert attempt.metrics.get("versions_persisted") == 1
