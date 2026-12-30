"""The cookie import dialog: pick files or a folder, see one line per file."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.async_api import Page, expect

from fbcrawler.core.application.sessions import ImportOutcome
from tests.ui.conftest import LiveApp

SECRET = "synthetic-secret-cookie-value"


def fake_import(seen: list[str]):  # type: ignore[no-untyped-def]
    async def run(text: str) -> ImportOutcome:
        seen.append(text)
        if "bad" in text:
            return ImportOutcome(False, None, "File không có cookie Facebook dùng được")
        return ImportOutcome(True, uuid4(), "Đã nhập session-01")

    return run


async def open_dialog(live: LiveApp) -> None:
    await live.page.evaluate("location.hash = '#/session'")
    await live.page.get_by_role("button", name="Nhập cookie").click()


async def test_files_give_one_result_line_each(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    seen: list[str] = []
    monkeypatch.setattr(live.services.sessions, "import_cookies", fake_import(seen))
    good, bad = tmp_path / "tot.txt", tmp_path / "xau.txt"
    good.write_text(f"ok {SECRET}")
    bad.write_text(f"bad {SECRET}")
    await open_dialog(live)
    await expect(page.get_by_text("App không giữ bản sao file cookie")).to_be_visible()
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Chọn file").click()
    await (await chooser.value).set_files([good, bad])
    results = page.get_by_role("list", name="Kết quả nhập").get_by_role("listitem")
    await expect(results).to_have_count(2)
    await expect(results.nth(0)).to_have_text("tot.txt: Đã nhập session-01")
    await expect(results.nth(1)).to_have_text("xau.txt: File không có cookie Facebook dùng được")
    assert len(seen) == 2
    await expect(page.locator("dialog")).not_to_contain_text(SECRET)
    assert live.errors == []


async def test_folder_sends_only_txt_files(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    seen: list[str] = []
    monkeypatch.setattr(live.services.sessions, "import_cookies", fake_import(seen))
    folder = tmp_path / "cookies"
    folder.mkdir()
    (folder / "a.txt").write_text("ok a")
    (folder / "b.TXT").write_text("ok b")
    (folder / "ghi-chu.md").write_text("ok note")
    await open_dialog(live)
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Chọn thư mục").click()
    await (await chooser.value).set_files(folder)
    results = page.get_by_role("list", name="Kết quả nhập").get_by_role("listitem")
    await expect(results).to_have_count(2)
    assert sorted(seen) == ["ok a", "ok b"]


async def test_folder_without_txt_says_so_and_sends_nothing(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    seen: list[str] = []
    monkeypatch.setattr(live.services.sessions, "import_cookies", fake_import(seen))
    folder = tmp_path / "trong"
    folder.mkdir()
    (folder / "ghi-chu.md").write_text("x")
    await open_dialog(live)
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Chọn thư mục").click()
    await (await chooser.value).set_files(folder)
    await expect(page.get_by_role("alert")).to_contain_text("không có file .txt")
    assert seen == []


def slow_import(live: LiveApp):  # type: ignore[no-untyped-def]
    """Takes a moment, like a real browser, then makes a real session (or refuses)."""

    async def run(text: str) -> ImportOutcome:
        await asyncio.sleep(0.5)
        if "bad" in text:
            return ImportOutcome(False, None, "Cookie đã hết hạn hoặc bị từ chối")
        session_id = live.make_session(text)
        await live.services.accounts.sync(live.services.store.list())
        await live.services.accounts.set_status(session_id, "READY", datetime.now(UTC))
        return ImportOutcome(True, session_id, "Đã nhập session")

    return run


async def choose_folder(page: Page, folder: Path) -> None:
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Chọn thư mục").click()
    await (await chooser.value).set_files(folder)


async def test_sessions_of_a_folder_show_up_when_the_import_ends(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    monkeypatch.setattr(live.services.sessions, "import_cookies", slow_import(live))
    folder = tmp_path / "cookies"
    folder.mkdir()
    (folder / "a.txt").write_text("111")
    (folder / "b.txt").write_text("222")
    (folder / "c.txt").write_text("bad")
    await open_dialog(live)
    await choose_folder(page, folder)
    dialog = page.locator("dialog")
    await expect(dialog.get_by_role("status")).to_have_text("Đã nhập 2/3 file")
    rows = page.locator("table[aria-label='Danh sách session'] tbody tr")
    await expect(rows).to_have_count(2)  # behind the dialog, without closing it
    assert live.errors == []


async def test_a_folder_with_no_usable_cookie_is_an_error_with_the_reason(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    monkeypatch.setattr(live.services.sessions, "import_cookies", slow_import(live))
    folder = tmp_path / "cookies"
    folder.mkdir()
    (folder / "a.txt").write_text("bad")
    (folder / "b.json").write_text("bad")
    await open_dialog(live)
    await choose_folder(page, folder)
    alert = page.locator("dialog").get_by_role("alert")
    await expect(alert).to_contain_text("Đã nhập 0/1 file. Không có session nào được")
    await expect(page.locator("dialog")).to_contain_text("Bỏ qua 1 file không phải .txt")
    await expect(page.get_by_role("list", name="Kết quả nhập")).to_contain_text(
        "Cookie đã hết hạn"
    )
