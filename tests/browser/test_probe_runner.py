"""One probe run against a fake Facebook, plus the commands that need a browser."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from playwright.async_api import BrowserContext, BrowserType, Error

from fbcrawler.core.adapters.browser.login import LoginResult
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.profiles import BrowserRef, Profile
from fbcrawler.probe import cli, runner
from fbcrawler.probe.report import append_run, is_good
from fbcrawler.probe.runner import PROFILE, Limits, ProbeConfig, run_probe
from tests.support import comments, feed
from tests.support.facebook import ACCOUNT_ID, serve

HOME = "https://www.facebook.com/"
FIRST = "https://www.facebook.com/groups/123/"
SECOND = "https://www.facebook.com/groups/456/"
BOTH = ProbeConfig((FIRST, SECOND))
FAST = Limits(end_wait_ms=300)


def feed_html(group: str, ids: tuple[int, ...]) -> str:
    posts = [feed.post(post_id).replace("/groups/123/", f"/groups/{group}/") for post_id in ids]
    return feed.feed_page(posts)


def post_html(group: str, post_id: int) -> str:
    inner = comments.comment_filter() + comments.comment(post_id, 900 + post_id)
    page = comments.page([comments.article(post_id, inner)])
    return page.replace("/groups/123/", f"/groups/{group}/")


@dataclass
class Site:
    """The fake pages given to every browser the program opens."""

    pages: dict[str, str] = field(default_factory=dict)
    logged_in: bool = True
    opened: list[bool] = field(default_factory=list)

    async def install(self, context: BrowserContext) -> None:
        for url, html in self.pages.items():
            await serve(context, url, html, logged_in=self.logged_in)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    site = Site()
    site.pages[HOME] = "<html><body>Trang chủ giả</body></html>"
    for group, ids in (("123", (1, 2, 3)), ("456", (4, 5))):
        site.pages[f"https://www.facebook.com/groups/{group}/"] = feed_html(group, ids)
        for post_id in ids:
            url = f"https://www.facebook.com/groups/{group}/posts/{post_id}/"
            site.pages[url] = post_html(group, post_id)

    real_open = BrowserRuntime.open

    async def open_on_fake_site(
        self: BrowserRuntime, profile: Profile, headed: bool = False
    ) -> BrowserRef:
        ref = await real_open(self, profile, headed)
        site.opened.append(headed)
        await site.install(self.get_context(ref))
        return ref

    monkeypatch.setattr(BrowserRuntime, "open", open_on_fake_site)
    return site


def assert_profile_free(paths: Paths) -> None:
    lock = ProfileLock(paths, PROFILE.id)
    lock.acquire()
    lock.release()


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    return Paths.create(tmp_path)


def fail_scan_of(
    monkeypatch: pytest.MonkeyPatch, failing: str, instead: Callable[[], Awaitable[None]]
) -> None:
    real_scan = BrowserRuntime.scan_feed

    async def scan(
        self: BrowserRuntime, ref: BrowserRef, config: Any, on_post: Any, url: str, **kwargs: Any
    ) -> Any:
        if url == failing:
            await instead()
        return await real_scan(self, ref, config, on_post, url, **kwargs)

    monkeypatch.setattr(BrowserRuntime, "scan_feed", scan)


async def test_good_run_counts_posts_and_comments(site: Site, paths: Paths) -> None:
    run = await run_probe(paths, BOTH, limits=FAST)
    assert (run.session_status, run.error) == ("READY", None)
    first, second = run.groups
    assert (first.group, second.group) == ("123", "456")
    assert (first.feed_outcome, first.feed_stop_reason) == ("COMPLETE", "EXHAUSTED")
    assert (first.posts_seen, first.posts_with_content, first.posts_with_time) == (3, 3, 3)
    assert first.comment_outcomes == ("COMPLETE", "COMPLETE")
    assert (first.comments_seen, second.comments_seen) == (2, 2)
    assert first.seconds > 0
    assert is_good(run)
    assert site.opened == [False]
    assert_profile_free(paths)


async def test_no_comment_reads_means_the_run_is_not_good(site: Site, paths: Paths) -> None:
    run = await run_probe(paths, ProbeConfig((FIRST,), comment_posts=0), limits=FAST)
    assert run.groups[0].comment_outcomes == ()
    assert not is_good(run)


async def test_group_result_carries_the_evidence(site: Site, paths: Paths) -> None:
    first, *others = (feed.post(post_id) for post_id in (1, 2, 3))
    unreadable = '<div role="article"><div data-ad-preview="message">quảng cáo</div></div>'
    dead = '<div role="button">Xem thêm</div>'
    site.pages[FIRST] = feed.feed_page(
        [
            first.replace("Bài viết", "Bài viết đã ghim"),
            others[0].replace("Nội dung giả.", f"Nội dung{dead}"),
            others[1],
            unreadable,
        ]
    )
    broken = '<div role="article" data-commentid="77"></div>'
    foreign = comments.comment(555, 78)
    own = comments.comment(1, 901).replace("Bình luận giả 901.", f"Phần đầu{dead}")
    inner = comments.comment_filter() + own + broken + foreign
    site.pages[comments.permalink(1)] = comments.page([comments.article(1, inner)])

    (group,) = (await run_probe(paths, ProbeConfig((FIRST,)), limits=FAST)).groups

    assert (group.unreadable_posts, group.truncated_posts) == (1, 1)
    assert (group.has_pinned_posts, group.feed_mode_verified) == (True, True)
    assert (group.unreadable_comments, group.foreign_comments) == (1, 1)
    assert group.truncated_comments == 1


async def test_unverified_sort_is_recorded(site: Site, paths: Paths) -> None:
    site.pages[FIRST] = feed.feed_page([feed.post(1)], header="")
    (group,) = (await run_probe(paths, ProbeConfig((FIRST,)), limits=FAST)).groups
    assert group.feed_mode_verified is False


async def test_report_has_no_content_or_cookie(site: Site, paths: Paths) -> None:
    for url, html in site.pages.items():
        site.pages[url] = html.replace("giả", "NOIDUNG").replace("Người", "TENNGUOI")
    run = await run_probe(paths, BOTH, limits=FAST)
    assert run.groups[0].comments_seen
    log = paths.base / "probe-runs.jsonl"
    append_run(log, run)
    text = log.read_text(encoding="utf-8")
    for secret in ("NOIDUNG", "TENNGUOI", ACCOUNT_ID, "c_user", "/posts/"):
        assert secret not in text


async def test_dead_session_skips_groups(site: Site, paths: Paths) -> None:
    site.logged_in = False
    run = await run_probe(paths, BOTH, limits=FAST)
    assert (run.session_status, run.groups) == ("LOGIN_REQUIRED", ())
    assert_profile_free(paths)


async def test_one_failing_group_does_not_stop_the_next(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def crash() -> None:
        raise RuntimeError("Người Giả viết gì đó")

    fail_scan_of(monkeypatch, FIRST, crash)
    run = await run_probe(paths, BOTH, limits=FAST)
    first, second = run.groups
    assert (first.feed_outcome, first.feed_stop_reason) == ("FAILED", "RuntimeError")
    assert second.feed_outcome == "COMPLETE"
    assert run.session_status == "READY"


async def test_a_group_that_cannot_be_loaded_does_not_stop_the_next(
    site: Site, paths: Paths
) -> None:
    del site.pages[FIRST]
    run = await run_probe(paths, BOTH, limits=FAST)
    assert [group.feed_stop_reason for group in run.groups] == ["NAVIGATION_FAILED", "EXHAUSTED"]


async def test_logout_in_first_group_skips_the_rest(site: Site, paths: Paths) -> None:
    site.pages[FIRST] = feed.LOGIN_FORM
    run = await run_probe(paths, BOTH, limits=FAST)
    assert run.session_status == "LOGIN_REQUIRED"
    assert [group.feed_stop_reason for group in run.groups] == ["LOGIN_REQUIRED"]


async def test_logout_during_a_comment_read_ends_the_run(site: Site, paths: Paths) -> None:
    site.pages[comments.permalink(1)] = feed.LOGIN_FORM
    run = await run_probe(paths, BOTH, limits=FAST)
    assert run.session_status == "LOGIN_REQUIRED"
    (group,) = run.groups
    assert group.comment_outcomes == ("FAILED",)


async def test_a_hanging_group_times_out(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang() -> None:
        await asyncio.Event().wait()

    fail_scan_of(monkeypatch, FIRST, hang)
    run = await run_probe(paths, BOTH, limits=Limits(end_wait_ms=300, group_seconds=10))
    first, second = run.groups
    assert (first.feed_outcome, first.feed_stop_reason) == ("FAILED", "TIMED_OUT")
    assert second.feed_outcome == "COMPLETE"


async def test_a_comment_read_that_raises_keeps_the_finished_feed(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_refresh = BrowserRuntime.refresh_comments

    async def refresh(
        self: BrowserRuntime, ref: BrowserRef, permalink: str, *args: Any, **kwargs: Any
    ) -> Any:
        if permalink == comments.permalink(1):
            raise RuntimeError("Người Giả")
        return await real_refresh(self, ref, permalink, *args, **kwargs)

    monkeypatch.setattr(BrowserRuntime, "refresh_comments", refresh)
    run = await run_probe(paths, ProbeConfig((FIRST,)), limits=FAST)
    (group,) = run.groups
    assert (group.feed_outcome, group.feed_stop_reason) == ("COMPLETE", "EXHAUSTED")
    assert group.comment_outcomes == ("FAILED", "COMPLETE")
    assert group.comment_stop_reasons == ("RuntimeError", "EXHAUSTED")


async def test_a_comment_read_that_times_out_keeps_the_finished_feed(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refresh(*args: Any, **kwargs: Any) -> Any:
        await asyncio.Event().wait()

    monkeypatch.setattr(BrowserRuntime, "refresh_comments", refresh)
    limits = Limits(end_wait_ms=300, group_seconds=10)
    (group,) = (await run_probe(paths, ProbeConfig((FIRST,)), limits=limits)).groups
    assert (group.feed_outcome, group.feed_stop_reason) == ("COMPLETE", "EXHAUSTED")
    assert group.comment_outcomes == ("TIMED_OUT",)
    assert group.comment_stop_reasons == ("TIMED_OUT",)


async def test_the_result_is_reported_before_the_browser_closes(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[object] = []
    real_close = BrowserRuntime.close

    async def close(self: BrowserRuntime, ref: BrowserRef) -> None:
        events.append("close")
        await real_close(self, ref)
        raise RuntimeError("close failed")

    monkeypatch.setattr(BrowserRuntime, "close", close)
    run = await run_probe(
        paths, BOTH, limits=FAST, on_group=events.append, on_result=events.append
    )
    assert events == [*run.groups, run, "close"]
    assert is_good(run)
    assert_profile_free(paths)


async def test_a_session_check_that_times_out_has_its_own_status(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def check(context: BrowserContext) -> Any:
        await asyncio.Event().wait()

    monkeypatch.setattr(runner, "check_session", check)
    run = await run_probe(paths, BOTH, limits=Limits(session_seconds=0.5))
    assert (run.session_status, run.groups) == ("SESSION_CHECK_FAILED", ())


async def test_cancellation_propagates_and_closes_the_browser(
    site: Site, paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    hanging = asyncio.Event()

    async def hang() -> None:
        hanging.set()
        await asyncio.Event().wait()

    fail_scan_of(monkeypatch, FIRST, hang)
    task = asyncio.create_task(run_probe(paths, BOTH, limits=FAST))
    await hanging.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_profile_free(paths)


async def test_busy_profile_is_recorded(paths: Paths) -> None:
    lock = ProfileLock(paths, PROFILE.id)
    lock.acquire()
    try:
        run = await run_probe(paths, BOTH, limits=FAST)
    finally:
        lock.release()
    assert (run.session_status, run.groups) == ("BUSY", ())
    assert run.error and "SessionBusyError" in run.error


async def test_browser_that_cannot_open_is_recorded(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        raise Error(f"Executable doesn't exist at {Path.home()}/ms-playwright/chrome\nlog")

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    run = await run_probe(paths, BOTH, limits=FAST)
    assert (run.session_status, run.groups) == ("BROWSER_FAILED", ())
    assert run.error and "Executable doesn't exist" in run.error
    assert str(Path.home()) not in run.error
    assert_profile_free(paths)


@pytest.fixture
def headless_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let `login` ask for a window on a machine that has no screen."""
    real_launch = BrowserType.launch_persistent_context

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        return await real_launch(self, **{**kwargs, "headless": True})

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)


