"""Find the post of a permalink and the part of the page that belongs to it."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from fbcrawler.core.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    comment_flags,
)
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES, ticks
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from fbcrawler.core.domain.observations import PostDraft

# What a dialog has to hold to be a post's own dialog rather than an interstitial.
POST_CONTENT = (
    f"{COMMENT_SELECTOR}, [aria-posinset], #comments-container, "
    '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"], '
    '[role="region"][aria-label*="bình luận" i], [role="region"][aria-label*="comments" i]'
)
_SCOPE_ATTRIBUTE = "data-fbc-scope"
# A post unit is an outermost article, or a feed item that has no article inside.
_OUTERMOST_JS = """elements => elements.map(element =>
    element.matches('div[role="article"]')
        ? !element.parentElement.closest('div[role="article"]')
        : !element.querySelector('div[role="article"]'))"""


@dataclass(frozen=True)
class Target:
    """What could be found of the wanted post."""

    post: PostDraft | None
    # Where its comments may be read; None if nothing on the page can be tied to the post.
    scope: Locator | None


@dataclass(frozen=True)
class _Unit:
    element: Locator
    post: PostDraft | None


async def _post_units(root: Page | Locator) -> list[_Unit]:
    """Return the posts under `root`, parsed where possible; comments are not posts."""
    elements = root.locator(ARTICLES)
    outermost: list[bool] = await elements.evaluate_all(_OUTERMOST_JS)
    comment = await comment_flags(elements)
    units = []
    for index, (is_outermost, is_comment) in enumerate(zip(outermost, comment, strict=False)):
        element = elements.nth(index)
        if is_outermost and not is_comment and await element.is_visible():
            units.append(_Unit(element, await parse_post(element)))
    return units


def _match(units: list[_Unit], post_id: str | None) -> _Unit | None:
    """Return the unit of the wanted post; without an id, the only readable one."""
    readable = [unit for unit in units if unit.post]
    if post_id is None:
        return readable[0] if len(readable) == 1 else None
    return next((u for u in readable if u.post and u.post.external_id == post_id), None)


async def _dialogs(page: Page) -> list[Locator]:
    """Return the visible dialogs that hold a post or comments."""
    found = []
    for dialog in await page.locator('[role="dialog"]').all():
        if await dialog.is_visible() and await dialog.locator(POST_CONTENT).count():
            found.append(dialog)
    return found


async def wait_for_post(
    page: Page, post_id: str | None, wait_ms: int, check_active: Callable[[], None]
) -> None:
    """Wait, for at most `wait_ms`, until the post can be read; it may open in a late dialog."""
    async for _ in ticks(wait_ms, check_active):
        with contextlib.suppress(PlaywrightError):
            if _match(await _post_units(page), post_id):
                return


async def _mark(element: Locator) -> Locator:
    """Pin an element down, so that later changes of the page cannot move the scope."""
    await element.evaluate("(element, name) => element.setAttribute(name, '')", _SCOPE_ATTRIBUTE)
    return element.page.locator(f"[{_SCOPE_ATTRIBUTE}]")


async def _in_dialog(page: Page, post_id: str | None) -> Target | None:
    """Return the target if a dialog holds the post, readable or not."""
    dialogs = [(dialog, await _post_units(dialog)) for dialog in await _dialogs(page)]
    for dialog, units in dialogs:
        if unit := _match(units, post_id):
            return Target(unit.post, await _mark(dialog))
    for dialog, units in dialogs:
        # A dialog showing some other readable post is that post's dialog.
        if not any(unit.post for unit in units):
            return Target(None, await _mark(dialog))
    return None


async def _on_page(page: Page, post_id: str | None) -> Target | None:
    """Return the target outside dialogs; None if nothing at all was there to read."""
    units = await _post_units(page)
    unit = _match(units, post_id)
    others = [other for other in units if other is not unit]
    if unit:
        if not others:
            main = page.locator('[role="main"]')
            holds = await main.count() and await main.first.locator(ARTICLES).count()
            return Target(unit.post, await _mark(main.first if holds else page.locator("body")))
        return Target(unit.post, await _mark(unit.element))
    if post_id is None:
        return None
    if not units and not any(await comment_flags(page.locator(COMMENT_SELECTOR))):
        return None
    # A lone unreadable article can only be the wanted post; anything more is ambiguous.
    if len(units) > 1 or any(other.post for other in units):
        return Target(None, None)
    return Target(None, await _mark(page.locator("body")))


async def find_target(page: Page, post_id: str | None) -> Target | None:
    """Return the wanted post and its scope; None if the page shows nothing of it."""
    return await _in_dialog(page, post_id) or await _on_page(page, post_id)
