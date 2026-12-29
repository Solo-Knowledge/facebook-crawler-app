"""Integration tests for atomic content, comment, and observation persistence."""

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
    Comment as CommentModel,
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
    ActorDraft,
    AttachmentDraft,
    CommentDraft,
    Observation,
    PersistResult,
    PostDraft,
)
from tests.integration.conftest import DOCKER_AVAILABLE


class ServerContext:
    """Context holding server test database fixtures."""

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
            # Metadata
            session.add(AppMetadata(database_id=uuid4(), created_at=now))
            session.flush()
            # Group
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
            # Target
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
            # Run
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
            # Attempt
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
            # Storage location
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
def server_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[ServerContext, None, None]:
    """Yield initialized ServerContext for SQLite and PostgreSQL backends."""
    backend = request.param
    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-content-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)
        ctx = ServerContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        db_file = tmp_path / f"server_{uuid4().hex}.sqlite"
        engine = create_engine(f"sqlite:///{db_file}")
        ServerBase.metadata.create_all(engine)
        ctx = ServerContext(engine)
        ctx.seed_prerequisites()
        yield ctx
        engine.dispose()


@pytest.mark.asyncio
async def test_ingest_post_insert_new_post_and_comments(
    server_context: ServerContext,
) -> None:
    """Ingest new post with comments, attachments, observation and checkpoint atomically."""
    repo = ContentRepository(server_context.session_factory)
    now = datetime.now(UTC)

    post_draft = PostDraft(
        external_id="post_100",
        permalink="https://facebook.com/groups/test/posts/100",
        actor=ActorDraft(
            identity_key="actor_john",
            name="John Doe",
            url="https://facebook.com/john",
        ),
        content="Hello world content",
        published_at=now,
        published_at_raw="Just now",
        time_confidence="EXACT",
        comments=(
            CommentDraft(
                external_id="comm_1",
                id_confidence="EXACT",
                content="Parent comment text",
                actor=ActorDraft(identity_key="actor_jane", name="Jane Doe"),
                published_at=now,
                published_at_raw="1m",
                time_confidence="EXACT",
            ),
            CommentDraft(
                external_id="comm_2",
                id_confidence="EXACT",
                parent_external_id="comm_1",
                content="Reply comment text",
                published_at=now,
                published_at_raw="Just now",
                time_confidence="EXACT",
            ),
        ),
        attachments=(
            AttachmentDraft(
                source_identity_key="photo_100",
                identity_confidence="EXACT",
                kind="photo",
                filename="photo.jpg",
                variant_key="original",
                revision_key="initial",
                source_url="https://fbcdn.net/photo_100.jpg",
                expires_at=now + timedelta(hours=1),
                source_page_url="https://facebook.com/groups/test/posts/100",
            ),
        ),
    )

    observation = Observation(
        content_outcome="FOUND",
        comments_outcome="EXHAUSTED",
        attachments_outcome="FOUND",
        stop_reason=None,
        evidence={"scroll_count": 2},
    )

    checkpoint = {"cursor": "cur_100", "last_post_id": "post_100"}

    result: PersistResult = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=post_draft,
        observation=observation,
        storage_id=server_context.storage_location_id,
        checkpoint=checkpoint,
    )

    assert result.inserted is True
    assert result.comments_inserted == 2
    assert result.comments_updated == 0
    assert len(result.version_ids) == 1

    # Verify database state
    with server_context.session_factory() as session:
        # Post check
        post_row = session.scalars(select(PostModel).where(PostModel.id == result.post_id)).first()
        assert post_row is not None
        assert post_row.external_post_id == "post_100"
        assert post_row.content == "Hello world content"

        # Observation check
        obs_row = session.scalars(
            select(PostObservationModel).where(
                PostObservationModel.attempt_id == server_context.attempt_id,
                PostObservationModel.post_id == result.post_id,
            )
        ).first()
        assert obs_row is not None
        assert obs_row.content_outcome == "FOUND"
        assert obs_row.comments_outcome == "EXHAUSTED"
        assert obs_row.evidence == {"scroll_count": 2}

        # Checkpoint check
        target_row = session.scalars(
            select(CrawlTargetModel).where(CrawlTargetModel.id == server_context.target_id)
        ).first()
        assert target_row is not None
        assert target_row.checkpoint == checkpoint


