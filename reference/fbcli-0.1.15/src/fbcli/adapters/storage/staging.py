"""Local filesystem and database staging adapter."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.local.models import LocalTransfer as LocalTransferModel
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile, TransferPolicy


class LocalStagingManager:
    """Manages local attachment staging files and database metadata."""

    def __init__(
        self,
        database_id: UUID,
        staging_root: Path,
        session_factory: SessionFactory | None = None,
    ) -> None:
        self._database_id = database_id
        self._staging_root = staging_root
        self._session_factory = session_factory
        self._staging_root.mkdir(parents=True, exist_ok=True)

    @property
    def database_id(self) -> UUID:
        """Database ID bound to this staging manager."""
        return self._database_id

    @property
    def staging_root(self) -> Path:
        """Root directory for staged attachment files."""
        return self._staging_root

    def _verify_path_contained(self, target: Path) -> Path:
        """Ensure path is strictly contained within staging root to prevent path escape."""
        resolved_root = self._staging_root.resolve()
        resolved_target = target.resolve()
        try:
            resolved_target.relative_to(resolved_root)
        except ValueError:
            raise CommandError(
                code="PATH_ESCAPE_REFUSED",
                message=f"Path {target} escapes staging root {self._staging_root}",
            ) from None
        return resolved_target

    async def check_admission(self, file_size: int, policy: TransferPolicy) -> None:
        """Check whether incoming file complies with staging capacity and free disk limits."""
        if file_size > policy.max_file_bytes:
            raise CommandError(
                code="FILE_SIZE_EXCEEDED",
                message=f"File size {file_size} exceeds maximum limit {policy.max_file_bytes}",
            )

        def _sync_check() -> None:
            # Measure existing staging directory bytes
            current_bytes = 0
            if self._staging_root.exists():
                for root, _, files in os.walk(self._staging_root):
                    for name in files:
                        p = Path(root) / name
                        try:
                            current_bytes += p.stat().st_size
                        except OSError:
                            pass

            if current_bytes + file_size > policy.max_staging_bytes:
                raise CommandError(
                    code="STAGING_CAPACITY_EXCEEDED",
                    message=(
                        f"Staging usage {current_bytes + file_size} exceeds "
                        f"cap {policy.max_staging_bytes}"
                    ),
                )

            try:
                usage = shutil.disk_usage(self._staging_root)
                if usage.free - file_size < policy.min_free_bytes:
                    raise CommandError(
                        code="STAGING_CAPACITY_EXCEEDED",
                        message=(
                            f"Free disk space {usage.free} insufficient for "
                            f"min required {policy.min_free_bytes}"
                        ),
                    )
            except OSError:
                pass

        await asyncio.to_thread(_sync_check)

    async def load(self, version_id: UUID) -> StagedFile | None:
        """Load valid staged file for attachment version, rejecting corrupt files."""

        def _sync_load() -> StagedFile | None:
            expected_hash: str | None = None
            expected_size: int | None = None
            stored_path: Path | None = None

            # First inspect database if available
            if self._session_factory is not None:
                session = self._session_factory()
                try:
                    stmt = select(LocalTransferModel).where(
                        LocalTransferModel.database_id == str(self._database_id),
                        LocalTransferModel.attachment_version_id == str(version_id),
                    )
                    row = session.scalars(stmt).first()
                    if row is not None and row.staging_path:
                        stored_path = Path(row.staging_path)
                        expected_hash = row.sha256
                        expected_size = row.byte_size
                finally:
                    session.close()

            # Check filesystem manifest or file location
            version_dir = self._staging_root / str(version_id)
            manifest_file = version_dir / "manifest.json"

            if manifest_file.exists():
                try:
                    data = json.loads(manifest_file.read_text(encoding="utf-8"))
                    if stored_path is None and "path" in data:
                        stored_path = Path(data["path"])
                    if expected_hash is None:
                        expected_hash = data.get("sha256")
                    if expected_size is None:
                        expected_size = data.get("byte_size")
                except (OSError, json.JSONDecodeError):
                    pass

            if stored_path is None and version_dir.exists():
                candidates = [
                    p for p in version_dir.iterdir() if p.is_file() and p.name != "manifest.json"
                ]
                if candidates:
                    stored_path = candidates[0]

            if stored_path is None or not stored_path.exists():
                return None

            # Path escape check
            self._verify_path_contained(stored_path)

            # Compute SHA-256 and size
            hasher = hashlib.sha256()
            size = 0
            with open(stored_path, "rb") as f:
                while chunk := f.read(64 * 1024):
                    hasher.update(chunk)
                    size += len(chunk)

            actual_hash = hasher.hexdigest()
            if expected_hash is not None and actual_hash != expected_hash:
                raise CommandError(
                    code="STAGING_CHECKSUM_MISMATCH",
                    message=(
                        f"Checksum mismatch for version {version_id}: "
                        f"expected {expected_hash}, got {actual_hash}"
                    ),
                )

            mime_type, _ = mimetypes.guess_type(str(stored_path))
            return StagedFile(
                path=stored_path,
                sha256=actual_hash,
                byte_size=size,
                mime_type=mime_type or "application/octet-stream",
            )

        return await asyncio.to_thread(_sync_load)

    async def record(
        self,
        version_id: UUID,
        staged: StagedFile,
        profile_id: UUID | None = None,
    ) -> None:
        """Record staged file metadata and manifest in local storage registry."""
        self._verify_path_contained(staged.path)

        def _sync_record() -> None:
            if not staged.path.exists():
                raise CommandError(
                    code="FILE_NOT_FOUND",
                    message=f"Staged file {staged.path} does not exist",
                )

            # Verify hash
            hasher = hashlib.sha256()
            size = 0
            with open(staged.path, "rb") as f:
                while chunk := f.read(64 * 1024):
                    hasher.update(chunk)
                    size += len(chunk)

            actual_hash = hasher.hexdigest()
            if actual_hash != staged.sha256:
                raise CommandError(
                    code="STAGING_CHECKSUM_MISMATCH",
                    message=f"Checksum mismatch on record for {staged.path}",
                )

            # Write manifest file next to staged file or in version directory
            version_dir = self._staging_root / str(version_id)
            version_dir.mkdir(parents=True, exist_ok=True)
            manifest_file = version_dir / "manifest.json"
            manifest_data = {
                "version_id": str(version_id),
                "path": str(staged.path),
                "sha256": staged.sha256,
                "byte_size": staged.byte_size,
                "mime_type": staged.mime_type,
                "profile_id": str(profile_id) if profile_id else None,
                "recorded_at": datetime.now(UTC).isoformat(),
            }
            manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

            # Persist to local database if session factory configured
            if self._session_factory is not None:
                session = self._session_factory()
                try:
                    stmt = select(LocalTransferModel).where(
                        LocalTransferModel.database_id == str(self._database_id),
                        LocalTransferModel.attachment_version_id == str(version_id),
                    )
                    row = session.scalars(stmt).first()
                    now = datetime.now(UTC)
                    if row is None:
                        row = LocalTransferModel(
                            database_id=str(self._database_id),
                            attachment_version_id=str(version_id),
                            staging_path=str(staged.path),
                            profile_id=str(profile_id) if profile_id else None,
                            local_state="READY",
                            sha256=staged.sha256,
                            byte_size=staged.byte_size,
                            updated_at=now,
                        )
                        session.add(row)
                    else:
                        row.staging_path = str(staged.path)
                        row.profile_id = str(profile_id) if profile_id else row.profile_id
                        row.local_state = "READY"
                        row.sha256 = staged.sha256
                        row.byte_size = staged.byte_size
                        row.updated_at = now
                    session.commit()
                finally:
                    session.close()

        await asyncio.to_thread(_sync_record)

    async def cleanup(self, version_id: UUID) -> None:
        """Clean up staged files and manifest for attachment version."""

        def _sync_cleanup() -> None:
            version_dir = self._staging_root / str(version_id)
            if version_dir.exists():
                self._verify_path_contained(version_dir)
                shutil.rmtree(version_dir, ignore_errors=True)

            if self._session_factory is not None:
                session = self._session_factory()
                try:
                    stmt = select(LocalTransferModel).where(
                        LocalTransferModel.database_id == str(self._database_id),
                        LocalTransferModel.attachment_version_id == str(version_id),
                    )
                    row = session.scalars(stmt).first()
                    if row is not None:
                        session.delete(row)
                        session.commit()
                finally:
                    session.close()

        await asyncio.to_thread(_sync_cleanup)
