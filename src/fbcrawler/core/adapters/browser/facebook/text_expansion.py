"""Open the folded text of a post or comment before it is read."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TypedDict

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator

_CLICK_TIMEOUT_MS = 5000
_OPEN_WAIT_SECONDS = 3.0
_POLL_SECONDS = 0.1
# A page that has just loaded may ignore the first click; a dead button is not worth more.
_MAX_TRIES = 2
_TRIES_ATTRIBUTE = "data-fbc-tries"
# Finds the visible "See more" buttons of `root`, leaving out those of its comments.
_BUTTONS_JS = """const own = element => {
        const owner = element.closest(selector);
        return !owner || owner === root || !root.contains(owner);
    };
    const buttons = Array.from(root.querySelectorAll('[role="button"], button'))
        .filter(button => own(button) && /^(See more|Xem thêm)$/i.test(
            button.getAttribute('aria-label') || button.textContent?.trim() || ''))
        .filter(button => {
            const box = button.getBoundingClientRect();
            return box.width > 0 && box.height > 0
                && button.checkVisibility({checkVisibilityCSS: true});
        });"""
_STATE_JS = f"""(root, selector) => {{
    {_BUTTONS_JS}
    const body = '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"], '
        + 'div[dir="auto"]';
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let length = 0;
    while (walker.nextNode()) {{
        const parent = walker.currentNode.parentElement;
        if (parent.closest(body) && own(parent) && !parent.closest('[role="button"], button')) {{
            length += walker.currentNode.data.trim().length;
        }}
    }}
    return {{buttons: buttons.length, length}};
}}"""
_PICK_JS = f"""(root, [selector, attribute, limit]) => {{
    {_BUTTONS_JS}
    const tries = button => Number(button.getAttribute(attribute) || 0);
    const button = buttons.find(button => tries(button) < limit
        && !button.disabled && button.getAttribute('aria-disabled') !== 'true');
    button?.setAttribute(attribute, tries(button) + 1);
    return button || null;
}}"""


class _State(TypedDict):
    buttons: int
    length: int


async def expand_text(root: Locator, selector: str) -> bool:
    """Unfold the text of `root`; False if some of it stays folded.

    `selector` matches the comments, whose own texts are not part of the one of `root`.
    """
    before: _State = await root.evaluate(_STATE_JS, selector)
    if not before["buttons"]:
        return True
    picked = await root.evaluate_handle(_PICK_JS, [selector, _TRIES_ATTRIBUTE, _MAX_TRIES])
    button = picked.as_element()
    if button is None:
        return False
    clicked = False
    with contextlib.suppress(PlaywrightError):
        await button.click(timeout=_CLICK_TIMEOUT_MS)
        clicked = True

    loop = asyncio.get_running_loop()
    deadline = loop.time() + (_OPEN_WAIT_SECONDS if clicked else 0)
    while True:
        now: _State = await root.evaluate(_STATE_JS, selector)
        if now["buttons"] < before["buttons"] or now["length"] > before["length"]:
            return True
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(_POLL_SECONDS)
