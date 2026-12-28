"""Filesystem persistence for local browser profile metadata."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import UUID, uuid4

from fbcli.config.paths import Paths
from fbcli.domain.errors import CommandError
from fbcli.domain.profiles import Profile


@dataclass(frozen=True)
class LocalProfile:
    """Minimal local metadata for a browser profile."""

    profile_id: str
    name: str
    facebook_account_id: str | None
    created_at: str
    last_checked_at: str | None


class LocalProfileManager:
    """Manage device identity and profile metadata without local SQLite."""

    def __init__(self, paths: Paths) -> None:
        self._base = paths.base
        self._profiles = paths.profiles

    def get_device_id(self) -> str:
        """Read the device UUID, generating and persisting it on first use."""
        self._base.mkdir(parents=True, exist_ok=True)
        device_id_path = self._base / "device_id"
        try:
            return _canonical_uuid(device_id_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            device_id = str(uuid4())
            self._atomic_write(device_id_path, device_id, overwrite=False)
            return _canonical_uuid(device_id_path.read_text(encoding="utf-8"))

    def create_profile(self, name: str, facebook_account_id: str | None) -> LocalProfile:
        """Create a profile folder and its minimal metadata file."""
        _validate_account_id(facebook_account_id)
        profile_id = str(uuid4())
        now = datetime.now(UTC).isoformat()
        profile = LocalProfile(
            profile_id=profile_id,
            name=name,
            facebook_account_id=facebook_account_id,
            created_at=now,
            last_checked_at=None,
        )
        profile_dir = self._profile_dir(profile_id)
        profile_dir.mkdir(parents=True)
        self._persist(profile)
        return profile

    def read_profile(self, profile_id: str) -> LocalProfile:
        """Read profile metadata, reconstructing invalid metadata from its folder."""
        canonical_id = _canonical_uuid(profile_id)
        profile_dir = self._profile_dir(canonical_id)
        if profile_dir.is_symlink():
            raise ValueError("profile folder cannot be a symbolic link")
        if not profile_dir.is_dir():
            raise FileNotFoundError(profile_dir)
        metadata_path = profile_dir / "profile.json"
        try:
            value: Any = json.loads(metadata_path.read_text(encoding="utf-8"))
            profile = _decode_profile(value)
            if profile.profile_id != canonical_id:
                raise ValueError("profile ID does not match folder")
            return profile
        except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError, KeyError):
            profile = LocalProfile(
                profile_id=canonical_id,
                name=canonical_id,
                facebook_account_id=None,
                created_at=datetime.now(UTC).isoformat(),
                last_checked_at=None,
            )
            self._persist(profile)
            return profile

    def write_profile(
        self,
        profile_id: str,
        *,
        name: str,
        facebook_account_id: str | None,
        last_checked_at: str | None,
    ) -> LocalProfile:
        """Update mutable metadata while preserving profile identity and creation time."""
        _validate_account_id(facebook_account_id)
        _validate_timestamp(last_checked_at)
        current = self.read_profile(profile_id)
        profile = LocalProfile(
            profile_id=current.profile_id,
            name=name,
            facebook_account_id=facebook_account_id,
            created_at=current.created_at,
            last_checked_at=last_checked_at,
        )
        self._persist(profile)
        return profile

    def list_profiles(self) -> list[LocalProfile]:
        """Discover local profile folders in stable profile ID order."""
        try:
            entries = list(self._profiles.iterdir())
        except FileNotFoundError:
            return []
        profile_ids: list[str] = []
        for entry in entries:
            if not entry.is_dir() or entry.is_symlink():
                continue
            try:
                profile_ids.append(_canonical_uuid(entry.name))
            except ValueError:
                continue
        return [self.read_profile(profile_id) for profile_id in sorted(profile_ids)]

    def delete_profile(self, profile_id: str) -> None:
        """Delete local profile folder and all contained data."""
        canonical_id = _canonical_uuid(profile_id)
        profile_dir = self._profile_dir(canonical_id)
        if profile_dir.is_dir():
            shutil.rmtree(profile_dir, ignore_errors=True)

    def find_by_account(self, facebook_account_id: str) -> LocalProfile | None:
        """Find local profile by Facebook account ID."""
        for profile in self.list_profiles():
            if profile.facebook_account_id == facebook_account_id:
                return profile
        return None

    def _profile_dir(self, profile_id: str) -> Path:
        return self._profiles / _canonical_uuid(profile_id)

    def _persist(self, profile: LocalProfile) -> None:
        profile_dir = self._profile_dir(profile.profile_id)
        profile_dir.mkdir(parents=True, exist_ok=True)
        metadata_path = profile_dir / "profile.json"
        self._atomic_write(metadata_path, json.dumps(asdict(profile), indent=2) + "\n")

    def _atomic_write(self, destination: Path, contents: str, *, overwrite: bool = True) -> None:
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                delete=False,
            ) as temporary_file:
                temporary_file.write(contents)
                temporary_path = Path(temporary_file.name)
            if overwrite:
                temporary_path.replace(destination)
            else:
                try:
                    os.link(temporary_path, destination)
                except FileExistsError:
                    pass
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def _canonical_uuid(value: str) -> str:
    canonical = str(UUID(value.strip()))
    if value.strip() != canonical:
        raise ValueError("UUID must use canonical form")
    return canonical


def _validate_account_id(account_id: str | None) -> None:
    if account_id is not None and (not account_id.isascii() or not account_id.isdecimal()):
        raise ValueError("Facebook account ID must contain ASCII digits")


def _validate_timestamp(timestamp: str | None) -> None:
    if timestamp is not None:
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None:
            raise ValueError("timestamp must include timezone")


def _decode_profile(value: Any) -> LocalProfile:
    if not isinstance(value, dict):
        raise TypeError("profile metadata must be an object")
    profile_id = value["profile_id"]
    name = value["name"]
    account_id = value["facebook_account_id"]
    created_at = value["created_at"]
    last_checked_at = value["last_checked_at"]
    if not isinstance(profile_id, str) or not isinstance(name, str):
        raise TypeError("profile identity must be text")
    if account_id is not None and not isinstance(account_id, str):
        raise TypeError("Facebook account ID must be text or null")
    if not isinstance(created_at, str):
        raise TypeError("created_at must be text")
    if last_checked_at is not None and not isinstance(last_checked_at, str):
        raise TypeError("last_checked_at must be text or null")
    _canonical_uuid(profile_id)
    _validate_account_id(account_id)
    _validate_timestamp(created_at)
    _validate_timestamp(last_checked_at)
    return LocalProfile(profile_id, name, account_id, created_at, last_checked_at)


def _to_domain_profile(lp: LocalProfile, session_status: str = "UNKNOWN") -> Profile:
    return Profile(
        id=UUID(lp.profile_id),
        name=lp.name,
        account_id=lp.facebook_account_id,
        session_status=session_status,
        relative_path=f"profiles/{lp.profile_id}",
    )


class FsProfileAdapter:
    """Async adapter exposing domain Profile interface over LocalProfileManager."""

    def __init__(self, manager: LocalProfileManager) -> None:
        self._manager = manager
        self._session_statuses: dict[str, str] = {}

    def get_device_id(self) -> str:
        """Get device UUID from manager."""
        return self._manager.get_device_id()

    async def create_profile(self, name: str, relative_path: str = "") -> Profile:
        """Create a profile folder and metadata."""
        lp = self._manager.create_profile(name, None)
        return _to_domain_profile(lp, session_status="UNKNOWN")

    async def get_profile(self, profile_id: UUID) -> Profile:
        """Fetch profile by ID or raise CommandError if missing."""
        try:
            lp = self._manager.read_profile(str(profile_id))
            status = self._session_statuses.get(
                lp.profile_id, "READY" if lp.last_checked_at else "UNKNOWN"
            )
            return _to_domain_profile(lp, session_status=status)
        except (FileNotFoundError, ValueError) as exc:
            raise CommandError(
                code="PROFILE_NOT_FOUND",
                message=f"Profile {profile_id} not found",
            ) from exc

    async def list_profiles(self) -> list[Profile]:
        """List all discovered profiles."""
        result: list[Profile] = []
        for lp in self._manager.list_profiles():
            status = self._session_statuses.get(
                lp.profile_id, "READY" if lp.last_checked_at else "UNKNOWN"
            )
            result.append(_to_domain_profile(lp, session_status=status))
        return result

    async def update_profile_status(
        self,
        profile_id: UUID,
        session_status: str,
        account_id: str | None = None,
    ) -> Profile:
        """Update session status and Facebook account ID."""
        curr = self._manager.read_profile(str(profile_id))
        now_iso = datetime.now(UTC).isoformat()
        lp = self._manager.write_profile(
            str(profile_id),
            name=curr.name,
            facebook_account_id=account_id or curr.facebook_account_id,
            last_checked_at=now_iso,
        )
        self._session_statuses[str(profile_id)] = session_status
        return _to_domain_profile(lp, session_status=session_status)

    async def soft_delete_profile(self, profile_id: UUID) -> None:
        """Delete local profile folder."""
        self._manager.delete_profile(str(profile_id))
        self._session_statuses.pop(str(profile_id), None)

    async def find_profile_by_account(self, account_id: str) -> Profile | None:
        """Find profile by Facebook account ID."""
        lp = self._manager.find_by_account(account_id)
        if lp is None:
            return None
        status = self._session_statuses.get(
            lp.profile_id, "READY" if lp.last_checked_at else "UNKNOWN"
        )
        return _to_domain_profile(lp, session_status=status)
