"""A feed that empties the posts off screen loses none of them silently."""

from __future__ import annotations

import pytest
from playwright.async_api import BrowserContext

from tests.browser.test_feed_boundaries import config, scan
from tests.browser.test_loading import FETCH
from tests.support.feed import (
    OLDER,
    VIRTUALIZED,
    feed_page,
    js,
    on_first_scroll,
    post,
    tall_ad,
    tall_posts,
)

DRAW_NOW = "draw();"
EMPTY = '<div role="article" style="height: 500px"></div>'


async def test_ordinary_virtualized_feed_is_complete(context: BrowserContext) -> None:
    more = on_first_scroll(f"append({js(''.join(tall_posts(15)[12:]))})", delay_ms=200)

    html = feed_page(tall_posts(12), script=VIRTUALIZED + more)
    done = await scan(context, html, end_wait_ms=1000)

    assert sorted(done.ids) == list(range(1, 16))
    assert done.result == ("COMPLETE", "EXHAUSTED")
    assert done.outcome.observation.evidence["unrendered_posts"] == 0


@pytest.mark.parametrize("ad", [7, 10])
async def test_posts_emptied_while_reading_are_not_lost(context: BrowserContext, ad: int) -> None:
    posts = tall_posts(12)
    posts[ad] = tall_ad()

    done = await scan(context, feed_page(posts, script=VIRTUALIZED), end_wait_ms=1000)

    assert sorted(done.ids) == [i for i in range(1, 13) if i != ad + 1]
    assert done.result == ("COMPLETE", "EXHAUSTED")
    assert done.outcome.observation.evidence["unreadable_posts"] == 1


async def test_posts_never_rendered_so_far_are_read_in_order(context: BrowserContext) -> None:
    done = await scan(context, feed_page(tall_posts(12), script=VIRTUALIZED + DRAW_NOW))

    assert done.ids == list(range(1, 13))
    assert done.result == ("COMPLETE", "EXHAUSTED")


async def test_post_that_is_never_rendered_is_partial(context: BrowserContext) -> None:
    done = await scan(context, feed_page([post(1), EMPTY, post(2)]))

    assert done.ids == [1, 2]
    assert done.result == ("PARTIAL", "POSTS_NOT_RENDERED")
    assert done.outcome.observation.evidence["unrendered_posts"] == 1


async def test_emptied_post_that_was_read_does_not_matter(context: BrowserContext) -> None:
    posts = tall_posts(12)
    posts[0] = posts[0].replace("<div ", '<div data-dead="1" ', 1)

    done = await scan(context, feed_page(posts, script=VIRTUALIZED))

    assert len(done.ids) == 12
    assert done.result == ("COMPLETE", "EXHAUSTED")


@pytest.mark.parametrize("above", [True, False])
async def test_only_empty_posts_above_the_time_bound_matter(
    context: BrowserContext, above: bool
) -> None:
    older = [post(i, OLDER) for i in range(2, 7)]
    posts = [post(1), EMPTY, *older] if above else [post(1), *older, EMPTY]

    done = await scan(context, feed_page(posts), config("discover"))

    assert done.ids == [1]
    expected = ("PARTIAL", "POSTS_NOT_RENDERED") if above else ("COMPLETE", "TIME_LOWER_BOUND")
    assert done.result == expected


@pytest.mark.parametrize("ad", [None, 7, 10])
async def test_old_posts_rendered_again_do_not_clear_a_failed_load(
    context: BrowserContext, ad: int | None
) -> None:
    posts = tall_posts(12)
    if ad is not None:
        posts[ad] = tall_ad()
    script = VIRTUALIZED + (
        "let failed = false; window.addEventListener('scroll', () => {"
        "  if (failed || innerHeight + scrollY < document.body.scrollHeight - 100) return;"
        f"  failed = true; setTimeout(() => {FETCH}, 300);"
        "});"
    )

    done = await scan(context, feed_page(posts, script=script), end_wait_ms=1000)

    assert done.result == ("PARTIAL", "FEED_LOAD_FAILED")
    assert len(done.ids) == (12 if ad is None else 11)


async def test_batch_after_a_failure_clears_it_in_a_virtualized_feed(
    context: BrowserContext,
) -> None:
    batch = js("".join(tall_posts(15)[12:]))
    retry = f"{FETCH}.catch(() => setTimeout(() => append({batch}), 300))"
    posts = tall_posts(12)
    posts[10] = tall_ad()

    html = feed_page(posts, script=VIRTUALIZED + on_first_scroll(retry))
    done = await scan(context, html, end_wait_ms=2000)

    assert {13, 14, 15} <= set(done.ids)
    assert done.result == ("COMPLETE", "EXHAUSTED")
