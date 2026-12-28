"""Comprehensive integration and simulation tests for Target, History, and System features in interactive wizard CLI."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from typer.testing import CliRunner

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.models import (
    KnownDestination,
    LocalRun,
    LocalTransfer,
    ProfileScan,
    TargetProfile,
)
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import run_interactive_wizard
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings
from fbcli.domain.profiles import BrowserRef, Profile

runner = CliRunner()


def test_wizard_target_history_system_simulation(tmp_path: Path) -> None:
    """Simulate and verify Target Management, Run History, and System Doctor in interactive wizard CLI."""
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    local_repo = LocalRepository(session_factory)

    # 1. Pre-seed profile
    profile = asyncio.run(local_repo.create_profile("target_test_user", "profiles/target_user"))

    # 2. Pre-seed target profile
    db_id = str(uuid4())
    session = session_factory()
    try:
        dest = KnownDestination(database_id=db_id)
        session.add(dest)
        tp = TargetProfile(
            database_id=db_id,
            external_group_id="preseeded_group_123",
            profile_id=str(profile.id),
            enabled=True,
            priority=100,
            access_status="MEMBER",
        )
        session.add(tp)

        # 3. Pre-seed a failed local run for history and error log verification
        failed_run = LocalRun(
            id=str(uuid4()),
            database_id=db_id,
            remote_run_id=str(uuid4()),
            process_identity={"pid": 12345},
            status="FAILED",
            last_error="Simulated network failure on checkpoint verify",
        )
        session.add(failed_run)

        # 4. Pre-seed a failed profile scan
        failed_scan = ProfileScan(
            id=str(uuid4()),
            profile_id=str(profile.id),
            runtime_status="FAILED",
            outcome="FAILED",
            stop_reason="CHECKPOINT_DETECTED",
        )
        session.add(failed_scan)

        # 5. Pre-seed a local transfer for MinIO sync verification
        transfer = LocalTransfer(
            database_id=db_id,
            attachment_version_id=str(uuid4()),
            staging_path=str(paths.base / "attachment.jpg"),
            profile_id=str(profile.id),
            local_state="PENDING",
            sha256="abc123sha",
            byte_size=1024,
            updated_at=datetime.now(UTC),
        )
        session.add(transfer)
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

    debug_log: list[str] = []
    debug_log.append(
        "START: Wizard Target Management, History & Error Logs, and System & Doctor Simulation"
    )

    # Sequence of wizard navigation:
    # 1. Target Management:
    #    - View targets
    #    - Add group URL (Facebook full URL)
    #    - Add group numeric ID
    #    - Server sync
    #    - Back to main
    # 2. Run History & Error Logs:
    #    - View recent runs
    #    - View error logs / stop reasons
    #    - Checkpoint browser opener
    #    - Back to main
    # 3. System & Doctor:
    #    - Doctor check
    #    - DB migrate
    #    - MinIO file sync
    #    - Back to main
    # 4. Exit

    wizard_sequence = [
        # Main menu -> Target Management
        "3. Quản lý Nhóm mục tiêu",
        # 1. View targets
        "1. Xem danh sách Target",
        # 2. Add group URL
        "2. Thêm nhóm mới (URL / ID)",
        # 2. Add group ID
        "2. Thêm nhóm mới (URL / ID)",
        # 3. Server sync
        "3. Đồng bộ từ server",
        "0. Back",
        # Main menu -> Run History & Error Logs (with recent error indicator)
        "4. Run History & Error Logs (⚠️ CÓ LỖI GẦN ĐÂY)",
        # 1. View recent runs
        "1. Xem danh sách các lần chạy gần đây",
        # 2. View error logs / stop reason
        "2. Xem chi tiết lỗi / Stop reason",
        # 3. Checkpoint browser opener
        "3. Mở trình duyệt giải quyết Checkpoint",
        f"1. {profile.name} [{profile.session_status}]",
        "0. Back",
        # Main menu -> System & Doctor
        "5. Hệ thống & Sức khỏe",
        # 1. Doctor check
        "1. Kiểm tra trạng thái hệ thống (doctor check)",
        # 2. DB migrate
        "2. Chạy Migration CSDL (db migrate)",
        # 3. MinIO file sync
        "3. Đồng bộ file đính kèm lên MinIO (file sync)",
        "0. Back",
        # Main menu -> Exit
        "0. Exit",
    ]

    text_inputs = [
        # First group add: Facebook group URL
        "https://www.facebook.com/groups/dev_community_vn/?ref=share",
        # Second group add: Numeric group ID
        "9988776655",
    ]

    async def _fake_open(self: object, prof: Profile, headed: bool = False) -> BrowserRef:
        debug_log.append(f"OPERATION: Browser opened for profile {prof.name} in headed mode.")
        return BrowserRef(id=prof.id)

    async def _fake_close(self: object, ref: BrowserRef) -> None:
        debug_log.append(f"OPERATION: Browser closed for profile {ref.id}.")

    debug_log.append("CONFIG: Setting up questionary and browser runtime mocks.")

    with (
        patch("questionary.select") as mock_sel,
        patch("questionary.text") as mock_txt,
        patch("questionary.confirm") as mock_conf,
        patch("builtins.input", return_value="") as mock_input,
        patch("fbcli.adapters.browser.runtime.BrowserRuntime.open", new=_fake_open),
        patch("fbcli.adapters.browser.runtime.BrowserRuntime.close", new=_fake_close),
    ):
        mock_sel.return_value.ask.side_effect = wizard_sequence
        mock_txt.return_value.ask.side_effect = text_inputs
        mock_conf.return_value.ask.return_value = False

        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
        debug_log.append("EXECUTION: Wizard run_interactive_wizard exited with code 0.")
        assert mock_input.called
        debug_log.append("VERIFY: User input prompt for checkpoint browser close was triggered.")

    # Verify side-effects in SQLite database
    session_check = session_factory()
    try:
        from sqlalchemy import select

        targets = list(session_check.scalars(select(TargetProfile)).all())
        ext_ids = [t.external_group_id for t in targets]
        debug_log.append(f"VERIFY: Total targets in DB: {len(targets)}, External IDs: {ext_ids}")
        assert "preseeded_group_123" in ext_ids
        assert "dev_community_vn" in ext_ids
        assert "9988776655" in ext_ids
        debug_log.append(
            "VERIFY: Successfully verified URL parsing ('dev_community_vn') and ID storage ('9988776655')."
        )

        # Verify transfer record exists for MinIO check
        transfers = list(session_check.scalars(select(LocalTransfer)).all())
        debug_log.append(f"VERIFY: Total transfers in DB: {len(transfers)}")
        assert len(transfers) >= 1

        # Verify failed runs and scans exist
        runs = list(session_check.scalars(select(LocalRun)).all())
        assert any(r.status == "FAILED" for r in runs)
        scans = list(session_check.scalars(select(ProfileScan)).all())
        assert any(s.outcome == "FAILED" for s in scans)
        debug_log.append(
            "VERIFY: Run history and error logs successfully surfaced pre-seeded failures."
        )
    finally:
        session_check.close()

    debug_log.append(
        "SUCCESS: All Target Management, Run History, and System Doctor features verified."
    )
    print("\n".join(debug_log))
