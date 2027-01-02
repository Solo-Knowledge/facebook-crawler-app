"""The Windows task that wakes the background worker."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter

from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import ApiError, TaskOut
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.windows_task import TaskError

router = APIRouter()


async def _out(services: Services) -> TaskOut:
    state = await asyncio.to_thread(services.task.state)
    snapshot = await services.work.snapshot(datetime.now(UTC))
    return TaskOut(state=state.value, last_wake_at=snapshot.last_task_wake_at)


@router.get("/system/task", response_model=TaskOut)
async def get_task(services: Svc) -> TaskOut:
    return await _out(services)


@router.post("/system/task", response_model=TaskOut)
async def install_task(services: Svc) -> TaskOut:
    try:
        await asyncio.to_thread(services.task.install)
    except TaskError as error:
        raise ApiError(409, "TASK_FAILED", str(error)) from None
    return await _out(services)


@router.delete("/system/task", response_model=TaskOut)
async def remove_task(services: Svc) -> TaskOut:
    try:
        await asyncio.to_thread(services.task.remove)
    except TaskError as error:
        raise ApiError(409, "TASK_FAILED", str(error)) from None
    return await _out(services)
