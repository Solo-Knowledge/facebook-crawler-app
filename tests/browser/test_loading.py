"""A feed or a list of comments that is still loading, or failed to, is not complete."""

from __future__ import annotations

import pytest
from playwright.async_api import BrowserContext, Route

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
