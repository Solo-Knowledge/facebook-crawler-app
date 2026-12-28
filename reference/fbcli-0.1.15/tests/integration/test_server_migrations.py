"""Integration tests for server Alembic migrations."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from tests.support.services import fixture_stack

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]


def test_server_migration_lifecycle(tmp_path: Path) -> None:
    from fbcli.adapters.database.migration import migrate_server, server_status

    with fixture_stack(tmp_path, services=["postgres"]) as stack:
        pg_url = stack.postgres_url
        assert pg_url is not None
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")

        # Initial status before migration
        status = server_status(sa_url)
        assert not status.initialized or status.current is None

        # Run migration
        rev = migrate_server(sa_url)
        assert rev is not None

        # Status after migration
        new_status = server_status(sa_url)
        assert new_status.initialized
        assert new_status.compatible
        assert new_status.current == new_status.head

        # Idempotent re-run
        rev2 = migrate_server(sa_url)
        assert rev2 == rev


def test_server_status_does_not_mutate_db(tmp_path: Path) -> None:
    """server_status is strictly read-only and must never create or mutate schema."""
    from fbcli.adapters.database.migration import server_status

    with fixture_stack(tmp_path, services=["postgres"]) as stack:
        pg_url = stack.postgres_url
        assert pg_url is not None
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")

        engine = create_engine(sa_url)
        with engine.connect() as conn:
            inspector = inspect(conn)
            initial_tables = inspector.get_table_names()

        # Calling server_status multiple times
        status1 = server_status(sa_url)
        status2 = server_status(sa_url)
        assert status1.current is None
        assert status2.current is None
        assert not status1.initialized
        assert not status2.initialized

        with engine.connect() as conn:
            inspector = inspect(conn)
            after_tables = inspector.get_table_names()

        assert initial_tables == after_tables
        engine.dispose()


def test_storage_identity_unaffected_by_credentials(tmp_path: Path) -> None:
    """Storage location resolution must not change with credentials alone."""
    from fbcli.adapters.database.engines import open_server
    from fbcli.adapters.database.identity import resolve_storage
    from fbcli.adapters.database.migration import migrate_server
    from fbcli.config.settings import Settings

    with fixture_stack(tmp_path, services=["postgres"]) as stack:
        pg_url = stack.postgres_url
        assert pg_url is not None
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)

        factory = open_server(sa_url)

        settings_cred1 = Settings(
            minio_endpoint="http://user1:pass1@minio.internal:9000",
            minio_bucket="fbcli-bucket",
            minio_prefix="raw/",
        )
        settings_cred2 = Settings(
            minio_endpoint="http://user2:different_pass@minio.internal:9000",
            minio_bucket="fbcli-bucket",
            minio_prefix="raw/",
        )

        loc1 = resolve_storage(factory, settings_cred1)
        loc2 = resolve_storage(factory, settings_cred2)

        # Same storage location row ID because endpoint identity is identical
        assert loc1.id == loc2.id
        assert loc1.endpoint_identity == "minio.internal:9000"
        assert loc2.endpoint_identity == "minio.internal:9000"


def test_tc_mig_02_server_upgrade_keeps_data(tmp_path: Path) -> None:
    """TC-MIG-02: Server migration preserves existing groups, posts, and database_id singleton."""
    from datetime import UTC, datetime
    from uuid import uuid4

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from fbcli.adapters.database.migration import migrate_server
    from fbcli.adapters.database.server.models import AppMetadata, Group, Post

    with fixture_stack(tmp_path, services=["postgres"]) as stack:
        pg_url = stack.postgres_url
        assert pg_url is not None
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")

        # Initial migration
        rev = migrate_server(sa_url)
        assert rev is not None

        engine = create_engine(sa_url)
        session_cls = sessionmaker(bind=engine)
        now = datetime.now(UTC)

        with session_cls() as session:
            meta = session.scalar(select(AppMetadata))
            assert meta is not None
            db_id = meta.database_id

            grp = Group(
                id=uuid4(),
                external_group_id=f"grp-mig-{uuid4().hex[:8]}",
                name="Mig Group",
                canonical_url="https://facebook.com/groups/mig",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(grp)
            p = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p-mig-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p-mig",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(p)
            session.commit()
            group_id = grp.id
            post_id = p.id

        # Re-run migration
        rev2 = migrate_server(sa_url)
        assert rev2 == rev

        with session_cls() as session:
            meta_after = session.scalar(select(AppMetadata))
            assert meta_after is not None
            assert meta_after.database_id == db_id

            grp_after = session.scalar(select(Group).where(Group.id == group_id))
            assert grp_after is not None
            assert grp_after.name == "Mig Group"

            p_after = session.scalar(select(Post).where(Post.id == post_id))
            assert p_after is not None
        engine.dispose()


def test_tc_mig_06_server_newer_schema_detection(tmp_path: Path) -> None:
    """TC-MIG-06: Server migration rejects newer schema version than code head."""
    from sqlalchemy import text

    from fbcli.adapters.database.migration import migrate_server, server_status
    from fbcli.domain.errors import CommandError

    with fixture_stack(tmp_path, services=["postgres"]) as stack:
        pg_url = stack.postgres_url
        assert pg_url is not None
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")

        migrate_server(sa_url)
        engine = create_engine(sa_url)
        with engine.connect() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = 's999_future'"))
            conn.commit()

        status = server_status(sa_url)
        assert status.compatible is False
        assert status.current == "s999_future"

        with pytest.raises(CommandError) as exc_info:
            migrate_server(sa_url)
        assert (
            "newer" in exc_info.value.message.lower()
            or "compatible" in exc_info.value.message.lower()
        )
        engine.dispose()
