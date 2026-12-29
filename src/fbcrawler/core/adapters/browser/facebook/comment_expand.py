"""Open every folded or lazily loaded comment of a post."""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Callable

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.comment_scope import count_comments
from fbcrawler.core.adapters.browser.facebook.comment_target import KEPT_DIALOGS
from fbcrawler.core.adapters.browser.facebook.loading import LoadWatch, ticks_until_quiet
from fbcrawler.core.adapters.browser.facebook.page_helpers import dismiss_dialogs, ticks

_BUTTONS = '[role="button"], button'
_NOUN = r"(bình luận|câu trả lời|phản hồi|comments?\b|repl(y|ies)\b)"
# Folded comments only: the bare words for "reply" also name the action under each comment.
_EXPAND = re.compile(
    rf"\b(xem|view|see)\b.*{_NOUN}|\d+\s+(câu trả lời|phản hồi|repl(y|ies))", re.IGNORECASE
)
# "ẩn danh" means anonymous, it does not collapse anything.
_COLLAPSE = re.compile(r"^(ẩn(?!\s+danh)|hide)(\s|$)", re.IGNORECASE)
# The numbers of comments and shares of a post, which unfold nothing.
_COUNTER = re.compile(
    r"^(\d[\d.,]*\s*[km]?\s*(bình luận|comments?|lượt chia sẻ|shares?)[\s·•]*)+$",
    re.IGNORECASE,
)
_NAMES_NOUN = re.compile(_NOUN, re.IGNORECASE)
_MAX_ATTEMPTS = 20
_MAX_STALLS = 3
# Comments count as loaded once nothing changed for this many polls.
_QUIET_TICKS = 4
_LABELS_JS = "elements => elements.map(element => element.innerText || '')"
# Bring the end of the list into view, in the page and in any scroller around it.
_SCROLL_JS = """element => {
    element.scrollIntoView({block: 'end'});
    for (let node = element; node; node = node.parentElement) {
        if (node.scrollHeight > node.clientHeight) node.scrollTop = node.scrollHeight;
    }
}"""


async def is_loading(scope: Locator) -> bool:
    return await scope.locator('[role="progressbar"]:visible').count() > 0


async def settle(
    scope: Locator, post_id: str, wait_ms: int, check_active: Callable[[], None]
) -> None:
    """Wait, for at most `wait_ms`, for the comments to stop loading and changing."""
    last, quiet = -1, 0
    async for _ in ticks(wait_ms, check_active):
        count = await count_comments(scope, post_id)
        busy = await is_loading(scope)
        quiet = quiet + 1 if count == last and not busy else 0
        last = count
        if quiet >= _QUIET_TICKS:
            return


async def _buttons(scope: Locator, wanted: Callable[[str], bool]) -> Locator | None:
    """Return the first visible button whose label is wanted."""
    buttons = scope.locator(_BUTTONS)
    for index, label in enumerate(await buttons.evaluate_all(_LABELS_JS)):
        label = " ".join(unicodedata.normalize("NFC", label).split())
        if not _COLLAPSE.search(label) and wanted(label):
            button = buttons.nth(index)
            if await button.is_visible():
                return button
    return None


async def _expand_button(scope: Locator) -> Locator | None:
    return await _buttons(scope, lambda label: bool(_EXPAND.search(label)))


def _counts_folded(label: str) -> bool:
    """Whether a label counts comments or replies that may still be folded."""
    return (
        any(char.isdigit() for char in label)
        and bool(_NAMES_NOUN.search(label))
        and not _COUNTER.search(label)
    )


async def _left_folded(scope: Locator) -> bool:
    """Whether something still looks folded, worded in a known way or not."""
    return bool(await _expand_button(scope) or await _buttons(scope, _counts_folded))


async def _click_and_wait(
    scope: Locator,
    loads: LoadWatch,
    post_id: str,
    button: Locator,
    wait_ms: int,
    check_active: Callable[[], None],
) -> str:
    """Click an expand button: "grew", "empty" if it only went away, or "stuck"."""
    before = await count_comments(scope, post_id)
    handle = await button.element_handle(timeout=1000)
    loads.begin_wait()
    await handle.click(timeout=1500)
    # Comments may follow well after their button has gone, so the whole wait is given.
    async for _ in ticks_until_quiet(wait_ms, check_active, loads.pending):
        if await count_comments(scope, post_id) > before:
            return "grew"
    return "stuck" if await handle.is_visible() else "empty"


async def _scroll_for_more(
    scope: Locator, loads: LoadWatch, post_id: str, wait_ms: int, check_active: Callable[[], None]
) -> bool:
    """Scroll to the last comment; True if that brought more of them."""
    before = await count_comments(scope, post_id)
    loads.begin_wait()
    comments = scope.locator("[data-commentid], [role='article']")
    last = comments.last if await comments.count() else scope
    with contextlib.suppress(PlaywrightError):
        await last.evaluate(_SCROLL_JS, timeout=1000)
    # Nothing need show that more is coming, so the whole wait is given.
    async for _ in ticks_until_quiet(wait_ms, check_active, loads.pending):
        if await count_comments(scope, post_id) > before:
            return True
    return False


async def expand_comments(
    scope: Locator,
    loads: LoadWatch,
    post_id: str,
    limit: int,
    wait_ms: int,
    check_active: Callable[[], None],
    *,
    close_dialogs: bool,
) -> str:
    """Load comments until none are left or a budget is spent; return why it stopped."""
    attempts = stalls = 0
    empty = False
    while True:
        check_active()
        if close_dialogs:
            await dismiss_dialogs(scope.page, keep=KEPT_DIALOGS)
        if await count_comments(scope, post_id) >= limit:
            return "COMMENT_BUDGET"
        button = await _expand_button(scope)
        if attempts >= _MAX_ATTEMPTS or stalls >= _MAX_STALLS:
            break
        if button:
            result = "stuck"
            with contextlib.suppress(PlaywrightError):
                result = await _click_and_wait(
                    scope, loads, post_id, button, wait_ms, check_active
                )
            stalls = stalls + 1 if result == "stuck" else 0
            empty |= result == "empty"
        # Scrolling brings more comments, or brings up a new button, or the list has ended.
        elif not (
            await _scroll_for_more(scope, loads, post_id, wait_ms, check_active)
            or await _expand_button(scope)
        ):
            break
        attempts += 1
    if await count_comments(scope, post_id) >= limit:
        return "COMMENT_BUDGET"
    if attempts >= _MAX_ATTEMPTS or await _left_folded(scope):
        return "EXPAND_BUDGET"
    return "EXPANSION_EMPTY" if empty else "EXHAUSTED"
