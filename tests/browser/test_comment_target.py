"""Comment refresh must read the post of the permalink, and only claim what it saw."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from playwright.async_api import BrowserContext
from playwright.async_api import Error as PlaywrightError

from fbcrawler.core.adapters.browser.facebook import comments
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from tests.support.comments import (
    GROUP_URL,
    article,
    comment,
    comment_filter,
    dialog,
    page,
    permalink,
)
from tests.support.facebook import serve
from tests.support.feed import LOGIN_FORM, js


@dataclass
class Result:
    outcome: ScanOutcome
    posts: list[PostDraft] = field(default_factory=list)

    @property
    def ids(self) -> set[str]:
        return {c.external_id for c in self.posts[0].comments}

    @property
    def outcomes(self) -> tuple[str, str | None]:
        observation = self.outcome.observation
        return observation.content_outcome, observation.comments_outcome


async def refresh(
    context: BrowserContext,
    html: str,
    url: str = permalink(222),
    *,
    logged_in: bool = True,
    max_comments: int = 100,
    wait_ms: int = 600,
) -> Result:
    await serve(context, url, html, logged_in=logged_in)
    posts: list[PostDraft] = []

    async def on_snapshot(post: PostDraft, observation: Observation) -> None:
        posts.append(post)

    config = CrawlConfig(mode="refresh", max_comments_per_post=max_comments)
    outcome = await comments.refresh_comments(
        context, url, config, on_snapshot, end_wait_ms=wait_ms
    )
    assert not context.pages
    return Result(outcome, posts)


def assert_nothing_saved(result: Result, stop_reason: str) -> None:
    assert not result.posts
    assert result.outcomes == ("FAILED", "FAILED")
    assert result.outcome.stop_reason == stop_reason
    assert result.outcome.checkpoint is not None
    assert result.outcome.checkpoint["comments_count"] == 0


async def test_unreadable_post_is_never_saved(context: BrowserContext) -> None:
    html = page(["<p>Trang giả</p>"])
    result = await refresh(context, html, GROUP_URL)
    assert_nothing_saved(result, "POST_NOT_FOUND")


async def test_empty_page_with_an_id_is_not_saved(context: BrowserContext) -> None:
    assert_nothing_saved(await refresh(context, page(["<p>Trang giả</p>"])), "POST_NOT_FOUND")


async def test_dialog_over_feed_uses_the_permalink_post(context: BrowserContext) -> None:
    background = article(111, comment(111, 11))
    front = article(222) + comment_filter() + comment(222, 21, comment(222, 22))
    result = await refresh(context, page([background, dialog(front)]))

    assert result.posts[0].external_id == "222"
    assert result.posts[0].content == "Nội dung giả 222."
    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")
    assert result.outcome.checkpoint is not None
    assert result.outcome.checkpoint["comments_count"] == 2
    assert result.outcome.observation.stop_reason is None


async def test_late_dialog_is_waited_for(context: BrowserContext) -> None:
    front = dialog(article(222) + comment_filter() + comment(222, 21))
    script = f"setTimeout(() => document.body.insertAdjacentHTML('beforeend', {js(front)}), 500);"
    html = page([article(111, comment(111, 11))], script=script)
    result = await refresh(context, html, wait_ms=3000)

    assert result.posts[0].content == "Nội dung giả 222."
    assert result.ids == {"21"}


async def test_unrelated_interstitial_is_closed_and_post_dialog_kept(
    context: BrowserContext,
) -> None:
    more = '<button onclick="load(this)">Xem thêm bình luận</button>'
    front = dialog(article(222) + comment_filter() + comment(222, 21) + more)
    nag = dialog("<p>Bật thông báo?</p>")
    script = (
        "function load(button) { button.insertAdjacentHTML('beforebegin', "
        f"{js(comment(222, 22))}); button.remove(); }}"
    )
    result = await refresh(context, page([front, nag], script=script))

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_only_background_post_readable_keeps_id_without_content(
    context: BrowserContext,
) -> None:
    html = page([article(111, comment_filter() + comment(111, 11))])
    result = await refresh(context, html)

    post = result.posts[0]
    assert (post.external_id, post.content, post.actor, post.published_at) == (
        "222",
        None,
        None,
        None,
    )
    assert not post.comments and not post.attachments
    assert result.outcomes == ("UNVERIFIED", "UNVERIFIED")


async def test_unreadable_post_in_dialog_keeps_its_comments(context: BrowserContext) -> None:
    front = article(222, readable=False) + comment_filter() + comment(222, 21)
    result = await refresh(context, page([article(111, comment(111, 11)), dialog(front)]))

    assert result.posts[0].content is None
    assert result.ids == {"21"}
    assert result.outcomes == ("UNVERIFIED", "UNVERIFIED")


async def test_feed_neighbours_keep_their_comments(context: BrowserContext) -> None:
    html = page(
        [
            article(111, comment(111, 11)),
            article(222, comment_filter() + comment(222, 21)),
        ]
    )
    result = await refresh(context, html)

    assert result.posts[0].external_id == "222"
    assert result.ids == {"21"}


async def test_permalink_without_id_takes_the_only_post(context: BrowserContext) -> None:
    result = await refresh(context, page([article(333)]), GROUP_URL)
    assert result.posts[0].external_id == "333"


async def test_logged_out_permalink_is_failed(context: BrowserContext) -> None:
    result = await refresh(context, page([LOGIN_FORM]), logged_in=False)
    assert_nothing_saved(result, "LOGIN_REQUIRED")


async def test_session_ending_while_expanding_saves_nothing(context: BrowserContext) -> None:
    more = (
        "<button onclick=\"this.remove(); document.body.insertAdjacentHTML('beforeend', "
        "'<input name=email><input name=pass type=password>');\">Xem thêm bình luận</button>"
    )
    html = page([article(222, comment_filter() + comment(222, 21) + more)])
    assert_nothing_saved(await refresh(context, html), "LOGIN_REQUIRED")


async def test_navigation_error_is_failed(context: BrowserContext) -> None:
    await serve(context, permalink(222), page())
    posts: list[PostDraft] = []

    async def on_snapshot(post: PostDraft, observation: Observation) -> None:
        posts.append(post)

    outcome = await comments.refresh_comments(
        context, permalink(999), CrawlConfig(mode="refresh"), on_snapshot
    )

    assert_nothing_saved(Result(outcome, posts), "NAVIGATION_FAILED")
    assert outcome.observation.evidence == {"error": "Error"}
    assert not context.pages


async def test_snapshot_errors_propagate(context: BrowserContext) -> None:
    await serve(context, permalink(222), page([article(222)]))

    async def on_snapshot(post: PostDraft, observation: Observation) -> None:
        raise PlaywrightError("from the caller")

    with pytest.raises(PlaywrightError, match="from the caller"):
        await comments.refresh_comments(
            context, permalink(222), CrawlConfig(mode="refresh"), on_snapshot, end_wait_ms=300
        )
    assert not context.pages


async def test_filter_that_does_not_change_is_unverified(context: BrowserContext) -> None:
    menu = '<div role="menuitem">Tất cả bình luận</div>'
    html = page([article(222, comment_filter("Phù hợp nhất") + comment(222, 21)), menu])
    result = await refresh(context, html)

    assert result.outcomes == ("COMPLETE", "UNVERIFIED")
    assert result.outcome.stop_reason == "UNVERIFIED_FILTER"


async def test_filter_menu_outside_the_dialog(context: BrowserContext) -> None:
    switcher = (
        '<div role="button" id="f" aria-haspopup="menu" '
        "onclick=\"document.getElementById('menu').style.display='block'\">Phù hợp nhất</div>"
    )
    menu = (
        '<div id="menu" style="display:none"><div role="menuitem" onclick="'
        "document.getElementById('f').textContent='Tất cả bình luận';"
        "document.getElementById('menu').style.display='none'\">"
        "Tất cả bình luận<br>Hiển thị mọi bình luận</div></div>"
    )
    front = dialog(article(222) + switcher + comment(222, 21))
    result = await refresh(context, page([front, menu]))

    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_slow_replies_are_waited_for(context: BrowserContext) -> None:
    more = '<button onclick="load(this)">Xem 1 câu trả lời</button>'
    script = (
        "function load(button) { button.remove(); setTimeout(() => "
        f"document.getElementById('end').insertAdjacentHTML('beforebegin', {js(comment(222, 22))}),"
        " 900); }"
    )
    inner = comment_filter() + comment(222, 21) + more + '<i id="end"></i>'
    result = await refresh(context, page([article(222, inner)], script=script), wait_ms=3000)

    assert result.ids == {"21", "22"}
    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_endless_expanding_is_partial(context: BrowserContext) -> None:
    more = '<button onclick="load(this)">Xem thêm bình luận</button>'
    script = (
        "let n = 100; function load(button) { n += 1; button.insertAdjacentHTML('beforebegin', "
        '\'<div role="article" data-commentid="\' + n + \'"><div dir="auto">Giả.</div></div>\'); }'
    )
    inner = comment_filter() + comment(222, 21) + more
    result = await refresh(context, page([article(222, inner)], script=script))

    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "EXPAND_BUDGET"
    assert len(result.posts[0].comments) == 21


@pytest.mark.parametrize(
    "button",
    ["<button>Xem thêm bình luận</button>", "<button disabled>View more comments</button>"],
)
async def test_expand_button_that_does_nothing_is_partial(
    context: BrowserContext, button: str
) -> None:
    html = page([article(222, comment_filter() + comment(222, 21) + button)])
    result = await refresh(context, html)

    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "EXPAND_BUDGET"


async def test_comments_still_loading_are_partial(context: BrowserContext) -> None:
    spinner = '<div role="progressbar">Đang tải</div>'
    html = page([article(222, comment_filter() + comment(222, 21) + spinner)])
    result = await refresh(context, html)

    assert result.outcomes == ("COMPLETE", "PARTIAL")
    assert result.outcome.stop_reason == "COMMENTS_STILL_LOADING"


async def test_reply_action_is_not_an_expand_button(context: BrowserContext) -> None:
    actions = '<div role="button">Phản hồi</div><div role="button">Ẩn 2 câu trả lời</div>'
    html = page([article(222, comment_filter() + comment(222, 21, actions))])
    result = await refresh(context, html)

    assert result.outcomes == ("COMPLETE", "COMPLETE")


async def test_budget_counts_replies(context: BrowserContext) -> None:
    inner = comment_filter() + comment(222, 21, comment(222, 22)) + comment(222, 23)
    result = await refresh(context, page([article(222, inner)]), max_comments=2)

    assert result.ids == {"21", "22"}
    assert result.outcome.stop_reason == "COMMENT_BUDGET"
    assert result.outcome.checkpoint is not None
    assert result.outcome.checkpoint["comments_count"] == 2


@pytest.mark.parametrize(
    ("inner", "expected"),
    [("", "UNVERIFIED"), ("<span>Chưa có bình luận nào</span>", "COMPLETE")],
)
async def test_zero_comments_needs_the_page_to_say_so(
    context: BrowserContext, inner: str, expected: str
) -> None:
    result = await refresh(context, page([article(222, inner)]))

    assert not result.posts[0].comments
    assert result.outcomes == ("COMPLETE", expected)
