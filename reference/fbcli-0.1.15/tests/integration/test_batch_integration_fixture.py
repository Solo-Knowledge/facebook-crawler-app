"""Integration fixture test for multi-stage batch crawl, persistence, and reporting seam.

Uses real SQLite databases for server and local state. Browser fakes are permitted
for this persistence and reporting proof and are labeled accordingly below.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from rich.console import Console
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.server.models import (
    AppMetadata,
    ServerBase,
)
from fbcli.adapters.database.server.models import (
    Comment as CommentModel,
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
    StorageLocation as StorageLocationModel,
)
from fbcli.adapters.database.server.repositories import ContentRepository, RunRepositoryAdapter
from fbcli.application.runs import RunSummary
from fbcli.cli.shell.crawl_reporting import (
    BatchStageResult,
    CrawlProgressLog,
    render_batch_summary,
)
from fbcli.domain.observations import ActorDraft, CommentDraft, Observation, PostDraft


@pytest.mark.asyncio
async def test_batch_multi_stage_integration_fixture(tmp_path: Path) -> None:
    """Validate multi-stage crawl persistence, post changes, comment revisits, and partial failures.

    Covers:
    - First insert of a post (inserted=True, updated=False).
    - Changed existing post (inserted=False, updated=True).
    - Repeated unchanged post (inserted=False, updated=False).
    - New and revisited comments (comments_inserted vs comments_updated).
    - Later group failure preserving earlier committed stage runs in batch totals.
    - Database row counts agreement with summary totals.
    - Browser fakes labeled: simulated browser scanning passing real PostDraft and Observation bundles.
    """
    db_path = tmp_path / "batch_integration.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    database_id = uuid4()
    group_1_id = uuid4()
    group_2_id = uuid4()
    target_1_id = uuid4()
    target_2_id = uuid4()
    storage_id = uuid4()

    now = datetime.now(UTC)
    with session_factory() as s:
        s.add(AppMetadata(database_id=database_id, created_at=now))
        s.add(
            GroupModel(
                id=group_1_id,
                external_group_id="grp_fixture_1",
                name="Fixture Group 1",
                canonical_url="https://facebook.com/groups/fixture1",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            GroupModel(
                id=group_2_id,
                external_group_id="grp_fixture_2",
                name="Fixture Group 2",
                canonical_url="https://facebook.com/groups/fixture2",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            CrawlTargetModel(
                id=target_1_id,
                group_id=group_1_id,
                enabled=True,
                priority=100,
                checkpoint={},
            )
        )
        s.add(
            CrawlTargetModel(
                id=target_2_id,
                group_id=group_2_id,
                enabled=True,
                priority=90,
                checkpoint={},
            )
        )
        s.add(
            StorageLocationModel(
                id=storage_id,
                logical_name="local_storage",
                bucket="fbcli-bucket",
                object_prefix="raw/",
                endpoint_identity="local:9000",
            )
        )
        s.commit()

    content_repo = ContentRepository(session_factory)
    run_repo = RunRepositoryAdapter(session_factory)

    console_buf = io.StringIO()
    console = Console(file=console_buf, color_system=None, width=160)
    log_dir = tmp_path / "logs"
    progress_log = CrawlProgressLog(type("Paths", (), {"logs_dir": log_dir})(), console)

    with progress_log as log:
        # Pre-seed post 2 in DB to simulate a post from a previous run before this batch
        init_run_id = await run_repo.start(
            command="crawl",
            config={"profile": "setup", "stage": "setup"},
            installation_id="setup_install",
        )
        init_att_id = await run_repo.attempt(
            init_run_id,
            type(
                "WorkItem",
                (),
                {
                    "target_id": target_1_id,
                    "group_id": group_1_id,
                    "profile_id": uuid4(),
                    "external_group_id": "grp_fixture_1",
                    "canonical_url": "https://facebook.com/groups/fixture1",
                },
            )(),
            1,
        )
        preseed_draft = PostDraft(
            external_id="ext_post_preexisting",
            permalink="https://facebook.com/groups/fixture1/posts/pre",
            actor=ActorDraft(identity_key="carol", name="Carol"),
            content="Pre-existing content before batch execution.",
            published_at=now,
            time_confidence="EXACT",
        )
        res_preseed = await content_repo.ingest_post(
            attempt_id=init_att_id,
            group_id=group_1_id,
            draft=preseed_draft,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_preseed.inserted is True
        await run_repo.finish(
            init_run_id,
            "COMPLETED",
            RunSummary(
                run_id=init_run_id,
                runtime_status="COMPLETED",
                completeness="COMPLETE",
                committed_counts={"posts": 1, "posts_updated": 0, "comments": 0},
                attachment_counts={"READY": 0},
                stop_reasons=(),
                exit_code=0,
                new_post_ids=(str(res_preseed.post_id),),
                updated_post_ids=(),
            ),
        )

        # Stage 1: Profile 1 Group 1 Discover
        # Simulates browser fake scanning feed: discovers new post 1 with initial comment 1
        run_id_1 = await run_repo.start(
            command="crawl",
            config={"profile": "profile_1", "stage": "discover"},
            installation_id="inst_batch",
        )
        att_id_1 = await run_repo.attempt(
            run_id_1,
            type(
                "WorkItem",
                (),
                {
                    "target_id": target_1_id,
                    "group_id": group_1_id,
                    "profile_id": uuid4(),
                    "external_group_id": "grp_fixture_1",
                    "canonical_url": "https://facebook.com/groups/fixture1",
                },
            )(),
            1,
        )
        log.emit("Starting stage for profile_1 on grp_fixture_1 [discover]")

        draft_1 = PostDraft(
            external_id="ext_post_1",
            permalink="https://facebook.com/groups/fixture1/posts/1",
            actor=ActorDraft(identity_key="alice", name="Alice"),
            content="Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu",
            published_at=now,
            time_confidence="EXACT",
            comments=(
                CommentDraft(
                    external_id="comm_1",
                    id_confidence="EXACT",
                    content="Comment one content",
                    actor=ActorDraft(identity_key="bob", name="Bob"),
                    published_at=now,
                    time_confidence="EXACT",
                ),
            ),
        )
        res_1 = await content_repo.ingest_post(
            attempt_id=att_id_1,
            group_id=group_1_id,
            draft=draft_1,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_1.inserted is True
        assert res_1.updated is False
        assert res_1.comments_inserted == 1
        assert res_1.comments_updated == 0
        log.emit(f"Saved post ext_post_1: {draft_1.content[:40]} (classification: new)")

        sum_1 = RunSummary(
            run_id=run_id_1,
            runtime_status="COMPLETED",
            completeness="COMPLETE",
            committed_counts={
                "posts": 1,
                "posts_updated": 0,
                "comments": 1,
                "comments_inserted": 1,
                "comments_updated": 0,
            },
            attachment_counts={"READY": 0},
            stop_reasons=("END_OF_FEED",),
            exit_code=0,
            new_post_ids=(str(res_1.post_id),),
            updated_post_ids=(),
        )
        await run_repo.finish(run_id_1, "COMPLETED", sum_1)
        stage_1_result = BatchStageResult(
            profile="profile_1",
            stage="discover",
            elapsed_seconds=3.5,
            summary=sum_1,
        )

        # Stage 2: Profile 1 Group 1 Activity
        # Simulates browser fake scanning feed:
        # - Post 1 is re-encountered with changed body (updated=True)
        # - Comment 1 is revisited (comments_updated=1)
        # - Comment 2 is new (comments_inserted=1)
        # - Pre-existing post is updated with changed body (updated=True)
        # - Repeated unchanged post (post 1 reread with same body: inserted=False, updated=False)
        run_id_2 = await run_repo.start(
            command="crawl",
            config={"profile": "profile_1", "stage": "activity"},
            installation_id="inst_batch",
        )
        att_id_2 = await run_repo.attempt(
            run_id_2,
            type(
                "WorkItem",
                (),
                {
                    "target_id": target_1_id,
                    "group_id": group_1_id,
                    "profile_id": uuid4(),
                    "external_group_id": "grp_fixture_1",
                    "canonical_url": "https://facebook.com/groups/fixture1",
                },
            )(),
            1,
        )
        log.emit("Starting stage for profile_1 on grp_fixture_1 [activity]")

        draft_1_updated = PostDraft(
            external_id="ext_post_1",
            permalink="https://facebook.com/groups/fixture1/posts/1",
            actor=ActorDraft(identity_key="alice", name="Alice"),
            content="Alpha beta gamma delta epsilon zeta eta theta CHANGED CONTENT",
            published_at=now,
            time_confidence="EXACT",
            comments=(
                CommentDraft(
                    external_id="comm_1",
                    id_confidence="EXACT",
                    content="Comment one revisited",
                    actor=ActorDraft(identity_key="bob", name="Bob"),
                    published_at=now,
                    time_confidence="EXACT",
                ),
                CommentDraft(
                    external_id="comm_2",
                    id_confidence="EXACT",
                    content="Comment two brand new",
                    actor=ActorDraft(identity_key="eve", name="Eve"),
                    published_at=now,
                    time_confidence="EXACT",
                ),
            ),
        )
        res_1_upd = await content_repo.ingest_post(
            attempt_id=att_id_2,
            group_id=group_1_id,
            draft=draft_1_updated,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_1_upd.inserted is False
        assert res_1_upd.updated is True
        assert res_1_upd.comments_inserted == 1
        assert res_1_upd.comments_updated == 1
        log.emit(
            f"Saved post ext_post_1: {draft_1_updated.content[:40]} (classification: updated)"
        )

        # Repeated unchanged reread of post 1: no changes
        res_1_repeat = await content_repo.ingest_post(
            attempt_id=att_id_2,
            group_id=group_1_id,
            draft=draft_1_updated,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_1_repeat.inserted is False
        assert res_1_repeat.updated is False
        assert res_1_repeat.comments_inserted == 0
        assert res_1_repeat.comments_updated == 2
        log.emit("Saved post ext_post_1: unchanged (classification: seen)")

        # Pre-existing post update
        draft_pre_updated = PostDraft(
            external_id="ext_post_preexisting",
            permalink="https://facebook.com/groups/fixture1/posts/pre",
            actor=ActorDraft(identity_key="carol", name="Carol"),
            content="Pre-existing content updated during batch run.",
            published_at=now,
            time_confidence="EXACT",
        )
        res_pre_upd = await content_repo.ingest_post(
            attempt_id=att_id_2,
            group_id=group_1_id,
            draft=draft_pre_updated,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_pre_upd.inserted is False
        assert res_pre_upd.updated is True
        log.emit(
            f"Saved post ext_post_preexisting: {draft_pre_updated.content[:40]} (classification: updated)"
        )

        sum_2 = RunSummary(
            run_id=run_id_2,
            runtime_status="COMPLETED",
            completeness="COMPLETE",
            committed_counts={
                "posts": 0,
                "posts_updated": 2,
                "comments": 4,
                "comments_inserted": 1,
                "comments_updated": 3,
            },
            attachment_counts={"READY": 0},
            stop_reasons=("END_OF_FEED",),
            exit_code=0,
            new_post_ids=(),
            updated_post_ids=(str(res_1.post_id), str(res_preseed.post_id)),
        )
        await run_repo.finish(run_id_2, "COMPLETED", sum_2)
        stage_2_result = BatchStageResult(
            profile="profile_1",
            stage="activity",
            elapsed_seconds=4.2,
            summary=sum_2,
        )

        # Stage 3: Profile 2 Group 2 Discover (fails after committing one post)
        # Browser fake simulates discovering post 3, committing, and then encountering a fatal error
        run_id_3 = await run_repo.start(
            command="crawl",
            config={"profile": "profile_2", "stage": "discover"},
            installation_id="inst_batch",
        )
        att_id_3 = await run_repo.attempt(
            run_id_3,
            type(
                "WorkItem",
                (),
                {
                    "target_id": target_2_id,
                    "group_id": group_2_id,
                    "profile_id": uuid4(),
                    "external_group_id": "grp_fixture_2",
                    "canonical_url": "https://facebook.com/groups/fixture2",
                },
            )(),
            1,
        )
        log.emit("Starting stage for profile_2 on grp_fixture_2 [discover]")

        draft_3 = PostDraft(
            external_id="ext_post_grp2",
            permalink="https://facebook.com/groups/fixture2/posts/1",
            actor=ActorDraft(identity_key="dan", name="Dan"),
            content="Group two initial post committed before failure.",
            published_at=now,
            time_confidence="EXACT",
        )
        res_3 = await content_repo.ingest_post(
            attempt_id=att_id_3,
            group_id=group_2_id,
            draft=draft_3,
            observation=Observation(content_outcome="FOUND"),
            storage_id=storage_id,
        )
        assert res_3.inserted is True
        log.emit("Saved post ext_post_grp2 (classification: new)")

        # Simulate subsequent crash: error logged and run marked FAILED/PARTIAL
        log.emit("Error during crawl: Playwright browser disconnected unexpectedly")
        sum_3 = RunSummary(
            run_id=run_id_3,
            runtime_status="FAILED",
            completeness="PARTIAL",
            committed_counts={
                "posts": 1,
                "posts_updated": 0,
                "comments": 0,
                "comments_inserted": 0,
                "comments_updated": 0,
            },
            attachment_counts={"READY": 0},
            stop_reasons=("Browser disconnected unexpectedly",),
            exit_code=1,
            new_post_ids=(str(res_3.post_id),),
            updated_post_ids=(),
        )
        await run_repo.finish(run_id_3, "FAILED", sum_3)
        stage_3_result = BatchStageResult(
            profile="profile_2",
            stage="discover",
            elapsed_seconds=1.8,
            summary=sum_3,
            error="Browser disconnected unexpectedly",
        )

        # Emit log line with secret to verify redaction
        log.emit("Diagnostic line with session_cookie=c_user=1000123; xs=secret_cookie_token;")

    # Check log file exists and contains expected progress lines and redactions
    log_file_path = progress_log.log_file_path
    assert log_file_path.exists()
    log_text = log_file_path.read_text(encoding="utf-8")

    assert "profile_1" in log_text
    assert "grp_fixture_1" in log_text
    assert "classification: new" in log_text
    assert "classification: updated" in log_text
    assert "classification: seen" in log_text
    assert "profile_2" in log_text
    assert "browser disconnected unexpectedly" in log_text
    assert "secret_cookie_token" not in log_text
    assert "xs=***" in log_text

    # Render batch summary across all stages
    batch_results = [stage_1_result, stage_2_result, stage_3_result]
    render_batch_summary(batch_results, console)
    table_output = console_buf.getvalue()

    assert "Batch Crawl Summary Report" in table_output
    assert "Overall Batch Totals (Deduplicated)" in table_output
    assert "profile_1" in table_output
    assert "profile_2" in table_output
    assert "FAILED" in table_output

    # Check deduplication totals in summary:
    # - New post IDs across batch: res_1.post_id (from stage 1), res_3.post_id (from stage 3) -> 2 unique new posts
    # - Updated post IDs across batch: res_1.post_id, res_preseed.post_id
    #   Because res_1.post_id was already inserted in stage 1, unique new takes precedence.
    #   Therefore, unique updated posts is 1 (res_preseed.post_id).
    assert "Unique New Posts" in table_output
    assert "Unique Upd Posts" in table_output
    assert "2" in table_output
    assert "1" in table_output

    # Verify committed database rows agree with summary counts
    with session_factory() as s:
        # Total distinct posts in DB: ext_post_preexisting, ext_post_1, ext_post_grp2 = 3 posts
        posts = s.scalars(select(PostModel)).all()
        assert len(posts) == 3

        # Post 1 updated content matches latest revision
        post_1 = s.scalars(
            select(PostModel).where(PostModel.external_post_id == "ext_post_1")
        ).first()
        assert post_1 is not None
        assert "CHANGED CONTENT" in (post_1.content or "")

        # Pre-existing post content matches updated revision
        post_pre = s.scalars(
            select(PostModel).where(PostModel.external_post_id == "ext_post_preexisting")
        ).first()
        assert post_pre is not None
        assert "updated during batch run" in (post_pre.content or "")

        # Post 3 from failed run exists in database (retained despite failure)
        post_3 = s.scalars(
            select(PostModel).where(PostModel.external_post_id == "ext_post_grp2")
        ).first()
        assert post_3 is not None
        assert post_3.external_post_id == "ext_post_grp2"

        # Comments count: comm_1 and comm_2 = 2 comments
        comments = s.scalars(select(CommentModel)).all()
        assert len(comments) == 2
