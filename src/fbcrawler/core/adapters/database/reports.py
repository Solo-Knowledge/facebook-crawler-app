"""Figures for the report screen, by Vietnam day, group and session.

Every query is bounded by the period (or by its end, for running totals) and returns whole
columns at once; the grouping by day and class is done in Python so it is the same on every
database.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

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
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.domain.report_days import bounds, day_of
from fbcrawler.core.domain.results import RunResult

NEW, CHANGED, UNCHANGED = "NEW", "CHANGED", "UNCHANGED"
_RANK = {NEW: 0, CHANGED: 1, UNCHANGED: 2}
_NO_SESSION = "00000000-0000-0000-0000-000000000000"
_UNNAMED = "Session không rõ tên"
_DISCOVER, _COMMENTS = "DISCOVER", "COMMENTS"


@dataclass(frozen=True)
class PostCounts:
    new: int
    changed: int
    unchanged: int
    total: int
    comments_new: int | None  # None where comments cannot be told apart (a session scope)


@dataclass(frozen=True)
class DayRow:
    day: date
    counts: PostCounts


@dataclass(frozen=True)
class GroupRow:
    target_id: UUID
    name: str
    removed: bool
    counts: PostCounts


@dataclass(frozen=True)
class SessionRow:
    session_id: UUID
    name: str
    group_count: int
    counts: PostCounts


@dataclass(frozen=True)
class RunFigures:
    runs: int
    feed: dict[str, int]  # keyed by RunResult value
    comments: dict[str, int]
    average_seconds: int | None
    top_reason: str | None


@dataclass(frozen=True)
class Report:
    days: list[DayRow]
    groups: list[GroupRow]
    sessions: list[SessionRow]
    figures: RunFigures
    previous: RunFigures


class ReportRepository:
    def __init__(self, factory: SessionFactory) -> None:
        self._factory = factory

    async def report(
        self,
        start: date,
        end: date,
        target_id: UUID | None = None,
        session_id: UUID | None = None,
    ) -> Report:
        return await transact(
            self._factory, lambda s: _report(s, start, end, target_id, session_id), write=False
        )

    async def options(self) -> tuple[list[tuple[UUID, str, bool]], list[tuple[UUID, str]]]:
        return await transact(self._factory, _options, write=False)


def _uuid(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


def _best(counts: dict[UUID, str]) -> tuple[int, int, int]:
    tally = Counter(counts.values())
    return tally[NEW], tally[CHANGED], tally[UNCHANGED]


def _note(into: dict[UUID, str], post: UUID, change: str | None) -> None:
    change = change if change in _RANK else UNCHANGED
    old = into.get(post)
    if old is None or _RANK[change] < _RANK[old]:
        into[post] = change


def _report(
    session: Session,
    start: date,
    end: date,
    target_id: UUID | None,
    session_id: UUID | None,
) -> Report:
    lo, hi = bounds(start, end)
    ref = str(session_id) if session_id is not None else None
    length = (end - start).days + 1
    before = (start - timedelta(days=length), start - timedelta(days=1))

    # -- observations of the period, with the group (target) and session of each ------------
    query = (
        select(
            PostObservation.post_id,
            PostObservation.observed_at,
            PostObservation.content_change,
            CrawlAttempt.target_id,
            CrawlAttempt.profile_reference,
        )
        .join(CrawlAttempt, CrawlAttempt.id == PostObservation.attempt_id)
        .where(PostObservation.observed_at >= lo, PostObservation.observed_at < hi)
    )
    if target_id is not None:
        query = query.where(CrawlAttempt.target_id == target_id)
    if ref is not None:
        query = query.where(CrawlAttempt.profile_reference == ref)
    by_day: dict[date, dict[UUID, str]] = defaultdict(dict)
    by_group: dict[UUID, dict[UUID, str]] = defaultdict(dict)
    by_session: dict[str, dict[UUID, str]] = defaultdict(dict)
    groups_of_session: dict[str, set[UUID]] = defaultdict(set)
    for post, at, change, target, profile in session.execute(query):
        _note(by_day[day_of(at)], post, change)
        _note(by_group[target], post, change)
        if profile != _NO_SESSION:
            _note(by_session[profile], post, change)
            groups_of_session[profile].add(target)

    # -- runs of the period and the one before ----------------------------------------------
    runs = _runs(session, before[0], end, target_id, ref)
    in_period = [r for r in runs if lo <= r.started_at < hi]
    for run in in_period:
        if run.target is not None:
            by_group.setdefault(run.target, {})
            if run.session is not None and run.session != _NO_SESSION:
                by_session.setdefault(run.session, {})
                groups_of_session[run.session].add(run.target)
    prior_lo, prior_hi = bounds(*before)
    figures = _figures(in_period)
    previous = _figures([r for r in runs if prior_lo <= r.started_at < prior_hi])

    # -- running totals ---------------------------------------------------------------------
    if ref is None:
        base_group, first_seen = _post_totals(session, lo, hi, target_id)
        base_total = sum(base_group.values())
        days_total_events = sorted(at for at, _t in first_seen)
    else:
        base_group, first_seen = {}, []
        days_total_events = []
    sess_base, sess_events = _session_totals(session, lo, hi, target_id, ref)

    comments_day: dict[date, int] = defaultdict(int)
    comments_group: dict[UUID, int] = defaultdict(int)
    if ref is None:
        for at, target in _new_comments(session, lo, hi, target_id):
            comments_day[day_of(at)] += 1
            comments_group[target] += 1

    days: list[DayRow] = []
    session_event_times = sorted(m for _r, _t, m in sess_events)
    for offset in range(length):
        day = start + timedelta(days=offset)
        limit = bounds(day, day)[1]
        if ref is None:
            total = base_total + bisect_left(days_total_events, limit)
        else:
            total = sum(sess_base.values()) + bisect_left(session_event_times, limit)
        new, changed, unchanged = _best(by_day.get(day, {}))
        days.append(
            DayRow(
                day,
                PostCounts(
                    new, changed, unchanged, total, None if ref else comments_day.get(day, 0)
                ),
            )
        )

    # -- group rows -------------------------------------------------------------------------
    names = _group_names(session, list(by_group))
    group_rows: list[GroupRow] = []
    for target, posts in by_group.items():
        if target not in names:
            continue
        name, removed = names[target]
        if ref is None:
            total = base_group.get(target, 0) + sum(1 for _a, t in first_seen if t == target)
        else:
            total = sum(n for (_r, t), n in sess_base.items() if t == target) + sum(
                1 for _r, t, _m in sess_events if t == target
            )
        new, changed, unchanged = _best(posts)
        group_rows.append(
            GroupRow(
                target,
                name,
                removed,
                PostCounts(
                    new, changed, unchanged, total, None if ref else comments_group.get(target, 0)
                ),
            )
        )
    group_rows.sort(key=lambda r: (r.name, str(r.target_id)))

    # -- session rows -----------------------------------------------------------------------
    session_names = _session_names(session, [p for p in by_session if _uuid(p)], runs)
    session_rows: list[SessionRow] = []
    for profile, posts in by_session.items():
        parsed = _uuid(profile)
        if parsed is None:
            continue
        total = sum(n for (r, _t), n in sess_base.items() if r == profile) + sum(
            1 for r, _t, _m in sess_events if r == profile
        )
        new, changed, unchanged = _best(posts)
        session_rows.append(
            SessionRow(
                parsed,
                session_names.get(profile, _UNNAMED),
                len(groups_of_session[profile]),
                PostCounts(new, changed, unchanged, total, None),
            )
        )
    session_rows.sort(key=lambda r: (r.name, str(r.session_id)))
    return Report(days, group_rows, session_rows, figures, previous)


def _post_totals(
    session: Session, lo: datetime, hi: datetime, target_id: UUID | None
) -> tuple[dict[UUID, int], list[tuple[datetime, UUID]]]:
    """Posts seen for the first time before `lo`, by group, and those first seen in the period."""
    base = select(CrawlTarget.id, func.count()).join(Group, Group.id == CrawlTarget.group_id)
    base = base.join(Post, Post.group_id == Group.id).where(Post.first_seen_at < lo)
    inside = (
        select(Post.first_seen_at, CrawlTarget.id)
        .join(CrawlTarget, CrawlTarget.group_id == Post.group_id)
        .where(Post.first_seen_at >= lo, Post.first_seen_at < hi)
    )
    if target_id is not None:
        base = base.where(CrawlTarget.id == target_id)
        inside = inside.where(CrawlTarget.id == target_id)
    counts = {t: int(n) for t, n in session.execute(base.group_by(CrawlTarget.id))}
    return counts, [(at, t) for at, t in session.execute(inside)]


def _session_totals(
    session: Session, lo: datetime, hi: datetime, target_id: UUID | None, ref: str | None
) -> tuple[dict[tuple[str, UUID], int], list[tuple[str, UUID, datetime]]]:
    """Posts each session met for the first time before `lo`, and the ones met in the period."""
    first = (
        select(
            CrawlAttempt.profile_reference.label("session"),
            CrawlAttempt.target_id.label("target"),
            PostObservation.post_id.label("post"),
            func.min(PostObservation.observed_at).label("first"),
        )
        .join(CrawlAttempt, CrawlAttempt.id == PostObservation.attempt_id)
        .where(PostObservation.observed_at < hi, CrawlAttempt.profile_reference != _NO_SESSION)
        .group_by(CrawlAttempt.profile_reference, CrawlAttempt.target_id, PostObservation.post_id)
    )
    if target_id is not None:
        first = first.where(CrawlAttempt.target_id == target_id)
    if ref is not None:
        first = first.where(CrawlAttempt.profile_reference == ref)
    sub = first.subquery()
    base = (select(sub.c.session, sub.c.target, func.count()).where(sub.c.first < lo)).group_by(
        sub.c.session, sub.c.target
    )
    inside = select(sub.c.session, sub.c.target, sub.c.first).where(sub.c.first >= lo)
    counts: dict[tuple[str, UUID], int] = {}
    for profile, target, n in session.execute(base).tuples():
        counts[(str(profile), UUID(str(target)))] = int(str(n))
    events = [
        (str(profile), UUID(str(target)), _aware(moment))
        for profile, target, moment in session.execute(inside).tuples()
        if isinstance(moment, datetime)
    ]
    return counts, events


def _aware(moment: datetime) -> datetime:
    # A min() over a column loses the column type, so SQLite hands back a naive UTC value.
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _new_comments(
    session: Session, lo: datetime, hi: datetime, target_id: UUID | None
) -> list[tuple[datetime, UUID]]:
    query = (
        select(Comment.first_seen_at, CrawlTarget.id)
        .join(Post, Post.id == Comment.post_id)
        .join(CrawlTarget, CrawlTarget.group_id == Post.group_id)
        .where(Comment.first_seen_at >= lo, Comment.first_seen_at < hi)
    )
    if target_id is not None:
        query = query.where(CrawlTarget.id == target_id)
    return [(at, t) for at, t in session.execute(query)]


def _group_names(session: Session, ids: list[UUID]) -> dict[UUID, tuple[str, bool]]:
    if not ids:
        return {}
    rows = session.execute(
        select(CrawlTarget.id, Group.name, CrawlTarget.removed_at)
        .join(Group, Group.id == CrawlTarget.group_id)
        .where(CrawlTarget.id.in_(ids))
    )
    return {i: (name, removed is not None) for i, name, removed in rows}


@dataclass(frozen=True)
class _Run:
    started_at: datetime
    finished_at: datetime | None
    status: str
    target: UUID | None
    session: str | None
    name: str
    steps: dict[str, tuple[str, str | None]]  # kind -> (status, reason)


def _runs(
    session: Session, first_day: date, last_day: date, target_id: UUID | None, ref: str | None
) -> list[_Run]:
    """Runs started from the first day of the previous period to the end of this one."""
    lo, hi = bounds(first_day, last_day)
    rows = session.execute(
        select(
            CrawlRun.id,
            CrawlRun.started_at,
            CrawlRun.finished_at,
            CrawlRun.runtime_status,
            CrawlRun.summary,
        ).where(CrawlRun.started_at >= lo, CrawlRun.started_at < hi)
    ).all()
    steps: dict[UUID, dict[str, tuple[str, str | None]]] = defaultdict(dict)
    attempts = session.execute(
        select(
            CrawlAttempt.run_id,
            CrawlAttempt.work_kind,
            CrawlAttempt.runtime_status,
            CrawlAttempt.error_code,
        )
        .join(CrawlRun, CrawlRun.id == CrawlAttempt.run_id)
        .where(CrawlRun.started_at >= lo, CrawlRun.started_at < hi)
        .order_by(CrawlAttempt.started_at)
    )
    for run_id, kind, status, reason in attempts:
        steps[run_id][kind] = (status, reason)  # the latest attempt of a kind wins
    runs: list[_Run] = []
    for run_id, started, finished, status, summary in rows:
        target = _uuid(str(summary.get("target_id", "")))
        profile = summary.get("session_id")
        profile = str(profile) if profile else None
        if target_id is not None and target != target_id:
            continue
        if ref is not None and profile != ref:
            continue
        runs.append(
            _Run(
                started,
                finished,
                status,
                target,
                profile,
                str(summary.get("session_name") or ""),
                steps.get(run_id, {}),
            )
        )
    return runs


def _figures(runs: list[_Run]) -> RunFigures:
    results = [r.value for r in RunResult]
    feed = dict.fromkeys(results, 0)
    comments = dict.fromkeys(results, 0)
    reasons: Counter[str] = Counter()
    seconds: list[float] = []
    for run in runs:
        discover = run.steps.get(_DISCOVER)
        if discover is not None and discover[0] in feed:
            feed[discover[0]] += 1
        if discover is not None and discover[1]:
            reasons[discover[1]] += 1
        step = run.steps.get(_COMMENTS)
        if step is not None and step[0] in comments:
            comments[step[0]] += 1
        if run.finished_at is not None and run.status != RunResult.INTERRUPTED.value:
            seconds.append((run.finished_at - run.started_at).total_seconds())
    top = min(reasons, key=lambda code: (-reasons[code], code)) if reasons else None
    average = round(sum(seconds) / len(seconds)) if seconds else None
    return RunFigures(len(runs), feed, comments, average, top)


def _session_names(session: Session, refs: list[str], runs: list[_Run]) -> dict[str, str]:
    """The name in the newest run of each session; kept by the run, so it outlives the session."""
    found: dict[str, tuple[datetime, str]] = {}
    for run in runs:
        if run.session in refs and run.name:
            old = found.get(run.session)
            if old is None or run.started_at > old[0]:
                found[run.session] = (run.started_at, run.name)
    missing = [r for r in refs if r not in found]
    if missing:
        rest = set(missing)
        rows = session.execute(
            select(CrawlAttempt.profile_reference, CrawlRun.started_at, CrawlRun.summary)
            .join(CrawlRun, CrawlRun.id == CrawlAttempt.run_id)
            .where(CrawlAttempt.profile_reference.in_(missing))
            .order_by(CrawlRun.started_at.desc())
        )
        for profile, started, summary in rows:  # newest first: stop when every name is found
            name = str(summary.get("session_name") or "")
            if profile in rest and name:
                found[profile] = (started, name)
                rest.discard(profile)
                if not rest:
                    break
    return {key: name for key, (_t, name) in found.items()}


def _options(session: Session) -> tuple[list[tuple[UUID, str, bool]], list[tuple[UUID, str]]]:
    groups = [
        (i, name, removed is not None)
        for i, name, removed in session.execute(
            select(CrawlTarget.id, Group.name, CrawlTarget.removed_at).join(
                Group, Group.id == CrawlTarget.group_id
            )
        )
    ]
    groups.sort(key=lambda g: (g[1], str(g[0])))
    refs = [
        r
        for (r,) in session.execute(
            select(CrawlAttempt.profile_reference)
            .where(CrawlAttempt.profile_reference != _NO_SESSION)
            .distinct()
        )
        if _uuid(r)
    ]
    names = _session_names(session, refs, [])
    sessions = [(UUID(r), names.get(r, _UNNAMED)) for r in refs]
    sessions.sort(key=lambda s: (s[1], str(s[0])))
    return groups, sessions
