"""Configuration resolver."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from fbcli.config.paths import Paths, resolve_paths
from fbcli.config.settings import Settings


def load_settings(
    env_file: Path | None,
    environ: Mapping[str, str],
    executable: Path,
    source_root: Path | None,
    overrides: Mapping[str, Any],
) -> tuple[Settings, Paths]:
    """Resolve settings: overrides > environ > env_file > defaults."""
    file_vars: dict[str, str] = {}
    if env_file is not None and env_file.is_file():
        parsed = dotenv_values(env_file)
        file_vars = {k: v for k, v in parsed.items() if v is not None}

    def get_val(key: str, env_key: str, default: Any = None) -> Any:
        if key in overrides and overrides[key] is not None:
            return overrides[key]
        if env_key in environ:
            return environ[env_key]
        if env_key in file_vars:
            return file_vars[env_key]
        return default

    database_url = get_val("database_url", "FBCLI_DATABASE_URL")
    minio_endpoint = get_val("minio_endpoint", "FBCLI_MINIO_ENDPOINT")
    minio_access_key = get_val("minio_access_key", "FBCLI_MINIO_ACCESS_KEY")
    minio_secret_key = get_val("minio_secret_key", "FBCLI_MINIO_SECRET_KEY")
    minio_bucket = get_val("minio_bucket", "FBCLI_MINIO_BUCKET")
    minio_prefix = get_val("minio_prefix", "FBCLI_MINIO_PREFIX", default="attachments")
    minio_secure_raw = get_val("minio_secure", "FBCLI_MINIO_SECURE", default="true")
    minio_secure = str(minio_secure_raw).lower() not in ("false", "0", "no")
    tls_ca = get_val("tls_ca", "FBCLI_TLS_CA")

    crawl_defaults = {
        "max_posts": int(get_val("default_max_posts", "FBCLI_DEFAULT_MAX_POSTS", default=20)),
        "max_scrolls": int(
            get_val("default_max_scrolls", "FBCLI_DEFAULT_MAX_SCROLLS", default=20)
        ),
        "max_comments": int(
            get_val("default_max_comments", "FBCLI_DEFAULT_MAX_COMMENTS", default=100)
        ),
        "parallel": int(get_val("browser_parallelism", "FBCLI_BROWSER_PARALLELISM", default=2)),
        "timeout": int(get_val("attempt_timeout", "FBCLI_ATTEMPT_TIMEOUT_SECONDS", default=900)),
        "retries": int(get_val("max_retries", "FBCLI_MAX_RETRIES", default=2)),
    }

    transfer_defaults = {
        "max_file_bytes": int(
            get_val("max_file_bytes", "FBCLI_MAX_FILE_BYTES", default=2147483648)
        ),
        "max_staging_bytes": int(
            get_val("max_staging_bytes", "FBCLI_MAX_STAGING_BYTES", default=10737418240)
        ),
        "min_free_bytes": int(
            get_val("min_free_bytes", "FBCLI_MIN_FREE_BYTES", default=1073741824)
        ),
        "max_pending_versions": int(
            get_val("max_pending_versions", "FBCLI_MAX_PENDING_VERSIONS", default=10000)
        ),
        "parallel": int(get_val("transfer_parallelism", "FBCLI_TRANSFER_PARALLELISM", default=2)),
        "timeout": int(get_val("transfer_timeout", "FBCLI_TRANSFER_TIMEOUT_SECONDS", default=300)),
    }

    settings = Settings(
        database_url=database_url,
        minio_endpoint=minio_endpoint,
        minio_access_key=minio_access_key,
        minio_secret_key=minio_secret_key,
        minio_bucket=minio_bucket,
        minio_prefix=minio_prefix,
        minio_secure=minio_secure,
        tls_ca=tls_ca,
        crawl_defaults=crawl_defaults,
        transfer_defaults=transfer_defaults,
    )

    paths = resolve_paths(env_file, executable, source_root)
    return settings, paths
