"""Runs, their posts and the requests the background worker serves."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from fbcrawler.api.routes.deps import Svc, require_browser
from fbcrawler.api.schemas import (
    AddedOut,
    ApiError,
    CommentOut,
    PauseBody,
    PostDetailOut,
    PostOut,
    ProblemOut,
    ProgressOut,
    QueueCurrentOut,
    QueueOut,
    QueueWaitingOut,
    RunBody,
    RunningOut,
    RunOut,
    StepOut,
    StopBody,
)
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.database.content import PostRow
from fbcrawler.core.adapters.database.runs import RunView
from fbcrawler.core.adapters.worker_process import WorkerStartError
from fbcrawler.core.domain.results import reason_text

router = APIRouter()

SEEN_SECONDS = 30  # a worker seen this recently counts as running


def _run_out(view: RunView) -> RunOut:
    return RunOut(
        id=view.id,
        target_id=view.target_id,
        group_name=view.group_name,
        session_name=view.session_name,
        started_at=view.started_at,
        finished_at=view.finished_at,
        steps=[
            StepOut(
                kind=step.kind,
                result=step.result.value if step.result else None,
                label=step.result.label if step.result else "Đang chạy",
                reason=step.reason,
                reason_text=reason_text(step.reason) if step.reason else "",
                counts=step.counts,
            )
            for step in view.steps
        ],
    )


def _post_out(row: PostRow) -> PostOut:
    return PostOut(
        id=row.id,
        permalink=row.permalink,
        author=row.author,
        content=row.content,
        published_at=row.published_at,
        published_at_raw=row.published_at_raw,
        change=row.change,
        comment_count=row.comment_count,
        media_count=row.media_count,
        truncated=row.truncated,
    )


@router.post("/runs", response_model=AddedOut)
async def start_runs(body: RunBody, services: Svc) -> AddedOut:
    require_browser(services)
    targets = {t.id: t for t in await services.targets.list()}
    if any(group_id not in targets for group_id in body.group_ids):
        raise ApiError(404, "GROUP_NOT_FOUND", "Có nhóm không còn trong danh sách")
    known = {s.id for s in await services.sessions.list()}
    lacking = [
        targets[g].name
        for g in body.group_ids
        if targets[g].session_id is None or targets[g].session_id not in known
    ]
    if lacking:
        raise ApiError(
            409,
            "GROUP_NO_SESSION",
            f"Nhóm chưa có session để chạy: {', '.join(lacking)}. Hãy gán session cho nhóm",
        )
    off = [targets[g].name for g in body.group_ids if not targets[g].enabled]
    if off:
        raise ApiError(
            409,
            "GROUP_DISABLED",
            f"Nhóm đang tắt: {', '.join(off)}. Hãy bật nhóm trước khi chạy",
        )
    paused_ids = {s.id for s in await services.sessions.list() if s.paused}
    on_hold = [targets[g].name for g in body.group_ids if targets[g].session_id in paused_ids]
    if on_hold:
        raise ApiError(
            409,
            "SESSION_PAUSED",
            f"Session của nhóm đang tạm dừng: {', '.join(on_hold)}. Hãy tiếp tục session trước khi chạy",
        )
    if (await services.work.snapshot(datetime.now(UTC))).paused:
        raise ApiError(
            409, "WORKER_PAUSED", "Chạy ngầm đang tạm dừng; hãy tiếp tục trước khi chạy"
        )
    added = await services.work.request(body.group_ids, datetime.now(UTC))
    _wake(services)
    return AddedOut(added=added)


def _wake(services: Services) -> None:
    """Start the worker; when it cannot start the requests stay and the watch tries again."""
    try:
        services.wake_worker()
    except WorkerStartError as error:
        raise ApiError(409, "WORKER_NOT_STARTED", str(error)) from None


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    services: Svc, limit: Annotated[int, Query(ge=1, le=1_000_000)] = 100
) -> list[RunOut]:
    """The newest runs first. Ask for one more than is shown to learn whether older ones exist."""
    return [_run_out(view) for view in await services.runs.list(limit)]


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: UUID, services: Svc) -> RunOut:
    view = await services.runs.get(run_id)
    if view is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Không có lượt chạy này")
    return _run_out(view)


@router.get("/runs/{run_id}/posts", response_model=list[PostOut])
async def run_posts(run_id: UUID, services: Svc) -> list[PostOut]:
    if await services.runs.get(run_id) is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Không có lượt chạy này")
    return [_post_out(row) for row in await services.content.posts_of_run(run_id)]


@router.get("/posts/{post_id}", response_model=PostDetailOut)
async def get_post(post_id: UUID, services: Svc) -> PostDetailOut:
    detail = await services.content.post_detail(post_id)
    if detail is None:
        raise ApiError(404, "POST_NOT_FOUND", "Không có bài này")
    return PostDetailOut(
        post=_post_out(detail.post),
        comments=[
            CommentOut(
                id=c.id,
                parent_id=c.parent_id,
                author=c.author,
                content=c.content,
                published_at=c.published_at,
                published_at_raw=c.published_at_raw,
            )
            for c in detail.comments
        ],
    )


def _progress(raw: dict[str, object] | None) -> ProgressOut | None:
    """The progress the worker wrote, or None when it cannot be read."""
    if raw is None:
        return None
    try:
        return ProgressOut.model_validate(raw)
    except ValueError:
        return None


async def queue_out(services: Services) -> QueueOut:
    now = datetime.now(UTC)
    snapshot = await services.work.snapshot(now)
    targets = {t.id: t for t in await services.targets.list()}
    session_names = {s.id: s.name for s in await services.sessions.list()}

    def group_name(target_id: UUID) -> str:
        target = targets.get(target_id)
        return target.name if target is not None else ""

    def session_name(target_id: UUID) -> str:
        target = targets.get(target_id)
        if target is None or target.session_id is None:
            return ""
        return session_names.get(target.session_id, "")

    running = [
        RunningOut(
            target_id=item.target_id,
            group_name=group_name(item.target_id),
            session_name=session_name(item.target_id),
            run_id=item.run_id,
            started_at=item.started_at,
            progress=_progress(item.progress),
            stopping=item.stopping,
        )
        for item in snapshot.running
    ]
    problem = snapshot.problem
    seen = snapshot.last_seen_at
    return QueueOut(
        running=running,
        waiting=[
            QueueWaitingOut(target_id=w.target_id, group_name=group_name(w.target_id))
            for w in snapshot.waiting
        ],
        paused=snapshot.paused,
        problem=ProblemOut(code=problem.code, message=problem.text) if problem else None,
        worker_seen=seen is not None and now - timedelta(seconds=SEEN_SECONDS) <= seen,
        current=QueueCurrentOut.model_validate(running[0].model_dump()) if running else None,
        halted_reason=problem.text if problem else None,
    )


@router.get("/queue", response_model=QueueOut)
async def get_queue(services: Svc) -> QueueOut:
    return await queue_out(services)


@router.post("/queue/stop", response_model=QueueOut)
async def stop_queue(body: StopBody, services: Svc) -> QueueOut:
    """Ask the worker to stop; it returns at once and the state shows `stopping`."""
    now = datetime.now(UTC)
    if body.all:
        await services.work.stop(None, now)
    elif body.target_id is not None:
        await services.work.stop([body.target_id], now)
    else:
        running = (await services.work.snapshot(now)).running
        await services.work.stop([r.target_id for r in running], now)
    return await queue_out(services)


@router.put("/queue/paused", response_model=QueueOut)
async def set_paused(body: PauseBody, services: Svc) -> QueueOut:
    """Pausing lets running visits finish; resuming with something waiting starts the worker."""
    await services.work.set_paused(body.paused)
    if not body.paused and (await services.work.snapshot(datetime.now(UTC))).waiting:
        _wake(services)
    return await queue_out(services)
