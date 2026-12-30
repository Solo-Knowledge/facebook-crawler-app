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


STORY = '<div data-ad-rendering-role="story_message">Nội dung giả.</div>'
COMMENT = (
    '<div role="article" data-commentid="21"><div dir="auto">Bình luận giả.</div>'
    '<a href="https://www.facebook.com/groups/123/posts/222/?comment_id=21">1 giờ</a></div>'
)


@pytest.mark.parametrize(
    "html",
    [
        f'<div role="article">{STORY}{COMMENT}</div>',
        f'<div role="article"><a href="#">1 giờ</a>{STORY}{COMMENT}</div>',
        f'<div aria-posinset="1"><div role="article">{STORY}{COMMENT}</div></div>',
    ],
)
async def test_post_without_own_link_is_identified_by_a_comment_permalink(
    context: BrowserContext, html: str
) -> None:
    page = await context.new_page()
    await page.set_content(html)

    post = await parse_post(page.locator("body > *"))

    assert post is not None
    assert post.external_id == "222"


async def test_link_in_a_comment_text_does_not_identify_the_post(
    context: BrowserContext,
) -> None:
    link = '<a href="https://www.facebook.com/groups/123/posts/999/?comment_id=5">bài kia</a>'
    html = f'<div role="article">{STORY}{COMMENT.replace("Bình luận giả.", link)}</div>'
    page = await context.new_page()
    await page.set_content(html.replace("posts/222/?comment_id=21", "?x=1"))

    assert await parse_post(page.locator("body > *")) is None


@pytest.mark.parametrize(
    "href",
    [
        "/groups/123/posts/999/",
        "/groups/456/permalink/999/?ref=share",
        "/trang.gia/posts/999",
        "/trang.gia/posts/pfbid0abc",
        "/permalink.php?story_fbid=999&id=5",
    ],
)
@pytest.mark.parametrize("own", ["Vừa xong giả", "20 tháng 6, 2026"])
async def test_time_of_a_shared_post_is_not_the_time_of_the_post(
    context: BrowserContext, href: str, own: str
) -> None:
    page = await context.new_page()
    await page.set_content(
        f'<div role="article"><a href="/groups/123/posts/222/">{own}</a>{STORY}'
        f'<a href="{href}">10 tháng 5, 2026</a></div>'
    )

    post = await parse_post(page.locator("body > *"))

    assert post is not None
    assert post.external_id == "222"
    assert post.published_at_raw == (own if own[0] == "2" else None)
    assert (post.published_at is None) == (own[0] != "2")


@pytest.mark.parametrize(
    "href", ["#", "/groups/123/posts/222/?ref=x", "/groups/123/posts/pfbid0/"]
)
async def test_time_label_that_may_be_its_own_is_kept(context: BrowserContext, href: str) -> None:
    page = await context.new_page()
    await page.set_content(
        f'<div role="article"><a href="/groups/123/posts/222/">x</a>{STORY}'
        f'<a href="{href}">10 tháng 5, 2026</a></div>'
    )

    post = await parse_post(page.locator("body > *"))

    assert post is not None
    assert post.published_at_raw == "10 tháng 5, 2026"


OBJECT_LINKS = [
    "/trang.gia/videos/99/",
    "/reel/99/",
    "/watch/?v=99",
    "/photo/?fbid=99",
    "/trang.gia/photos/a.1/99/",
    "/photo.php?fbid=99",
]


@pytest.mark.parametrize("href", OBJECT_LINKS)
async def test_time_of_a_shared_object_is_not_the_time_of_the_post(
    context: BrowserContext, href: str
) -> None:
    shared = f'<a href="{href}">10 tháng 5, 2026</a>'
    page = await context.new_page()
    await page.set_content(
        f'<div role="article"><a href="/groups/123/posts/222/">Xem</a>{STORY}{shared}</div>'
        # Its own link is known only from a comment: the shared item stays under the text.
        f'<div role="article">{STORY}{shared}{COMMENT}</div>'
    )

    for index in range(2):
        post = await parse_post(page.locator("body > *").nth(index))
        assert post is not None
        assert (post.external_id, post.published_at) == ("222", None)


@pytest.mark.parametrize("href", OBJECT_LINKS)
async def test_own_time_link_may_lead_to_an_object(context: BrowserContext, href: str) -> None:
    page = await context.new_page()
    await page.set_content(
        f'<div role="article"><a href="{href}">10 tháng 5, 2026</a>{STORY}{COMMENT}</div>'
    )

    post = await parse_post(page.locator("body > *"))

    assert post is not None
    assert post.published_at_raw == "10 tháng 5, 2026"


def test_canonical_post_permalink_of_a_post_named_in_the_query() -> None:
    group = "https://www.facebook.com/groups/123/"

    assert canonical_post_permalink(f"{group}?multi_permalinks=45&__cft__[0]=A") == (
        f"{group}posts/45/"
    )
    assert canonical_post_permalink(f"{group}?multi_permalinks=45%2C46") is None
    assert canonical_post_permalink(f"{group}?multi_permalinks=abc") is None
    assert canonical_post_permalink(group) is None
