"""Features that are not built yet: each one is labelled, locked, silent and never faked."""

from __future__ import annotations

from playwright.async_api import Locator, expect

from tests.ui.conftest import LiveApp

OPENERS = {"cookie-import", "crawl-profiles", "schedule", "backfill", "setup-wizard"}
SAMPLES = ("overview", "reports", "upcoming", "failed-files")
EXPECTED = {
    "overview", "cookie-import", "session-pause", "group-toggle", "crawl-profiles", "schedule",
    "upcoming", "failed-files", "backfill", "reports", "connections", "windows-task", "disk",
    "worker-limits", "setup-wizard", "worker",
}  # fmt: skip
SAMPLE_TEXT = "Dữ liệu mẫu, không phải kết quả thật"


async def pending_table(live: LiveApp) -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = await live.page.evaluate("window.__PENDING__")
    return table


async def reveal(live: LiveApp, key: str, where: str) -> Locator:
    """Go to the screen of a pending feature and open its dialog when it has one."""
    page = live.page
    dialog = page.locator("dialog[open]")
    if await dialog.count():
        await dialog.locator("[data-close]").first.click()
    await page.evaluate(f"location.hash = '#/{where}'")
    if key in OPENERS:
        await page.locator(f'[data-opens="{key}"]').click()
    target = page.locator(f'[data-pending="{key}"]')
    await expect(target).to_be_visible()
    return target


async def test_every_pending_feature_is_reachable_and_labelled(app_page: LiveApp) -> None:
    live = app_page
    table = await pending_table(live)
    assert set(table) == EXPECTED
    for key, entry in table.items():
        assert entry["title"]
        target = await reveal(live, key, entry["where"])
        await expect(target).to_contain_text("Chưa triển khai")
    assert live.errors == []


async def test_pending_controls_are_disabled_and_send_nothing(app_page: LiveApp) -> None:
    live = app_page
    sent: list[str] = []
    live.page.on(
        "request",
        lambda r: sent.append(f"{r.method} {r.url}") if r.method != "GET" else None,
    )
    for key, entry in (await pending_table(live)).items():
        target = await reveal(live, key, entry["where"])
        controls = target.locator("button:not([data-close]), input, select, textarea")
        count = await controls.count()
        assert count > 0, f"{key} has nothing to lock"
        for index in range(count):
            locked = await controls.nth(index).evaluate("el => el.matches(':disabled')")
            assert locked, f"{key}: control {index} is not disabled"
        # Clicking a locked control does nothing.
        await controls.first.click(force=True)
    assert sent == []


async def test_sample_data_is_always_announced(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    table = await pending_table(live)
    for key in SAMPLES:
        target = await reveal(live, key, table[key]["where"])
        banners = target.locator(".sample-banner")
        await page.evaluate("window.scrollTo(0, 0)")
        await expect(banners.first).to_contain_text(SAMPLE_TEXT)
        await expect(banners.first).to_be_in_viewport()
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await expect(banners.last).to_contain_text(SAMPLE_TEXT)
        await expect(banners.last).to_be_in_viewport()


async def test_no_sample_values_on_live_screens(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    names: list[str] = await page.evaluate("window.__SAMPLE_NAMES__")
    assert names and all(name.startswith("Ví dụ:") for name in names)
    session = live.make_session()
    await live.add_group(session)
    for screen in ("session", "nhom", "he-thong"):
        await page.evaluate(f"location.hash = '#/{screen}'")
        await page.reload()
        await expect(page.get_by_role("heading", level=1)).to_be_visible()
        await page.wait_for_load_state("networkidle")
        text = await page.locator("main").inner_text()
        for name in names:
            assert name not in text, f"{name!r} shows on {screen}"
        assert SAMPLE_TEXT not in text


async def test_worker_state_is_not_claimed(app_page: LiveApp) -> None:
    nav = app_page.page.get_by_role("navigation", name="Menu chính")
    await expect(nav).to_contain_text("Chưa triển khai")
    text = (await nav.inner_text()).lower()
    for claim in ("đang bật", "đang chạy", "hoạt động"):
        assert claim not in text


async def test_app_opens_on_groups(app_page: LiveApp) -> None:
    page = app_page.page
    assert page.url.endswith("/#/nhom")
    await expect(page.get_by_role("heading", level=1, name="Nhóm")).to_be_visible()
    await expect(
        page.get_by_role("navigation", name="Menu chính").locator('[aria-current="page"]')
    ).to_have_text("Nhóm")


async def test_overview_and_reports_are_screens_of_their_own(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    for screen, heading in (("tong-quan", "Tổng quan"), ("bao-cao", "Báo cáo")):
        await page.evaluate(f"location.hash = '#/{screen}'")
        await expect(page.get_by_role("heading", level=1, name=heading)).to_be_visible()
    await expect(page.get_by_text("Mỗi bài tính một lần mỗi ngày")).to_be_visible()
    assert live.errors == []
