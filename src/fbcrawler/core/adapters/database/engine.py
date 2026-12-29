"""Open the SQLite file: version check, pragmas and UTC datetimes."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, create_engine, event, insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from fbcrawler.core.adapters.database.models import AppMetadata, Base

SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 5000
SQLITE_DRIVERS = frozenset({"sqlite", "sqlite+pysqlite"})

SessionFactory = sessionmaker[Session]


class UnsupportedDatabaseError(Exception):
    """The configured database is not SQLite."""


class SchemaMismatchError(Exception):
    """The file has tables of another schema version; it is never modified."""

    def __init__(self, path: Path, found: int) -> None:
        super().__init__(
            f"File dữ liệu {path} có phiên bản cấu trúc {found}, "
            f"bản này cần {SCHEMA_VERSION}. Hãy chọn một file mới trong cấu hình."
        )
        self.path = path
        self.found = found


def open_database(url: str) -> SessionFactory:
    """Open (and create when new) the SQLite database at ``url``."""
    parsed = _parse(url)
    path = Path(parsed.database) if parsed.database and parsed.database != ":memory:" else None
    if path is not None:
        _check_version(path)
    engine = _create_engine(parsed)
    _initialize(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _parse(url: str) -> URL:
    # Never put the URL itself in a message: it may hold a password.
    try:
        parsed = make_url(url)
    except ArgumentError:
        raise UnsupportedDatabaseError("Địa chỉ database không hợp lệ.") from None
    if parsed.drivername not in SQLITE_DRIVERS:
        raise UnsupportedDatabaseError(
            f"Bản này chưa hỗ trợ database loại '{parsed.get_backend_name()}'; chỉ dùng SQLite."
        )
    return parsed


def _check_version(path: Path) -> None:
    """Refuse a file of another schema version, reading it without writing a byte."""
    if not path.exists() or path.stat().st_size == 0:
        return
    raw = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        has_tables = raw.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
        found = int(raw.execute("PRAGMA user_version").fetchone()[0])
    finally:
        raw.close()
    if has_tables and found != SCHEMA_VERSION:
        raise SchemaMismatchError(path, found)


def _create_engine(url: URL) -> Engine:
    engine = create_engine(
        url,
        connect_args={"timeout": BUSY_TIMEOUT_MS / 1000},
        hide_parameters=True,  # statement errors must not carry post content
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: sqlite3.Connection, _record: object) -> None:
        # Manual transactions: see _on_begin.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(connection: Any) -> None:
        # A writer that starts as a reader cannot be upgraded when another writer
        # is active, and busy_timeout does not help; take the write lock up front.
        immediate = connection.get_execution_options().get("write_lock", False)
        connection.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")

    return engine


def _initialize(engine: Engine) -> None:
    with engine.connect().execution_options(write_lock=True) as connection, connection.begin():
        if connection.exec_driver_sql("PRAGMA user_version").scalar() != 0:
            return
        Base.metadata.create_all(connection)
        connection.execute(
            insert(AppMetadata).values(database_id=uuid4(), created_at=datetime.now(UTC))
        )
        connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")
