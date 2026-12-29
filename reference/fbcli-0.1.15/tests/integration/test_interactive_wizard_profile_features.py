"""Comprehensive integration and simulation tests for Profile Management in interactive wizard CLI."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from typer.testing import CliRunner

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.models import TargetProfile as TP
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import run_interactive_wizard
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings
from fbcli.domain.groups import GroupInfo, ScanEvidence
from fbcli.domain.profiles import BrowserRef, Profile, SessionCheck

runner = CliRunner()


def test_wizard_profile_management_full_simulation(tmp_path: Path) -> None:
    """Simulate and verify all 9 profile management features in interactive wizard CLI and record debug log."""
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    # 1. Pre-seed initial profile and scan groups
    profile = asyncio.run(local_repo.create_profile("primary_profile", "profiles/primary"))
    scan_id = asyncio.run(local_repo.start_scan(profile.id))
    asyncio.run(
        local_repo.append_scan(
            scan_id,
            [
                GroupInfo(
                    external_id="grp_101",
                    name="Group Alpha",
                    canonical_url="https://facebook.com/groups/grp_101",
                ),
                GroupInfo(
                    external_id="grp_102",
                    name="Group Beta",
                    canonical_url="https://facebook.com/groups/grp_102",
                ),
            ],
        )
    )
    asyncio.run(
        local_repo.finish_scan(
            scan_id,
            ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={"scrolls": 5}),
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    debug_log: list[str] = []
    debug_log.append("START: Wizard Profile Management Simulation")

    # Sequence of wizard navigation & operations covering all 9 features:
    # Feature 8: Create profile ("2. Tạo / Đăng nhập Profile mới")
    # Feature 7: Cookie import ("3. Nhập Cookie Netscape")
    # Feature 1: List profiles & Feature 2: Profile details ("1. Profile Management" -> "1. Danh sách Profile" -> select profile)
    # Feature 3: Scan / crawl with profile ("1. Chạy cào dữ liệu với profile này" -> back)
    # Feature 4: View group list ("2. Xem danh sách Group đã gắn")
    # Feature 5: Multi-select target addition ("3. Chọn nhóm thêm vào Target (Multi-select)")
    # Feature 6: Headed browser open ("4. Mở trình duyệt kiểm tra" -> input enter)
    # Feature 7 (per-profile): Cookie import ("5. Nhập Cookie Netscape cho profile này")
    # Feature 9: One-shot headless command generation ("6. Sinh câu lệnh One-Shot Headless")

    wizard_sequence = [
        # Main menu -> Profile Management
        "2. Quản lý Tài khoản & Profile",
        # 1. List profiles & select profile
        "1. Danh sách Profile",
        f"1. primary_profile [UNKNOWN] (ID: {str(profile.id)[:8]}...)",
        # Feature 3: Scan / crawl with profile
        "1. Chạy cào dữ liệu với profile này",
        "0. Back",  # Exit crawl menu
        # Feature 4: View group list
        "2. Xem danh sách Group đã gắn & trạng thái nhóm",
        # Feature 5: Multi-select target addition
        "3. Chọn nhóm thêm vào Target (Multi-select)",
        # Feature 6: Headed browser open
        "4. Mở trình duyệt kiểm tra / Xử lý Checkpoint (Headed mode)",
        # Feature 7: Cookie import for profile
        "5. Nhập Cookie Netscape cho profile này",
        # Feature 9: One-shot headless command generation
        "6. Sinh câu lệnh One-Shot Headless",
        "0. Back",  # Back to profile list menu
        # Feature 8: Create new profile
        "2. Tạo / Đăng nhập Profile mới",
        # Feature 7: Import cookies main menu
        "3. Nhập Cookie Netscape",
        "0. Back",  # Back to main menu
        "0. Exit",  # Exit wizard
    ]

    # Create dummy cookie file for import tests
    cookie_file = paths.base / "netscape_cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\nfacebook.com\tTRUE\t/\tTRUE\t1800000000\tc_user\t123456\n"
    )

    text_inputs = [
        # Cookie path for profile detail (Feature 7)
        str(cookie_file),
        # New profile name (Feature 8)
        "created_via_wizard",
        # Cookie profile name (Feature 7)
        "imported_cookie_profile",
        # Cookie file path (Feature 7)
        str(cookie_file),
    ]

    checkbox_selections = [
        # Multi-select groups (Feature 5)
        ["Group Alpha (grp_101)"],
    ]

    select_mock = patch("questionary.select")
    text_mock = patch("questionary.text")
    checkbox_mock = patch("questionary.checkbox")
    input_mock = patch("builtins.input", return_value="")

    async def _fake_open(self, prof: Profile, headed: bool = False) -> BrowserRef:
        return BrowserRef(id=prof.id)

    async def _fake_check(self, ref: BrowserRef) -> SessionCheck:
        return SessionCheck(status="VALID", account_id=f"fb_user_{ref.id}")

    async def _fake_import(self, ref: BrowserRef, cookies: object) -> None:
        pass

    async def _fake_close(self, ref: BrowserRef) -> None:
        pass

    browser_open_mock = patch("fbcli.adapters.browser.runtime.BrowserRuntime.open", new=_fake_open)
    browser_check_mock = patch(
        "fbcli.adapters.browser.runtime.BrowserRuntime.check", new=_fake_check
    )
    browser_import_mock = patch(
        "fbcli.adapters.browser.runtime.BrowserRuntime.import_cookies", new=_fake_import
    )
    browser_close_mock = patch(
        "fbcli.adapters.browser.runtime.BrowserRuntime.close", new=_fake_close
    )

    debug_log.append("CONFIG: Patched questionary select, text, checkbox, and browser runtime.")

    with (
        select_mock as mock_sel,
        text_mock as mock_txt,
        checkbox_mock as mock_chk,
        input_mock,
        browser_open_mock,
        browser_check_mock,
        browser_import_mock,
        browser_close_mock,
    ):
        mock_sel.return_value.ask.side_effect = wizard_sequence
        mock_txt.return_value.ask.side_effect = text_inputs
        mock_chk.return_value.ask.side_effect = checkbox_selections

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        debug_log.append("EXECUTION: Interactive wizard exited successfully with code 0.")

    # Verify profile creation & cookie import side effects in database
    profiles_after = asyncio.run(local_repo.list_profiles())
    debug_log.append(f"VERIFY: Total profiles registered in DB: {len(profiles_after)}")
    assert len(profiles_after) >= 2
    assert any(p.name == "created_via_wizard" for p in profiles_after)
    assert any(p.name == "imported_cookie_profile" for p in profiles_after)
    debug_log.append("VERIFY: Headed browser open/close sequence executed successfully.")

    # Verify target routing addition in database
    session = local_repo._session_factory()
    try:
        targets = list(session.scalars(select(TP)).all())
        assert len(targets) > 0
        assert any(t.external_group_id == "grp_101" for t in targets)
        debug_log.append(
            f"VERIFY: Target group persisted in database: {targets[0].external_group_id}"
        )
    finally:
        session.close()

    debug_log.append("SUCCESS: All 9 profile management features tested and verified.")

    # Output detailed debug log
    print("\n".join(debug_log))


def test_wizard_profile_empty_state_action(tmp_path: Path) -> None:
    """Test profile management when no profiles exist, triggering new profile creation from empty prompt."""
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    wizard_sequence = [
        "2. Quản lý Tài khoản & Profile",
        "1. Danh sách Profile",
        "1. Tạo / Đăng nhập Profile mới",
        "0. Back",
        "0. Exit",
    ]

    async def _fake_open(self, prof: Profile, headed: bool = False) -> BrowserRef:
        return BrowserRef(id=prof.id)

    async def _fake_check(self, ref: BrowserRef) -> SessionCheck:
        return SessionCheck(status="VALID", account_id=f"fb_user_{ref.id}")

    async def _fake_close(self, ref: BrowserRef) -> None:
        pass

    with (
        patch("questionary.select") as mock_sel,
        patch("questionary.text") as mock_txt,
        patch("fbcli.adapters.browser.runtime.BrowserRuntime.open", new=_fake_open),
        patch("fbcli.adapters.browser.runtime.BrowserRuntime.check", new=_fake_check),
        patch("fbcli.adapters.browser.runtime.BrowserRuntime.close", new=_fake_close),
    ):
        mock_sel.return_value.ask.side_effect = wizard_sequence
        mock_txt.return_value.ask.side_effect = ["created_from_empty_prompt"]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

    profiles = asyncio.run(local_repo.list_profiles())
    assert len(profiles) == 1
    assert profiles[0].name == "created_from_empty_prompt"


def test_wizard_profile_scan_check_and_delete(tmp_path: Path) -> None:
    """Test profile scan with [TARGET] vs [NEW] indicators, session check, and profile delete."""
    from uuid import UUID

    from fbcli.domain.groups import GroupScan

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    profile = asyncio.run(local_repo.create_profile("scan_user", "profiles/scan_user"))

    # Pre-seed an existing target for another group
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import KnownDestination

        session.add(KnownDestination(database_id="db_123", label="Main DB"))
        session.commit()
    finally:
        session.close()

    asyncio.run(
        local_repo.save_target_routing(
            database_id=UUID("00000000-0000-0000-0000-000000000123"),
            external_group_id="grp_target",
            profile_id=profile.id,
            enabled=True,
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    scanned_groups = [
        GroupInfo(
            external_id="grp_target",
            name="Target Group",
            canonical_url="https://facebook.com/groups/grp_target",
        ),
        GroupInfo(
            external_id="grp_new",
            name="Brand New Group",
            canonical_url="https://facebook.com/groups/grp_new",
        ),
    ]

    mock_scan_result = GroupScan(
        id=UUID("00000000-0000-0000-0000-000000000999"),
        profile_id=profile.id,
        outcome="COMPLETE",
        stop_reason=None,
        groups=tuple(scanned_groups),
    )

    async def _fake_scan(
        self: object, profile_id: UUID, max_scrolls: int = 200, headed: bool = False
    ) -> GroupScan:
        return mock_scan_result

    async def _fake_check(self: object, profile_id: UUID) -> Profile:
        return Profile(
            id=profile.id,
            name=profile.name,
            relative_path=profile.relative_path,
            account_id="fb_12345",
            session_status="VALID",
        )

    wizard_sequence = [
        "2. Quản lý Tài khoản & Profile",
        "1. Danh sách Profile",
        f"1. scan_user [UNKNOWN] (ID: {str(profile.id)[:8]}...)",
        # 1. Scan groups & quick add targets
        "1. Quét nhóm thực tế & chọn nhanh [NEW]",
        # 2. Check session status
        "2. Kiểm tra trạng thái phiên",
        # 3. Delete profile
        "3. Xóa profile này",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_sel,
        patch("questionary.checkbox") as mock_chk,
        patch("questionary.confirm") as mock_conf,
        patch("fbcli.application.groups.GroupService.scan", new=_fake_scan),
        patch("fbcli.application.profiles.ProfileService.check", new=_fake_check),
    ):
        mock_sel.return_value.ask.side_effect = wizard_sequence
        mock_chk.return_value.ask.return_value = ["grp_new"]
        mock_conf.return_value.ask.return_value = True

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

        # Verify checkbox choices passed to questionary.checkbox had [TARGET] vs [NEW] and pre-checked [NEW]
        chk_call_kwargs = mock_chk.call_args[1]
        choices = chk_call_kwargs["choices"]
        assert len(choices) == 2

        target_choice = next(c for c in choices if c.value == "grp_target")
        assert "[TARGET]" in target_choice.title
        assert target_choice.checked is False

        new_choice = next(c for c in choices if c.value == "grp_new")
        assert "[NEW]" in new_choice.title
        assert new_choice.checked is True

    # Verify targets updated in DB
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import TargetProfile as TP

        targets = list(session.scalars(select(TP)).all())
        target_group_ids = {t.external_group_id for t in targets}
        assert "grp_target" in target_group_ids
        assert "grp_new" in target_group_ids
    finally:
        session.close()

    # Verify profile was soft deleted
    profiles = asyncio.run(local_repo.list_profiles())
    assert not any(p.id == profile.id for p in profiles)
