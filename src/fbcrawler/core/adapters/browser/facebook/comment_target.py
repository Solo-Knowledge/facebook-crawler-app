"""Find the post of a permalink and the part of the page that belongs to it."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from fbcrawler.core.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    IS_MARKED_JS,
    comment_flags,
)
from fbcrawler.core.adapters.browser.facebook.comment_scope import (
    OWN_POST_ATTRIBUTE,
    SCOPE_ATTRIBUTE,
)
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES, pin, ticks
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from fbcrawler.core.adapters.browser.facebook.post_time import reveal_time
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
# What a dialog that only interrupts offers, and a post that is still loading does not.
_INTERSTITIAL = 'button:has-text("Not Now"), button:has-text("Để sau")'
# A post unit is an outermost article, or a feed item with no article inside but comments
# and placeholders.
_OUTERMOST_JS = f"""(elements, selector) => {{
    const marked = {IS_MARKED_JS};
    const isPost = article => !marked(article, selector) && !!article.querySelector('a[href]');
    return elements.map(element =>
        element.matches('div[role="article"]')
            ? !element.parentElement.closest('div[role="article"]')
            : !Array.from(element.querySelectorAll('div[role="article"]')).some(isPost));
}}"""


@dataclass(frozen=True)
class Target:
    """What could be found of the wanted post."""

    post: PostDraft | None
    # Where its comments may be read; None if nothing on the page can be tied to the post.
    scope: Locator | None
    # Whether some text of the post could not be unfolded.
    truncated: bool = False


@dataclass(frozen=True)
class _Unit:
    element: Locator
    post: PostDraft | None
    visible: bool
    truncated: bool


async def _post_units(root: Page | Locator) -> list[_Unit]:
    """Return the posts under `root`, parsed where possible; comments are not posts."""
    elements = root.locator(ARTICLES)
    pinned = await pin(elements)
    outermost: list[bool] = await elements.evaluate_all(_OUTERMOST_JS, COMMENT_SELECTOR)
    comment = await comment_flags(elements)
    units = []
    for element, is_outermost, is_comment in zip(pinned, outermost, comment, strict=False):
        if is_outermost and not is_comment:
            # Hidden posts are never the wanted one, but their comments must stay out.
            visible = await element.is_visible()
            truncated: list[str] = []
            post = await parse_post(element, truncated)
            if (
                visible
                and (post is None or post.published_at is None)
                and await reveal_time(element)
            ):
                post = await parse_post(element, truncated)
            units.append(_Unit(element, post, visible, bool(truncated)))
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


async def _dialog_state(page: Page, post_id: str | None) -> tuple[bool, bool]:
    """Tell whether a dialog shows the post, and whether one might still turn out to."""
    pending = False
    for dialog in await page.locator('[role="dialog"]').all():
        if not await dialog.is_visible():
            continue
        units = await _post_units(dialog)
        if _match(units, post_id):
            return True, False
        # A dialog showing another readable post will not become this one.
        if not any(unit.post for unit in units):
            pending |= not await dialog.locator(_INTERSTITIAL).count()
    return False, pending


async def wait_for_post(
    page: Page, post_id: str | None, wait_ms: int, check_active: Callable[[], None]
) -> None:
    """Wait, for at most `wait_ms`, until the post can be read; it may open in a late dialog.

    The post on the page behind is not enough while a dialog is open that may yet hold it.
    """
    async for _ in ticks(wait_ms, check_active):
        with contextlib.suppress(PlaywrightError):
            shown, pending = await _dialog_state(page, post_id)
            if shown or (not pending and _match(await _post_units(page), post_id)):
                return


async def _set_flag(element: Locator, name: str) -> None:
    await element.evaluate("(element, name) => element.setAttribute(name, '')", name)


async def _mark(scope: Locator, own: list[_Unit]) -> Locator:
    """Pin down the scope and the post in it, so that later changes cannot move them.

    `own` holds the unit of the wanted post, or nothing if no single article can be it.
    """
    if len(own) == 1:
        await _set_flag(own[0].element, OWN_POST_ATTRIBUTE)
    await _set_flag(scope, SCOPE_ATTRIBUTE)
    return scope.page.locator(f"[{SCOPE_ATTRIBUTE}]")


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
            scope = await _mark(unit.element if shared else dialog, [unit])
            return Target(unit.post, scope, unit.truncated)
    return None


async def _unreadable_dialog(dialogs: list[tuple[Locator, list[_Unit]]]) -> Target | None:
    for dialog, units in dialogs:
        # A dialog showing some other readable post is that post's dialog.
        if not any(unit.post for unit in units):
            return Target(None, await _mark(dialog, units))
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
            scope = main.first if holds else page.locator("body")
            return Target(unit.post, await _mark(scope, [unit]), unit.truncated)
        return Target(unit.post, await _mark(unit.element, [unit]), unit.truncated)
    if post_id is None:
        return None
    if not units and not any(await comment_flags(page.locator(COMMENT_SELECTOR))):
        return None
    # A lone unreadable article can only be the wanted post; anything more is ambiguous.
    if len(units) > 1 or any(other.post for other in units):
        return Target(None, None)
    return Target(None, await _mark(page.locator("body"), units))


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