@pytest.mark.asyncio
async def test_delayed_parent_resolve_same_post(
    server_context: ServerContext,
) -> None:
    """Reply appearing before parent comment resolves parent_comment_id correctly."""
    repo = ContentRepository(server_context.session_factory)
    datetime.now(UTC)

    # Note: reply comm_reply comes before parent comm_parent in tuple
    post_draft = PostDraft(
        external_id="post_delayed",
        permalink="https://facebook.com/groups/test/posts/delayed",
        comments=(
            CommentDraft(
                external_id="comm_reply",
                id_confidence="EXACT",
                parent_external_id="comm_parent",
                content="I am a reply",
                time_confidence="EXACT",
            ),
            CommentDraft(
                external_id="comm_parent",
                id_confidence="EXACT",
                content="I am the parent",
                time_confidence="EXACT",
            ),
        ),
    )

    observation = Observation(content_outcome="FOUND")

    result = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=post_draft,
        observation=observation,
        storage_id=None,
    )

    with server_context.session_factory() as session:
        parent_row = session.scalars(
            select(CommentModel).where(
                CommentModel.post_id == result.post_id,
                CommentModel.external_comment_id == "comm_parent",
            )
        ).first()
        reply_row = session.scalars(
            select(CommentModel).where(
                CommentModel.post_id == result.post_id,
                CommentModel.external_comment_id == "comm_reply",
            )
        ).first()

        assert parent_row is not None
        assert reply_row is not None
        assert reply_row.parent_comment_id == parent_row.id
        assert reply_row.external_parent_comment_id == "comm_parent"


@pytest.mark.asyncio
async def test_repeated_native_ids_no_duplicates(
    server_context: ServerContext,
) -> None:
    """Repeated ingest of same post and comment IDs updates metadata without duplicating."""
    repo = ContentRepository(server_context.session_factory)
    datetime.now(UTC)

    draft1 = PostDraft(
        external_id="post_repeat",
        permalink="https://facebook.com/groups/test/posts/repeat",
        content="Version 1 content",
        comments=(
            CommentDraft(
                external_id="comm_rep_1",
                id_confidence="EXACT",
                content="Comment v1",
                time_confidence="EXACT",
            ),
        ),
    )

    res1 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft1,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res1.inserted is True
    assert res1.comments_inserted == 1
    assert res1.comments_updated == 0

    # Ingest again with updated content
    draft2 = PostDraft(
        external_id="post_repeat",
        permalink="https://facebook.com/groups/test/posts/repeat",
        content="Version 2 content",
        comments=(
            CommentDraft(
                external_id="comm_rep_1",
                id_confidence="EXACT",
                content="Comment v2 updated",
                time_confidence="EXACT",
            ),
        ),
    )

    res2 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft2,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res2.inserted is False
    assert res2.post_id == res1.post_id
    assert res2.comments_inserted == 0
    assert res2.comments_updated == 1

    with server_context.session_factory() as session:
        posts = session.scalars(
            select(PostModel).where(PostModel.external_post_id == "post_repeat")
        ).all()
        assert len(posts) == 1
        assert posts[0].content == "Version 2 content"
        assert posts[0].content_changed_at is not None

        comments = session.scalars(
            select(CommentModel).where(CommentModel.post_id == res1.post_id)
        ).all()
        assert len(comments) == 1
        assert comments[0].content == "Comment v2 updated"


@pytest.mark.asyncio
async def test_unknown_fields_dont_erase_known_data(
    server_context: ServerContext,
) -> None:
    """Null fields in newer draft do not overwrite existing known content and timestamps."""
    repo = ContentRepository(server_context.session_factory)
    pub_time = datetime(2026, 1, 15, 10, 0, 0, tzinfo=UTC)

    draft_full = PostDraft(
        external_id="post_known",
        permalink="https://facebook.com/groups/test/posts/known",
        content="Known full content",
        published_at=pub_time,
        published_at_raw="3 hours ago",
        time_confidence="EXACT",
    )

    res1 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_full,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )

    # Newer observation has None content and unknown time
    draft_sparse = PostDraft(
        external_id="post_known",
        permalink="https://facebook.com/groups/test/posts/known",
        content=None,
        published_at=None,
        published_at_raw=None,
        time_confidence="UNKNOWN",
    )

    await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_sparse,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )

    with server_context.session_factory() as session:
        post = session.scalars(select(PostModel).where(PostModel.id == res1.post_id)).first()
        assert post is not None
        assert post.content == "Known full content"
        actual_pub = post.published_at
        if actual_pub is not None and actual_pub.tzinfo is None:
            actual_pub = actual_pub.replace(tzinfo=UTC)
        assert actual_pub == pub_time
        assert post.published_at_raw == "3 hours ago"


