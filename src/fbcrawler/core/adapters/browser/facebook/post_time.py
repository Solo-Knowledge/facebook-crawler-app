"""Read the time of a post, which Facebook shows whole only while the pointer is on it.

The time on screen is scrambled: its letters are out of order, among others that are hidden.
Its link also gets the address of the post only under the pointer.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from fbcrawler.core.adapters.browser.facebook.comment_parser import COMMENT_SELECTOR
from fbcrawler.core.adapters.browser.facebook.page_helpers import ticks
from fbcrawler.core.domain.time_range import parse_time

# On a link that was hovered: the time it told, or nothing, and the address it had then.
# An article that is reused for another post gets another address.
TIME_ATTRIBUTE = "data-fbc-time"
_ADDRESS_ATTRIBUTE = "data-fbc-time-of"
_HOVER_TIMEOUT_MS = 1500
_TOOLTIP_WAIT_MS = 1500
_TOOLTIP = '[role="tooltip"]:visible'

# The label of a link: the time it told under the pointer, or else what it says.
LINK_LABEL_JS = f"""(link => {{
    const address = new URL(link.getAttribute('href') || '', 'https://www.facebook.com').pathname;
    return (link.getAttribute('{_ADDRESS_ATTRIBUTE}') === address
            && link.getAttribute('{TIME_ATTRIBUTE}'))
        || link.getAttribute('aria-label') || link.textContent?.trim() || '';
}})"""
# The index of the scrambled time link of the post itself, unless it was hovered before.
_FIND_JS = f"""(links, [root, comments]) => {{
    const index = links.findIndex(link => {{
        const owner = link.closest(comments);
        if (owner && owner !== root && root.contains(owner)) return false;
        const href = link.getAttribute('href');
        return (href.startsWith('?') && href.includes('__cft__'))
            || link.textContent.includes('\\u034f');
    }});
    if (index < 0) return -1;
    const address = new URL(links[index].getAttribute('href'), 'https://www.facebook.com').pathname;
    return links[index].getAttribute('{_ADDRESS_ATTRIBUTE}') === address ? -1 : index;
}}"""
_REMEMBER_JS = f"""(link, time) => {{
    const address = new URL(link.getAttribute('href') || '', 'https://www.facebook.com').pathname;
    link.setAttribute('{TIME_ATTRIBUTE}', time);
    link.setAttribute('{_ADDRESS_ATTRIBUTE}', address);
}}"""


async def _tooltip_time(page: Page) -> str:
    """Return the text of the tooltip that tells a time; other tooltips do not count."""
    async for _ in ticks(_TOOLTIP_WAIT_MS, lambda: None):
        for text in await page.locator(_TOOLTIP).all_inner_texts():
            if parse_time(text, datetime.now(UTC)).confidence == "HIGH":
                return text.strip()
    return ""


async def _pointer_away(page: Page) -> bool:
    """Take the pointer off everything; False if an earlier tooltip stays."""
    await page.mouse.move(0, 0)
    async for _ in ticks(_TOOLTIP_WAIT_MS, lambda: None):
        if not await page.locator(_TOOLTIP).count():
            return True
    return False


async def reveal_time(article: Locator) -> bool:
    """Hover the scrambled time of the post and keep what it tells on its link.

    True if the link was hovered, so that the post is worth parsing again. A link is hovered
    once only, whether it told a time or not.
    """
    with contextlib.suppress(PlaywrightError):
        root = await article.element_handle(timeout=1000)
        links = article.locator("a[href]")
        index: int = await links.evaluate_all(_FIND_JS, [root, COMMENT_SELECTOR])
        if index < 0:
            return False
        link = await links.nth(index).element_handle(timeout=1000)
        time = ""
        with contextlib.suppress(PlaywrightError):
            if await _pointer_away(article.page):
                await link.hover(timeout=_HOVER_TIMEOUT_MS)
                time = await _tooltip_time(article.page)
        await link.evaluate(_REMEMBER_JS, time)
        return True
    return False
