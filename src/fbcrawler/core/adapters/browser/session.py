"""Verify a stored session by asking Facebook for the home page."""

from __future__ import annotations

import contextlib

from playwright.async_api import BrowserContext, Error

from fbcrawler.core.adapters.browser.page_state import (
    FACEBOOK_URL,
    detect_page_state,
    session_account_id,
)
from fbcrawler.core.domain.page_state import PageState
from fbcrawler.core.domain.profiles import SessionCheck

NAVIGATION_TIMEOUT_MS = 30_000


def _unreachable() -> SessionCheck:
    return SessionCheck(status="UNREACHABLE", reason="Không tải được trang Facebook")


async def check_session(context: BrowserContext) -> SessionCheck:
    """Open the home page in a new tab and report whether the session still works."""
    page = None
    try:
        page = await context.new_page()
        response = await page.goto(
            FACEBOOK_URL, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS
        )
        if response is not None and response.status >= 500:
            return _unreachable()
        state = await detect_page_state(page)
        account_id = await session_account_id(context)
    except Error:
        return _unreachable()
    finally:
        if page is not None:
            with contextlib.suppress(Error):
                await page.close()

    if state is PageState.CHALLENGED:
        return SessionCheck(status="CHALLENGED", reason="Facebook yêu cầu xác minh")
    if state is PageState.GROUP_UNAVAILABLE:
        return _unreachable()
    if state is PageState.LOGIN_REQUIRED or account_id is None:
        return SessionCheck(status="LOGIN_REQUIRED", reason="Cần đăng nhập lại Facebook")
    return SessionCheck(status="READY", account_id=account_id)
