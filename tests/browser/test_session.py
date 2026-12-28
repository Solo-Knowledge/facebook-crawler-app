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


async def test_timeout_is_unreachable(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fbcrawler.core.adapters.browser.session.NAVIGATION_TIMEOUT_MS", 200)
    async with stalled(context):
        assert (await check_session(context)).status == "UNREACHABLE"
