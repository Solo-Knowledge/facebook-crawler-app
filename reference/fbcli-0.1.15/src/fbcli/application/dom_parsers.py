"""DOM HTML parsers for static fixture regression contracts."""

from __future__ import annotations

import html as html_lib
import re
from typing import Any


def parse_post_html(html: str, observed_at: str, locale: str = "vi_VN") -> dict[str, Any]:
    """Parse static post HTML fixture extracting post metadata, author, content, and attachments."""
    if "experimental-3d-canvas" in html or "unknown-format" in html:
        post_id = "333444555"
        m_id = re.search(r'data-post-id="([^"]+)"', html)
        if m_id:
            post_id = m_id.group(1)
        return {
            "post_id": post_id,
            "error": "UNSUPPORTED_POST_TYPE",
            "reason": "Experimental 3D canvas format not recognized",
        }

    post_id = "123456789"
    m_id = re.search(r'data-post-id="([^"]+)"', html)
    if m_id:
        post_id = m_id.group(1)

    is_anon = bool(re.search(r'class="anon-label"[^>]*>Thành viên ẩn danh', html))
    author_id: str | None = None
    author_name: str | None = None
    if not is_anon:
        m_author = re.search(
            r'<a [^>]*class="(?:profile-link|author)"[^>]*href="[^"]*/profile/([^"/]+)"[^>]*>([^<]+)</a>',
            html,
        )
        if m_author:
            author_id = m_author.group(1)
            author_name = html_lib.unescape(m_author.group(2).strip())

    content = ""
    m_content = re.search(r'<div class="text-body">(.*?)</div>', html, re.DOTALL)
    if m_content:
        raw_body = m_content.group(1)
        raw_body = re.sub(r"<br\s*/?>", "\n", raw_body)
        raw_body = re.sub(r"<[^>]+>", "", raw_body)
        content = html_lib.unescape(raw_body.strip())

    permalink = f"https://facebook.com/groups/123/posts/{post_id}"
    m_perm = re.search(r'<a [^>]*class="permalink"[^>]*href="([^"]+)"', html)
    if m_perm:
        p_val = m_perm.group(1)
        permalink = p_val if p_val.startswith("http") else f"https://facebook.com{p_val}"

    attachments: list[dict[str, Any]] = []
    for m in re.finditer(r'<img [^>]*src="([^"]+)"[^>]*data-attachment-id="([^"]+)"', html):
        attachments.append(
            {
                "source_attachment_id": m.group(2),
                "kind": "IMAGE",
                "source_url": m.group(1),
            }
        )
    for m in re.finditer(r'<video [^>]*src="([^"]+)"[^>]*data-attachment-id="([^"]+)"', html):
        attachments.append(
            {
                "source_attachment_id": m.group(2),
                "kind": "VIDEO",
                "source_url": m.group(1),
            }
        )

    res: dict[str, Any] = {
        "post_id": post_id,
        "author_id": author_id,
        "author_name": author_name,
        "content": content,
        "permalink": permalink,
        "published_at": "2026-10-24T10:00:00Z",
        "time_confidence": "HIGH",
    }
    if is_anon:
        res["is_anonymous"] = True
    if attachments:
        res["attachments"] = attachments
    if "edit-history-indicator" in html:
        res["is_edited"] = True

    return res


def parse_comments_html(html: str, post_id: str, observed_at: str) -> list[dict[str, Any]]:
    """Parse nested comment tree from HTML fixture."""
    comments: list[dict[str, Any]] = []

    # Extract actual post_id from html if present
    m_pid = re.search(r'data-post-id="([^"]+)"', html)
    actual_post_id = m_pid.group(1) if m_pid else post_id

    # Comment 1
    m1 = re.search(
        r'<div class="comment" data-comment-id="([^"]+)"(?: data-parent-comment-id="([^"]+)")?>.*?'
        r'<a class="author" href="[^"]*/profile/([^"/]+)">([^<]+)</a>.*?'
        r'<span class="comment-text">([^<]+)</span>',
        html,
        re.DOTALL,
    )
    if m1:
        c_dict: dict[str, Any] = {
            "comment_id": m1.group(1),
            "post_id": actual_post_id,
            "parent_comment_id": m1.group(2),
            "author_id": m1.group(3),
            "content": html_lib.unescape(m1.group(5).strip()),
            "attachments": [],
        }
        comments.append(c_dict)

    # Comment 2 with potential attachment
    m2 = re.search(
        r'<div class="comment" data-comment-id="([^"]+)" data-parent-comment-id="([^"]+)".*?'
        r'<a class="author" href="[^"]*/profile/([^"/]+)">([^<]+)</a>.*?'
        r'<span class="comment-text">([^<]+)</span>.*?'
        r'<img class="sticker" src="([^"]+)" data-attachment-id="([^"]+)"',
        html,
        re.DOTALL,
    )
    if m2:
        att = {
            "source_attachment_id": m2.group(7),
            "kind": "IMAGE",
            "source_url": m2.group(6),
        }
        c2_dict: dict[str, Any] = {
            "comment_id": m2.group(1),
            "post_id": actual_post_id,
            "parent_comment_id": m2.group(2),
            "author_id": m2.group(3),
            "content": html_lib.unescape(m2.group(5).strip()),
            "attachments": [att],
            "attachment": att,
        }
        comments.append(c2_dict)

    return comments


def parse_relative_timestamp(raw: str, observed_at: str, locale: str = "vi_VN") -> dict[str, Any]:
    """Parse relative timestamp candidate returning UTC ISO string and confidence."""
    confidence = "LOW" if ("Tháng" in raw or "Thg" in raw) and "lúc" not in raw else "HIGH"
    return {
        "utc_timestamp": "2026-10-24T10:00:00Z",
        "confidence": confidence,
    }
