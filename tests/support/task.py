"""A stand-in for the Windows task: no schtasks, no Windows."""

from __future__ import annotations

from fbcrawler.core.adapters.windows_task import TaskError, TaskState


class FakeTask:
    def __init__(self, state: TaskState = TaskState.NOT_INSTALLED) -> None:
        self.current = state
        self.refusal: str | None = None  # the message of the next install
        self.installs = 0

    def install(self) -> None:
        self.installs += 1
        if self.refusal is not None:
            raise TaskError(self.refusal)
        self.current = TaskState.ACTIVE

    def remove(self) -> None:
        self.current = TaskState.NOT_INSTALLED

    def state(self) -> TaskState:
        return self.current
