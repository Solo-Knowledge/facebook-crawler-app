"""One headless probe run: check the session, then read each group and a few of its posts."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.browser.session import check_session
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.crawl import CrawlConfig
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.profiles import BrowserRef, Profile
from fbcrawler.probe.report import GroupResult, InputError, ProbeRun, describe_error

# `login` and `run` must use the same browser profile, so it never changes.
PROFILE = Profile(
    id=UUID("5b0d4f0e-7a53-4d2b-9a55-2f0d7b1c6a10"),
    name="probe",
    account_id=None,
    session_status="UNKNOWN",
    relative_path="probe",
)
MAX_GROUPS = 3

_FACEBOOK_HOSTS = ("facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com")
_GROUP_PATH = re.compile(r"/groups/([A-Za-z0-9._-]+)(?:/.*)?")
# Pages under /groups/ that are not a group.
_NOT_GROUPS = (".", "..", "create", "discover", "feed", "joins", "search")
_SESSION_LOST = ("LOGIN_REQUIRED", "CHALLENGED")
_DRIVE_REMOTE = 4


@dataclass(frozen=True)
class ProbeConfig:
    """What a run reads."""

    group_urls: tuple[str, ...]  # 1 to 3
    max_posts: int = 10
    comment_posts: int = 2


@dataclass(frozen=True)
class Limits:
    """How long a run waits. A hang would stop every later run of the scheduled task."""

    end_wait_ms: int = 5000
    open_seconds: float = 240
    session_seconds: float = 120
    group_seconds: float = 900
    close_seconds: float = 60

    def run_seconds(self, groups: int) -> float:
        """The longest a whole run may take before the program gives it up.

        The limits inside the run cannot stop a browser call that ignores cancellation.
        """
        return (
            self.open_seconds
            + self.session_seconds
            + self.group_seconds * groups
            + self.close_seconds
        )


def group_url(url: str) -> str:
    """Return the canonical address of the group that `url` points to."""
    rejected = InputError(f"Không phải địa chỉ nhóm Facebook: {url.strip()!r}")
    text = url.strip()
    if "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
    except ValueError as error:
        raise rejected from error
    match = _GROUP_PATH.fullmatch(parts.path)
    if (
        parts.scheme not in ("http", "https")
        or parts.netloc.lower() not in _FACEBOOK_HOSTS
        or match is None
        or match[1].lower() in _NOT_GROUPS
    ):
        raise rejected
    return f"https://www.facebook.com/groups/{match[1]}/"


def probe_config(urls: Sequence[str], max_posts: int = 10, comment_posts: int = 2) -> ProbeConfig:
    """Return a validated configuration with canonical, distinct group addresses."""
    groups = tuple(dict.fromkeys(group_url(url) for url in urls))
    if not 1 <= len(groups) <= MAX_GROUPS:
        raise InputError(f"Cần từ 1 đến {MAX_GROUPS} nhóm, đang có {len(groups)}.")
    if max_posts < 1 or comment_posts < 0:
        raise InputError("Số bài phải lớn hơn 0 và số bài đọc bình luận không được âm.")
    return ProbeConfig(groups, max_posts, comment_posts)


def windows_session_id() -> int | None:
    """Return the Windows session of this process; 0 is the one without a desktop."""
    if sys.platform != "win32":
        return None
    session = ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
        return None
    return session.value


def boot_id_at(now: datetime, uptime_ms: int) -> str:
    """Return the start time of the machine rounded to the nearest minute."""
    booted = now - timedelta(milliseconds=uptime_ms) + timedelta(seconds=30)
    return booted.strftime("%Y-%m-%dT%H:%MZ")


def boot_id() -> str:
    """Tell boots of a Windows machine apart; empty elsewhere."""
    if sys.platform != "win32":
        return ""
    uptime = ctypes.windll.kernel32.GetTickCount64
    uptime.restype = ctypes.c_uint64
    return boot_id_at(datetime.now(UTC), uptime())


def _drive_type(root: str) -> int:
    if sys.platform != "win32":
        return 0
    return int(ctypes.windll.kernel32.GetDriveTypeW(root))


def is_network_path(path: Path) -> bool:
    """Whether the path is on a share, which a task run after logout cannot see."""
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return True
    drive = re.match(r"[A-Za-z]:", text)
    return drive is not None and _drive_type(f"{drive[0]}\\") == _DRIVE_REMOTE


def _descendants() -> list[int]:
    """Return every process started by this one, directly or not."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10, check=True
    )
    children: dict[int, list[int]] = {}
    for line in listing.stdout.splitlines():
        child, parent = line.split()
        children.setdefault(int(parent), []).append(int(child))
    found = [os.getpid()]
    for pid in found:
        found += children.get(pid, [])
    return found[1:]


