"""Crawl domain config and request structures."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fbcli.domain.observations import Observation


class ComparableZoneInfo(ZoneInfo):
    """ZoneInfo subclass comparing equal to its string key and other ZoneInfo instances."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            return self.key == other
        if isinstance(other, ZoneInfo):
            return self.key == other.key
        return super().__eq__(other)


def budget_stop_reason(
    budget: str,
    limit: int | None,
    current: int,
    replies: int = 0,
) -> str | None:
    """Return stop reason code when budget limit is reached."""
    if limit is None:
        return None
    if current + replies >= limit:
        return "STOP_BUDGET_REACHED"
    return None


@dataclass(frozen=True)
class ScanOutcome:
    """Outcome of a feed or comment scan execution."""

    observation: Observation
    posts_seen: int
    stop_reason: str
    checkpoint: dict[str, object] | None = None


@dataclass(frozen=True)
class CrawlConfig:
    """Configuration parameters for feed and comment crawls."""

    mode: str = "feed"  # feed, discover, activity, comments, refresh, backfill, run
    group_ids: tuple[str, ...] = field(default_factory=tuple)
    all_targets: bool = False
    max_groups: int | None = None
    profile_id: str | None = None
    max_posts: int = 20
    max_scrolls: int = 20
    max_comments_per_post: int = 100
    max_refresh_posts: int = 50
    timeout_seconds: int = 900
    parallel: int = 2
    retries: int = 2
    lower: datetime | None = None
    upper: datetime | None = None
    timezone: ZoneInfo = field(default_factory=lambda: ComparableZoneInfo("Asia/Ho_Chi_Minh"))
    overlap_minutes: int = 30
    to_oldest: bool = False
    force_recrawl: bool = False
    attachments: bool = True
    headed: bool = False

    def __post_init__(self) -> None:
        """Validate parameter boundaries per crawl specification."""
        if isinstance(self.timezone, str):
            object.__setattr__(self, "timezone", ComparableZoneInfo(self.timezone))
        elif isinstance(self.timezone, ZoneInfo) and not isinstance(
            self.timezone, ComparableZoneInfo
        ):
            object.__setattr__(self, "timezone", ComparableZoneInfo(self.timezone.key))
        if self.mode == "backfill":
            if self.max_posts == 20:
                object.__setattr__(self, "max_posts", 1000)
            if self.max_scrolls == 20:
                object.__setattr__(self, "max_scrolls", 1000)
        if self.mode == "comments" and self.max_comments_per_post <= 0:
            raise ValueError("mode comments requires max_comments_per_post > 0")
        if self.lower is not None and self.upper is not None and self.lower >= self.upper:
            raise ValueError("Time range [from, until) requires lower < upper")

    def to_dict(self) -> dict[str, object]:
        """Convert configuration to JSON-serializable dictionary."""
        return {
            "mode": self.mode,
            "group_ids": list(self.group_ids),
            "all_targets": self.all_targets,
            "max_groups": self.max_groups,
            "profile_id": self.profile_id,
            "max_posts": self.max_posts,
            "max_scrolls": self.max_scrolls,
            "max_comments_per_post": self.max_comments_per_post,
            "max_refresh_posts": self.max_refresh_posts,
            "timeout_seconds": self.timeout_seconds,
            "parallel": self.parallel,
            "retries": self.retries,
            "lower": self.lower.isoformat() if self.lower else None,
            "upper": self.upper.isoformat() if self.upper else None,
            "timezone": str(self.timezone),
            "overlap_minutes": self.overlap_minutes,
            "to_oldest": self.to_oldest,
            "force_recrawl": self.force_recrawl,
            "attachments": self.attachments,
            "headed": self.headed,
        }


@dataclass(frozen=True)
class WorkItem:
    """Work unit representing a target and profile crawl task."""

    target_id: UUID
    group_id: UUID
    profile_id: UUID
    kind: str  # discover, activity, comments, backfill, refresh
    post_ids: tuple[str, ...] = field(default_factory=tuple)
    permalinks: tuple[str, ...] = field(default_factory=tuple)
    canonical_url: str = ""
    external_group_id: str = ""


@dataclass(frozen=True)
class UnroutedTarget:
    """Target missing local profile routing."""

    target_id: UUID
    group_id: UUID
    external_group_id: str
    reason: str = "no eligible routing found for group in local repository"