@pytest.mark.parametrize(
    ("result", "logged_in", "code", "message"),
    [
        ("READY", True, 0, "Đăng nhập thành công"),
        # The watcher can be fooled by a stale cookie, so the session is checked again.
        ("READY", False, 1, "chưa dùng được"),
        ("CLOSED_BY_USER", True, 1, "đóng cửa sổ"),
        ("TIMED_OUT", True, 1, "Hết thời gian"),
    ],
)
async def test_login(
    site: Site,
    tmp_path: Path,
    headless_only: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    result: str,
    logged_in: bool,
    code: int,
    message: str,
) -> None:
    async def sign_in(context: BrowserContext) -> LoginResult:
        return LoginResult(result, ACCOUNT_ID if result == "READY" else None)

    site.logged_in = logged_in
    monkeypatch.setattr(cli, "interactive_login", sign_in)
    assert await asyncio.to_thread(cli.main, ["login", "--data", str(tmp_path)]) == code
    out = capsys.readouterr()
    assert message in out.out + out.err
    assert ACCOUNT_ID not in out.out + out.err
    assert site.opened == [True]
    assert_profile_free(Paths.create(tmp_path))


def test_login_while_the_profile_is_busy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = ProfileLock(Paths.create(tmp_path), PROFILE.id)
    lock.acquire()
    try:
        assert cli.main(["login", "--data", str(tmp_path)]) == 1
    finally:
        lock.release()
    assert "đang được sử dụng" in capsys.readouterr().err


