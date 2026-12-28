"""Show all comments of a post: choose the unfiltered list, then open what is folded."""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from fbcrawler.core.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    comment_flags,
)
from fbcrawler.core.adapters.browser.facebook.comment_target import POST_CONTENT
from fbcrawler.core.adapters.browser.facebook.page_helpers import dismiss_dialogs, ticks

_ALL_COMMENTS = ("tất cả bình luận", "all comments")
_FILTERS = (*_ALL_COMMENTS, "phù hợp nhất", "most relevant", "mới nhất", "newest")
_BUTTONS = '[role="button"], button'
_MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"], [role="option"]'
# Folded comments only: the bare words for "reply" also name the action under each comment.
_EXPAND = re.compile(
    r"xem thêm bình luận|xem các bình luận trước|view (more|previous) comments"
    r"|xem .*(câu trả lời|phản hồi)|view .*repl(y|ies)"
    r"|\d+\s+(câu trả lời|phản hồi|repl(y|ies))",
    re.IGNORECASE,
)
# Not \b: in the browser it does not see a word boundary before a Vietnamese letter.
_COLLAPSE = re.compile(r"(^|\s)(ẩn|hide)(\s|$)", re.IGNORECASE)
_MAX_EXPANSIONS = 20
_MAX_STALLS = 3
_MENU_WAIT_MS = 1500
# Comments count as loaded once nothing changed for this many polls.
_QUIET_TICKS = 4


def _title(label: str) -> str:
    """Return the first line of a label; later lines only describe it."""
    return unicodedata.normalize("NFC", label).strip().partition("\n")[0].strip().lower()


async def count_comments(scope: Locator) -> int:
    """Count the comments and replies on screen."""
    return sum(await comment_flags(scope.locator(COMMENT_SELECTOR)))


async def is_loading(scope: Locator) -> bool:
    return await scope.locator('[role="progressbar"]:visible').count() > 0


async def settle(scope: Locator, wait_ms: int, check_active: Callable[[], None]) -> None:
    """Wait, for at most `wait_ms`, for the comments to stop loading and changing."""
    last, quiet = -1, 0
    async for _ in ticks(wait_ms, check_active):
        count = await count_comments(scope)
        busy = await is_loading(scope)
        quiet = quiet + 1 if count == last and not busy else 0
        last = count
        if quiet >= _QUIET_TICKS:
            return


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


async def _expand_button(scope: Locator) -> Locator | None:
    """Return the first visible control that unfolds comments or replies."""
    buttons = scope.locator(_BUTTONS).filter(has_text=_EXPAND).filter(has_not_text=_COLLAPSE)
    for button in await buttons.all():
        if await button.is_visible():
            return button
    return None


async def _click_and_wait(
    scope: Locator, button: Locator, wait_ms: int, check_active: Callable[[], None]
) -> bool:
    """Click an expand button; True if comments arrived or the button went away."""
    before = await count_comments(scope)
    handle = await button.element_handle(timeout=1000)
    await handle.click(timeout=1500)
    gone_ticks = 0
    async for _ in ticks(wait_ms, check_active):
        if await count_comments(scope) > before:
            return True
        # The comments may follow a little after their button has gone.
        if not await handle.is_visible() and not await is_loading(scope):
            gone_ticks += 1
            if gone_ticks > _QUIET_TICKS:
                return True
    return gone_ticks > 0


async def expand_comments(
    scope: Locator, limit: int, wait_ms: int, check_active: Callable[[], None]
) -> str:
    """Unfold comments until none are folded or a budget is spent; return why it stopped."""
    stalls = 0
    for _ in range(_MAX_EXPANSIONS):
        check_active()
        await dismiss_dialogs(scope.page, keep=POST_CONTENT)
        if await count_comments(scope) >= limit:
            return "COMMENT_BUDGET"
        button = await _expand_button(scope)
        if button is None or stalls >= _MAX_STALLS:
            break
        progressed = False
        with contextlib.suppress(PlaywrightError):
            progressed = await _click_and_wait(scope, button, wait_ms, check_active)
        stalls = 0 if progressed else stalls + 1
    if await count_comments(scope) >= limit:
        return "COMMENT_BUDGET"
    return "EXPAND_BUDGET" if await _expand_button(scope) else "EXHAUSTED"
