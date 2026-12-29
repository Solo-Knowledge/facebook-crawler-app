"""A feed or a list of comments that is still loading, or failed to, is not complete."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

import pytest
from playwright.async_api import BrowserContext, Error, Route

from tests.browser.test_comment_target import refresh
from tests.browser.test_feed_boundaries import scan
from tests.support.comments import article, comment, comment_filter, page, permalink
from tests.support.facebook import serve
from tests.support.feed import GROUP_URL, feed_page, js, on_first_scroll, post

GRAPHQL = "https://www.facebook.com/api/graphql/"
FETCH = f"fetch({js(GRAPHQL)}, {{method: 'POST'}})"
SPINNER = '<div id="spinner" role="progressbar">Đang tải</div>'
BUSY = '<div id="spinner" aria-busy="true">Đang tải</div>'
SKELETON = '<div id="spinner" role="article" aria-busy="true">...</div>'
STOP_SPINNER = "document.getElementById('spinner').remove();"


def after_feed(html: str) -> str:
    return f"feed.insertAdjacentHTML('afterend', {js(html)});"


async def answer_graphql(context: BrowserContext, url: str, status: int) -> None:
    """Give graphql requests this status; without it, `serve` makes them fail."""
    await serve(context, url, "")

    async def answer(route: Route) -> None:
        await route.fulfill(status=status, body="{}")

    await context.route("**/graphql/**", answer)


@pytest.mark.parametrize("loader", [SPINNER, BUSY, SKELETON], ids=["bar", "busy", "skeleton"])
async def test_visible_loader_extends_the_wait(context: BrowserContext, loader: str) -> None:
    script = after_feed(loader) + on_first_scroll(
        f"{STOP_SPINNER} append({js(post(2))})", delay_ms=2500
    )

    done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=1000)

    assert done.ids == [1, 2]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_posts_may_follow_shortly_after_their_loader(context: BrowserContext) -> None:
    script = after_feed(SPINNER) + on_first_scroll(
        f"{STOP_SPINNER} setTimeout(() => append({js(post(2))}), 500)", delay_ms=2000
    )

    done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=1500)

    assert done.ids == [1, 2]


@pytest.mark.parametrize("place", [after_feed(SPINNER), f"append({js(BUSY)});"])
async def test_loader_that_never_ends_is_partial(context: BrowserContext, place: str) -> None:
    done = await scan(context, feed_page([post(1)], script=place))

    assert done.ids == [1]
    assert done.result == ("PARTIAL", "FEED_STILL_LOADING")
    assert done.outcome.observation.stop_reason == "FEED_STILL_LOADING"


@pytest.mark.parametrize(
    "script",
    [
        f"feed.firstElementChild.insertAdjacentHTML('beforeend', {js(SPINNER)});",
        f"feed.insertAdjacentHTML('beforebegin', {js(SPINNER)});",
        after_feed(f'<div style="display: none">{SPINNER}</div>'),
        after_feed('<div aria-busy="false">Xong</div>'),
    ],
    ids=["in-a-post", "before-the-feed", "hidden", "not-busy"],
)
async def test_loaders_of_other_things_do_not_block_complete(
    context: BrowserContext, script: str
) -> None:
    done = await scan(context, feed_page([post(1)], script=script))

    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_failed_load_with_a_loader_left_is_partial(context: BrowserContext) -> None:
    script = after_feed(SPINNER) + on_first_scroll(FETCH)

    done = await scan(context, feed_page([post(1)], script=script))

    assert done.ids == [1]
    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_load_answered_with_an_error_is_partial(
    context: BrowserContext, status: int
) -> None:
    await answer_graphql(context, GROUP_URL, status)

    done = await scan(context, feed_page([post(1)], script=on_first_scroll(FETCH)))

    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")


async def test_load_failing_right_after_a_batch_is_partial(context: BrowserContext) -> None:
    script = on_first_scroll(f"append({js(post(2))}); {FETCH}")

    done = await scan(context, feed_page([post(1)], script=script))

    assert done.ids == [1, 2]
    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")


async def test_error_text_is_not_growth(context: BrowserContext) -> None:
    error = after_feed('<div style="height: 4000px">Đã xảy ra lỗi</div>')
    script = on_first_scroll(f"{FETCH}.catch(() => setTimeout(() => {{ {error} }}, 100))")

    done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=1000)

    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")


async def test_posts_arriving_after_a_failed_load_clear_it(context: BrowserContext) -> None:
    retry = f"setTimeout(() => append({js(post(2))}), 500)"
    script = on_first_scroll(f"{FETCH}.catch(() => {retry})")

    done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=2000)

    assert done.ids == [1, 2]
    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize(
    "request_script",
    [
        f"const c = new AbortController(); fetch({js(GRAPHQL)}, {{signal: c.signal}}); c.abort()",
        "fetch('/ajax/bz')",
        "fetch('https://graphql.example.com/graphql')",
        f"new Image().src = {js(GRAPHQL)}",
    ],
    ids=["cancelled", "other-path", "other-host", "image"],
)
async def test_other_failed_requests_are_ignored(
    context: BrowserContext, request_script: str
) -> None:
    script = on_first_scroll(request_script)

    done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=600)

    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize("status", [200, 404])
async def test_other_answers_are_not_failures(context: BrowserContext, status: int) -> None:
    await answer_graphql(context, GROUP_URL, status)

    done = await scan(context, feed_page([post(1)], script=on_first_scroll(FETCH)))

    assert done.result == ("COMPLETE", "EXHAUSTED")


COMMENTED = article(222, comment_filter() + comment(222, 21))


async def test_failed_comment_load_is_partial(context: BrowserContext) -> None:
    result = await refresh(context, page([COMMENTED], script=f"{FETCH};"))

    assert result.ids == {"21"}
    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "COMMENTS_LOAD_FAILED"


async def test_comment_load_answered_with_an_error_is_partial(context: BrowserContext) -> None:
    await answer_graphql(context, permalink(222), 500)

    result = await refresh(context, page([COMMENTED], script=f"{FETCH};"))

    assert result.outcome.stop_reason == "COMMENTS_LOAD_FAILED"


async def test_comments_arriving_after_a_failed_load_clear_it(context: BrowserContext) -> None:
    add = f"document.querySelector('[role=article]').insertAdjacentHTML('beforeend', {js(comment(222, 22))})"
    script = f"{FETCH}.catch(() => setTimeout(() => {add}, 800));"

    result = await refresh(context, page([COMMENTED], script=script), wait_ms=2000)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


@contextlib.asynccontextmanager
async def slow_graphql(
    context: BrowserContext, url: str, delay: float | None, status: int = 200
) -> AsyncIterator[None]:
    """Answer graphql requests only after `delay` seconds, or not at all."""
    await serve(context, url, "")
    leaving = asyncio.Event()

    async def answer(route: Route) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(leaving.wait(), delay)
        with contextlib.suppress(Error):
            await route.fulfill(status=status, body="{}")

    await context.route("**/graphql/**", answer)
    try:
        yield
    finally:
        leaving.set()


ADD_POST = on_first_scroll(f"{FETCH}.then(() => append({js(post(2))}))")


async def test_slow_reply_that_brings_a_post_is_waited_for(context: BrowserContext) -> None:
    async with slow_graphql(context, GROUP_URL, 2):
        done = await scan(context, feed_page([post(1)], script=ADD_POST), end_wait_ms=1000)

    assert done.ids == [1, 2]
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_slow_reply_without_posts_is_the_end(context: BrowserContext) -> None:
    script = on_first_scroll(FETCH)
    async with slow_graphql(context, GROUP_URL, 1.5):
        done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=600)

    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_reply_that_never_comes_is_partial(context: BrowserContext) -> None:
    async with slow_graphql(context, GROUP_URL, None):
        done = await scan(context, feed_page([post(1)], script=ADD_POST))

    assert done.ids == [1]
    assert done.result == ("PARTIAL", "FEED_STILL_LOADING")


async def test_late_refusal_is_a_failed_load(context: BrowserContext) -> None:
    script = on_first_scroll(FETCH)
    async with slow_graphql(context, GROUP_URL, 2, status=429):
        done = await scan(context, feed_page([post(1)], script=script), end_wait_ms=1000)

    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")


async def test_unanswered_request_from_long_ago_does_not_matter(context: BrowserContext) -> None:
    # One that stays open, as for notifications, sent long before the end of the feed.
    batch = f"let n = 2; window.addEventListener('scroll', () => n < 5 && append({js(post(9))}"
    batch += (
        f".replace('posts/9/', `posts/${{n++}}/`) + {js('<div style="height: 4000px"></div>')}))"
    )
    async with slow_graphql(context, GROUP_URL, None):
        html = feed_page([post(1)], script=f"{FETCH}; {batch};")
        done = await scan(context, html, end_wait_ms=1000)

    assert done.ids == [1, 2, 3, 4]
    assert done.result == ("COMPLETE", "EXHAUSTED")


def adding_comment(html: str) -> str:
    return f"document.querySelector('[role=article]').insertAdjacentHTML('beforeend', {js(html)})"


SLOW_COMMENT = f"{FETCH}.then(() => {{ {adding_comment(comment(222, 22))} }});"


@pytest.mark.parametrize(
    ("delay", "status", "ids", "outcome", "reason"),
    [
        (4, 200, {"21", "22"}, "COMPLETE", "EXHAUSTED"),
        (None, 200, {"21"}, "PARTIAL", "COMMENTS_STILL_LOADING"),
        (4, 429, {"21"}, "PARTIAL", "COMMENTS_LOAD_FAILED"),
    ],
)
async def test_unanswered_comment_load_is_waited_for(
    context: BrowserContext,
    delay: float | None,
    status: int,
    ids: set[str],
    outcome: str,
    reason: str,
) -> None:
    script = SLOW_COMMENT if status == 200 else f"{FETCH};"
    async with slow_graphql(context, permalink(222), delay, status):
        result = await refresh(context, page([COMMENTED], script=script), wait_ms=1000)

    assert result.ids == ids
    assert (result.outcomes[1], result.outcome.stop_reason) == (outcome, reason)


async def test_expand_button_with_a_slow_reply_is_waited_for(context: BrowserContext) -> None:
    more = '<button onclick="load(this)">Xem thêm bình luận</button>'
    script = f"function load(button) {{ button.remove(); {SLOW_COMMENT} }}"
    html = page([article(222, comment_filter() + comment(222, 21) + more)], script=script)
    async with slow_graphql(context, permalink(222), 2):
        result = await refresh(context, html, wait_ms=1000)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")