def test_selftest(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["selftest"]) == 0
    assert "Chrome/" in capsys.readouterr().out


def test_run_command_logs_a_good_run(
    site: Site,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "LIMITS", FAST)
    assert cli.main(["run", "--data", str(tmp_path), "--group", FIRST]) == 0
    line = (tmp_path / "probe-runs.jsonl").read_text(encoding="utf-8")
    assert json.loads(line)["groups"][0]["posts_seen"] == 3
    assert "Lượt tốt" in capsys.readouterr().out


# A whole program with a browser call that never returns, not even when cancelled.
HANG_SCRIPT = """
import asyncio, sys
sys.path.insert(0, sys.argv[3])
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.probe import cli
from fbcrawler.probe.runner import Limits
from tests.browser.test_probe_runner import FIRST, HOME, SECOND, feed_html, post_html
from tests.support.facebook import serve

data, mode = sys.argv[1], sys.argv[2]
real_open, real_scan = BrowserRuntime.open, BrowserRuntime.scan_feed


async def forever():
    await asyncio.Event().wait()


async def open_(self, profile, headed=False):
    ref = await real_open(self, profile, headed)
    context = self.get_context(ref)
    await serve(context, HOME, "<html><body>x</body></html>")
    await serve(context, FIRST, feed_html("123", (1,)))
    await serve(context, FIRST + "posts/1/", post_html("123", 1))
    return ref


async def scan(self, ref, config, on_post, url, **kwargs):
    if url == SECOND:
        try:
            await forever()
        finally:
            await forever()  # like a page.close() that never returns
    return await real_scan(self, ref, config, on_post, url, **kwargs)


async def close(self, ref):
    await forever()


BrowserRuntime.open, BrowserRuntime.scan_feed, BrowserRuntime.close = open_, scan, close
cli.LIMITS = Limits(
    end_wait_ms=300, open_seconds=10, session_seconds=5, group_seconds=8, close_seconds=3
)
argv = ["run", "--data", data, "--group", FIRST]
if mode == "cleanup":
    argv += ["--group", SECOND]
sys.exit(cli.main(argv))
"""


