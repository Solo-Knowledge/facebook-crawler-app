"""Small helpers for reading a Facebook page while it keeps changing."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from typing import TypedDict

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

POLL_MS = 250
ARTICLES = '[aria-posinset], div[role="article"]'
_CLOSE_BUTTONS = (
    'div[role="dialog"] [aria-label="Close"], div[role="dialog"] [aria-label="Đóng"]',
    'div[role="dialog"] button:has-text("Close"), div[role="dialog"] button:has-text("Đóng")',
    (
        'div[aria-modal="true"] button:has-text("Not Now"), '
        'div[aria-modal="true"] button:has-text("Để sau")'
    ),
)
_HOLDS_JS = """(button, keep) =>
    !!button.closest('[role="dialog"], [aria-modal="true"]')?.querySelector(keep)"""
_SNAPSHOT_JS = """selector => {
    const articles = Array.from(document.querySelectorAll(selector));
    const ids = articles.flatMap(article => Array.from(article.querySelectorAll('a[href]'))
        .map(a => /(?:(?:posts|permalink)\\/|story_fbid=)(\\d+)/.exec(a.getAttribute('href')))
        .filter(Boolean)
        .map(match => match[1]));
    const stories = articles.filter(article => article.querySelector(
        '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]')).length;
    return {ids, stories, articles: articles.length, height: document.body.scrollHeight};
}"""


class Snapshot(TypedDict):
    ids: list[str]
    stories: int
    articles: int
    height: int


async def snapshot(page: Page) -> Snapshot | None:
    """Describe what the feed holds now; None while the page cannot be read."""
    try:
        found: Snapshot = await page.evaluate(_SNAPSHOT_JS, ARTICLES)
    except PlaywrightError:
        return None
    return found


async def ticks(timeout_ms: int, check_active: Callable[[], None]) -> AsyncIterator[None]:
    """Yield at once and then every poll interval until `timeout_ms` has passed."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while True:
        check_active()
        yield
        remaining = deadline - loop.time()
        if remaining <= 0:
            return
        await asyncio.sleep(min(POLL_MS / 1000, remaining))


async def dismiss_dialogs(page: Page, keep: str | None = None) -> None:
    """Close unexpected dialogs or interstitials, except those holding a `keep` element."""
    with contextlib.suppress(PlaywrightError):
        for selector in _CLOSE_BUTTONS:
            for button in await page.locator(selector).all():
                if keep and await button.evaluate(_HOLDS_JS, keep):
                    continue
                if await button.is_visible():
                    await button.click(timeout=1000)
                # Without `keep` only the first match of each kind is tried.
                if not keep:
                    break
