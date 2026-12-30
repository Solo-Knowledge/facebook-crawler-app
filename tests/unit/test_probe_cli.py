"""The probe command line, without a browser."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fbcrawler.core.adapters import disk
from fbcrawler.probe import cli
from fbcrawler.probe.report import GroupResult, ProbeRun, append_run
from fbcrawler.probe.runner import ProbeConfig, group_url

GROUP = "https://www.facebook.com/groups/123/"
GOOD = ProbeRun(
    started_at="2026-12-28T01:00:00+00:00",
    session_status="READY",
    windows_session_id=None,
    boot_id="",
    groups=(GroupResult("123", "COMPLETE", "EXHAUSTED", 1, 1, 1, ("COMPLETE",), 1, 0.1),),
)


def runs_in(folder: Path) -> list[dict[str, Any]]:
    text = (folder / "probe-runs.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


@pytest.fixture
def crawled(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path, ProbeConfig]]:
    """Replace the crawl by one that only records what it was asked to do."""
    calls: list[tuple[Path, ProbeConfig]] = []

    async def run_probe(paths: Any, config: ProbeConfig, **_: Any) -> ProbeRun:
        calls.append((paths.base, config))
        return GOOD

    monkeypatch.setattr(cli, "run_probe", run_probe)
    return calls


@pytest.fixture
def windows_exe(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Pretend to be the packaged program on Windows and record the schtasks calls."""
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        # The console is inherited, so that Windows asks for the password itself.
        assert set(kwargs) <= {"check"}
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\probe\fbcrawler-probe.exe")
    monkeypatch.setenv("USERDOMAIN", "MAY")
    monkeypatch.setenv("USERNAME", "crawl")
    return calls


@pytest.mark.parametrize(
    "url",
    [
        GROUP,
        "https://www.facebook.com/groups/123",
        "facebook.com/groups/123",
        "http://m.facebook.com/groups/123/posts/9/?x=1",
        "  https://web.facebook.com/groups/123/#a ",
    ],
)
def test_group_urls_are_normalised(url: str) -> None:
    assert group_url(url) == GROUP


@pytest.mark.parametrize(
    "url",
    [
        "",
        "123",
        "https://www.facebook.com/",
        "https://www.facebook.com/groups/",
        "https://www.facebook.com/groups/feed/",
        "https://www.facebook.com/someone",
        "https://facebook.com.evil.example/groups/123",
        "https://user@evil.example/groups/123",
        "ftp://www.facebook.com/groups/123",
        "https://www.facebook.com/groups/../x",
        "https://www.facebook.com:abc/groups/123",
    ],
)
def test_other_urls_are_rejected(url: str) -> None:
    with pytest.raises(ValueError):
        group_url(url)


def test_run_uses_the_given_groups(
    tmp_path: Path, crawled: list[tuple[Path, ProbeConfig]]
) -> None:
    argv = [
        "run",
        "--data",
        str(tmp_path),
        "--group",
        GROUP,
        "--group",
        "m.facebook.com/groups/123",
    ]
    assert cli.main(argv) == 0
    assert crawled == [(tmp_path, ProbeConfig((GROUP,)))]
    assert runs_in(tmp_path)[0]["session_status"] == "READY"


def test_run_that_is_not_good_exits_3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_probe(paths: Any, config: ProbeConfig, **_: Any) -> ProbeRun:
        return ProbeRun(GOOD.started_at, "LOGIN_REQUIRED", None, "", ())

    monkeypatch.setattr(cli, "run_probe", run_probe)
    assert cli.main(["run", "--data", str(tmp_path), "--group", GROUP]) == 3
    assert len(runs_in(tmp_path)) == 1


def test_run_with_config_uses_its_folder(
    tmp_path: Path, crawled: list[tuple[Path, ProbeConfig]]
) -> None:
    config = tmp_path / "Dữ liệu" / "probe.json"
    config.parent.mkdir()
    config.write_text(
        json.dumps({"group_urls": [GROUP], "max_posts": 4, "comment_posts": 0}), encoding="utf-8"
    )
    assert cli.main(["run", "--config", str(config)]) == 0
    assert crawled == [(config.parent, ProbeConfig((GROUP,), 4, 0))]
    assert len(runs_in(config.parent)) == 1


