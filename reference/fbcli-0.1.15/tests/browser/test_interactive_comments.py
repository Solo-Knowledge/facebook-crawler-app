"""Interactive browser tests exercising comment filters and nested reply unfolding (TC-BROWSER-03, TC-BROWSER-04)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.contracts import require_callable
from tests.support.web import local_site

PAGES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_tc_browser_03_all_comments_expansion() -> None:
    """TC-BROWSER-03: Switch comment filter dropdown from Most Relevant to All Comments."""
    expand_comments_fn = require_callable(
        "fbcli.adapters.browser.comments",
        "switch_to_all_comments",
        tc_id="TC-BROWSER-03",
        business_task="B12",
    )
    with local_site("comments_nested", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/comments_nested.html"
        try:
            res = await expand_comments_fn(url)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-03 (B12): switch_to_all_comments missing or raised exception",
                pytrace=False,
            )

        assert isinstance(res, dict)
        assert res.get("filter") == "ALL_COMMENTS"
        assert res.get("comments_count", 0) >= 3


@pytest.mark.asyncio
async def test_tc_browser_04_nested_replies_unfolding() -> None:
    """TC-BROWSER-04: Unfold nested replies bounded by max_comments_per_post budget."""
    unfold_fn = require_callable(
        "fbcli.adapters.browser.comments",
        "unfold_nested_replies",
        tc_id="TC-BROWSER-04",
        business_task="B12",
    )
    with local_site("comments_nested", root_path=PAGES_DIR) as site:
        url = f"{site.base_url}/comments_nested.html"
        try:
            replies = await unfold_fn(url, max_comments=10)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                "TC-BROWSER-04 (B12): unfold_nested_replies missing or raised exception",
                pytrace=False,
            )

        assert isinstance(replies, list)
        assert len(replies) >= 2
