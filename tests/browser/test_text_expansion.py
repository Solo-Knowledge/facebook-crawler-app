"""Folded text is opened before it is read, and counted when it cannot be."""

from __future__ import annotations

import pytest
from playwright.async_api import BrowserContext, Page

from fbcrawler.core.adapters.browser.facebook.comment_parser import parse_comments
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from tests.browser.test_comment_target import refresh
from tests.browser.test_feed_boundaries import scan
from tests.support import comments
from tests.support.feed import feed_page, js, post

TEXT = "Nội dung giả."
BODY = "Bình luận giả 21."
OPEN = "this.previousSibling.textContent = 'Phần đầu và phần còn lại.'; this.remove();"


def folded(html: str, text: str, action: str) -> str:
    """Fold a text behind a button that runs `action` when clicked."""
    click = action.replace('"', "&quot;")
    button = f'<div role="button" onclick="{click}">Xem thêm</div>'
    return html.replace(text, f"<span>Phần đầu</span>{button}")


def later(action: str, delay_ms: int) -> str:
    return f"const run = function() {{ {action} }}; setTimeout(() => run.call(this), {delay_ms});"


def growing_first(delay_ms: int) -> str:
    """The text arrives while the button stays."""
    return later("this.previousSibling.textContent = 'Phần đầu và phần còn lại.';", delay_ms)


async def show(context: BrowserContext, html: str) -> Page:
    page = await context.new_page()
    await page.set_content(html)
    return page


@pytest.mark.parametrize("action", [later(OPEN, 1000), growing_first(1000)], ids=["gone", "grown"])
async def test_text_that_opens_late_is_read_whole(context: BrowserContext, action: str) -> None:
    page = await show(context, folded(post(1), TEXT, action))
    truncated: list[str] = []

    draft = await parse_post(page.locator("[role=article]"), truncated)

    assert draft is not None and draft.content is not None
    assert "phần còn lại" in draft.content
    assert truncated == []


async def test_button_covered_for_a_while_is_still_clicked(context: BrowserContext) -> None:
    cover = '<div id="cover" style="position: fixed; inset: 0; z-index: 9"></div>'
    page = await show(context, folded(post(1), TEXT, OPEN) + cover)
    await page.evaluate("setTimeout(() => document.getElementById('cover').remove(), 2500)")

    draft = await parse_post(page.locator("[role=article]"))

    assert draft is not None and "phần còn lại" in (draft.content or "")


async def test_text_that_never_opens_is_reported(context: BrowserContext) -> None:
    page = await show(context, folded(post(1), TEXT, "window.clicks = (window.clicks || 0) + 1"))
    truncated: list[str] = []

    for _ in range(4):
        assert await parse_post(page.locator("[role=article]"), truncated)

    assert truncated == ["1"] * 4
    # Waiting again for a dead button on every pass would eat the time of the run.
    assert await page.evaluate("window.clicks") == 2


async def test_late_comment_text_is_read_whole(context: BrowserContext) -> None:
    html = folded(comments.comment(222, 21), BODY, later(OPEN, 1000))
    page = await show(context, html)
    truncated: list[str] = []

    (draft,) = await parse_comments(page.locator("body"), "222", 10, truncated=truncated)

    assert "phần còn lại" in (draft.content or "")
    assert truncated == []


async def test_feed_counts_delivered_truncated_posts(context: BrowserContext) -> None:
    html = feed_page([folded(post(1), TEXT, ""), folded(post(2), TEXT, OPEN), post(3)])

    done = await scan(context, html)

    assert done.ids == [1, 2, 3]
    assert done.result == ("COMPLETE", "EXHAUSTED")
    assert done.outcome.observation.evidence["truncated_posts"] == 1


async def test_comment_read_counts_truncated_texts(context: BrowserContext) -> None:
    inner = comments.comment_filter() + folded(comments.comment(222, 21), BODY, "")
    html = comments.page([comments.article(222, inner + comments.comment(222, 22))])

    result = await refresh(context, html)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")
    assert result.outcome.observation.evidence["truncated_comments"] == 1


async def test_truncated_post_content_is_not_complete(context: BrowserContext) -> None:
    text = "Nội dung giả 222."
    own = comments.comment_filter() + comments.comment(222, 21)

    result = await refresh(context, comments.page([folded(comments.article(222, own), text, "")]))

    assert result.outcomes == ("PARTIAL", "COMPLETE")
    assert js(text) not in js(str(result.outcome))
