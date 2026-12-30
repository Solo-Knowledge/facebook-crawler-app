"""Switch a post to the unfiltered list of comments."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.page_helpers import (
    choose_menu_item,
    label_title,
    ticks,
)

_ALL_COMMENTS = ("tất cả bình luận", "all comments")
_FILTERS = (*_ALL_COMMENTS, "phù hợp nhất", "most relevant", "mới nhất", "newest")
_BUTTONS = '[role="button"], button'
_SWITCH_WAIT_MS = 1500


async def _find_filter(scope: Locator) -> tuple[Locator, str] | None:
    """Return the comment filter switcher with its current choice."""
    for button in await scope.locator(_BUTTONS).all():
        if await button.is_visible():
            title = label_title(await button.inner_text(timeout=1000)).lower()
            if title in _FILTERS:
                return button, title
    return None


async def has_filter(scope: Locator) -> bool:
    return await _find_filter(scope) is not None


def _is_all(title: str) -> bool:
    return title.lower() in _ALL_COMMENTS


async def _shows_all(scope: Locator) -> bool:
    """Whether the switcher names all comments; the post may be drawn again meanwhile."""
    with contextlib.suppress(PlaywrightError):
        found = await _find_filter(scope)
        return found is not None and found[1] in _ALL_COMMENTS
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
        if await choose_menu_item(scope.page, _is_all, check_active):
            async for _ in ticks(_SWITCH_WAIT_MS, check_active):
                if await _shows_all(scope):
                    return True
    return False
