"""Upgrading a version 1 or 2 SQLite file to the current schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from fbcrawler.core.adapters.database import engine, migrations
from fbcrawler.core.adapters.database.engine import (
    SCHEMA_VERSION,
    SchemaMismatchError,
    UpgradeError,
    open_database,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "database"
SCHEMA_V1 = FIXTURES / "schema_v1.sql"
SCHEMA_V2 = FIXTURES / "schema_v2.sql"

ROWS = """
INSERT INTO groups VALUES ('g1', 'ext-1', 'Nhóm thử', 'https://example.invalid/g',
  '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000');
INSERT INTO crawl_targets (id, group_id, enabled, priority, config, checkpoint)
  VALUES ('t1', 'g1', 1, 100, '{}', '{}');
INSERT INTO crawl_runs (id, installation_id, command, effective_config, runtime_status,
  started_at, summary) VALUES ('r1', 'inst', 'crawl', '{}', 'RUNNING',
  '2026-01-01 00:00:00.000000', '{}');
INSERT INTO crawl_attempts (id, run_id, target_id, attempt_number, profile_reference,
  work_kind, runtime_status, started_at, metrics) VALUES ('a1', 'r1', 't1', 1, 'p', 'DISCOVERY',
  'RUNNING', '2026-01-01 00:00:00.000000', '{}');
INSERT INTO posts (id, group_id, external_post_id, permalink, content_truncated,
  time_confidence, first_seen_at, last_seen_at, comment_unchanged_count, comment_failure_count)
  VALUES ('p1', 'g1', 'ep1', 'https://example.invalid/p', 0, 'EXACT',
  '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000', 0, 0);
INSERT INTO comments (id, post_id, external_comment_id, id_confidence, time_confidence,
  first_seen_at, last_seen_at) VALUES ('c1', 'p1', 'ec1', 'EXACT', 'EXACT',
  '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000');
INSERT INTO post_observations (attempt_id, post_id, content_outcome, evidence, observed_at)
  VALUES ('a1', 'p1', 'OK', '{}', '2026-01-01 00:00:00.000000');
INSERT INTO worker_nodes (id, hostname, last_heartbeat_at, created_at)
  VALUES ('w1', 'host', '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000');
INSERT INTO profile_accounts (id, facebook_account_id, status, first_seen_at)
  VALUES ('pa1', 'fb1', 'ACTIVE', '2026-01-01 00:00:00.000000');
INSERT INTO worker_profiles (id, worker_id, account_id, local_profile_key, session_status)
  VALUES ('wp1', 'w1', 'pa1', 'key', 'OK');
