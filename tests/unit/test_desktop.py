"""The desktop app with a fake window: start, close, a second copy and every way to fail."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from fbcrawler.api import cli
from fbcrawler.api.operations import Outcome
from fbcrawler.api.services import Services, build_services
from fbcrawler.core.adapters.database.engine import UpgradeError, open_database
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.results import RunResult
from fbcrawler.desktop import app
from fbcrawler.desktop.app import run
from fbcrawler.desktop.shell import TITLE, own_window
from tests.support.worker import InProcessStarter

CLOSE_QUESTION = "Đang đăng nhập hoặc kiểm tra session. Đóng app sẽ hủy thao tác này. Đóng app?"
IN_BROWSER = "App đang chạy trong trình duyệt. Bấm OK để tắt app."


@dataclass
class FakeShell:
    """Records what the app asks; `during` runs while the window or the browser is open."""

    window: bool = True
    focus: bool = False
    answers: list[bool] = field(default_factory=list)
    during: Callable[[str], None] | None = None
    show_error: Exception | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)
    url: str | None = None

    def message(self, text: str) -> None:
        self.calls.append(("message", text))
        if text == IN_BROWSER and self.during is not None:
            during, self.during = self.during, None
            assert self.url is not None
            during(self.url)

    def confirm(self, text: str) -> bool:
        self.calls.append(("confirm", text))
        assert self.answers, "asked more often than the test expects"
        return self.answers.pop(0)

    def focus_running(self) -> bool:
        self.calls.append(("focus", ""))
        return self.focus

    def has_window_support(self) -> bool:
        return self.window

    def show(self, url: str, may_close: Callable[[], bool]) -> None:
        self.calls.append(("show", url))
        if self.show_error is not None:
            raise self.show_error
        self.url = url
        if self.during is not None:
            self.during(url)
        while not may_close():  # the person tries to close until the app lets them
            self.calls.append(("kept", ""))

    def open_browser(self, url: str) -> None:
        self.calls.append(("browser", url))
        self.url = url

    def messages(self) -> list[str]:
        return [text for kind, text in self.calls if kind == "message"]


class SavingCrawler:
    """Saves one post, then waits; a cancel ends the run as stopped, as the real crawler does."""

    def __init__(self) -> None:
        self.services: Services | None = None
        self.saved = threading.Event()
        self.run_id: UUID | None = None

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        assert self.services is not None
        runs, content = self.services.runs, self.services.content
        target = await self.services.targets.get(target_id)
        assert target is not None and target.session_id is not None
        run_id = await runs.start(target_id, target.session_id, {}, session_name="s")
        self.run_id = run_id
        attempt = await runs.start_step(run_id, "FEED")
        draft = PostDraft("p1", "https://example.invalid/groups/1/posts/p1", content="Bài")
        await content.ingest_post(attempt, target.group_id, draft, Observation("READ"))
        self.saved.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await runs.finish_step(attempt, RunResult.STOPPED, "STOPPED_BY_USER", {})
            await runs.finish(run_id)
            raise
        return run_id


@dataclass
class Started:
    crawler: SavingCrawler
    loop: list[asyncio.AbstractEventLoop] = field(default_factory=list)

    def queue(self, target_id: UUID) -> None:
        """Ask for a group on the server's own loop and wait until its post is saved."""
        services = self.crawler.services
        assert services is not None and self.loop

        async def add() -> int:
            added = await services.work.request([target_id], datetime.now(UTC))
            services.wake_worker()
            return added

        assert asyncio.run_coroutine_threadsafe(add(), self.loop[0]).result(10) == 1
        assert self.crawler.saved.wait(10)

    def login(self) -> None:
        """Start a login that never ends, on the server's own loop."""
        services = self.crawler.services
        assert services is not None and self.loop

        async def forever() -> Outcome:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        async def start() -> None:
            services.operations.start("login", "s", None, forever)

        asyncio.run_coroutine_threadsafe(start(), self.loop[0]).result(10)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Started:
    """No web build, and services with the saving crawler whose loop is known."""
    web = tmp_path / "web"
    web.mkdir()
    monkeypatch.setattr(cli, "ensure_web_built", lambda repo: web)
    state = Started(SavingCrawler())

    def build(paths: Paths) -> Services:
        starter = InProcessStarter(state.crawler)
        services = build_services(paths, starter)
        starter.attach(services)
        state.crawler.services = services
        start = services.start

        async def recording_start() -> None:
            state.loop.append(asyncio.get_running_loop())
            await start()

        services.start = recording_start  # type: ignore[method-assign]
        return services

    monkeypatch.setattr(cli, "build_services", build)
    return state


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


