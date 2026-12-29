"""Sessions on disk: profiles/<id>/session.json and profiles/<id>/<browser_dir>/."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.config.paths import Paths

SESSION_FILE = "session.json"


@dataclass(frozen=True)
class StoredSession:
    id: UUID
    name: str
    account_id: str
    browser_dir: str


def _new_dir_name() -> str:
    return f"browser-{uuid4().hex[:8]}"


class SessionStore:
    """The sessions found on this machine. The files hold no cookie."""

    def __init__(self, paths: Paths) -> None:
        self._paths = paths

    def folder(self, session_id: UUID) -> Path:
        return self._paths.profiles / str(session_id)

    def list(self) -> list[StoredSession]:
        if not self._paths.profiles.is_dir():
            return []
        found = [s for entry in self._paths.profiles.iterdir() if (s := self._read(entry))]
        return sorted(found, key=lambda s: s.name)

    def get(self, session_id: UUID) -> StoredSession | None:
        return self._read(self.folder(session_id))

    def adopt(self, account_id: str, browser_dir: Path) -> StoredSession:
        """Make `browser_dir` the folder of the session of `account_id`.

        The account's session is updated when it exists, otherwise a new one is made.
        The folder is moved into the session folder; the previous browser folder of an
        updated session stays until `sweep`. The browser must be closed.
        """
        existing = next((s for s in self.list() if s.account_id == account_id), None)
        if existing is None:
            session_id, name = uuid4(), self._next_name()
        else:
            session_id, name = existing.id, existing.name
        folder = self.folder(session_id)
        folder.mkdir(parents=True, exist_ok=True)
        if browser_dir.parent == folder:
            dir_name = browser_dir.name
        else:
            dir_name = _new_dir_name()
            os.replace(browser_dir, folder / dir_name)
        session = StoredSession(session_id, name, account_id, dir_name)
        self._write(session)
        return session

    def fresh_browser_dir(self, session_id: UUID) -> StoredSession:
        """Give the session a new empty browser folder, as when its account signed out."""
        current = self._require(session_id)
        dir_name = _new_dir_name()
        (self.folder(session_id) / dir_name).mkdir(parents=True)
        session = StoredSession(current.id, current.name, current.account_id, dir_name)
        self._write(session)
        return session

    def delete(self, session_id: UUID) -> None:
        """Remove the session and its folder; raises SessionBusyError while it is in use."""
        lock = ProfileLock(self._paths, session_id)
        lock.acquire()
        try:
            folder = self.folder(session_id)
            (folder / SESSION_FILE).unlink(missing_ok=True)
            shutil.rmtree(folder, ignore_errors=True)
        finally:
            lock.release()

    def sweep(self) -> None:
        """Remove browser folders nobody points to, leaving any that are in use."""
        if self._paths.staging.is_dir():
            for entry in self._paths.staging.iterdir():
                self._remove_if_free(entry, _parse_id(entry.name))
        if not self._paths.profiles.is_dir():
            return
        for folder in self._paths.profiles.iterdir():
            if not folder.is_dir():
                continue
            folder_id = _parse_id(folder.name)
            session = self._read(folder)
            if session is None:
                # A folder with a damaged description may still hold a login: keep it.
                if not (folder / SESSION_FILE).exists():
                    self._remove_if_free(folder, folder_id)
                continue
            for entry in folder.iterdir():
                if entry.is_dir() and entry.name != session.browser_dir:
                    self._remove_if_free(entry, session.id)

    def _remove_if_free(self, path: Path, lock_id: UUID | None) -> None:
        if lock_id is None:
            return
        lock = ProfileLock(self._paths, lock_id)
        try:
            lock.acquire()
        except SessionBusyError:
            return
        try:
            shutil.rmtree(path, ignore_errors=True)
        finally:
            lock.release()

    def _require(self, session_id: UUID) -> StoredSession:
        session = self.get(session_id)
        if session is None:
            raise LookupError("Không có session này")
        return session

    def _next_name(self) -> str:
        taken = {s.name for s in self.list()}
        number = 1
        while f"session-{number:02d}" in taken:
            number += 1
        return f"session-{number:02d}"

    def _write(self, session: StoredSession) -> None:
        file = self.folder(session.id) / SESSION_FILE
        data = {
            "id": str(session.id),
            "name": session.name,
            "account_id": session.account_id,
            "browser_dir": session.browser_dir,
        }
        temp = file.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, file)
        finally:
            temp.unlink(missing_ok=True)

    def _read(self, folder: Path) -> StoredSession | None:
        try:
            data = json.loads((folder / SESSION_FILE).read_text(encoding="utf-8"))
            session = StoredSession(
                UUID(data["id"]), data["name"], data["account_id"], data["browser_dir"]
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not all(isinstance(v, str) for v in (session.name, session.account_id)):
            return None
        if folder.name != str(session.id) or Path(session.browser_dir).name != session.browser_dir:
            return None
        return session


def _parse_id(text: str) -> UUID | None:
    with contextlib.suppress(ValueError):
        return UUID(text)
    return None
