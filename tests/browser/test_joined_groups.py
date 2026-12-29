"""Scanning the joined-groups page and what counts as proof of a finished scan."""

from __future__ import annotations

from collections.abc import Sequence

from playwright.async_api import BrowserContext

from fbcrawler.core.adapters.browser.facebook.groups import scan_joined_groups
from fbcrawler.core.domain.groups import GroupInfo
from tests.support.facebook import serve

URL = "https://www.facebook.com/groups/joins/"
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'


def block(group_id: str, label: str = "Nhóm giả") -> str:
    return f'<div style="height:2000px"><a href="/groups/{group_id}/">{label}</a></div>'


class Collector:
    def __init__(self) -> None:
        self.found: list[GroupInfo] = []

    async def __call__(self, batch: Sequence[GroupInfo]) -> None:
        self.found.extend(batch)


async def test_login_page_is_a_failure(context: BrowserContext) -> None:
    await serve(context, URL, LOGIN_FORM, logged_in=False)
    seen = Collector()
    result = await scan_joined_groups(context, 5, seen, URL, end_wait_ms=500)
    assert (result.outcome, result.stop_reason) == ("FAILED", "LOGIN_REQUIRED")
    assert seen.found == []


async def test_checkpoint_is_a_failure(context: BrowserContext) -> None:
    await serve(context, "https://www.facebook.com/checkpoint/", "<p>x</p>")
    await serve(
        context,
        URL,
        '<script>location.href="https://www.facebook.com/checkpoint/"</script>',
    )
    result = await scan_joined_groups(context, 5, Collector(), URL, end_wait_ms=500)
    assert (result.outcome, result.stop_reason) == ("FAILED", "CHALLENGED")


async def test_no_groups_is_not_complete(context: BrowserContext) -> None:
    await serve(context, URL, "<p>trang trống</p>")
    result = await scan_joined_groups(context, 5, Collector(), URL, end_wait_ms=500)
    assert (result.outcome, result.stop_reason) == ("UNVERIFIED", "NO_GROUPS_FOUND")


async def test_navigation_failure_carries_no_message(context: BrowserContext) -> None:
    result = await scan_joined_groups(context, 5, Collector(), "http://127.0.0.1:1/", 500)
    assert (result.outcome, result.stop_reason) == ("FAILED", "NAVIGATION_FAILED")


async def test_waits_for_a_slow_batch(context: BrowserContext) -> None:
    html = (
        block("1")
        + """<div id="end"></div><script>
    let done = false;
    addEventListener("scroll", () => {
      if (done) return;
      done = true;
      setTimeout(() => {
        document.getElementById("end").insertAdjacentHTML("beforebegin",
          '<div style="height:2000px"><a href="/groups/2/">Nhóm hai</a></div>');
      }, 1500);
    });</script>"""
    )
    await serve(context, URL, html)
    seen = Collector()
    result = await scan_joined_groups(context, 10, seen, URL, end_wait_ms=3000)
    assert [g.external_id for g in seen.found] == ["1", "2"]
    assert (result.outcome, result.stop_reason) == ("COMPLETE", None)


async def test_scroll_budget_is_partial(context: BrowserContext) -> None:
    html = (
        block("1")
        + """<div id="end"></div><script>
    let n = 1;
    addEventListener("scroll", () => {
      n += 1;
      document.getElementById("end").insertAdjacentHTML("beforebegin",
        '<div style="height:2000px"><a href="/groups/' + n + '/">Nhóm ' + n + '</a></div>');
    });</script>"""
    )
    await serve(context, URL, html)
    result = await scan_joined_groups(context, 2, Collector(), URL, end_wait_ms=1000)
    assert (result.outcome, result.stop_reason) == ("PARTIAL", "SCROLL_BUDGET")


async def test_name_comes_from_the_link_with_text(context: BrowserContext) -> None:
    html = (
        '<a href="/groups/123/"><img alt=""></a>'
        '<a href="/groups/123/">Nhóm giả<br>Lần hoạt động gần nhất: 2 giờ trước</a>'
    )
    await serve(context, URL, html)
    seen = Collector()
    await scan_joined_groups(context, 3, seen, URL, end_wait_ms=500)
    assert seen.found == [GroupInfo("123", "Nhóm giả", "https://www.facebook.com/groups/123/")]


async def test_post_links_do_not_name_a_group(context: BrowserContext) -> None:
    await serve(context, URL, '<a href="/groups/123/posts/9/">Bài viết</a>')
    seen = Collector()
    result = await scan_joined_groups(context, 3, seen, URL, end_wait_ms=500)
    assert seen.found == []
    assert result.outcome == "UNVERIFIED"


async def test_group_ids_are_lowercased(context: BrowserContext) -> None:
    await serve(context, URL, '<a href="/groups/YeuCayCanh/">Nhóm giả</a>')
    seen = Collector()
    await scan_joined_groups(context, 3, seen, URL, end_wait_ms=500)
    assert [group.external_id for group in seen.found] == ["yeucaycanh"]
