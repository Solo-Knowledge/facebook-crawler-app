"""Page shapes that once led to another post's comments or to a false COMPLETE."""

from __future__ import annotations

import unicodedata

import pytest
from playwright.async_api import BrowserContext

from fbcrawler.core.adapters.browser.facebook.comment_scope import SCOPE_ATTRIBUTE
from tests.browser.test_comment_target import Result, refresh
from tests.support.comments import (
    article,
    comment,
    comment_filter,
    dialog,
    page,
    permalink,
)
from tests.support.feed import LOGIN_FORM, js

OWN = comment_filter() + comment(222, 21)


def button(label: str) -> str:
    return f'<div role="button">{label}</div>'


def later(html: str, delay_ms: int) -> str:
    return (
        f"setTimeout(() => document.body.insertAdjacentHTML('beforeend', {js(html)}), {delay_ms});"
    )


def once_reading(html: str) -> str:
    """Add `html` once the post to read has been chosen, however long choosing it took."""
    return (
        "new MutationObserver((_, watcher) => {"
        f"if (!document.querySelector('[{SCOPE_ATTRIBUTE}]')) return;"
        "watcher.disconnect();"
        f"document.body.insertAdjacentHTML('beforeend', {js(html)});"
        "}).observe(document, {subtree: true, attributes: true});"
    )


def assert_nothing_foreign(result: Result, own: set[str]) -> None:
    assert result.ids == own
    assert result.outcomes[1] != "COMPLETE"


async def test_dialog_with_two_posts_reads_only_the_wanted_one(context: BrowserContext) -> None:
    html = page([dialog(article(222, OWN) + article(111, comment(111, 11)))])
    result = await refresh(context, html)
    assert result.ids == {"21"}


async def test_dialog_comments_naming_another_post_are_rejected(context: BrowserContext) -> None:
    html = page([dialog(article(111, readable=False) + comment_filter() + comment(111, 11))])
    assert_nothing_foreign(await refresh(context, html), set())


async def test_lone_unreadable_post_of_another_id_is_rejected(context: BrowserContext) -> None:
    html = page([article(111, comment_filter() + comment(111, 11), readable=False)])
    assert_nothing_foreign(await refresh(context, html), set())


async def test_loose_comments_of_another_post_are_rejected(context: BrowserContext) -> None:
    html = page([comment_filter() + comment(111, 11)])
    assert_nothing_foreign(await refresh(context, html), set())


async def test_neighbour_loading_late_is_not_read(context: BrowserContext) -> None:
    script = later(article(111, comment(111, 11)), 900)
    result = await refresh(context, page([article(222, OWN)], script=script), wait_ms=1500)
    assert result.ids == {"21"}


async def test_hidden_neighbour_is_not_read(context: BrowserContext) -> None:
    hidden = f'<div style="display:none">{article(111, comment(111, 11))}</div>'
    result = await refresh(context, page([article(222, OWN), hidden]))
    assert result.ids == {"21"}


