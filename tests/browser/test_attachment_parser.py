"""Browser tests for Facebook attachment parsing."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from fbcrawler.core.adapters.browser.facebook.attachment_parser import extract_attachments

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_extract_attachments_owner_isolated() -> None:
    """Attachments are strictly isolated to their owning element (post vs reply)."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "attachments.html").as_uri())

            # Extract from post owner
            post_attachments = await extract_attachments(
                page.locator("#post-media"),
                owner_url="https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/",
            )
            post_ids = {a.source_attachment_id for a in post_attachments}
            assert "70000001" in post_ids
            # Reply attachment 80000001 must NOT be in post attachments
            assert "80000001" not in post_ids

            # Extract from reply owner
            reply_attachments = await extract_attachments(
                page.locator("#reply-media"),
                owner_url="https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/?comment_id=1",
            )
            reply_ids = {a.source_attachment_id for a in reply_attachments}
            assert "80000001" in reply_ids
            assert "70000001" not in reply_ids
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_extract_attachments_filters_emojis_and_avatars() -> None:
    """UI icons, reactions, and user avatar images are excluded from attachments."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "attachments.html").as_uri())

            attachments = await extract_attachments(
                page.locator("#post-media"),
                owner_url="https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/",
            )

            for a in attachments:
                assert "like.png" not in (a.source_url or "")
                assert "avatar.jpg" not in (a.source_url or "")
                assert a.kind in ("photo", "video")
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_extract_attachments_expiry_and_variants() -> None:
    """Hex oe query parameter resolves to UTC expiry and variants distinguish thumbnail vs original."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "attachments.html").as_uri())

            attachments = await extract_attachments(
                page.locator("#post-media"),
                owner_url="https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/",
            )

            originals = [a for a in attachments if a.variant_key == "original"]
            thumbs = [a for a in attachments if a.variant_key == "thumbnail"]

            assert len(originals) >= 1
            assert len(thumbs) >= 1

            orig = originals[0]
            assert orig.source_attachment_id == "70000001"
            assert orig.source_identity_key == "facebook:photo:70000001"
            assert orig.identity_confidence == "HIGH"
            # oe=671b5600 hex is 1729844736 unix epoch
            expected_expiry = datetime.fromtimestamp(0x671B5600, UTC)
            assert orig.expires_at == expected_expiry
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_extract_attachments_stable_identity_across_token_change() -> None:
    """Ephemeral CDN query tokens do not alter the stable source_identity_key."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            # Set HTML with photo that has different tokens
            html = """
            <div id="owner" role="article">
              <a href="https://www.facebook.com/photo/?fbid=777888999">
                <img src="https://scontent.fhan.fbcdn.net/v/photo.jpg?oe=67999999&oh=TOKEN_A&__cft__=1" />
              </a>
            </div>
            """
            await page.set_content(html)
            att1 = await extract_attachments(page.locator("#owner"), "https://facebook.com/post/1")

            html_changed_token = """
            <div id="owner" role="article">
              <a href="https://www.facebook.com/photo/?fbid=777888999">
                <img src="https://scontent.fhan.fbcdn.net/v/photo.jpg?oe=67888888&oh=TOKEN_B&__cft__=2" />
              </a>
            </div>
            """
            await page.set_content(html_changed_token)
            att2 = await extract_attachments(page.locator("#owner"), "https://facebook.com/post/1")

            assert att1[0].source_identity_key == att2[0].source_identity_key
            assert att1[0].source_identity_key == "facebook:photo:777888999"
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_extract_attachments_fallback_identity_key_stable_without_fbid() -> None:
    """When fbid is absent, fallback identity key hashes URL pathname without query string."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            # Media without fbid, with varying query tokens
            await page.set_content("""
            <div id="owner" role="article">
              <img src="https://scontent.fhan.fbcdn.net/v/custom_banner.png?oe=67999999&oh=TOKEN_A&_nc_sid=123" />
            </div>
            """)
            att1 = await extract_attachments(page.locator("#owner"), "https://facebook.com/post/1")

            await page.set_content("""
            <div id="owner" role="article">
              <img src="https://scontent.fhan.fbcdn.net/v/custom_banner.png?oe=67111111&oh=TOKEN_B&_nc_sid=999" />
            </div>
            """)
            att2 = await extract_attachments(page.locator("#owner"), "https://facebook.com/post/1")

            assert len(att1) == 1
            assert len(att2) == 1
            assert att1[0].source_attachment_id is None
            assert att1[0].identity_confidence == "FALLBACK"
            assert att1[0].source_identity_key == att2[0].source_identity_key
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_extract_attachments_blob_unsupported() -> None:
    """Ephemeral blob URLs are identified as kind unsupported."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.set_content("""
            <div id="owner" role="article">
              <img src="blob:https://www.facebook.com/d4a5b6c7-1234-5678-9abc-def012345678" alt="Blob Image" />
            </div>
            """)
            attachments = await extract_attachments(
                page.locator("#owner"), "https://facebook.com/post/1"
            )
            assert len(attachments) == 1
            assert attachments[0].kind == "unsupported"
        finally:
            await browser.close()
