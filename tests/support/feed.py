"""Synthetic group feed pages; every name, id and text here is made up."""

from __future__ import annotations

import json
from collections.abc import Sequence

GROUP_URL = "https://www.facebook.com/groups/123/"
# Absolute dates, so that the tests do not depend on the day they run.
NEWER = "10 tháng 7, 2026"
IN_RANGE = "15 tháng 6, 2026"
OLDER = "10 tháng 5, 2026"
UNDATED = "Xem bài viết"
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'


def post(post_id: int, time_text: str = IN_RANGE, *, pinned: bool = False) -> str:
    """Return one feed article."""
    label = "Bài viết đã ghim" if pinned else "Bài viết"
    return (
        f'<div role="article" aria-label="{label}" style="padding: 10px">'
        f'<a href="{GROUP_URL}posts/{post_id}/">{time_text}</a>'
        '<div data-ad-rendering-role="story_message">Nội dung giả.</div></div>'
    )


def switcher(label: str = "Bài viết mới", items: Sequence[str] = ()) -> str:
    """Return the sort switcher; choosing an item renames it and calls `onSort`."""
    menu = "".join(f'<div role="menuitem" onclick="choose(this)">{item}</div>' for item in items)
    return (
        '<div id="feed-filter">'
        '<button id="feed-mode-btn" aria-haspopup="menu" '
        "onclick=\"document.getElementById('menu').style.display = 'block'\">"
        f'{label}</button><div id="menu" style="display: none">{menu}</div></div>'
        "<script>function choose(item) {"
        "  document.getElementById('menu').style.display = 'none';"
        "  document.getElementById('feed-mode-btn').textContent = item.textContent;"
        "  if (window.onSort) window.onSort(item.textContent);"
        "}</script>"
    )


def feed_page(posts: Sequence[str] = (), *, header: str | None = None, script: str = "") -> str:
    """Return a scrollable group page. `script` can use `feed` and `append(html)`."""
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        "<style>body { min-height: 3000px }</style></head><body>"
        f"{switcher() if header is None else header}"
        f'<div id="feed" role="feed">{"".join(posts)}</div>'
        "<script>const feed = document.getElementById('feed');"
        "const append = html => feed.insertAdjacentHTML('beforeend', html);"
        f"{script}</script></body></html>"
    )


def on_first_scroll(body: str, *, delay_ms: int = 0) -> str:
    """Return a script running `body` once, `delay_ms` after the first scroll."""
    return (
        f"window.addEventListener('scroll', () => setTimeout(() => {{ {body} }}, {delay_ms}),"
        " {once: true});"
    )


def js(html: str) -> str:
    """Quote markup for use inside a script."""
    return json.dumps(html)


def tall_posts(count: int) -> list[str]:
    """Return posts with texts of their own, each most of a screen high."""
    return [
        post(i)
        .replace("padding: 10px", "min-height: 500px")
        .replace("Nội dung giả.", f"Nội dung giả {i}.")
        for i in range(1, count + 1)
    ]


def tall_ad(text: str = "quảng cáo") -> str:
    """Return an article without a post link; reading it means hovering its time link."""
    return (
        '<div role="article" style="min-height: 500px"><a href="/x?__cft__=1">Tài trợ</a>'
        f'<div data-ad-preview="message">{text}</div></div>'
    )


# Empties the articles far from the screen, as Facebook does, and fills them again near it.
# An article with `data-dead` is never filled again.
VIRTUALIZED = """
    const draw = () => { for (const item of feed.children) {
        const box = item.getBoundingClientRect();
        const near = box.bottom > -300 && box.top < innerHeight + 300;
        if (near && item.kept && !item.dataset.dead) {
            item.innerHTML = item.kept; item.kept = null; item.style.height = '';
        } else if (!near && !item.kept) {
            item.style.height = box.height + 'px'; item.kept = item.innerHTML; item.innerHTML = '';
        }
    } };
    window.addEventListener('scroll', () => requestAnimationFrame(draw));
"""
