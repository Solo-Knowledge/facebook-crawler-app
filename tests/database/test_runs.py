"""Runs and their steps: start, finish, interrupt and read back."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.runs import RunRepository, close_open_runs
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.results import RunResult


async def one_target(
    database: SessionFactory, name: str = "Nhóm A"
) -> tuple[RunRepository, object]:
    targets = TargetRepository(database)
    await targets.add(
        [GroupInfo(name.lower(), name, "https://www.facebook.com/groups/x/")], uuid4()
    )
    [target] = [t for t in await targets.list() if t.name == name]
    return RunRepository(database), target


async def test_run_with_two_steps(database: SessionFactory) -> None:
    runs, target = await one_target(database)
    session_id = uuid4()
    run_id = await runs.start(target.id, session_id, {"max_posts": 5}, session_name="Tài khoản 1")  # type: ignore[attr-defined]
    view = await runs.get(run_id)
    assert view is not None
    assert (view.group_name, view.session_name) == ("Nhóm A", "Tài khoản 1")
    assert view.finished_at is None
    assert view.steps == ()

    discover = await runs.start_step(run_id, "DISCOVER")
    running = await runs.get(run_id)
    assert running is not None
    assert [(s.kind, s.result) for s in running.steps] == [("DISCOVER", None)]

    counts = {"new": 2, "changed": 1, "unchanged": 0}
    await runs.finish_step(discover, RunResult.FIRST, "EXHAUSTED", counts)
    comments = await runs.start_step(run_id, "COMMENTS")
    await runs.finish_step(comments, RunResult.PARTIAL, "COMMENT_BUDGET", {"comments": 7})
    await runs.finish(run_id)

    done = await runs.get(run_id)
    assert done is not None
    assert done.finished_at is not None
    assert done.target_id == target.id  # type: ignore[attr-defined]
    first, second = done.steps
    assert (first.kind, first.result, first.reason, first.counts) == (
        "DISCOVER",
        RunResult.FIRST,
        "EXHAUSTED",
        counts,
    )
    assert (second.kind, second.result, second.counts) == (
        "COMMENTS",
        RunResult.PARTIAL,
        {"comments": 7},
    )
    assert await runs.get(uuid4()) is None


async def test_session_name_survives_without_the_session(database: SessionFactory) -> None:
    runs, target = await one_target(database)
    run_id = await runs.start(target.id, uuid4(), {}, session_name="Tài khoản 1")  # type: ignore[attr-defined]
    await TargetRepository(database).unassign_session(uuid4())
    view = await runs.get(run_id)
    assert view is not None
    assert view.session_name == "Tài khoản 1"


async def test_list_is_newest_first_and_limited(database: SessionFactory) -> None:
    runs, target = await one_target(database)
    ids = [await runs.start(target.id, uuid4(), {}, session_name="Tài khoản") for _ in range(3)]  # type: ignore[attr-defined]
    assert [v.id for v in await runs.list()] == ids[::-1]
    assert [v.id for v in await runs.list(limit=2)] == ids[:0:-1]


async def close_all(database: SessionFactory) -> int:
    now = datetime.now(UTC)
    return await transact(
        database, lambda s: close_open_runs(s, None, "APP_CLOSED", now), write=True
    )


async def test_close_open_runs(database: SessionFactory) -> None:
    runs, target = await one_target(database)
    finished = await runs.start(target.id, uuid4(), {}, session_name="Tài khoản")  # type: ignore[attr-defined]
    step = await runs.start_step(finished, "DISCOVER")
    await runs.finish_step(step, RunResult.COMPLETE, "EXHAUSTED", {})
    await runs.finish(finished)
    before = await runs.get(finished)

    cut = await runs.start(target.id, uuid4(), {}, session_name="Tài khoản")  # type: ignore[attr-defined]
    await runs.start_step(cut, "DISCOVER")
    assert await close_all(database) == 1

    after = await runs.get(cut)
    assert after is not None
    assert after.finished_at is not None
    assert [s.result for s in after.steps] == [RunResult.INTERRUPTED]
    assert after.steps[0].reason == "APP_CLOSED"
    assert await runs.get(finished) == before
    assert await close_all(database) == 0
