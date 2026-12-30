"""Small helpers for reading a Facebook page while it keeps changing."""

from __future__ import annotations

import asyncio
import contextlib
import unicodedata
from collections.abc import AsyncIterator, Callable
from typing import TypedDict

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

POLL_MS = 250
# Facebook ends some labels with characters that do not show.
_INVISIBLE = dict.fromkeys(map(ord, "\ufeff\u200b\u200e\u200f\u2060"))
_MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"], [role="option"]'
_MENU_WAIT_MS = 5000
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
_PIN_ATTRIBUTE = "data-fbc-pin"
_PIN_JS = """(elements, name) => elements.map(element => {
    if (!element.hasAttribute(name)) {
        window.fbcPins = (window.fbcPins || 0) + 1;
        element.setAttribute(name, window.fbcPins);
    }
    return element.getAttribute(name);
})"""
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


async def pin(elements: Locator) -> list[Locator]:
    """Return a locator for each element that stays with it.

    One that counts elements leads to another as soon as any before it comes or goes, and
    scrolling or hovering is enough for that. Counting is still better than reading nothing
    when the page does not let itself be marked.
    """
    try:
        pins: list[str] = await elements.evaluate_all(_PIN_JS, _PIN_ATTRIBUTE)
    except PlaywrightError:
        return await elements.all()
    return [elements.page.locator(f'[{_PIN_ATTRIBUTE}="{number}"]') for number in pins]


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


def visible_text(label: str) -> str:
    """Return a label the way a person reads it."""
    return unicodedata.normalize("NFC", label).translate(_INVISIBLE).strip()


def label_title(label: str) -> str:
    """Return the first line of a label; later lines only describe it."""
    return visible_text(label).partition("\n")[0].strip()


async def choose_menu_item(
    page: Page, wanted: Callable[[str], bool], check_active: Callable[[], None]
) -> bool:
    """Click the menu item whose title is wanted; the menu may render anywhere on the page.

    A menu that has just opened can still move or be drawn again, so a click that fails is
    tried again.
    """
    async for _ in ticks(_MENU_WAIT_MS, check_active):
        with contextlib.suppress(PlaywrightError):
            for item in await page.locator(_MENU_ITEMS).all():
                if await item.is_visible() and wanted(
                    label_title(await item.inner_text(timeout=1000))
                ):
                    await item.click(timeout=1500)
                    return True
    return False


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
