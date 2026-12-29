"""OS file-based advisory locking for profiles, resources, and strict lock hierarchy."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from contextvars import ContextVar, Token
from types import TracebackType

import portalocker

from fbcli.config.paths import Paths
from fbcli.domain.errors import CommandError

LOCK_LEVELS = {
    "coordinator": 1,
    "group": 2,
    "profile": 3,
    "account": 3,
    "version": 4,
}

_HELD_LOCKS: ContextVar[tuple[tuple[str, str, int], ...]] = ContextVar("_HELD_LOCKS", default=())


class LockOrderError(CommandError):
    """Raised when lock acquisition violates the strict hierarchy."""

    def __init__(self, message: str) -> None:
        super().__init__(code="LOCK_ORDER_VIOLATION", message=message, exit_code=1)


logger = logging.getLogger(__name__)


class _LockContext:
    def __init__(self, mgr: LockManager, kind: str, key: str, timeout: float = 10.0) -> None:
        self.mgr = mgr
        self.kind = kind
        self.key = key
        self.timeout = timeout
        self.level = LOCK_LEVELS.get(kind, 10)
        self.token: Token[tuple[tuple[str, str, int], ...]] | None = None
        self.portalocker_lock: portalocker.Lock | None = None

    def _check_order(self) -> None:
        held = _HELD_LOCKS.get()
        for h_kind, h_key, h_level in held:
            if h_level > self.level:
                raise LockOrderError(
                    f"Lock order violation/inversion: cannot acquire {self.kind} (level {self.level}) while holding {h_kind} (level {h_level})"
                )
            if h_level == self.level and self.key <= h_key:
                raise LockOrderError(
                    f"Lock order violation/inversion: same-level locks must be acquired in ascending ID order ('{self.key}' after '{h_key}')"
                )

    def _acquire_file_lock(self) -> None:
        lock_file = self.mgr.lock_dir / f"{self.kind}_{self.key}.lock"
        self.portalocker_lock = portalocker.Lock(str(lock_file), timeout=self.timeout)
        self.portalocker_lock.acquire()

    def _release_file_lock(self) -> None:
        if self.portalocker_lock:
            try:
                self.portalocker_lock.release()
            except (OSError, portalocker.LockException):
                pass
            self.portalocker_lock = None

    def __enter__(self) -> None:
        self._check_order()
        self.token = _HELD_LOCKS.set(_HELD_LOCKS.get() + ((self.kind, self.key, self.level),))
        try:
            self._acquire_file_lock()
        except BaseException:
            if self.token:
                _HELD_LOCKS.reset(self.token)
                self.token = None
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            self._release_file_lock()
        finally:
            if self.token:
                _HELD_LOCKS.reset(self.token)
                self.token = None

    async def __aenter__(self) -> None:
        self._check_order()
        self.token = _HELD_LOCKS.set(_HELD_LOCKS.get() + ((self.kind, self.key, self.level),))
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._acquire_file_lock)
        except BaseException:
            if self.token:
                _HELD_LOCKS.reset(self.token)
                self.token = None
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._release_file_lock)
        finally:
            if self.token:
                _HELD_LOCKS.reset(self.token)
                self.token = None


class _MultiLockContext:
    def __init__(self, mgr: LockManager, kind: str, keys: Sequence[str]) -> None:
        self.mgr = mgr
        self.kind = kind
        self.sorted_keys = sorted(set(keys))
        self.contexts = [_LockContext(mgr, kind, k) for k in self.sorted_keys]

    def __enter__(self) -> None:
        entered = []
        try:
            for ctx in self.contexts:
                ctx.__enter__()
                entered.append(ctx)
        except BaseException:
            for ctx in reversed(entered):
                try:
                    ctx.__exit__(None, None, None)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed cleaning up context on error: %s", exc)
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        for ctx in reversed(self.contexts):
            try:
                ctx.__exit__(exc_type, exc_val, exc_tb)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Failed releasing multi-lock context: %s", exc)

    async def __aenter__(self) -> None:
        entered = []
        try:
            for ctx in self.contexts:
                await ctx.__aenter__()
                entered.append(ctx)
        except BaseException:
            for ctx in reversed(entered):
                try:
                    await ctx.__aexit__(None, None, None)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed cleaning up async context on error: %s", exc)
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        for ctx in reversed(self.contexts):
            try:
                await ctx.__aexit__(exc_type, exc_val, exc_tb)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Failed releasing async multi-lock context: %s", exc)


class LockManager:
    """Manages hierarchical file-based advisory locks preventing deadlocks."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.paths.base.mkdir(parents=True, exist_ok=True)
        self.lock_dir = self.paths.base / "locks"
        self.lock_dir.mkdir(exist_ok=True)

    def lock(self, kind: str, key: str, timeout: float = 10.0) -> _LockContext:
        """Acquire single resource lock enforcing hierarchy."""
        return _LockContext(self, kind, key, timeout=timeout)

    def multi_lock(self, kind: str, keys: Sequence[str]) -> _MultiLockContext:
        """Acquire multiple locks at the same level sorted deterministically by key."""
        return _MultiLockContext(self, kind, keys)


def resource_lock(paths: Paths, kind: str, key: str) -> _LockContext:
    """Acquire exclusive file lock using portalocker."""
    mgr = LockManager(paths)
    return mgr.lock(kind, key)