async def test_pfbid_comment_link_is_not_proof_of_another_post(context: BrowserContext) -> None:
    other = comment(222, 21).replace("posts/222/", "posts/pfbid0abc/")
    result = await refresh(context, page([article(222, comment_filter() + other)]))
    assert result.ids == {"21"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_nothing_read_is_not_complete(context: BrowserContext) -> None:
    result = await refresh(context, page([article(222, comment_filter())]))
    assert result.outcomes == ("COMPLETE", "UNVERIFIED")
    assert result.outcome.stop_reason == "NO_COMMENTS_READ"


async def test_explicit_no_comments_with_verified_filter(context: BrowserContext) -> None:
    html = page([article(222, comment_filter() + "<span>Chưa có bình luận nào</span>")])
    assert (await refresh(context, html)).outcomes == ("COMPLETE", "COMPLETE")


async def test_post_text_does_not_say_there_are_no_comments(context: BrowserContext) -> None:
    html = page([article(222).replace("Nội dung giả 222.", "No comments yet")])
    assert (await refresh(context, html)).outcomes == ("COMPLETE", "UNVERIFIED")


@pytest.mark.parametrize(
    "label",
    [
        "View 3 more comments",
        "Xem thêm 5 bình luận",
        "Xem 4 bình luận khác",
        "View all 12 comments",
        "See more comments",
        "Người tham gia ẩn danh đã trả lời · 3 phản hồi",
        "Ẩn danh đã trả lời · 3 phản hồi",
        "Xem tất cả 3 phản hồi",
        unicodedata.normalize("NFD", "Xem thêm bình luận"),
        "3 more comments",
    ],
)
async def test_folded_comments_left_behind_are_partial(
    context: BrowserContext, label: str
) -> None:
    result = await refresh(context, page([article(222, OWN + button(label))]))
    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "EXPAND_BUDGET"


async def test_ordinary_controls_stay_complete(context: BrowserContext) -> None:
    controls = "".join(
        button(label)
        for label in ("3 bình luận", "1,2K comments", "Bình luận", "Trả lời", "Reply", "Comment")
    ) + button("Ẩn 2 câu trả lời")
    result = await refresh(context, page([article(222, OWN + controls)]))
    assert result.outcomes == ("COMPLETE", "COMPLETE")


@pytest.mark.parametrize("host", ["feed", "page"])
async def test_notification_dialog_does_not_replace_the_post(
    context: BrowserContext, host: str
) -> None:
    notification = dialog(
        f'<div role="article"><a href="{permalink(111)}?comment_id=77">N</a>'
        '<div dir="auto">thông báo</div></div>'
    )
    posts = article(222, OWN) if host == "page" else article(111)
    result = await refresh(context, page([posts, notification]))

    if host == "page":
        assert result.posts[0].content == "Nội dung giả 222."
        assert result.ids == {"21"}
    else:
        assert not result.ids
        assert result.outcomes == ("UNVERIFIED", "UNVERIFIED")


def linking_comment() -> str:
    link = f'<a href="{permalink(222)}">xem bài này</a>'
    return f'<div role="article" data-commentid="11"><div dir="auto">x</div>{link}</div>'


@pytest.mark.parametrize("in_dialog", [False, True])
async def test_link_in_a_comment_does_not_identify_the_post(
    context: BrowserContext, in_dialog: bool
) -> None:
    post = article(111, comment_filter() + linking_comment(), readable=False)
    result = await refresh(context, page([dialog(post) if in_dialog else post]))

    assert result.posts[0].content is None
    assert result.outcomes[0] == "UNVERIFIED"


@pytest.mark.parametrize("comments", [linking_comment(), "<span>Chưa có bình luận nào</span>"])
async def test_unreadable_post_never_has_complete_comments(
    context: BrowserContext, comments: str
) -> None:
    post = article(111, comment_filter() + comments, readable=False)
    result = await refresh(context, page([post]))

    assert result.outcomes == ("UNVERIFIED", "UNVERIFIED")
    assert result.outcome.stop_reason == "POST_UNVERIFIED"
    assert result.outcome.observation.stop_reason == "POST_UNVERIFIED"


async def test_unreadable_post_keeps_partial_comments(context: BrowserContext) -> None:
    folded = linking_comment() + button("View 3 more comments")
    post = article(111, comment_filter() + folded, readable=False)
    result = await refresh(context, page([post]))

    assert result.outcomes == ("UNVERIFIED", "PARTIAL")
    assert result.outcome.stop_reason == "EXPAND_BUDGET"


async def test_late_replies_are_waited_for(context: BrowserContext) -> None:
    more = '<button onclick="load(this)">Xem 1 câu trả lời</button><i id="end"></i>'
    script = (
        "function load(button) { button.remove(); setTimeout(() => "
        f"document.getElementById('end').insertAdjacentHTML('beforebegin', {js(comment(222, 22))}),"
        " 2600); }"
    )
    html = page([article(222, OWN + more)], script=script)
    result = await refresh(context, html, wait_ms=3000)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_button_that_brings_nothing_is_partial(context: BrowserContext) -> None:
    more = '<button onclick="this.remove()">Xem 1 câu trả lời</button>'
    result = await refresh(context, page([article(222, OWN + more)]))

    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "EXPANSION_EMPTY"


async def test_comments_loaded_by_scrolling_are_read(context: BrowserContext) -> None:
    body = article(222, OWN) + '<div style="height:1500px"></div><i id="end">.</i>'
    html = dialog(f'<div style="height:300px;overflow:auto">{body}</div>')
    script = (
        "new IntersectionObserver((e, o) => { if (e[0].isIntersecting) { o.disconnect(); "
        f"document.getElementById('end').insertAdjacentHTML('beforebegin', {js(comment(222, 22))});"
        " } }).observe(document.getElementById('end'));"
    )
    result = await refresh(context, page([html], script=script), wait_ms=1200)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_skeleton_dialog_is_not_dismissed(context: BrowserContext) -> None:
    # Closing the skeleton would show a login form and change the result.
    skeleton = dialog("<p>Đang tải</p>")
    script = (
        f"function closeMe() {{ document.body.insertAdjacentHTML('beforeend', '{LOGIN_FORM}') }}"
    )
    result = await refresh(context, page([article(111), skeleton], script=script))

    assert result.outcome.stop_reason == "POST_NOT_FOUND"
    assert result.outcomes == ("UNVERIFIED", "UNVERIFIED")


@pytest.mark.parametrize(
    "broken",
    [
        '<div role="article"><div dir="auto">không nhãn</div></div>',
        '<div role="article" data-commentid="30"></div>',
    ],
)
async def test_unparsed_comment_articles_are_counted(context: BrowserContext, broken: str) -> None:
    result = await refresh(context, page([article(222, OWN + broken)]))

    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "UNREADABLE_COMMENTS"
    assert result.outcome.observation.evidence["unreadable_comments"] == 1


async def test_links_written_in_texts_do_not_reject_comments(context: BrowserContext) -> None:
    pasted = f'<a href="{permalink(111)}?comment_id=9">bình luận kia</a>'
    post = article(222, OWN.replace("Bình luận giả 21.", pasted)).replace(
        "Nội dung giả 222.", f'<div dir="auto"><a href="{permalink(111)}">bài kia</a></div>'
    )
    result = await refresh(context, page([post]))

    assert result.ids == {"21"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_removed_comments_are_not_unreadable(context: BrowserContext) -> None:
    removed = '<div role="article" data-commentid="30">Bình luận đã bị xóa</div>'
    result = await refresh(context, page([article(222, OWN + removed)]))

    assert result.outcomes == ("COMPLETE", "COMPLETE")
    assert result.outcome.observation.evidence["unreadable_comments"] == 0


PFBID_NEIGHBOUR = article(111, comment(111, 11)).replace("posts/111", "posts/pfbid0abc")
UNLINKED = '<div role="article" data-commentid="11"><div dir="auto">z</div></div>'
STORY = '<div data-ad-rendering-role="story_message">khác</div>'


@pytest.mark.parametrize(
    "neighbour",
    [
        PFBID_NEIGHBOUR,
        f'<div role="article">{STORY}{UNLINKED}</div>',
        f'<div role="article">{UNLINKED}</div>',
        f'<div aria-posinset="2">{STORY}{UNLINKED}</div>',
    ],
)
async def test_comment_inside_another_post_is_foreign(
    context: BrowserContext, neighbour: str
) -> None:
    html = page([article(222, OWN)], script=once_reading(neighbour))
    result = await refresh(context, html, wait_ms=1500)

    assert result.ids == {"21"}
    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "FOREIGN_COMMENTS"


async def test_comments_arriving_long_after_the_scroll_are_read(context: BrowserContext) -> None:
    body = article(222, OWN) + '<div style="height:1500px"></div><i id="end">.</i>'
    html = dialog(f'<div style="height:300px;overflow:auto">{body}</div>')
    script = (
        "new IntersectionObserver((e, o) => { if (e[0].isIntersecting) { o.disconnect(); "
        "setTimeout(() => document.getElementById('end').insertAdjacentHTML('beforebegin', "
        f"{js(comment(222, 22))}), 2500); }} }}).observe(document.getElementById('end'));"
    )
    result = await refresh(context, page([html], script=script), wait_ms=5000)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_loading_dialog_is_preferred_over_the_feed_behind_it(
    context: BrowserContext,
) -> None:
    skeleton = dialog("<p>Đang tải</p>").replace('role="dialog"', 'role="dialog" id="d"')
    script = (
        "setTimeout(() => document.getElementById('d')?.insertAdjacentHTML('beforeend', "
        f"{js(article(222, OWN))}), 800);"
    )
    result = await refresh(context, page([article(222), skeleton], script=script), wait_ms=2500)

    assert result.ids == {"21"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_counter_with_shares_is_not_folded(context: BrowserContext) -> None:
    counters = button("3 bình luận 2 lượt chia sẻ") + button("12 comments · 1 share")
    result = await refresh(context, page([article(222, counters + OWN)]))

    assert result.outcomes == ("COMPLETE", "COMPLETE")
