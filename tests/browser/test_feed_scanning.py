"""Browser integration tests for feed scanning with measured completeness."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.profiles import Profile

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_feed_scanning_verified_new_posts(tmp_path: Path) -> None:
    """Feed scanner switches to New posts mode, scrolls, and reports COMPLETE upon exhaustion."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-feed-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_scan_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []
        observations: list[Observation] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)
            observations.append(obs)

        config = CrawlConfig(
            mode="discover",
            group_ids=("testgroup",),
            max_posts=10,
            max_scrolls=5,
        )

        outcome: ScanOutcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_new_posts.html").as_uri(),
        )

        assert outcome.observation.content_outcome == "COMPLETE"
        assert outcome.posts_seen >= 3
        assert len(discovered) == outcome.posts_seen
        assert outcome.observation.evidence.get("feed_mode_verified") is True
        # Check first post details
        post_ids = [p.external_id for p in discovered]
        assert "1000000000001" in post_ids
        assert "1000000000002" in post_ids
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_verified_activity(tmp_path: Path) -> None:
    """Feed scanner switches to Recent activity mode in English locale."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-activity-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_activity_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)

        config = CrawlConfig(
            mode="activity",
            group_ids=("activitygroup",),
            max_posts=10,
            max_scrolls=5,
        )

        outcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_activity.html").as_uri(),
        )

        assert outcome.observation.evidence.get("feed_mode_verified") is True
        assert outcome.posts_seen == 2
        assert len(discovered) == 2
        assert discovered[0].external_id == "2000000000001"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_missing_switcher_unverified(tmp_path: Path) -> None:
    """Missing feed mode switcher yields UNVERIFIED outcome."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-unverified-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_unverified_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)

        config = CrawlConfig(
            mode="discover",
            group_ids=("unverifiedgroup",),
            max_posts=10,
            max_scrolls=5,
        )

        outcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_unverified.html").as_uri(),
        )

        assert outcome.observation.content_outcome == "UNVERIFIED"
        assert outcome.observation.evidence.get("feed_mode_verified") is False
        assert outcome.posts_seen >= 1
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_scroll_budget_partial(tmp_path: Path) -> None:
    """Reaching max_scrolls before end evidence yields PARTIAL and SCROLL_BUDGET."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-budget-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_budget_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)

        # max_scrolls=0 means scan initial view only without scrolling to bottom
        config = CrawlConfig(
            mode="discover",
            group_ids=("testgroup",),
            max_posts=10,
            max_scrolls=0,
        )

        outcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_new_posts.html").as_uri(),
        )

        assert outcome.observation.content_outcome == "PARTIAL"
        assert outcome.stop_reason == "SCROLL_BUDGET"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_post_budget(tmp_path: Path) -> None:
    """Scan stops cleanly when max_posts is reached."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-post-budget-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_post_budget_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)

        config = CrawlConfig(
            mode="discover",
            group_ids=("testgroup",),
            max_posts=2,
            max_scrolls=5,
        )

        outcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_new_posts.html").as_uri(),
        )

        assert outcome.posts_seen == 2
        assert len(discovered) == 2
        assert outcome.stop_reason == "POST_BUDGET"
        assert outcome.observation.content_outcome == "PARTIAL"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_scroll_budget_1_without_end_evidence(tmp_path: Path) -> None:
    """Scroll budget 1 without end evidence yields PARTIAL and SCROLL_BUDGET."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-scroll-budget-1",
        account_id=None,
        session_status="READY",
        relative_path="feed_scroll_1_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[PostDraft] = []

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            discovered.append(post)

        # max_scrolls=1 bounds scanning before infinite feed exhaustion
        config = CrawlConfig(
            mode="discover",
            group_ids=("testgroup",),
            max_posts=50,
            max_scrolls=1,
        )

        outcome = await runtime.scan_feed(
            ref=ref,
            config=config,
            on_post=_on_post,
            end_wait_ms=300,
            url=(FIXTURES_PAGES / "feed_new_posts.html").as_uri(),
        )

        assert outcome.stop_reason == "SCROLL_BUDGET"
        assert outcome.observation.content_outcome == "PARTIAL"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_feed_scanning_cancellation(tmp_path: Path) -> None:
    """Scan aborts cooperatively when check_active signals cancellation."""
    paths = Paths.create(tmp_path)

    def check_active() -> None:
        raise RuntimeError("Operation cancelled by user")

    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-cancel-scanner",
        account_id=None,
        session_status="READY",
        relative_path="feed_cancel_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:

        async def _on_post(post: PostDraft, obs: Observation) -> None:
            pass

        config = CrawlConfig(mode="discover", group_ids=("testgroup",))

        with pytest.raises(RuntimeError, match="Operation cancelled"):
            await runtime.scan_feed(
                ref=ref,
                config=config,
                on_post=_on_post,
                check_active=check_active,
                end_wait_ms=300,
                url=(FIXTURES_PAGES / "feed_new_posts.html").as_uri(),
            )
    finally:
        await runtime.close(ref)
