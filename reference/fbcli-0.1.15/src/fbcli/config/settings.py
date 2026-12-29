"""Frozen application settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Settings:
    """Immutable configuration snapshot resolved once per invocation."""

    database_url: str | None = None
    minio_endpoint: str | None = None
    minio_access_key: str | None = None
    minio_secret_key: str | None = None
    minio_bucket: str | None = None
    minio_prefix: str = "attachments"
    minio_secure: bool = True
    tls_ca: str | None = None
    crawl_defaults: dict[str, Any] = field(default_factory=dict)
    transfer_defaults: dict[str, Any] = field(default_factory=dict)
