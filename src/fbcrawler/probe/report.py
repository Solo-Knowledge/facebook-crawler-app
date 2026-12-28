"""The log of probe runs and what it says. It holds counters only, never crawled content."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from fbcrawler.core.config.redaction import redact

_GOOD_OUTCOMES = ("COMPLETE", "PARTIAL")
# The boot time is computed from the clock, so one boot can give ids a little apart.
_SAME_BOOT = timedelta(minutes=2)
_RECENT_RUNS = 10
_TOP_REASONS = 5
_ERROR_CHARS = 200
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


@dataclass(frozen=True)
class ProbeRun:
    """One probe run, one line of the log."""

    started_at: str  # UTC ISO 8601
    session_status: str
    windows_session_id: int | None  # 0 means no desktop
    boot_id: str
    groups: tuple[GroupResult, ...]
    error: str | None = None  # redacted


def describe_error(error: BaseException) -> str:
    """Name an error in one short line without secrets or the name of the Windows user."""
    lines = str(error).strip().splitlines()
    message = lines[0] if lines else ""
    home = str(Path.home())
    if len(home) > 3:
        message = message.replace(home, "~")
    message = redact(_USER_FOLDER.sub(r"\1***", message))[:_ERROR_CHARS]
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _group_problems(group: GroupResult) -> list[str]:
    problems = []
    if group.feed_outcome not in _GOOD_OUTCOMES:
        problems.append(f"feed {group.feed_outcome} ({group.feed_stop_reason})")
    if group.posts_seen <= 0:
        problems.append("không có bài nào")
    if not any(outcome in _GOOD_OUTCOMES for outcome in group.comment_outcomes):
        problems.append("không đọc được bình luận")
    return problems


def is_good(run: ProbeRun) -> bool:
    """Whether the session worked and every group gave posts and comments."""
    return (
        run.session_status == "READY"
        and bool(run.groups)
        and not any(_group_problems(group) for group in run.groups)
    )


def append_run(path: Path, run: ProbeRun) -> None:
    """Add the run as one JSON line and force it to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(asdict(run), ensure_ascii=False) + "\n"
    with path.open("a+b") as file:
        # A line torn by a power cut must not swallow this one.
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                line = "\n" + line
        file.write(line.encode("utf-8", errors="replace"))
        file.flush()
        os.fsync(file.fileno())


def _parse(line: bytes) -> ProbeRun | None:
    """Return the run written on the line, if the line holds one."""
    try:
        data = json.loads(line.decode("utf-8"))
        groups = tuple(
            GroupResult(**{**group, "comment_outcomes": tuple(group["comment_outcomes"])})
            for group in data["groups"]
        )
        run = ProbeRun(**{**data, "groups": groups})
    except (ValueError, TypeError, KeyError):
        return None
    valid = (
        isinstance(run.started_at, str)
        and isinstance(run.session_status, str)
        and isinstance(run.windows_session_id, int | None)
        and isinstance(run.boot_id, str)
        and isinstance(run.error, str | None)
        and all(
            isinstance(group.posts_seen, int) and isinstance(group.comments_seen, int)
            for group in run.groups
        )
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
    for time in sorted({time for time in times if time is not None}):
        if previous is not None and time - previous > _SAME_BOOT:
            number += 1
        numbers[time] = number
        previous = time
    return [None if time is None else numbers[time] for time in times]


def _reasons(run: ProbeRun) -> list[str]:
    if run.session_status != "READY" or not run.groups:
        return [f"{run.session_status}: {run.error}" if run.error else run.session_status]
    return [
        f"{group.group}: {problem}" for group in run.groups for problem in _group_problems(group)
    ]


def _line(run: ProbeRun) -> str:
    if run.windows_session_id is None:
        desktop = "không rõ phiên"
    else:
        desktop = "không màn hình" if run.windows_session_id == 0 else "có màn hình"
    groups = "; ".join(
        f"{group.group}: {group.posts_seen} bài, {group.comments_seen} bình luận"
        for group in run.groups
    )
    verdict = "tốt" if is_good(run) else "không tốt"
    return f"  {run.started_at}  {desktop}  {run.session_status}  {verdict}  {groups}".rstrip()


def _table(runs: list[ProbeRun]) -> list[str]:
    boots = _boot_numbers(runs)
    good = sum(is_good(run) for run in runs)
    background = [run for run in runs if run.windows_session_id == 0]
    good_background = sum(is_good(run) for run in background)
    share = f" ({good_background / len(background):.1%})" if background else ""
    first_boot = next((boot for boot in boots if boot is not None), None)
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
        f"Lượt không có màn hình: {len(background)}, trong đó tốt: {good_background}{share}",
        f"Số lần khởi động máy: {len({boot for boot in boots if boot is not None})}",
        "Có lượt tốt không màn hình sau khi khởi động lại: " + ("có" if after_reboot else "chưa"),
        f"Trạng thái phiên ở lượt cuối: {runs[-1].session_status}",
    ]
    reasons = Counter(reason for run in runs if not is_good(run) for reason in _reasons(run))
    if reasons:
        lines.append("Lý do thất bại thường gặp:")
        lines += [f"- {count} × {reason}" for reason, count in reasons.most_common(_TOP_REASONS)]
    lines.append(f"{min(len(runs), _RECENT_RUNS)} lượt gần nhất (giờ UTC):")
    lines += [_line(run) for run in runs[-_RECENT_RUNS:]]
    return lines


def summarize(path: Path) -> str:
    """Return the report of the log, which may be missing or partly damaged."""
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        content = b""
    parsed = [_parse(line) for line in content.split(b"\n") if line.strip()]
    runs = [run for run in parsed if run is not None]
    lines = _table(runs) if runs else ["Chưa có lượt nào được ghi."]
    if skipped := len(parsed) - len(runs):
        lines.append(f"Bỏ qua {skipped} dòng hỏng trong tệp ghi.")
    return "\n".join(lines)
