"""The `fbcrawler-app` command and the web build, without a browser or a server."""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any

import portalocker
import pytest

from fbcrawler.api import cli, web_build
from fbcrawler.api.web_build import WebBuildError, ensure_web_built
from fbcrawler.core.adapters.database.engine import open_database
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.groups import GroupInfo

# -- the command ----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_web_build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli, "ensure_web_built", lambda repo: tmp_path)


def test_second_app_exits_with_one_and_says_it_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    paths = Paths.create(data)
    first = cli.AppLock(paths)
    first.acquire()
    try:
        code = cli.main(["--data", str(data), "--no-browser"])
    finally:
        first.release()
    captured = capsys.readouterr()
    assert code == 1
    assert "App đang chạy" in captured.out + captured.err


def test_second_app_leaves_the_runs_of_the_first_alone(tmp_path: Path) -> None:
    data = tmp_path / "data"
    paths = Paths.create(data)
    data.mkdir()
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")
    session_id = __import__("uuid").uuid4()

    async def prepare() -> Any:
        targets = TargetRepository(database)
        await targets.add(
            [GroupInfo("123", "Nhóm", "https://www.facebook.com/groups/123/")], session_id
        )
        (target,) = await targets.list()
        return await RunRepository(database).start(target.id, session_id, {}, session_name="s")

    run_id = asyncio.run(prepare())
    first = cli.AppLock(paths)
    first.acquire()
    try:
        assert cli.main(["--data", str(data), "--no-browser"]) == 1
    finally:
        first.release()
    view = asyncio.run(RunRepository(database).get(run_id))
    assert view is not None
    assert view.finished_at is None


def test_data_folder_inside_the_repo_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    inside = cli.repo_root() / "data-must-not-exist"
    assert cli.main(["--data", str(inside), "--no-browser"]) == 1
    assert not inside.exists()
    assert "trong thư mục mã nguồn" in capsys.readouterr().err


def test_damaged_settings_print_the_file_and_the_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text("{not json", encoding="utf-8")
    assert cli.main(["--data", str(data), "--no-browser"]) == 1
    err = capsys.readouterr().err
    assert str(data / "settings.json") in err
    assert "Traceback" not in err


def test_other_schema_version_prints_the_file_and_the_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import sqlite3

    data = tmp_path / "data"
    data.mkdir()
    old = sqlite3.connect(data / "fbcrawler.db")
    old.execute("CREATE TABLE t (x)")
    old.execute("PRAGMA user_version = 99")
    old.commit()
    old.close()
    assert cli.main(["--data", str(data), "--no-browser"]) == 1
    err = capsys.readouterr().err
    assert str(data / "fbcrawler.db") in err
    assert "cài bản app mới hơn" in err
    assert "Traceback" not in err


