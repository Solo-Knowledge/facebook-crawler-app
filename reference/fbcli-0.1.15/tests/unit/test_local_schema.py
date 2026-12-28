"""Tests for SQLite local schema and constraints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.migration import migrate_local
from fbcli.config.paths import resolve_paths


@pytest.fixture
def local_session_factory(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    migrate_local(paths)
    return open_local(paths)


def test_tables_and_fk_enforcement(local_session_factory) -> None:
    session = local_session_factory()
    try:
        # FKs must be enabled: inserting profile_scan with non-existent profile_id fails
        fake_profile_id = str(uuid.uuid4())
        scan_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO profile_scans (id, profile_id, started_at, runtime_status, outcome, evidence) "
                    "VALUES (:id, :profile_id, :started_at, :runtime_status, :outcome, :evidence)"
                ),
                {
                    "id": scan_id,
                    "profile_id": fake_profile_id,
                    "started_at": now,
                    "runtime_status": "RUNNING",
                    "outcome": "COMPLETE",
                    "evidence": "{}",
                },
            )
            session.commit()
    finally:
        session.close()


def test_unique_active_profile_name(local_session_factory) -> None:
    session = local_session_factory()
    try:
        p1_id = str(uuid.uuid4())
        p2_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()

        session.execute(
            text(
                "INSERT INTO profiles (id, name, relative_path, session_status, created_at) "
                "VALUES (:id, :name, :relative_path, :session_status, :created_at)"
            ),
            {
                "id": p1_id,
                "name": "Profile Alpha",
                "relative_path": "profiles/alpha",
                "session_status": "UNKNOWN",
                "created_at": now,
            },
        )
        session.commit()

        # Duplicate name among active profiles must fail
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO profiles (id, name, relative_path, session_status, created_at) "
                    "VALUES (:id, :name, :relative_path, :session_status, :created_at)"
                ),
                {
                    "id": p2_id,
                    "name": "Profile Alpha",
                    "relative_path": "profiles/alpha_2",
                    "session_status": "UNKNOWN",
                    "created_at": now,
                },
            )
            session.commit()
    finally:
        session.rollback()
        session.close()


def test_soft_deleted_profile_allows_name_and_account_reuse(local_session_factory) -> None:
    session = local_session_factory()
    try:
        p1_id = str(uuid.uuid4())
        p2_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()

        session.execute(
            text(
                "INSERT INTO profiles (id, name, relative_path, facebook_account_id, session_status, created_at, deleted_at) "
                "VALUES (:id, :name, :relative_path, :fb_id, :session_status, :created_at, :deleted_at)"
            ),
            {
                "id": p1_id,
                "name": "Reused Name",
                "relative_path": "profiles/p1",
                "fb_id": "fb_12345",
                "session_status": "UNKNOWN",
                "created_at": now,
                "deleted_at": now,  # soft deleted
            },
        )
        session.commit()

        # Reusing name and facebook_account_id on active profile succeeds
        session.execute(
            text(
                "INSERT INTO profiles (id, name, relative_path, facebook_account_id, session_status, created_at) "
                "VALUES (:id, :name, :relative_path, :fb_id, :session_status, :created_at)"
            ),
            {
                "id": p2_id,
                "name": "Reused Name",
                "relative_path": "profiles/p2",
                "fb_id": "fb_12345",
                "session_status": "UNKNOWN",
                "created_at": now,
            },
        )
        session.commit()
    finally:
        session.close()
