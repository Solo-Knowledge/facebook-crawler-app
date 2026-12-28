"""Wait while the person signs in to Facebook by hand."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass

from playwright.async_api import BrowserContext, Error

from fbcrawler.core.adapters.browser.page_state import (
    FACEBOOK_URL,
    detect_page_state,
    is_facebook_url,
    session_account_id,
    state_from_url,
)
from fbcrawler.core.domain.page_state import PageState


@dataclass(frozen=True)
class LoginResult:
    """How a manual login ended."""

    status: str  # READY | CLOSED_BY_USER | TIMED_OUT
    account_id: str | None = None


_CLOSED = LoginResult("CLOSED_BY_USER")


async def _is_alive(context: BrowserContext) -> bool:
    try:
        await context.cookies()
    except Exception:  # noqa: BLE001 - a dead driver raises bare Exception
        return False
    return True


async def _signed_in(context: BrowserContext) -> bool:
    """Whether some Facebook tab is usable and none is at a checkpoint."""
    usable = False
    for page in context.pages:
        if not is_facebook_url(page.url):
            continue
        # The URL blocks even a tab that can no longer be read.
        if state_from_url(page.url) is PageState.CHALLENGED:
            return False
        try:
            state = await detect_page_state(page)
        except Error:
            continue  # crashed, navigating or closing: judge the other tabs
        if state is PageState.CHALLENGED:
            return False
        usable = usable or state is PageState.OK
    return usable


async def _watch(context: BrowserContext, poll_seconds: float) -> LoginResult:
    """Poll every tab without ever navigating after the first load."""
    page = context.pages[0] if context.pages else await context.new_page()
    if not is_facebook_url(page.url):
        # Offline or slow: keep the window so the person can reload it.
        with contextlib.suppress(Error):
            await page.goto(FACEBOOK_URL, wait_until="domcontentloaded")

    while context.pages:
        try:
            account_id = await session_account_id(context)
            if account_id is not None and await _signed_in(context):
                return LoginResult("READY", account_id)
        except Error:
            # A dead browser ends the wait.
            if not await _is_alive(context):
                return _CLOSED
        await asyncio.sleep(poll_seconds)
    return _CLOSED


async def interactive_login(
    context: BrowserContext, timeout_seconds: float = 900, poll_seconds: float = 2
) -> LoginResult:
    """Show Facebook and wait until the person is signed in, leaves, or time runs out."""
    closed = asyncio.Event()

    def on_close(_: BrowserContext) -> None:
        closed.set()

    context.on("close", on_close)
    try:
        async with asyncio.timeout(timeout_seconds):
            return await _watch(context, poll_seconds)
    except TimeoutError:
        return _CLOSED if closed.is_set() else LoginResult("TIMED_OUT")
    except Exception:
        # Closing the window can break any pending call, not only with Playwright errors.
        if closed.is_set() or not await _is_alive(context):
            return _CLOSED
        raise
    finally:
        context.remove_listener("close", on_close)
