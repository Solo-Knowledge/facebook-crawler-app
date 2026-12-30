"""Open the SQLite file: version check, pragmas and UTC datetimes."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, create_engine, event, insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from fbcrawler.core.adapters.database import migrations
from fbcrawler.core.adapters.database.models import AppMetadata, Base

SCHEMA_VERSION = 3
BUSY_TIMEOUT_MS = 5000
SQLITE_DRIVERS = frozenset({"sqlite", "sqlite+pysqlite"})

SessionFactory = sessionmaker[Session]


class UnsupportedDatabaseError(Exception):
    """The configured database is not SQLite."""


class DatabaseOpenError(Exception):
    """The file cannot be reached or read, for example because its disk is unplugged."""

    def __init__(self, path: Path, kind: str) -> None:
        super().__init__(
            f"Không mở được file dữ liệu {path} ({kind}). Hãy kiểm tra ổ đĩa và quyền truy cập "
            "của thư mục đó rồi mở lại app."
        )
        self.path = path


class SchemaMismatchError(Exception):
    """The file cannot be used by this app; it is never modified."""

    def __init__(self, path: Path, found: int) -> None:
        if found > SCHEMA_VERSION:
            message = (
                f"File dữ liệu {path} thuộc về một bản app mới hơn (phiên bản cấu trúc {found}, "
                f"bản này chỉ hiểu đến {SCHEMA_VERSION}). Hãy cài bản app mới hơn để mở file này."
            )
        else:
            message = (
                f"File dữ liệu {path} có phiên bản cấu trúc {found}, "
                f"bản này cần {SCHEMA_VERSION}. Hãy chọn một file mới trong cấu hình."
            )
        super().__init__(message)
        self.path = path
        self.found = found


class UpgradeError(Exception):
    """Upgrading an older file failed; the file keeps its old version."""

    def __init__(self, path: Path, error: BaseException, backup: Path | None) -> None:
        # Only the kind of error: the text may hold SQL or crawled content.
        where = (
            f"Bản sao lưu nằm ở {backup}."
            if backup is not None
            else "Chưa có bản sao lưu nào được tạo."
        )
        super().__init__(
            f"Không nâng cấp được file dữ liệu {path} ({type(error).__name__}). "
            f"File vẫn giữ nguyên như cũ. {where}"
        )
        self.path = path
        self.backup = backup


def open_database(url: str) -> SessionFactory:
    """Open (and create when new) the SQLite database at ``url``."""
    parsed = _parse(url)
    path = Path(parsed.database) if parsed.database and parsed.database != ":memory:" else None
    if path is not None:
        if not path.parent.is_dir():
            raise DatabaseOpenError(path, "không có thư mục")
        found = check_version(path)
        if 0 < found < SCHEMA_VERSION:
            _upgrade(path, found)
    engine = _create_engine(parsed)
    try:
        _initialize(engine)
    except DBAPIError as error:
        engine.dispose()
        if path is None:
            raise
        raise DatabaseOpenError(path, type(error.orig).__name__) from None
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def open_current(url: str) -> SessionFactory:
    """Open an existing SQLite file that already has this version; change nothing.

    Raises SchemaMismatchError (another version), DatabaseOpenError (missing or unreadable) or
    UnsupportedDatabaseError. Used by the worker: only the app upgrades or creates a file.
    """
    parsed = _parse(url)
    if not parsed.database or parsed.database == ":memory:":
        raise DatabaseOpenError(Path(parsed.database or ""), "không phải một file")
    path = Path(parsed.database)
    if not path.is_file():
        raise DatabaseOpenError(path, "không có file")
    found = check_version(path)
    if found != SCHEMA_VERSION:
        raise SchemaMismatchError(path, found)
    return sessionmaker(bind=_create_engine(parsed), autoflush=False, expire_on_commit=False)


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


def check_version(path: Path) -> int:
    """Return the file's version (0 when new), refusing what cannot be upgraded.

    Reads without writing a byte.
    """
    if not path.exists() or path.stat().st_size == 0:
        return 0
    try:
        raw = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            has_tables = raw.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            found = int(raw.execute("PRAGMA user_version").fetchone()[0])
        finally:
            raw.close()
    except sqlite3.Error as error:
        raise DatabaseOpenError(path, type(error).__name__) from None
    if has_tables and (found == 0 or found > SCHEMA_VERSION):
        raise SchemaMismatchError(path, found)
    return found if has_tables else 0


def _upgrade(path: Path, found: int) -> None:
    """Back the file up, then run every migration in one transaction."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.v{found}-{stamp}.bak")
    counter = 1
    while backup.exists():  # never overwrite an earlier backup
        backup = path.with_name(f"{path.name}.v{found}-{stamp}-{counter}.bak")
        counter += 1
    partial = backup.with_name(backup.name + ".part")
    try:
        copy_database(path, partial)
        partial.replace(backup)
    except (sqlite3.Error, OSError) as error:
        partial.unlink(missing_ok=True)  # only the file this call was writing
        raise UpgradeError(path, error, None) from None
    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            current = int(connection.execute("PRAGMA user_version").fetchone()[0])
            for version in range(current, SCHEMA_VERSION):
                migrations.MIGRATIONS[version](connection)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    except Exception as error:  # noqa: BLE001 - any migration failure is reported the same way
        raise UpgradeError(path, error, backup) from None
    finally:
        connection.close()


def copy_database(path: Path, backup: Path) -> None:
    """Copy a database file, whole, even while another process has it open."""
    source = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        target = sqlite3.connect(backup)
        try:
            source.backup(target)  # includes rows that are still only in the WAL
        finally:
            target.close()
    finally:
        source.close()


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