def add_group(data: Path) -> UUID:
    """A group with a session, written before the app opens the file."""
    data.mkdir(parents=True, exist_ok=True)
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")

    async def prepare() -> UUID:
        targets = TargetRepository(database)
        info = GroupInfo("123", "Nhóm", "https://www.facebook.com/groups/123/")
        await targets.add([info], uuid4())
        (target,) = await targets.list()
        return target.id

    try:
        return asyncio.run(prepare())
    finally:
        bind = database.kw.get("bind")
        if bind is not None:
            bind.dispose()


def lock_is_free(data: Path) -> bool:
    lock = cli.AppLock(Paths.create(data))
    try:
        lock.acquire()
    except cli.AppRunningError:
        return False
    lock.release()
    return True


def runs_of(data: Path) -> list[Any]:
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")
    try:
        return asyncio.run(RunRepository(database).list())
    finally:
        bind = database.kw.get("bind")
        if bind is not None:
            bind.dispose()


def posts_of(data: Path, run_id: UUID) -> int:
    from fbcrawler.core.adapters.database.content import ContentRepository

    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")
    try:
        return len(asyncio.run(ContentRepository(database).posts_of_run(run_id)))
    finally:
        bind = database.kw.get("bind")
        if bind is not None:
            bind.dispose()


# -- a normal start and closing ------------------------------------------------------------


def test_window_shows_the_address_and_closing_stops_the_server(
    started: Started, data: Path
) -> None:
    seen: dict[str, Any] = {}

    def during(url: str) -> None:
        seen["opened"] = httpx.get(url).status_code
        seen["lock_held"] = not lock_is_free(data)

    shell = FakeShell(during=during)
    assert run(["--data", str(data)], shell) == 0
    (address,) = [text for kind, text in shell.calls if kind == "show"]
    assert address.startswith("http://127.0.0.1:") and "/open?token=" in address
    assert seen == {"opened": 303, "lock_held": True}
    assert [kind for kind, _ in shell.calls] == ["show"]  # closing while idle asks nothing
    assert lock_is_free(data)
    with pytest.raises(httpx.ConnectError):
        httpx.get(address)


def test_closing_during_a_crawl_does_not_ask(started: Started, data: Path) -> None:
    target_id = add_group(data)
    shell = FakeShell(during=lambda url: started.queue(target_id))
    assert run(["--data", str(data)], shell) == 0
    assert [kind for kind, _ in shell.calls] == ["show"]  # the crawl belongs to the worker
    (view,) = runs_of(data)
    assert view.id == started.crawler.run_id
    assert posts_of(data, view.id) == 1
    assert lock_is_free(data)


def test_closing_during_a_login_asks(started: Started, data: Path) -> None:
    shell = FakeShell(answers=[False, True], during=lambda url: started.login())
    assert run(["--data", str(data)], shell) == 0
    asked = [text for kind, text in shell.calls if kind == "confirm"]
    assert asked == [CLOSE_QUESTION, CLOSE_QUESTION]
    assert ("kept", "") in shell.calls  # the first "no" kept the window open
    assert lock_is_free(data)


# -- a second copy -------------------------------------------------------------------------


def test_second_copy_focuses_the_first_and_leaves_its_run_alone(
    started: Started, data: Path
) -> None:
    target_id = add_group(data)
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")

    async def open_run() -> UUID:
        return await RunRepository(database).start(target_id, uuid4(), {}, session_name="s")

    run_id = asyncio.run(open_run())
    first = cli.AppLock(Paths.create(data))
    first.acquire()
    try:
        shell = FakeShell(focus=True)
        assert run(["--data", str(data)], shell) == 0
    finally:
        first.release()
    assert shell.calls == [("focus", "")]
    assert started.crawler.services is None  # the data was never opened
    view = asyncio.run(RunRepository(database).get(run_id))
    assert view is not None and view.finished_at is None


