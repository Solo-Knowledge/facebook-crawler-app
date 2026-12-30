"""Long jobs (sign in, check, scan, open a browser) that the screen polls.

Each session has at most one running operation. A message names the kind of an error, never
what it says, because that text can quote a page.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

from fbcrawler.api.schemas import ImportedOut, JoinedGroup, Operation, OperationStatus
from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.application.sessions import SessionNotFoundError

log = logging.getLogger(__name__)

KEPT = 100
CANCEL_SECONDS = 15.0


class OperationBusyError(Exception):
    """The session (or the browser test) already has an operation running."""


@dataclass(frozen=True)
class Outcome:
    status: OperationStatus
    message: str
    joined: list[JoinedGroup] | None = None
    complete: bool | None = None
    imports: list[ImportedOut] | None = None


Work = Callable[[], Awaitable[Outcome]]


class OperationManager:
    def __init__(self) -> None:
        self._operations: dict[UUID, Operation] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._keys: dict[str, UUID] = {}

    def is_busy(self, key: str) -> bool:
        return key in self._keys

    def busy_keys(self) -> frozenset[str]:
        return frozenset(self._keys)

    def get(self, operation_id: UUID) -> Operation | None:
        return self._operations.get(operation_id)

    def start(self, kind: str, key: str, session_id: UUID | None, work: Work) -> Operation:
        if key in self._keys:
            raise OperationBusyError(key)
        operation = Operation(
            id=uuid4(),
            kind=kind,
            session_id=session_id,
            status=OperationStatus.RUNNING,
            message="Đang chạy",
        )
        self._operations[operation.id] = operation
        self._keys[key] = operation.id
        self._tasks[operation.id] = asyncio.get_running_loop().create_task(
            self._run(operation.id, key, work)
        )
        self._forget_old()
        return operation

    async def cancel(self, operation_id: UUID) -> Operation | None:
        operation = self._operations.get(operation_id)
        task = self._tasks.get(operation_id)
        if operation is None or task is None or task.done():
            return operation
        task.cancel()
        await asyncio.wait({task}, timeout=CANCEL_SECONDS)
        current = self._operations[operation_id]
        if current.status is OperationStatus.RUNNING and task.done():
            # Cancelled before it began, so its own handler never ran.
            self._finish(operation_id, Outcome(OperationStatus.CANCELLED, "Đã hủy"))
            self._release(operation_id)
        return self._operations[operation_id]

    async def cancel_all(self) -> None:
        for operation_id in list(self._tasks):
            await self.cancel(operation_id)

    async def _run(self, operation_id: UUID, key: str, work: Work) -> None:
        try:
            outcome = await work()
        except asyncio.CancelledError:
            self._finish(operation_id, Outcome(OperationStatus.CANCELLED, "Đã hủy"))
            raise
        except SessionBusyError:
            outcome = Outcome(OperationStatus.FAILED, "Session đang được dùng ở nơi khác")
        except BrowserLaunchError as error:
            outcome = Outcome(OperationStatus.FAILED, str(error))
        except SessionNotFoundError:
            outcome = Outcome(OperationStatus.FAILED, "Không tìm thấy session này")
        except Exception as error:  # noqa: BLE001 - the screen is told the kind only
            log.error("Operation failed: %s", type(error).__name__)
            outcome = Outcome(
                OperationStatus.FAILED, f"Có lỗi không mong đợi ({type(error).__name__})"
            )
        finally:
            self._release(operation_id)
        self._finish(operation_id, outcome)

    def _release(self, operation_id: UUID) -> None:
        """Free the session (or job) key this operation holds."""
        for key in [k for k, v in self._keys.items() if v == operation_id]:
            del self._keys[key]

    def _finish(self, operation_id: UUID, outcome: Outcome) -> None:
        operation = self._operations[operation_id]
        if operation.status is not OperationStatus.RUNNING:
            return
        self._operations[operation_id] = operation.model_copy(
            update={
                "status": outcome.status,
                "message": outcome.message,
                "joined": outcome.joined,
                "complete": outcome.complete,
                "imports": outcome.imports,
            }
        )

    def _forget_old(self) -> None:
        finished = [
            op_id
            for op_id, task in self._tasks.items()
            if task.done() and op_id in self._operations
        ]
        for op_id in finished[: max(0, len(self._operations) - KEPT)]:
            self._operations.pop(op_id, None)
            self._tasks.pop(op_id, None)
