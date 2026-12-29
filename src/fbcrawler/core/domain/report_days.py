"""Report days: the Vietnam calendar day (UTC+7, no daylight saving) over UTC storage."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone

VIETNAM = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")


def day_of(moment: datetime) -> date:
    """The Vietnam day a moment falls on. `moment` must carry a time zone."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("moment must have a time zone")
    return moment.astimezone(VIETNAM).date()


def bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """The half-open range [start 00:00, end+1 00:00) of Vietnam days, in UTC."""
    first = datetime.combine(start, time.min, tzinfo=VIETNAM).astimezone(UTC)
    after = datetime.combine(end + timedelta(days=1), time.min, tzinfo=VIETNAM).astimezone(UTC)
    return first, after
