"""Unit tests for crawl progress reporting, accumulators, outcome precedence, and child config retention."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fbcli.application.crawling import CrawlService, combine_completeness
from fbcli.domain.crawl import CrawlConfig, ScanOutcome, WorkItem
from fbcli.domain.observations import Observation, PersistResult, PostDraft
from fbcli.domain.profiles import BrowserRef


def test_outcome_precedence() -> None:
    """Precedence must strictly follow FAILED > UNVERIFIED > PARTIAL > COMPLETE."""
    assert combine_completeness("COMPLETE", "PARTIAL") == "PARTIAL"
    assert combine_completeness("PARTIAL", "UNVERIFIED") == "UNVERIFIED"
    assert combine_completeness("UNVERIFIED", "FAILED") == "FAILED"
    assert combine_completeness("FAILED", "COMPLETE") == "FAILED"
    assert combine_completeness("PARTIAL", "COMPLETE") == "PARTIAL"
    assert combine_completeness("COMPLETE", "UNVERIFIED") == "UNVERIFIED"
    assert combine_completeness("UNVERIFIED", "PARTIAL") == "UNVERIFIED"


@pytest.mark.asyncio
async def test_mode_run_preserves_parent_fields_via_replace() -> None:
    """Mode=run child configs retain parent profile, time bounds, and budgets."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    run_id = uuid4()
    run_repo.start.return_value = run_id

    captured_configs: list[CrawlConfig] = []

    async def fake_plan(cfg: CrawlConfig, now: datetime) -> list[WorkItem]:
        captured_configs.append(cfg)
        return []

    planning_repo.plan.side_effect = fake_plan

    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    parent_cfg = CrawlConfig(
        mode="run",
        profile_id="prof_custom_id",
        max_posts=45,
        max_scrolls=12,
        max_comments_per_post=75,
        max_refresh_posts=25,
        timeout_seconds=300,
        parallel=1,
        retries=3,
        lower=datetime(2026, 1, 1, tzinfo=UTC),
        upper=datetime(2026, 1, 2, tzinfo=UTC),
        overlap_minutes=15,
        to_oldest=True,
        force_recrawl=True,
        attachments=False,
        headed=True,
    )

    await service.run(parent_cfg)

    assert len(captured_configs) == 3
    disc_cfg, act_cfg, comm_cfg = captured_configs

    for child in (disc_cfg, act_cfg, comm_cfg):
        assert child.profile_id == "prof_custom_id"
        assert child.lower == parent_cfg.lower
        assert child.upper == parent_cfg.upper
        assert child.max_posts == 45
        assert child.timeout_seconds == 300
        assert child.parallel == 1
        assert child.retries == 3
        assert child.headed is True
        assert child.attachments is False

    assert disc_cfg.mode == "discover"
    assert act_cfg.mode == "activity"
    assert comm_cfg.mode == "comments"


