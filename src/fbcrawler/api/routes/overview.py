"""The overview: what needs doing, and the figures of the last seven days."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter

from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.routes.reports import counts_out
from fbcrawler.api.schemas import AttentionOut, DayRowOut, OverviewOut
from fbcrawler.core.adapters.database.location import database_file
from fbcrawler.core.adapters.disk import free_bytes
from fbcrawler.core.adapters.worker_process import read_failure
from fbcrawler.core.application.overview import attention
from fbcrawler.core.domain.report_days import day_of

router = APIRouter()


@router.get("/overview", response_model=OverviewOut)
async def overview(services: Svc) -> OverviewOut:
    work = await services.work.snapshot(datetime.now(UTC))
    settings = services.settings.load()
    file = database_file(settings.database_url)
    folders = [services.paths.base, *([file.parent] if file is not None else [])]
    items = attention(
        browser_path=settings.browser_path,
        problem=work.problem,
        skipped=work.skipped,
        interrupted=work.interrupted,
        worker_failure=read_failure(services.paths),
        sessions=await services.sessions.list(),
        targets=await services.targets.list(),
        latest=await services.runs.latest_finished(),
        free_bytes=min(free_bytes(folder) for folder in folders),
    )
    today = day_of(datetime.now(UTC))
    report = await services.reports.report(today - timedelta(days=6), today)
    week = [DayRowOut(day=r.day, counts=counts_out(r.counts)) for r in report.days]
    return OverviewOut(
        attention=[AttentionOut(**vars(i)) for i in items],
        today=week[-1].counts,
        week=week,
    )
