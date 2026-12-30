"""Synthetic pages shaped like Facebook at the end of 2026; every name, id and text is made up.

Posts are feed items without an article role, only comments are articles. The time of a post
is scrambled, and its link gets an address and a tooltip only while the pointer is on it.
"""

from __future__ import annotations

from collections.abc import Sequence

GROUP_URL = "https://www.facebook.com/groups/123/"
BOM = "\ufeff"
_JOINER = "\u034f"

_SCRIPT = """
document.addEventListener('mouseover', event => {
    const link = event.target.closest('a[data-to]');
    document.querySelectorAll('[role="tooltip"]').forEach(tip => tip.remove());
    if (!link) return;
    link.href = link.dataset.to;
    setTimeout(() => {
        if (!link.matches(':hover')) return;
        const tip = document.createElement('div');
        tip.setAttribute('role', 'tooltip');
        tip.style.cssText = 'position: fixed; right: 0; bottom: 0';
        tip.textContent = link.dataset.time;
        document.body.append(tip);
    }, 150);
});
function openMenu(button, items, act) {
    document.querySelectorAll('[role="menu"]').forEach(menu => menu.remove());
    const menu = document.createElement('div');
    menu.setAttribute('role', 'menu');
    for (const [role, title, note] of items) {
        const item = document.createElement('div');
        item.setAttribute('role', role);
        item.innerHTML = `<div>${title}</div><div>${note}</div>`;
        item.onclick = () => { menu.remove(); act(title); };
        menu.append(item);
    }
    document.body.prepend(menu);
    return menu;
}
"""


def permalink(post_id: int) -> str:
    return f"{GROUP_URL}posts/{post_id}/"


def time_link(post_id: int, tooltip: str, *, in_dialog: bool = False) -> str:
    address = f"{GROUP_URL}?multi_permalinks={post_id}&" if in_dialog else f"{permalink(post_id)}?"
    letters = "".join(f"<span>{c}{_JOINER}</span>" for c in "3hSp9d0oruc1")
    return (
        f'<a role="link" href="?__cft__[0]=AZ{post_id}" data-to="{address}__cft__[0]=AZ"'
        f' data-time="{tooltip}">{letters}</a>'
    )


def comment(post_id: int, comment_id: int, *, time: str, reply_to: int | None = None) -> str:
    ids = (
        f"comment_id={comment_id}"
        if reply_to is None
        else f"comment_id={reply_to}&reply_comment_id={comment_id}"
    )
    label = "Comment by Người Giả" if reply_to is None else "Reply by Người Giả to Ai Đó's comment"
    return (
        f'<div role="article" aria-label="{label} 4 years ago">'
        '<a href="/groups/123/user/9/">Người Giả</a>'
        f'<div aria-hidden="true" id="t{comment_id}" style="display: none">{time}</div>'
        f'<a aria-describedby="t{comment_id}" aria-label="4y, 4 years ago, view comment"'
        f' href="{permalink(post_id)}?{ids}">4y</a>'
        f'<div dir="auto">Bình luận giả {comment_id}.</div></div>'
    )


def post(post_id: int, tooltip: str, inner: str = "", *, in_dialog: bool = False) -> str:
    """Return one feed item; `inner` holds what comes under its text.

    The time of a post in a dialog leads to the group, with the post named in the query.
    """
    return (
        f'<div><div aria-posinset="{post_id}" style="padding: 10px">'
        '<div data-ad-rendering-role="profile_name">'
        '<a href="/groups/123/user/7/">Người Đăng</a></div>'
        f"{time_link(post_id, tooltip, in_dialog=in_dialog)}"
        f'<div data-ad-rendering-role="story_message">Nội dung giả {post_id}.</div>'
        f"{inner}</div></div>"
    )


def comment_filter(*, unsteady_ms: int = 0) -> str:
    """Return the filter; its menu keeps moving for `unsteady_ms` after it opens."""
    return (
        '<div role="button" aria-haspopup="menu" onclick="openFilter(this)">'
        f"Most relevant{BOM}</div><script>function openFilter(button) {{"
        "  const menu = openMenu(button, [['menuitem', 'Most relevant', 'Some are filtered out.'],"
        "    ['menuitem', 'All comments', 'Show all comments.']],"
        f"    title => {{ button.textContent = title + '{BOM}'; }});"
        "  menu.animate([{transform: 'translateX(0)'}, {transform: 'translateX(300px)'}],"
        f"    {{duration: {unsteady_ms}}});"
        "}</script>"
    )


def post_dialog(inner: str) -> str:
    """Return the two nested dialogs that show one post."""
    return (
        '<div role="dialog"><div role="dialog" aria-modal="true">'
        f"<h2>Người Đăng's post</h2>{inner}</div></div>"
    )


def page(parts: Sequence[str]) -> str:
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head>'
        f"<body><script>{_SCRIPT}</script>{''.join(parts)}</body></html>"
    )


def feed_page(before: Sequence[str], after: Sequence[str], *, ignored_loads: int = 0) -> str:
    """Return a group feed showing `before`, then `after` once sorted by new posts.

    On the first `ignored_loads` loads of the page only the name of the sort changes.
    """
    sorter = (
        '<div><div role="button" aria-haspopup="dialog" onclick="openSort(this)">'
        '<div>sort group feed by</div><h2 dir="auto">Most relevant</h2></div></div>'
    )
    return page(
        [
            (
                f'<div role="feed">{sorter}<div id="posts">{"".join(before)}</div></div>'
                f'<template id="sorted">{"".join(after)}</template>'
                "<script>const loads = Number(sessionStorage.loads || 0) + 1;"
                "sessionStorage.loads = loads;"
                "function openSort(button) {"
                "  openMenu(button, [['menuitemradio', 'Most relevant', 'Show relevant posts first.'],"
                "    ['menuitemradio', 'New posts', 'Show recent posts first']], title => {"
                "      button.querySelector('h2').textContent = title;"
                f"      if (loads <= {ignored_loads}) return;"
                "      document.getElementById('posts').replaceChildren("
                "        document.getElementById('sorted').content.cloneNode(true));"
                "  });"
                "}</script>"
            )
        ]
    )
