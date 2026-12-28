"""Fake facebook.com served through context routing; no request leaves the machine."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from weakref import WeakKeyDictionary

from playwright.async_api import BrowserContext, Error, Route

ACCOUNT_ID = "100000000000001"

_SITES: WeakKeyDictionary[BrowserContext, dict[str, str]] = WeakKeyDictionary()


async def serve(context: BrowserContext, url: str, html: str, *, logged_in: bool = True) -> None:
    """Answer `url` with `html` and block every other request made by the context.

    Calling it again adds another url or replaces the HTML of one already served.
    """
    pages = _SITES.get(context)
    if pages is None:
        pages = _SITES[context] = {}

        async def handle(route: Route) -> None:
            body = pages.get(route.request.url)
            if body is None:
                await route.abort()
            else:
                await route.fulfill(body=body, content_type="text/html; charset=utf-8")

        await context.route("**/*", handle)
    pages[url] = html
    if logged_in:
        await context.add_cookies(
            [
                {
                    "name": "c_user",
                    "value": ACCOUNT_ID,
                    "domain": ".facebook.com",
                    "path": "/",
                    "secure": True,
                }
            ]
        )


@contextlib.asynccontextmanager
async def stalled(context: BrowserContext) -> AsyncIterator[None]:
    """Leave every request of the context unanswered while the block runs."""
    held: list[Route] = []

    async def hold(route: Route) -> None:
        held.append(route)

    await context.route("**/*", hold)
    try:
        yield
    finally:
        for route in held:
            with contextlib.suppress(Error):
                await route.abort()
