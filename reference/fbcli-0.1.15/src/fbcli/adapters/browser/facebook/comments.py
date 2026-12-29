"""Browser adapter for Facebook comment refresh and hierarchical expansion."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from playwright.async_api import Error as PlaywrightError

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext

from fbcli.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    parse_comments,
)
from fbcli.adapters.browser.facebook.feed import dismiss_dialogs
from fbcli.adapters.browser.facebook.post_parser import parse_post
from fbcli.domain.crawl import CrawlConfig, ScanOutcome
from fbcli.domain.observations import Observation, PostDraft


async def refresh_comments(
    context: BrowserContext,
    permalink: str,
    config: CrawlConfig,
    on_snapshot: Callable[[PostDraft, Observation], Awaitable[None]],
    check_active: Callable[[], None] | None = None,
) -> ScanOutcome:
    """Refresh post comments with hierarchical expansion and completeness."""
    if check_active is not None:
        check_active()

    page = await context.new_page()
    try:
        await page.goto(permalink, wait_until="domcontentloaded")
    except Exception as exc:  # noqa: BLE001
        await page.close()
        return ScanOutcome(
            observation=Observation(
                content_outcome="COMPLETE",
                comments_outcome="FAILED",
                stop_reason=f"NAVIGATION_FAILED: {exc}",
                evidence={"permalink": permalink},
            ),
            posts_seen=0,
            stop_reason="NAVIGATION_FAILED",
        )

    if check_active is not None:
        check_active()

    await dismiss_dialogs(page)

    # Verify and switch comment ranking to All comments / Tất cả bình luận
    filter_verified = False
    comment_filter_btn = page.locator(
        '[role="region"][aria-label*="bình luận" i] [role="button"], [role="region"][aria-label*="comments" i] [role="button"], #comment-filter [role="button"], button[aria-haspopup="menu"]'
    ).first
    if await comment_filter_btn.count() and await comment_filter_btn.is_visible():
        with contextlib.suppress(PlaywrightError):
            await comment_filter_btn.click(timeout=2000)
            await page.wait_for_timeout(300)
            menu_items = page.locator('[role="menuitem"], [role="option"]')
            count = await menu_items.count()
            for i in range(count):
                item = menu_items.nth(i)
                text = (await item.inner_text() or "").strip()
                if any(
                    name.lower() in text.lower() for name in ["tất cả bình luận", "all comments"]
                ):
                    await item.click(timeout=1500)
                    await page.wait_for_timeout(500)
                    filter_verified = True
                    break

    if not filter_verified:
        all_btn = page.locator("text=/All comments|Tất cả bình luận/i").first
        if await all_btn.count() and await all_btn.is_visible():
            with contextlib.suppress(PlaywrightError):
                await all_btn.click(timeout=1000)
                filter_verified = True

    # Expand load more comments / view replies until budget or exhaustion
    scroll_attempts = 0
    max_comment_scrolls = 20
    stop_reason = "EXHAUSTED"

    while scroll_attempts < max_comment_scrolls:
        if check_active is not None:
            check_active()

        await dismiss_dialogs(page)

        # Check total current comments + replies count
        current_count = await page.locator(COMMENT_SELECTOR).count()
        if current_count >= config.max_comments_per_post:
            stop_reason = "COMMENT_BUDGET"
            break

        # Look for expand buttons for comments or replies
        expand_btn = page.locator(
            '[role="button"]:has-text("Xem thêm bình luận"), [role="button"]:has-text("View more comments"), '
            '[role="button"]:has-text("Xem câu trả lời"), [role="button"]:has-text("Xem phản hồi"), '
            '[role="button"]:has-text("View replies"), [role="button"]:has-text("View reply"), '
            'button:has-text("Xem thêm bình luận"), button:has-text("View more comments"), '
            'button:has-text("câu trả lời"), button:has-text("phản hồi"), button:has-text("replies")'
        ).first

        if await expand_btn.count() and await expand_btn.is_visible():
            with contextlib.suppress(PlaywrightError):
                await expand_btn.click(timeout=1500)
                await page.wait_for_timeout(400)
                scroll_attempts += 1
                continue
        break

    # Parse main post draft
    article = page.locator('div[role="article"]').first
    post_draft = None
    if await article.count() and await article.is_visible():
        post_draft = await parse_post(article)

    # Parse comments container
    container = page.locator(
        'div[role="dialog"], div[role="region"][aria-label*="bình luận" i], div[role="region"][aria-label*="comments" i], #comments-container'
    ).first
    if not await container.count() or not await container.is_visible():
        container = page.locator("body")

    comments_list = await parse_comments(
        container,
        post_id=post_draft.external_id if post_draft else "1",
        max_count=config.max_comments_per_post,
    )

    if post_draft:
        post_draft = PostDraft(
            external_id=post_draft.external_id,
            permalink=post_draft.permalink,
            actor=post_draft.actor,
            content=post_draft.content,
            published_at=post_draft.published_at,
            published_at_raw=post_draft.published_at_raw,
            time_confidence=post_draft.time_confidence,
            comments=tuple(comments_list),
            attachments=post_draft.attachments,
        )
    else:
        post_draft = PostDraft(
            external_id="1",
            permalink=permalink,
            comments=tuple(comments_list),
        )

    # Determine completeness outcome
    if not filter_verified:
        comments_outcome = "UNVERIFIED"
        stop_reason = "UNVERIFIED_FILTER"
    elif stop_reason == "COMMENT_BUDGET" or len(comments_list) >= config.max_comments_per_post:
        comments_outcome = "PARTIAL"
        stop_reason = "COMMENT_BUDGET"
    else:
        comments_outcome = "COMPLETE"
        stop_reason = "EXHAUSTED"

    obs = Observation(
        content_outcome="COMPLETE",
        comments_outcome=comments_outcome,
        stop_reason=stop_reason if stop_reason != "EXHAUSTED" else None,
        evidence={
            "comment_filter_verified": filter_verified,
            "comments_count": len(comments_list),
        },
    )

    if check_active is not None:
        check_active()

    await on_snapshot(post_draft, obs)

    return ScanOutcome(
        observation=obs,
        posts_seen=1,
        stop_reason=stop_reason,
        checkpoint={
            "comments_count": len(comments_list),
            "comment_filter_verified": filter_verified,
        },
    )
