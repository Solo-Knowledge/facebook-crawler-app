"""Browser tests for Facebook comment parsing."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from fbcrawler.core.adapters.browser.facebook.comment_parser import parse_comments

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_parse_comments_hierarchy_and_fields() -> None:
    """Comments preserve parent-reply hierarchy, actor IDs, timestamps, and attachments."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=100,
            )

            by_id = {c.external_id: c for c in comments}

            # 101 is root comment
            assert "101" in by_id
            c101 = by_id["101"]
            assert c101.parent_external_id is None
            assert c101.actor is not None
            assert c101.actor.name == "Le Thi C"
            assert c101.actor.external_id == "800000001"
            assert c101.actor.url == "https://www.facebook.com/profile.php?id=800000001"
            assert "Root comment text here" in (c101.content or "")
            # Mentions and links remain part of text
            assert "Nguyen Van A" in (c101.content or "")
            assert c101.published_at is not None
            assert c101.id_confidence == "HIGH"

            # 102 is reply to 101
            assert "102" in by_id
            c102 = by_id["102"]
            assert c102.parent_external_id == "101"
            assert c102.actor is not None
            assert c102.actor.name == "Nguyen Van A"
            assert len(c102.attachments) == 1
            assert c102.attachments[0].source_attachment_id == "80000001"

            # 103 is deep reply to 102
            assert "103" in by_id
            c103 = by_id["103"]
            assert c103.parent_external_id in ("102", "101")
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_reply_does_not_steal_parent_comment_id() -> None:
    """Reply lacking data-commentid must not steal ancestor comment ID via DOM traversal."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=100,
            )

            child = next(
                (c for c in comments if c.actor and c.actor.name == "Child Author"),
                None,
            )
            assert child is not None
            # Child must not steal parent ID 201
            assert child.external_id != "201"
            assert child.id_confidence == "FALLBACK"
            assert child.external_id.startswith("comment_hash_")
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_comments_skips_removed_and_deleted() -> None:
    """Deleted, removed, and aria-disabled placeholders are skipped."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=100,
            )

            # Neither li-removed nor li-deleted should appear in extracted comments
            for c in comments:
                assert "Bình luận đã bị xóa" not in (c.content or "")
                assert "Comment removed" not in (c.content or "")
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_comments_max_count_budget() -> None:
    """Extraction adheres to max_count limit."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=2,
            )
            assert len(comments) == 2
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_comments_hash_fallback() -> None:
    """Comment with no URL and no data-commentid generates stable hash fallback."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=100,
            )

            fallback_comments = [c for c in comments if c.id_confidence == "FALLBACK"]
            assert len(fallback_comments) >= 1
            fb = fallback_comments[0]
            assert fb.external_id.startswith("comment_hash_")
            assert "Comment with no URL" in (fb.content or "")
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_comments_media_only() -> None:
    """Media-only comment with empty text body is extracted."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "comments_dialog.html").as_uri())

            comments = await parse_comments(
                page.locator("#comments-container"),
                post_id="1000000000001",
                max_count=100,
            )

            by_id = {c.external_id: c for c in comments}
            assert "104" in by_id
            c104 = by_id["104"]
            assert c104.content in ("", None)
            assert len(c104.attachments) == 1
            assert c104.attachments[0].source_attachment_id == "80000004"
        finally:
            await browser.close()
