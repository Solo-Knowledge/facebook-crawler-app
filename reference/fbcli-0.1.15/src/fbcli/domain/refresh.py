"""Pure refresh policy calculations for comment updates and failure backoffs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class RefreshDecision:
    """Calculated decision for scheduling next comment crawl attempt."""

    next_at: datetime
    interval_minutes: int
    failures: int


def refresh_due(
    outcome: str,
    changed: bool,
    previous_minutes: int | None,
    failure_count: int,
    now: datetime,
) -> RefreshDecision:
    """Calculate next comment refresh interval and failure count.

    Policy:
    - Failure / Error: starts at 10m backoff, doubles per failure up to 360m.
    - PARTIAL / UNVERIFIED: retry after 10m.
    - COMPLETE with changes: 30m.
    - COMPLETE unchanged: doubles from previous (or 30m) up to 10080m (7 days).
    """
    normalized_outcome = outcome.upper()

    if normalized_outcome in ("FAILED", "ERROR"):
        failures = failure_count + 1
        # 10 * 2^(failures-1), capped at 360
        interval = min(360, 10 * (2 ** (failures - 1)))
        return RefreshDecision(
            next_at=now + timedelta(minutes=interval),
            interval_minutes=interval,
            failures=failures,
        )

    if normalized_outcome in ("PARTIAL", "UNVERIFIED"):
        interval = 10
        return RefreshDecision(
            next_at=now + timedelta(minutes=interval),
            interval_minutes=interval,
            failures=failure_count,
        )

    if normalized_outcome == "COMPLETE":
        if changed:
            interval = 30
            return RefreshDecision(
                next_at=now + timedelta(minutes=interval),
                interval_minutes=interval,
                failures=0,
            )
        # Unchanged: doubles from previous or starts at 30
        if previous_minutes is None:
            interval = 30
        else:
            interval = min(10080, max(30, previous_minutes * 2))
        return RefreshDecision(
            next_at=now + timedelta(minutes=interval),
            interval_minutes=interval,
            failures=0,
        )

    # Fallback default
    interval = 10
    return RefreshDecision(
        next_at=now + timedelta(minutes=interval),
        interval_minutes=interval,
        failures=failure_count,
    )
