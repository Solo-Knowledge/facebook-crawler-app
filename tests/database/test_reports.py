"""Report figures over rows inserted with fixed times; no clock is read."""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import (
    Comment,
    CrawlAttempt,
    CrawlRun,
    CrawlTarget,
    Group,
    Post,
    PostObservation,
)
from fbcrawler.core.adapters.database.reports import ReportRepository
from fbcrawler.core.domain.report_days import day_of

ZERO = "00000000-0000-0000-0000-000000000000"
D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


def utc(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


class Seed:
    def __init__(self, database: SessionFactory) -> None:
        self.database = database

    def target(self, name: str, *, removed: bool = False) -> UUID:
        group_id, target_id = uuid4(), uuid4()
        with self.database.begin() as s:
            s.add(
                Group(
                    id=group_id,
                    external_group_id=f"x-{group_id}",
                    name=name,
                    canonical_url="https://example.invalid/g",
                    first_seen_at=utc(1, 0),
                    last_seen_at=utc(1, 0),
                )
            )
            s.flush()
            s.add(
                CrawlTarget(
                    id=target_id, group_id=group_id, removed_at=utc(2, 0) if removed else None
                )
            )
        return target_id

    def post(self, target_id: UUID, first_seen: datetime) -> UUID:
        post_id = uuid4()
        with self.database.begin() as s:
            group_id = s.get(CrawlTarget, target_id).group_id  # type: ignore[union-attr]
            s.add(
                Post(
                    id=post_id,
                    group_id=group_id,
                    external_post_id=str(post_id),
                    permalink="https://example.invalid/p",
                    time_confidence="UNKNOWN",
                    first_seen_at=first_seen,
                    last_seen_at=first_seen,
                )
            )
        return post_id

    def comment(self, post_id: UUID, first_seen: datetime) -> None:
        with self.database.begin() as s:
            s.add(
                Comment(
                    id=uuid4(),
                    post_id=post_id,
                    external_comment_id=str(uuid4()),
                    id_confidence="HIGH",
                    time_confidence="UNKNOWN",
                    first_seen_at=first_seen,
                    last_seen_at=first_seen,
                )
            )

    def run(
        self,
        target_id: UUID,
        session: str,
        started: datetime,
        *,
        name: str = "",
        status: str = "FINISHED",
        seconds: int | None = 60,
        feed: tuple[str, str | None] | None = ("COMPLETE", "EXHAUSTED"),
        comments: str | None = None,
    ) -> UUID:
        run_id = uuid4()
        finished = None if seconds is None else started + timedelta(seconds=seconds)
        with self.database.begin() as s:
            s.add(
                CrawlRun(
                    id=run_id,
                    installation_id="t",
                    command="crawl",
                    runtime_status=status,
                    started_at=started,
                    finished_at=finished,
                    summary={
                        "target_id": str(target_id),
                        "session_id": session,
                        "session_name": name,
                    },
                )
            )
            s.flush()
            for kind, result, reason in (
                ("DISCOVER", feed[0] if feed else None, feed[1] if feed else None),
                ("COMMENTS", comments, None),
            ):
                if result is None and not (kind == "DISCOVER" and feed):
                    continue
                s.add(
                    CrawlAttempt(
                        id=uuid4(),
                        run_id=run_id,
                        target_id=target_id,
                        attempt_number=1,
                        profile_reference=session,
                        work_kind=kind,
                        runtime_status=result or "RUNNING",
                        started_at=started,
                        error_code=reason,
                    )
                )
        return run_id

    def observe(
        self, target_id: UUID, session: str, post_id: UUID, at: datetime, change: str | None
    ) -> None:
        attempt_id = uuid4()
        with self.database.begin() as s:
            run_id = uuid4()
            s.add(
                CrawlRun(
                    id=run_id,
                    installation_id="t",
                    command="crawl",
                    runtime_status="FINISHED",
                    started_at=at,
                    finished_at=at,
                    summary={},
                )
            )
            s.flush()
            s.add(
                CrawlAttempt(
                    id=attempt_id,
                    run_id=run_id,
                    target_id=target_id,
                    attempt_number=1,
                    profile_reference=session,
                    work_kind="DISCOVER",
                    runtime_status="COMPLETE",
                    started_at=at,
                )
            )
            s.flush()
            s.add(
                PostObservation(
                    attempt_id=attempt_id,
                    post_id=post_id,
                    content_outcome="COMPLETE",
                    content_change=change,
                    observed_at=at,
                )
            )


def counts(row: object) -> tuple[int, int, int, int]:
    c = row.counts  # type: ignore[attr-defined]
    return (c.new, c.changed, c.unchanged, c.total)


async def test_midnight_boundary_counts_on_both_days(database: SessionFactory) -> None:
    seed = Seed(database)
    t = seed.target("A")
    s = str(uuid4())
    p = seed.post(t, utc(1, 1))
    seed.observe(t, s, p, utc(1, 16, 59), "NEW")  # 23:59 on 1 Dec in Vietnam
    seed.observe(t, s, p, utc(1, 17, 1), "UNCHANGED")  # 00:01 on 2 Dec
    report = await ReportRepository(database).report(D1, D2)
    one, two = report.days
    assert (one.day, counts(one)) == (D1, (1, 0, 0, 1))
    assert (two.day, counts(two)) == (D2, (0, 0, 1, 1))


async def test_best_class_once_per_day(database: SessionFactory) -> None:
    seed = Seed(database)
    t = seed.target("A")
    s = str(uuid4())
    p = seed.post(t, utc(1, 1))
    seed.observe(t, s, p, utc(1, 2), "UNCHANGED")
    seed.observe(t, s, p, utc(1, 3), "NEW")
    seed.observe(t, s, p, utc(1, 4), "CHANGED")
    seed.observe(t, s, p, utc(1, 5), None)
    [row] = (await ReportRepository(database).report(D1, D1)).days
    assert counts(row) == (1, 0, 0, 1)
    q = seed.post(t, utc(1, 1))
    seed.observe(t, s, q, utc(1, 3), "UNCHANGED")
    seed.observe(t, s, q, utc(1, 4), "CHANGED")
    [row] = (await ReportRepository(database).report(D1, D1)).days
    assert counts(row) == (1, 1, 0, 2)


async def test_empty_days_have_zeros_and_total(database: SessionFactory) -> None:
    seed = Seed(database)
    t = seed.target("A")
    seed.post(t, utc(1, 1))  # before the period
    seed.post(t, utc(2, 5))  # 12:00 on 2 Dec
    seed.post(t, utc(3, 17, 30))  # 00:30 on 4 Dec: after the period
    report = await ReportRepository(database).report(D2, D3)
    assert [(r.day, counts(r)) for r in report.days] == [
        (D2, (0, 0, 0, 2)),
        (D3, (0, 0, 0, 2)),
    ]
    assert [r.counts.comments_new for r in report.days] == [0, 0]


async def test_group_filter_and_group_rows_with_removed(database: SessionFactory) -> None:
    seed = Seed(database)
    a, b = seed.target("A"), seed.target("B", removed=True)
    s = str(uuid4())
    pa, pb = seed.post(a, utc(1, 1)), seed.post(b, utc(1, 1))
    seed.observe(a, s, pa, utc(1, 2), "NEW")
    seed.observe(b, s, pb, utc(1, 3), "CHANGED")
    seed.comment(pb, utc(1, 4))
    seed.comment(pa, utc(1, 4))
    seed.comment(pa, utc(2, 4))
    repo = ReportRepository(database)
    full = await repo.report(D1, D1)
    assert [(r.name, r.removed, counts(r)) for r in full.groups] == [
        ("A", False, (1, 0, 0, 1)),
        ("B", True, (0, 1, 0, 1)),
    ]
    assert [r.counts.comments_new for r in full.groups] == [1, 1]
    assert full.days[0].counts.comments_new == 2
    only = await repo.report(D1, D1, target_id=b)
    assert counts(only.days[0]) == (0, 1, 0, 1)
    assert only.days[0].counts.comments_new == 1
    assert [r.name for r in only.groups] == ["B"]


async def test_group_with_only_a_run_is_listed(database: SessionFactory) -> None:
    seed = Seed(database)
    a = seed.target("A")
    seed.target("Idle")
    seed.run(a, str(uuid4()), utc(1, 3))
    report = await ReportRepository(database).report(D1, D1)
    assert [(r.name, counts(r)) for r in report.groups] == [("A", (0, 0, 0, 0))]


async def test_sessions_names_and_deleted_session(database: SessionFactory) -> None:
    seed = Seed(database)
    a, b = seed.target("A"), seed.target("B")
    s1, s2 = str(uuid4()), str(uuid4())
    p = seed.post(a, utc(1, 1))
    seed.run(a, s1, utc(1, 2), name="Cũ")
    seed.run(b, s1, utc(1, 5), name="Mới")
    seed.observe(a, s1, p, utc(1, 3), "NEW")
    seed.observe(a, s2, p, utc(1, 4), "UNCHANGED")  # s2 has no run: deleted
    seed.observe(a, ZERO, p, utc(1, 4), "NEW")
    report = await ReportRepository(database).report(D1, D1)
    rows = {r.session_id: r for r in report.sessions}
    assert set(rows) == {UUID(s1), UUID(s2)}
    assert rows[UUID(s1)].name == "Mới"
    assert rows[UUID(s1)].group_count == 2
    assert counts(rows[UUID(s1)]) == (1, 0, 0, 1)
    assert counts(rows[UUID(s2)]) == (0, 0, 1, 1)  # the same post, seen by two sessions
    assert rows[UUID(s2)].counts.comments_new is None
    assert report.days[0].counts.new == 1  # the post counts once in the day
    assert report.days[0].counts.comments_new == 0


async def test_session_filter(database: SessionFactory) -> None:
    seed = Seed(database)
    a = seed.target("A")
    s1, s2 = str(uuid4()), str(uuid4())
    p, q = seed.post(a, utc(1, 1)), seed.post(a, utc(1, 1))
    seed.observe(a, s1, p, utc(1, 2), "UNCHANGED")
    seed.observe(a, s2, p, utc(1, 3), "NEW")  # filtered out
    seed.observe(a, s2, q, utc(1, 3), "NEW")
    seed.comment(p, utc(1, 3))
    report = await ReportRepository(database).report(D1, D1, session_id=UUID(s1))
    [day] = report.days
    assert counts(day) == (0, 0, 1, 1)  # total: what that session saw
    assert day.counts.comments_new is None
    assert [r.session_id for r in report.sessions] == [UUID(s1)]
    assert [counts(r) for r in report.groups] == [(0, 0, 1, 1)]
    assert report.groups[0].counts.comments_new is None


async def test_run_figures_and_previous(database: SessionFactory) -> None:
    seed = Seed(database)
    a = seed.target("A")
    s = str(uuid4())
    seed.run(a, s, utc(2, 1), seconds=60, feed=("COMPLETE", "EXHAUSTED"), comments="PARTIAL")
    seed.run(a, s, utc(2, 2), seconds=120, feed=("PARTIAL", "STEP_TIMEOUT"), comments="COMPLETE")
    seed.run(
        a, s, utc(2, 3), seconds=600, feed=("INTERRUPTED", "APP_CLOSED"), status="INTERRUPTED"
    )
    seed.run(a, s, utc(2, 4), seconds=None, status="RUNNING", feed=("RUNNING", None))
    seed.run(a, s, utc(1, 3), seconds=30, feed=("FAILED", "STEP_TIMEOUT"))  # the day before
    seed.run(a, s, utc(1, 4), seconds=30, feed=("FAILED", "STEP_TIMEOUT"))
    seed.run(a, s, utc(1, 5), seconds=30, feed=("FAILED", "OK"))
    report = await ReportRepository(database).report(D2, D2)
    f = report.figures
    assert f.runs == 4
    assert f.feed == {
        "FIRST": 0,
        "COMPLETE": 1,
        "PARTIAL": 1,
        "FAILED": 0,
        "STOPPED": 0,
        "INTERRUPTED": 1,
    }
    assert f.comments == {
        "FIRST": 0,
        "COMPLETE": 1,
        "PARTIAL": 1,
        "FAILED": 0,
        "STOPPED": 0,
        "INTERRUPTED": 0,
    }
    assert f.average_seconds == 90  # (60 + 120) / 2: interrupted and running left out
    assert f.top_reason in {"EXHAUSTED", "STEP_TIMEOUT", "APP_CLOSED"}
    p = report.previous
    assert (p.runs, p.feed["FAILED"], p.average_seconds, p.top_reason) == (
        3,
        3,
        30,
        "STEP_TIMEOUT",
    )


async def test_no_runs_gives_none(database: SessionFactory) -> None:
    report = await ReportRepository(database).report(D1, D3)
    assert (report.figures.runs, report.figures.average_seconds, report.figures.top_reason) == (
        0,
        None,
        None,
    )
    assert report.groups == [] and report.sessions == []
    assert len(report.days) == 3


async def test_options(database: SessionFactory) -> None:
    seed = Seed(database)
    a, b = seed.target("B"), seed.target("A", removed=True)
    s = str(uuid4())
    seed.run(a, s, utc(1, 1), name="Tài khoản")
    seed.run(b, ZERO, utc(1, 1), name="x")
    groups, sessions = await ReportRepository(database).options()
    assert groups == [(b, "A", True), (a, "B", False)]
    assert sessions == [(UUID(s), "Tài khoản")]


async def test_random_days_match_naive_count(database: SessionFactory) -> None:
    rng = random.Random(7)
    seed = Seed(database)
    targets = [seed.target("A"), seed.target("B")]
    sessions = [str(uuid4()), str(uuid4())]
    posts = [(rng.choice(targets), None) for _ in range(30)]
    made: list[tuple[UUID, UUID, datetime]] = []
    for target, _ in posts:
        first = utc(1, 0) + timedelta(minutes=rng.randrange(0, 5 * 24 * 60))
        made.append((target, seed.post(target, first), first))
    obs: list[tuple[UUID, UUID, str, datetime, str]] = []
    for _ in range(200):
        target, post, _first = rng.choice(made)
        at = utc(1, 0) + timedelta(minutes=rng.randrange(0, 5 * 24 * 60))
        change = rng.choice(["NEW", "CHANGED", "UNCHANGED"])
        sess = rng.choice(sessions)
        seed.observe(target, sess, post, at, change)
        obs.append((target, post, sess, at, change))
    rank = {"NEW": 0, "CHANGED": 1, "UNCHANGED": 2}
    start, end = date(2026, 12, 2), date(2026, 12, 5)
    for tid, sid in [(None, None), (targets[0], None), (None, UUID(sessions[1]))]:
        best: dict[date, dict[UUID, str]] = defaultdict(dict)
        for target, post, sess, at, change in obs:
            if (tid and target != tid) or (sid and sess != str(sid)):
                continue
            day = day_of(at)
            if not start <= day <= end:
                continue
            old = best[day].get(post)
            if old is None or rank[change] < rank[old]:
                best[day][post] = change
        report = await ReportRepository(database).report(start, end, tid, sid)
        for row in report.days:
            got = list(best[row.day].values())
            assert (row.counts.new, row.counts.changed, row.counts.unchanged) == (
                got.count("NEW"),
                got.count("CHANGED"),
                got.count("UNCHANGED"),
            )
            limit = datetime.combine(row.day + timedelta(days=1), datetime.min.time(), UTC)
            limit -= timedelta(hours=7)
            if sid is None:
                total = sum(1 for t, _p, f in made if f < limit and (tid is None or t == tid))
            else:
                total = len(
                    {
                        post
                        for _t, post, sess, at, _c in obs
                        if sess == str(sid) and at < limit and (tid is None or _t == tid)
                    }
                )
            assert row.counts.total == total
