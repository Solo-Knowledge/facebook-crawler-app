"""Switch a post to the unfiltered list of comments."""

from __future__ import annotations

import contextlib
import unicodedata
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from fbcrawler.core.adapters.browser.facebook.page_helpers import ticks

_ALL_COMMENTS = ("tất cả bình luận", "all comments")
_FILTERS = (*_ALL_COMMENTS, "phù hợp nhất", "most relevant", "mới nhất", "newest")
_BUTTONS = '[role="button"], button'
_MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"], [role="option"]'
_MENU_WAIT_MS = 1500


def _title(label: str) -> str:
    """Return the first line of a label; later lines only describe it."""
    return unicodedata.normalize("NFC", label).strip().partition("\n")[0].strip().lower()


async def _find_filter(scope: Locator) -> tuple[Locator, str] | None:
    """Return the comment filter switcher with its current choice."""
    for button in await scope.locator(_BUTTONS).all():
        if await button.is_visible():
            title = _title(await button.inner_text(timeout=1000))
            if title in _FILTERS:
                return button, title
    return None


async def has_filter(scope: Locator) -> bool:
    return await _find_filter(scope) is not None


async def _choose_all(page: Page, check_active: Callable[[], None]) -> bool:
    """Click the menu item for all comments; the menu may render anywhere on the page."""
    async for _ in ticks(_MENU_WAIT_MS, check_active):
        for item in await page.locator(_MENU_ITEMS).all():
            if not await item.is_visible():
                continue
            if _title(await item.inner_text(timeout=1000)) in _ALL_COMMENTS:
                await item.click(timeout=1500)
                return True
    return False


async def select_all_comments(scope: Locator, check_active: Callable[[], None]) -> bool:
    """Switch to all comments; True only if the switcher shows that choice."""
    with contextlib.suppress(PlaywrightError):
        found = await _find_filter(scope)
        if found is None:
            return False
        button, title = found
        if title in _ALL_COMMENTS:
            return True
        await button.click(timeout=2000)
        if await _choose_all(scope.page, check_active):
            async for _ in ticks(_MENU_WAIT_MS, check_active):
                found = await _find_filter(scope)
                if found and found[1] in _ALL_COMMENTS:
                    return True
    return False
