"""Vietnam report days over UTC storage."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from fbcrawler.core.domain.report_days import VIETNAM, bounds, day_of


def test_vietnam_is_utc_plus_7() -> None:
    assert VIETNAM.utcoffset(None) == timedelta(hours=7)


def test_day_changes_at_17_utc() -> None:
    assert day_of(datetime(2026, 12, 1, 16, 59, tzinfo=UTC)) == date(2026, 12, 1)
    assert day_of(datetime(2026, 12, 1, 17, 1, tzinfo=UTC)) == date(2026, 12, 2)


def test_day_of_other_zone() -> None:
    moment = datetime(2026, 12, 2, 5, 0, tzinfo=timezone(timedelta(hours=-8)))  # 13:00Z
    assert day_of(moment) == date(2026, 12, 2)


def test_naive_moment_is_refused() -> None:
    with pytest.raises(ValueError):
        day_of(datetime(2026, 12, 1, 1, 0))


def test_bounds_are_half_open_in_utc() -> None:
    lo, hi = bounds(date(2026, 12, 2), date(2026, 12, 3))
    assert lo == datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
    assert hi == datetime(2026, 12, 3, 17, 0, tzinfo=UTC)
    assert lo.tzinfo is UTC and hi.tzinfo is UTC
