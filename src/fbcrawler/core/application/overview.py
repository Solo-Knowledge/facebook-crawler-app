"""What needs the person, from the state of the app. Nothing is kept: a cause that is gone
leaves the list on the next read."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from fbcrawler.core.adapters.database.runs import RunView
from fbcrawler.core.adapters.database.targets import Target
from fbcrawler.core.adapters.database.work import Problem
from fbcrawler.core.application.sessions import SessionView
from fbcrawler.core.domain.results import RunResult

LOW_DISK_BYTES = 1_000_000_000

# Reasons that already show as a session or browser item.
_COVERED = frozenset({"LOGIN_REQUIRED", "CHALLENGED", "SESSION_MISSING", "BROWSER_FAILED"})
_FEED = "DISCOVER"
_BROWSER_FAILED = "BROWSER_FAILED"
WORKER = "Chạy ngầm"


@dataclass(frozen=True)
class Attention:
    code: str
    subject: str
    detail: str
    target_id: UUID | None = None  # the run id for RUN_FAILED


def _feed_failure(run: RunView | None) -> str | None:
    """The reason of a failed feed step, or None when the run has none."""
    if run is None:
        return None
    for step in run.steps:
        if step.kind == _FEED and step.result is RunResult.FAILED:
            return step.reason
    return None


def _any_step_reason(run: RunView | None, reason: str) -> bool:
    return run is not None and any(s.reason == reason for s in run.steps)


def attention(
    *,
    browser_path: str | None,
    problem: Problem | None,
    skipped: Collection[UUID],
    interrupted: Collection[UUID],
    worker_failure: str | None,
    sessions: Sequence[SessionView],
    targets: Sequence[Target],
    latest: Mapping[UUID, RunView],
    free_bytes: int,
) -> list[Attention]:
    enabled = [t for t in targets if t.enabled]
    items: list[Attention] = []
    if browser_path is None:
        items.append(
            Attention("BROWSER_NOT_SET", "Trình duyệt", "Chưa chọn trình duyệt để chạy nhóm")
        )
    by_browser = problem is not None and problem.code == _BROWSER_FAILED
    if by_browser or any(_any_step_reason(latest.get(t.id), _BROWSER_FAILED) for t in enabled):
        items.append(
            Attention("BROWSER_FAILED", "Trình duyệt", "Không mở được trình duyệt đã chọn")
        )
    if problem is not None and not by_browser:
        items.append(Attention("QUEUE_HALTED", WORKER, f"Chạy ngầm đã dừng: {problem.text}"))
    if worker_failure is not None:
        items.append(Attention("WORKER_FAILED", WORKER, worker_failure))
    for code, status, what in (
        ("SESSION_LOGIN", "LOGIN_REQUIRED", "cần đăng nhập lại"),
        ("SESSION_CHALLENGED", "CHALLENGED", "cần xác minh"),
    ):
        for s in sessions:
            if s.paused or s.status != status:
                continue
            used = sum(1 for t in enabled if t.session_id == s.id)
            items.append(Attention(code, s.name, f"Session {what}; {used} nhóm đang bật dùng nó"))
    known = {s.id for s in sessions}
    for t in enabled:
        if t.session_id is None or t.session_id not in known:
            items.append(Attention("GROUP_NO_SESSION", t.name, "Nhóm chưa có session", t.id))
    for t in enabled:
        if t.id in skipped:
            detail = "Không đọc được cấu hình của nhóm nên lượt vừa rồi bị bỏ qua; hãy chạy lại"
            items.append(Attention("GROUP_SKIPPED", t.name, detail, t.id))
    for t in enabled:
        if t.id in interrupted:
            detail = "Lượt chạy bị ngắt 3 lần liên tiếp nên app ngừng thử; hãy chạy lại"
            items.append(Attention("GROUP_INTERRUPTED", t.name, detail, t.id))
    for t in enabled:
        run = latest.get(t.id)
        reason = _feed_failure(run)
        if run is not None and reason is not None and reason not in _COVERED:
            items.append(Attention("RUN_FAILED", t.name, "Lượt chạy gần nhất bị lỗi", run.id))
    if free_bytes < LOW_DISK_BYTES:
        items.append(Attention("DISK_LOW", "Ổ đĩa", "Ổ đĩa chứa dữ liệu sắp đầy"))
    return items
