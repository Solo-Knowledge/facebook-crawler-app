"""Disk space, the space the app uses, and opening a folder for the operator."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_DRIVE_REMOTE = 4


def _existing(folder: Path) -> Path:
    probe = folder
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe


def free_bytes(folder: Path) -> int:
    """Bytes free for the caller; the nearest folder that exists is measured."""
    return shutil.disk_usage(_existing(folder)).free


def total_bytes(folder: Path) -> int:
    """Size of the disk that holds the folder."""
    return shutil.disk_usage(_existing(folder)).total


def used_bytes(folder: Path) -> int:
    """Bytes of the files under a folder; links are not followed, vanished files are skipped."""
    total = 0
    pending = [folder]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def open_folder(folder: Path) -> None:
    """Show a folder in the file manager; never through a shell."""
    if sys.platform == "win32":
        os.startfile(folder)  # type: ignore[attr-defined,unused-ignore]
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def _drive_type(root: str) -> int:
    if sys.platform != "win32":
        return 0
    return int(ctypes.windll.kernel32.GetDriveTypeW(root))


def is_network_path(path: Path) -> bool:
    """Whether the path is on a share: SQLite and tasks run after logout cannot rely on it."""
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return True
    drive = re.match(r"[A-Za-z]:", text)
    return drive is not None and _drive_type(f"{drive[0]}\\") == _DRIVE_REMOTE
