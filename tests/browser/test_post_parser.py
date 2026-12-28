"""Browser tests for Facebook post parsing."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import BrowserContext, async_playwright

from fbcrawler.core.adapters.browser.facebook.post_parser import (
    canonical_post_permalink,
    parse_post,
)

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"


def test_canonical_post_permalink_relative_urls() -> None:
    """Relative permalink URLs are resolved to full facebook.com canonical permalink."""
    rel = "/groups/pythonvietnam/posts/1000000000001/"
    canonical = canonical_post_permalink(rel)
    assert canonical == "https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/"


@pytest.mark.asyncio
async def test_parse_post_standard() -> None:
    """Standard post extracts clean author, expanded body, timestamp, and isolated attachments."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#post-main"))
            assert post is not None
            assert post.external_id == "1000000000001"
            assert (
                post.permalink
                == "https://www.facebook.com/groups/pythonvietnam/posts/1000000000001/"
            )
            assert post.actor is not None
            assert post.actor.name == "Nguyen Van A"
            assert post.actor.external_id == "900000001"
            assert "900000001" in (post.actor.url or "")
            assert "complete update with detailed code examples" in (post.content or "")

            assert post.published_at is not None
            assert post.time_confidence in ("HIGH", "MEDIUM")

            # Post must isolate its attachments from nested comments
            assert len(post.attachments) == 1
            assert post.attachments[0].source_attachment_id == "50000001"
            assert post.attachments[0].variant_key == "original"
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_post_rejects_comment_article() -> None:
    """Comment article masquerading at feed level is rejected."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#comment-article"))
            assert post is None
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_post_rejects_story_without_permalink() -> None:
    """Stories without post permalink are rejected to prevent using author or photo URLs."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#story-no-permalink"))
            assert post is None
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_post_derives_permalink_from_comment_link() -> None:
    """Post permalink is derived from own comment link if direct permalink link absent."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#post-derived-permalink"))
            assert post is not None
            assert post.external_id == "1000000000002"
            assert (
                post.permalink
                == "https://www.facebook.com/groups/pythonvietnam/posts/1000000000002/"
            )
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_post_media_only() -> None:
    """Media-only post with no text body is extracted successfully."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#post-media-only"))
            assert post is not None
            assert post.external_id == "1000000000003"
            assert post.content in (None, "")
            assert len(post.attachments) == 1
            assert post.attachments[0].source_attachment_id == "50000003"
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_parse_post_anonymous_author() -> None:
    """Post with unknown or anonymous author sets actor to None."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page()
            await page.goto((FIXTURES_PAGES / "post.html").as_uri())

            post = await parse_post(page.locator("#post-anonymous"))
            assert post is not None
            assert post.external_id == "1000000000004"
            assert post.actor is None
        finally:
            await browser.close()


async def test_feed_item_wrapper_keeps_the_permalink_of_its_article(
    context: BrowserContext,
) -> None:
    link = "https://www.facebook.com/groups/123/posts/222/"
    comment = (
        '<div role="article" aria-label="Bình luận của Người Giả">'
        '<a href="https://www.facebook.com/groups/123/posts/999/">bài kia</a></div>'
    )
    page = await context.new_page()
    await page.set_content(
        f'<div aria-posinset="1">{comment}<div role="article"><a href="{link}">1 giờ</a></div></div>'
    )

    post = await parse_post(page.locator("[aria-posinset]"))

    assert post is not None
    assert post.external_id == "222"