@pytest.mark.asyncio
async def test_actor_null_and_actor_upsert(
    server_context: ServerContext,
) -> None:
    """Draft with actor NULL creates no fake actor row; valid actor upserts cleanly."""
    repo = ContentRepository(server_context.session_factory)

    # Actor is None
    draft_no_actor = PostDraft(
        external_id="post_anon",
        permalink="https://facebook.com/groups/test/posts/anon",
        actor=None,
    )

    res1 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_no_actor,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )

    with server_context.session_factory() as session:
        post1 = session.scalars(select(PostModel).where(PostModel.id == res1.post_id)).first()
        assert post1 is not None
        assert post1.author_id is None

    # Actor provided
    draft_actor = PostDraft(
        external_id="post_named",
        permalink="https://facebook.com/groups/test/posts/named",
        actor=ActorDraft(
            identity_key="user_bob",
            external_id="fb_bob_99",
            name="Bob Smith",
            url="https://facebook.com/bob",
        ),
    )

    res2 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_actor,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )

    with server_context.session_factory() as session:
        post2 = session.scalars(select(PostModel).where(PostModel.id == res2.post_id)).first()
        assert post2 is not None
        assert post2.author_id is not None


@pytest.mark.asyncio
async def test_post_change_detection_and_persist_result(
    server_context: ServerContext,
) -> None:
    """Verify first insert is inserted=True/updated=False; identical reread is False/False;
    changed non-null body is False/True; missing body does not erase content or mark an update.
    """
    repo = ContentRepository(server_context.session_factory)

    # 1. First insert: inserted=True, updated=False
    draft_v1 = PostDraft(
        external_id="post_change_check",
        permalink="https://facebook.com/groups/test/posts/change_check",
        content="Original post content",
    )
    res1 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_v1,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res1.inserted is True
    assert res1.updated is False

    # 2. Identical reread: inserted=False, updated=False
    draft_identical = PostDraft(
        external_id="post_change_check",
        permalink="https://facebook.com/groups/test/posts/change_check",
        content="Original post content",
    )
    res2 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_identical,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res2.inserted is False
    assert res2.updated is False
    assert res2.post_id == res1.post_id

    # 3. Changed non-null body: inserted=False, updated=True
    draft_changed = PostDraft(
        external_id="post_change_check",
        permalink="https://facebook.com/groups/test/posts/change_check",
        content="Updated body content",
    )
    res3 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_changed,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res3.inserted is False
    assert res3.updated is True
    assert res3.post_id == res1.post_id

    with server_context.session_factory() as session:
        post_row = session.scalars(select(PostModel).where(PostModel.id == res1.post_id)).first()
        assert post_row is not None
        assert post_row.content == "Updated body content"

    # 4. Missing body: does not erase content or mark an update
    draft_missing = PostDraft(
        external_id="post_change_check",
        permalink="https://facebook.com/groups/test/posts/change_check",
        content=None,
    )
    res4 = await repo.ingest_post(
        attempt_id=server_context.attempt_id,
        group_id=server_context.group_id,
        draft=draft_missing,
        observation=Observation(content_outcome="FOUND"),
        storage_id=None,
    )
    assert res4.inserted is False
    assert res4.updated is False
    assert res4.post_id == res1.post_id

    with server_context.session_factory() as session:
        post_row_after = session.scalars(
            select(PostModel).where(PostModel.id == res1.post_id)
        ).first()
        assert post_row_after is not None
        assert post_row_after.content == "Updated body content"

    # Check attempt metrics transaction-local increments
    with server_context.session_factory() as session:
        attempt_row = session.scalars(
            select(CrawlAttemptModel).where(CrawlAttemptModel.id == server_context.attempt_id)
        ).first()
        assert attempt_row is not None
        metrics = attempt_row.metrics or {}
        assert metrics.get("posts_persisted") == 1
        assert metrics.get("posts_updated") == 1
        assert str(res1.post_id) in metrics.get("new_post_ids", [])
        assert str(res1.post_id) in metrics.get("updated_post_ids", [])
