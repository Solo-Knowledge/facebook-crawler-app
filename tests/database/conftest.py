"""Database fixtures: a throwaway SQLite file with one group and one attempt."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcrawler.core.adapters.database.engine import SessionFactory, open_database
from fbcrawler.core.adapters.database.models import (
    CrawlAttempt,
    CrawlRun,
    CrawlTarget,
    Group,
)


@dataclass(frozen=True)
class AttemptIds:
    run_id: UUID
    attempt_id: UUID
    group_id: UUID
    target_id: UUID


def make_attempt(database: SessionFactory, name: str = "g") -> AttemptIds:
    """Insert a group, its target, one run and one attempt."""
    now = datetime.now(UTC)
    ids = AttemptIds(uuid4(), uuid4(), uuid4(), uuid4())
    with database.begin() as session:
        session.add(
            Group(
                id=ids.group_id,
                external_group_id=f"ext-{name}-{ids.group_id}",
                name="Nhóm thử",
                canonical_url="https://example.invalid/groups/1",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        session.flush()
        session.add(CrawlTarget(id=ids.target_id, group_id=ids.group_id))
        session.add(
            CrawlRun(
                id=ids.run_id,
                installation_id="test",
                command="run",
                runtime_status="RUNNING",
                started_at=now,
            )
        )
        session.flush()
        session.add(
            CrawlAttempt(
                id=ids.attempt_id,
                run_id=ids.run_id,
                target_id=ids.target_id,
                attempt_number=1,
                profile_reference="profile-1",
                work_kind="feed",
                runtime_status="RUNNING",
                started_at=now,
            )
        )
    return ids


@pytest.fixture
def database(tmp_path: Path) -> SessionFactory:
    return open_database(f"sqlite:///{tmp_path / 'test.db'}")


@pytest.fixture
def attempt(database: SessionFactory) -> AttemptIds:
    return make_attempt(database)
