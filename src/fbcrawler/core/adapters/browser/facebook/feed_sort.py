"""Put a group feed in the wanted sort order and prove that it happened."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import JSHandle, Locator, Page

from fbcrawler.core.adapters.browser.facebook.page_helpers import (
    ARTICLES,
    choose_menu_item,
    dismiss_dialogs,
    label_title,
    snapshot,
    ticks,
    visible_text,
)

NEW_POSTS = ("Bài viết mới", "New posts")
RECENT_ACTIVITY = ("Hoạt động gần đây", "Recent activity")
_MOST_RELEVANT = ("Phù hợp nhất", "Most relevant")
_SORTS = (NEW_POSTS, RECENT_ACTIVITY, _MOST_RELEVANT)
# A switcher may introduce the name of the sort, but never says anything else around it.
_SORT_PREFIX = r"(?:(?:sắp xếp theo|sort by)\s*:?\s*)?"
# The switcher can also say what it is for on a line of its own, above the name of the sort.
_CAPTION = re.compile(r"(?:sort\b[^\n]*\bby|sắp xếp[^\n]*)\s*:?\s*\n", re.IGNORECASE)
_SWITCHER_WAIT_MS = 3000
_SWITCH_WAIT_MS = 1500
_SWITCHER = (
    '#feed-filter [role="button"], '
    '[role="region"][aria-label*="Sắp xếp" i] [role="button"], '
    '[role="region"][aria-label*="Sort" i] [role="button"], '
    # In the feed, but not in a post.
    '[role="feed"] > :not([aria-posinset], :has([aria-posinset])) '
    '[role="button"][aria-haspopup], '
    'button[aria-haspopup="menu"], '
    "#feed-mode-btn"
)
_ARTICLE_NODES_JS = "selector => Array.from(document.querySelectorAll(selector))"
_ALL_DETACHED_JS = "nodes => nodes.length > 0 && nodes.every(node => !node.isConnected)"


def _names(label: str, sort: tuple[str, ...]) -> bool:
    """Whether the first line of a label is the sort; later lines only describe it."""
    title = label_title(label)
    return any(re.fullmatch(_SORT_PREFIX + name, title, re.IGNORECASE) for name in sort)


def _shows(label: str, sort: tuple[str, ...]) -> bool:
    """Whether the label of a switcher names the sort, under its caption if it has one."""
    return _names(label, sort) or _names(_CAPTION.sub("", visible_text(label), count=1), sort)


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
                if any(_shows(label, sort) for sort in _SORTS):
                    return button, label
                fallback = fallback or (button, label)
    return fallback


async def _switcher_shows(
    page: Page, sort: tuple[str, ...], check_active: Callable[[], None]
) -> bool:
    """Whether a label names the wanted sort after switching."""
    async for _ in ticks(_SWITCH_WAIT_MS, check_active):
        found = await _find_switcher(page, 0, check_active)
        if found and _shows(found[1], sort):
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


async def _select_once(
    page: Page, sort: tuple[str, ...], reload_wait_ms: int, check_active: Callable[[], None]
) -> bool | None:
    """Try to sort the feed; None if the switcher took the sort but the feed did not."""
    await dismiss_dialogs(page)
    found = await _find_switcher(page, _SWITCHER_WAIT_MS, check_active)
    if found is None:
        return False
    switcher, label = found
    if _shows(label, sort):
        return True
    with contextlib.suppress(PlaywrightError):
        old_nodes = await page.evaluate_handle(_ARTICLE_NODES_JS, ARTICLES)
        before = await snapshot(page)
        await switcher.click(timeout=2000)
        if await choose_menu_item(
            page, lambda title: _names(title, sort), check_active
        ) and await _switcher_shows(page, sort, check_active):
            old_ids = before["ids"] if before else []
            if await _wait_for_reload(page, old_nodes, old_ids, reload_wait_ms, check_active):
                return True
            return None
    return False


async def select_sort(
    page: Page, sort: tuple[str, ...], reload_wait_ms: int, check_active: Callable[[], None]
) -> bool:
    """Put the feed in the wanted order; True only if that could be verified.

    Now and then Facebook renames the switcher and leaves the feed as it was, so then the
    page is loaded again for one more try.
    """
    sorted_now = await _select_once(page, sort, reload_wait_ms, check_active)
    if sorted_now is None:
        with contextlib.suppress(PlaywrightError):
            await page.reload(wait_until="domcontentloaded")
            async for _ in ticks(reload_wait_ms, check_active):
                now = await snapshot(page)
                if now and now["ids"]:
                    break
            sorted_now = await _select_once(page, sort, reload_wait_ms, check_active)
    return sorted_now is True
