"""Comment parser adapter for Facebook comments and replies."""

from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urljoin, urlparse, urlunparse

from playwright.async_api import Error as PlaywrightError

if TYPE_CHECKING:
    from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.attachment_parser import extract_attachments
from fbcrawler.core.domain.observations import ActorDraft, CommentDraft
from fbcrawler.core.domain.time_range import parse_time

COMMENT_SELECTOR = (
    'div[role="article"], div[aria-label^="Comment by" i], div[aria-label^="Bình luận của" i]'
)


# Whether one article shows by itself that it is a comment; posts can be articles too.
IS_MARKED_JS = """(node, selector) => {
    const story = '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]';
    const own = query => Array.from(node.querySelectorAll(query))
        .filter(element => element.closest(selector) === node);
    return node.hasAttribute('data-commentid')
        || /^(Comment by|Bình luận của|Reply by|Phản hồi|Trả lời)/i
            .test(node.getAttribute('aria-label') || '')
        || (!own(story).length && own('a[href]')
            .some(a => /[?&](reply_)?comment_id=/.test(a.getAttribute('href'))));
}"""
_IS_COMMENT_JS = f"""(elements, selector) => {{
    const marked = {IS_MARKED_JS};
    return elements.map(element => {{
        for (let node = element; node; node = node.parentElement?.closest(selector)) {{
            if (marked(node, selector)) return true;
        }}
        return false;
    }});
}}"""


async def comment_flags(elements: Locator) -> list[bool]:
    """Tell for each element whether it belongs to a comment."""
    flags: list[bool] = await elements.evaluate_all(_IS_COMMENT_JS, COMMENT_SELECTOR)
    return flags


def clean_profile_url(raw_url: str) -> str:
    """Clean tracking query parameters from profile URL."""
    try:
        parsed = urlparse(raw_url)
        path = parsed.path
        query = ""
        if path == "/profile.php":
            qs = parse_qs(parsed.query)
            if "id" in qs:
                query = f"id={qs['id'][0]}"
        return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, query, ""))
    except ValueError:
        return raw_url


def extract_comment_id_from_url(raw_url: str) -> str | None:
    """Extract comment or reply ID from permalink URL."""
    try:
        parsed = urlparse(raw_url)
        qs = parse_qs(parsed.query)
        if "reply_comment_id" in qs:
            return qs["reply_comment_id"][0]
        if "comment_id" in qs:
            return qs["comment_id"][0]
        return None
    except ValueError:
        return None


def generate_comment_hash_id(post_id: str, author_url: str, content: str) -> str:
    """Generate stable fallback ID for comment lacking native ID."""
    digest = hashlib.md5(f"{post_id}_{author_url}_{content}".encode()).hexdigest()[:16]
    return f"comment_hash_{digest}"


async def _is_removed(element: Locator) -> bool:
    """Whether the element only stands where a removed or disabled comment was."""
    removed: bool = await element.evaluate(
        "(root, selector) => {"
        "  if (root.getAttribute('aria-disabled') === 'true') return true;"
        "  const clone = root.cloneNode(true);"
        '  clone.querySelectorAll(`${selector}, [role="button"], button`).forEach(el => el.remove());'
        "  return /^(Comment removed|Comment deleted|Bình luận đã bị xóa)\\.?$/i.test(clone.textContent?.trim() || '');"
        "}",
        COMMENT_SELECTOR,
    )
    return removed


