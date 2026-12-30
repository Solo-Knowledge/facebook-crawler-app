"""Runs of one group and the steps in them, as the history screen shows them."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import CursorResult, delete, func, literal_column, select, update
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import CrawlAttempt, CrawlRun, CrawlTarget, Group
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.domain.results import RunResult

RUNNING = "RUNNING"
FINISHED = "FINISHED"
INSTALLATION = "local"


@dataclass(frozen=True)
class StepView:
    kind: str
    result: RunResult | None  # None while the step runs
    reason: str
    counts: dict[str, int]


@dataclass(frozen=True)
class RunView:
    id: UUID
    target_id: UUID
    group_name: str
    session_name: str
    started_at: datetime
    finished_at: datetime | None
    steps: tuple[StepView, ...]


class RunRepository:
    """Start and finish runs and steps. The result of a step lives on its attempt row."""

    def __init__(self, factory: SessionFactory) -> None:
        self._factory = factory

    async def start(
        self,
        target_id: UUID,
        session_id: UUID,
        limits: dict[str, object],
        *,
        session_name: str,
    ) -> UUID:
        """Open a run. The names of the group and session are kept, so history outlives them."""
        return await transact(
            self._factory,
            lambda s: _start(s, target_id, session_id, limits, session_name),
            write=True,
        )

    async def start_step(self, run_id: UUID, kind: str) -> UUID:
        return await transact(self._factory, lambda s: _start_step(s, run_id, kind), write=True)

    async def finish_step(
        self, attempt_id: UUID, result: RunResult, reason: str, counts: Mapping[str, int]
    ) -> None:
        await transact(
            self._factory,
            lambda s: _finish_step(s, attempt_id, result, reason, counts),
            write=True,
        )

    async def finish(self, run_id: UUID) -> None:
        await transact(self._factory, lambda s: _finish(s, run_id), write=True)

    async def interrupt_unfinished(self) -> int:
        """Close what a crash or shutdown left open; return how many runs that was."""
        now = datetime.now(UTC)
        return await transact(
            self._factory, lambda s: close_open_runs(s, None, "APP_CLOSED", now), write=True
        )

    async def check_hold(self) -> None:
        """Run the active write guard, if any, without writing anything."""
        await transact(self._factory, lambda _s: None, write=True)

    async def discard(self, run_id: UUID) -> None:
        """Delete a run and its steps."""
        await transact(self._factory, lambda s: _discard(s, run_id), write=True)

    async def list(self, limit: int = 100) -> list[RunView]:
        return await transact(self._factory, lambda s: _views(s, None, limit), write=False)

    async def latest_finished(self) -> dict[UUID, RunView]:
        """The newest finished run of every group; interrupted runs are not finished."""
        return await transact(self._factory, _latest_finished, write=False)

    async def any_finished_step(self, kind: str, results: Collection[RunResult]) -> bool:
        """Whether any finished run, however old, has a step of `kind` with one of `results`."""
        query = (
            select(CrawlAttempt.id)
            .join(CrawlRun, CrawlRun.id == CrawlAttempt.run_id)
            .where(
                CrawlRun.finished_at.is_not(None),
                CrawlAttempt.work_kind == kind,
                CrawlAttempt.runtime_status.in_([r.value for r in results]),
            )
            .limit(1)
        )
        return await transact(self._factory, lambda s: s.scalar(query) is not None, write=False)

    async def get(self, run_id: UUID) -> RunView | None:
        found = await transact(self._factory, lambda s: _views(s, run_id, 1), write=False)
        return found[0] if found else None


def _start(
    session: Session,
    target_id: UUID,
    session_id: UUID,
    limits: dict[str, object],
    session_name: str,
) -> UUID:
    group = session.execute(
        select(Group.name)
        .join(CrawlTarget, CrawlTarget.group_id == Group.id)
        .where(CrawlTarget.id == target_id)
    ).scalar_one()
    run_id = uuid4()
    session.add(
        CrawlRun(
            id=run_id,
            installation_id=INSTALLATION,
            command="crawl",
            effective_config=dict(limits),
            runtime_status=RUNNING,
            started_at=datetime.now(UTC),
            summary={
                "target_id": str(target_id),
                "session_id": str(session_id),
                "session_name": session_name,
                "group_name": group,
            },
        )
    )
    return run_id


def _start_step(session: Session, run_id: UUID, kind: str) -> UUID:
    run = session.get(CrawlRun, run_id)
    if run is None:
        raise LookupError("run not found")
    target_id = UUID(str(run.summary["target_id"]))
    number = session.scalar(
        select(func.count())
        .select_from(CrawlAttempt)
        .where(
            CrawlAttempt.run_id == run_id,
            CrawlAttempt.target_id == target_id,
            CrawlAttempt.work_kind == kind,
        )
    )
    attempt_id = uuid4()
    session.add(
        CrawlAttempt(
            id=attempt_id,
            run_id=run_id,
            target_id=target_id,
            attempt_number=(number or 0) + 1,
            profile_reference=str(run.summary["session_id"]),
            work_kind=kind,
            runtime_status=RUNNING,
            started_at=datetime.now(UTC),
        )
    )
    return attempt_id


def _finish_step(
    session: Session,
    attempt_id: UUID,
    result: RunResult,
    reason: str,
    counts: Mapping[str, int],
) -> None:
    attempt = session.get(CrawlAttempt, attempt_id)
    if attempt is None:
        raise LookupError("step not found")
    attempt.runtime_status = result.value
    attempt.error_code = reason or None
    attempt.metrics = dict(counts)
    attempt.finished_at = datetime.now(UTC)


def _finish(session: Session, run_id: UUID) -> None:
    run = session.get(CrawlRun, run_id)
    if run is None:
        raise LookupError("run not found")
    run.runtime_status = FINISHED
    run.finished_at = datetime.now(UTC)


def close_open_runs(
    session: Session, target_ids: Collection[UUID] | None, reason: str, now: datetime
) -> int:
    """Close the open runs of `target_ids` (None = every group) as interrupted.

    Return how many runs that was. Steps still open get the same result and `reason`.
    """
    open_runs = select(CrawlRun.id).where(CrawlRun.finished_at.is_(None))
    if target_ids is not None:
        if not target_ids:
            return 0
        wanted = [str(t) for t in target_ids]
        open_runs = open_runs.where(
            CrawlRun.summary["target_id"].as_string().in_(wanted)
            | CrawlRun.id.in_(
                select(CrawlAttempt.run_id).where(CrawlAttempt.target_id.in_(list(target_ids)))
            )
        )
    ids = list(session.scalars(open_runs))
    if not ids:
        return 0
    session.execute(
        update(CrawlAttempt)
        .where(CrawlAttempt.run_id.in_(ids), CrawlAttempt.finished_at.is_(None))
        .values(runtime_status=RunResult.INTERRUPTED.value, error_code=reason, finished_at=now)
    )
    runs = session.execute(
        update(CrawlRun)
        .where(CrawlRun.id.in_(ids))
        .values(runtime_status=RunResult.INTERRUPTED.value, finished_at=now)
    )
    return int(cast("CursorResult[Any]", runs).rowcount)


def _discard(session: Session, run_id: UUID) -> None:
    session.execute(delete(CrawlAttempt).where(CrawlAttempt.run_id == run_id))
    session.execute(delete(CrawlRun).where(CrawlRun.id == run_id))


def _result_of(status: str) -> RunResult | None:
    try:
        return RunResult(status)
    except ValueError:
        return None  # still running


def _latest_finished(session: Session) -> dict[UUID, RunView]:
    newest: dict[UUID, UUID] = {}
    rows = session.execute(
        select(CrawlRun.id, CrawlRun.summary)
        .where(CrawlRun.runtime_status == FINISHED)
        .order_by(CrawlRun.started_at.desc(), literal_column("crawl_runs.rowid").desc())
    )
    for run_id, summary in rows:
        newest.setdefault(UUID(str(summary["target_id"])), run_id)
    found = _views(session, None, len(newest), set(newest.values()))
    return {view.target_id: view for view in found}


def _views(
    session: Session, run_id: UUID | None, limit: int, only: set[UUID] | None = None
) -> list[RunView]:
    query = (
        select(CrawlRun)
        .order_by(CrawlRun.started_at.desc(), literal_column("crawl_runs.rowid").desc())
        .limit(limit)
    )
    if run_id is not None:
        query = query.where(CrawlRun.id == run_id)
    if only is not None:
        query = query.where(CrawlRun.id.in_(only))
    views = []
    for run in session.scalars(query):
        attempts = session.scalars(
            select(CrawlAttempt)
            .where(CrawlAttempt.run_id == run.id)
            .order_by(CrawlAttempt.started_at, literal_column("crawl_attempts.rowid"))
        )
        steps = tuple(
            StepView(
                kind=attempt.work_kind,
                result=_result_of(attempt.runtime_status),
                reason=attempt.error_code or "",
                counts={key: int(cast("int", value)) for key, value in attempt.metrics.items()},
            )
            for attempt in attempts
        )
        summary = run.summary
        views.append(
            RunView(
                id=run.id,
                target_id=UUID(str(summary["target_id"])),
                group_name=str(summary.get("group_name", "")),
                session_name=str(summary.get("session_name", "")),
                started_at=run.started_at,
                finished_at=run.finished_at,
                steps=steps,
            )
        )
    return views
