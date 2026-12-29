"""The log of probe runs and what it says. It holds counters only, never crawled content."""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO

from fbcrawler.core.config.redaction import redact

_GOOD_OUTCOMES = ("COMPLETE", "PARTIAL")
# The boot time is computed from the clock, so one boot can give ids a little apart.
_SAME_BOOT = timedelta(minutes=2)
_RECENT_RUNS = 10
_TOP_REASONS = 5
_ERROR_CHARS = 200
# Lines of a browser launch log that say why it died, one of each kind.
_TELLING_LINES = (re.compile(r"\[err\]"), re.compile(r"(?i)exit ?code"))
_OPEN_ATTEMPTS = 3
_OPEN_RETRY_SECONDS = 0.5
# Longer than a write that has to retry; a log stuck longer is not going to be written.
_LOCK_WAIT_SECONDS = 10.0
_USER_FOLDER = re.compile(r"(?i)([\\/]+(?:users|home)[\\/]+)[^\\/\n'\"]+")


class InputError(ValueError):
    """Something the operator can fix; the message is shown to them as it is."""


@dataclass(frozen=True)
class GroupResult:
    """Counters of one group in one run."""

    group: str  # id or slug from the URL
    feed_outcome: str
    feed_stop_reason: str
    posts_seen: int
    posts_with_content: int
    posts_with_time: int
    comment_outcomes: tuple[str, ...]
    comments_seen: int
    seconds: float
    comment_stop_reasons: tuple[str, ...] = ()  # fixed codes, one per comment read
    unreadable_posts: int = 0
    has_pinned_posts: bool = False
    feed_mode_verified: bool | None = None  # None if the feed gave no result
    unreadable_comments: int = 0
    foreign_comments: int = 0
    truncated_posts: int = 0  # some of the text could not be unfolded
    truncated_comments: int = 0


@dataclass(frozen=True)
class ProbeRun:
    """One probe run, one line of the log."""

    started_at: str  # UTC ISO 8601
    session_status: str
    windows_session_id: int | None  # 0 means no desktop
    boot_id: str
    groups: tuple[GroupResult, ...]
    error: str | None = None  # redacted


def _clean(line: str) -> str:
    """Return the line without secrets or the name of the Windows user, cut short."""
    home = str(Path.home())
    if len(home) > 3:
        line = line.replace(home, "~")
    return redact(_USER_FOLDER.sub(r"\1***", line.strip()))[:_ERROR_CHARS]


def describe_error(error: BaseException) -> str:
    """Name an error in one short line without secrets or the name of the Windows user."""
    lines = str(error).strip().splitlines()
    parts = lines[:1]
    for telling in _TELLING_LINES:
        parts += next(([line] for line in lines[1:] if telling.search(line)), [])
    message = " | ".join(_clean(part) for part in parts)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _group_problems(group: GroupResult) -> list[str]:
    problems = []
    if group.feed_outcome not in _GOOD_OUTCOMES:
        problems.append(f"feed {group.feed_outcome} ({group.feed_stop_reason})")
    if group.posts_seen <= 0:
        problems.append("không có bài nào")
    if not any(outcome in _GOOD_OUTCOMES for outcome in group.comment_outcomes):
        codes = ", ".join(dict.fromkeys(group.comment_stop_reasons))
        problems.append("không đọc được bình luận" + (f" ({codes})" if codes else ""))
    return problems


def is_good(run: ProbeRun) -> bool:
    """Whether the session worked and every group gave posts and comments."""
    return (
        run.session_status == "READY"
        and bool(run.groups)
        and not any(_group_problems(group) for group in run.groups)
    )


def _spare(path: Path) -> Path:
    """Return the file used when the log itself cannot be opened."""
    return path.with_name(f"{path.stem}-2{path.suffix}")


def _open_log(path: Path) -> tuple[BinaryIO, bool]:
    """Open for appending and say whether the last line is torn."""
    file = path.open("a+b")
    try:
        torn = False
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            torn = file.read(1) != b"\n"
    except OSError:
        file.close()
        raise
    return file, torn


