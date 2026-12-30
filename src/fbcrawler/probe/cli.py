"""Command line of fbcrawler-probe."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from fbcrawler.core.adapters.browser.login import interactive_login
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.browser.session import check_session
from fbcrawler.core.adapters.disk import is_network_path
from fbcrawler.core.config.paths import Paths
from fbcrawler.probe.report import (
    InputError,
    ProbeRun,
    RunRecorder,
    append_run,
    describe_error,
    is_good,
    summarize,
)
from fbcrawler.probe.runner import (
    PROFILE,
    Limits,
    ProbeConfig,
    empty_run,
    end_process_tree,
    probe_config,
    run_probe,
)
from fbcrawler.probe.scheduler import create_command, current_user, delete_command

LOG_NAME = "probe-runs.jsonl"
CONFIG_NAME = "probe.json"
LIMITS = Limits()
_SELFTEST_TEXT = "Kiểm tra tiếng Việt: Đường dẫn, bình luận, ảnh."


def say(text: str, *, error: bool = False) -> None:
    """Print a line whatever the console is; a task may have none at all."""
    stream = sys.stderr if error else sys.stdout
    if stream is None:
        return
    with contextlib.suppress(OSError, ValueError):
        try:
            print(text, file=stream, flush=True)
        except UnicodeEncodeError:
            encoding = stream.encoding or "ascii"
            plain = text.encode(encoding, errors="replace").decode(encoding)
            print(plain, file=stream, flush=True)


def _prepare_streams() -> None:
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
        elif reconfigure := getattr(stream, "reconfigure", None):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")


def default_data_dir() -> Path:
    """Return where the session, the configuration and the log live unless told otherwise."""
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(local) / "FacebookCrawlerProbe"
    return Path.home() / ".local" / "share" / "facebook-crawler-probe"


def _data_dir(args: argparse.Namespace) -> Path:
    return Path(args.data).absolute() if args.data else default_data_dir()


def _load_config(path: Path) -> ProbeConfig:
    try:
        # A file saved again by hand on Windows may start with a BOM.
        data: Any = json.loads(path.read_text(encoding="utf-8-sig"))
        urls = data["group_urls"]
        if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
            raise TypeError("group_urls")
        return probe_config(urls, int(data["max_posts"]), int(data["comment_posts"]))
    except FileNotFoundError as error:
        raise InputError(
            f"Chưa có cấu hình {path}. Dùng --group URL, hoặc chạy install-task trước."
        ) from error
    except InputError:
        raise
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise InputError(f"Không đọc được tệp cấu hình {path}.") from error


def _save_config(path: Path, config: ProbeConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "group_urls": list(config.group_urls),
        "max_posts": config.max_posts,
        "comment_posts": config.comment_posts,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


async def _sign_in(paths: Paths) -> str:
    """Let the person sign in and return the state the session is left in."""
    runtime = BrowserRuntime(paths)
    try:
        ref = await runtime.open(PROFILE, headed=True)
    except SessionBusyError as error:
        raise InputError(
            f"{error}. Hãy đợi lượt chạy kia xong hoặc đóng cửa sổ đăng nhập cũ."
        ) from error
    except Exception as error:
        raise InputError(f"Không mở được trình duyệt: {describe_error(error)}") from error
    try:
        context = runtime.get_context(ref)
        say("Đăng nhập Facebook trong cửa sổ vừa mở. Chương trình tự đóng cửa sổ khi xong.")
        say("Chờ tối đa 15 phút. Đóng cửa sổ để hủy.")
        result = await interactive_login(context)
        if result.status != "READY":
            return result.status
        # The watcher trusts the cookie, which can be stale.
        return (await check_session(context)).status
    finally:
        await runtime.close(ref)


def _login(args: argparse.Namespace) -> int:
    status = asyncio.run(_sign_in(Paths.create(_data_dir(args))))
    if status == "READY":
        say("Đăng nhập thành công, phiên đã được lưu.")
        return 0
    messages = {
        "CLOSED_BY_USER": "Bạn đã đóng cửa sổ trước khi đăng nhập xong.",
        "TIMED_OUT": "Hết thời gian chờ đăng nhập.",
    }
    say(messages.get(status, f"Phiên chưa dùng được ({status}). Hãy chạy login lại."), error=True)
    return 1


def _exit_code(run: ProbeRun) -> int:
    if run.session_status == "PROGRAM_ERROR":
        return 1
    return 0 if is_good(run) else 3


def _give_up(recorder: RunRecorder) -> None:
    """The run is stuck in the browser: log what there is and end everything."""
    code = 1
    # Nothing may keep the program alive, not even a log that cannot be written.
    try:
        if run := recorder.hang():
            code = _exit_code(run)
    finally:
        end_process_tree(code)


def _crawl(paths: Paths, config: ProbeConfig, log: Path) -> tuple[ProbeRun, Path]:
    """Run the probe under a hard time limit; return the logged run and the file it is in."""
    recorder = RunRecorder(log, empty_run("HUNG", "Lượt chạy bị treo, chương trình tự kết thúc."))
    watchdog = threading.Timer(
        LIMITS.run_seconds(len(config.group_urls)), _give_up, args=[recorder]
    )
    watchdog.daemon = True
    watchdog.start()
    try:
        try:
            run = asyncio.run(
                run_probe(
                    paths,
                    config,
                    limits=LIMITS,
                    on_group=recorder.add_group,
                    on_result=recorder.write,
                )
            )
        except Exception as error:
            recorder.write(empty_run("PROGRAM_ERROR", describe_error(error)))
            raise
        return recorder.write(run), recorder.path
    finally:
        watchdog.cancel()
        # A time limit that is already firing has to finish ending the program.
        watchdog.join()


def _run(args: argparse.Namespace) -> int:
    if args.config and args.data:
        raise InputError("Chỉ dùng một trong hai: --data hoặc --config.")
    saved = Path(args.config).absolute() if args.config else None
    data = saved.parent if saved else _data_dir(args)
    log = data / LOG_NAME
    try:
        if args.group:
            config = probe_config(args.group)
        else:
            config = _load_config(saved or data / CONFIG_NAME)
    except InputError as error:
        # Nobody watches the scheduled task, so its failures go to the log.
        if saved and data.is_dir():
            append_run(log, empty_run("CONFIG_ERROR", describe_error(error)))
        raise
    run, log = _crawl(Paths.create(data), config, log)
    say(f"Trạng thái phiên: {run.session_status}")
    if run.error:
        say(f"Lỗi: {run.error}")
    for group in run.groups:
        comments = ", ".join(group.comment_outcomes) or "không đọc bài nào"
        say(
            f"Nhóm {group.group}: feed {group.feed_outcome} ({group.feed_stop_reason}), "
            f"{group.posts_seen} bài, {group.comments_seen} bình luận (đọc bài: {comments})"
        )
    good = is_good(run)
    say(f"{'Lượt tốt' if good else 'Lượt không tốt'}. Đã ghi vào {log}")
    return 0 if good else 3


def _require_windows() -> None:
    if sys.platform != "win32":
        raise InputError("Lệnh này chỉ dùng được trên Windows.")


def _schtasks(command: list[str]) -> None:
    # The console is inherited: Windows asks for the password and nothing is captured here.
    code = subprocess.run(command, check=False).returncode
    if code:
        raise InputError(
            f"schtasks thất bại (mã {code}), xem thông báo của Windows ở trên. "
            "Hãy thử lại trong PowerShell chạy bằng quyền quản trị."
        )


def _install_task(args: argparse.Namespace) -> int:
    config = probe_config(args.group)
    _require_windows()
    if not getattr(sys, "frozen", False):
        raise InputError("install-task chỉ chạy từ bản đóng gói fbcrawler-probe.exe.")
    data = _data_dir(args)
    if is_network_path(data):
        raise InputError(
            f"Thư mục dữ liệu {data} nằm trên ổ mạng, sau khi đăng xuất sẽ không còn. "
            "Hãy chọn thư mục trên ổ đĩa của máy này."
        )
    path = data / CONFIG_NAME
    command = create_command(
        Path(sys.executable), path, args.every_minutes, current_user(os.environ)
    )
    previous = path.read_bytes() if path.exists() else None
    _save_config(path, config)
    say("Windows sẽ hỏi mật khẩu của tài khoản này. Chương trình không nhìn thấy mật khẩu.")
    try:
        _schtasks(command)
    except BaseException:
        # An existing task must keep reading the groups it was made with.
        if previous is None:
            path.unlink()
        else:
            path.write_bytes(previous)
        raise
    say(f"Đã tạo tác vụ, chạy mỗi {args.every_minutes} phút. Cấu hình: {path}")
    say("Tác vụ dùng phiên đăng nhập của đúng tài khoản Windows này và thư mục dữ liệu này.")
    return 0


def _remove_task(args: argparse.Namespace) -> int:
    _require_windows()
    _schtasks(delete_command())
    say("Đã xóa tác vụ.")
    return 0


def _local_time(text: str | None) -> datetime | None:
    """Read a time typed by the operator, who means the clock of this machine."""
    if text is None:
        return None
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M").astimezone()
    except (ValueError, OverflowError, OSError) as error:
        raise InputError(
            f'Thời gian không hợp lệ: {text!r}. Viết dạng "2026-12-28 14:30", '
            "theo giờ của máy này."
        ) from error


def _summary(args: argparse.Namespace) -> int:
    since, until = _local_time(args.since), _local_time(args.until)
    if since and until and since >= until:
        raise InputError("Thời gian của --since phải trước thời gian của --until.")
    say(summarize(_data_dir(args) / LOG_NAME, since, until))
    return 0


async def _render(paths: Paths) -> tuple[str, str]:
    """Return the text read back from a static page and the version of the browser."""
    runtime = BrowserRuntime(paths)
    ref = await runtime.open(PROFILE)
    try:
        async with asyncio.timeout(60):
            context = runtime.get_context(ref)
            page = await context.new_page()
            await page.set_content(f'<meta charset="utf-8"><p>{_SELFTEST_TEXT}</p>')
            text = await page.inner_text("p")
            session = await context.new_cdp_session(page)
            version = await session.send("Browser.getVersion")
        return text, str(version["product"])
    finally:
        await runtime.close(ref)


def _selftest(args: argparse.Namespace) -> int:
    # A folder of its own: the test must not touch the saved session.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            text, version = asyncio.run(_render(Paths.create(Path(folder))))
        except Exception as error:
            raise InputError(
                f"Không chạy được Chromium đi kèm: {describe_error(error)}"
            ) from error
    if text != _SELFTEST_TEXT:
        say("Chromium chạy được nhưng đọc sai nội dung trang thử.", error=True)
        return 1
    say(f"Đạt: {version} chạy ẩn và đọc đúng trang thử.")
    return 0


class _Formatter(argparse.HelpFormatter):
    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[Any],
        prefix: str | None = None,
    ) -> None:
        # An empty prefix is how argparse builds the names of the subcommands.
        super().add_usage(usage, actions, groups, "Cách dùng: " if prefix is None else prefix)


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that speaks Vietnamese."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(add_help=False, allow_abbrev=False, formatter_class=_Formatter, **kwargs)
        self.options = self.add_argument_group("Tùy chọn")
        self.options.add_argument("-h", "--help", action="help", help="Hiện trợ giúp rồi thoát")

    def error(self, message: str) -> Any:
        say(f"Lỗi: tham số không hợp lệ ({message}). Xem: {self.prog} --help", error=True)
        raise SystemExit(2)


def _parser() -> _Parser:
    parser = _Parser(
        prog="fbcrawler-probe",
        description="Thử xem crawl ẩn bằng Task Scheduler có chạy được khi đã đăng xuất Windows.",
    )
    commands = parser.add_subparsers(
        title="Lệnh", metavar="<lệnh>", required=True, parser_class=_Parser
    )

    def command(name: str, handler: Callable[[argparse.Namespace], int], text: str) -> _Parser:
        sub: _Parser = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(handler=handler)
        sub.options.add_argument(
            "--data",
            metavar="THƯ_MỤC",
            help="Thư mục dữ liệu, chứa phiên đăng nhập, cấu hình và kết quả",
        )
        return sub

    def groups(sub: _Parser, *, required: bool) -> None:
        sub.options.add_argument(
            "--group",
            action="append",
            required=required,
            metavar="URL",
            help="Địa chỉ nhóm Facebook; lặp lại cho tối đa 3 nhóm",
        )

    command("login", _login, "Mở cửa sổ để đăng nhập Facebook")
    run = command(
        "run",
        _run,
        "Crawl một lượt ở chế độ ẩn (mã thoát: 0 lượt tốt, 3 không tốt, 1 lỗi chương trình)",
    )
    groups(run, required=False)
    run.options.add_argument(
        "--config", metavar="TỆP", help="Tệp probe.json; thư mục của nó là thư mục dữ liệu"
    )
    install = command("install-task", _install_task, "Lưu cấu hình và tạo tác vụ định kỳ")
    groups(install, required=True)
    install.options.add_argument(
        "--every-minutes",
        type=int,
        default=120,
        metavar="PHÚT",
        help="Số phút giữa hai lượt, từ 1 đến 1439 (mặc định 120)",
    )
    command("remove-task", _remove_task, "Xóa tác vụ định kỳ")
    summary = command("summary", _summary, "In bảng tổng hợp các lượt đã chạy")
    for name, meaning in (("--since", "từ"), ("--until", "trước")):
        summary.options.add_argument(
            name,
            metavar="THỜI_ĐIỂM",
            help=f'Chỉ tính các lượt bắt đầu {meaning} "YYYY-MM-DD HH:MM" (giờ của máy này)',
        )
    command("selftest", _selftest, "Kiểm tra Chromium đi kèm, không dùng mạng")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command and return its exit code; no traceback reaches the person."""
    _prepare_streams()
    # asyncio would print the traceback of a browser call abandoned by a time limit.
    logging.getLogger("asyncio").setLevel(logging.CRITICAL)
    try:
        args = _parser().parse_args(argv)
        handler: Callable[[argparse.Namespace], int] = args.handler
        return handler(args)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1
    except InputError as error:
        say(f"Lỗi: {error}", error=True)
    except KeyboardInterrupt:
        say("Đã dừng theo yêu cầu.", error=True)
    except Exception as error:  # noqa: BLE001
        say(f"Lỗi chương trình: {describe_error(error)}", error=True)
    return 1
