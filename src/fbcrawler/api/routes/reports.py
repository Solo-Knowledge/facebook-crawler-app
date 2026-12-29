"""Figures for the report screen."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter

from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import (
    ApiError,
    DayRowOut,
    GroupRowOut,
    PostCountsOut,
    ReportGroupOption,
    ReportOptionsOut,
    ReportOut,
    ReportSessionOption,
    RunFiguresOut,
    SessionRowOut,
)
from fbcrawler.core.adapters.database.reports import PostCounts, RunFigures
from fbcrawler.core.domain.results import reason_text

router = APIRouter()

MAX_DAYS = 366


def counts_out(counts: PostCounts) -> PostCountsOut:
    return PostCountsOut(**vars(counts))


def _figures(figures: RunFigures) -> RunFiguresOut:
    return RunFiguresOut(
        runs=figures.runs,
        feed=figures.feed,
        comments=figures.comments,
        average_seconds=figures.average_seconds,
        top_reason=figures.top_reason,
        top_reason_text=reason_text(figures.top_reason) if figures.top_reason else None,
    )


@router.get("/reports", response_model=ReportOut)
async def report(
    services: Svc,
    start: date,
    end: date,
    group_id: UUID | None = None,
    session_id: UUID | None = None,
) -> ReportOut:
    if end < start or (end - start).days + 1 > MAX_DAYS:
        raise ApiError(422, "BAD_PERIOD", "Khoảng ngày không hợp lệ (tối đa 366 ngày)")
    result = await services.reports.report(start, end, group_id, session_id)
    return ReportOut(
        days=[DayRowOut(day=r.day, counts=counts_out(r.counts)) for r in result.days],
        groups=[
            GroupRowOut(
                target_id=r.target_id, name=r.name, removed=r.removed, counts=counts_out(r.counts)
            )
            for r in result.groups
        ],
        sessions=[
            SessionRowOut(
                session_id=r.session_id,
                name=r.name,
                group_count=r.group_count,
                counts=counts_out(r.counts),
            )
            for r in result.sessions
        ],
        figures=_figures(result.figures),
        previous=_figures(result.previous),
    )


@router.get("/reports/options", response_model=ReportOptionsOut)
async def options(services: Svc) -> ReportOptionsOut:
    groups, sessions = await services.reports.options()
    return ReportOptionsOut(
        groups=[ReportGroupOption(id=i, name=n, removed=r) for i, n, r in groups],
        sessions=[ReportSessionOption(id=i, name=n) for i, n in sessions],
    )
