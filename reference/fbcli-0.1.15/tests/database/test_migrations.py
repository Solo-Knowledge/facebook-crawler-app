"""Migration lifecycle and failure recovery tests across PostgreSQL and SQL Server (TC-MIG-01 to TC-MIG-06)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.migration import migrate_server, server_status
from fbcli.adapters.database.server.models import AppMetadata, Group, Post
from fbcli.domain.errors import CommandError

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


def _get_sa_url(engine: Engine) -> str:
    """Retrieve unmasked database URL for migration operations."""
    url: str | None = getattr(engine, "_fbcli_sa_url", None)
    if url is not None:
        return url
    return engine.url.render_as_string(hide_password=False)


def test_tc_mig_01_server_empty_upgrade(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-01: Bootstrap empty database upgrade to head sets alembic_version and tables."""
    dialect, engine = _check_backend(server_backend, "TC-MIG-01")
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    assert "alembic_version" in tables, f"[{dialect}] alembic_version table missing"
    with engine.connect() as conn:
        row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        assert row is not None, f"[{dialect}] alembic_version is empty"
        assert row[0] == "s002_stateless_architecture", f"[{dialect}] Unexpected version: {row[0]}"


def test_tc_mig_02_server_upgrade_keeps_data(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-02: Existing data and singleton database_id preserved on migration re-run."""
    dialect, engine = _check_backend(server_backend, "TC-MIG-02")
    sa_url = _get_sa_url(engine)
    session_cls = sessionmaker(bind=engine)
    now = datetime.now(UTC)

    with session_cls() as session:
        meta = session.scalar(select(AppMetadata))
        assert meta is not None
        db_id = meta.database_id

        grp = Group(
            id=uuid4(),
            external_group_id=f"grp-mig2-{uuid4().hex[:8]}",
            name="Migration Preserved Group",
            canonical_url="https://facebook.com/groups/mig2",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(grp)
        p = Post(
            id=uuid4(),
            group_id=grp.id,
            external_post_id=f"p-mig2-{uuid4().hex[:8]}",
            permalink="https://facebook.com/p-mig2",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(p)
        session.commit()
        group_id = grp.id
        post_id = p.id

    # Re-run migration
    rev = migrate_server(sa_url)
    assert rev == "s002_stateless_architecture"

    with session_cls() as session:
        meta_after = session.scalar(select(AppMetadata))
        assert meta_after is not None
        assert meta_after.database_id == db_id, f"[{dialect}] database_id mutated"

        grp_after = session.scalar(select(Group).where(Group.id == group_id))
        assert grp_after is not None
        assert grp_after.name == "Migration Preserved Group"

        p_after = session.scalar(select(Post).where(Post.id == post_id))
        assert p_after is not None


def test_tc_mig_03_server_downgrade_disposable_revision(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-03: Downgrade one supported disposable revision returns schema cleanly."""
    _dialect, engine = _check_backend(server_backend, "TC-MIG-03")
    sa_url = _get_sa_url(engine)
    fixture_dir = (
        Path(__file__).resolve().parents[1] / "fixtures" / "migrations" / "server_isolated"
    )

    cfg = Config()
    cfg.set_main_option("script_location", str(fixture_dir))
    cfg.set_main_option("sqlalchemy.url", sa_url)

    # Upgrade to head (s002)
    command.upgrade(cfg, "head")

    inspector = inspect(engine)
    assert "server_items" in inspector.get_table_names()
    cols = {c["name"] for c in inspector.get_columns("server_items")}
    assert "status" in cols

    # Downgrade -1 (back to s001)
    command.downgrade(cfg, "-1")

    inspector_after = inspect(engine)
    assert "server_items" in inspector_after.get_table_names()
    cols_after = {c["name"] for c in inspector_after.get_columns("server_items")}
    assert "status" not in cols_after

    # Downgrade to base clean up
    command.downgrade(cfg, "base")
    inspector_base = inspect(engine)
    assert "server_items" not in inspector_base.get_table_names()


def test_tc_mig_04_server_broken_migration_resilience(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-04: Failed migration halts without advancing revision and rolls back per D03."""
    dialect, engine = _check_backend(server_backend, "TC-MIG-04")
    sa_url = _get_sa_url(engine)
    fixture_dir = Path(__file__).resolve().parents[1] / "fixtures" / "migrations" / "server_broken"

    cfg = Config()
    cfg.set_main_option("script_location", str(fixture_dir))
    cfg.set_main_option("sqlalchemy.url", sa_url)

    # Baseline upgrade to s001
    command.upgrade(cfg, "s001")

    # Attempt broken migration s002_broken
    with pytest.raises((SQLAlchemyError, DBAPIError)):
        command.upgrade(cfg, "head")

    # Revision must NEVER have advanced to s002_broken in version table
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT version_num FROM alembic_version_broken_fixture")
        ).fetchone()
        assert row is not None
        assert row[0] == "s001", f"[{dialect}] Version falsely advanced: {row[0]}"

    # Transaction rollback verification where transactional DDL supported (PostgreSQL)
    if dialect == "postgres":
        inspector = inspect(engine)
        assert "broken_server_table" not in inspector.get_table_names(), (
            f"[{dialect}] Partial DDL table leaked despite migration failure"
        )

    # Clean up fixture tables
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS server_items"))
        conn.execute(text("DROP TABLE IF EXISTS alembic_version_broken_fixture"))


def test_tc_mig_05_server_status_read_only_across_dialects(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-05: server_status is strictly read-only and emits zero writes or schema mutations."""
    dialect, engine = _check_backend(server_backend, "TC-MIG-05")
    sa_url = _get_sa_url(engine)

    inspector = inspect(engine)
    tables_before = sorted(inspector.get_table_names())

    status1 = server_status(sa_url)
    status2 = server_status(sa_url)

    assert status1.initialized is True
    assert status1.compatible is True
    assert status1.current == "s002_stateless_architecture"
    assert status2.initialized is True

    inspector_after = inspect(engine)
    tables_after = sorted(inspector_after.get_table_names())

    assert tables_before == tables_after, f"[{dialect}] Schema mutated by server_status call"


def test_tc_mig_06_server_newer_schema_detection(
    server_backend: tuple[str, Engine, Exception | None],
) -> None:
    """TC-MIG-06: Reject server schema revision newer than code head with INCOMPATIBLE_SCHEMA."""
    dialect, engine = _check_backend(server_backend, "TC-MIG-06")
    sa_url = _get_sa_url(engine)

    with engine.connect() as conn:
        original_row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        original_rev = original_row[0] if original_row else "s002_stateless_architecture"
        conn.execute(text("UPDATE alembic_version SET version_num = 's999_future'"))
        conn.commit()

    try:
        status = server_status(sa_url)
        assert status.compatible is False, f"[{dialect}] Expected incompatible status"
        assert status.current == "s999_future"

        with pytest.raises(CommandError) as exc_info:
            migrate_server(sa_url)
        assert exc_info.value.code == "INCOMPATIBLE_SCHEMA"
        assert (
            "newer" in exc_info.value.message.lower()
            or "compatible" in exc_info.value.message.lower()
        )
    finally:
        with engine.connect() as conn:
            conn.execute(
                text("UPDATE alembic_version SET version_num = :rev"),
                {"rev": original_rev},
            )
            conn.commit()
