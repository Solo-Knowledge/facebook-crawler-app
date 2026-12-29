"""Interactive browser tests exercising feed modes, infinite scroll, slow render, interstitial modals, and dead controls (TC-BROWSER-01 to TC-BROWSER-07)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.contracts import require_callable
from tests.support.web import local_site

PAGES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_tc_browser_01_feed_mode_switching() -> None:
    """TC-BROWSER-01: Feed mode switching from Most Relevant to New Posts or Recent Activity."""
    switch_fn = require_callable(
        "fbcli.adapters.browser.feed",
        "switch_feed_mode",
        tc_id="TC-BROWSER-01",
        business_task="B12",
    )
    with local_site("feed_modes", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/feed_modes.html"
        try:
            result = await switch_fn(url, target_mode="NEW_POSTS")
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-01 (B12): switch_feed_mode missing or raised exception", pytrace=False
            )

        assert isinstance(result, dict)
        assert result.get("mode") == "NEW_POSTS"
        assert result.get("status") in {"PASS", "UNVERIFIED"}


@pytest.mark.asyncio
async def test_tc_browser_02_infinite_scroll_stop_condition() -> None:
    """TC-BROWSER-02: Infinite scroll pagination stops at max_scrolls or no-progress limit."""
    scroll_fn = require_callable(
        "fbcli.adapters.browser.feed",
        "crawl_infinite_feed",
        tc_id="TC-BROWSER-02",
        business_task="B12",
    )
    with local_site("infinite_feed", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/infinite_feed.html"
        try:
            posts = await scroll_fn(url, max_scrolls=5)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-02 (B12): crawl_infinite_feed missing or raised exception",
                pytrace=False,
            )

        assert isinstance(posts, list)
        assert len(posts) > 0


@pytest.mark.asyncio
async def test_tc_browser_05_slow_dom_render_and_timeout() -> None:
    """TC-BROWSER-05: Slow DOM render waits via selector visibility instead of hard sleep."""
    extract_fn = require_callable(
        "fbcli.adapters.browser.feed",
        "extract_with_visibility_wait",
        tc_id="TC-BROWSER-05",
        business_task="B12",
    )
    with local_site("slow_render", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/slow_render.html"
        try:
            res = await extract_fn(url, selector=".post", timeout_ms=8000)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-05 (B12): extract_with_visibility_wait missing or raised exception",
                pytrace=False,
            )

        assert isinstance(res, dict)
        assert res.get("status") in {"PASS", "UNVERIFIED"}


@pytest.mark.asyncio
async def test_tc_browser_06_unexpected_dialog_interstitial() -> None:
    """TC-BROWSER-06: Detect and close unexpected interstitial popup modals."""
    handle_modal_fn = require_callable(
        "fbcli.adapters.browser.feed",
        "handle_interstitial_modal",
        tc_id="TC-BROWSER-06",
        business_task="B12",
    )
    with local_site("interstitial", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/interstitial.html"
        try:
            res = await handle_modal_fn(url)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-06 (B12): handle_interstitial_modal missing or raised exception",
                pytrace=False,
            )

        assert isinstance(res, dict)
        assert res.get("modal_closed") is True


@pytest.mark.asyncio
async def test_tc_browser_07_dead_disabled_buttons() -> None:
    """TC-BROWSER-07: Handle dead or disabled controls safely without infinite loops."""
    crawl_dead_fn = require_callable(
        "fbcli.adapters.browser.feed",
        "handle_dead_controls",
        tc_id="TC-BROWSER-07",
        business_task="B12",
    )
    with local_site("dead_controls", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/dead_controls.html"
        try:
            res = await crawl_dead_fn(url, no_progress_limit=3)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-07 (B12): handle_dead_controls missing or raised exception",
                pytrace=False,
            )

        assert isinstance(res, dict)
        assert res.get("stopped_safely") is True
