"""Database engine and session factory creation."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fbcli.config.paths import Paths

SessionFactory = Callable[[], Session]


def open_local(paths: Paths) -> SessionFactory:
    """Create local SQLite engine and sessionmaker with foreign keys enabled."""
    paths.base.mkdir(parents=True, exist_ok=True)
    db_path = str(paths.state_db)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 5.0},
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection: sqlite3.Connection, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def open_server(db_url: str) -> SessionFactory:
    """Create server engine and session factory for PostgreSQL or SQL Server."""
    connect_args = {}
    if "postgresql" in db_url or "postgres" in db_url:
        connect_args = {"connect_timeout": 3}
    elif "mssql" in db_url:
        connect_args = {"login_timeout": 3}
    engine = create_engine(db_url, pool_pre_ping=True, connect_args=connect_args)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)
