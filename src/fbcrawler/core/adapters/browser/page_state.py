"""Recognise login, checkpoint and unavailable-group pages."""

from __future__ import annotations

import asyncio
import unicodedata
from typing import TypedDict
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Error, Page

from fbcrawler.core.domain.page_state import PageState

FACEBOOK_URL = "https://www.facebook.com/"
SESSION_COOKIE = "c_user"

_ATTEMPTS = 5
_RETRY_SECONDS = 0.2
_UNAVAILABLE_TEXTS = (
    "bạn hiện không xem được nội dung này",
    "this content isn't available right now",
)
# Read everything in one evaluation so that all facts describe the same document.
_SNAPSHOT_JS = """() => ({
    loginForm: !!(document.querySelector('input[name="email"]')
        && document.querySelector('input[name="pass"]')),
    hasPost: !!document.querySelector('[aria-posinset], div[role="article"]'),
    text: document.body ? document.body.innerText : "",
})"""


class _Snapshot(TypedDict):
    loginForm: bool
    hasPost: bool
    text: str


def is_facebook_url(url: str) -> bool:
    """Whether the URL is served by facebook.com or one of its subdomains."""
    host = urlsplit(url).hostname or ""
    return host == "facebook.com" or host.endswith(".facebook.com")


async def session_account_id(context: BrowserContext) -> str | None:
    """Return the account id held in the Facebook session cookie, if any."""
    for cookie in await context.cookies(FACEBOOK_URL):
        if cookie.get("name") == SESSION_COOKIE and cookie.get("value"):
            return cookie.get("value")
    return None


def _first_segment(url: str) -> str:
    """Return the first path segment of a Facebook URL, or "" for any other URL."""
    if not is_facebook_url(url):
        return ""
    return urlsplit(url).path.lstrip("/").split("/", 1)[0].lower()


def state_from_url(url: str) -> PageState | None:
    """Return the state a Facebook URL gives away by itself, if any."""
    segment = _first_segment(url)
    if segment in ("checkpoint", "two_step_verification"):
        return PageState.CHALLENGED
    if segment in ("login", "login.php"):
        return PageState.LOGIN_REQUIRED
    return None


async def _classify(page: Page) -> PageState | None:
    """Classify the current document; None if the page moved on while being read."""
    url = page.url
    if state := state_from_url(url):
        return state
    await page.wait_for_load_state("domcontentloaded")
    snapshot: _Snapshot = await page.evaluate(_SNAPSHOT_JS)
    logged_in = await session_account_id(page.context) is not None
    if page.url != url:
        return None
    if snapshot["loginForm"]:
        return PageState.LOGIN_REQUIRED
    if _first_segment(url) == "groups" and not logged_in:
        return PageState.LOGIN_REQUIRED
    text = unicodedata.normalize("NFC", snapshot["text"]).replace("\u2019", "'").lower()
    if not snapshot["hasPost"] and any(phrase in text for phrase in _UNAVAILABLE_TEXTS):
        return PageState.GROUP_UNAVAILABLE
    return PageState.OK


async def detect_page_state(page: Page) -> PageState:
    """Return the state of the page, retrying briefly while it is navigating."""
    for _ in range(_ATTEMPTS - 1):
        try:
            if state := await _classify(page):
                return state
        except Error:
            pass
        await asyncio.sleep(_RETRY_SECONDS)
    if state := await _classify(page):
        return state
    raise Error("The page kept navigating while its state was being checked")
