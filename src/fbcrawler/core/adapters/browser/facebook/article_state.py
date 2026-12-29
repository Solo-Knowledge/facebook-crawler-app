"""Track which feed articles were read; Facebook empties those far from the screen."""

from __future__ import annotations

import asyncio

from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.loading import HELD_ATTRIBUTE
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES

# On articles whose content was seen; holds the id of the post, if it has one.
_READ_ATTRIBUTE = "data-fbc-read"
_TRIES_ATTRIBUTE = "data-fbc-render-tries"
_MAX_TRIES = 2
_RENDER_WAIT_SECONDS = 2.0
_POLL_SECONDS = 0.1
_HELPERS_JS = """
    const loader = '[role="progressbar"], [aria-busy="true"]';
    const outermost = article => !article.parentElement?.closest(articles);
    const empty = article => !article.querySelector('a[href], '
            + '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]')
        && (!article.textContent.trim() || article.matches(loader)
            || !!article.querySelector(loader));
"""
# The post may have left the article since it was read, or another may be in its place.
_MARK_POST_JS = """(article, [read, held, id]) => {
    if (!article.innerHTML.includes(id)) return false;
    article.setAttribute(read, id);
    return !article.hasAttribute(held);
}"""
_BRING_JS = f"""([article], [articles, read, tries, limit]) => {{
    {_HELPERS_JS}
    if (!article || !outermost(article) || article.hasAttribute(read)) return false;
    if (!empty(article)) {{
        article.setAttribute(read, '');
        return false;
    }}
    const tried = Number(article.getAttribute(tries) || 0);
    if (tried >= limit || !article.checkVisibility()) return false;
    article.setAttribute(tries, tried + 1);
    article.scrollIntoView({{block: 'center'}});
    return true;
}}"""
_FILLED_JS = f"""([article], articles) => {{
    {_HELPERS_JS}
    return !!article && !empty(article);
}}"""
_UNREAD_JS = """(found, [articles, read, stopper, end]) => {
    const stop = found.findIndex(article => stopper && article.getAttribute(read) === stopper);
    return found.slice(0, stop >= 0 ? stop : end ?? undefined)
        .filter(article => !article.parentElement?.closest(articles)
            && !article.hasAttribute(read) && article.checkVisibility()).length;
}"""


async def mark_post(article: Locator, post_id: str) -> bool:
    """Mark the article as read; True if it came after the last failed load."""
    is_new: bool = await article.evaluate(
        _MARK_POST_JS, [_READ_ATTRIBUTE, HELD_ATTRIBUTE, post_id]
    )
    return is_new


async def bring_into_view(article: Locator) -> bool:
    """Scroll to an article that is empty and was never read; False for any other.

    One that holds something else than a post is marked as read.
    """
    brought: bool = await article.evaluate_all(
        _BRING_JS, [ARTICLES, _READ_ATTRIBUTE, _TRIES_ATTRIBUTE, _MAX_TRIES]
    )
    return brought


async def wait_until_filled(article: Locator) -> bool:
    """Wait briefly for the content of an article that was brought into view."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _RENDER_WAIT_SECONDS
    while not await article.evaluate_all(_FILLED_JS, ARTICLES):
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(_POLL_SECONDS)
    return True


async def count_unread(articles: Locator, stopper: tuple[str, int] | None) -> int:
    """Count the articles whose content was never seen.

    `stopper` is the id and index of the post to stop at, if not at the end of the feed.
    """
    post_id, index = stopper or (None, None)
    count: int = await articles.evaluate_all(
        _UNREAD_JS, [ARTICLES, _READ_ATTRIBUTE, post_id, index]
    )
    return count
