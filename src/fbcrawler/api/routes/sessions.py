"""Sessions, their long operations and the first-run checklist."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Response

from fbcrawler.api.operations import OperationBusyError, Outcome, Work
from fbcrawler.api.routes.deps import Svc, require_browser, require_session
from fbcrawler.api.schemas import (
    ApiError,
    ImportCookiesBody,
    ImportedOut,
    JoinedGroup,
    LoginBody,
    Operation,
    OperationStatus,
    PausedBody,
    SessionOut,
    SetupOut,
)
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.windows_task import TaskState
from fbcrawler.core.domain.results import RunResult

log = logging.getLogger(__name__)
router = APIRouter()

NEW_LOGIN = "new-login"
COOKIE_IMPORT = "cookie-import"
FEED_STEP = "DISCOVER"
READ_POSTS = {RunResult.FIRST, RunResult.COMPLETE, RunResult.PARTIAL}
_CHECK_MESSAGES = {
    "READY": "Session còn dùng được",
    "LOGIN_REQUIRED": "Session cần đăng nhập lại",
    "CHALLENGED": "Facebook yêu cầu xác minh tài khoản; hãy đăng nhập lại và xác minh",
}


def _busy() -> ApiError:
    return ApiError(409, "SESSION_BUSY", "Session đang bận với một thao tác khác")


def _start(
    services: Services, kind: str, key: str, session_id: UUID | None, work: Work
) -> Operation:
    try:
        return services.operations.start(kind, key, session_id, work)
    except OperationBusyError:
        raise _busy() from None


async def _task_installed(services: Services) -> bool | None:
    state = await asyncio.to_thread(services.task.state)
    if state is TaskState.UNSUPPORTED:
        return None
    return state is TaskState.ACTIVE


@router.get("/setup", response_model=SetupOut)
async def setup(services: Svc) -> SetupOut:
    settings = services.settings.load()
    run = await services.runs.any_finished_step(FEED_STEP, READ_POSTS)
    return SetupOut(
        # A finished run that read posts proves the browser opens, whatever the settings say.
        browser=run
        or (
            settings.browser_path is not None and settings.browser_path == settings.tested_browser
        ),
        session=any(view.status == "READY" for view in await services.sessions.list()),
        group=bool(await services.targets.list()),
        run=run,
        task=await _task_installed(services),
    )


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(services: Svc) -> list[SessionOut]:
    return [
        SessionOut(
            id=view.id,
            name=view.name,
            account_id=view.account_id,
            status=view.status,
            checked_at=view.checked_at,
            group_count=view.group_count,
            paused=view.paused,
            busy=services.operations.is_busy(str(view.id)),
        )
        for view in await services.sessions.list()
    ]


@router.post("/sessions/login", response_model=Operation)
async def login(body: LoginBody, services: Svc) -> Operation:
    require_browser(services)
    if body.session_id is not None:
        require_session(services, body.session_id)
    key = NEW_LOGIN if body.session_id is None else str(body.session_id)

    async def work() -> Outcome:
        outcome = await services.sessions.login(body.session_id)
        status = OperationStatus.DONE if outcome.status == "READY" else OperationStatus.FAILED
        return Outcome(status, outcome.message)

    return _start(services, "login", key, body.session_id, work)


@router.post("/sessions/import-cookies", response_model=Operation)
async def import_cookies(body: ImportCookiesBody, services: Svc) -> Operation:
    require_browser(services)
    files = [(f.name, f.content) for f in body.files]

    async def work() -> Outcome:
        results: list[ImportedOut] = []
        # One file after another: each opens a browser on its own folder.
        while files:
            name, content = files.pop(0)
            try:
                outcome = await services.sessions.import_cookies(content)
                results.append(ImportedOut(file=name, ok=outcome.ok, message=outcome.message))
            except SessionBusyError:
                results.append(
                    ImportedOut(file=name, ok=False, message="Session đang được dùng ở nơi khác")
                )
            except Exception as error:  # noqa: BLE001 - the kind only; the text may quote a cookie
                log.error("Cookie import of one file failed: %s", type(error).__name__)
                results.append(
                    ImportedOut(
                        file=name, ok=False, message="Không nhập được file này; chưa lưu gì"
                    )
                )
        worked = sum(1 for r in results if r.ok)
        refused = Counter(r.message for r in results if not r.ok)  # fixed texts, no file names
        log.info("Cookie import: %d of %d files, refused: %s", worked, len(results), dict(refused))
        status = OperationStatus.DONE if worked else OperationStatus.FAILED
        message = f"Đã nhập {worked}/{len(results)} file"
        return Outcome(status, message, imports=results)

    return _start(services, "cookie-import", COOKIE_IMPORT, None, work)


@router.post("/sessions/{session_id}/check", response_model=Operation)
async def check(session_id: UUID, services: Svc) -> Operation:
    require_browser(services)
    require_session(services, session_id)

    async def work() -> Outcome:
        result = await services.sessions.check(session_id)
        message = _CHECK_MESSAGES.get(result.status)
        if message is None:
            return Outcome(
                OperationStatus.FAILED,
                "Không kiểm tra được lúc này (không tải được Facebook); trạng thái giữ nguyên",
            )
        return Outcome(OperationStatus.DONE, message)

    return _start(services, "check", str(session_id), session_id, work)


@router.post("/sessions/{session_id}/joined-groups", response_model=Operation)
async def joined_groups(session_id: UUID, services: Svc) -> Operation:
    require_browser(services)
    require_session(services, session_id)

    async def work() -> Outcome:
        found = await services.sessions.joined_groups(session_id)
        joined = [
            JoinedGroup(external_id=g.external_id, name=g.name, url=g.canonical_url)
            for g in found.groups
        ]
        return Outcome(OperationStatus.DONE, found.message, joined, found.complete)

    return _start(services, "joined-groups", str(session_id), session_id, work)


@router.post("/sessions/{session_id}/paused", status_code=204)
async def set_paused(session_id: UUID, body: PausedBody, services: Svc) -> Response:
    require_session(services, session_id)
    await services.sessions.set_paused(session_id, body.paused)
    if body.paused:
        # Groups of this session that wait are taken out; the one that runs goes on.
        mine = {t.id for t in await services.targets.list() if t.session_id == session_id}
        await services.work.cancel(mine, datetime.now(UTC))
    return Response(status_code=204)


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(session_id: UUID, services: Svc) -> Response:
    require_session(services, session_id)
    if services.operations.is_busy(str(session_id)):
        raise _busy()
    try:
        await services.sessions.delete(session_id)
    except SessionBusyError:
        raise _busy() from None
    return Response(status_code=204)


@router.get("/operations/{operation_id}", response_model=Operation)
async def get_operation(operation_id: UUID, services: Svc) -> Operation:
    operation = services.operations.get(operation_id)
    if operation is None:
        raise ApiError(404, "OPERATION_NOT_FOUND", "Không có thao tác này")
    return operation


@router.post("/operations/{operation_id}/cancel", response_model=Operation)
async def cancel_operation(operation_id: UUID, services: Svc) -> Operation:
    operation = await services.operations.cancel(operation_id)
    if operation is None:
        raise ApiError(404, "OPERATION_NOT_FOUND", "Không có thao tác này")
    return operation