"""


def build_old(path: Path, version: int = 1) -> None:
    raw = sqlite3.connect(path)
    schema = SCHEMA_V1 if version == 1 else SCHEMA_V2
    raw.executescript(schema.read_text(encoding="utf-8"))
    raw.executescript(ROWS)
    raw.commit()
    raw.close()


def row_counts(path: Path) -> dict[str, int]:
    raw = sqlite3.connect(path)
    try:
        names = [
            r[0]
            for r in raw.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {n: raw.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        raw.close()


def user_version(path: Path) -> int:
    raw = sqlite3.connect(path)
    try:
        return int(raw.execute("PRAGMA user_version").fetchone()[0])
    finally:
        raw.close()


def shape(path: Path) -> dict[str, tuple[set[tuple[object, ...]], set[str]]]:
    raw = sqlite3.connect(path)
    try:
        result = {}
        for (table,) in raw.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            columns = {
                (c[1], c[2].upper(), c[3], c[5])
                for c in raw.execute(f'PRAGMA table_info("{table}")')
            }
            indexes = {i[1] for i in raw.execute(f'PRAGMA index_list("{table}")') if i[3] == "c"}
            result[table] = (columns, indexes)
        return result
    finally:
        raw.close()


@pytest.fixture
def v1_file(tmp_path: Path) -> Path:
    path = tmp_path / "data.db"
    build_old(path, 1)
    return path


@pytest.fixture(params=[1, 2], ids=["v1", "v2"])
def old_version(request: pytest.FixtureRequest) -> int:
    return int(request.param)


@pytest.fixture
def old_file(tmp_path: Path, old_version: int) -> Path:
    path = tmp_path / "data.db"
    build_old(path, old_version)
    return path


def test_upgrade_keeps_every_row_and_makes_a_backup(old_file: Path, old_version: int) -> None:
    before = row_counts(old_file)
    open_database(f"sqlite:///{old_file}")
    assert user_version(old_file) == SCHEMA_VERSION == 3
    after = row_counts(old_file)
    assert {t: after[t] for t in before} == before
    backups = list(old_file.parent.glob(f"*.v{old_version}-*.bak"))
    assert len(backups) == 1 and user_version(backups[0]) == old_version
    assert row_counts(backups[0]) == before


def test_upgraded_schema_equals_a_new_one(old_file: Path, tmp_path: Path) -> None:
    fresh = tmp_path / "new" / "fresh.db"
    fresh.parent.mkdir()
    open_database(f"sqlite:///{fresh}")
    open_database(f"sqlite:///{old_file}")
    assert shape(old_file) == shape(fresh)


def test_failed_upgrade_leaves_the_file_as_it_was(
    v1_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(connection: sqlite3.Connection) -> None:
        connection.execute("ALTER TABLE worker_profiles ADD COLUMN paused BOOLEAN DEFAULT 0")
        raise RuntimeError("SECRET-SQL boom")

    before = row_counts(v1_file)
    monkeypatch.setitem(migrations.MIGRATIONS, 1, broken)
    with pytest.raises(UpgradeError) as caught:
        open_database(f"sqlite:///{v1_file}")
    message = str(caught.value)
    assert "SECRET-SQL" not in message
    assert str(v1_file) in message and "RuntimeError" in message
    backup = caught.value.backup
    assert backup is not None and backup.exists() and str(backup) in message
    assert user_version(backup) == 1 and row_counts(backup) == before
    assert user_version(v1_file) == 1
    assert row_counts(v1_file) == before
    raw = sqlite3.connect(v1_file)
    try:
        columns = {c[1] for c in raw.execute("PRAGMA table_info(worker_profiles)")}
    finally:
        raw.close()
    assert "paused" not in columns


def test_backup_that_cannot_be_written_stops_the_upgrade(
    v1_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_copy(path: Path, target: Path) -> None:
        target.write_bytes(b"partial")
        raise OSError("disk full")

    before = row_counts(v1_file)
    monkeypatch.setattr(engine, "copy_database", failing_copy)
    with pytest.raises(UpgradeError) as caught:
        open_database(f"sqlite:///{v1_file}")
    assert caught.value.backup is None
    assert user_version(v1_file) == 1 and row_counts(v1_file) == before
    assert [p.name for p in v1_file.parent.iterdir() if ".bak" in p.name] == []


def test_rows_only_in_the_wal_are_in_the_backup(old_file: Path) -> None:
    holder = sqlite3.connect(old_file)
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("PRAGMA wal_autocheckpoint=0")
    holder.execute(
        "INSERT INTO groups VALUES ('g2', 'ext-2', 'Nhóm WAL', 'https://example.invalid/g2',"
        " '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000')"
    )
    holder.commit()
    try:
        open_database(f"sqlite:///{old_file}")
    finally:
        holder.close()
    (backup,) = old_file.parent.glob("*.v?-*.bak")
    assert row_counts(backup)["groups"] == 2
    assert row_counts(old_file)["groups"] == 2


def test_newer_file_is_refused_untouched_and_without_backup(tmp_path: Path) -> None:
    path = tmp_path / "newer.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE groups (id INTEGER)")
    raw.execute("PRAGMA user_version = 7")
    raw.commit()
    raw.close()
    before = path.read_bytes()
    with pytest.raises(SchemaMismatchError) as caught:
        open_database(f"sqlite:///{path}")
    assert "mới hơn" in str(caught.value)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["newer.db"]


def test_opening_a_current_file_makes_no_backup(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'a.db'}"
    open_database(url)
    open_database(url)
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".bak"] == []
