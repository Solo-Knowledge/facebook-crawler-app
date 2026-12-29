"""Reconciliation service for staging cleanup and lost ACK resolution."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID

from fbcli.application.ports import FileCatalog, ObjectStore, StagingPort
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import TransferResult


class ReconciliationService:
    """Service to reconcile staging disk state and recover from interrupted commits."""

    def __init__(
        self,
        catalog: FileCatalog,
        store: ObjectStore,
        staging: StagingPort | None = None,
        staging_root: Path | None = None,
    ) -> None:
        self._catalog = catalog
        self._store = store
        self._staging = staging
        self._staging_root = staging_root

    async def reconcile_staging(self) -> int:
        """Scan local staging for versions already READY in server catalog, cleaning them up."""
        if self._staging is None:
            return 0

        cleaned = 0
        discovered_ids: set[UUID] = set()

        staging_dir = getattr(self._staging, "_staging_root", None)
        root = self._staging_root or staging_dir
        if root is not None and Path(root).exists():
            for child in Path(root).iterdir():
                if child.is_dir():
                    try:
                        discovered_ids.add(UUID(child.name))
                    except ValueError:
                        pass

        session_factory = getattr(self._staging, "_session_factory", None)
        if session_factory is not None:

            def _sync_list() -> list[UUID]:
                from sqlalchemy import select

                from fbcli.adapters.database.local.models import (
                    LocalTransfer as LocalTransferModel,
                )

                session = session_factory()
                try:
                    rows = session.scalars(select(LocalTransferModel.attachment_version_id)).all()
                    result: list[UUID] = []
                    for r in rows:
                        try:
                            result.append(UUID(r))
                        except (ValueError, TypeError):
                            pass
                    return result
                finally:
                    session.close()

            db_ids = await asyncio.to_thread(_sync_list)
            discovered_ids.update(db_ids)

        for ver_id in discovered_ids:
            try:
                ver = await self._catalog.get(ver_id)
                if ver.transfer_status == "READY":
                    await self._staging.cleanup(ver_id)
                    cleaned += 1
            except (CommandError, OSError):
                pass

        if root is not None and Path(root).exists():
            for p in Path(root).rglob("*.part"):
                try:
                    p.unlink()
                    cleaned += 1
                except OSError:
                    pass

        return cleaned

    async def reconcile_lost_ack(self, version_id: UUID) -> TransferResult:
        """Reconcile version whose upload or finish completed but ACK was lost."""
        ver = await self._catalog.get(version_id)
        if ver.transfer_status == "READY":
            if self._staging is not None:
                await self._staging.cleanup(version_id)
            return TransferResult(version_id=version_id, status="READY", file_id=ver.file_id)

        if ver.planned_object_key and ver.expected_sha256 and ver.expected_byte_size:
            verified = await self._store.verify(
                ver.planned_object_key,
                ver.expected_sha256,
                ver.expected_byte_size,
            )
            if verified is not None:
                file_id = await self._catalog.finish(version_id, verified)
                if self._staging is not None:
                    await self._staging.cleanup(version_id)
                return TransferResult(version_id=version_id, status="READY", file_id=file_id)

        return TransferResult(
            version_id=version_id,
            status=ver.transfer_status,
            file_id=ver.file_id,
            error_code=ver.last_error_code,
        )
