"""The write guard: a refused write leaves nothing behind."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import Group
from fbcrawler.core.adapters.database.unit import transact, write_guard
from fbcrawler.core.adapters.database.work import HoldLostError


def refuse(session: Session) -> None:
    raise HoldLostError


def insert_group(session: Session) -> None:
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    session.add(
        Group(
            id=uuid4(),
            external_group_id=str(uuid4()),
            name="Nhóm thử",
            canonical_url="https://example.invalid/groups/1",
            first_seen_at=now,
            last_seen_at=now,
        )
    )


def count(database: SessionFactory) -> int:
    with database() as session:
        return session.scalar(select(func.count()).select_from(Group)) or 0


async def test_guard_refuses_the_write_in_the_same_transaction(database: SessionFactory) -> None:
    with write_guard(refuse), pytest.raises(HoldLostError):
        await transact(database, insert_group, write=True)
    assert count(database) == 0


async def test_guard_leaves_reads_and_unguarded_writes_alone(database: SessionFactory) -> None:
    with write_guard(refuse):
        await transact(database, lambda s: s.scalar(select(func.count(Group.id))), write=False)
        await transact(database, insert_group, write=True, guarded=False)
    assert count(database) == 1


async def test_guard_reaches_tasks_started_inside_and_ends_with_the_block(
    database: SessionFactory,
) -> None:
    with write_guard(refuse):
        task = asyncio.create_task(transact(database, insert_group, write=True))
        with pytest.raises(HoldLostError):
            await task
    await transact(database, insert_group, write=True)
    assert count(database) == 1