def test_lock_is_released_after_a_failed_start(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text("{not json", encoding="utf-8")
    cli.main(["--data", str(data), "--no-browser"])
    lock = cli.AppLock(Paths.create(data))
    lock.acquire()
    lock.release()


def test_default_data_folder_is_outside_the_repo() -> None:
    assert not cli.default_data_dir().is_relative_to(cli.repo_root())


# -- the web build --------------------------------------------------------------------------


class Npm:
    """Records the npm commands instead of running them."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.commands: list[list[str]] = []
        self.web = repo / "web"

    def run(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.commands.append([Path(command[0]).name, *command[1:]])
        assert kwargs["cwd"] == self.web
        lock = self.web / ".build.lock"
        with pytest.raises(portalocker.AlreadyLocked):  # the build holds the file lock
            portalocker.Lock(
                lock, flags=portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING
            ).acquire()
        if command[1:] == ["ci"]:
            (self.web / "node_modules").mkdir(exist_ok=True)
        else:
            (self.web / "dist").mkdir(exist_ok=True)
            (self.web / "dist" / "index.html").write_text("x", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Npm:
    web = tmp_path / "repo" / "web"
    (web / "src").mkdir(parents=True)
    (web / "package.json").write_text("{}", encoding="utf-8")
    (web / "package-lock.json").write_text("{}", encoding="utf-8")
    (web / "index.html").write_text("x", encoding="utf-8")
    (web / "src" / "main.tsx").write_text("x", encoding="utf-8")
    npm = Npm(tmp_path / "repo")
    monkeypatch.setattr(web_build.shutil, "which", lambda name: "/usr/bin/npm.cmd")
    monkeypatch.setattr(web_build.subprocess, "run", npm.run)
    return npm


def age(path: Path, seconds: int) -> None:
    """Move the modification time of a file or folder into the past."""
    stamp = path.stat().st_mtime - seconds
    os.utime(path, (stamp, stamp))


def make_fresh(npm: Npm) -> None:
    (npm.web / "node_modules").mkdir()
    (npm.web / "dist").mkdir()
    (npm.web / "dist" / "index.html").write_text("x", encoding="utf-8")
    for source in (npm.web / "package.json", npm.web / "package-lock.json", npm.web / "index.html",
                   npm.web / "src" / "main.tsx"):  # fmt: skip
        age(source, 100)
    age(npm.web / "src", 100)


def test_fresh_install_installs_then_builds(repo: Npm) -> None:
    dist = ensure_web_built(repo.repo)
    assert dist == repo.web / "dist"
    assert repo.commands == [["npm.cmd", "ci"], ["npm.cmd", "run", "build"]]


def test_nothing_runs_when_everything_is_new(repo: Npm) -> None:
    make_fresh(repo)
    assert ensure_web_built(repo.repo) == repo.web / "dist"
    assert repo.commands == []


def test_newer_lock_file_installs_again_and_builds(repo: Npm) -> None:
    make_fresh(repo)
    age(repo.web / "node_modules", 200)
    ensure_web_built(repo.repo)
    assert repo.commands == [["npm.cmd", "ci"], ["npm.cmd", "run", "build"]]


def test_missing_dist_builds_without_installing(repo: Npm) -> None:
    make_fresh(repo)
    (repo.web / "dist" / "index.html").unlink()
    ensure_web_built(repo.repo)
    assert repo.commands == [["npm.cmd", "run", "build"]]


def test_source_newer_than_dist_builds(repo: Npm) -> None:
    make_fresh(repo)
    age(repo.web / "dist" / "index.html", 500)
    ensure_web_built(repo.repo)
    assert repo.commands == [["npm.cmd", "run", "build"]]


def test_no_npm_is_told_clearly(repo: Npm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_build.shutil, "which", lambda name: None)
    with pytest.raises(WebBuildError, match="Node.js"):
        ensure_web_built(repo.repo)


def test_no_npm_is_fine_when_nothing_has_to_run(
    repo: Npm, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_fresh(repo)
    monkeypatch.setattr(web_build.shutil, "which", lambda name: None)
    assert ensure_web_built(repo.repo) == repo.web / "dist"


def test_failed_npm_is_reported(repo: Npm, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(web_build.subprocess, "run", failing)
    with pytest.raises(WebBuildError, match="npm"):
        ensure_web_built(repo.repo)


# -- the token stays out of every log --------------------------------------------------------


def test_serving_turns_the_access_log_off_and_listens_on_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.api.services import build_services

    seen: dict[str, Any] = {}

    class FakeConfig:
        def __init__(self, app: object, **kwargs: Any) -> None:
            seen["config"] = kwargs

    class FakeServer:
        started = True

        def __init__(self, config: FakeConfig) -> None:
            pass

        async def serve(self, sockets: list[Any]) -> None:
            seen["host"] = sockets[0].getsockname()[0]
            sockets[0].close()

    monkeypatch.setattr(cli.uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(cli.uvicorn, "Server", FakeServer)
    services = build_services(Paths.create(tmp_path / "data"))
    code = asyncio.run(cli._serve(services, "tok", tmp_path, 0, False))
    assert code == 0
    assert seen["config"]["access_log"] is False
    assert seen["host"] == "127.0.0.1"


def test_the_app_starts_the_real_worker_process(tmp_path: Path) -> None:
    from fbcrawler.api.services import build_services
    from fbcrawler.core.adapters.worker_process import ProcessStarter

    services = build_services(Paths.create(tmp_path / "data"))
    try:
        assert isinstance(services.starter, ProcessStarter)
    finally:
        asyncio.run(services.close())


def test_failed_startup_says_where_the_log_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from fbcrawler.api.services import build_services

    class FakeConfig:
        def __init__(self, app: object, **kwargs: Any) -> None:
            pass

    class FakeServer:
        started = False

        def __init__(self, config: FakeConfig) -> None:
            pass

        async def serve(self, sockets: list[Any]) -> None:
            sockets[0].close()
            raise RuntimeError("startup failed")

    monkeypatch.setattr(cli.uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(cli.uvicorn, "Server", FakeServer)
    services = build_services(Paths.create(tmp_path / "data"))
    assert asyncio.run(cli._serve(services, "tok", tmp_path, 0, False)) == 1
    err = capsys.readouterr().err
    assert str(services.paths.logs / "app.log") in err
    assert "Traceback" not in err


def test_token_in_an_access_line_never_reaches_the_log_file(tmp_path: Path) -> None:
    import logging

    from fbcrawler.core.config.logs import start_logging, stop_logging

    token = "T0kenValue-abcdef0123456789"
    paths = Paths.create(tmp_path / "data")
    handler = start_logging(paths.logs, 90)
    try:
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d', "127.0.0.1:5", "GET", f"/open?token={token}", "1.1", 303
        )
        logging.getLogger("uvicorn.error").error("bad request /open?token=%s", token)
        logging.getLogger("fbcrawler.api.x").warning("url http://127.0.0.1:1/open?token=%s", token)
    finally:
        stop_logging(handler)
    text = (paths.logs / "app.log").read_text(encoding="utf-8")
    assert "/open?token=" in text  # the lines were written
    assert token not in text


def test_missing_lock_file_is_a_clear_error(repo: Npm) -> None:
    (repo.web / "package-lock.json").unlink()
    with pytest.raises(WebBuildError, match="package-lock.json"):
        ensure_web_built(repo.repo)


def test_npm_that_cannot_start_is_a_clear_error(
    repo: Npm, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise PermissionError("secret path")

    monkeypatch.setattr(web_build.subprocess, "run", broken)
    with pytest.raises(WebBuildError, match="PermissionError") as raised:
        ensure_web_built(repo.repo)
    assert "secret path" not in str(raised.value)


def test_build_that_waits_too_long_for_the_lock_is_a_clear_error(
    repo: Npm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_build, "LOCK_WAIT_SECONDS", 0.1)
    with portalocker.Lock(repo.web / ".build.lock"), pytest.raises(WebBuildError, match="đợi"):
        ensure_web_built(repo.repo)


# -- upgrade and move only while no worker runs ----------------------------------------------

V2_SCHEMA = Path(__file__).parents[1] / "fixtures" / "database" / "schema_v2.sql"

HOLD_UNTIL_ASKED = """
import sys, time
from pathlib import Path
from fbcrawler.core.adapters.worker_process import LEAVE_FILE, WorkerLock
from fbcrawler.core.config.paths import Paths

base = Path(sys.argv[1])
lock = WorkerLock(Paths.create(base))
assert lock.acquire()
print("locked", flush=True)
if sys.argv[2] == "leave":
    while not (base / LEAVE_FILE).exists():
        time.sleep(0.05)
    lock.release()
    print("left", flush=True)
time.sleep(60)
"""


def old_file(data: Path) -> Path:
    import sqlite3

    data.mkdir(parents=True, exist_ok=True)
    file = data / "fbcrawler.db"
    raw = sqlite3.connect(file)
    raw.executescript(V2_SCHEMA.read_text(encoding="utf-8"))
    raw.execute("PRAGMA user_version = 2")
    raw.commit()
    raw.close()
    return file


def version(file: Path) -> int:
    import sqlite3

    raw = sqlite3.connect(file)
    try:
        return int(raw.execute("PRAGMA user_version").fetchone()[0])
    finally:
        raw.close()


def hold(data: Path, mode: str) -> subprocess.Popen[str]:
    import sys

    child = subprocess.Popen(
        [sys.executable, "-c", HOLD_UNTIL_ASKED, str(data), mode],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert child.stdout is not None
    assert child.stdout.readline().strip() == "locked"
    return child


def test_upgrade_waits_for_the_worker_to_leave(tmp_path: Path) -> None:
    data = tmp_path / "data"
    file = old_file(data)
    child = hold(data, "leave")
    try:
        services, _ = cli.open_app(Paths.create(data), None, tmp_path)
        asyncio.run(services.close())
    finally:
        child.kill()
        child.communicate()
    assert version(file) == 3
    assert not (data / "worker.leave").exists()


def test_upgrade_does_not_happen_while_the_worker_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.core.adapters import worker_process

    data = tmp_path / "data"
    file = old_file(data)
    before = file.read_bytes()
    child = hold(data, "stay")
    original = worker_process.without_worker
    monkeypatch.setattr(cli, "without_worker", lambda paths: original(paths, wait=0.3))
    try:
        with pytest.raises(cli.StartError, match="Chạy ngầm chưa dừng được"):
            cli.open_app(Paths.create(data), None, tmp_path)
    finally:
        child.kill()
        child.communicate()
    assert file.read_bytes() == before
    assert not (data / "worker.leave").exists()


def test_planned_move_waits_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from fbcrawler.core.adapters import worker_process
    from fbcrawler.core.config.settings import SettingsStore

    data = tmp_path / "data"
    paths = Paths.create(data)
    data.mkdir(exist_ok=True)
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")
    database.kw["bind"].dispose()
    store = SettingsStore(paths)
    target = tmp_path / "elsewhere" / "fbcrawler.db"
    store.save(replace(store.load(), next_database=str(target)))
    child = hold(data, "stay")
    original = worker_process.without_worker
    monkeypatch.setattr(cli, "without_worker", lambda p: original(p, wait=0.3))
    try:
        with pytest.raises(cli.StartError, match="Chạy ngầm chưa dừng được"):
            cli.open_app(paths, None, tmp_path)
    finally:
        child.kill()
        child.communicate()
    assert not target.exists()
    assert store.load().next_database == str(target)


def test_a_current_file_does_not_disturb_the_worker(tmp_path: Path) -> None:
    data = tmp_path / "data"
    paths = Paths.create(data)
    data.mkdir(exist_ok=True)
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")
    database.kw["bind"].dispose()
    child = hold(data, "stay")
    try:
        services, _ = cli.open_app(paths, None, tmp_path)
        asyncio.run(services.close())
        assert child.poll() is None
        assert not (data / "worker.leave").exists()
    finally:
        child.kill()
        child.communicate()
