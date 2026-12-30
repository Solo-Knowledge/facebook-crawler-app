"""The real screens in a real browser, against the real API and a crawler that is driven by hand."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from playwright.async_api import expect

from fbcrawler.api.schemas import ApiError
from fbcrawler.core.application.sessions import JoinedGroups
from fbcrawler.core.config.settings import AppSettings
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.observations import ActorDraft, Observation, PostDraft
from fbcrawler.core.domain.results import RunResult
from tests.ui.conftest import WHEN, XSS, LiveApp

URLS = "https://www.facebook.com/groups/111/\nhttps://www.facebook.com/groups/222/"


async def goto(live: LiveApp, screen: str) -> None:
    await (
        live.page.get_by_role("navigation", name="Menu chính")
        .get_by_role("link", name=screen, exact=True)
        .click()
    )


async def add_two_groups_by_url(live: LiveApp) -> None:
    page = live.page
    await page.get_by_role("button", name="Thêm nhóm").first.click()
    dialog = page.get_by_role("dialog", name="Thêm nhóm")
    await dialog.get_by_label("Session", exact=True).select_option(label="session-01")
    await dialog.get_by_label("Địa chỉ nhóm (mỗi dòng một địa chỉ)").fill(URLS)
    await dialog.get_by_role("button", name="Thêm", exact=True).click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(page.get_by_role("row").filter(has_text="111")).to_be_visible()


async def test_first_open_shows_the_next_step(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    live.set_browser(None)
    await page.reload()
    steps = page.get_by_role("list", name="Việc cần làm tiếp theo")
    current = steps.locator('[aria-current="step"]')
    await expect(current).to_have_count(1)
    await expect(current).to_contain_text("Chọn trình duyệt")
    live.set_browser("/opt/browser/chrome")
    await page.reload()
    # A saved path is not enough: it counts once the browser has opened.
    await expect(page.locator('[aria-current="step"]')).to_contain_text("Chọn trình duyệt")
    settings = live.services.settings.load()
    live.services.settings.save(
        AppSettings(**{**settings.__dict__, "tested_browser": "/opt/browser/chrome"})
    )
    await page.reload()
    await expect(page.locator('[aria-current="step"]')).to_contain_text("Đăng nhập tài khoản")
    session = live.make_session()
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    await page.reload()
    await expect(page.locator('[aria-current="step"]')).to_contain_text("Thêm nhóm")
    await live.add_group(session)
    await page.reload()
    await expect(page.get_by_role("list", name="Việc cần làm tiếp theo")).to_have_count(0)
    await expect(page.get_by_role("row").filter(has_text="Việc làm IT Hà Nội")).to_be_visible()


async def test_add_groups_by_url_and_run(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    live.make_session()
    await page.reload()
    await add_two_groups_by_url(live)
    await page.get_by_role("checkbox", name="Chọn tất cả nhóm").check()
    await page.get_by_role("button", name="Chạy ngay").click()
    first = page.get_by_role("row").filter(has_text="111")
    second = page.get_by_role("row").filter(has_text="222")
    await expect(first).to_contain_text("32/50", timeout=3000)
    await expect(second).to_contain_text("Đang chờ", timeout=3000)
    assert len(live.crawler.started) == 1


async def test_add_from_joined_groups_says_when_the_list_is_incomplete(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, page = app_page, app_page.page
    live.make_session()

    async def scan(session_id: object) -> JoinedGroups:
        found = GroupInfo("9", "Nhóm Chín", "https://www.facebook.com/groups/9/")
        return JoinedGroups([found], False, "Chỉ thấy một nhóm")

    monkeypatch.setattr(live.services.sessions, "joined_groups", scan)
    await page.reload()
    await page.get_by_role("button", name="Thêm nhóm").first.click()
    dialog = page.get_by_role("dialog", name="Thêm nhóm")
    await dialog.get_by_role("tab", name="Chọn từ nhóm đã tham gia").click()
    await dialog.get_by_role("button", name="Quét nhóm đã tham gia").click()
    await expect(dialog.get_by_role("alert")).to_contain_text("Danh sách chưa đầy đủ")
    await dialog.get_by_role("checkbox", name="Nhóm Chín").check()
    await dialog.get_by_role("button", name="Thêm", exact=True).click()
    await expect(page.get_by_role("row").filter(has_text="Nhóm Chín")).to_be_visible()


async def test_reload_keeps_the_running_crawl_on_screen(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.add_group(session)
    await page.reload()
    await page.get_by_role("checkbox", name="Chọn nhóm Việc làm IT Hà Nội").check()
    await page.get_by_role("button", name="Chạy ngay").click()
    row = page.get_by_role("row").filter(has_text="Việc làm IT Hà Nội")
    await expect(row).to_contain_text("32/50", timeout=3000)
    await page.reload()
    await expect(row).to_contain_text("32/50", timeout=3000)
    await goto(live, "Lượt chạy")
    await expect(page.get_by_role("region", name="Đang chạy")).to_contain_text("32/50")


async def test_stop_current_and_stop_all(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.add_group(session, "111", "Nhóm Một")
    await live.add_group(session, "222", "Nhóm Hai")
    await live.add_group(session, "333", "Nhóm Ba")
    await page.reload()
    await page.get_by_role("checkbox", name="Chọn tất cả nhóm").check()
    await page.get_by_role("button", name="Chạy ngay").click()
    await goto(live, "Lượt chạy")
    running = page.get_by_role("region", name="Đang chạy")
    waiting = page.get_by_role("region", name="Đang chờ")
    await expect(running).to_contain_text("32/50", timeout=3000)
    first = (await running.get_by_role("heading").inner_text()).strip()
    await page.get_by_role("button", name="Dừng nhóm đang chạy").click()
    await expect(running.get_by_role("heading")).not_to_have_text(first, timeout=5000)
    assert live.crawler.cancels == 1
    await expect(waiting.get_by_role("listitem")).to_have_count(1)
    await page.get_by_role("button", name="Dừng tất cả", exact=True).click()
    await expect(page.get_by_text("Không có lượt nào đang chạy")).to_be_visible(timeout=5000)
    assert live.crawler.cancels == 2
    await expect(page.get_by_role("region", name="Đang chờ")).to_contain_text("Không có nhóm nào")


async def test_run_detail(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    group = await live.add_group(session)
    await live.seed_run(group)
    await goto(live, "Lượt chạy")
    await page.get_by_role("link", name="Xem lượt chạy Việc làm IT Hà Nội").click()
    await expect(page.get_by_role("heading", name="Việc làm IT Hà Nội", level=1)).to_be_visible()
    summary = page.get_by_role("region", name="Kết quả")
    await expect(summary).to_contain_text("Lần đầu")
    await expect(summary).to_contain_text("Một phần")
    await expect(summary).to_contain_text("Đã đủ số bài tối đa")
    attention = page.get_by_role("region", name="Cần chú ý")
    await expect(attention).to_contain_text("2 bài không đọc được")
    await expect(attention).to_contain_text("1 bài bị cắt chữ")
    posts = page.get_by_role("table", name="Bài đã gặp")
    await expect(posts.get_by_role("row")).to_have_count(4)  # header and three posts
    link = posts.get_by_role("link", name="Mở trên Facebook").first
    await expect(link).to_have_attribute("target", "_blank")
    await expect(link).to_have_attribute("rel", "noreferrer")
    await posts.get_by_role("button", name="Xem bài Tuyển lập trình viên Python").click()
    dialog = page.get_by_role("dialog", name="Chi tiết bài")
    comment = dialog.get_by_role("article").filter(has_text="Bình luận gốc của người B")
    reply = dialog.get_by_role("article").filter(has_text="Câu trả lời của người C")
    await expect(comment).to_be_visible()
    await expect(reply).to_be_visible()
    box_comment, box_reply = await comment.bounding_box(), await reply.bounding_box()
    assert box_comment is not None and box_reply is not None
    assert box_reply["x"] > box_comment["x"] + 10


async def test_post_text_is_not_run_as_html(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    group = await live.add_group(session)
    run_id = await live.seed_run(group)
    await page.goto(f"{live.base}/#/luot-chay/{run_id}")
    posts = page.get_by_role("table", name="Bài đã gặp")
    await expect(posts.get_by_text(XSS, exact=True)).to_be_visible()
    await posts.get_by_role("button", name=f"Xem bài {XSS}").click()
    await expect(page.get_by_role("dialog", name="Chi tiết bài").get_by_text(XSS)).to_be_visible()
    assert await page.locator("img").count() == 0
    await asyncio.sleep(0.3)
    assert await page.evaluate("window.hacked") is None


async def test_delete_session_asks_first(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.add_group(session)
    await goto(live, "Session")
    row = page.get_by_role("row").filter(has_text="session-01")
    await expect(row).to_contain_text("Chưa kiểm tra")
    await row.get_by_role("button", name="Xóa session-01").click()
    confirm = page.get_by_role("dialog", name="Xóa session")
    await expect(confirm).to_contain_text("session-01")
    await confirm.get_by_role("button", name="Hủy").click()
    await expect(row).to_be_visible()
    assert len(live.services.store.list()) == 1
    await row.get_by_role("button", name="Xóa session-01").click()
    await (
        page.get_by_role("dialog", name="Xóa session")
        .get_by_role("button", name="Xóa", exact=True)
        .click()
    )
    await expect(page.get_by_role("row").filter(has_text="session-01")).to_have_count(0)
    assert live.services.store.list() == []
    await goto(live, "Nhóm")
    await expect(page.get_by_role("row").filter(has_text="Việc làm IT Hà Nội")).to_contain_text(
        "Chưa có session"
    )


async def test_login_says_where_to_sign_in_and_can_be_cancelled(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, page = app_page, app_page.page

    async def slow_login(session_id: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(live.services.sessions, "login", slow_login)
    await goto(live, "Session")
    await page.get_by_role("button", name="Đăng nhập session mới").click()
    await expect(page.get_by_text("Cửa sổ trình duyệt đã mở, hãy đăng nhập ở đó")).to_be_visible()
    await page.get_by_role("button", name="Hủy đăng nhập").click()
    await expect(page.get_by_text("Cửa sổ trình duyệt đã mở")).to_have_count(0)
    await expect(page.get_by_role("status")).to_contain_text("Đã hủy")


async def test_browser_test_failure_shows_the_message(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await goto(live, "Hệ thống")
    await page.get_by_label("Đường dẫn trình duyệt").fill("/khong/co/trinh-duyet")
    await page.get_by_role("button", name="Mở thử").click()
    await expect(page.get_by_role("alert")).to_contain_text("Không tìm thấy trình duyệt")


async def test_server_gone_is_shown(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await expect(page.get_by_text("Mất kết nối với app")).to_have_count(0)
    await asyncio.to_thread(live.stop_server)
    await expect(page.get_by_text("Mất kết nối với app")).to_be_visible(timeout=6000)
    # The app may run in its own window, where there is no console to point to.
    await expect(page.get_by_role("alert")).to_have_text("Mất kết nối với app. Hãy mở lại app.")


async def test_links_to_other_sites_open_outside_the_app(app_page: LiveApp) -> None:
    """In the app window a new window goes to the default browser, so such links need one."""
    page = app_page.page
    before = page.url
    await page.evaluate(
        """() => {
            const link = document.createElement("a");
            link.href = "https://example.invalid/groups/1/";
            link.textContent = "Nhóm ngoài";
            document.querySelector("main").append(link);
        }"""
    )
    async with page.context.expect_page() as popup:
        await page.get_by_role("link", name="Nhóm ngoài").click()
    await (await popup.value).close()
    assert page.url == before


async def test_no_console_errors_on_any_screen(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    group = await live.add_group(session)
    run_id = await live.seed_run(group)
    await page.reload()
    for screen in ("Session", "Nhóm", "Lượt chạy", "Hệ thống"):
        await goto(live, screen)
        await expect(page.get_by_role("heading", level=1, name=screen)).to_be_visible()
        await page.wait_for_load_state("networkidle")
    await page.goto(f"{live.base}/#/luot-chay/{run_id}")
    await expect(page.get_by_role("table", name="Bài đã gặp")).to_be_visible()
    assert live.errors == []


async def test_stop_failure_shows_the_api_message(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.add_group(session)
    await page.reload()
    await page.get_by_role("checkbox", name="Chọn tất cả nhóm").check()
    await page.get_by_role("button", name="Chạy ngay").click()
    await goto(live, "Lượt chạy")
    await expect(page.get_by_role("region", name="Đang chạy")).to_contain_text("32/50")

    async def refuse(target_ids: object, now: object) -> None:
        raise ApiError(409, "QUEUE_BUSY", "Không dừng được lúc này")

    monkeypatch.setattr(live.services.work, "stop", refuse)
    await page.get_by_role("button", name="Dừng nhóm đang chạy").click()
    await expect(page.get_by_role("alert")).to_contain_text("Không dừng được lúc này")


async def test_cancel_failure_shows_the_api_message(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, page = app_page, app_page.page

    async def slow_login(session_id: object) -> None:
        await asyncio.Event().wait()

    async def refuse(operation_id: object) -> None:
        raise ApiError(409, "BUSY", "Không hủy được lúc này")

    monkeypatch.setattr(live.services.sessions, "login", slow_login)
    monkeypatch.setattr(live.services.operations, "cancel", refuse)
    await goto(live, "Session")
    await page.get_by_role("button", name="Đăng nhập session mới").click()
    await page.get_by_role("button", name="Hủy đăng nhập").click()
    await expect(page.get_by_role("alert")).to_contain_text("Không hủy được lúc này")


async def test_only_https_permalinks_become_links(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    group = await live.add_group(session)
    target = await live.services.targets.get(group)
    assert target is not None
    runs, content = live.services.runs, live.services.content
    run_id = await runs.start(group, uuid4(), {}, session_name="session-01")
    step = await runs.start_step(run_id, "DISCOVER")
    for external_id, url in (
        ("bad", "javascript:alert(1)"),
        ("good", "https://www.facebook.com/x"),
    ):
        draft = PostDraft(
            external_id, url, ActorDraft("name:A", name="A"), f"Bài {external_id}",
            WHEN, "1 giờ", "EXACT", (), (),
        )  # fmt: skip
        await content.ingest_post(
            step, target.group_id, draft, Observation("COMPLETE", "COMPLETE", None, None, {})
        )
    await runs.finish_step(step, RunResult.FIRST, "POST_BUDGET", {"posts": 2, "new": 2})
    await runs.finish(run_id)
    await page.goto(f"{live.base}/#/luot-chay/{run_id}")
    posts = page.get_by_role("table", name="Bài đã gặp")
    await expect(posts.get_by_role("link", name="Mở trên Facebook")).to_have_count(1)
    await expect(posts.get_by_role("link", name="Mở trên Facebook")).to_have_attribute(
        "href", "https://www.facebook.com/x"
    )
    await expect(posts.get_by_text("javascript:alert(1)")).to_be_visible()
    await posts.get_by_role("button", name="Xem bài Bài bad").click()
    dialog = page.get_by_role("dialog", name="Chi tiết bài")
    await expect(dialog.get_by_role("link")).to_have_count(0)
    assert await page.locator('a[href^="javascript:"]').count() == 0


async def test_adding_only_known_groups_says_so(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await live.add_group(live.make_session())
    await page.reload()
    await page.get_by_role("button", name="Thêm nhóm").click()
    dialog = page.get_by_role("dialog", name="Thêm nhóm")
    await dialog.get_by_label("Địa chỉ nhóm").fill("https://www.facebook.com/groups/123/")
    await dialog.get_by_role("button", name="Thêm", exact=True).click()
    await expect(dialog.get_by_role("alert")).to_contain_text("đã có trong danh sách")


async def test_older_runs_can_be_shown(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    group = await live.add_group(live.make_session())
    for _ in range(101):
        run_id = await live.services.runs.start(group, uuid4(), {}, session_name="session-01")
        await live.services.runs.finish(run_id)
    await goto(live, "Lượt chạy")
    rows = page.get_by_role("table", name="Lịch sử lượt chạy").locator("tbody tr")
    await expect(rows).to_have_count(100)
    more = page.get_by_role("button", name="Xem lượt cũ hơn")
    await more.click()
    await expect(rows).to_have_count(101)
    await expect(more).to_have_count(0)
