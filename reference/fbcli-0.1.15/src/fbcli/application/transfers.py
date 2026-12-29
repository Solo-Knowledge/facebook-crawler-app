"""Attachment version transfer orchestrator with fault recovery and CAS transitions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import gettempdir
from uuid import UUID

from fbcli.adapters.storage.integrity import build_object_key
from fbcli.application.ports import (
    FileCatalog,
    ObjectStore,
    RuntimePort,
    SourceDownloader,
    StagingPort,
)
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import (
    StagedFile,
    TransferPolicy,
    TransferResult,
    Version,
)


class TransferService:
    """Service orchestrating attachment downloads, MinIO uploads, and verification."""

    def __init__(
        self,
        catalog: FileCatalog,
        store: ObjectStore,
        staging: StagingPort,
        downloader: SourceDownloader,
        runtime: RuntimePort,
        storage_location_id: UUID,
        object_prefix: str = "",
        policy: TransferPolicy | None = None,
    ) -> None:
        self._catalog = catalog
        self._store = store
        self._staging = staging
        self._downloader = downloader
        self._runtime = runtime
        self._storage_location_id = storage_location_id
        self._object_prefix = object_prefix
        self._policy = policy or TransferPolicy()

    async def transfer_one(self, version_id: UUID) -> TransferResult:
        """Transfer single attachment version through bounded CAS pipeline."""
        async with self._runtime.lock("version", str(version_id)):
            self._runtime.check_active()
            ver = await self._catalog.get(version_id)

            if ver.transfer_status == "READY":
                return TransferResult(version_id=version_id, status="READY", file_id=ver.file_id)

            if ver.transfer_status in ("FAILED", "SKIPPED", "UNSUPPORTED"):
                return TransferResult(
                    version_id=version_id,
                    status=ver.transfer_status,
                    file_id=ver.file_id,
                    error_code=ver.last_error_code,
                )

            # Enforce storage location match
            if ver.storage_location_id != self._storage_location_id:
                await self._catalog.set_state(
                    version_id,
                    from_states=("PENDING", "RETRY_WAIT", "VERIFY_PENDING", "PROCESSING"),
                    to_state="FAILED",
                    error_code="STORAGE_LOCATION_MISMATCH",
                )
                return TransferResult(
                    version_id=version_id,
                    status="FAILED",
                    error_code="STORAGE_LOCATION_MISMATCH",
                )

            # Compare-and-set transition to PROCESSING
            changed = await self._catalog.set_state(
                version_id,
                from_states=("PENDING", "RETRY_WAIT", "VERIFY_PENDING"),
                to_state="PROCESSING",
            )
            if not changed and ver.transfer_status != "PROCESSING":
                current = await self._catalog.get(version_id)
                return TransferResult(
                    version_id=version_id,
                    status=current.transfer_status,
                    file_id=current.file_id,
                    error_code=current.last_error_code,
                )

            # Load staging or download source
            staged = await self._staging.load(version_id)
            if staged is None:
                # Check if object already exists and verified in store
                planned_key = ver.planned_object_key
                if not planned_key and ver.expected_sha256:
                    planned_key = build_object_key(self._object_prefix, ver.expected_sha256)

                if planned_key and ver.expected_sha256 and ver.expected_byte_size:
                    verified = await self._store.verify(
                        planned_key,
                        ver.expected_sha256,
                        ver.expected_byte_size,
                    )
                    if verified is not None:
                        if ver.planned_object_key != planned_key:
                            ver = await self._catalog.record_plan(
                                version_id,
                                sha256=ver.expected_sha256,
                                size=ver.expected_byte_size,
                                object_key=planned_key,
                            )
                        file_id = await self._catalog.finish(version_id, verified)
                        await self._staging.cleanup(version_id)
                        return TransferResult(
                            version_id=version_id, status="READY", file_id=file_id
                        )

                # Need download: obtain fresh source URL if needed
                source_url = ver.source_url
                if not source_url:
                    try:
                        source_url = await self._downloader.reacquire(ver)
                    except Exception:  # noqa: BLE001
                        await self._catalog.set_state(
                            version_id,
                            from_states=("PROCESSING",),
                            to_state="FAILED",
                            error_code="SOURCE_EXPIRED",
                        )
                        return TransferResult(
                            version_id=version_id,
                            status="FAILED",
                            error_code="SOURCE_EXPIRED",
                        )

                staging_dir = getattr(self._staging, "_staging_root", None)
                if staging_dir is not None:
                    dest_dir = Path(staging_dir) / str(version_id)
                else:
                    dest_dir = Path(gettempdir()) / str(version_id)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_file = dest_dir / f"fbcli_dl_{version_id.hex}.tmp"
                try:
                    staged = await self._downloader.download(ver, dest_file, self._policy)
                    await self._staging.record(version_id, staged)
                except Exception as exc:  # noqa: BLE001
                    # Attempt reacquire if initial download failed
                    try:
                        source_url = await self._downloader.reacquire(ver)
                        staged = await self._downloader.download(ver, dest_file, self._policy)
                        await self._staging.record(version_id, staged)
                    except Exception:  # noqa: BLE001
                        code = "SOURCE_EXPIRED"
                        if isinstance(exc, CommandError) and exc.code:
                            code = exc.code
                        await self._catalog.set_state(
                            version_id,
                            from_states=("PROCESSING",),
                            to_state="FAILED",
                            error_code=code,
                        )
                        return TransferResult(
                            version_id=version_id, status="FAILED", error_code=code
                        )
            else:
                source_url = ver.source_url

            # Check SOURCE_CHANGED
            if ver.expected_sha256 is not None and ver.expected_sha256 != staged.sha256:
                new_ver = await self._catalog.source_changed(version_id, staged, source_url)
                staging_root = getattr(self._staging, "_staging_root", None)
                if staging_root is not None and staged.path.exists():
                    new_dir = Path(staging_root) / str(new_ver.id)
                    new_dir.mkdir(parents=True, exist_ok=True)
                    new_path = new_dir / staged.path.name
                    if staged.path.resolve() != new_path.resolve():
                        import shutil

                        shutil.copy2(staged.path, new_path)
                    staged = StagedFile(
                        path=new_path,
                        sha256=staged.sha256,
                        byte_size=staged.byte_size,
                        mime_type=staged.mime_type,
                    )
                await self._staging.record(new_ver.id, staged)
                await self._staging.cleanup(version_id)
                ver = new_ver
                version_id = new_ver.id
                await self._catalog.set_state(
                    version_id, from_states=("PENDING",), to_state="PROCESSING"
                )

            # Server plan before upload
            object_key = build_object_key(self._object_prefix, staged.sha256)
            if ver.planned_object_key != object_key or ver.expected_sha256 != staged.sha256:
                ver = await self._catalog.record_plan(
                    version_id,
                    sha256=staged.sha256,
                    size=staged.byte_size,
                    object_key=object_key,
                )

            await self._catalog.set_state(
                version_id, from_states=("PROCESSING",), to_state="VERIFY_PENDING"
            )

            # Preexisting object verify
            verified = await self._store.verify(object_key, staged.sha256, staged.byte_size)
            if verified is None:
                try:
                    await self._store.upload(staged, object_key)
                    verified = await self._store.verify(
                        object_key, staged.sha256, staged.byte_size
                    )
                except Exception as exc:  # noqa: BLE001
                    code = (
                        "UPLOAD_TIMEOUT"
                        if isinstance(exc, (TimeoutError, asyncio.TimeoutError))
                        else "UPLOAD_FAILED"
                    )
                    await self._catalog.set_state(
                        version_id,
                        from_states=("VERIFY_PENDING",),
                        to_state="RETRY_WAIT",
                        error_code=code,
                    )
                    return TransferResult(
                        version_id=version_id, status="RETRY_WAIT", error_code=code
                    )

            if verified is None:
                # Readback verification failed: remain unverified
                await self._catalog.set_state(
                    version_id,
                    from_states=("VERIFY_PENDING",),
                    to_state="RETRY_WAIT",
                    error_code="VERIFY_FAILED",
                )
                return TransferResult(
                    version_id=version_id,
                    status="RETRY_WAIT",
                    error_code="VERIFY_FAILED",
                )

            # Atomic finalize
            file_id = await self._catalog.finish(version_id, verified)

            # Staging cleanup ONLY after confirmed READY
            await self._staging.cleanup(version_id)

            return TransferResult(version_id=version_id, status="READY", file_id=file_id)

    async def recover(
        self,
        limit: int = 100,
        progress_callback: Callable[[str], None] | None = None,
    ) -> list[TransferResult]:
        """Recover due pending or unverified transfers in finite batch."""
        due_versions = await self._catalog.due(datetime.now(UTC), limit=limit)
        total = len(due_versions)
        if total == 0:
            if progress_callback:
                progress_callback("📦 Không có file đính kèm nào cần đồng bộ.")
            return []

        if progress_callback:
            progress_callback(f"📦 Bắt đầu đồng bộ {total} file đính kèm lên MinIO...")

        results: list[TransferResult] = []
        for idx, ver in enumerate(due_versions, start=1):
            res = await self.transfer_one(ver.id)
            results.append(res)
            if progress_callback:
                status_icon = "✅" if res.status == "READY" else "❌"
                err_info = f" ({res.error_code})" if res.error_code else ""
                progress_callback(
                    f"  [{idx}/{total}] {status_icon} File {ver.id}: {res.status}{err_info}"
                )
        return results


class FileService:
    """Service for managing files and attachment version transfers."""

    def __init__(
        self,
        catalog: FileCatalog,
        store: ObjectStore,
        transfer_service: TransferService,
    ) -> None:
        self._catalog = catalog
        self._store = store
        self._transfer_service = transfer_service

    async def list(self, limit: int = 100) -> list[Version]:
        """List attachment versions in catalog."""
        return await self._catalog.list_versions(limit=limit)

    async def show(self, version_id: UUID) -> Version:
        """Show attachment version details."""
        return await self._catalog.get(version_id)

    async def retry(self, version_id: UUID) -> TransferResult:
        """Retry transfer for attachment version."""
        await self._catalog.set_state(
            version_id,
            from_states=("FAILED", "RETRY_WAIT", "VERIFY_PENDING", "PROCESSING", "SKIPPED"),
            to_state="PENDING",
        )
        return await self._transfer_service.transfer_one(version_id)

    async def url(self, file_id: UUID, expires_seconds: int = 3600) -> str:
        """Generate presigned download URL for verified file ID."""
        verified = await self._catalog.get_file(file_id)
        return await self._store.download_url(verified, expires_seconds=expires_seconds)
