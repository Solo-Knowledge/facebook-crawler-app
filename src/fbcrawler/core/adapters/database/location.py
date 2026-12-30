"""Moving the SQLite file to a folder the person chose.

The move is only planned while the app runs; it is done at the next start, before the file is
opened, when nothing can write to it. The old file is never changed or removed.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from sqlalchemy.engine import URL, make_url

from fbcrawler.core.adapters.database.engine import (
    SCHEMA_VERSION,
    DatabaseOpenError,
    SchemaMismatchError,
    SessionFactory,
    UpgradeError,
    check_version,
    copy_database,
    open_database,
)
from fbcrawler.core.adapters.disk import free_bytes, is_network_path
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, SettingsStore

DATABASE_FILE = "fbcrawler.db"


class LocationError(Exception):
    """The folder cannot hold the data; the message says why."""


class DatabaseExistsError(LocationError):
    """The folder already holds a data file, and the person has not said to use it."""


def database_file(url: str) -> Path | None:
    """The file behind a SQLite address, or None when there is none."""
    name = make_url(url).database
    return Path(name) if name and name != ":memory:" else None


def database_size(file: Path) -> int:
    """Bytes of the file and of what SQLite keeps next to it."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += file.with_name(file.name + suffix).stat().st_size
        except OSError:
            continue
    return total


def program_folder() -> Path | None:
    """The folder of the packaged program, or the source folder: no data may live there."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    root = Path(__file__).resolve().parents[5]
    return root if (root / "pyproject.toml").is_file() else None


def plan_move(paths: Paths, settings: AppSettings, folder: str, use_existing: bool) -> Path:
    """Check the chosen folder and return the file the next start will use.

    Creates the folder when it is missing. Raises LocationError.
    """
    # Explorer's "Copy as path" puts quotes around the path.
    chosen = Path(folder.strip().strip('"').strip())
    if not chosen.is_absolute():
        raise LocationError("Hãy nhập đường dẫn đầy đủ của thư mục, ví dụ D:\\DuLieu")
    if is_network_path(chosen):
        raise LocationError("SQLite không chạy an toàn trên ổ mạng; hãy chọn ổ đĩa của máy này")
    try:
        chosen = chosen.resolve()
    except OSError:
        raise LocationError("Đường dẫn thư mục không hợp lệ") from None
    program = program_folder()
    if program is not None and chosen.is_relative_to(program):
        raise LocationError(
            "Không lưu dữ liệu trong thư mục của app: khi cập nhật app dữ liệu có thể bị xóa"
        )
    if any(chosen.is_relative_to(own.resolve()) for own in (paths.profiles, paths.staging)):
        raise LocationError("Thư mục này do app tự dọn dẹp; hãy chọn thư mục khác")
    target = chosen / DATABASE_FILE
    current = database_file(settings.database_url)
    if current is not None and _same(target, current):
        raise LocationError("Dữ liệu đang nằm ở chính thư mục này")
    try:
        chosen.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=chosen):
            pass
    except OSError:
        raise LocationError("Không tạo hoặc không ghi được vào thư mục này") from None
    if target.exists():
        if not use_existing:
            raise DatabaseExistsError("Thư mục này đã có file dữ liệu của app")
        _check_existing(target)
    elif use_existing:
        raise LocationError("Thư mục này không còn file dữ liệu của app")
    elif current is not None and free_bytes(chosen) < database_size(current) * 2:
        raise LocationError("Ổ đĩa này không đủ chỗ trống cho dữ liệu hiện có")
    return target


def needs_quiet(settings: AppSettings) -> bool:
    """Whether opening will move or upgrade the file, which no worker may use meanwhile."""
    if settings.next_database is not None:
        return True
    file = database_file(settings.database_url)
    if file is None:
        return False
    try:
        return 0 < check_version(file) < SCHEMA_VERSION
    except (SchemaMismatchError, DatabaseOpenError):
        return False  # opening reports it


def open_configured(store: SettingsStore) -> tuple[SessionFactory, str | None]:
    """Do the planned move, if any, then open the data.

    Returns the data and, when the move failed, why; the old file is then still in use.
    Only the holder of `app.lock` may call this. Raises what `open_database` raises.
    """
    settings = store.load()
    if settings.next_database is None:
        return open_database(settings.database_url), None
    target = Path(settings.next_database)
    url = URL.create("sqlite", database=str(target)).render_as_string(hide_password=False)
    stay = replace(settings, next_database=None, next_database_exists=False)
    try:
        if settings.next_database_exists:
            _check_existing(target)
        else:
            _copy_to(settings.database_url, target)
        database = open_database(url)
    except (LocationError, DatabaseOpenError, SchemaMismatchError, UpgradeError) as error:
        reason = str(error)
    except (sqlite3.Error, OSError) as error:
        reason = f"Không chép được dữ liệu ({type(error).__name__})"
    else:
        store.save(replace(stay, database_url=url))
        return database, None
    store.save(stay)
    return open_database(settings.database_url), (
        f"Chưa chuyển được dữ liệu sang {target.parent}: {reason}. App vẫn dùng file cũ."
    )


def _copy_to(url: str, target: Path) -> None:
    source = database_file(url)
    if source is None or not source.is_file():
        raise LocationError("Không tìm thấy file dữ liệu hiện tại")
    if target.exists():
        raise LocationError("Thư mục này đã có file dữ liệu của app")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        partial.unlink(missing_ok=True)  # left by a copy that was cut off
        copy_database(source, partial)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def _check_existing(target: Path) -> None:
    if not target.is_file():
        raise LocationError("Không tìm thấy file dữ liệu ở thư mục đã chọn")
    try:
        found = check_version(target)
    except SchemaMismatchError as error:
        raise LocationError(str(error)) from None
    except DatabaseOpenError:
        raise LocationError("File dữ liệu có sẵn không đọc được") from None
    if found == 0:
        raise LocationError("File có sẵn không phải là dữ liệu của app")


def _same(one: Path, other: Path) -> bool:
    return os.path.normcase(one.resolve()) == os.path.normcase(other.resolve())