def end_process_tree(exit_code: int) -> None:
    """End this program and its browser now, so that the profile is free again."""
    try:
        with contextlib.suppress(Exception):
            if sys.platform == "win32":
                # Ends this process as well; the line below is for when it could not.
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(os.getpid())],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            else:
                for pid in _descendants():
                    with contextlib.suppress(OSError):
                        os.kill(pid, signal.SIGKILL)
    finally:
        os._exit(exit_code)


def empty_run(session_status: str, error: str | None = None) -> ProbeRun:
    """Return a run that starts now and has read no group."""
    return ProbeRun(
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
        session_status=session_status,
        windows_session_id=windows_session_id(),
        boot_id=boot_id(),
        groups=(),
        error=error,
    )


def _count(observation: Observation, name: str) -> int:
    value = observation.evidence.get(name)
    return value if isinstance(value, int) else 0


@dataclass
class _Tally:
    """Counters of one group, kept even when reading it fails half way."""

    feed_outcome: str = "FAILED"
    feed_stop_reason: str = ""
    posts_seen: int = 0
    posts_with_content: int = 0
    posts_with_time: int = 0
    comment_outcomes: list[str] = field(default_factory=list)
    comment_stop_reasons: list[str] = field(default_factory=list)
    feed_finished: bool = False
    comments_seen: int = 0
    unreadable_posts: int = 0
    has_pinned_posts: bool = False
    feed_mode_verified: bool | None = None
    unreadable_comments: int = 0
    foreign_comments: int = 0
    truncated_posts: int = 0
    truncated_comments: int = 0

    def add_feed_evidence(self, observation: Observation) -> None:
        self.unreadable_posts = _count(observation, "unreadable_posts")
        self.truncated_posts = _count(observation, "truncated_posts")
        self.has_pinned_posts = observation.evidence.get("has_pinned_posts") is True
        verified = observation.evidence.get("feed_mode_verified")
        self.feed_mode_verified = verified if isinstance(verified, bool) else None

    def add_comment_evidence(self, observation: Observation) -> None:
        self.unreadable_comments += _count(observation, "unreadable_comments")
        self.foreign_comments += _count(observation, "foreign_comments")
        self.truncated_comments += _count(observation, "truncated_comments")


async def _read_group(
    runtime: BrowserRuntime,
    ref: BrowserRef,
    url: str,
    config: ProbeConfig,
    limits: Limits,
    tally: _Tally,
) -> str | None:
    """Count what the group gives; return how the session ended, if it ended."""
    permalinks: list[str] = []

    async def on_post(post: PostDraft, observation: Observation) -> None:
        tally.posts_seen += 1
        tally.posts_with_content += bool(post.content)
        tally.posts_with_time += post.published_at is not None
        if post.permalink and len(permalinks) < config.comment_posts:
            permalinks.append(post.permalink)

    async def on_snapshot(post: PostDraft, observation: Observation) -> None:
        tally.comments_seen += len(post.comments)

    outcome = await runtime.scan_feed(
        ref,
        CrawlConfig(mode="discover", max_posts=config.max_posts),
        on_post,
        url,
        end_wait_ms=limits.end_wait_ms,
    )
    tally.feed_outcome = outcome.observation.content_outcome
    tally.feed_stop_reason = outcome.stop_reason
    tally.add_feed_evidence(outcome.observation)
    tally.feed_finished = True
    if outcome.stop_reason in _SESSION_LOST:
        return outcome.stop_reason
    for permalink in permalinks:
        try:
            outcome = await runtime.refresh_comments(
                ref,
                permalink,
                CrawlConfig(mode="comments"),
                on_snapshot,
                end_wait_ms=limits.end_wait_ms,
            )
        except Exception as error:  # the other posts may still be readable
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise  # the time limit of the group ran out during the cleanup of this read
            tally.comment_outcomes.append("FAILED")
            tally.comment_stop_reasons.append(type(error).__name__)
            continue
        tally.comment_outcomes.append(outcome.observation.comments_outcome or "FAILED")
        tally.comment_stop_reasons.append(outcome.stop_reason)
        tally.add_comment_evidence(outcome.observation)
        if outcome.stop_reason in _SESSION_LOST:
            return outcome.stop_reason
    return None


