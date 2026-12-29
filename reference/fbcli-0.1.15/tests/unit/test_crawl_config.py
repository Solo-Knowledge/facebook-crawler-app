"""Unit tests for CrawlConfig validation, defaults, and immutability."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from fbcli.domain.crawl import CrawlConfig


def test_crawl_config_defaults() -> None:
    """Validate default parameter values per specification."""
    cfg = CrawlConfig()
    assert cfg.parallel == 2
    assert cfg.retries == 2
    assert cfg.timeout_seconds == 900
    assert cfg.max_comments_per_post == 100
    assert cfg.max_refresh_posts == 50
    assert cfg.timezone == ZoneInfo("Asia/Ho_Chi_Minh")
    assert cfg.overlap_minutes == 30
    assert cfg.attachments is True
    assert cfg.headed is False


def test_crawl_config_immutability() -> None:
    """CrawlConfig must be frozen / immutable."""
    cfg = CrawlConfig()
    with pytest.raises(FrozenInstanceError):
        # type: ignore[misc]
        cfg.mode = "activity"  # type: ignore[misc]


def test_crawl_config_comments_mode_requires_positive_limit() -> None:
    """Mode comments rejects max_comments_per_post <= 0."""
    with pytest.raises(ValueError, match="max_comments_per_post"):
        CrawlConfig(mode="comments", max_comments_per_post=0)

    with pytest.raises(ValueError, match="max_comments_per_post"):
        CrawlConfig(mode="comments", max_comments_per_post=-5)

    # Optional comments modes allow 0
    cfg_feed = CrawlConfig(mode="feed", max_comments_per_post=0)
    assert cfg_feed.max_comments_per_post == 0

    cfg_discover = CrawlConfig(mode="discover", max_comments_per_post=0)
    assert cfg_discover.max_comments_per_post == 0


def test_crawl_config_time_range_validation() -> None:
    """Validation for [from, until) range."""
    now = datetime.now(UTC)
    earlier = now - datetime.resolution

    # Valid range: lower < upper
    cfg = CrawlConfig(lower=earlier, upper=now)
    assert cfg.lower == earlier
    assert cfg.upper == now

    # Invalid range: lower >= upper
    with pytest.raises(ValueError, match=r"\[from, until\)"):
        CrawlConfig(lower=now, upper=earlier)

    with pytest.raises(ValueError, match=r"\[from, until\)"):
        CrawlConfig(lower=now, upper=now)


def test_crawl_config_to_dict_preserves_effective_config() -> None:
    """Effective config serialization preserves values."""
    cfg = CrawlConfig(
        mode="discover",
        group_ids=("123", "456"),
        all_targets=True,
        max_posts=20,
        max_scrolls=20,
    )
    data = cfg.to_dict()
    assert data["mode"] == "discover"
    assert data["group_ids"] == ["123", "456"]
    assert data["all_targets"] is True
    assert data["max_posts"] == 20
    assert data["max_scrolls"] == 20
    assert data["timeout_seconds"] == 900
    assert data["parallel"] == 2