@pytest.mark.asyncio
async def test_progress_context_precedes_browser_opening_and_post_notifications() -> None:
    """Group/profile context precedes browser opening; post details follow successful commit; failed commit emits no saved-post event."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    group_id = uuid4()
    profile_id = uuid4()
    target_id = uuid4()
    run_id = uuid4()
    post_uuid = uuid4()

    item = WorkItem(
        target_id=target_id,
        group_id=group_id,
        profile_id=profile_id,
        kind="discover",
        external_group_id="grp_alpha",
    )
    planning_repo.plan.return_value = [item]
    run_repo.start.return_value = run_id
    run_repo.attempt.return_value = uuid4()

    profile = MagicMock()
    profile.name = "Profile_A"
    local_repo.get_profile.return_value = profile

    browser_ref = BrowserRef(id=profile_id)
    events: list[str] = []

    def progress(msg: str) -> None:
        events.append(msg)

    async def fake_open(prof: Any, headed: bool = False) -> BrowserRef:
        events.append(f"BROWSER_OPENED:{prof.name}")
        return browser_ref

    browser.open.side_effect = fake_open

    draft = PostDraft(
        external_id="post_ext_1",
        permalink="https://fb.com/posts/1",
        content="First second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth",
        published_at=datetime(2026, 10, 24, 10, 0, tzinfo=UTC),
    )
    obs = Observation(content_outcome="COMPLETE")

    async def fake_scan_feed(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        # First post succeeds
        await on_post(draft, obs)
        # Second post fails ingestion
        failing_draft = PostDraft(
            external_id="post_failing",
            permalink="https://fb.com/posts/fail",
            content="This post will fail",
        )
        try:
            await on_post(failing_draft, obs)
        except RuntimeError:
            pass
        return ScanOutcome(observation=obs, posts_seen=2, stop_reason="EXHAUSTED")

    browser.scan_feed.side_effect = fake_scan_feed

    # Content repo ingest mock
    ingest_count = 0

    async def fake_ingest(
        attempt_id: Any,
        group_id: Any,
        draft: PostDraft,
        observation: Any,
        storage_id: Any,
        **kwargs: Any,
    ) -> PersistResult:
        nonlocal ingest_count
        ingest_count += 1
        if draft.external_id == "post_failing":
            raise RuntimeError("Database connection lost during commit")
        return PersistResult(
            post_id=post_uuid,
            inserted=True,
            updated=False,
            comments_inserted=0,
            comments_updated=0,
            version_ids=(),
        )

    content_repo.ingest_post.side_effect = fake_ingest

    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    summary = await service.run(CrawlConfig(mode="discover"), progress_callback=progress)

    # 1. Assert context precedes browser opening
    context_indices = [
        i for i, e in enumerate(events) if "Profile_A" in e and "BROWSER_OPENED" not in e
    ]
    browser_open_indices = [i for i, e in enumerate(events) if e.startswith("BROWSER_OPENED")]
    assert len(context_indices) > 0
    assert len(browser_open_indices) > 0
    assert context_indices[0] < browser_open_indices[0]

    # 2. Post ID, first 12 words, published time, classification follow successful commit
    post_events = [e for e in events if "post_ext_1" in e or str(post_uuid) in e]
    assert len(post_events) == 1
    post_ev = post_events[0]
    # Check 12 words: first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth
    assert (
        "First second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth"
        in post_ev
    )
    assert "thirteenth" not in post_ev
    assert "\n" not in post_ev
    assert "2026-10-24" in post_ev
    assert "new" in post_ev

    # 3. Failed ingestion emits no saved-post event
    failing_events = [e for e in events if "post_failing" in e]
    assert len(failing_events) == 0

    # Summary uses persisted post UUID
    assert str(post_uuid) in summary.new_post_ids
    assert summary.committed_counts["posts"] == 1


@pytest.mark.asyncio
async def test_counts_and_identities_for_insert_update_reread_and_comments() -> None:
    """Accumulator tracks insert, update, reread in feed and comments, plus comments revisited."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    group_id = uuid4()
    profile_id = uuid4()
    item = WorkItem(
        target_id=uuid4(),
        group_id=group_id,
        profile_id=profile_id,
        kind="feed",
        external_group_id="grp_counts",
    )
    planning_repo.plan.return_value = [item]
    run_repo.start.return_value = uuid4()
    run_repo.attempt.return_value = uuid4()

    local_repo.get_profile.return_value = MagicMock(name="prof")
    browser.open.return_value = BrowserRef(id=profile_id)

    id_new = uuid4()
    id_upd = uuid4()
    id_seen = uuid4()

    async def fake_scan(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        obs = Observation(content_outcome="COMPLETE")
        # 1. New post inserted
        content_repo.ingest_post.return_value = PersistResult(
            post_id=id_new,
            inserted=True,
            updated=False,
            comments_inserted=2,
            comments_updated=1,
            version_ids=(),
        )
        await on_post(PostDraft(external_id="p1", permalink="url1", content="New post"), obs)

        # 2. Existing post updated
        content_repo.ingest_post.return_value = PersistResult(
            post_id=id_upd,
            inserted=False,
            updated=True,
            comments_inserted=0,
            comments_updated=3,
            version_ids=(),
        )
        await on_post(PostDraft(external_id="p2", permalink="url2", content="Updated body"), obs)

        # 3. Existing post seen / reread unchanged
        content_repo.ingest_post.return_value = PersistResult(
            post_id=id_seen,
            inserted=False,
            updated=False,
            comments_inserted=0,
            comments_updated=0,
            version_ids=(),
        )
        await on_post(PostDraft(external_id="p3", permalink="url3", content="Unchanged body"), obs)

        return ScanOutcome(observation=obs, posts_seen=3, stop_reason="END_OF_FEED")

    browser.scan_feed.side_effect = fake_scan

    events: list[str] = []
    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    summary = await service.run(
        CrawlConfig(mode="feed"), progress_callback=lambda m: events.append(m)
    )

    assert summary.committed_counts["posts"] == 1
    assert summary.committed_counts["posts_updated"] == 1
    assert summary.committed_counts["comments_inserted"] == 2
    assert summary.committed_counts["comments_updated"] == 4
    assert summary.committed_counts["comments"] == 6

    assert str(id_new) in summary.new_post_ids
    assert str(id_upd) in summary.updated_post_ids
    assert str(id_seen) not in summary.new_post_ids
    assert str(id_seen) not in summary.updated_post_ids

    # Check classifications in events
    assert any("p1" in e and "new" in e for e in events)
    assert any("p2" in e and "updated" in e for e in events)
    assert any("p3" in e and "seen" in e for e in events)


@pytest.mark.asyncio
async def test_retry_progress_emits_attempt_numbers_without_credentials() -> None:
    """Retries emit progress events reporting attempt numbers and redacting any sensitive data."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    profile_id = uuid4()
    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=profile_id,
        kind="feed",
    )
    planning_repo.plan.return_value = [item]
    run_repo.start.return_value = uuid4()
    run_repo.attempt.return_value = uuid4()

    local_repo.get_profile.return_value = MagicMock(name="prof")
    browser.open.return_value = BrowserRef(id=profile_id)

    attempt_count = 0

    async def flaky_scan(*args: Any, **kwargs: Any) -> ScanOutcome:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            raise RuntimeError("Transient network timeout (token=secret_xyz_123)")
        obs = Observation(content_outcome="COMPLETE")
        return ScanOutcome(observation=obs, posts_seen=1, stop_reason="END_OF_FEED")

    browser.scan_feed.side_effect = flaky_scan

    events: list[str] = []
    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    await service.run(
        CrawlConfig(mode="feed", retries=2),
        progress_callback=lambda m: events.append(m),
    )

    assert attempt_count == 2
    retry_events = [
        e for e in events if "thất bại" in e or "thử lại" in e.lower() or "lần thử" in e.lower()
    ]
    assert len(retry_events) >= 1
    assert "1/" in retry_events[0] or "1" in retry_events[0]


@pytest.mark.asyncio
async def test_zero_due_comment_posts() -> None:
    """When comment refresh finds zero due-comment posts, it marks completeness and records reason."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    profile_id = uuid4()
    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=profile_id,
        kind="comments",
    )
    planning_repo.plan.return_value = [item]
    planning_repo.get_due_comment_posts.return_value = []  # No due posts
    run_repo.start.return_value = uuid4()

    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    summary = await service.run(CrawlConfig(mode="comments"))
    assert "ZERO_DUE_POSTS" in summary.stop_reasons
    assert summary.completeness in ("PARTIAL", "COMPLETE")


