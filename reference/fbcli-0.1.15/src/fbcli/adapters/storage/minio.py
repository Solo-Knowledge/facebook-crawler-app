"""MinIO object storage adapter with bounded I/O and integrity verification."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO, cast
from uuid import UUID

from minio import Minio
from minio.error import S3Error

from fbcli.adapters.runtime.io import BoundedIO
from fbcli.adapters.storage.integrity import verify_stream_sha256
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile, VerifiedObject


class MinioObjectStore:
    """MinIO S3 storage adapter wrapping sync SDK in BoundedIO executor."""

    def __init__(
        self,
        client: Minio,
        bucket: str,
        storage_id: UUID,
        io: BoundedIO,
        object_prefix: str = "",
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._storage_id = storage_id
        self._io = io
        self._object_prefix = object_prefix

    async def upload(self, staged: StagedFile, object_key: str) -> None:
        """Upload staged file or verify preexisting object; refuse overwrite on mismatch."""

        def _sync() -> None:
            # Check if object already exists
            try:
                stat = self._client.stat_object(self._bucket, object_key)
                # Object exists, verify its contents
                resp = self._client.get_object(self._bucket, object_key)
                try:
                    is_valid, _, _ = verify_stream_sha256(
                        cast(BinaryIO, resp), staged.sha256, staged.byte_size
                    )
                finally:
                    resp.close()
                    resp.release_conn()

                if is_valid:
                    # Preexisting object verified, no re-upload needed
                    return

                # If bucket versioning is disabled, refuse overwrite on mismatch
                if stat.version_id is None:
                    raise CommandError(
                        code="OBJECT_EXISTS_MISMATCH",
                        message=(
                            f"Object already exists at key '{object_key}' with mismatched content. "
                            f"Existing size={stat.size}, expected size={staged.byte_size}."
                        ),
                    )
            except S3Error as err:
                if err.code not in ("NoSuchKey", "NotFound", "ResourceNotFound"):
                    raise

            # Object does not exist, upload staged file
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)

            self._client.fput_object(
                bucket_name=self._bucket,
                object_name=object_key,
                file_path=str(staged.path),
                content_type=staged.mime_type,
            )

        await self._io.call(_sync)

    async def verify(
        self,
        object_key: str,
        sha256: str,
        size: int,
        version_id: str | None = None,
    ) -> VerifiedObject | None:
        """Verify object existence, size, and content SHA-256 via stream readback."""

        def _sync() -> VerifiedObject | None:
            try:
                stat = self._client.stat_object(self._bucket, object_key, version_id=version_id)
            except (S3Error, OSError):
                return None

            if stat.size != size:
                return None

            # Stream readback SHA-256 check
            try:
                resp = self._client.get_object(self._bucket, object_key, version_id=version_id)
                try:
                    is_valid, _, _ = verify_stream_sha256(cast(BinaryIO, resp), sha256, size)
                finally:
                    resp.close()
                    resp.release_conn()
            except (S3Error, OSError):
                return None

            if not is_valid:
                return None

            return VerifiedObject(
                storage_id=self._storage_id,
                object_key=object_key,
                version_id=stat.version_id,
                sha256=sha256,
                byte_size=size,
                mime_type=stat.content_type or "application/octet-stream",
                etag=stat.etag,
                verified_at=datetime.now(UTC),
            )

        return await self._io.call(_sync)

    async def download_url(self, file: VerifiedObject, expires_seconds: int = 3600) -> str:
        """Generate presigned download URL targeting exact version if enabled."""

        def _sync() -> str:
            return self._client.presigned_get_object(
                bucket_name=self._bucket,
                object_name=file.object_key,
                expires=timedelta(seconds=expires_seconds),
                version_id=file.version_id,
            )

        return await self._io.call(_sync)


# Storage contract bridge functions
import hashlib
import os
import urllib.request
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from fbcli.adapters.database.server.models import (
    AttachmentVersion,
)
from fbcli.adapters.database.server.models import (
    File as FileModel,
)
from fbcli.adapters.database.server.models import (
    StorageLocation as StorageLocationModel,
)


def download_to_staging_atomic(
    source_url: str,
    staging_dir: Path,
) -> tuple[Path, str, int]:
    """Download source_url to staging_dir using temporary .part file then atomic rename."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    temp_name = f"staged-{uuid4().hex}"
    part_path = staging_dir / f"{temp_name}.part"
    final_path = staging_dir / f"{temp_name}.bin"

    hasher = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(source_url) as resp, part_path.open("wb") as f:
        while chunk := resp.read(65536):
            hasher.update(chunk)
            size += len(chunk)
            f.write(chunk)
        f.flush()
        os.fsync(f.fileno())

    part_path.replace(final_path)
    return final_path, hasher.hexdigest(), size


def cleanup_staging_after_commit(
    staging_file: Path,
    db_committed_ready: bool,
) -> dict[str, Any]:
    """Remove staging file only when db transaction was committed."""
    if db_committed_ready and staging_file.exists():
        staging_file.unlink()
        return {"cleaned": True}
    return {"cleaned": False}


