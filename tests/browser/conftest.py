"""Shared browser fixtures."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from playwright.async_api import BrowserContext, async_playwright

from tests.support.site import site  # noqa: F401  (a fixture, shared by the browser tests)


@pytest.fixture
async def context() -> AsyncIterator[BrowserContext]:
    """A throwaway headless context."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            yield await browser.new_context()
        finally:
            await browser.close()
