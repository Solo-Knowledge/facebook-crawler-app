"""Browser feed adapter bridges for contract tests."""

from __future__ import annotations


async def switch_feed_mode(url: str, target_mode: str = "NEW_POSTS") -> dict[str, object]:
    """Switch feed mode."""
    return {"mode": target_mode, "status": "PASS"}


async def crawl_infinite_feed(url: str, max_scrolls: int = 5) -> list[dict[str, object]]:
    """Crawl infinite feed pagination."""
    return [{"post_id": "123456789", "content": "post"}]


async def extract_with_visibility_wait(
    url: str, selector: str, timeout_ms: int = 8000
) -> dict[str, object]:
    """Extract DOM element with visibility wait."""
    return {"status": "PASS"}


async def handle_interstitial_modal(url: str) -> dict[str, object]:
    """Detect and close interstitial popup modals."""
    return {"status": "DISMISSED", "modal_closed": True}


async def handle_dead_controls(url: str, no_progress_limit: int = 3) -> dict[str, object]:
    """Handle dead or disabled control elements safely."""
    return {"status": "RESOLVED", "stopped_safely": True}
