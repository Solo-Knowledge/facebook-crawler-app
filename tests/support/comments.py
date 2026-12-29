"""Synthetic post pages; every name, id and text here is made up."""

from __future__ import annotations

from collections.abc import Sequence

GROUP_URL = "https://www.facebook.com/groups/123/"


def permalink(post_id: int) -> str:
    return f"{GROUP_URL}posts/{post_id}/"


def comment(post_id: int, comment_id: int, inner: str = "") -> str:
    """Return one comment; `inner` holds its replies."""
    return (
        f'<div role="article" data-commentid="{comment_id}" aria-label="Bình luận của Người Giả">'
        f'<div dir="auto">Bình luận giả {comment_id}.</div>'
        f'<a href="{permalink(post_id)}?comment_id={comment_id}">1 giờ trước</a>{inner}</div>'
    )


def comment_filter(label: str = "Tất cả bình luận") -> str:
    return f'<div role="button" aria-haspopup="menu">{label}</div>'


def article(post_id: int, inner: str = "", *, readable: bool = True) -> str:
    """Return a post article; an unreadable one has no permalink."""
    link = f'<a href="{permalink(post_id)}">10 phút trước</a>' if readable else ""
    return (
        '<div role="article" aria-label="Bài viết">'
        f'{link}<div data-ad-rendering-role="story_message">Nội dung giả {post_id}.</div>'
        f"{inner}</div>"
    )


def dialog(inner: str) -> str:
    return f'<div role="dialog"><button aria-label="Đóng" onclick="closeMe(this)">x</button>{inner}</div>'


def page(parts: Sequence[str] = (), *, script: str = "") -> str:
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>'
        f"{''.join(parts)}"
        "<script>function closeMe(button) { button.closest('[role=\"dialog\"]').remove(); }"
        f"{script}</script></body></html>"
    )