def test_run_without_groups_or_saved_config(
    tmp_path: Path, crawled: list[tuple[Path, ProbeConfig]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["run", "--data", str(tmp_path)]) == 1
    assert "--group" in capsys.readouterr().err
    assert not crawled
    assert not (tmp_path / "probe-runs.jsonl").exists()


@pytest.mark.parametrize("content", [None, "{", "[]", '{"group_urls": "x"}', '{"group_urls": []}'])
def test_a_broken_config_of_the_task_is_recorded(
    tmp_path: Path, content: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "probe.json"
    if content is not None:
        config.write_text(content, encoding="utf-8")
    assert cli.main(["run", "--config", str(config)]) == 1
    assert runs_in(tmp_path)[0]["session_status"] == "CONFIG_ERROR"
    assert "Traceback" not in capsys.readouterr().err


def test_unexpected_error_is_one_redacted_line_and_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def run_probe(paths: Any, config: ProbeConfig, **_: Any) -> ProbeRun:
        raise RuntimeError("broke with xs=BIMAT here")

    monkeypatch.setattr(cli, "run_probe", run_probe)
    assert cli.main(["run", "--data", str(tmp_path), "--group", GROUP]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "BIMAT" not in err
    (run,) = runs_in(tmp_path)
    assert run["session_status"] == "PROGRAM_ERROR"
    assert "broke with" in run["error"]
    assert "BIMAT" not in run["error"]


def test_summary_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["summary", "--data", str(tmp_path)]) == 0
    assert "Chưa có lượt nào" in capsys.readouterr().out


def test_summary_window_is_in_local_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    started = datetime.fromisoformat(GOOD.started_at).astimezone()
    append_run(tmp_path / "probe-runs.jsonl", GOOD)
    argv = ["summary", "--data", str(tmp_path)]
    before = f"{started - timedelta(minutes=1):%Y-%m-%d %H:%M}"
    at_start = f"{started:%Y-%m-%d %H:%M}"

    assert cli.main([*argv, "--since", at_start]) == 0
    assert "Tổng số lượt: 1" in capsys.readouterr().out
    assert cli.main([*argv, "--since", before, "--until", at_start]) == 0
    assert "Không có lượt nào trong khoảng này." in capsys.readouterr().out


@pytest.mark.parametrize(
    "window",
    [
        ["--since", "hôm qua"],
        ["--until", "2026-12-28"],
        ["--since", "2026-13-01 10:00"],
        ["--since", "2026-12-28 10:00", "--until", "2026-12-28 10:00"],
    ],
)
def test_summary_rejects_a_bad_window(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], window: list[str]
) -> None:
    assert cli.main(["summary", "--data", str(tmp_path), *window]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    (line,) = out.err.splitlines()
    assert line.startswith("Lỗi: ")
    assert "tham số" not in line


def test_default_data_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert cli.default_data_dir() == tmp_path / "FacebookCrawlerProbe"
    monkeypatch.setattr(sys, "platform", "linux")
    assert cli.default_data_dir() == Path.home() / ".local/share/facebook-crawler-probe"


def test_install_rejects_more_than_three_groups(
    tmp_path: Path, windows_exe: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["install-task", "--data", str(tmp_path)]
    for number in range(4):
        argv += ["--group", f"https://www.facebook.com/groups/{number}/"]
    assert cli.main(argv) == 1
    assert "3 nhóm" in capsys.readouterr().err
    assert not windows_exe
    assert not (tmp_path / "probe.json").exists()


def test_install_saves_the_config_and_creates_the_task(
    tmp_path: Path, windows_exe: list[list[str]]
) -> None:
    argv = ["install-task", "--data", str(tmp_path), "--group", GROUP, "--every-minutes", "30"]
    assert cli.main(argv) == 0
    saved = json.loads((tmp_path / "probe.json").read_text(encoding="utf-8"))
    assert saved == {"group_urls": [GROUP], "max_posts": 10, "comment_posts": 2}
    (command,) = windows_exe
    assert command[command.index("/MO") + 1] == "30"
    assert command[command.index("/RU") + 1] == r"MAY\crawl"
    action = command[command.index("/TR") + 1]
    assert action == (rf'"C:\probe\fbcrawler-probe.exe" run --config "{tmp_path / "probe.json"}"')


def test_install_reports_a_schtasks_failure(
    tmp_path: Path, windows_exe: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 5))
    assert cli.main(["install-task", "--data", str(tmp_path), "--group", GROUP]) == 1


def test_install_with_a_long_folder_creates_nothing(
    tmp_path: Path, windows_exe: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / ("d" * 100) / ("e" * 150)
    assert cli.main(["install-task", "--data", str(folder), "--group", GROUP]) == 1
    assert "ngắn hơn" in capsys.readouterr().err
    assert not windows_exe
    assert not folder.parent.exists()


def test_remove_task(windows_exe: list[list[str]]) -> None:
    assert cli.main(["remove-task"]) == 0
    assert windows_exe == [["schtasks", "/Delete", "/TN", "FacebookCrawlerProbe", "/F"]]


@pytest.mark.parametrize("command", [["install-task", "--group", GROUP], ["remove-task"]])
def test_task_commands_need_windows(
    command: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert cli.main([*command, "--data", str(tmp_path)]) == 1
    assert "Windows" in capsys.readouterr().err


def test_install_needs_the_packaged_program(
    tmp_path: Path,
    windows_exe: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "frozen", False)
    assert cli.main(["install-task", "--data", str(tmp_path), "--group", GROUP]) == 1
    assert "fbcrawler-probe.exe" in capsys.readouterr().err
    assert not windows_exe


@pytest.mark.parametrize(
    "command", ["", "login", "run", "install-task", "remove-task", "summary", "selftest"]
)
def test_help_is_vietnamese(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([*command.split(), "--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Cách dùng: ")
    for english in ("usage:", "options:", "show this help", "positional arguments"):
        assert english not in out


def test_bad_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "--nothing"]) == 2
    assert cli.main([]) == 2
    assert "Lỗi: " in capsys.readouterr().err


def test_missing_streams(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert cli.main(["summary", "--data", str(tmp_path)]) == 0
    assert cli.main(["run", "--data", str(tmp_path)]) == 1


def test_stream_that_cannot_be_reconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Cp1252(io.StringIO):
        encoding = "cp1252"

        def write(self, text: str) -> int:
            text.encode(self.encoding)
            return super().write(text)

    stream = Cp1252()
    monkeypatch.setattr(sys, "stdout", stream)
    assert cli.main(["summary", "--data", str(tmp_path)]) == 0
    assert "l??t" in stream.getvalue()


def test_module_prints_on_a_cp1252_console(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "fbcrawler.probe", "summary", "--data", str(tmp_path)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert done.returncode == 0
    assert "Chưa có lượt nào" in done.stdout.decode("utf-8")


@pytest.mark.parametrize("saved", [None, '{"old": true}'])
@pytest.mark.parametrize("failure", [5, KeyboardInterrupt])
def test_a_failed_install_keeps_the_previous_config(
    tmp_path: Path,
    windows_exe: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    saved: str | None,
    failure: Any,
) -> None:
    def run(argv: list[str], **_: Any) -> Any:
        if failure is KeyboardInterrupt:
            raise KeyboardInterrupt
        return subprocess.CompletedProcess(argv, failure)

    monkeypatch.setattr(subprocess, "run", run)
    config = tmp_path / "probe.json"
    if saved:
        config.write_text(saved, encoding="utf-8")
    assert cli.main(["install-task", "--data", str(tmp_path), "--group", GROUP]) == 1
    assert (config.read_text(encoding="utf-8") if config.exists() else None) == saved


@pytest.mark.parametrize("folder", [r"\\may\chia-se\probe", "//may/chia-se", r"Z:\probe"])
def test_install_refuses_a_network_folder(
    folder: str,
    windows_exe: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    roots: list[str] = []

    def drive_type(root: str) -> int:
        roots.append(root)
        return 4  # DRIVE_REMOTE

    monkeypatch.setattr(disk, "_drive_type", drive_type)
    # The made-up folder must not be turned into one below the current folder.
    monkeypatch.setattr(cli, "_data_dir", lambda args: Path(args.data))
    assert cli.main(["install-task", "--data", folder, "--group", GROUP]) == 1
    assert "ổ mạng" in capsys.readouterr().err
    assert not windows_exe
    assert roots == (["Z:\\"] if folder.startswith("Z") else [])


def test_local_drives_are_not_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(disk, "_drive_type", lambda root: 3)  # DRIVE_FIXED
    assert not disk.is_network_path(Path(r"C:\probe"))
