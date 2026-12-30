"""Post parser adapter for Facebook posts."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urljoin, urlparse, urlunparse

if TYPE_CHECKING:
    from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.attachment_parser import extract_attachments
from fbcrawler.core.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    IS_MARKED_JS,
)
from fbcrawler.core.adapters.browser.facebook.post_time import LINK_LABEL_JS
from fbcrawler.core.adapters.browser.facebook.text_expansion import expand_text
from fbcrawler.core.domain.observations import ActorDraft, PostDraft
from fbcrawler.core.domain.time_range import parse_time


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


def extract_post_id_from_url(url: str) -> str | None:
    """Extract numeric Facebook post ID from permalink URL."""
    try:
        parsed = urlparse(url)
        path = parsed.path
        posts_match = re.search(r"/(?:posts|permalink)/(\d+)", path)
        if posts_match:
            return posts_match.group(1)

        fbid = parse_qs(parsed.query).get("story_fbid") or parse_qs(parsed.query).get("fbid")
        if fbid:
            return fbid[0]
        return None
    except ValueError:
        return None


def canonical_post_permalink(raw_url: str) -> str | None:
    """Validate and normalize Facebook post permalink."""
    try:
        full_url = urljoin("https://www.facebook.com", raw_url)
        parsed = urlparse(full_url)
        if not re.search(r"(^|\.)facebook\.com$", parsed.netloc, re.IGNORECASE):
            return None
        path_match = re.match(r"^/groups/([^/]+)/(posts|permalink)/(\d+)/?$", parsed.path)
        if path_match:
            return f"https://www.facebook.com/groups/{path_match.group(1)}/{path_match.group(2)}/{path_match.group(3)}/"
        group = re.match(r"^/groups/([^/]+)/?$", parsed.path)
        named = parse_qs(parsed.query).get("multi_permalinks", [""])[0]
        if group and named.isdigit():
            return f"https://www.facebook.com/groups/{group.group(1)}/posts/{named}/"
        if parsed.path == "/permalink.php":
            fbid = parse_qs(parsed.query).get("story_fbid")
            if fbid and fbid[0].isdigit():
                group_id = parse_qs(parsed.query).get("id")
                gid_param = f"&id={group_id[0]}" if group_id else ""
                return f"https://www.facebook.com/permalink.php?story_fbid={fbid[0]}{gid_param}"
        return None
    except ValueError:
        return None


def _names_other_post(href: str, post_id: str) -> bool:
    """Whether the link leads to another post, such as the one that this post shares."""
    try:
        parsed = urlparse(urljoin("https://www.facebook.com", href))
    except ValueError:
        return False
    match = re.search(r"/(?:posts|permalink)/([^/]+)", parsed.path)
    query = parse_qs(parsed.query)
    named = match.group(1) if match else (query.get("story_fbid") or [""])[0]
    if not named and parsed.path.startswith("/groups/"):
        named = query.get("multi_permalinks", [""])[0]
    if named.isdigit():
        return named != post_id
    # One post can have both kinds of id, so another kind only counts outside groups.
    return bool(named) and not parsed.path.startswith("/groups/")


def _leads_to_object(href: str) -> bool:
    """Whether the link leads to a video or photo, of this post or of one that it shares."""
    try:
        path = urlparse(urljoin("https://www.facebook.com", href)).path
    except ValueError:
        return False
    return bool(re.search(r"/(?:videos?|reels?|watch|photos?|photo\.php|video\.php)(?:/|$)", path))


async def parse_post(article: Locator, truncated: list[str] | None = None) -> PostDraft | None:
    """Parse a Facebook post article element into a PostDraft.

    The id of a post whose text could not be unfolded is added to `truncated`.
    """
    is_comment = await article.evaluate(
        "(root, selector) => !!root.parentElement?.closest(selector) || /^(Comment by|Bình luận của)/i.test(root.getAttribute('aria-label') || '')",
        COMMENT_SELECTOR,
    )
    if is_comment:
        return None

    opened = await expand_text(article, COMMENT_SELECTOR)

    fields = await article.evaluate(
        "(root, selector) => {"
        '  const own = Array.from(root.querySelectorAll(\'a, div[dir="auto"], [data-ad-rendering-role="story_message"], div[data-ad-preview="message"]\')).filter(el => {'
        "    const owner = el.closest(selector);"
        "    return !owner || owner === root || !root.contains(owner);"
        "  });"
        "  const links = own.filter(el => el.tagName === 'A');"
        "  const author = links.find(el => el.matches('[data-ad-rendering-role=\"profile_name\"] a, a[href*=\"/user/\"], h2 a, h3 a, h4 a, strong a') && !!(el.textContent?.trim() || el.getAttribute('aria-label')));"
        '  const content = own.find(el => el.matches(\'[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]\')) || own.find(el => el.matches(\'div[dir="auto"]\'));'
        # A link written in a comment says nothing about which post this is.
        f"  const marked = {IS_MARKED_JS};"
        "  const mine = Array.from(root.querySelectorAll('a[href]')).filter(el => {"
        "    const owner = el.closest(selector);"
        "    if (!owner || owner === root || !root.contains(owner)) return true;"
        "    return !root.matches(selector) && !marked(owner, selector);"
        "  });"
        # In its own dialog a post is named in the query of a link to the group.
        "  const namesPost = href => {"
        "    const url = new URL(href, 'https://www.facebook.com');"
        "    return /\\/(?:posts|permalink)\\/\\d+(?:\\/|$)/.test(url.pathname)"
        "      || (/^\\/groups\\/[^/]+\\/?$/.test(url.pathname) && /^\\d+$/.test(url.searchParams.get('multi_permalinks') || ''));"
        "  };"
        "  const postLink = mine.find(el => {"
        "    const href = el.getAttribute('href') || '';"
        "    return !/comment_id=|reply_comment_id=/.test(href) && namesPost(href);"
        "  }) || (root.querySelector('[data-ad-rendering-role=\"story_message\"]') && mine.find(el => {"
        "    const href = el.getAttribute('href') || '';"
        "    return /comment_id=|reply_comment_id=/.test(href) && /\\/(?:posts|permalink)\\/\\d+(?:\\/|$)/.test(new URL(href, 'https://www.facebook.com').pathname);"
        "  }));"
        # With no usable link of its own, a post is known by where its comments say they
        # are: their own permalinks, never a link written in their text.
        "  const fromComments = () => {"
        "    const found = new Map();"
        "    for (const a of root.querySelectorAll('a[href]')) {"
        "      const owner = a.closest(selector);"
        "      if (!owner || owner === root || !root.contains(owner) || !marked(owner, selector)) continue;"
        "      if (a.closest('div[dir=\"auto\"]')) continue;"
        "      const url = new URL(a.getAttribute('href'), 'https://www.facebook.com');"
        "      if (!url.searchParams.has('comment_id')) continue;"
        "      const id = /\\/(?:posts|permalink)\\/(\\d+)(?:\\/|$)/.exec(url.pathname)?.[1];"
        "      if (id) found.set(id, a.getAttribute('href'));"
        "    }"
        # Comments that disagree identify nothing.
        "    return found.size === 1 ? [...found.values()][0] : '';"
        "  };"
        f"  const label = {LINK_LABEL_JS};"
        "  return {"
        "    authorName: author?.textContent?.trim() || author?.getAttribute('aria-label') || null,"
        "    authorHref: author?.getAttribute('href') || '',"
        "    content: content?.textContent?.trim() || '',"
        "    postHref: postLink?.getAttribute('href') || '',"
        "    commentHref: root.querySelector('[data-ad-rendering-role=\"story_message\"]') ? fromComments() : '',"
        "    links: links.map(el => ({aboveText: !!content && !!(el.compareDocumentPosition(content) & 4), href: el.getAttribute('href') || '', label: label(el)}))"
        "  };"
        "}",
        COMMENT_SELECTOR,
    )

    author_name = fields.get("authorName")
    author_href = fields.get("authorHref")
    content = fields.get("content", "")
    post_href = fields.get("postHref", "")
    links = fields.get("links", [])

    candidate = post_href
    if not candidate:
        for link in links:
            cand = canonical_post_permalink(link.get("href", ""))
            if cand:
                candidate = link.get("href", "")
                break

    candidate = candidate or fields.get("commentHref", "")

    permalink = canonical_post_permalink(candidate) if candidate else None
    post_id = extract_post_id_from_url(permalink) if permalink else None

    if not post_id or not permalink:
        return None

    if truncated is not None and not opened:
        truncated.append(post_id)

    now = datetime.now(UTC)
    published_at_raw = None
    published_at = None
    time_confidence = "UNKNOWN"

    has_own_link = bool(post_href) and "comment_id=" not in post_href
    for link in links:
        href = link.get("href", "")
        # Such a link is the time of the post only if nothing else is, and then above its text.
        if _leads_to_object(href) and (has_own_link or not link.get("aboveText")):
            continue
        if re.search(r"comment_id=|/user/|profile\.php", href) or _names_other_post(href, post_id):
            continue
        label = link.get("label", "")
        if label:
            pt = parse_time(label, now)
            if pt.confidence != "UNKNOWN":
                published_at_raw = label
                published_at = pt.instant
                time_confidence = pt.confidence
                break

    actor = None
    if author_name and author_name != "Unknown":
        profile_url = (
            clean_profile_url(urljoin("https://www.facebook.com", author_href))
            if author_href
            else ""
        )
        ext_actor_id = None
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
            else f"facebook:actor:name_{author_name}"
        )
        actor = ActorDraft(
            identity_key=identity_key,
            external_id=ext_actor_id,
            url=profile_url or None,
            name=author_name,
        )

    attachments = tuple(await extract_attachments(article, permalink))

    return PostDraft(
        external_id=post_id,
        permalink=permalink,
        actor=actor,
        content=content or None,
        published_at=published_at,
        published_at_raw=published_at_raw,
        time_confidence=time_confidence,
        attachments=attachments,
    )