def processes_using(folder: Path) -> list[str]:
    """Command lines of running processes that mention the folder; Linux only."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            line = entry.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        if str(folder) in line:
            found.append(line)
    return found


async def open_again(paths: Paths) -> None:
    """A browser left behind would still hold its profile folder, on every system."""
    runtime = BrowserRuntime(paths)
    for attempt in range(10):
        try:
            ref = await runtime.open(PROFILE)
            break
        except Error:
            if attempt == 9:
                raise
            await asyncio.sleep(1)  # the killed processes may still be ending
    await runtime.close(ref)


@pytest.mark.parametrize(
    ("mode", "status", "code"), [("cleanup", "HUNG", 3), ("close", "READY", 0)]
)
def test_a_hung_browser_still_leaves_one_line_and_ends(
    tmp_path: Path, mode: str, status: str, code: int
) -> None:
    script = tmp_path / "hang.py"
    script.write_text(HANG_SCRIPT, encoding="utf-8")
    data = tmp_path / "data"
    root = Path(__file__).parents[2]
    # A child left behind would keep the pipes open and run into this time limit.
    done = subprocess.run(
        [sys.executable, str(script), str(data), mode, str(root)],
        capture_output=True,
        timeout=90,
        check=False,
    )
    # On Windows taskkill ends the program itself too, with its own exit code.
    assert done.returncode in ((code, 1) if sys.platform == "win32" else (code,)), done.stderr
    (line,) = (data / "probe-runs.jsonl").read_text(encoding="utf-8").splitlines()
    run = json.loads(line)
    assert run["session_status"] == status
    assert [group["group"] for group in run["groups"]] == ["123"]
    if sys.platform == "linux":
        assert processes_using(data) == []
    assert_profile_free(Paths.create(data))
    asyncio.run(open_again(Paths.create(data)))
