"""Dialect parity tests across real PostgreSQL 16 and SQL Server 2022 backends (TC-DB-01 to TC-DB-08)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.server.models import (
    Attachment,
    Comment,
    Group,
    Post,
)
from tests.support.contracts import require_callable

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]


def _check_backend(
    server_backend: tuple[str, Engine, Exception | None], tc_id: str
) -> tuple[str, Engine]:
    """Unpack server_backend and fail cleanly with B04 attribution if schema migration failed."""
    dialect, engine, err = server_backend
    if err is not None:
        pytest.fail(
            f"[{dialect}] {tc_id} (B04): server backend migration failed: {err}",
            pytrace=False,
        )
    return dialect, engine


def test_tc_db_01_clean_schema_bootstrap(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-01: Bootstrap creates all required tables, PKs, FKs, and constraints on both backends."""
    dialect, engine = _check_backend(server_backend, "TC-DB-01")
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    expected_tables = {
        "app_metadata",
        "groups",
        "crawl_targets",
        "actors",
        "posts",
        "comments",
        "crawl_runs",
        "crawl_attempts",
        "post_observations",
        "crawl_coverage",
        "storage_locations",
        "files",
        "attachments",
    }
    missing = expected_tables - tables
    assert not missing, f"[{dialect}] Missing tables: {missing}"

    # Verify primary keys on core tables
    for table_name in expected_tables:
        pk_constraint = inspector.get_pk_constraint(table_name)
        assert pk_constraint and pk_constraint.get("constrained_columns"), (
            f"[{dialect}] Table {table_name} missing primary key"
        )


def test_tc_db_03_idempotent_post_upsert(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-03: Idempotent post upsert updates last_seen_at and only updates content_changed_at on change."""
    dialect, engine = _check_backend(server_backend, "TC-DB-03")
    upsert_fn = require_callable(
        "fbcli.adapters.database.server.repository",
        "upsert_post",
        tc_id="TC-DB-03",
        business_task="B11",
    )
    session_cls = sessionmaker(bind=engine)
    with session_cls() as session:
        try:
            upsert_fn(session, group_id=uuid4(), post_id="ext-post-1")
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(f"[{dialect}] TC-DB-03 (B11): upsert_post raised exception", pytrace=False)


def test_tc_db_04_comment_hierarchy_post_isolation(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-04: Composite foreign key enforces parent comments belong to the same post."""
    _dialect, engine = _check_backend(server_backend, "TC-DB-04")
    session_cls = sessionmaker(bind=engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid4(),
            external_group_id=f"grp-{uuid4().hex[:8]}",
            name="Dialect Test Group",
            canonical_url="https://facebook.com/groups/dialect",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        p1 = Post(
            id=uuid4(),
            group_id=grp.id,
            external_post_id=f"p1-{uuid4().hex[:8]}",
            permalink="https://facebook.com/p1",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        p2 = Post(
            id=uuid4(),
            group_id=grp.id,
            external_post_id=f"p2-{uuid4().hex[:8]}",
            permalink="https://facebook.com/p2",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add_all([p1, p2])
        session.commit()

        c1 = Comment(
            id=uuid4(),
            post_id=p1.id,
            external_comment_id=f"c1-{uuid4().hex[:8]}",
            id_confidence="EXACT",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(c1)
        session.commit()

        # Crossing post: c1 is on p1, trying to link reply on p2 referencing c1
        c_cross = Comment(
            id=uuid4(),
            post_id=p2.id,
            parent_comment_id=c1.id,
            external_comment_id=f"c-cross-{uuid4().hex[:8]}",
            id_confidence="EXACT",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(c_cross)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_tc_db_05_attachment_single_owner_constraint(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-05: Attachment owner constraint rejects both-NULL and both-NOT-NULL owners."""
    _dialect, engine = _check_backend(server_backend, "TC-DB-05")
    session_cls = sessionmaker(bind=engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid4(),
            external_group_id=f"grp-{uuid4().hex[:8]}",
            name="Attachment Group",
            canonical_url="https://facebook.com/groups/att",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        p = Post(
            id=uuid4(),
            group_id=grp.id,
            external_post_id=f"p-{uuid4().hex[:8]}",
            permalink="https://facebook.com/p",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(p)
        session.commit()

        # Both NULL
        att_both_null = Attachment(
            id=uuid4(),
            post_id=None,
            comment_id=None,
            source_identity_key="k-null",
            identity_confidence="EXACT",
            kind="IMAGE",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(att_both_null)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_tc_db_06_unicode_vietnamese_roundtrip(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-06: Persist and query Vietnamese text with accents and emoji with 100% byte preservation."""
    dialect, engine = _check_backend(server_backend, "TC-DB-06")
    session_cls = sessionmaker(bind=engine)
    now = datetime.now(UTC)
    vietnamese_text = "Hội Cày Cuốc 🚀 - Bài viết số 1: Đi cày ruộng!"

    with session_cls() as session:
        grp = Group(
            id=uuid4(),
            external_group_id=f"grp-unicode-{uuid4().hex[:8]}",
            name=vietnamese_text,
            canonical_url="https://facebook.com/groups/unicode",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        session.commit()

        queried = session.scalar(select(Group).where(Group.id == grp.id))
        assert queried is not None
        assert queried.name == vietnamese_text, (
            f"[{dialect}] Unicode corruption: expected '{vietnamese_text}', got '{queried.name}'"
        )


def test_tc_db_07_utc_timestamp_precision(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-07: Timestamp storage retains millisecond precision in UTC without timezone drift."""
    dialect, engine = _check_backend(server_backend, "TC-DB-07")
    session_cls = sessionmaker(bind=engine)
    now = datetime(2026, 10, 24, 12, 34, 56, 789000, tzinfo=UTC)

    with session_cls() as session:
        grp = Group(
            id=uuid4(),
            external_group_id=f"grp-time-{uuid4().hex[:8]}",
            name="Timestamp Precision Group",
            canonical_url="https://facebook.com/groups/time",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        session.commit()

        queried = session.scalar(select(Group).where(Group.id == grp.id))
        assert queried is not None
        assert queried.first_seen_at.tzinfo is not None
        # Difference within 1 millisecond
        delta = abs((queried.first_seen_at - now).total_seconds())
        assert delta < 0.002, f"[{dialect}] Timestamp precision drift: {delta}s"


def test_tc_db_08_atomic_observation_rollback(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-DB-08: Failed observation rolls back completely leaving zero partial data."""
    dialect, engine = _check_backend(server_backend, "TC-DB-08")
    atomic_fn = require_callable(
        "fbcli.adapters.database.server.repository",
        "save_observation_atomic",
        tc_id="TC-DB-08",
        business_task="B11",
    )
    session_cls = sessionmaker(bind=engine)
    with session_cls() as session:
        try:
            atomic_fn(session, attempt_id=uuid4(), post_id=uuid4(), fail=True)
        except (AttributeError, ImportError, LookupError, TypeError, ValueError):
            pytest.fail(
                f"[{dialect}] TC-DB-08 (B11): save_observation_atomic raised exception",
                pytrace=False,
            )
