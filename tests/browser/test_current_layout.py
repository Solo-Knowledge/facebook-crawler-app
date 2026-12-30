"""The crawler must read the layout Facebook serves now, not only the older one."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from playwright.async_api import BrowserContext

from fbcrawler.core.adapters.browser.facebook import comments, feed
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from tests.support import current
from tests.support.facebook import serve

TIME = "Sunday 8 March 2026 at 15:09"  # in Vietnam
INSTANT = datetime(2026, 3, 8, 8, 9, tzinfo=UTC)


async def refresh(context: BrowserContext, html: str) -> tuple[ScanOutcome, PostDraft]:
    url = current.permalink(222)
    await serve(context, url, html)
    posts: list[PostDraft] = []

    async def on_snapshot(post: PostDraft, _: Observation) -> None:
        posts.append(post)

    config = CrawlConfig(mode="comments", max_comments_per_post=100)
    outcome = await comments.refresh_comments(context, url, config, on_snapshot, end_wait_ms=1500)
    assert len(posts) == 1
    return outcome, posts[0]


async def test_feed_gives_the_order_and_the_time_of_each_post(context: BrowserContext) -> None:
    old = [current.post(1, TIME), current.post(2, TIME)]
    new = [current.post(2, TIME), current.post(3, "Monday 9 March 2026 at 00:30"), old[0]]
    await serve(context, current.GROUP_URL, current.feed_page(old, new))
    posts: list[PostDraft] = []

    async def on_post(post: PostDraft, _: Observation) -> None:
        posts.append(post)

    outcome = await feed.scan_feed(
        context, CrawlConfig(mode="discover"), on_post, current.GROUP_URL, end_wait_ms=1000
    )

    assert outcome.observation.evidence["feed_mode_verified"] is True
    assert (outcome.observation.content_outcome, outcome.stop_reason) == ("COMPLETE", "EXHAUSTED")
    assert [post.external_id for post in posts] == ["2", "3", "1"]
    assert [post.published_at for post in posts] == [
        INSTANT,
        datetime(2026, 3, 8, 17, 30, tzinfo=UTC),
        INSTANT,
    ]


async def test_feed_time_that_stays_hidden_is_unknown(context: BrowserContext) -> None:
    await serve(context, current.GROUP_URL, current.feed_page([current.post(1, "Ai đó")], []))
    posts: list[PostDraft] = []

    async def on_post(post: PostDraft, _: Observation) -> None:
        posts.append(post)

    await feed.scan_feed(
        context, CrawlConfig(mode="activity"), on_post, current.GROUP_URL, end_wait_ms=300
    )
    assert [(post.external_id, post.time_confidence) for post in posts] == [("1", "UNKNOWN")]


async def test_comments_of_a_post_in_nested_dialogs(context: BrowserContext) -> None:
    thread = current.comment(222, 21, time="Monday 9 March 2026 at 16:20") + current.comment(
        222, 22, time="Tuesday 10 March 2026 at 07:00", reply_to=21
    )
    front = current.post(222, TIME, current.comment_filter() + thread, in_dialog=True)
    behind = '<div role="article"><div role="status" aria-label="Loading..."></div></div>'

    outcome, post = await refresh(context, current.page([behind, current.post_dialog(front)]))

    assert post.actor is not None and post.actor.name == "Người Đăng"
    assert post.content == "Nội dung giả 222."
    assert post.published_at == INSTANT
    assert [(c.external_id, c.parent_external_id) for c in post.comments] == [
        ("21", None),
        ("22", "21"),
    ]
    assert post.comments[0].published_at == datetime(2026, 3, 9, 9, 20, tzinfo=UTC)
    assert outcome.observation.evidence["comment_filter_verified"] is True
    assert outcome.observation.comments_outcome == "COMPLETE"


async def test_post_without_comments_is_identified_by_its_time_link(
    context: BrowserContext,
) -> None:
    front = current.post(222, TIME, "<div><span>No comments yet</span></div>", in_dialog=True)

    outcome, post = await refresh(context, current.page([current.post_dialog(front)]))

    assert post.actor is not None
    assert post.comments == ()
    assert outcome.observation.comments_outcome == "COMPLETE"


async def test_filter_menu_that_keeps_moving_is_tried_again(context: BrowserContext) -> None:
    thread = current.comment(222, 21, time="Monday 9 March 2026 at 16:20")
    front = current.post(
        222, TIME, current.comment_filter(unsteady_ms=2500) + thread, in_dialog=True
    )

    outcome, post = await refresh(context, current.page([current.post_dialog(front)]))

    assert len(post.comments) == 1
    assert outcome.observation.evidence["comment_filter_verified"] is True


async def test_comment_that_arrives_while_a_time_is_read_does_not_hide_a_post(
    context: BrowserContext,
) -> None:
    late = "this.insertAdjacentHTML('afterend', '<div role=article>...</div>')"
    first = current.post(1, TIME).replace(
        '<a role="link"', f'<a role="link" onmouseenter="{late}"'
    )
    posts: list[PostDraft] = []
    await serve(context, current.GROUP_URL, current.feed_page([first, current.post(2, TIME)], []))

    async def on_post(post: PostDraft, _: Observation) -> None:
        posts.append(post)

    # Without scrolling there is one pass only, so a post missed in it stays missed.
    await feed.scan_feed(
        context,
        CrawlConfig(mode="activity", max_scrolls=0),
        on_post,
        current.GROUP_URL,
        end_wait_ms=300,
    )

    assert [post.external_id for post in posts] == ["1", "2"]


@pytest.mark.parametrize(("ignored", "verified"), [(1, True), (2, False)])
async def test_sort_that_the_feed_ignores_is_tried_once_more(
    context: BrowserContext, ignored: int, verified: bool
) -> None:
    html = current.feed_page(
        [current.post(1, TIME)], [current.post(1, TIME)], ignored_loads=ignored
    )
    await serve(context, current.GROUP_URL, html)

    async def on_post(_: PostDraft, __: Observation) -> None:
        pass

    outcome = await feed.scan_feed(
        context, CrawlConfig(mode="discover"), on_post, current.GROUP_URL, end_wait_ms=600
    )

    assert outcome.observation.evidence["feed_mode_verified"] is verified
