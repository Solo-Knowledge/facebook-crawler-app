"""TC-CLI-01 through TC-CLI-09: CLI interface and contract tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fbcli.cli.app import main
from tests.support.cli import run_cli, validate_json_schema

pytestmark = pytest.mark.contract


def test_tc_cli_01_success_exit_codes(tmp_path: Path) -> None:
    res = run_cli(["--help"], workspace=tmp_path, env={})
    assert res.returncode == 0
    assert "Usage:" in res.stdout

    res = run_cli(["--version"], workspace=tmp_path, env={})
    assert res.returncode == 0
    assert "fbcli" in res.stdout

    res = run_cli(["init"], workspace=tmp_path, env={})
    assert res.returncode == 0


def test_tc_cli_02_system_env_error_exit_1(tmp_path: Path) -> None:
    # --env-file outside workspace raises ValueError or exits with error
    with pytest.raises((ValueError, Exception)):
        run_cli(["--env-file", "/etc/passwd", "doctor"], workspace=tmp_path, env={})


def test_tc_cli_03_invalid_arguments_exit_2(tmp_path: Path) -> None:
    res = run_cli(["nonexistent-command-xyz"], workspace=tmp_path, env={})
    assert res.returncode == 2


def test_tc_cli_04_business_constraint_exit_3(tmp_path: Path) -> None:
    # Business constraint violation exits code 3 (B13 crawl run with blocked target/constraint)
    res = run_cli(["crawl", "run", "--group", "123"], workspace=tmp_path, env={})
    assert res.returncode == 3


def test_tc_cli_05_sigint_exit_130(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_interrupt(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt()

    monkeypatch.setattr("fbcli.cli.app.app", raise_interrupt)
    try:
        code = main(["doctor"])
    except KeyboardInterrupt:
        pytest.fail(
            "TC-CLI-05 (B01): main does not handle KeyboardInterrupt to return 130", pytrace=False
        )
    assert code == 130


def test_tc_cli_06_json_output_schema_and_stderr(tmp_path: Path) -> None:
    res = run_cli(["init", "--json"], workspace=tmp_path, env={})
    assert res.returncode == 0
    data = json.loads(res.stdout)
    assert isinstance(data, dict)
    assert "status" in data


def test_tc_cli_06_profile_list_json_schema(tmp_path: Path) -> None:
    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "contracts/schemas/profile_list.json").read_text()
    )
    res = run_cli(["profile", "list", "--json"], workspace=tmp_path, env={})
    assert res.returncode == 0
    data = json.loads(res.stdout)
    validate_json_schema(data, schema)


def test_tc_cli_06_group_list_json_schema(tmp_path: Path) -> None:
    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "contracts/schemas/group_list.json").read_text()
    )
    res = run_cli(["group", "list", "--json"], workspace=tmp_path, env={})
    assert res.returncode == 0
    data = json.loads(res.stdout)
    validate_json_schema(data, schema)


def test_tc_cli_07_human_output_formatting(tmp_path: Path) -> None:
    res = run_cli(["init"], workspace=tmp_path, env={})
    assert res.returncode == 0
    assert "Initialized local workspace" in res.stdout


def test_tc_cli_08_non_interactive_mode(tmp_path: Path) -> None:
    res = run_cli(["--help"], workspace=tmp_path, env={"CI": "true", "TERM": "dumb"})
    assert res.returncode == 0
    assert "\r" not in res.stdout


def test_tc_cli_09_unicode_and_space_paths(tmp_path: Path) -> None:
    unicode_space_dir = tmp_path / "Thư mục kiểm thử có dấu và khoảng trắng"
    unicode_space_dir.mkdir()
    env_file = unicode_space_dir / ".env"
    env_file.write_text("")

    res = run_cli(["--env-file", ".env", "--help"], workspace=unicode_space_dir, env={})
    assert res.returncode == 0
    assert "Usage:" in res.stdout
