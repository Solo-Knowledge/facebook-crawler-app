"""Requests to visit a group, who holds each one, and the state of the background worker.

A hold is a lease: the worker renews it while it visits a group, and when it stops
renewing (crash, sleep, kill) the hold dies and the request waits again.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import (
    CrawlRun,
    CrawlTarget,
    TargetWork,
    WorkerState,
)
from fbcrawler.core.adapters.database.runs import close_open_runs
from fbcrawler.core.adapters.database.unit import transact

HOLD = timedelta(seconds=90)
MAX_INTERRUPTIONS = 3
_STATE_ID = 1
_MICROSECOND = timedelta(microseconds=1)


class HoldLostError(Exception):
    """The holder no longer holds the group, so it must write nothing more."""


@dataclass(frozen=True)
class Waiting:
    target_id: UUID
    session_id: UUID | None
    requested_at: datetime


@dataclass(frozen=True)
class Running:
    target_id: UUID
    run_id: UUID | None
    started_at: datetime
    progress: dict[str, object] | None
    stopping: bool


@dataclass(frozen=True)
class Problem:
    code: str  # BROWSER_FAILED | SETTINGS
    text: str


@dataclass(frozen=True)
class WorkSnapshot:
    running: tuple[Running, ...]
    waiting: tuple[Waiting, ...]
    paused: bool
    problem: Problem | None
    last_seen_at: datetime | None
    last_task_wake_at: datetime | None
    skipped: frozenset[UUID]
    interrupted: frozenset[UUID]  # given up after MAX_INTERRUPTIONS


@dataclass(frozen=True)
class Beat:
    held: bool
    stop: bool


class WorkRepository:
    """Every write takes the write lock first, so read-then-write in one job is atomic."""

    def __init__(self, factory: SessionFactory) -> None:
        self._factory = factory

    # App side

    async def request(self, target_ids: Sequence[UUID], now: datetime) -> int:
        """Ask for visits, in the given order; return how many groups were added."""
        return await self._write(lambda s: _request(s, target_ids, now))

    async def cancel(self, target_ids: Collection[UUID], now: datetime) -> int:
        """Remove the request of groups that wait; return how many. Held groups are not touched."""
        return await self._write(lambda s: _cancel(s, target_ids, now))

    async def stop(self, target_ids: Collection[UUID] | None, now: datetime) -> None:
        """Stop groups (None = all): waiting ones leave the queue, held ones are told to stop."""
        await self._write(lambda s: _stop(s, target_ids, now))

    async def set_paused(self, paused: bool) -> None:
        await self._write(lambda s: _set_paused(s, paused))

    async def snapshot(self, now: datetime) -> WorkSnapshot:
        return await transact(self._factory, lambda s: _snapshot(s, now), write=False)

    async def needs_worker(self, now: datetime) -> bool:
        return await transact(self._factory, lambda s: _needs_worker(s, now), write=False)

    # Worker side

    async def expire(self, now: datetime) -> int:
        """Close what dead holders left open; return how many runs were closed."""
        return await self._write(lambda s: _expire(s, now))

    async def claim(self, holder: UUID, target_id: UUID, now: datetime) -> bool:
        return await self._write(lambda s: _claim(s, holder, target_id, now))

    async def beat(
        self,
        holder: UUID,
        target_id: UUID,
        now: datetime,
        *,
        run_id: UUID | None,
        progress: dict[str, object] | None,
        renew: bool,
    ) -> Beat:
        """Record progress and, when `renew`, extend the hold; say whether to stop."""
        return await self._write(
            lambda s: _beat(s, holder, target_id, now, run_id, progress, renew)
        )

    async def finish(self, holder: UUID, target_id: UUID) -> None:
        await self._write(lambda s: _finish(s, holder, target_id))

    async def give_back(self, holder: UUID, target_id: UUID, now: datetime) -> None:
        await self._write(lambda s: _give_back(s, holder, target_id, now))

    async def skip(self, holder: UUID, target_id: UUID) -> None:
        await self._write(lambda s: _skip(s, holder, target_id))

    async def seen(self, now: datetime, *, by_task: bool = False) -> None:
        await self._write(lambda s: _seen(s, now, by_task))

    async def set_problem(self, problem: Problem | None) -> None:
        await self._write(lambda s: _set_problem(s, problem))

    def guard(
        self, holder: UUID, target_id: UUID, now: Callable[[], datetime]
    ) -> Callable[[Session], None]:
        """A check to run inside a write transaction: raise unless `holder` still holds."""

        def check(session: Session) -> None:
            row = session.get(TargetWork, target_id)
            if row is None or not _alive(row, now(), holder):
                raise HoldLostError

        return check

    async def _write[T](self, job: Callable[[Session], T]) -> T:
        return await transact(self._factory, job, write=True, guarded=False)


def _alive(row: TargetWork, now: datetime, holder: UUID | None = None) -> bool:
    """Held, not expired, and not further ahead than a hold can be (clock set back)."""
    if row.holder is None or row.hold_until is None:
        return False
    if holder is not None and row.holder != holder:
        return False
    return now < row.hold_until <= now + 2 * HOLD


def _state(session: Session) -> WorkerState:
    state = session.get(WorkerState, _STATE_ID)
    if state is None:
        state = WorkerState(id=_STATE_ID, paused=False)
        session.add(state)
    return state


def _set_paused(session: Session, paused: bool) -> None:
    _state(session).paused = paused


def _clear_hold(row: TargetWork) -> None:
    row.holder = None
    row.hold_until = None
    row.started_at = None
    row.run_id = None
    row.progress = None


def _request(session: Session, target_ids: Sequence[UUID], now: datetime) -> int:
    added = 0
    state = _state(session)
    state.problem_code = None
    state.problem_text = None
    for target_id in target_ids:
        if session.get(CrawlTarget, target_id) is None:
            continue
        row = session.get(TargetWork, target_id)
        if row is None:
            row = TargetWork(target_id=target_id)
            session.add(row)
        elif row.requested_at is not None or _alive(row, now):
            continue
        row.requested_at = now + added * _MICROSECOND
        row.stop_requested = False
        row.skipped = False
        row.interrupted_count = 0
        added += 1
    return added


def _cancel(session: Session, target_ids: Collection[UUID], now: datetime) -> int:
    count = 0
    for target_id in target_ids:
        row = session.get(TargetWork, target_id)
        if row is not None and row.requested_at is not None and not _alive(row, now):
            row.requested_at = None
            count += 1
    return count


def _stop(session: Session, target_ids: Collection[UUID] | None, now: datetime) -> None:
    query = select(TargetWork)
    if target_ids is not None:
        query = query.where(TargetWork.target_id.in_(list(target_ids)))
    for row in session.scalars(query):
        if _alive(row, now):
            row.stop_requested = True
        else:
            row.requested_at = None


def _snapshot(session: Session, now: datetime) -> WorkSnapshot:
    running: list[Running] = []
    waiting: list[Waiting] = []
    skipped: set[UUID] = set()
    interrupted: set[UUID] = set()
    rows = list(session.scalars(select(TargetWork)))
    sessions = {
        t.id: t.config.get("session_id")
        for t in session.scalars(select(CrawlTarget))
        if t.id in {r.target_id for r in rows}
    }
    for row in rows:
        if _alive(row, now):
            running.append(
                Running(
                    target_id=row.target_id,
                    run_id=row.run_id,
                    started_at=row.started_at or now,
                    progress=row.progress,
                    stopping=row.stop_requested,
                )
            )
        elif row.requested_at is not None:
            raw = sessions.get(row.target_id)
            waiting.append(
                Waiting(
                    target_id=row.target_id,
                    session_id=UUID(raw) if isinstance(raw, str) else None,
                    requested_at=row.requested_at,
                )
            )
        elif row.interrupted_count >= MAX_INTERRUPTIONS:
            interrupted.add(row.target_id)
        if row.skipped:
            skipped.add(row.target_id)
    waiting.sort(key=lambda w: (w.requested_at, str(w.target_id)))
    state = session.get(WorkerState, _STATE_ID)
    problem = None
    if state is not None and state.problem_code is not None:
        problem = Problem(state.problem_code, state.problem_text or "")
    return WorkSnapshot(
        running=tuple(sorted(running, key=lambda r: (r.started_at, str(r.target_id)))),
        waiting=tuple(waiting),
        paused=state.paused if state is not None else False,
        problem=problem,
        last_seen_at=state.last_seen_at if state is not None else None,
        last_task_wake_at=state.last_task_wake_at if state is not None else None,
        skipped=frozenset(skipped),
        interrupted=frozenset(interrupted),
    )


def _needs_worker(session: Session, now: datetime) -> bool:
    state = session.get(WorkerState, _STATE_ID)
    if state is not None and (state.paused or state.problem_code is not None):
        return False
    for row in session.scalars(select(TargetWork)):
        alive = _alive(row, now)
        if row.requested_at is not None and not alive:
            return True
        if row.holder is not None and not alive:
            return True
    return False


def _expire(session: Session, now: datetime) -> int:
    closed = 0
    dead = [r for r in session.scalars(select(TargetWork)) if r.holder is not None]
    dead = [r for r in dead if not _alive(r, now)]
    if dead:
        closed += close_open_runs(session, [r.target_id for r in dead], "WORKER_LOST", now)
    for row in dead:
        _clear_hold(row)
        row.interrupted_count += 1
        if row.stop_requested or row.interrupted_count >= MAX_INTERRUPTIONS:
            row.requested_at = None
        row.stop_requested = False
    session.flush()
    alive_targets = {r.target_id for r in session.scalars(select(TargetWork)) if _alive(r, now)}
    stale: set[UUID] = set()
    for summary in session.scalars(select(CrawlRun.summary).where(CrawlRun.finished_at.is_(None))):
        try:
            target = UUID(str(summary["target_id"]))
        except (KeyError, ValueError):
            continue
        if target not in alive_targets:
            stale.add(target)
    if stale:
        closed += close_open_runs(session, stale, "APP_CLOSED", now)
    return closed


def _claim(session: Session, holder: UUID, target_id: UUID, now: datetime) -> bool:
    state = session.get(WorkerState, _STATE_ID)
    if state is not None and state.paused:
        return False
    row = session.get(TargetWork, target_id)
    if row is None or row.requested_at is None or _alive(row, now):
        return False
    reason = "WORKER_LOST" if row.holder is not None else "APP_CLOSED"
    close_open_runs(session, [target_id], reason, now)
    row.holder = holder
    row.hold_until = now + HOLD
    row.started_at = now
    row.run_id = None
    row.progress = None
    row.stop_requested = False
    return True


def _beat(
    session: Session,
    holder: UUID,
    target_id: UUID,
    now: datetime,
    run_id: UUID | None,
    progress: dict[str, object] | None,
    renew: bool,
) -> Beat:
    row = session.get(TargetWork, target_id)
    if row is None or not _alive(row, now, holder):
        return Beat(held=False, stop=False)
    if run_id is not None:
        row.run_id = run_id
    if progress is not None:
        row.progress = progress
    if renew:
        row.hold_until = now + HOLD
    return Beat(held=True, stop=row.stop_requested)


def _held_by(session: Session, holder: UUID, target_id: UUID) -> TargetWork | None:
    row = session.get(TargetWork, target_id)
    return row if row is not None and row.holder == holder else None


def _finish(session: Session, holder: UUID, target_id: UUID) -> None:
    row = _held_by(session, holder, target_id)
    if row is None:
        return
    _clear_hold(row)
    row.requested_at = None
    row.stop_requested = False
    row.interrupted_count = 0


def _give_back(session: Session, holder: UUID, target_id: UUID, now: datetime) -> None:
    row = _held_by(session, holder, target_id)
    if row is None:
        return
    stopped = row.stop_requested
    close_open_runs(session, [target_id], "STOPPED_BY_USER" if stopped else "APP_CLOSED", now)
    _clear_hold(row)
    row.stop_requested = False
    if stopped:
        row.requested_at = None  # the person asked to stop: do not run it again


def _skip(session: Session, holder: UUID, target_id: UUID) -> None:
    row = _held_by(session, holder, target_id)
    if row is None:
        return
    _clear_hold(row)
    row.requested_at = None
    row.stop_requested = False
    row.skipped = True


def _seen(session: Session, now: datetime, by_task: bool) -> None:
    state = _state(session)
    state.last_seen_at = now
    if by_task:
        state.last_task_wake_at = now


def _set_problem(session: Session, problem: Problem | None) -> None:
    state = _state(session)
    state.problem_code = problem.code if problem is not None else None
    state.problem_text = problem.text[:500] if problem is not None else None