async def parse_comment_article(
    element: Locator,
    post_id: str,
    parent_comment_id: str | None = None,
) -> CommentDraft | None:
    """Parse single comment element into CommentDraft."""
    if await _is_removed(element):
        return None

    # Expand See more button if present
    expansion_indexes: list[int] = await element.evaluate(
        "(root, selector) => Array.from(root.querySelectorAll('[role=\"button\"], button')).flatMap((button, i) => {"
        "  const name = button.getAttribute('aria-label') || button.textContent?.trim() || '';"
        "  return button.closest(selector) === root && /^(See more|Xem thêm)$/i.test(name) ? [i] : [];"
        "})",
        COMMENT_SELECTOR,
    )
    for i in expansion_indexes:
        btn = element.locator('[role="button"], button').nth(i)
        with contextlib.suppress(PlaywrightError):
            if await btn.is_visible() and await btn.is_enabled():
                await btn.click(timeout=1500)
                break

    fields = await element.evaluate(
        "(root, selector) => {"
        "  const own = Array.from(root.querySelectorAll('a, div[dir=\"auto\"], time')).filter(el => el.closest(selector) === root);"
        "  const links = own.filter(el => el.tagName === 'A');"
        "  const time = links.find(el => /comment_id=/.test(el.getAttribute('href') || ''));"
        "  const author = links.find(el => {"
        "    const href = el.getAttribute('href') || '';"
        "    return href && !/comment_id=|\\/posts\\/|\\/permalink\\/|\\/photo|\\/reel/.test(href) && !!el.textContent?.trim();"
        "  });"
        "  const content = own.find(el => el.matches('div[dir=\"auto\"]') && (!author || !el.contains(author)) && (!time || !el.contains(time)));"
        "  const href = time?.getAttribute('href') || '';"
        "  let parent = null;"
        "  try {"
        "    const u = new URL(href || '/', 'https://www.facebook.com');"
        "    if (u.searchParams.has('reply_comment_id')) {"
        "      parent = u.searchParams.get('comment_id');"
        "    }"
        "  } catch {}"
        "  const commentId = root.getAttribute('data-commentid') || null;"
        "  const hasMedia = !!root.querySelector('img, video');"
        "  return {"
        "    commentId,"
        "    name: author?.textContent?.trim() || 'Unknown',"
        "    authorHref: author?.getAttribute('href') || '',"
        "    content: content?.textContent?.trim() || '',"
        "    href,"
        "    parent,"
        "    publishedAt: own.find(el => el.tagName === 'TIME')?.getAttribute('datetime') || time?.getAttribute('aria-label') || time?.textContent?.trim() || null,"
        "    hasMedia"
        "  };"
        "}",
        COMMENT_SELECTOR,
    )

    if (
        not fields["href"]
        and not fields["authorHref"]
        and not fields["content"]
        and not fields["hasMedia"]
    ):
        return None

    native_id = fields["commentId"] or extract_comment_id_from_url(fields["href"])
    id_confidence = "HIGH" if native_id else "FALLBACK"
    author_href = fields["authorHref"]
    profile_url = (
        clean_profile_url(urljoin("https://www.facebook.com", author_href)) if author_href else ""
    )
    external_id = native_id or generate_comment_hash_id(post_id, profile_url, fields["content"])
    external_parent_id = fields["parent"] or parent_comment_id

    published_at_raw = fields.get("publishedAt")
    published_at = None
    time_confidence = "UNKNOWN"
    if published_at_raw:
        parsed_t = parse_time(published_at_raw, datetime.now(UTC))
        published_at = parsed_t.instant
        time_confidence = parsed_t.confidence

    actor = None
    if fields["name"] and fields["name"] != "Unknown":
        ext_actor_id = None
        if profile_url:
            parsed_p = urlparse(profile_url)
            uid_match = re.search(r"/user/(\d+)", parsed_p.path)
            if uid_match:
                ext_actor_id = uid_match.group(1)
            elif parsed_p.path == "/profile.php":
                qs = parse_qs(parsed_p.query)
                if "id" in qs:
                    ext_actor_id = qs["id"][0]

        identity_key = (
            f"facebook:actor:{ext_actor_id}"
            if ext_actor_id
            else f"facebook:actor:name_{fields['name']}"
        )
        actor = ActorDraft(
            identity_key=identity_key,
            external_id=ext_actor_id,
            url=profile_url or None,
            name=fields["name"],
        )

    attachments = tuple(
        await extract_attachments(
            element, fields["href"] or f"https://www.facebook.com/posts/{post_id}"
        )
    )

    return CommentDraft(
        external_id=external_id,
        id_confidence=id_confidence,
        parent_external_id=external_parent_id,
        actor=actor,
        permalink=fields["href"] or None,
        content=fields["content"] or None,
        published_at=published_at,
        published_at_raw=published_at_raw,
        time_confidence=time_confidence,
        attachments=attachments,
    )


async def parse_comments(
    container: Locator,
    post_id: str,
    max_count: int,
    *,
    include: Sequence[bool] | None = None,
    unparsed: list[int] | None = None,
) -> list[CommentDraft]:
    """Parse comments and replies from container up to max_count limit.

    `include` says, per matching element, whether to read it. The indexes of elements that
    should have given a comment but did not are added to `unparsed`.
    """
    if max_count <= 0:
        return []

    items = container.locator(COMMENT_SELECTOR)
    total_count = await items.count()

    parent_indexes: list[int] = await items.evaluate_all(
        "(elements, selector) => elements.map(element => {"
        "  let ancestor = element.parentElement;"
        "  while (ancestor) {"
        "    if (ancestor.matches(selector)) return elements.indexOf(ancestor);"
        "    if (ancestor.tagName === 'LI') {"
        "      const parent = Array.from(ancestor.children).find(el => el.matches(selector));"
        "      if (parent && parent !== element && !parent.contains(element)) return elements.indexOf(parent);"
        "    }"
        "    ancestor = ancestor.parentElement;"
        "  }"
        "  return -1;"
        "})",
        COMMENT_SELECTOR,
    )

    parsed_by_index: dict[int, CommentDraft] = {}
    unique: dict[str, CommentDraft] = {}

    for i in range(min(total_count, len(parent_indexes))):
        if len(unique) >= max_count:
            break

        if include is not None and (i >= len(include) or not include[i]):
            continue

        parent_idx = parent_indexes[i]
        parent = parsed_by_index.get(parent_idx)
        parent_id = parent.external_id if parent else None

        comment = await parse_comment_article(items.nth(i), post_id, parent_id)
        if not comment:
            if unparsed is not None and not await _is_removed(items.nth(i)):
                unparsed.append(i)
            continue

        if comment.external_id not in unique:
            unique[comment.external_id] = comment
        parsed_by_index[i] = unique[comment.external_id]

    return list(unique.values())