def append_run(path: Path, run: ProbeRun) -> Path:
    """Add the run as one JSON line, force it to disk and return the file written.

    Another program may hold the log, so after a few attempts a second file is used.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(_OPEN_ATTEMPTS):
        try:
            file, torn = _open_log(path)
            break
        except OSError:
            time.sleep(_OPEN_RETRY_SECONDS)
    else:
        path = _spare(path)
        file, torn = _open_log(path)
    line = json.dumps(asdict(run), ensure_ascii=False) + "\n"
    # A line torn by a power cut must not swallow this one.
    if torn:
        line = "\n" + line
    with file:
        file.write(line.encode("utf-8", errors="replace"))
        file.flush()
        # The line is in the file now; failing here must not get it written a second time.
        with contextlib.suppress(OSError):
            os.fsync(file.fileno())
    return path


class RunRecorder:
    """Writes exactly one line for a run, whether it ends by itself or has to be given up."""

    def __init__(self, path: Path, hung: ProbeRun) -> None:
        """`hung` is the line to write, with the groups finished, if the run never ends."""
        self.path = path
        self.written: ProbeRun | None = None
        self._hung = hung
        # The time limit fires on a thread of its own.
        self._lock = threading.Lock()

    def add_group(self, group: GroupResult) -> None:
        """Remember a finished group."""
        with self._lock:
            self._hung = replace(self._hung, groups=(*self._hung.groups, group))

    def write(self, run: ProbeRun) -> ProbeRun:
        """Write the run unless a line is already there, and return the one that is."""
        with self._lock:
            return self._write(run)

    def hang(self) -> ProbeRun | None:
        """Give the run up, unless it has been written already.

        None if another thread is stuck writing the log: the program still has to end.
        """
        if not self._lock.acquire(timeout=_LOCK_WAIT_SECONDS):
            return None
        try:
            return self._write(self._hung)
        finally:
            self._lock.release()

    def _write(self, run: ProbeRun) -> ProbeRun:
        if self.written is None:
            self.path = append_run(self.path, run)
            self.written = run
        return self.written


def _parse_group(data: dict[str, object]) -> GroupResult:
    lists = ("comment_outcomes", "comment_stop_reasons")
    group = GroupResult(**{**data, **{name: tuple(data[name]) for name in lists if name in data}})  # type: ignore[arg-type]
    counters = (
        group.posts_seen,
        group.posts_with_content,
        group.posts_with_time,
        group.comments_seen,
        group.unreadable_posts,
        group.unreadable_comments,
        group.foreign_comments,
        group.truncated_posts,
        group.truncated_comments,
        group.has_pinned_posts,
    )
    texts = (*group.comment_outcomes, *group.comment_stop_reasons)
    if not all(isinstance(value, int) for value in counters):
        raise TypeError("counters")
    if not isinstance(group.feed_mode_verified, bool | None):
        raise TypeError("feed_mode_verified")
    if not all(isinstance(value, str) for value in texts):
        raise TypeError("outcomes")
    return group


def _parse(line: bytes) -> ProbeRun | None:
    """Return the run written on the line, if the line holds one."""
    try:
        data = json.loads(line.decode("utf-8"))
        groups = tuple(_parse_group(group) for group in data["groups"])
        run = ProbeRun(**{**data, "groups": groups})
        started = datetime.fromisoformat(run.started_at)
    except (ValueError, TypeError, KeyError):
        return None
    valid = (
        started.tzinfo is not None
        and isinstance(run.session_status, str)
        and isinstance(run.windows_session_id, int | None)
        and isinstance(run.boot_id, str)
        and isinstance(run.error, str | None)
    )
    return run if valid else None


def _boot_numbers(runs: list[ProbeRun]) -> list[int | None]:
    """Number the boot of each run in time order; None where the boot is unknown."""
    times: list[datetime | None] = []
    for run in runs:
        try:
            times.append(datetime.fromisoformat(run.boot_id))
        except ValueError:
            times.append(None)
    numbers: dict[datetime, int] = {}
    number, previous = 0, None
    for boot_time in sorted({value for value in times if value is not None}):
        if previous is not None and boot_time - previous > _SAME_BOOT:
            number += 1
        numbers[boot_time] = number
        previous = boot_time
    return [None if value is None else numbers[value] for value in times]


def _reasons(run: ProbeRun) -> list[str]:
    if run.session_status != "READY" or not run.groups:
        return [f"{run.session_status}: {run.error}" if run.error else run.session_status]
    return [
        f"{group.group}: {problem}" for group in run.groups for problem in _group_problems(group)
    ]


def _local(moment: datetime) -> str:
    return moment.astimezone().isoformat(sep=" ", timespec="seconds")


def _losses(group: GroupResult) -> str:
    """Say what the group showed but could not be read, if anything."""
    losses = (
        (group.unreadable_posts, "bài không đọc được"),
        (group.truncated_posts, "bài bị cắt chữ"),
        (group.unreadable_comments, "bình luận không đọc được"),
        (group.truncated_comments, "bình luận bị cắt chữ"),
    )
    return "".join(f", {count} {what}" for count, what in losses if count > 0)


def _line(run: ProbeRun) -> str:
    if run.windows_session_id is None:
        desktop = "không rõ phiên"
    else:
        desktop = "không màn hình" if run.windows_session_id == 0 else "có màn hình"
    groups = "; ".join(
        f"{group.group}: {group.posts_seen} bài ({group.posts_with_content} có nội dung, "
        f"{group.posts_with_time} có thời gian), {group.comments_seen} bình luận{_losses(group)}"
        for group in run.groups
    )
    verdict = "tốt" if is_good(run) else "không tốt"
    started = _local(datetime.fromisoformat(run.started_at))
    return f"  {started}  {desktop}  {run.session_status}  {verdict}  {groups}".rstrip()


def _is_weak(run: ProbeRun) -> bool:
    """Whether a good run read so little that its pages deserve a look."""
    return any(not group.posts_with_content or not group.comments_seen for group in run.groups)


def _is_unsorted(group: GroupResult) -> bool:
    """Whether the feed was read in an order that could not be verified.

    A feed that failed on the way, as after a logout, may never have got to sorting.
    """
    got_there = group.feed_outcome != "FAILED" or group.feed_stop_reason == "ZERO_POSTS_EXTRACTED"
    return group.feed_mode_verified is False and got_there


def _table(
    runs: list[ProbeRun], boots: list[int | None], first_boot: int | None, *, every_run: bool
) -> list[str]:
    """Report the runs; `first_boot` is that of the whole log, of which they may be a part."""
    good = sum(is_good(run) for run in runs)
    background = [run for run in runs if run.windows_session_id == 0]
    good_background = sum(is_good(run) for run in background)
    share = f" ({good_background / len(background):.1%})" if background else ""
    unsorted = sum(any(_is_unsorted(group) for group in run.groups) for run in runs)
    after_reboot = any(
        boot is not None
        and first_boot is not None
        and boot > first_boot
        and run.windows_session_id == 0
        and is_good(run)
        for run, boot in zip(runs, boots, strict=True)
    )
    lines = [
        f"Tổng số lượt: {len(runs)}",
        f"Lượt tốt: {good}",
        (
            "Lượt tốt nhưng bằng chứng yếu (nhóm 0 bài có nội dung hoặc 0 bình luận): "
            f"{sum(is_good(run) and _is_weak(run) for run in runs)}"
        ),
        f"Lượt có nhóm không xác nhận được thứ tự sắp xếp bài: {unsorted}",
        f"Lượt không có màn hình: {len(background)}, trong đó tốt: {good_background}{share}",
        f"Số lần khởi động máy: {len({boot for boot in boots if boot is not None})}",
        "Có lượt tốt không màn hình sau khi khởi động lại: " + ("có" if after_reboot else "chưa"),
        f"Trạng thái phiên ở lượt cuối: {runs[-1].session_status}",
    ]
    reasons = Counter(reason for run in runs if not is_good(run) for reason in _reasons(run))
    if reasons:
        lines.append("Lý do thất bại thường gặp:")
        lines += [f"- {count} × {reason}" for reason, count in reasons.most_common(_TOP_REASONS)]
    listed = runs if every_run else runs[-_RECENT_RUNS:]
    title = "trong khoảng" if every_run else "gần nhất"
    lines.append(f"{len(listed)} lượt {title} (giờ của máy này):")
    lines += [_line(run) for run in listed]
    return lines


def _window_line(since: datetime | None, until: datetime | None, left_out: int) -> str:
    bounds = []
    if since:
        bounds.append(f"từ {since.astimezone():%Y-%m-%d %H:%M}")
    if until:
        bounds.append(f"{'đến ' if since else ''}trước {until.astimezone():%Y-%m-%d %H:%M}")
    offset = (since or until or datetime.now()).astimezone().isoformat()[-6:]
    return (
        f"Chỉ tính các lượt {' '.join(bounds)} (giờ của máy này, UTC{offset}). "
        f"Không tính {left_out} lượt ngoài khoảng này."
    )


def summarize(path: Path, since: datetime | None = None, until: datetime | None = None) -> str:
    """Return the report of the log, which may be missing or partly damaged.

    With `since` or `until`, only runs started in [since, until) are counted, and all of
    them are listed. Both carry a time zone.
    """
    parsed: list[ProbeRun | None] = []
    unreadable = []
    for file in (path, _spare(path)):
        try:
            content = file.read_bytes()
        except FileNotFoundError:
            continue
        except OSError:
            unreadable.append(f"Không đọc được tệp {file.name}, hãy đóng chương trình đang mở nó.")
            continue
        parsed += [_parse(line) for line in content.split(b"\n") if line.strip()]
    runs = sorted((run for run in parsed if run is not None), key=lambda run: run.started_at)
    # Boots are numbered over the whole log, so that a window keeps sight of a reboot.
    boots = _boot_numbers(runs)
    first_boot = next((boot for boot in boots if boot is not None), None)
    windowed = since is not None or until is not None
    counted = []
    for run, boot in zip(runs, boots, strict=True):
        started = datetime.fromisoformat(run.started_at)
        if (since is None or started >= since) and (until is None or started < until):
            counted.append((run, boot))
    lines = [_window_line(since, until, len(runs) - len(counted))] if windowed else []
    if counted:
        lines += _table(
            [run for run, _ in counted],
            [boot for _, boot in counted],
            first_boot,
            every_run=windowed,
        )
    elif runs:
        lines.append("Không có lượt nào trong khoảng này.")
    else:
        lines.append("Chưa có lượt nào được ghi.")
    if skipped := len(parsed) - len(runs):
        lines.append(f"Bỏ qua {skipped} dòng hỏng trong tệp ghi.")
    return "\n".join(lines + unreadable)
