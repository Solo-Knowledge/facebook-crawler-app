"""Manual login: the app only watches while the person signs in."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.async_api import BrowserContext, Error, Page, Request, Route

from fbcrawler.core.adapters.browser.login import LoginResult, interactive_login
from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.page_state import PageState
from fbcrawler.core.domain.profiles import Profile
from tests.support.facebook import ACCOUNT_ID, serve, stalled

HOME = "https://www.facebook.com/"
CHECKPOINT = HOME + "checkpoint/1/"
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'
FEED = "<main>feed</main>"
PROFILE = Profile(
    id=uuid4(), name="p", account_id=None, session_status="UNKNOWN", relative_path="p"
)


@pytest.fixture
async def runtime(tmp_path: Path) -> AsyncIterator[BrowserRuntime]:
    yield BrowserRuntime(Paths.create(tmp_path))


@pytest.fixture
async def context(runtime: BrowserRuntime) -> AsyncIterator[BrowserContext]:
    ref = await runtime.open(PROFILE)
    yield runtime.get_context(ref)
    await runtime.close(ref)


def record_navigations(context: BrowserContext) -> list[str]:
    seen: list[str] = []

    def on_request(request: Request) -> None:
        if request.is_navigation_request():
            seen.append(request.url)

    context.on("request", on_request)
    return seen


def start_login(context: BrowserContext, timeout: float = 20) -> asyncio.Task[LoginResult]:
    return asyncio.create_task(
        interactive_login(context, timeout_seconds=timeout, poll_seconds=0.1)
    )


async def test_login_waits_until_logged_in(context: BrowserContext) -> None:
    await serve(context, HOME, LOGIN_FORM, logged_in=False)
    navigations = record_navigations(context)
    task = start_login(context)
    async with asyncio.timeout(15):
        while not navigations:
            await asyncio.sleep(0.05)
    # Several polls of the watcher, which must neither finish nor navigate again.
    await asyncio.sleep(0.5)
    assert not task.done()
    assert navigations == [HOME]

    # The person submits the form: Facebook sets the cookie and loads the home page.
    await serve(context, HOME, FEED)
    await context.pages[0].goto(HOME)

    assert await task == LoginResult("READY", ACCOUNT_ID)


async def test_stale_cookie_with_login_form_is_not_ready(context: BrowserContext) -> None:
    await serve(context, HOME, LOGIN_FORM)
    assert await start_login(context, timeout=1) == LoginResult("TIMED_OUT")


async def test_login_during_checkpoint_keeps_waiting(context: BrowserContext) -> None:
    await serve(context, HOME, f'<script>location.replace("{CHECKPOINT}")</script>')
    await serve(context, CHECKPOINT, FEED)
    navigations = record_navigations(context)
    assert await start_login(context, timeout=1.5) == LoginResult("TIMED_OUT")
    assert navigations == [HOME, CHECKPOINT]


async def test_offline_start_keeps_waiting(context: BrowserContext) -> None:
    async def offline(route: Route) -> None:
        await route.abort()

    async def online(route: Route) -> None:
        await route.fulfill(body=FEED, content_type="text/html")

    # A stored cookie must not count while the browser shows its own error page.
    await context.route("**/*", offline)
    await context.add_cookies(
        [{"name": "c_user", "value": ACCOUNT_ID, "domain": ".facebook.com", "path": "/"}]
    )
    task = start_login(context)
    await asyncio.sleep(1)
    assert not task.done()

    # The newer handler takes precedence, so no request is ever left unrouted.
    await context.route("**/*", online)
    await context.unroute("**/*", offline)
    await context.pages[0].goto(HOME)
    assert await task == LoginResult("READY", ACCOUNT_ID)


async def test_login_closed_by_user(runtime: BrowserRuntime) -> None:
    ref = await runtime.open(PROFILE)
    context = runtime.get_context(ref)
    await serve(context, HOME, LOGIN_FORM, logged_in=False)
    task = start_login(context)
    await asyncio.sleep(0.5)
    await context.close()
    assert await task == LoginResult("CLOSED_BY_USER")
    await runtime.close(ref)
    await runtime.close(await runtime.open(PROFILE))


async def test_closing_the_last_tab(context: BrowserContext) -> None:
    await serve(context, HOME, LOGIN_FORM, logged_in=False)
    task = start_login(context)
    await asyncio.sleep(0.5)
    for page in context.pages:
        await page.close()
    assert await task == LoginResult("CLOSED_BY_USER")


async def test_closing_the_first_of_two_tabs(context: BrowserContext) -> None:
    await serve(context, HOME, LOGIN_FORM, logged_in=False)
    task = start_login(context)
    await asyncio.sleep(0.5)
    first = context.pages[0]
    second = await context.new_page()
    await first.close()
    await serve(context, HOME, FEED)
    await second.goto(HOME)
    assert await task == LoginResult("READY", ACCOUNT_ID)


async def test_signing_in_on_a_second_tab(context: BrowserContext) -> None:
    await serve(context, HOME, LOGIN_FORM, logged_in=False)
    task = start_login(context)
    await asyncio.sleep(0.5)
    second = await context.new_page()
    await serve(context, HOME, FEED)
    await second.goto(HOME)
    assert await task == LoginResult("READY", ACCOUNT_ID)


async def open_two_tabs(context: BrowserContext, first: str, second: str) -> None:
    """Load both tabs before the watcher starts, so its first poll sees them."""
    await context.pages[0].goto(first)
    await (await context.new_page()).goto(second)


def break_tab(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    """Make reading any tab at `url` fail as a crashed or navigating tab does."""

    async def detect(page: Page) -> PageState:
        if page.url == url:
            raise Error("Target crashed")
        return await detect_page_state(page)

    monkeypatch.setattr("fbcrawler.core.adapters.browser.login.detect_page_state", detect)


@pytest.mark.parametrize("other", [LOGIN_FORM, FEED])
async def test_checkpoint_tab_blocks_ready(context: BrowserContext, other: str) -> None:
    await serve(context, HOME, other)
    await serve(context, CHECKPOINT, FEED)
    await open_two_tabs(context, HOME, CHECKPOINT)
    assert await start_login(context, timeout=1) == LoginResult("TIMED_OUT")


async def test_broken_tab_is_skipped(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await serve(context, HOME + "broken", FEED)
    await serve(context, HOME, FEED)
    await open_two_tabs(context, HOME + "broken", HOME)
    break_tab(monkeypatch, HOME + "broken")
    assert await start_login(context, timeout=5) == LoginResult("READY", ACCOUNT_ID)


async def test_broken_checkpoint_tab_still_blocks_ready(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await serve(context, CHECKPOINT, FEED)
    await serve(context, HOME, FEED)
    await open_two_tabs(context, CHECKPOINT, HOME)
    break_tab(monkeypatch, CHECKPOINT)
    assert await start_login(context, timeout=1) == LoginResult("TIMED_OUT")


@pytest.mark.parametrize("delay", [0.0, 0.01, 0.05, 0.2])
async def test_close_at_any_moment(context: BrowserContext, delay: float) -> None:
    async with stalled(context):
        task = start_login(context)
        await asyncio.sleep(delay)
        await context.close()
        assert await task == LoginResult("CLOSED_BY_USER")


async def test_already_closed_context(context: BrowserContext) -> None:
    await context.close()
    assert await start_login(context) == LoginResult("CLOSED_BY_USER")


async def test_timeout_while_navigation_hangs(context: BrowserContext) -> None:
    async with stalled(context):
        assert await start_login(context, timeout=0.5) == LoginResult("TIMED_OUT")


async def test_unexpected_errors_are_not_swallowed(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(page: object) -> None:
        raise ValueError("bug")

    monkeypatch.setattr("fbcrawler.core.adapters.browser.login.detect_page_state", broken)
    await serve(context, HOME, FEED)
    with pytest.raises(ValueError, match="bug"):
        await start_login(context)


async def test_page_errors_are_polled_through(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(page: object) -> None:
        raise Error("navigating")

    monkeypatch.setattr("fbcrawler.core.adapters.browser.login.detect_page_state", failing)
    await serve(context, HOME, FEED)
    assert await start_login(context, timeout=1) == LoginResult("TIMED_OUT")
