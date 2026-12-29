"""E2E integration tests for interactive wizard menu navigation and option execution."""

from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

from typer.testing import CliRunner

from fbcli import __version__
from fbcli.cli.app import create_app
from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import run_interactive_wizard
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings

runner = CliRunner()


def test_interactive_wizard_e2e_navigation_flow(tmp_path) -> None:
    """Test navigating through main menu and submenus using mocked interactive answers."""
    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    # Sequence of wizard selections:
    # 1. Crawl Operations -> Back
    # 2. Profile Management -> Back
    # 3. Target Management -> Back
    # 4. Run History & Error Logs -> Back
    # 5. System & Doctor -> Back
    # 6. Exit
    answers = [
        "1. Thực thi cào dữ liệu",
        "0. Back",
        "2. Quản lý Tài khoản & Profile",
        "0. Back",
        "3. Quản lý Nhóm mục tiêu",
        "0. Back",
        "4. Lịch sử Chạy & Nhật ký Lỗi",
        "0. Back",
        "5. Hệ thống & Sức khỏe",
        "0. Back",
        "0. Exit",
    ]

    with patch("questionary.select") as mock_select:
        mock_select.return_value.ask.side_effect = answers
        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0


def test_interactive_wizard_cli_command(tmp_path, monkeypatch) -> None:
    """Test 'fbcli wizard' entrypoint with immediate exit answer."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    with patch("questionary.select") as mock_select:
        mock_select.return_value.ask.return_value = "0. Exit"
        result = runner.invoke(app, ["wizard"])
        assert result.exit_code == 0
        assert "Facebook Crawler CLI: Interactive Wizard" in result.output
        assert f"v{__version__}" in result.output


def test_interactive_wizard_profile_list_and_drilldown(tmp_path) -> None:
    """Test viewing profile list and drilling down into profile actions."""
    import asyncio

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    # Pre-seed a profile
    asyncio.run(local_repo.create_profile("fb_test_user", "profiles/dummy"))

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    answers = [
        "2. Profile Management",
        "1. Danh sách Profile",
        "1. fb_test_user [UNKNOWN]",
        "6. Sinh câu lệnh One-Shot Headless",
        "0. Back",
        "0. Back",
        "0. Back",
        "0. Exit",
    ]

    with patch("questionary.select") as mock_select:
        mock_select.return_value.ask.side_effect = answers
        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0


def test_interactive_wizard_crawl_direct_run_and_summary(tmp_path) -> None:
    """Test executing a crawl directly from the interactive wizard and rendering summary."""
    from uuid import uuid4

    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 15, "comments": 42},
        attachment_counts={"images": 8},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "1. Discover",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = ["123456789", "25"]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_crawl.called


def test_interactive_wizard_crawl_all(tmp_path) -> None:
    """Test choosing crawl all targets from menu in interactive wizard."""
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 10, "comments": 20},
        attachment_counts={"images": 2},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "6. Crawl All (Cào tất cả nhóm mục tiêu)",
        "1. Run Sequence (Chuỗi tự động)",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = ["50"]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_crawl.called
        call_args = mock_crawl.call_args[0]
        config = call_args[1]
        assert config.all_targets is True


def test_interactive_wizard_crawl_all_via_group_input(tmp_path) -> None:
    """Test typing 'all' in group ID prompt in interactive wizard."""
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 5, "comments": 10},
        attachment_counts={"images": 1},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "1. Discover",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = ["all", "25"]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_crawl.called
        call_args = mock_crawl.call_args[0]
        config = call_args[1]
        assert config.all_targets is True


def test_interactive_wizard_pty_comprehensive_navigation(tmp_path) -> None:
    """E2E PTY test accessing real CLI and interacting with all main menu options and submenus."""
    import os
    import pty
    import select
    import subprocess
    import sys
    import time

    master, slave = pty.openpty()
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["TERM"] = "dumb"

    p = subprocess.Popen(
        [sys.executable, "-m", "fbcli", "wizard"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=env,
        text=True,
    )
    os.close(slave)

    time.sleep(0.5)
    # Test System & Doctor menu (Option 5) -> Doctor check (1) -> DB Migrate (2) -> Back -> Exit
    os.write(master, b"\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\r")  # Main menu index 5: System & Doctor
    time.sleep(0.3)
    os.write(master, b"\x1b[B\r")  # Submenu index 1: Doctor check
    time.sleep(0.3)
    os.write(master, b"\x1b[B\x1b[B\r")  # Submenu index 2: DB Migrate
    time.sleep(0.3)
    os.write(master, b"\r")  # Submenu index 0: Back
    time.sleep(0.3)
    os.write(master, b"\r")  # Main menu index 0: Exit

    out = b""
    deadline = time.time() + 8.0
    while time.time() < deadline and p.poll() is None:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 1024)
                if not chunk:
                    break
                out += chunk
            except OSError:
                break
    os.close(master)
    p.wait(timeout=5)
    assert p.returncode == 0
    output_str = out.decode("utf-8", errors="ignore")
    assert "System & Doctor" in output_str or "Kiểm tra trạng thái hệ thống" in output_str


def test_interactive_wizard_pty_target_and_profile_flows(tmp_path) -> None:
    """E2E PTY test interacting with Target Management and Profile Management menus."""
    import os
    import pty
    import select
    import subprocess
    import sys
    import time

    master, slave = pty.openpty()
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["TERM"] = "dumb"

    p = subprocess.Popen(
        [sys.executable, "-m", "fbcli", "wizard"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=env,
        text=True,
    )
    os.close(slave)

    time.sleep(0.5)
    # Target Management (Option 3) -> Add target (2) -> enter group id -> Back -> Exit
    os.write(master, b"\x1b[B\x1b[B\x1b[B\r")  # Index 3: Target Management
    time.sleep(0.3)
    os.write(master, b"\x1b[B\x1b[B\r")  # Index 2: Add new group
    time.sleep(0.3)
    os.write(master, b"987654321\r")  # Enter group ID
    time.sleep(0.3)
    os.write(master, b"\r")  # Index 0: Back
    time.sleep(0.3)
    os.write(master, b"\r")  # Main menu index 0: Exit

    out = b""
    deadline = time.time() + 8.0
    while time.time() < deadline and p.poll() is None:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 1024)
                if not chunk:
                    break
                out += chunk
            except OSError:
                break
    os.close(master)
    p.wait(timeout=5)
    assert p.returncode == 0
    output_str = out.decode("utf-8", errors="ignore")
    assert "Target Management" in output_str or "987654321" in output_str


def test_interactive_wizard_pty_crawl_operations(tmp_path) -> None:
    """E2E PTY test interacting with Crawl Operations menu and generating headless command."""
    import os
    import pty
    import select
    import subprocess
    import sys
    import time

    master, slave = pty.openpty()
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_ENV=test\n")
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["TERM"] = "dumb"

    p = subprocess.Popen(
        [sys.executable, "-m", "fbcli", "--env-file", str(env_file), "wizard"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=env,
        text=True,
    )
    os.close(slave)

    time.sleep(0.5)
    # Crawl Operations (1) -> Discover (1) -> group id -> max posts -> generate headless command (1) -> Back (0) -> Exit (0)
    os.write(master, b"\x1b[B\r")  # Index 1: Crawl Operations
    time.sleep(0.3)
    os.write(master, b"\x1b[B\r")  # Index 1: Discover
    time.sleep(0.3)
    os.write(master, b"my_target_group\r")  # Enter group
    time.sleep(0.3)
    os.write(master, b"30\r")  # Enter max posts
    time.sleep(0.3)
    os.write(master, b"\x1b[B\r")  # Index 1: Sinh câu lệnh One-Shot Headless
    time.sleep(0.3)
    os.write(master, b"\r")  # Index 0: Back
    time.sleep(0.3)
    os.write(master, b"\r")  # Index 0: Exit

    out = b""
    deadline = time.time() + 8.0
    while time.time() < deadline and p.poll() is None:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 1024)
                if not chunk:
                    break
                out += chunk
            except OSError:
                break
    os.close(master)
    p.wait(timeout=5)
    assert p.returncode == 0
    output_str = out.decode("utf-8", errors="ignore")
    assert "Crawl Operations" in output_str or "my_target_group" in output_str


def test_interactive_wizard_pty_history_menu(tmp_path) -> None:
    """E2E PTY test interacting with Run History & Error Logs menu."""
    import os
    import pty
    import select
    import subprocess
    import sys
    import time

    master, slave = pty.openpty()
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["TERM"] = "dumb"

    p = subprocess.Popen(
        [sys.executable, "-m", "fbcli", "wizard"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=env,
        text=True,
    )
    os.close(slave)

    time.sleep(0.5)
    # Run History (4) -> Recent runs (1) -> Error logs (2) -> Back (0) -> Exit (0)
    os.write(master, b"\x1b[B\x1b[B\x1b[B\x1b[B\r")  # Index 4: Run History & Error Logs
    time.sleep(0.3)
    os.write(master, b"\x1b[B\r")  # Index 1: Xem danh sách các lần chạy gần đây
    time.sleep(0.3)
    os.write(master, b"\x1b[B\x1b[B\r")  # Index 2: Xem chi tiết lỗi / Stop reason
    time.sleep(0.3)
    os.write(master, b"\r")  # Index 0: Back
    time.sleep(0.3)
    os.write(master, b"\r")  # Index 0: Exit

    out = b""
    deadline = time.time() + 8.0
    while time.time() < deadline and p.poll() is None:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 1024)
                if not chunk:
                    break
                out += chunk
            except OSError:
                break
    os.close(master)
    p.wait(timeout=5)
    assert p.returncode == 0
    output_str = out.decode("utf-8", errors="ignore")
    assert "Run History" in output_str or "lần chạy gần đây" in output_str


def test_interactive_wizard_all_crawl_subcommands_and_cancel(tmp_path) -> None:
    """Test all crawl subcommands (Activity, Comments, Backfill, Run) and cancel action."""
    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    answers = [
        # Main -> Crawl
        "1. Crawl Operations",
        # 2. Activity -> Cancel action
        "2. Activity",
        "0. Hủy thao tác",
        # 3. Comments -> Headless command
        "3. Comments",
        "1. Sinh câu lệnh One-Shot Headless để chạy ngầm",
        # 4. Backfill -> Cancel action
        "4. Backfill",
        "0. Hủy thao tác",
        # 5. Run sequence -> Headless command
        "5. Run Sequence",
        "1. Sinh câu lệnh One-Shot Headless để chạy ngầm",
        # Back -> Exit
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            "act_grp",
            "15",
            "cmt_grp",
            "20",
            "",
            "",
            "bf_grp",
            "10",
            "seq_grp",
            "5",
        ]
        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0


def test_interactive_wizard_all_profile_and_target_options(tmp_path) -> None:
    """Test empty profile prompts, profile creation, and target synchronization."""
    import asyncio

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination, TargetProfile
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    # Pre-seed a profile and a target
    prof = asyncio.run(local_repo.create_profile("seeded_profile", "profiles/seeded"))
    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id="db_main_123", label="Main DB"))
        session.flush()
        session.add(
            TargetProfile(
                database_id="db_main_123",
                external_group_id="group_111",
                profile_id=str(prof.id),
                enabled=True,
                access_status="ACCESSIBLE",
            )
        )
        session.commit()
    finally:
        session.close()

    app_ctx = AppContext(
        settings=Settings(
            database_url=f"sqlite:///{paths.base}/test.sqlite",
            minio_endpoint="http://localhost:9000",
        ),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    dummy_cookie = tmp_path / "cookie.txt"
    dummy_cookie.write_text("# Netscape HTTP Cookie File\n")

    answers = [
        # 1. Profile Management
        "2. Profile Management",
        # View profile list -> select seeded_profile
        "1. Danh sách Profile",
        "1. seeded_profile [UNKNOWN]",
        # Profile detail: 2. View groups (empty)
        "2. Xem danh sách Group đã gắn & trạng thái nhóm",
        # Profile detail: 3. Add group to target (empty)
        "3. Chọn nhóm thêm vào Target (Multi-select)",
        # Profile detail: 5. Import cookie (valid)
        "5. Nhập Cookie Netscape cho profile này",
        # Back from detail
        "0. Back",
        # 2. Create new profile
        "2. Tạo / Đăng nhập Profile mới",
        # 3. Import profile cookies directly
        "3. Nhập Cookie Netscape",
        # Back to main
        "0. Back",
        # 2. Target Management
        "3. Target Management",
        # List targets
        "1. Xem danh sách Target",
        # Add target
        "2. Thêm nhóm mới (URL / ID)",
        # Sync from server
        "3. Đồng bộ từ server",
        # Back to main
        "0. Back",
        # 3. System & Doctor -> MinIO sync
        "5. System & Doctor",
        "3. Đồng bộ file đính kèm lên MinIO (file sync)",
        "0. Back",
        # Exit
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            str(dummy_cookie),  # Detail cookie path
            "new_wizard_user",  # New profile name
            "imported_user",  # Import profile name
            str(dummy_cookie),  # Import cookie path
            "target_999",  # Target group id
        ]
        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0


def test_interactive_wizard_profile_scan_and_management_e2e(tmp_path) -> None:
    """E2E test verifying profile scan with [TARGET] vs [NEW] indicators, session check, and delete."""
    import asyncio
    from uuid import UUID

    from sqlalchemy import select

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination, TargetProfile
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.domain.groups import GroupInfo, GroupScan
    from fbcli.domain.profiles import Profile

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    # Pre-seed a profile and an existing target
    profile = asyncio.run(local_repo.create_profile("tester_profile", "profiles/tester_profile"))
    session = local_repo._session_factory()
    try:
        session.add(
            KnownDestination(database_id="00000000-0000-0000-0000-000000000001", label="DB")
        )
        session.commit()
    finally:
        session.close()

    asyncio.run(
        local_repo.save_target_routing(
            database_id=UUID("00000000-0000-0000-0000-000000000001"),
            external_group_id="group_old_target",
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

    mock_scan_result = GroupScan(
        id=UUID("00000000-0000-0000-0000-000000000099"),
        profile_id=profile.id,
        outcome="COMPLETE",
        stop_reason=None,
        groups=(
            GroupInfo(
                external_id="group_old_target",
                name="Old Target Group",
                canonical_url="https://facebook.com/groups/group_old_target",
            ),
            GroupInfo(
                external_id="group_fresh_new",
                name="Fresh New Group",
                canonical_url="https://facebook.com/groups/group_fresh_new",
            ),
        ),
    )

    async def _mock_scan(
        self: object, profile_id: UUID, max_scrolls: int = 200, headed: bool = False
    ) -> GroupScan:
        return mock_scan_result

    async def _mock_check(self: object, profile_id: UUID) -> Profile:
        return Profile(
            id=profile.id,
            name=profile.name,
            relative_path=profile.relative_path,
            account_id="act_45678",
            session_status="VALID",
        )

    answers = [
        "2. Profile Management",
        "1. Danh sách Profile",
        f"1. tester_profile [UNKNOWN] (ID: {str(profile.id)[:8]}...)",
        # 1. Profile Scan & Targets
        "1. Quét nhóm thực tế & chọn nhanh [NEW]",
        # 2. Check session status
        "2. Kiểm tra trạng thái phiên",
        # 3. Delete profile
        "3. Xóa profile này",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.checkbox") as mock_checkbox,
        patch("questionary.confirm") as mock_confirm,
        patch("fbcli.application.groups.GroupService.scan", new=_mock_scan),
        patch("fbcli.application.profiles.ProfileService.check", new=_mock_check),
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_checkbox.return_value.ask.return_value = ["group_fresh_new"]
        mock_confirm.return_value.ask.return_value = True

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

        # Verify checkbox choices passed to questionary.checkbox
        checkbox_args = mock_checkbox.call_args[1]
        choices = checkbox_args["choices"]
        assert len(choices) == 2

        old_target_choice = next(c for c in choices if c.value == "group_old_target")
        assert "[TARGET]" in old_target_choice.title
        assert old_target_choice.checked is False

        fresh_choice = next(c for c in choices if c.value == "group_fresh_new")
        assert "[NEW]" in fresh_choice.title
        assert fresh_choice.checked is True

    # Verify target routing addition in DB
    session = local_repo._session_factory()
    try:
        targets = list(session.scalars(select(TargetProfile)).all())
        target_ids = {t.external_group_id for t in targets}
        assert "group_old_target" in target_ids
        assert "group_fresh_new" in target_ids
    finally:
        session.close()

    # Verify profile was deleted
    profiles_remaining = asyncio.run(local_repo.list_profiles())
    assert not any(p.id == profile.id for p in profiles_remaining)


def test_interactive_wizard_target_sorting_inactive_first_then_active_alphabetical(
    tmp_path,
) -> None:
    """Test that target list is sorted with Inactive targets first, Active second, then A-Z."""
    import asyncio
    from uuid import UUID

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import (
        DiscoveredGroup,
        KnownDestination,
    )
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    prof = asyncio.run(local_repo.create_profile("target_sorter", "profiles/target_sorter"))
    db_id = UUID("00000000-0000-0000-0000-000000000002")

    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id=str(db_id), label="DB"))
        # Add discovered groups with names
        session.add(
            DiscoveredGroup(
                external_group_id="grp_zebra",
                name="Zebra Inactive",
                canonical_url="https://facebook.com/groups/grp_zebra",
            )
        )
        session.add(
            DiscoveredGroup(
                external_group_id="grp_apple",
                name="Apple Inactive",
                canonical_url="https://facebook.com/groups/grp_apple",
            )
        )
        session.add(
            DiscoveredGroup(
                external_group_id="grp_mango",
                name="Mango Active",
                canonical_url="https://facebook.com/groups/grp_mango",
            )
        )
        session.add(
            DiscoveredGroup(
                external_group_id="grp_banana",
                name="Banana Active",
                canonical_url="https://facebook.com/groups/grp_banana",
            )
        )
        session.commit()
    finally:
        session.close()

    # Pre-seed targets: 2 inactive, 2 active
    # Inactive: grp_zebra (Zebra Inactive), grp_apple (Apple Inactive)
    # Active: grp_mango (Mango Active), grp_banana (Banana Active)
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_zebra",
            profile_id=prof.id,
            enabled=False,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_apple",
            profile_id=prof.id,
            enabled=False,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_mango",
            profile_id=prof.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_banana",
            profile_id=prof.id,
            enabled=True,
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    from fbcli.cli.shell.wizard import _get_sorted_targets

    sorted_targets = _get_sorted_targets(app_ctx, local_repo)
    # Expected order:
    # Inactive targets FIRST: Apple Inactive, Zebra Inactive
    # Active targets SECOND: Banana Active, Mango Active
    assert len(sorted_targets) == 4
    assert [t.name for t in sorted_targets] == [
        "Apple Inactive",
        "Zebra Inactive",
        "Banana Active",
        "Mango Active",
    ]
    assert [t.enabled for t in sorted_targets] == [False, False, True, True]


def test_interactive_wizard_target_batch_actions_activate_deactivate_delete(tmp_path) -> None:
    """Test batch operations on targets: activate, deactivate, and remove."""
    import asyncio
    from uuid import UUID

    from sqlalchemy import select

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination, TargetProfile
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    prof = asyncio.run(local_repo.create_profile("batch_user", "profiles/batch_user"))
    db_id = UUID("00000000-0000-0000-0000-000000000003")

    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id=str(db_id), label="DB"))
        session.commit()
    finally:
        session.close()

    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="target_act1",
            profile_id=prof.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="target_act2",
            profile_id=prof.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="target_inact1",
            profile_id=prof.id,
            enabled=False,
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    # 1. Batch Deactivate target_act1 and target_act2
    answers = [
        "3. Quản lý Nhóm mục tiêu",
        "2. Thao tác hàng loạt trên Target",
        "3. Deactivate",
        # 2. Batch Activate target_inact1
        "2. Thao tác hàng loạt trên Target",
        "2. Activate",
        # 3. Batch Remove target_act2
        "2. Thao tác hàng loạt trên Target",
        "4. Remove",
        "0. Back",
        "0. Exit",
    ]

    checkbox_answers = [
        ["target_act1", "target_act2"],  # Select for deactivate
        ["target_inact1"],  # Select for activate
        ["target_act2"],  # Select for remove
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.checkbox") as mock_checkbox,
        patch("questionary.confirm") as mock_confirm,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_checkbox.return_value.ask.side_effect = checkbox_answers
        mock_confirm.return_value.ask.return_value = True

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

    # Verify changes in DB
    session = local_repo._session_factory()
    try:
        targets = list(session.scalars(select(TargetProfile)).all())
        target_map = {t.external_group_id: t.enabled for t in targets}
        # target_act1 was deactivated
        assert target_map["target_act1"] is False
        # target_inact1 was activated
        assert target_map["target_inact1"] is True
        # target_act2 was removed
        assert "target_act2" not in target_map
    finally:
        session.close()


def test_interactive_wizard_target_batch_crawl(tmp_path) -> None:
    """Test batch crawl action on selected targets."""
    import asyncio
    from uuid import UUID, uuid4

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    prof = asyncio.run(local_repo.create_profile("crawl_batch_user", "profiles/crawl_user"))
    db_id = UUID("00000000-0000-0000-0000-000000000004")

    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id=str(db_id), label="DB"))
        session.commit()
    finally:
        session.close()

    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="target_c1",
            profile_id=prof.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="target_c2",
            profile_id=prof.id,
            enabled=True,
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 10, "comments": 20},
        attachment_counts={"images": 0},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "3. Quản lý Nhóm mục tiêu",
        "2. Thao tác hàng loạt trên Target",
        "1. Crawl selected",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.checkbox") as mock_checkbox,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_checkbox.return_value.ask.return_value = ["target_c1", "target_c2"]
        mock_text.return_value.ask.return_value = "20"

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_crawl.called
        config = mock_crawl.call_args[0][1]
        assert set(config.group_ids) == {"target_c1", "target_c2"}


def test_interactive_wizard_target_candidates_view_and_add(tmp_path) -> None:
    """Test viewing candidate groups from scan snapshot and adding them to targets."""
    import asyncio
    from uuid import UUID

    from sqlalchemy import select

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination, TargetProfile
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.domain.groups import GroupInfo, ScanEvidence

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    prof = asyncio.run(local_repo.create_profile("cand_user", "profiles/cand_user"))
    db_id = UUID("00000000-0000-0000-0000-000000000005")

    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id=str(db_id), label="DB"))
        session.commit()
    finally:
        session.close()

    # Pre-seed a scan with candidate groups
    scan_id = asyncio.run(local_repo.start_scan(prof.id))
    asyncio.run(
        local_repo.append_scan(
            scan_id,
            [
                GroupInfo(
                    external_id="cand_grp_1",
                    name="Candidate Group 1",
                    canonical_url="https://facebook.com/groups/cand_grp_1",
                ),
                GroupInfo(
                    external_id="cand_grp_2",
                    name="Candidate Group 2",
                    canonical_url="https://facebook.com/groups/cand_grp_2",
                ),
            ],
        )
    )
    asyncio.run(
        local_repo.finish_scan(
            scan_id,
            ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={}),
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    answers = [
        "3. Quản lý Nhóm mục tiêu",
        "4. Nhóm ứng viên từ scan",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.checkbox") as mock_checkbox,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_checkbox.return_value.ask.return_value = ["cand_grp_1"]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

        # Verify checkbox choices passed had candidates
        cb_kwargs = mock_checkbox.call_args[1]
        choices = cb_kwargs["choices"]
        assert len(choices) == 2
        cand_values = {c.value for c in choices}
        assert "cand_grp_1" in cand_values
        assert "cand_grp_2" in cand_values

    # Verify cand_grp_1 was added to TargetProfile
    session = local_repo._session_factory()
    try:
        targets = list(session.scalars(select(TargetProfile)).all())
        target_ids = {t.external_group_id for t in targets}
        assert "cand_grp_1" in target_ids
        assert "cand_grp_2" not in target_ids
    finally:
        session.close()


def test_interactive_wizard_automated_batch_sequence_multi_profile(tmp_path) -> None:
    """Test automated batch sequence looping across all READY profiles with 1-day window."""
    import asyncio
    from datetime import UTC, datetime
    from uuid import UUID, uuid4

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import KnownDestination
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    # Pre-seed 3 profiles: 2 READY, 1 CHALLENGED
    prof_ready_1 = asyncio.run(local_repo.create_profile("ready_user_1", "profiles/r1"))
    prof_ready_2 = asyncio.run(local_repo.create_profile("ready_user_2", "profiles/r2"))
    prof_unready = asyncio.run(local_repo.create_profile("unready_user", "profiles/u1"))

    # Update session_status
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import Profile as LocalProfileModel

        p1_row = session.get(LocalProfileModel, str(prof_ready_1.id))
        if p1_row:
            p1_row.session_status = "READY"
        p2_row = session.get(LocalProfileModel, str(prof_ready_2.id))
        if p2_row:
            p2_row.session_status = "READY"
        u_row = session.get(LocalProfileModel, str(prof_unready.id))
        if u_row:
            u_row.session_status = "CHALLENGED"
        session.commit()
    finally:
        session.close()

    db_id = UUID("00000000-0000-0000-0000-000000000006")
    session = local_repo._session_factory()
    try:
        session.add(KnownDestination(database_id=str(db_id), label="DB"))
        session.commit()
    finally:
        session.close()

    # Pre-seed targets:
    # prof_ready_1 has grp_r1 (enabled) and grp_r1_off (disabled)
    # prof_ready_2 has grp_r2 (enabled)
    # prof_unready has grp_u (enabled)
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_r1",
            profile_id=prof_ready_1.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_r1_off",
            profile_id=prof_ready_1.id,
            enabled=False,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_r2",
            profile_id=prof_ready_2.id,
            enabled=True,
        )
    )
    asyncio.run(
        local_repo.save_target_routing(
            database_id=db_id,
            external_group_id="grp_u",
            profile_id=prof_unready.id,
            enabled=True,
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 5, "comments": 10},
        attachment_counts={"images": 0},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "7. Automated Batch Sequence (Tất cả Profile READY: discover -> activity -> comments)",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

        # Should execute 6 crawl operations: 3 stages for prof_ready_1, 3 stages for prof_ready_2
        assert mock_crawl.call_count == 6

        # Check configs passed to mock_crawl
        calls = mock_crawl.call_args_list

        # Calls 0-2: prof_ready_1
        cfg0 = calls[0][0][1]
        cfg1 = calls[1][0][1]
        cfg2 = calls[2][0][1]
        assert cfg0.mode == "discover"
        assert cfg1.mode == "activity"
        assert cfg2.mode == "comments"
        assert cfg0.profile_id == str(prof_ready_1.id)
        assert cfg1.profile_id == str(prof_ready_1.id)
        assert cfg2.profile_id == str(prof_ready_1.id)
        assert cfg0.group_ids == ("grp_r1",)
        assert cfg1.group_ids == ("grp_r1",)
        assert cfg2.group_ids == ("grp_r1",)
        assert cfg0.lower is not None
        assert (datetime.now(UTC) - cfg0.lower).total_seconds() < 86500

        # Calls 3-5: prof_ready_2
        cfg3 = calls[3][0][1]
        cfg4 = calls[4][0][1]
        cfg5 = calls[5][0][1]
        assert cfg3.mode == "discover"
        assert cfg4.mode == "activity"
        assert cfg5.mode == "comments"
        assert cfg3.profile_id == str(prof_ready_2.id)
        assert cfg4.profile_id == str(prof_ready_2.id)
        assert cfg5.profile_id == str(prof_ready_2.id)
        assert cfg3.group_ids == ("grp_r2",)


def test_interactive_wizard_backfill_sequence_with_date_boundaries(tmp_path) -> None:
    """Test parameterized backfill running discover -> activity -> comments sequence."""
    import asyncio
    from datetime import UTC, datetime
    from uuid import uuid4

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    prof = asyncio.run(local_repo.create_profile("bf_test_user", "profiles/bf_user"))

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 12, "comments": 24},
        attachment_counts={"images": 0},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "4. Backfill (Cào lịch sử theo khoảng thời gian)",
        f"1. bf_test_user [UNKNOWN] (ID: {str(prof.id)[:8]}...)",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            "2026-10-01",  # From date
            "2026-10-25",  # Until date
            "bf_target_1",  # Group ID
            "75",  # Max posts
        ]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0

        # Should execute 3-stage backfill sequence: discover -> activity -> comments
        assert mock_crawl.call_count == 3
        calls = mock_crawl.call_args_list

        cfg_disc = calls[0][0][1]
        assert cfg_disc.mode == "discover"
        assert cfg_disc.lower == datetime(2026, 10, 1, tzinfo=UTC)
        assert cfg_disc.upper == datetime(2026, 10, 25, tzinfo=UTC)
        assert cfg_disc.group_ids == ("bf_target_1",)
        assert cfg_disc.profile_id == str(prof.id)

        cfg_act = calls[1][0][1]
        assert cfg_act.mode == "activity"
        assert cfg_act.lower == datetime(2026, 10, 1, tzinfo=UTC)
        assert cfg_act.upper == datetime(2026, 10, 25, tzinfo=UTC)
        assert cfg_act.group_ids == ("bf_target_1",)

        cfg_comm = calls[2][0][1]
        assert cfg_comm.mode == "comments"
        assert cfg_comm.lower == datetime(2026, 10, 1, tzinfo=UTC)
        assert cfg_comm.upper == datetime(2026, 10, 25, tzinfo=UTC)
        assert cfg_comm.group_ids == ("bf_target_1",)


def test_interactive_wizard_profile_dropdown_search_single_crawl(tmp_path) -> None:
    """Test selecting profile from searchable dropdown for single crawl operation."""
    import asyncio
    from uuid import uuid4

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    asyncio.run(local_repo.create_profile("alice_crawler", "profiles/alice"))
    prof_b = asyncio.run(local_repo.create_profile("bob_crawler", "profiles/bob"))

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 3, "comments": 7},
        attachment_counts={"images": 0},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "1. Crawl Operations",
        "1. Discover (Cào bài viết mới)",
        f"2. bob_crawler [UNKNOWN] (ID: {str(prof_b.id)[:8]}...)",
        "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch(
            "fbcli.cli.shell.wizard._execute_wizard_crawl",
            return_value=mock_summary,
        ) as mock_crawl,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            "target_search_1",
            "30",
        ]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_crawl.called
        config = mock_crawl.call_args[0][1]
        assert config.profile_id == str(prof_b.id)
        assert config.group_ids == ("target_search_1",)


def test_interactive_wizard_history_menu_run_show_and_resume(tmp_path) -> None:
    """Test run show and run resume from history menu in interactive wizard."""
    from unittest.mock import AsyncMock, MagicMock
    from uuid import uuid4

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.runs import RunSummary

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_repo = LocalRepository(open_local(paths))

    target_run_id = uuid4()
    import asyncio

    asyncio.run(
        local_repo.create_local_run(
            remote_run_id=target_run_id,
            process_identity={"pid": 1234},
            database_id=uuid4(),
            status="PARTIAL",
        )
    )

    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_summary = RunSummary(
        run_id=target_run_id,
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 10, "comments": 20},
        attachment_counts={},
        stop_reasons=(),
        exit_code=0,
    )

    answers = [
        "4. Run History & Error Logs",
        "4. Xem chi tiết phiên chạy (run show)",
        "5. Khôi phục phiên chạy bị gián đoạn (run resume)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch("fbcli.cli.shell.wizard.build_runtime") as mock_runtime_ctx,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            str(target_run_id),  # for run show
            str(target_run_id),  # for run resume
        ]

        mock_svc = MagicMock()
        mock_svc.show = AsyncMock(return_value=mock_summary)
        mock_svc.resume = AsyncMock(return_value=mock_summary)

        mock_rt = MagicMock()
        mock_rt.get_run_service.return_value = mock_svc
        mock_runtime_ctx.return_value.__aenter__.return_value = mock_rt

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert mock_svc.show.called
        assert mock_svc.resume.called


def test_interactive_wizard_system_menu_file_status_and_prune(tmp_path) -> None:
    """Test file status and file prune leaf screens in system menu."""
    paths = Paths.create(tmp_path)
    staging_file = paths.staging / "temp_file.part"
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_text("partial attachment content")

    app_ctx = AppContext(
        settings=Settings(database_url=None),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    answers = [
        "5. System & Doctor",
        "4. Trạng thái file đính kèm & staging (file status)",
        "5. Dọn dẹp file staging hoàn tất / mồ côi (file prune)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
    ):
        mock_select.return_value.ask.side_effect = answers

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert not staging_file.exists()


def test_interactive_wizard_crawl_settings_menu(tmp_path) -> None:
    """Test viewing and modifying default crawl settings in wizard."""
    from fbcli.cli.shell.wizard import _crawl_settings

    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=None),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    answers = [
        "1. Crawl Operations",
        "8. Crawl Settings (Cấu hình tham số crawl mặc định)",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.side_effect = [
            "3",  # days
            "100",  # max posts
            "200",  # max comments
            "40",  # max scrolls
        ]

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        assert _crawl_settings.default_days == 3
        assert _crawl_settings.default_max_posts == 100
        assert _crawl_settings.default_max_comments == 200
        assert _crawl_settings.default_max_scrolls == 40
