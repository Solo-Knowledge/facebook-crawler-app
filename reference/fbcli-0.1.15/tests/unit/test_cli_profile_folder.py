from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from fbcli.cli.app import create_app
from fbcli.cli.context import AppContext
from fbcli.domain.errors import CommandError


def test_cli_create_cookie_dir_mutual_exclusive(tmp_path: Path) -> None:
    app = create_app()
    runner = CliRunner()
    f = tmp_path / "cookie.txt"
    f.write_text("cookie")
    result = runner.invoke(
        app, ["profile", "create", "--cookies", str(f), "--cookie-dir", str(tmp_path)]
    )
    assert result.exit_code != 0
    assert isinstance(result.exception, CommandError)
    assert result.exception.code == "MUTUAL_EXCLUSIVE_OPTIONS"
    assert "Cannot specify both" in result.exception.message


def test_cli_create_cookie_dir_batch_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from fbcli.domain.profiles import Profile, ProfileCreationResult

    app = create_app()
    runner = CliRunner()

    f1 = tmp_path / "acc1.txt"
    f2 = tmp_path / "acc2.txt"
    f1.write_text("cookie1")
    f2.write_text("cookie2")

    mock_svc = AsyncMock()
    mock_svc.create.return_value = [
        ProfileCreationResult(
            profile=Profile(
                id=uuid4(),
                name="acc1",
                account_id="111",
                relative_path="profiles/1",
                session_status="VALID",
            ),
            source_name="acc1.txt",
        ),
        ProfileCreationResult(
            profile=None,
            source_name="acc2.txt",
            error_code="PARSE_ERROR: corrupt",
        ),
    ]

    import fbcli.cli.commands.profile as profile_mod

    monkeypatch.setattr(profile_mod, "_get_service", lambda ctx: mock_svc)

    result = runner.invoke(app, ["profile", "create", "--cookie-dir", str(tmp_path)])
    assert result.exit_code == 0
    assert "Profile Creation Batch Summary" in result.output
    assert "acc1.txt" in result.output
    assert "acc2.txt" in result.output
    assert "SUCCESS" in result.output
    assert "FAILED" in result.output


def test_wizard_folder_cookie_import_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, patch
    from uuid import uuid4

    from fbcli.cli.shell.wizard import run_interactive_wizard
    from fbcli.config.paths import Paths
    from fbcli.config.settings import Settings
    from fbcli.domain.profiles import (
        CandidateImportStatus,
        CookieCandidate,
        Profile,
        ProfileCreationResult,
    )

    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(database_url=f"sqlite:///{paths.base}/test.sqlite"),
        paths=paths,
        json_mode=False,
        env_file=None,
    )

    mock_svc = AsyncMock()
    mock_svc.create.return_value = [
        ProfileCreationResult(
            profile=Profile(
                id=uuid4(),
                name="wizard_acc",
                account_id="999",
                relative_path="profiles/w",
                session_status="VALID",
            ),
            source_name="wizard_acc.txt",
        )
    ]

    sub = tmp_path / "cookies_dir"
    sub.mkdir()
    cookie_file = sub / "wizard_acc.txt"
    cookie_file.write_text("cookie")

    mock_svc = AsyncMock()
    mock_svc.scan_candidates.return_value = [
        CookieCandidate(
            file_path=cookie_file,
            source_name="wizard_acc.txt",
            suggested_name="wizard_acc",
            account_id="999",
            status=CandidateImportStatus.READY,
        )
    ]
    mock_svc.create.return_value = [
        ProfileCreationResult(
            profile=Profile(
                id=uuid4(),
                name="wizard_acc",
                account_id="999",
                relative_path="profiles/w",
                session_status="VALID",
            ),
            source_name="wizard_acc.txt",
        )
    ]

    answers = [
        "2. Quản lý Tài khoản & Profile",
        "4. Tạo nhiều Profile từ thư mục chứa file cookie",
        "0. Back",
        "0. Exit",
    ]

    with (
        patch("questionary.select") as mock_select,
        patch("questionary.text") as mock_text,
        patch("questionary.checkbox") as mock_checkbox,
    ):
        mock_select.return_value.ask.side_effect = answers
        mock_text.return_value.ask.return_value = str(sub)
        mock_checkbox.return_value.ask.return_value = [cookie_file]

        with patch("fbcli.cli.shell.wizard._create_profile_service", return_value=mock_svc):
            exit_code = run_interactive_wizard(app_ctx)
            assert exit_code == 0
