"""Opening the SQLite file: versioning, refusal of other databases, UTC datetimes."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError

from fbcrawler.core.adapters.database.engine import (
    SCHEMA_VERSION,
    SchemaMismatchError,
    UnsupportedDatabaseError,
    open_database,
)
from fbcrawler.core.adapters.database.models import Group


def _group(when: datetime) -> Group:
    return Group(
        id=uuid4(),
        external_group_id=str(uuid4()),
        name="Nhóm thử",
        canonical_url="https://example.invalid/g",
        first_seen_at=when,
        last_seen_at=when,
    )


def test_reopening_an_existing_file_keeps_working(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'a.db'}"
    first = open_database(url)
    with first.begin() as session:
        session.add(_group(datetime.now(UTC)))
    second = open_database(url)
    with second() as session:
        assert session.query(Group).count() == 1
    with sqlite3.connect(tmp_path / "a.db") as raw:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 1


def test_other_schema_version_is_refused_and_file_is_untouched(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE groups (id INTEGER)")
    raw.execute("PRAGMA user_version = 7")
    raw.commit()
    raw.close()
    before = path.read_bytes()
    with pytest.raises(SchemaMismatchError) as caught:
        open_database(f"sqlite:///{path}")
    assert caught.value.path == path
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["old.db"]


@pytest.mark.parametrize(
    "url",
    [
        "mssql+pymssql://nguoidung:matkhau-bi-mat@may-chu/csdl",
        "postgresql+psycopg://nguoidung:matkhau-bi-mat@may-chu/csdl",
    ],
)
def test_other_databases_are_unsupported_without_leaking_the_password(url: str) -> None:
    with pytest.raises(UnsupportedDatabaseError) as caught:
        open_database(url)
    assert "matkhau-bi-mat" not in str(caught.value)
    assert "matkhau-bi-mat" not in repr(caught.value)


def test_datetimes_come_back_as_utc(tmp_path: Path) -> None:
    factory = open_database(f"sqlite:///{tmp_path / 'u.db'}")
    local = datetime(2026, 1, 2, 10, 0, tzinfo=timezone(timedelta(hours=7)))
    group = _group(local)
    with factory.begin() as session:
        session.add(group)
    with factory() as session:
        stored = session.get(Group, group.id)
        assert stored is not None
        assert stored.first_seen_at.tzinfo is UTC
        assert stored.first_seen_at == datetime(2026, 1, 2, 3, 0, tzinfo=UTC)


def test_naive_datetime_is_rejected(tmp_path: Path) -> None:
    factory = open_database(f"sqlite:///{tmp_path / 'n.db'}")
    with pytest.raises((ValueError, StatementError)) as caught, factory.begin() as session:
        session.add(_group(datetime(2026, 1, 1, 0, 0)))
    assert isinstance(caught.value, ValueError) or isinstance(caught.value.orig, ValueError)  # type: ignore[union-attr]


def test_connections_enforce_pragmas(tmp_path: Path) -> None:
    factory = open_database(f"sqlite:///{tmp_path / 'p.db'}")
    with factory() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert session.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert session.execute(text("PRAGMA busy_timeout")).scalar() == 5000
