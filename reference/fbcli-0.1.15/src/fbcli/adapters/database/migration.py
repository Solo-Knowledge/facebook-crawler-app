"""Database migration orchestration for local SQLite."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from fbcli.adapters.runtime.locks import resource_lock
from fbcli.config.paths import Paths
from fbcli.domain.errors import CommandError
from fbcli.domain.identities import SchemaStatus


def _get_local_alembic_config(paths: Paths) -> tuple[Config, str]:
    """Build programmatic Alembic Config pointing to packaged migrations/local."""
    file_path = Path(__file__).resolve()
    candidates = [
        file_path.parents[4] / "migrations" / "local",
        file_path.parents[3] / "migrations" / "local",
    ]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / "migrations" / "local")

    migration_dir = next((c for c in candidates if c.exists()), candidates[-1])

    cfg = Config()
    cfg.set_main_option("script_location", str(migration_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{paths.state_db}")

    script = ScriptDirectory.from_config(cfg)
    head_rev = script.get_current_head() or "l001_initial"
    return cfg, head_rev


def local_status(paths: Paths) -> SchemaStatus:
    """Read local schema revision without creating SQLite file."""
    cfg, head_rev = _get_local_alembic_config(paths)

    if not paths.state_db.exists():
        return SchemaStatus(
            current=None,
            head=head_rev,
            compatible=True,
            initialized=False,
        )

    engine = create_engine(f"sqlite:///{paths.state_db}")
    with engine.connect() as conn:
        inspector = inspect(conn)
        if "alembic_version" not in inspector.get_table_names():
            return SchemaStatus(
                current=None,
                head=head_rev,
                compatible=False,
                initialized=False,
            )

        res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        current = res[0] if res else None

    # Check compatibility
    script = ScriptDirectory.from_config(cfg)
    all_revs = {rev.revision for rev in script.walk_revisions()}
    compatible = current in all_revs if current is not None else False

    return SchemaStatus(
        current=current,
        head=head_rev,
        compatible=compatible,
        initialized=True,
    )


def backup_sqlite(paths: Paths) -> Path | None:
    """Backup SQLite database using SQLite backup API."""
    if not paths.state_db.exists():
        return None

    paths.base.mkdir(parents=True, exist_ok=True)
    backup_path = paths.base / "state.sqlite.backup"

    source = sqlite3.connect(str(paths.state_db))
    dest = sqlite3.connect(str(backup_path))
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()

    return backup_path


def migrate_local(paths: Paths) -> str:
    """Upgrade local SQLite database to head under exclusive lock with backup."""
    cfg, head_rev = _get_local_alembic_config(paths)

    with resource_lock(paths, "db", "local_migration"):
        status = local_status(paths)
        if status.initialized and not status.compatible and status.current:
            raise CommandError(
                code="INCOMPATIBLE_SCHEMA",
                message=f"Local schema revision '{status.current}' is newer or incompatible with code head '{head_rev}'.",
                exit_code=1,
            )

        # Backup existing database before migration
        if paths.state_db.exists():
            backup_sqlite(paths)

        paths.base.mkdir(parents=True, exist_ok=True)
        command.upgrade(cfg, "head")

    return head_rev


def _get_server_alembic_config(db_url: str) -> tuple[Config, str]:
    """Build programmatic Alembic Config pointing to packaged migrations/server."""
    file_path = Path(__file__).resolve()
    candidates = [
        file_path.parents[4] / "migrations" / "server",
        file_path.parents[3] / "migrations" / "server",
    ]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / "migrations" / "server")

    migration_dir = next((c for c in candidates if c.exists()), candidates[-1])

    cfg = Config()
    cfg.set_main_option("script_location", str(migration_dir))
    cfg.set_main_option("sqlalchemy.url", db_url)

    script = ScriptDirectory.from_config(cfg)
    head_rev = script.get_current_head() or "s001_initial"
    return cfg, head_rev


def server_status(db_url: str) -> SchemaStatus:
    """Read server schema revision without requiring initialization."""
    cfg, head_rev = _get_server_alembic_config(db_url)

    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            inspector = inspect(conn)
            if "alembic_version" not in inspector.get_table_names():
                return SchemaStatus(
                    current=None,
                    head=head_rev,
                    compatible=True,
                    initialized=False,
                )

            res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
            current = res[0] if res else None
    except (SQLAlchemyError, DBAPIError, OSError):
        return SchemaStatus(
            current=None,
            head=head_rev,
            compatible=True,
            initialized=False,
        )

    script = ScriptDirectory.from_config(cfg)
    all_revs = {rev.revision for rev in script.walk_revisions()}
    compatible = current in all_revs if current is not None else False

    return SchemaStatus(
        current=current,
        head=head_rev,
        compatible=compatible,
        initialized=True,
    )


def migrate_server(db_url: str) -> str:
    """Upgrade server database to head revision."""
    cfg, head_rev = _get_server_alembic_config(db_url)

    status = server_status(db_url)
    if status.initialized and not status.compatible and status.current:
        raise CommandError(
            code="INCOMPATIBLE_SCHEMA",
            message=f"Server schema revision '{status.current}' is newer or incompatible with code head '{head_rev}'.",
            exit_code=1,
        )

    command.upgrade(cfg, "head")
    return head_rev
