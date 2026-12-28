"""Domain transfer and version models for attachment storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

_DEFAULT_STORAGE_LOCATION = UUID("00000000-0000-0000-0000-000000000000")


@dataclass(frozen=True)
class TransferPolicy:
    """Transfer policy configuration for downloads and staging limits."""

    max_file_bytes: int = 2 * 1024**3
    max_staging_bytes: int = 10 * 1024**3
    min_free_bytes: int = 1024**3
    max_pending_versions: int = 10000
    parallel: int = 2
    timeout_seconds: int = 300
    retries: int = 2


@dataclass(frozen=True)
class StagedFile:
    """Representation of a staged local file with checksum and size."""

    path: Path
    sha256: str
    byte_size: int
    mime_type: str


@dataclass(frozen=True)
class Version:
    """Domain representation of an attachment version."""

    id: UUID
    attachment_id: UUID
    file_id: UUID | None = None
    transfer_status: str = "PENDING"
    source_url: str | None = None
    source_page_url: str = ""
    expected_sha256: str | None = None
    expected_byte_size: int | None = None
    storage_location_id: UUID = _DEFAULT_STORAGE_LOCATION
    planned_object_key: str | None = None
    variant_key: str = "original"
    revision_key: str = "initial"
    retry_count: int = 0
    next_retry_at: datetime | None = None
    last_error_code: str | None = None
    last_error_at: datetime | None = None
    observed_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class VerifiedObject:
    """Representation of an object verified in object storage."""

    storage_id: UUID
    object_key: str
    sha256: str
    byte_size: int
    mime_type: str
    version_id: str | None = None
    etag: str | None = None
    verified_at: datetime | None = None


@dataclass(frozen=True)
class TransferResult:
    """Result of a single attachment version transfer operation."""

    version_id: UUID
    status: str
    file_id: UUID | None = None
    error_code: str | None = None
