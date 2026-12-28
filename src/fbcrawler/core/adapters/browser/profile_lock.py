"""One OS file lock per browser profile."""

from __future__ import annotations

from typing import IO
from uuid import UUID

import portalocker

from fbcrawler.core.config.paths import Paths


class SessionBusyError(Exception):
    """The profile is already in use."""


class ProfileLock:
    """Exclusive use of a profile; the OS frees it if the process dies."""

    def __init__(self, paths: Paths, profile_id: UUID) -> None:
        self._path = paths.base / "locks" / f"profile_{profile_id}.lock"
        self._file: IO[str] | None = None

    def acquire(self) -> None:
        """Take the lock, failing at once if anyone holds it."""
        busy = SessionBusyError("Hồ sơ trình duyệt đang được sử dụng")
        if self._file is not None:
            raise busy
        self._path.parent.mkdir(parents=True, exist_ok=True)
        file = self._path.open("a", encoding="utf-8")
        try:
            portalocker.lock(
                file, portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING
            )
        except portalocker.AlreadyLocked as error:
            file.close()
            raise busy from error
        except BaseException:
            file.close()
            raise
        self._file = file

    def release(self) -> None:
        """Free the lock; does nothing if it is not held."""
        if self._file is not None:
            # Closing the handle drops the lock on every platform.
            self._file.close()
            self._file = None
