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
from fbcrawler.core.adapters.browser.facebook.comment_scope import SCOPE_ATTRIBUTE
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES, ticks
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from fbcrawler.core.domain.observations import PostDraft

# What a dialog has to hold to be a post's own dialog. A bare article is not enough: notification
# lists are made of them too.
POST_CONTENT = (
    "[aria-posinset], #comments-container, [data-commentid], "
    'div[aria-label^="Comment by" i], div[aria-label^="Bình luận của" i], '
    '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"], '
    '[role="region"][aria-label*="bình luận" i], [role="region"][aria-label*="comments" i]'
)
# A dialog that is still loading is not an interstitial either.
KEPT_DIALOGS = f'{POST_CONTENT}, [role="progressbar"]'
_STORY = '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]'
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
    visible: bool


async def _post_units(root: Page | Locator) -> list[_Unit]:
    """Return the posts under `root`, parsed where possible; comments are not posts."""
    elements = root.locator(ARTICLES)
    outermost: list[bool] = await elements.evaluate_all(_OUTERMOST_JS)
    comment = await comment_flags(elements)
    units = []
    for index, (is_outermost, is_comment) in enumerate(zip(outermost, comment, strict=False)):
        element = elements.nth(index)
        if is_outermost and not is_comment:
            # Hidden posts are never the wanted one, but their comments must stay out.
            visible = await element.is_visible()
            units.append(_Unit(element, await parse_post(element), visible))
    return units


def _match(units: list[_Unit], post_id: str | None) -> _Unit | None:
    """Return the unit of the wanted post; without an id, the only readable one."""
    readable = [unit for unit in units if unit.post and unit.visible]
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
    await element.evaluate("(element, name) => element.setAttribute(name, '')", SCOPE_ATTRIBUTE)
    return element.page.locator(f"[{SCOPE_ATTRIBUTE}]")


async def _is_post(unit: _Unit) -> bool:
    return unit.post is not None or await unit.element.locator(_STORY).count() > 0


async def _matching_dialog(
    dialogs: list[tuple[Locator, list[_Unit]]], post_id: str | None
) -> Target | None:
    """Return the target if a dialog shows the wanted post."""
    for dialog, units in dialogs:
        if unit := _match(units, post_id):
            # In a dialog that holds other posts too, only the post itself is safe to read.
            shared = any([await _is_post(other) for other in units if other is not unit])
            return Target(unit.post, await _mark(unit.element if shared else dialog))
    return None


async def _unreadable_dialog(dialogs: list[tuple[Locator, list[_Unit]]]) -> Target | None:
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
    """Return the wanted post and its scope; None if the page shows nothing of it.

    A post that can be identified, in a dialog or on the page, goes before a dialog whose
    post cannot be read.
    """
    dialogs = [(dialog, await _post_units(dialog)) for dialog in await _dialogs(page)]
    if found := await _matching_dialog(dialogs, post_id):
        return found
    if _match(await _post_units(page), post_id):
        return await _on_page(page, post_id)
    return await _unreadable_dialog(dialogs) or await _on_page(page, post_id)