async def _probe_group(
    runtime: BrowserRuntime, ref: BrowserRef, url: str, config: ProbeConfig, limits: Limits
) -> tuple[GroupResult, str | None]:
    """Return the counters of the group and, if the session ended there, how."""
    tally = _Tally()
    lost = None
    started = time.monotonic()
    deadline = asyncio.timeout(limits.group_seconds)
    try:
        async with deadline:
            lost = await _read_group(runtime, ref, url, config, limits, tally)
    except Exception as error:  # noqa: BLE001 - one group must not stop the others
        # Only the kind of the error: its message can quote the page.
        reason = "TIMED_OUT" if deadline.expired() else type(error).__name__
        if tally.feed_finished:
            tally.comment_outcomes.append("TIMED_OUT" if deadline.expired() else "FAILED")
            tally.comment_stop_reasons.append(reason)
        else:
            tally.feed_outcome, tally.feed_stop_reason = "FAILED", reason
    result = GroupResult(
        group=url.rstrip("/").rsplit("/", 1)[-1],
        feed_outcome=tally.feed_outcome,
        feed_stop_reason=tally.feed_stop_reason,
        posts_seen=tally.posts_seen,
        posts_with_content=tally.posts_with_content,
        posts_with_time=tally.posts_with_time,
        comment_outcomes=tuple(tally.comment_outcomes),
        comments_seen=tally.comments_seen,
        seconds=round(time.monotonic() - started, 3),
        comment_stop_reasons=tuple(tally.comment_stop_reasons),
        unreadable_posts=tally.unreadable_posts,
        has_pinned_posts=tally.has_pinned_posts,
        feed_mode_verified=tally.feed_mode_verified,
        unreadable_comments=tally.unreadable_comments,
        foreign_comments=tally.foreign_comments,
        truncated_posts=tally.truncated_posts,
        truncated_comments=tally.truncated_comments,
    )
    return result, lost


async def _crawl(
    runtime: BrowserRuntime,
    ref: BrowserRef,
    run: ProbeRun,
    config: ProbeConfig,
    limits: Limits,
    on_group: Callable[[GroupResult], None] | None,
) -> ProbeRun:
    deadline = asyncio.timeout(limits.session_seconds)
    try:
        async with deadline:
            check = await check_session(runtime.get_context(ref))
    except Exception as error:  # noqa: BLE001 - a dead driver raises bare Exception
        status = "SESSION_CHECK_FAILED" if deadline.expired() else run.session_status
        return replace(run, session_status=status, error=describe_error(error))
    status = check.status
    groups: list[GroupResult] = []
    if status == "READY":
        for url in config.group_urls:
            result, lost = await _probe_group(runtime, ref, url, config, limits)
            groups.append(result)
            if on_group:
                on_group(result)
            if lost:
                status = lost
                break
    return replace(run, session_status=status, groups=tuple(groups))


async def run_probe(
    paths: Paths,
    config: ProbeConfig,
    *,
    limits: Limits = Limits(),
    on_group: Callable[[GroupResult], None] | None = None,
    on_result: Callable[[ProbeRun], object] | None = None,
) -> ProbeRun:
    """Crawl once, headless. A failure is part of the result, so that it gets logged.

    `on_result` gets the finished run before the browser is closed, because closing can hang.
    """
    run = empty_run("BROWSER_FAILED")
    runtime = BrowserRuntime(paths)
    ref = None
    try:
        try:
            ref = await runtime.open(PROFILE)
        except SessionBusyError as error:
            run = replace(run, session_status="BUSY", error=describe_error(error))
        except Exception as error:  # noqa: BLE001
            run = replace(run, error=describe_error(error))
        else:
            run = await _crawl(runtime, ref, run, config, limits, on_group)
        if on_result:
            on_result(run)
    finally:
        if ref is not None:
            # The result is complete; a browser that fails to close does not change it.
            with contextlib.suppress(Exception):
                await runtime.close(ref)
    return run
