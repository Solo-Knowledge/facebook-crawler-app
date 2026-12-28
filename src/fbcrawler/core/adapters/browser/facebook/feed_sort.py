"""Put a group feed in the wanted sort order and prove that it happened."""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import JSHandle, Locator, Page

from fbcrawler.core.adapters.browser.facebook.page_helpers import (
    ARTICLES,
    dismiss_dialogs,
    snapshot,
    ticks,
)

NEW_POSTS = ("Bài viết mới", "New posts")
RECENT_ACTIVITY = ("Hoạt động gần đây", "Recent activity")
_MOST_RELEVANT = ("Phù hợp nhất", "Most relevant")
_SORTS = (NEW_POSTS, RECENT_ACTIVITY, _MOST_RELEVANT)
# A switcher may introduce the name of the sort, but never says anything else around it.
_SORT_PREFIX = r"(?:(?:sắp xếp theo|sort by)\s*:?\s*)?"
_SWITCHER_WAIT_MS = 3000
_MENU_WAIT_MS = 1500
_SWITCHER = (
    '#feed-filter [role="button"], '
    '[role="region"][aria-label*="Sắp xếp" i] [role="button"], '
    '[role="region"][aria-label*="Sort" i] [role="button"], '
    'button[aria-haspopup="menu"], '
    "#feed-mode-btn"
)
_MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"], [role="option"]'
_ARTICLE_NODES_JS = "selector => Array.from(document.querySelectorAll(selector))"
_ALL_DETACHED_JS = "nodes => nodes.length > 0 && nodes.every(node => !node.isConnected)"


def _names(label: str, sort: tuple[str, ...]) -> bool:
    """Whether the first line of a label is the sort; later lines only describe it."""
    title = unicodedata.normalize("NFC", label).strip().partition("\n")[0].strip()
    return any(re.fullmatch(_SORT_PREFIX + name, title, re.IGNORECASE) for name in sort)


async def _find_switcher(
    page: Page, wait_ms: int, check_active: Callable[[], None]
) -> tuple[Locator, str] | None:
    """Return the sort switcher with its label, waiting up to `wait_ms` for it.

    A button naming a known sort wins; other menu buttons are a last resort.
    """
    fallback: tuple[Locator, str] | None = None
    async for _ in ticks(wait_ms, check_active):
        fallback = None
        with contextlib.suppress(PlaywrightError):
            for button in await page.locator(_SWITCHER).all():
                if not await button.is_visible():
                    continue
                label = await button.inner_text(timeout=1000)
                if any(_names(label, sort) for sort in _SORTS):
                    return button, label
                fallback = fallback or (button, label)
    return fallback


async def _choose_menu_item(
    page: Page, sort: tuple[str, ...], check_active: Callable[[], None]
) -> bool:
    """Click the menu item of the sort, waiting for the menu to appear."""
    async for _ in ticks(_MENU_WAIT_MS, check_active):
        for item in await page.locator(_MENU_ITEMS).all():
            if await item.is_visible() and _names(await item.inner_text(timeout=1000), sort):
                await item.click(timeout=1500)
                return True
    return False


async def _switcher_shows(
    page: Page, sort: tuple[str, ...], check_active: Callable[[], None]
) -> bool:
    """Whether a label names the wanted sort after switching."""
    async for _ in ticks(_MENU_WAIT_MS, check_active):
        found = await _find_switcher(page, 0, check_active)
        if found and _names(found[1], sort):
            return True
    return False


def _reordered(old: list[str], new: list[str]) -> bool:
    """Whether the new ids cannot be the old order with posts removed or added at the end."""
    before, after = dict.fromkeys(old), dict.fromkeys(new)
    survivors = [post_id for post_id in before if post_id in after]
    return bool(after) and (not survivors or list(after)[: len(survivors)] != survivors)


async def _wait_for_reload(
    page: Page,
    old_nodes: JSHandle,
    old_ids: list[str],
    timeout_ms: int,
    check_active: Callable[[], None],
) -> bool:
    """Wait for proof that the posts on screen are those of the new order."""
    async for _ in ticks(timeout_ms, check_active):
        now = await snapshot(page)
        if now is None or not now["articles"]:
            continue
        detached = False
        with contextlib.suppress(PlaywrightError):
            detached = await page.evaluate(_ALL_DETACHED_JS, old_nodes)
        if old_ids:
            if detached or _reordered(old_ids, now["ids"]):
                return True
        # Only placeholders were on screen: real posts have to have taken their place.
        elif detached and (now["ids"] or now["stories"]):
            return True
    return False


async def select_sort(
    page: Page, sort: tuple[str, ...], reload_wait_ms: int, check_active: Callable[[], None]
) -> bool:
    """Put the feed in the wanted order; True only if that could be verified."""
    await dismiss_dialogs(page)
    found = await _find_switcher(page, _SWITCHER_WAIT_MS, check_active)
    if found is None:
        return False
    switcher, label = found
    if _names(label, sort):
        return True
    with contextlib.suppress(PlaywrightError):
        old_nodes = await page.evaluate_handle(_ARTICLE_NODES_JS, ARTICLES)
        before = await snapshot(page)
        await switcher.click(timeout=2000)
        if await _choose_menu_item(page, sort, check_active) and await _switcher_shows(
            page, sort, check_active
        ):
            old_ids = before["ids"] if before else []
            return await _wait_for_reload(page, old_nodes, old_ids, reload_wait_ms, check_active)
    return False
