"""Browser integration tests for comment refresh with measured completeness."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.profiles import BrowserRef, Profile
from tests.support.facebook import serve

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"
PAGINATION_URL = "https://www.facebook.com/groups/testgroup/posts/5000000000001/"
POST_URL = "https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/"


async def _serve_fixture(runtime: BrowserRuntime, ref: BrowserRef, url: str, name: str) -> None:
    html = (FIXTURES_PAGES / name).read_text(encoding="utf-8")
    await serve(runtime.get_context(ref), url, html)


@pytest.mark.asyncio
async def test_refresh_comments_exhausted_complete(tmp_path: Path) -> None:
    """Comment refresh switches to All comments, unfolds replies and pagination, reporting COMPLETE."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-comment-scanner",
        account_id=None,
        session_status="READY",
        relative_path="comment_scan_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        await _serve_fixture(runtime, ref, PAGINATION_URL, "comments_pagination.html")
        snapshots: list[PostDraft] = []
        observations: list[Observation] = []

        async def _on_snapshot(post: PostDraft, obs: Observation) -> None:
            snapshots.append(post)
            observations.append(obs)

        config = CrawlConfig(
            mode="refresh",
            max_comments_per_post=100,
        )

        outcome: ScanOutcome = await runtime.refresh_comments(
            ref=ref,
            permalink=PAGINATION_URL,
            config=config,
            on_snapshot=_on_snapshot,
            end_wait_ms=600,
        )

        assert outcome.observation.comments_outcome == "COMPLETE"
        assert len(snapshots) == 1
        draft = snapshots[0]
        # 5 total comments including replies: 501 (root), 502 (reply), 503 (root), 504 (reply), 505 (reply)
        comment_ids = {c.external_id for c in draft.comments}
        assert len(comment_ids) == 5
        assert "501" in comment_ids
        assert "502" in comment_ids
        assert "503" in comment_ids
        assert "504" in comment_ids
        assert "505" in comment_ids

        # Verify parent external IDs
        by_id = {c.external_id: c for c in draft.comments}
        assert by_id["502"].parent_external_id == "501"
        assert by_id["504"].parent_external_id == "503"
        assert by_id["505"].parent_external_id == "503"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_refresh_comments_budget_partial(tmp_path: Path) -> None:
    """Comment refresh stops at max_comments_per_post (including replies) and yields PARTIAL."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-comment-budget",
        account_id=None,
        session_status="READY",
        relative_path="comment_budget_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        await _serve_fixture(runtime, ref, PAGINATION_URL, "comments_pagination.html")
        snapshots: list[PostDraft] = []

        async def _on_snapshot(post: PostDraft, obs: Observation) -> None:
            snapshots.append(post)

        # Budget of 2 comments: will not unfold all 5
        config = CrawlConfig(
            mode="refresh",
            max_comments_per_post=2,
        )

        outcome = await runtime.refresh_comments(
            ref=ref,
            permalink=PAGINATION_URL,
            config=config,
            on_snapshot=_on_snapshot,
            end_wait_ms=600,
        )

        assert outcome.observation.comments_outcome == "PARTIAL"
        assert outcome.stop_reason == "COMMENT_BUDGET"
        assert len(snapshots) == 1
        assert len(snapshots[0].comments) <= 2
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_refresh_comments_missing_filter_unverified(tmp_path: Path) -> None:
    """Comment refresh without verifiable All comments switcher yields UNVERIFIED."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-comment-unverified",
        account_id=None,
        session_status="READY",
        relative_path="comment_unverified_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        await _serve_fixture(runtime, ref, POST_URL, "post.html")
        snapshots: list[PostDraft] = []

        async def _on_snapshot(post: PostDraft, obs: Observation) -> None:
            snapshots.append(post)

        config = CrawlConfig(
            mode="refresh",
            max_comments_per_post=100,
        )

        # post.html has nested comments but NO comment ranking switcher dropdown
        outcome = await runtime.refresh_comments(
            ref=ref,
            permalink=POST_URL,
            config=config,
            on_snapshot=_on_snapshot,
            end_wait_ms=600,
        )

        assert outcome.observation.comments_outcome == "UNVERIFIED"
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_refresh_comments_cancellation(tmp_path: Path) -> None:
    """Comment refresh aborts cleanly when check_active signals cancellation."""
    paths = Paths.create(tmp_path)

    def _cancel() -> None:
        raise RuntimeError("Comment refresh cancelled")

    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-comment-cancel",
        account_id=None,
        session_status="READY",
        relative_path="comment_cancel_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        await _serve_fixture(runtime, ref, PAGINATION_URL, "comments_pagination.html")

        async def _on_snapshot(post: PostDraft, obs: Observation) -> None:
            pass

        config = CrawlConfig(mode="refresh")

        with pytest.raises(RuntimeError, match="Comment refresh cancelled"):
            await runtime.refresh_comments(
                ref=ref,
                permalink=PAGINATION_URL,
                config=config,
                on_snapshot=_on_snapshot,
                check_active=_cancel,
            )
    finally:
        await runtime.close(ref)
