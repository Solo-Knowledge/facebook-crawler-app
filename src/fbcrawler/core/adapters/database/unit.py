"""Run a short synchronous database job in a thread, in one transaction."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Iterator
from contextvars import ContextVar

from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory

_guard: ContextVar[Callable[[Session], None] | None] = ContextVar("write_guard", default=None)


@contextlib.contextmanager
def write_guard(check: Callable[[Session], None]) -> Iterator[None]:
    """Run `check` first in every guarded write transaction started inside the block.

    The check raises to refuse the write. Tasks created inside the block inherit it.
    """
    token = _guard.set(check)
    try:
        yield
    finally:
        _guard.reset(token)


def current_write_guard() -> Callable[[Session], None] | None:
    """The check of the active `write_guard`, for writers that do not use `transact`."""
    return _guard.get()


async def transact[T](
    factory: SessionFactory,
    job: Callable[[Session], T],
    *,
    write: bool,
    guarded: bool = True,
) -> T:
    """Run `job` with a session; commit when it returns, roll back when it raises.

    A write is first checked by the active `write_guard`, in the same transaction.
    """
    check = _guard.get() if write and guarded else None

    def run() -> T:
        session = factory()
        try:
            if write:
                session.connection(execution_options={"write_lock": True})
            if check is not None:
                check(session)
            result = job(session)
            session.commit()
            return result
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    return await asyncio.to_thread(run)
