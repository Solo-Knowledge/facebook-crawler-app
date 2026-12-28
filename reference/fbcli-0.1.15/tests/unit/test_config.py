"""Tests for Settings, resolver and redaction."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from fbcli.config.redaction import redact
from fbcli.config.resolver import load_settings
from fbcli.config.settings import Settings


def test_settings_is_immutable() -> None:
    s = Settings(
        minio_prefix="attachments",
        crawl_defaults={},
        transfer_defaults={},
    )
    with pytest.raises(FrozenInstanceError):
        s.minio_prefix = "modified"  # type: ignore[misc]


def test_config_resolution_precedence(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_MINIO_BUCKET=bucket-from-file\nFBCLI_MINIO_PREFIX=from-file\n")

    environ = {
        "FBCLI_MINIO_PREFIX": "from-env",
        "FBCLI_DATABASE_URL": "postgresql://user:pass@host/db",
    }
    overrides = {
        "minio_prefix": "from-cli",
    }

    settings, _paths = load_settings(
        env_file=env_file,
        environ=environ,
        executable=Path("/usr/bin/fbcli"),
        source_root=tmp_path,
        overrides=overrides,
    )

    # CLI override wins
    assert settings.minio_prefix == "from-cli"
    # Env wins over file
    assert settings.database_url == "postgresql://user:pass@host/db"
    # File wins over default
    assert settings.minio_bucket == "bucket-from-file"


def test_redact_masks_secrets() -> None:
    assert (
        redact("postgres://user:super_secret_pw@127.0.0.1:5432/db")
        == "postgres://user:***@127.0.0.1:5432/db"
    )
    assert redact("super_secret_token_12345678") == "***"
    assert redact("") == ""


@pytest.mark.contract
@pytest.mark.parametrize(
    ("cli", "process", "file_value", "expected"),
    [
        ("cli-value", "process-value", "file-value", "cli-value"),
        (None, "process-value", "file-value", "process-value"),
        (None, None, "file-value", "file-value"),
        (None, None, None, "attachments"),
    ],
    ids=["cli-over-all", "process-over-file-default", "file-over-default", "default"],
)
def test_config_four_way_precedence(
    tmp_path: Path,
    cli: str | None,
    process: str | None,
    file_value: str | None,
    expected: str,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"FBCLI_MINIO_PREFIX={file_value}\n" if file_value else "")
    settings, _ = load_settings(
        env_file,
        {"FBCLI_MINIO_PREFIX": process} if process is not None else {},
        tmp_path / "fbcli",
        tmp_path,
        {"minio_prefix": cli},
    )
    assert settings.minio_prefix == expected


@pytest.mark.contract
def test_default_crawl_limits_match_business_policy(tmp_path: Path) -> None:
    settings, _ = load_settings(None, {}, tmp_path / "fbcli", tmp_path, {})
    expected = {
        "max_posts": 20,
        "max_scrolls": 20,
        "max_comments": 100,
        "parallel": 2,
        "timeout": 900,
        "retries": 2,
    }
    assert {key: settings.crawl_defaults[key] for key in expected} == expected


@pytest.mark.contract
@pytest.mark.parametrize(
    ("mode", "posts", "scrolls"),
    [("discover", 20, 20), ("activity", 20, 20), ("backfill", 1000, 1000)],
    ids=["discover", "activity", "backfill"],
)
def test_crawl_mode_defaults_match_business_policy(mode: str, posts: int, scrolls: int) -> None:
    from datetime import UTC, datetime

    from tests.support.contracts import require_callable

    crawl_config = require_callable(
        "fbcli.domain.crawl", "CrawlConfig", tc_id="TC-UNIT-01", business_task="B13"
    )
    # Supply an explicit range so backfill validity is independent of its defaults.
    config = crawl_config(
        mode=mode,
        group_ids=(),
        all_targets=True,
        lower=datetime(2026, 10, 23, 17, tzinfo=UTC),
        upper=datetime(2026, 10, 24, 17, tzinfo=UTC),
    )
    assert config.max_posts == posts
    assert config.max_scrolls == scrolls
    assert config.max_comments_per_post == 100
    assert config.max_refresh_posts == 50
    assert config.timeout_seconds == 900
    assert config.parallel == 2
    assert config.retries == 2
    assert config.timezone == "Asia/Ho_Chi_Minh"