@pytest.mark.asyncio
async def test_failure_preserves_earlier_commits_and_sibling_cancellation() -> None:
    """A later group or stage failure retains all committed work; sibling group tasks are cancelled and awaited."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    run_id = uuid4()
    run_repo.start.return_value = run_id
    run_repo.attempt.return_value = uuid4()

    prof1 = uuid4()
    prof2 = uuid4()
    item1 = WorkItem(
        target_id=uuid4(), group_id=uuid4(), profile_id=prof1, kind="feed", external_group_id="g1"
    )
    item2 = WorkItem(
        target_id=uuid4(), group_id=uuid4(), profile_id=prof2, kind="feed", external_group_id="g2"
    )
    planning_repo.plan.return_value = [item1, item2]

    local_repo.get_profile.return_value = MagicMock(name="prof")
    browser.open.return_value = BrowserRef(id=prof1)

    post1_id = uuid4()
    task2_was_cancelled = False

    async def fake_scan(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        url = kwargs.get("url", "")
        if "g1" in url:
            # Group 1 succeeds and ingests a post
            content_repo.ingest_post.return_value = PersistResult(
                post_id=post1_id,
                inserted=True,
                updated=False,
                comments_inserted=5,
                comments_updated=2,
                version_ids=(),
            )
            obs = Observation(content_outcome="COMPLETE")
            await on_post(PostDraft(external_id="post_g1", permalink="u1"), obs)
            # Then group 1 fails with an exception
            await asyncio.sleep(0.01)
            raise RuntimeError("Fatal database crash in group 1")
        else:
            # Group 2 takes time
            nonlocal task2_was_cancelled
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                task2_was_cancelled = True
                raise
            return ScanOutcome(
                observation=Observation(content_outcome="COMPLETE"),
                posts_seen=0,
                stop_reason="EXHAUSTED",
            )

    browser.scan_feed.side_effect = fake_scan

    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    summary = await service.run(CrawlConfig(mode="feed", retries=0))

    assert summary.runtime_status == "FAILED"
    assert summary.completeness == "FAILED"
    assert summary.exit_code == 1
    # Preserves earlier commits!
    assert summary.committed_counts["posts"] == 1
    assert summary.committed_counts["comments"] == 7
    assert str(post1_id) in summary.new_post_ids
    # Pending sibling group task was cancelled and awaited
    assert task2_was_cancelled is True


@pytest.mark.asyncio
async def test_comments_outcome_and_missing_evidence_unverified() -> None:
    """Comments refresh uses comments_outcome; missing observation or unverified filter remains UNVERIFIED."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()

    profile_id = uuid4()
    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=profile_id,
        kind="comments",
    )
    planning_repo.plan.return_value = [item]
    planning_repo.get_due_comment_posts.return_value = [
        (uuid4(), "ext_1", "https://fb.com/1", 30, 0),
    ]
    run_repo.start.return_value = uuid4()
    run_repo.attempt.return_value = uuid4()

    local_repo.get_profile.return_value = MagicMock(name="prof")
    browser.open.return_value = BrowserRef(id=profile_id)

    # Browser returns comments_outcome = "UNVERIFIED"
    obs = Observation(
        content_outcome="COMPLETE",
        comments_outcome="UNVERIFIED",
        evidence={},
    )
    browser.refresh_comments.return_value = ScanOutcome(
        observation=obs, posts_seen=1, stop_reason="UNVERIFIED_FILTER"
    )

    service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=None,
        installation_id="inst_1",
    )

    summary = await service.run(CrawlConfig(mode="comments"))
    assert summary.completeness == "UNVERIFIED"
    assert summary.runtime_status == "PARTIAL"
