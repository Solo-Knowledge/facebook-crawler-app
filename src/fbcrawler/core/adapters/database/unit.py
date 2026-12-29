"""Run a short synchronous database job in a thread, in one transaction."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory


async def transact[T](factory: SessionFactory, job: Callable[[Session], T], *, write: bool) -> T:
    """Run `job` with a session; commit when it returns, roll back when it raises."""

    def run() -> T:
        session = factory()
        try:
            if write:
                session.connection(execution_options={"write_lock": True})
            result = job(session)
            session.commit()
            return result
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    return await asyncio.to_thread(run)
