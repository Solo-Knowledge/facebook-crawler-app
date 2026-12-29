"""Browser adapter for Facebook group discovery."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence

from playwright.async_api import BrowserContext

from fbcrawler.core.domain.groups import GroupInfo, ScanEvidence

_GROUP_URL_PATTERN = re.compile(r"/groups/([a-zA-Z0-9._-]+)")
_EXCLUDED_PATHS = frozenset(
    {"feed", "joins", "joined", "discover", "create", "notifications", "search"}
)


async def scan_joined_groups(
    context: BrowserContext,
    max_scrolls: int,
    on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
    url: str | None = None,
) -> ScanEvidence:
    """Discover joined Facebook groups by navigating and scrolling."""
    target_url = url or "https://www.facebook.com/groups/joins/"
    page = await context.new_page()

    try:
        await page.goto(target_url, wait_until="domcontentloaded")
    except Exception as exc:  # noqa: BLE001
        await page.close()
        return ScanEvidence(
            outcome="FAILED",
            stop_reason=f"NAVIGATION_FAILED: {exc}",
            evidence={"url": target_url},
        )

    seen_ids: set[str] = set()
    scroll_count = 0
    consecutive_no_new = 0

    try:
        while scroll_count < max_scrolls:
            # Query all links matching group patterns
            links = await page.locator("a[href*='/groups/']").all()
            new_batch: list[GroupInfo] = []

            for link in links:
                href = await link.get_attribute("href")
                if not href:
                    continue

                match = _GROUP_URL_PATTERN.search(href)
                if not match:
                    continue

                group_id = match.group(1).strip()
                if group_id.lower() in _EXCLUDED_PATHS:
                    continue

                if group_id not in seen_ids:
                    seen_ids.add(group_id)
                    raw_text = await link.inner_text()
                    name = raw_text.strip() if raw_text else None
                    canonical_url = f"https://www.facebook.com/groups/{group_id}/"
                    new_batch.append(
                        GroupInfo(
                            external_id=group_id,
                            name=name or None,
                            canonical_url=canonical_url,
                        )
                    )

            if new_batch:
                await on_batch(new_batch)
                consecutive_no_new = 0
            else:
                consecutive_no_new += 1

            # Check if reached bottom or finished
            scroll_count += 1
            prev_height = await page.evaluate("document.body.scrollHeight")
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(300)
            new_height = await page.evaluate("document.body.scrollHeight")

            if new_height == prev_height and consecutive_no_new >= 2:
                # No more content loading
                return ScanEvidence(
                    outcome="COMPLETE",
                    stop_reason=None,
                    evidence={"scrolls": scroll_count, "groups_found": len(seen_ids)},
                )

        # Hit scroll budget
        outcome = "PARTIAL" if seen_ids else "UNVERIFIED"
        return ScanEvidence(
            outcome=outcome,
            stop_reason="SCROLL_BUDGET",
            evidence={"scrolls": scroll_count, "groups_found": len(seen_ids)},
        )
    finally:
        await page.close()