def test_second_copy_without_a_window_to_focus_says_the_app_runs(
    started: Started, data: Path
) -> None:
    first = cli.AppLock(Paths.create(data))
    first.acquire()
    try:
        shell = FakeShell(focus=False)
        assert run(["--data", str(data)], shell) == 1
    finally:
        first.release()
    (text,) = shell.messages()
    assert "App đang chạy" in text and str(data.resolve()) in text
    assert started.crawler.services is None


# -- failing to start gives the text the command prints ------------------------------------


def command_error(data: Path, capsys: pytest.CaptureFixture[str]) -> str:
    capsys.readouterr()
    assert cli.main(["--data", str(data), "--no-browser"]) == 1
    return capsys.readouterr().err.strip()


def test_damaged_settings(
    started: Started, data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data.mkdir()
    (data / "settings.json").write_text("{not json", encoding="utf-8")
    shell = FakeShell()
    assert run(["--data", str(data)], shell) == 1
    assert shell.messages() == [command_error(data, capsys)]
    assert str(data / "settings.json") in shell.messages()[0]
    assert lock_is_free(data)


def test_newer_database_file(
    started: Started, data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data.mkdir()
    newer = sqlite3.connect(data / "fbcrawler.db")
    newer.execute("CREATE TABLE t (x)")
    newer.execute("PRAGMA user_version = 99")
    newer.commit()
    newer.close()
    shell = FakeShell()
    assert run(["--data", str(data)], shell) == 1
    assert shell.messages() == [command_error(data, capsys)]
    assert "cài bản app mới hơn" in shell.messages()[0]


def test_failed_upgrade(
    data: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "ensure_web_built", lambda repo: data)

    def failing(paths: Paths) -> Services:
        raise UpgradeError(paths.base / "fbcrawler.db", RuntimeError("SECRET"), None)

    monkeypatch.setattr(cli, "build_services", failing)
    shell = FakeShell()
    assert run(["--data", str(data)], shell) == 1
    assert shell.messages() == [command_error(data, capsys)]
    assert "Không nâng cấp được" in shell.messages()[0]


def test_server_that_cannot_start(
    started: Started, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    try:
        shell = FakeShell()
        assert run(["--data", str(data), "--port", str(port)], shell) == 1
    finally:
        taken.close()
    assert shell.messages() == [f"Không mở được cổng {port}; hãy thử cổng khác bằng --port."]
    assert lock_is_free(data)


def test_server_whose_startup_fails_says_where_the_log_is(
    started: Started, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: Services) -> None:
        raise RuntimeError("SECRET")

    monkeypatch.setattr(Services, "start", broken)
    shell = FakeShell()
    assert run(["--data", str(data)], shell) == 1
    (text,) = shell.messages()
    assert text == f"App không khởi động được. Xem chi tiết trong {data / 'logs' / 'app.log'}"


def test_data_folder_inside_the_repo_is_refused() -> None:
    root = cli.repo_root()
    assert root is not None
    inside = root / "data-must-not-exist"
    shell = FakeShell()
    assert run(["--data", str(inside)], shell) == 1
    assert "trong thư mục mã nguồn" in shell.messages()[0]
    assert not inside.exists()


def test_unknown_argument_is_a_message() -> None:
    shell = FakeShell()
    assert run(["--khong-co"], shell) == 1
    assert "--khong-co" in shell.messages()[0]


# -- without WebView2 ----------------------------------------------------------------------


def test_without_window_support_the_browser_opens_until_ok(started: Started, data: Path) -> None:
    shell = FakeShell(window=False, answers=[False, True], during=lambda u: started.login())
    assert run(["--data", str(data)], shell) == 0
    kinds = [kind for kind, _ in shell.calls]
    assert "show" not in kinds
    assert "WebView2" in shell.calls[0][1] and shell.calls[0][0] == "message"
    assert shell.calls[1][0] == "browser" and "/open?token=" in shell.calls[1][1]
    # OK, "no", OK, "yes": the app ends only after the same question about the login.
    assert shell.calls[2:] == [
        ("message", IN_BROWSER),
        ("confirm", CLOSE_QUESTION),
        ("message", IN_BROWSER),
        ("confirm", CLOSE_QUESTION),
    ]
    assert lock_is_free(data)


def test_a_window_that_fails_falls_back_to_the_browser(started: Started, data: Path) -> None:
    shell = FakeShell(show_error=RuntimeError("no engine"))
    assert run(["--data", str(data)], shell) == 0
    kinds = [kind for kind, _ in shell.calls]
    assert kinds == ["show", "message", "browser", "message"]
    assert shell.calls[3] == ("message", IN_BROWSER)
    assert lock_is_free(data)


# -- without a console ---------------------------------------------------------------------


def test_everything_works_without_stdout_and_stderr(
    started: Started, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    shell = FakeShell(during=lambda url: httpx.get(url))
    assert run(["--data", str(data)], shell) == 0
    broken = data.parent / "broken"
    broken.mkdir()
    (broken / "settings.json").write_text("{not json", encoding="utf-8")
    failing = FakeShell()
    assert run(["--data", str(broken)], failing) == 1
    assert len(failing.messages()) == 1
    assert run(["--khong-co"], FakeShell()) == 1


def test_main_elsewhere_points_to_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(app.sys, "platform", "linux")
    monkeypatch.setattr(app, "say", lambda text, error=False: said.append(text))
    assert app.main() == 1
    assert "fbcrawler-app" in said[0]


# -- finding WebView2 ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("versions", "found"),
    [
        ([None, None, None], False),
        (["", "0.0.0.0", None], False),
        ([" ", None, "131.0.2903.70"], True),
        (["120.0.2210.91"], True),
        ([], False),
    ],
)
def test_webview2_is_found_by_its_version(versions: list[str | None], found: bool) -> None:
    from fbcrawler.desktop.shell import usable_webview2

    assert usable_webview2(versions) is found


# -- no console window flashes -------------------------------------------------------------


def test_no_window_flag_only_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from fbcrawler.core.adapters import console

    monkeypatch.setattr(console.sys, "platform", "win32")
    assert console.no_window() == 0x08000000  # CREATE_NO_WINDOW
    monkeypatch.setattr(console.sys, "platform", "linux")
    assert console.no_window() == 0


def test_npm_runs_without_a_console_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from fbcrawler.api import web_build

    seen: list[dict[str, Any]] = []

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(web_build, "no_window", lambda: 0x123)
    monkeypatch.setattr(web_build.subprocess, "run", fake_run)
    monkeypatch.setattr(web_build.sys, "stdout", None)
    web_build._run("npm", ["run", "build"], tmp_path)
    assert seen[0]["creationflags"] == 0x123


def test_npm_keeps_its_output_when_started_from_a_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from fbcrawler.api import web_build

    seen: list[dict[str, Any]] = []

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(web_build, "no_window", lambda: 0x123)
    monkeypatch.setattr(web_build.subprocess, "run", fake_run)
    web_build._run("npm", ["run", "build"], tmp_path)  # pytest has a stdout object
    assert seen[0]["creationflags"] == 0


def test_browser_version_runs_without_a_console_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from fbcrawler.core.adapters.browser import installed

    seen: list[dict[str, Any]] = []

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs)
        return subprocess.CompletedProcess(command, 0, stdout="Chromium 1.2.3.4", stderr="")

    monkeypatch.setattr(installed.sys, "platform", "linux")
    monkeypatch.setattr(installed, "no_window", lambda: 0x123)
    monkeypatch.setattr(installed.subprocess, "run", fake_run)
    assert installed.browser_version(tmp_path / "chrome") == "1.2.3.4"
    assert seen[0]["creationflags"] == 0x123


def test_only_a_window_of_this_program_is_brought_to_the_front() -> None:
    explorer = (1, r"C:\Windows\explorer.exe")
    unknown = (2, None)
    app = (3, r"D:\Khác\facebookcrawler.EXE")
    program = r"C:\FacebookCrawler\FacebookCrawler.exe"
    assert own_window([explorer, unknown, app], program) == 3
    assert own_window([explorer, unknown], program) is None


@pytest.mark.skipif(sys.platform != "win32", reason="real Win32 windows")
def test_windows_are_told_apart_by_the_program_that_owns_them() -> None:
    import ctypes

    from fbcrawler.desktop.windows import WindowsShell

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.DestroyWindow.argtypes = (ctypes.c_void_p,)
    handle = user32.CreateWindowExW(0, "STATIC", TITLE, 0, 0, 0, 10, 10, None, None, None, None)
    assert handle
    try:
        assert WindowsShell().find_running() == handle
        assert WindowsShell(program=r"C:\x\FacebookCrawler.exe").find_running() is None
    finally:
        user32.DestroyWindow(handle)
