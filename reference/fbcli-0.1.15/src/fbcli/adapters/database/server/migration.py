"""Database migration orchestration and server engines for PostgreSQL and SQL Server."""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from fbcli.domain.errors import CommandError
from fbcli.domain.identities import SchemaStatus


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
        # Connection failure or uninitialized database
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


def open_server(db_url: str) -> sessionmaker[Session]:
    """Create server engine and session factory for PostgreSQL or SQL Server."""
    engine = create_engine(db_url, pool_pre_ping=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)
