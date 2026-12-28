"""Where a feed scan stops, and what it is allowed to claim about it."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest
from playwright.async_api import BrowserContext, Error

from fbcrawler.core.adapters.browser.facebook import feed
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from tests.support.facebook import serve
from tests.support.feed import (
    GROUP_URL,
    IN_RANGE,
    LOGIN_FORM,
    NEWER,
    OLDER,
    UNDATED,
    feed_page,
    js,
    on_first_scroll,
    post,
    switcher,
)

LOWER = datetime(2026, 6, 1, tzinfo=UTC)
UPPER = datetime(2026, 7, 1, tzinfo=UTC)
SORTS = ["Phù hợp nhất", "Bài viết mới", "Hoạt động gần đây"]


def config(mode: str = "backfill", **kwargs: object) -> CrawlConfig:
    values: dict[str, object] = {
        "max_posts": 50,
        "max_scrolls": 10,
        "lower": LOWER,
        "upper": UPPER,
    }
    return CrawlConfig(mode=mode, **(values | kwargs))  # type: ignore[arg-type]


class Scan:
    def __init__(self) -> None:
        self.posts: list[PostDraft] = []
        self.outcome: ScanOutcome

    @property
    def ids(self) -> list[int]:
        return [int(p.external_id) for p in self.posts]

    @property
    def result(self) -> tuple[str, str]:
        return self.outcome.observation.content_outcome, self.outcome.stop_reason


async def scan(
    context: BrowserContext,
    html: str,
    crawl: CrawlConfig | None = None,
    *,
    end_wait_ms: int = 300,
) -> Scan:
    await serve(context, GROUP_URL, html)
    done = Scan()

    async def on_post(draft: PostDraft, _: Observation) -> None:
        done.posts.append(draft)

    done.outcome = await feed.scan_feed(
        context, crawl or config(), on_post, GROUP_URL, end_wait_ms=end_wait_ms
    )
    assert done.outcome.posts_seen == len(done.posts)
    assert context.pages == []
    return done


def resorting_page() -> str:
    """A feed that shows other posts some time after the sort order changes."""
    script = (
        "window.onSort = name => setTimeout(() => {"
        f"  feed.innerHTML = name === 'Bài viết mới' ? {js(post(2))} : {js(post(3))};"
        "}, 600);"
    )
    return feed_page([post(1)], header=switcher("Phù hợp nhất", SORTS), script=script)


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("backfill", [2]), ("discover", [2]), ("new", [2]), ("feed", [3]), ("activity", [3])],
)
async def test_each_mode_reads_the_feed_in_its_sort_order(
    context: BrowserContext, mode: str, expected: list[int]
) -> None:
    done = await scan(context, resorting_page(), config(mode), end_wait_ms=2000)

    assert done.ids == expected
    assert done.outcome.observation.evidence["feed_mode_verified"] is True


async def test_switcher_that_keeps_another_order_is_unverified(context: BrowserContext) -> None:
    header = switcher("Phù hợp nhất", SORTS).replace(
        "document.getElementById('feed-mode-btn').textContent = item.textContent;", ""
    )

    done = await scan(context, feed_page([post(1)], header=header))

    assert done.result == ("UNVERIFIED", "EXHAUSTED")
    assert done.ids == [1]


async def test_late_switcher_is_waited_for(context: BrowserContext) -> None:
    late = js('<div id="feed-filter"><div role="button">Bài viết mới</div></div>')
    script = f"setTimeout(() => document.body.insertAdjacentHTML('afterbegin', {late}), 700);"

    done = await scan(context, feed_page([post(1)], header="", script=script))

    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_backfill_keeps_only_posts_in_range(context: BrowserContext) -> None:
    html = feed_page([post(1, NEWER), post(2), post(3, OLDER), post(4)])

    done = await scan(context, html)

    assert done.ids == [2, 4]
    assert done.result == ("COMPLETE", "EXHAUSTED")
    assert done.outcome.observation.stop_reason is None


async def test_backfill_stops_after_five_consecutive_older_posts(context: BrowserContext) -> None:
    posts = [post(i, OLDER) for i in range(1, 5)] + [post(5)]
    posts += [post(i, OLDER) for i in range(6, 11)] + [post(11)]

    done = await scan(context, feed_page(posts))

    assert done.ids == [5]
    assert done.result == ("COMPLETE", "TIME_LOWER_BOUND")


@pytest.mark.parametrize("breaker", [post(9), post(9, NEWER), post(9, UNDATED)])
async def test_backfill_count_restarts_after_a_post_that_is_not_older(
    context: BrowserContext, breaker: str
) -> None:
    posts = [post(i, OLDER) for i in range(1, 5)] + [breaker, post(5, OLDER), post(10)]

    done = await scan(context, feed_page(posts))

    assert done.ids[-1] == 10
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_backfill_does_not_count_a_reread_post_twice(context: BrowserContext) -> None:
    html = feed_page(
        [post(i, OLDER) for i in range(1, 4)],
        script=on_first_scroll(f"append({js(post(4, OLDER))})"),
    )

    done = await scan(context, html)

    assert done.result == ("COMPLETE", "EXHAUSTED")
    assert done.ids == []


async def test_backfill_ignores_pinned_old_posts_as_evidence(context: BrowserContext) -> None:
    posts = [post(i, OLDER, pinned=True) for i in range(1, 7)]
    posts += [post(i, OLDER) for i in range(7, 11)] + [post(11, OLDER, pinned=True), post(12)]

    done = await scan(context, feed_page(posts))

    assert done.ids == [12]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_backfill_keeps_undated_post_with_unknown_confidence(
    context: BrowserContext,
) -> None:
    done = await scan(context, feed_page([post(1, UNDATED)]))

    assert done.ids == [1]
    assert done.posts[0].time_confidence == "UNKNOWN"
    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize("mode", ["discover", "new"])
async def test_new_posts_modes_stop_after_five_consecutive_older_posts(
    context: BrowserContext, mode: str
) -> None:
    posts = [post(1), *(post(i, OLDER) for i in range(2, 7)), post(7)]

    done = await scan(context, feed_page(posts), config(mode))

    assert done.ids == [1]
    assert done.result == ("COMPLETE", "TIME_LOWER_BOUND")


@pytest.mark.parametrize("mode", ["discover", "new"])
async def test_one_featured_old_post_does_not_end_the_scan(
    context: BrowserContext, mode: str
) -> None:
    done = await scan(context, feed_page([post(1, OLDER), post(2), post(3)]), config(mode))

    assert done.ids == [2, 3]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_new_post_sharing_an_older_one_is_not_older(context: BrowserContext) -> None:
    shared = f'<a href="{GROUP_URL}posts/99/">{OLDER}</a></div>'
    sharing = [post(i, UNDATED).removesuffix("</div>") + shared for i in range(1, 7)]

    done = await scan(context, feed_page([*sharing, post(7)]), config("discover"))

    assert done.ids == [1, 2, 3, 4, 5, 6, 7]
    assert done.posts[0].published_at is None


async def test_discover_with_pinned_post_can_be_complete(context: BrowserContext) -> None:
    posts = [post(1, OLDER, pinned=True), post(2), post(3, UNDATED)]
    posts += [post(i, OLDER) for i in range(4, 9)]

    done = await scan(context, feed_page(posts), config("discover"))

    assert done.ids == [1, 2, 3]
    assert done.result == ("COMPLETE", "TIME_LOWER_BOUND")


async def test_activity_order_gives_no_time_bound(context: BrowserContext) -> None:
    html = feed_page(
        [post(1, OLDER), post(2, NEWER), post(3)], header=switcher("Hoạt động gần đây")
    )

    done = await scan(context, html, config("activity"))

    assert done.ids == [1, 3]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_slow_feed_is_not_reported_as_exhausted(context: BrowserContext) -> None:
    html = feed_page([post(1)], script=on_first_scroll(f"append({js(post(2))})", delay_ms=2000))

    done = await scan(context, html, end_wait_ms=5000)

    assert done.ids == [1, 2]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_initially_slow_feed_is_waited_for(context: BrowserContext) -> None:
    html = feed_page(script=f"setTimeout(() => append({js(post(1))}), 1500);")

    done = await scan(context, html, config(max_scrolls=0), end_wait_ms=5000)

    assert done.ids == [1]
    assert done.result == ("PARTIAL", "SCROLL_BUDGET")


async def test_batch_replacing_posts_without_growth_is_read(context: BrowserContext) -> None:
    html = feed_page([post(1)], script=on_first_scroll(f"feed.innerHTML = {js(post(2))}"))

    done = await scan(context, html)

    assert done.ids == [1, 2]


async def test_endless_spinner_is_bounded_by_the_scroll_budget(context: BrowserContext) -> None:
    script = "setInterval(() => append('<div style=\"height: 4000px\">...</div>'), 100);"

    done = await scan(context, feed_page([post(1)], script=script), config(max_scrolls=3))

    assert done.result == ("PARTIAL", "SCROLL_BUDGET")


@pytest.mark.parametrize("delay_ms", [0, 150])
async def test_logout_while_scrolling_is_failed(context: BrowserContext, delay_ms: int) -> None:
    replace = f"document.body.innerHTML = {js(LOGIN_FORM)}"
    html = feed_page([post(1)], script=on_first_scroll(replace, delay_ms=delay_ms))

    done = await scan(context, html, end_wait_ms=600)

    assert done.result == ("FAILED", "LOGIN_REQUIRED")
    assert done.ids == [1]


async def test_redirect_to_checkpoint_while_scrolling_is_failed(context: BrowserContext) -> None:
    checkpoint = "https://www.facebook.com/checkpoint/1/"
    await serve(context, checkpoint, "<p>check</p>")
    html = feed_page([post(1)], script=on_first_scroll(f"location.href = {js(checkpoint)}"))

    done = await scan(context, html)

    assert done.result == ("FAILED", "CHALLENGED")
    assert done.ids == [1]


async def test_empty_feed_is_failed(context: BrowserContext) -> None:
    done = await scan(context, feed_page())

    assert done.result == ("FAILED", "ZERO_POSTS_EXTRACTED")


async def test_only_out_of_range_posts_is_not_an_empty_feed(context: BrowserContext) -> None:
    done = await scan(context, feed_page([post(1, NEWER)]))

    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_post_budget_hit_exactly(context: BrowserContext) -> None:
    done = await scan(context, feed_page([post(1), post(2)]), config(max_posts=2))

    assert done.result == ("PARTIAL", "POST_BUDGET")
    assert done.ids == [1, 2]


async def test_unopenable_page_is_failed(context: BrowserContext) -> None:
    await serve(context, GROUP_URL, feed_page())

    async def on_post(_: PostDraft, __: Observation) -> None:
        raise AssertionError("no post expected")

    outcome = await feed.scan_feed(context, config(), on_post, GROUP_URL + "missing")

    assert outcome.stop_reason == "NAVIGATION_FAILED"
    assert outcome.observation.content_outcome == "FAILED"
    assert outcome.observation.stop_reason == "NAVIGATION_FAILED"
    assert outcome.observation.evidence == {"error": "Error"}
    assert context.pages == []


async def test_unreadable_page_state_is_failed(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(_: object) -> None:
        raise Error("kept navigating")

    monkeypatch.setattr(feed, "detect_page_state", fail)

    done = await scan(context, feed_page([post(1)]))

    assert done.result == ("FAILED", "PAGE_STATE_UNREADABLE")


async def test_caller_errors_are_not_swallowed(context: BrowserContext) -> None:
    await serve(context, GROUP_URL, feed_page([post(1, IN_RANGE)]))

    async def on_post(_: PostDraft, __: Observation) -> None:
        raise Error("from the caller")

    with pytest.raises(Error, match="from the caller"):
        await feed.scan_feed(context, config(), on_post, GROUP_URL, end_wait_ms=300)
    assert context.pages == []


def reloading_page(on_sort: str, *, header: str | None = None) -> str:
    """A feed in the wrong order until `on_sort` reacts to the chosen one."""
    return feed_page(
        [post(1)],
        header=header or switcher("Phù hợp nhất", SORTS),
        script=f"window.onSort = () => {{ {on_sort} }};",
    )


async def test_reload_later_than_the_wait_is_not_verified(context: BrowserContext) -> None:
    html = reloading_page(f"setTimeout(() => feed.innerHTML = {js(post(2))}, 2500)")

    done = await scan(context, html, end_wait_ms=1000)

    assert done.outcome.observation.content_outcome == "UNVERIFIED"
    assert done.outcome.observation.evidence["feed_mode_verified"] is False


async def test_post_added_to_the_old_order_is_not_a_reload(context: BrowserContext) -> None:
    html = reloading_page(
        f"setTimeout(() => append({js(post(2))}), 100);"
        f"setTimeout(() => feed.innerHTML = {js(post(3))}, 2500);"
    )

    done = await scan(context, html, end_wait_ms=5000)

    assert done.ids == [3]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_unrelated_menu_button_does_not_verify_the_sort(context: BrowserContext) -> None:
    other = js('<button aria-haspopup="menu">Tùy chọn</button>')
    html = reloading_page(
        "document.getElementById('feed-filter').remove();"
        f"document.body.insertAdjacentHTML('afterbegin', {other});"
        f"feed.innerHTML = {js(post(2))};"
    )

    done = await scan(context, html)

    assert done.result == ("UNVERIFIED", "EXHAUSTED")


@pytest.mark.parametrize("label", ["3 bài viết mới", "3 new posts"])
async def test_button_counting_new_posts_is_not_the_sort(
    context: BrowserContext, label: str
) -> None:
    header = f'<button aria-haspopup="menu">{label}</button>'

    done = await scan(context, feed_page([post(1)], header=header))

    assert done.result == ("UNVERIFIED", "EXHAUSTED")


@pytest.mark.parametrize("label", ["Sắp xếp theo: Bài viết mới", "Sort by New posts"])
async def test_switcher_label_may_carry_a_sort_prefix(context: BrowserContext, label: str) -> None:
    done = await scan(context, feed_page([post(1)], header=switcher(label)))

    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize(
    ("header", "raise_after"),
    [("", 1.0), (switcher("Phù hợp nhất", SORTS), 1.5)],
    ids=["looking-for-switcher", "waiting-for-reload"],
)
async def test_cancellation_interrupts_sort_selection(
    context: BrowserContext, header: str, raise_after: float
) -> None:
    await serve(context, GROUP_URL, feed_page([post(1)], header=header))
    # The cancellation is due `raise_after` after the feed is on screen, however long the
    # navigation took. A wait that does not ask `check_active` notices it much later.
    due: float | None = None
    noticed: list[float] = []

    def check_active() -> None:
        nonlocal due
        if due is None:
            if not any(page.url == GROUP_URL for page in context.pages):
                return
            due = time.monotonic() + raise_after
        if time.monotonic() > due:
            noticed.append(time.monotonic())
            raise RuntimeError("cancelled")

    async def on_post(_: PostDraft, __: Observation) -> None:
        pass

    with pytest.raises(RuntimeError, match="cancelled"):
        await feed.scan_feed(
            context, config(), on_post, GROUP_URL, check_active, end_wait_ms=10_000
        )
    assert due is not None and noticed[0] - due < 1.2
    assert context.pages == []


async def test_post_skipped_by_a_removed_node_is_read_before_exhaustion(
    context: BrowserContext,
) -> None:
    await serve(context, GROUP_URL, feed_page([post(1), post(2), post(3)]))
    delivered: list[str] = []

    async def on_post(draft: PostDraft, _: Observation) -> None:
        delivered.append(draft.external_id)
        if draft.external_id == "1":
            await context.pages[0].evaluate("document.querySelector('[role=article]').remove()")

    outcome = await feed.scan_feed(context, config(), on_post, GROUP_URL, end_wait_ms=300)

    assert sorted(delivered) == ["1", "2", "3"]
    assert outcome.stop_reason == "EXHAUSTED"


def unparsed(text: str, extra: str = "") -> str:
    """An article with a story but no permalink, as ads are."""
    return (
        f'<div role="article"><div data-ad-rendering-role="story_message">{text}</div>'
        f"{extra}</div>"
    )


COMMENT = (
    '<div role="article" aria-label="Bình luận của ai đó">'
    '<div data-ad-rendering-role="story_message">bình luận giả</div></div>'
)


async def test_unreadable_posts_are_counted_once_and_do_not_block_complete(
    context: BrowserContext,
) -> None:
    readable = post(1).removesuffix("</div>") + COMMENT + "</div>"
    later = js(f'<a href="{GROUP_URL}posts/2/">{IN_RANGE}</a>')
    html = feed_page(
        [readable, unparsed("quảng cáo một", COMMENT), unparsed("tải chậm")],
        script=on_first_scroll(
            f"feed.lastElementChild.insertAdjacentHTML('beforeend', {later});append({js(post(3))})"
        ),
    )

    done = await scan(context, html)

    assert done.ids == [1, 3, 2] or done.ids == [1, 2, 3]
    assert done.outcome.observation.evidence["unreadable_posts"] == 1
    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize(
    "sabotage",
    [
        "window.scrollTo = () => { throw new Error('no scroll'); };",
        "document.querySelectorAll = () => { throw new Error('no snapshot'); };",
    ],
    ids=["scroll", "snapshot"],
)
async def test_no_evidence_of_the_end_is_not_exhaustion(
    context: BrowserContext, sabotage: str
) -> None:
    done = await scan(context, feed_page([post(1)], script=sabotage))

    assert done.result == ("FAILED", "PAGE_STATE_UNREADABLE")
    assert done.ids == [1]


@pytest.mark.parametrize(
    "also",
    ["", f"append({js(post(4))});"],
    ids=["removal", "removal-and-append"],
)
async def test_one_old_post_leaving_is_not_a_reload(context: BrowserContext, also: str) -> None:
    html = feed_page(
        [post(1), post(2), post(3, OLDER)],
        header=switcher("Phù hợp nhất", SORTS),
        script=(
            "window.onSort = () => {"
            f"setTimeout(() => {{ feed.firstElementChild.remove(); {also} }}, 100);"
            f"setTimeout(() => feed.innerHTML = {js(post(5) + post(6))}, 2500);"
            "};"
        ),
    )

    done = await scan(context, html, config("discover"), end_wait_ms=5000)

    assert done.ids == [5, 6]
    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize(
    "change",
    [
        f"feed.insertAdjacentHTML('afterbegin', {js(post(9))})",
        "feed.append(feed.firstElementChild)",
    ],
    ids=["new-post-on-top", "reordered"],
)
async def test_change_of_order_is_a_reload(context: BrowserContext, change: str) -> None:
    html = feed_page(
        [post(1), post(2)],
        header=switcher("Phù hợp nhất", SORTS),
        script=f"window.onSort = () => {{ {change} }};",
    )

    # The order changes at once; the wait is long only for a loaded machine.
    done = await scan(context, html, end_wait_ms=3000)

    assert done.result == ("COMPLETE", "EXHAUSTED")


SKELETON = '<div role="article" style="height: 40px">...</div>'


@pytest.mark.parametrize(
    "change",
    [f"feed.innerHTML = {js(SKELETON)}", f"append({js(post(1))})"],
    ids=["other-skeletons", "posts-beside-skeletons"],
)
async def test_skeletons_need_real_posts_in_their_place(
    context: BrowserContext, change: str
) -> None:
    html = feed_page(
        [SKELETON],
        header=switcher("Phù hợp nhất", SORTS),
        script=f"window.onSort = () => {{ {change} }};",
    )

    done = await scan(context, html)

    assert done.outcome.observation.evidence["feed_mode_verified"] is False


async def test_skeletons_replaced_by_posts_are_a_reload(context: BrowserContext) -> None:
    html = feed_page(
        [SKELETON],
        header=switcher("Phù hợp nhất", SORTS),
        script=f"window.onSort = () => {{ feed.innerHTML = {js(post(1))} }};",
    )

    done = await scan(context, html)

    assert done.result == ("COMPLETE", "EXHAUSTED")


async def scan_removing_first_node(
    context: BrowserContext, posts: list[str], crawl: CrawlConfig
) -> tuple[list[int], ScanOutcome]:
    """Scan while the first article leaves the page as the first post is handled."""
    await serve(context, GROUP_URL, feed_page(posts))
    delivered: list[int] = []

    async def on_post(draft: PostDraft, _: Observation) -> None:
        delivered.append(int(draft.external_id))
        if draft.external_id == "1":
            await context.pages[0].evaluate("document.querySelector('[role=article]').remove()")

    outcome = await feed.scan_feed(context, crawl, on_post, GROUP_URL, end_wait_ms=300)
    assert outcome.posts_seen == len(delivered)
    return delivered, outcome


async def test_discover_reads_skipped_posts_before_stopping(context: BrowserContext) -> None:
    posts = [post(1), post(2), post(3), *(post(i, OLDER) for i in range(4, 10)), post(10)]

    delivered, outcome = await scan_removing_first_node(context, posts, config("discover"))

    assert sorted(delivered) == [1, 2, 3]
    assert outcome.stop_reason == "TIME_LOWER_BOUND"
    assert outcome.observation.content_outcome == "COMPLETE"


async def test_backfill_reads_skipped_posts_before_stopping(context: BrowserContext) -> None:
    posts = [post(1), post(2)] + [post(i, OLDER) for i in range(3, 9)] + [post(9)]

    delivered, outcome = await scan_removing_first_node(context, posts, config())

    assert sorted(delivered) == [1, 2]
    assert outcome.stop_reason == "TIME_LOWER_BOUND"


async def test_post_budget_also_bounds_the_reread_before_stopping(
    context: BrowserContext,
) -> None:
    posts = [post(1), post(2), post(3), *(post(i, OLDER) for i in range(4, 9))]

    delivered, outcome = await scan_removing_first_node(
        context, posts, config("discover", max_posts=2)
    )

    assert len(delivered) == 2
    assert outcome.stop_reason == "POST_BUDGET"


async def test_delivered_post_is_never_counted_as_unreadable(context: BrowserContext) -> None:
    await serve(context, GROUP_URL, feed_page([post(1)]))

    async def on_post(_: PostDraft, __: Observation) -> None:
        await context.pages[0].evaluate("document.querySelector('[role=article] a').remove()")

    outcome = await feed.scan_feed(context, config(), on_post, GROUP_URL, end_wait_ms=300)

    assert outcome.observation.evidence["unreadable_posts"] == 0


async def test_sort_is_switched_only_after_the_default_posts_arrive(
    context: BrowserContext,
) -> None:
    # The skeletons give way to the old order by themselves; the new order takes longer.
    html = feed_page(
        [SKELETON],
        header=switcher("Phù hợp nhất", SORTS),
        script=(
            f"setTimeout(() => feed.innerHTML = {js(post(1))}, 500);"
            f"window.onSort = () => setTimeout(() => feed.innerHTML = {js(post(2))}, 2000);"
        ),
    )

    done = await scan(context, html, end_wait_ms=5000)

    assert done.ids == [2]
    assert done.result == ("COMPLETE", "EXHAUSTED")
