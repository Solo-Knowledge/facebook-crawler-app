"""Verifying a stored session against the Facebook home page."""

from __future__ import annotations

import pytest
from playwright.async_api import BrowserContext, Route

from fbcrawler.core.adapters.browser.session import check_session
from tests.support.facebook import ACCOUNT_ID, serve, stalled

HOME = "https://www.facebook.com/"
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'
FEED = "<main>feed</main>"


async def test_ready(context: BrowserContext) -> None:
    await serve(context, HOME, FEED)
    result = await check_session(context)
    assert (result.status, result.account_id) == ("READY", ACCOUNT_ID)
    assert context.pages == []


async def test_check_session_rejects_cookie_that_facebook_refuses(
    context: BrowserContext,
) -> None:
    await serve(context, HOME, LOGIN_FORM)
    result = await check_session(context)
    assert (result.status, result.account_id) == ("LOGIN_REQUIRED", None)
    assert ACCOUNT_ID not in (result.reason or "")
    assert context.pages == []


async def test_home_without_cookie_is_not_ready(context: BrowserContext) -> None:
    await serve(context, HOME, FEED, logged_in=False)
    assert (await check_session(context)).status == "LOGIN_REQUIRED"


async def test_checkpoint_redirect_is_challenged(context: BrowserContext) -> None:
    redirect = '<script>location.replace("/checkpoint/1/")</script>'
    await serve(context, HOME, redirect)
    await serve(context, HOME + "checkpoint/1/", FEED)
    assert (await check_session(context)).status == "CHALLENGED"


async def test_check_session_network_error_is_unreachable(context: BrowserContext) -> None:
    async def abort(route: Route) -> None:
        await route.abort()

    await context.route("**/*", abort)
    result = await check_session(context)
    assert result.status == "UNREACHABLE"
    assert context.pages == []


async def test_server_error_is_unreachable(context: BrowserContext) -> None:
    async def fail(route: Route) -> None:
        await route.fulfill(status=503, body="down")

    await context.route("**/*", fail)
    assert (await check_session(context)).status == "UNREACHABLE"


def open_instead_of_home(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    """Stand in for a server redirect from the home page to `url`."""
    monkeypatch.setattr("fbcrawler.core.adapters.browser.session.FACEBOOK_URL", url)


async def respond(context: BrowserContext, status: int, html: str) -> None:
    async def handle(route: Route) -> None:
        await route.fulfill(status=status, body=html, content_type="text/html")

    await context.route("**/*", handle)


@pytest.mark.parametrize("html", [FEED, LOGIN_FORM])
async def test_page_outside_facebook_is_unreachable(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch, html: str
) -> None:
    portal = "http://portal.test/login"
    await serve(context, portal, html)
    open_instead_of_home(monkeypatch, portal)
    assert (await check_session(context)).status == "UNREACHABLE"


@pytest.mark.parametrize("status", [400, 403, 429])
@pytest.mark.parametrize("html", [FEED, LOGIN_FORM])
async def test_client_error_is_unreachable(
    context: BrowserContext, status: int, html: str
) -> None:
    await serve(context, HOME + "unused", FEED)  # sets the session cookie
    await respond(context, status, html)
    assert (await check_session(context)).status == "UNREACHABLE"


async def test_checkpoint_url_wins_over_error_status(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await respond(context, 403, FEED)
    open_instead_of_home(monkeypatch, HOME + "checkpoint/1/")
    assert (await check_session(context)).status == "CHALLENGED"


@pytest.mark.parametrize("status", [403, 429, 500])
async def test_login_url_with_error_status_is_unreachable(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    await respond(context, status, FEED)
    open_instead_of_home(monkeypatch, HOME + "login/")
    assert (await check_session(context)).status == "UNREACHABLE"


async def test_login_url_is_login_required(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await serve(context, HOME + "login/", FEED)
    open_instead_of_home(monkeypatch, HOME + "login/")
    assert (await check_session(context)).status == "LOGIN_REQUIRED"


async def test_timeout_is_unreachable(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fbcrawler.core.adapters.browser.session.NAVIGATION_TIMEOUT_MS", 200)
    async with stalled(context):
        assert (await check_session(context)).status == "UNREACHABLE"