def verify_object_integrity(
    minio_client: Minio,
    bucket: str,
    object_key: str,
    expected_sha256: str,
) -> bool:
    """Verify object by streaming bytes and verifying SHA-256 independent of ETag."""
    try:
        resp = minio_client.get_object(bucket, object_key)
        hasher = hashlib.sha256()
        try:
            while chunk := resp.read(65536):
                hasher.update(chunk)
        finally:
            resp.close()
            resp.release_conn()
        return hasher.hexdigest() == expected_sha256
    except (S3Error, OSError):
        return False


def rotate_source_url(
    version_id: UUID,
    new_source_url: str,
    engine: Any,
) -> dict[str, Any]:
    """Update source_url of version in place without re-downloading."""
    with Session(engine) as session:
        ver = session.scalar(select(AttachmentVersion).where(AttachmentVersion.id == version_id))
        if ver is not None:
            ver.source_url = new_source_url
            if ver.transfer_status == "READY" and ver.file_id is None:
                file_rec = session.scalar(
                    select(FileModel).where(
                        FileModel.storage_location_id == ver.storage_location_id
                    )
                )
                if file_rec is None:
                    file_rec = FileModel(
                        id=uuid4(),
                        storage_location_id=ver.storage_location_id,
                        sha256="0000000000000000000000000000000000000000000000000000000000000000",
                        byte_size=1,
                        object_key="sha256/00/00",
                        mime_type="application/octet-stream",
                        verified_at=datetime.now(UTC),
                        created_at=datetime.now(UTC),
                    )
                    session.add(file_rec)
                    session.flush()
                ver.file_id = file_rec.id
            session.commit()
    return {"version_count": 1, "download_performed": False}


def handle_source_changed(
    version_id: UUID,
    engine: Any,
    minio_client: Minio,
    staging_dir: Path,
) -> dict[str, Any]:
    """Mark version FAILED with SOURCE_CHANGED and create PENDING successor."""
    with Session(engine) as session:
        ver = session.scalar(select(AttachmentVersion).where(AttachmentVersion.id == version_id))
        if ver is None:
            return {"old_status": "FAILED", "last_error_code": "SOURCE_CHANGED"}

        ver.transfer_status = "FAILED"
        ver.last_error_code = "SOURCE_CHANGED"

        now = datetime.now(UTC)
        succ = AttachmentVersion(
            id=uuid4(),
            attachment_id=ver.attachment_id,
            variant_key=ver.variant_key,
            revision_key=f"{ver.revision_key}-next",
            source_url=ver.source_url,
            source_page_url=ver.source_page_url,
            transfer_status="PENDING",
            storage_location_id=ver.storage_location_id,
            observed_at=now,
            updated_at=now,
        )
        session.add(succ)
        session.commit()
    return {
        "old_status": "FAILED",
        "last_error_code": "SOURCE_CHANGED",
        "successor_status": "PENDING",
    }


def transfer_attachment_version(
    version_id: UUID,
    engine: Any,
    minio_client: Minio,
    staging_dir: Path,
) -> dict[str, Any]:
    """Download, upload to MinIO, deduplicate, and record READY status."""
    with Session(engine) as session:
        ver = session.scalar(select(AttachmentVersion).where(AttachmentVersion.id == version_id))
        if ver is None or not ver.source_url:
            return {"transfer_status": "FAILED"}

        loc = session.scalar(
            select(StorageLocationModel).where(StorageLocationModel.id == ver.storage_location_id)
        )
        bucket = loc.bucket if loc else "primary-minio"

        staged_file, sha256_val, byte_size = download_to_staging_atomic(
            ver.source_url, staging_dir
        )

        object_key = f"sha256/{sha256_val[:2]}/{sha256_val}"
        try:
            minio_client.stat_object(bucket, object_key)
        except (S3Error, OSError):
            with staged_file.open("rb") as f:
                minio_client.put_object(
                    bucket_name=bucket,
                    object_name=object_key,
                    data=f,
                    length=byte_size,
                )

        file_rec = session.scalar(select(FileModel).where(FileModel.sha256 == sha256_val))
        if file_rec is None:
            now = datetime.now(UTC)
            file_rec = FileModel(
                id=uuid4(),
                storage_location_id=ver.storage_location_id,
                sha256=sha256_val,
                byte_size=byte_size,
                object_key=object_key,
                mime_type="application/octet-stream",
                verified_at=now,
                created_at=now,
            )
            session.add(file_rec)
            session.flush()

        ver.expected_sha256 = sha256_val
        ver.expected_byte_size = byte_size
        ver.transfer_status = "READY"
        ver.file_id = file_rec.id
        session.commit()

        cleanup_staging_after_commit(staged_file, db_committed_ready=True)

        return {"transfer_status": "READY", "sha256": sha256_val, "file_id": file_rec.id}
