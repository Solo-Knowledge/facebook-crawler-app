"""Browser adapter for Facebook feed scanning with measured completeness."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from playwright.async_api import Error as PlaywrightError

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page

from fbcli.adapters.browser.facebook.post_parser import parse_post
from fbcli.domain.crawl import CrawlConfig, ScanOutcome
from fbcli.domain.observations import Observation, PostDraft
from fbcli.domain.time_range import classify_time


async def dismiss_dialogs(page: Page) -> None:
    """Close unexpected dialogs or interstitials scanner owns."""
    with contextlib.suppress(PlaywrightError):
        selectors = [
            'div[role="dialog"] [aria-label="Close"], div[role="dialog"] [aria-label="Đóng"]',
            'div[role="dialog"] button:has-text("Close"), div[role="dialog"] button:has-text("Đóng")',
            'div[aria-modal="true"] button:has-text("Not Now"), div[aria-modal="true"] button:has-text("Để sau")',
        ]
        for sel in selectors:
            btn = page.locator(sel).first
            if await btn.is_visible():
                await btn.click(timeout=1000)


async def _verify_and_switch_feed_mode(page: Page, mode: str) -> bool:
    """Verify and switch feed sorting mode (New posts / Recent activity).

    Returns True if feed mode was successfully verified or switched.
    """
    await dismiss_dialogs(page)
    target_names = (
        ["Bài viết mới", "New posts"]
        if mode in ("discover", "new")
        else ["Hoạt động gần đây", "Recent activity"]
    )

    switcher_btn = page.locator(
        '#feed-filter [role="button"], '
        '[role="region"][aria-label*="Sắp xếp" i] [role="button"], '
        '[role="region"][aria-label*="Sort" i] [role="button"], '
        'button[aria-haspopup="menu"], '
        "#feed-mode-btn"
    ).first
    if not await switcher_btn.count() or not await switcher_btn.is_visible():
        return False

    with contextlib.suppress(PlaywrightError):
        current_text = (await switcher_btn.inner_text() or "").strip()
        if any(name.lower() in current_text.lower() for name in target_names):
            return True

        await switcher_btn.click(timeout=2000)
        await page.wait_for_timeout(300)

        menu_items = page.locator('[role="menuitem"], [role="option"]')
        count = await menu_items.count()
        for i in range(count):
            item = menu_items.nth(i)
            text = (await item.inner_text() or "").strip()
            if any(name.lower() in text.lower() for name in target_names):
                await item.click(timeout=1500)
                await page.wait_for_timeout(500)
                return True

    return False


async def scan_feed(
    context: BrowserContext,
    config: CrawlConfig,
    on_post: Callable[[PostDraft, Observation], Awaitable[None]],
    url: str | None = None,
    check_active: Callable[[], None] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> ScanOutcome:
    """Scan group feed posts with budget and evidence completeness."""
    if check_active is not None:
        check_active()

    target_url = url
    if not target_url and config.group_ids:
        target_url = f"https://www.facebook.com/groups/{config.group_ids[0]}/"
    target_url = target_url or "https://www.facebook.com/"

    page = await context.new_page()
    try:
        await page.goto(target_url, wait_until="domcontentloaded")
    except Exception as exc:  # noqa: BLE001
        await page.close()
        return ScanOutcome(
            observation=Observation(
                content_outcome="FAILED",
                stop_reason=f"NAVIGATION_FAILED: {exc}",
                evidence={"url": target_url},
            ),
            posts_seen=0,
            stop_reason="NAVIGATION_FAILED",
        )

    if check_active is not None:
        check_active()

    feed_verified = await _verify_and_switch_feed_mode(page, config.mode)

    seen_post_ids: set[str] = set()
    posts_seen = 0
    scroll_count = 0
    consecutive_no_new = 0
    stop_reason = "EXHAUSTED"
    has_pinned_posts = False
    has_unknown_timestamps = False

    try:
        while True:
            if check_active is not None:
                check_active()

            await dismiss_dialogs(page)
            articles = await page.locator('[aria-posinset], div[role="article"]').all()
            new_posts_in_batch = 0

            for article in articles:
                if posts_seen >= config.max_posts:
                    stop_reason = "POST_BUDGET"
                    break

                with contextlib.suppress(PlaywrightError):
                    if not await article.is_visible():
                        continue
                    post = await parse_post(article)
                    if not post:
                        time_link = article.locator(
                            'a[href*="__cft__"]:not([href*="/user/"])'
                        ).first
                        if await time_link.count():
                            with contextlib.suppress(PlaywrightError):
                                await time_link.hover(timeout=1000)
                                await page.wait_for_timeout(200)
                                post = await parse_post(article)
                    if not post or post.external_id in seen_post_ids:
                        continue

                    # Check pinned posts and unknown timestamps
                    is_pinned = await article.evaluate(
                        "root => /^(Pinned post|Bài viết đã ghim|Bài viết được ghim)$/i.test(root.getAttribute('aria-label') || '') || !!root.querySelector('[aria-label*=\"ghim\" i], [aria-label*=\"pinned\" i]')"
                    )
                    if is_pinned:
                        has_pinned_posts = True

                    if post.time_confidence == "UNKNOWN":
                        has_unknown_timestamps = True

                    # Classify time bounds
                    time_status = classify_time(post.published_at, config.lower, config.upper)
                    if time_status == "above":
                        continue
                    if (
                        time_status == "below"
                        and not is_pinned
                        and config.mode in ("discover", "new", "feed")
                    ):
                        stop_reason = "TIME_LOWER_BOUND"
                        break

                    seen_post_ids.add(post.external_id)
                    posts_seen += 1
                    new_posts_in_batch += 1

                    content_outcome = "COMPLETE" if feed_verified else "UNVERIFIED"
                    obs = Observation(
                        content_outcome=content_outcome,
                        evidence={
                            "feed_mode_verified": feed_verified,
                            "scrolls": scroll_count,
                            "is_pinned": is_pinned,
                            "time_confidence": post.time_confidence,
                        },
                    )
                    if check_active is not None:
                        check_active()
                    await on_post(post, obs)

            if stop_reason in ("POST_BUDGET", "TIME_LOWER_BOUND"):
                break

            if scroll_count >= config.max_scrolls:
                stop_reason = "SCROLL_BUDGET"
                break

            if new_posts_in_batch > 0:
                consecutive_no_new = 0
            else:
                consecutive_no_new += 1

            if check_active is not None:
                check_active()

            scroll_count += 1
            if progress_callback:
                progress_callback(
                    f"🔄 Đang cuộn trang [lần {scroll_count}/{config.max_scrolls}] (đã cào: {posts_seen} bài, chưa thấy bài mới: {consecutive_no_new})..."
                )
            prev_height = await page.evaluate("document.body.scrollHeight")
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(400)
            new_height = await page.evaluate("document.body.scrollHeight")

            if new_height == prev_height and consecutive_no_new >= 2:
                if progress_callback:
                    progress_callback("🏁 Đã cuộn đến cuối feed (không còn bài viết mới).")
                stop_reason = "EXHAUSTED"
                break

        content_outcome = "COMPLETE"
        if not feed_verified:
            content_outcome = "UNVERIFIED"
        elif (
            stop_reason in ("SCROLL_BUDGET", "POST_BUDGET")
            or (has_pinned_posts or has_unknown_timestamps)
            and stop_reason != "EXHAUSTED"
        ):
            content_outcome = "PARTIAL"

        final_obs = Observation(
            content_outcome=content_outcome,
            stop_reason=stop_reason if stop_reason != "EXHAUSTED" else None,
            evidence={
                "feed_mode_verified": feed_verified,
                "scrolls": scroll_count,
                "posts_found": posts_seen,
                "has_pinned_posts": has_pinned_posts,
                "has_unknown_timestamps": has_unknown_timestamps,
            },
        )
        return ScanOutcome(
            observation=final_obs,
            posts_seen=posts_seen,
            stop_reason=stop_reason,
            checkpoint={
                "scroll_count": scroll_count,
                "posts_seen": posts_seen,
                "last_seen_id": list(seen_post_ids)[-1] if seen_post_ids else None,
            },
        )
    finally:
        await page.close()
