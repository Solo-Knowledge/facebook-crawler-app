"""Unit tests for Facebook post and comment time parsing and classification."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from fbcrawler.core.domain.time_range import ParsedTime, classify_time, parse_time

UTC_ZONE = ZoneInfo("UTC")


def test_parse_time_iso_utc() -> None:
    """ISO 8601 UTC string produces HIGH confidence aware UTC datetime."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    result = parse_time("2026-10-24T10:00:00.000Z", reference=ref)

    assert result.confidence == "HIGH"
    assert result.instant == datetime(2026, 10, 24, 10, 0, 0, tzinfo=UTC)
    assert result.reason == "ISO 8601 parsed"


def test_parse_time_relative_minutes() -> None:
    """Relative minutes in Vietnamese and English calculate offset from reference."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    res_vn = parse_time("5 phút trước", reference=ref)
    assert res_vn.confidence == "MEDIUM"
    assert res_vn.instant == datetime(2026, 10, 24, 11, 55, 0, tzinfo=UTC)

    res_en = parse_time("10m", reference=ref)
    assert res_en.confidence == "MEDIUM"
    assert res_en.instant == datetime(2026, 10, 24, 11, 50, 0, tzinfo=UTC)

    res_long = parse_time("15 minutes ago", reference=ref)
    assert res_long.confidence == "MEDIUM"
    assert res_long.instant == datetime(2026, 10, 24, 11, 45, 0, tzinfo=UTC)


def test_parse_time_relative_hours() -> None:
    """Relative hours subtract from reference time."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    res_vn = parse_time("2 giờ trước", reference=ref)
    assert res_vn.confidence == "MEDIUM"
    assert res_vn.instant == datetime(2026, 10, 24, 10, 0, 0, tzinfo=UTC)

    res_en = parse_time("3h", reference=ref)
    assert res_en.confidence == "MEDIUM"
    assert res_en.instant == datetime(2026, 10, 24, 9, 0, 0, tzinfo=UTC)


def test_parse_time_relative_days_and_weeks() -> None:
    """Relative days, weeks, and yesterday resolve accurately."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    res_day = parse_time("1 ngày trước", reference=ref)
    assert res_day.confidence == "MEDIUM"
    assert res_day.instant == datetime(2026, 10, 23, 12, 0, 0, tzinfo=UTC)

    res_yesterday = parse_time("Hôm qua", reference=ref)
    assert res_yesterday.confidence == "MEDIUM"
    assert res_yesterday.instant == datetime(2026, 10, 23, 12, 0, 0, tzinfo=UTC)

    res_week = parse_time("1 tuần trước", reference=ref)
    assert res_week.confidence == "MEDIUM"
    assert res_week.instant == datetime(2026, 10, 17, 12, 0, 0, tzinfo=UTC)


def test_parse_time_yesterday_with_time_suffix() -> None:
    """Yesterday / Hôm qua with time suffix parses instant accurately instead of UNKNOWN."""
    vn_tz = ZoneInfo("Asia/Ho_Chi_Minh")
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    res_vn = parse_time("Hôm qua lúc 14:00", reference=ref, timezone=vn_tz)
    assert res_vn.confidence == "MEDIUM"
    # Yesterday Oct 23 at 14:00 VN (UTC+7) -> 07:00 UTC
    assert res_vn.instant == datetime(2026, 10, 23, 7, 0, 0, tzinfo=UTC)

    res_en = parse_time("Yesterday at 3:00 PM", reference=ref, timezone=vn_tz)
    assert res_en.confidence == "MEDIUM"
    # Yesterday Oct 23 at 15:00 VN (UTC+7) -> 08:00 UTC
    assert res_en.instant == datetime(2026, 10, 23, 8, 0, 0, tzinfo=UTC)


def test_parse_time_epoch_timestamp() -> None:
    """Numeric unix timestamp string parses with HIGH confidence."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    result = parse_time("1729764000", reference=ref)

    assert result.confidence == "HIGH"
    assert result.instant == datetime(2024, 10, 24, 10, 0, 0, tzinfo=UTC)


def test_parse_time_invalid_or_empty() -> None:
    """Null, empty or unrelated label returns UNKNOWN confidence and None instant."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    assert parse_time(None, reference=ref) == ParsedTime(
        None, "UNKNOWN", "empty or null raw candidate"
    )
    assert parse_time("", reference=ref).confidence == "UNKNOWN"
    assert parse_time("   ", reference=ref).confidence == "UNKNOWN"
    assert parse_time("Thích · Phản hồi · 12", reference=ref).confidence == "UNKNOWN"


def test_parse_time_timezone_conversion() -> None:
    """Timezone default converts localized date to UTC instant."""
    ref = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    vn_tz = ZoneInfo("Asia/Ho_Chi_Minh")

    # Date string with local hour in Vietnam (UTC+7)
    res = parse_time("24 tháng 10 lúc 14:00", reference=ref, timezone=vn_tz)
    assert res.confidence in ("HIGH", "MEDIUM")
    assert res.instant is not None
    # 14:00 in UTC+7 is 07:00 UTC
    assert res.instant == datetime(2026, 10, 24, 7, 0, 0, tzinfo=UTC)


def test_classify_time_half_open_bounds() -> None:
    """Classification adheres to [lower, upper) half-open semantics."""
    lower = datetime(2026, 10, 1, 0, 0, 0, tzinfo=UTC)
    upper = datetime(2026, 10, 5, 0, 0, 0, tzinfo=UTC)

    # Upper bound is exclusive: instant == upper -> above
    assert classify_time(datetime(2026, 10, 5, 0, 0, 0, tzinfo=UTC), lower, upper) == "above"
    assert classify_time(datetime(2026, 10, 6, 0, 0, 0, tzinfo=UTC), lower, upper) == "above"

    # Lower bound is inclusive: instant == lower -> include
    assert classify_time(datetime(2026, 10, 1, 0, 0, 0, tzinfo=UTC), lower, upper) == "include"

    # Inside interval -> include
    assert classify_time(datetime(2026, 10, 3, 12, 0, 0, tzinfo=UTC), lower, upper) == "include"

    # Strictly below lower -> below
    assert classify_time(datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC), lower, upper) == "below"

    # None instant -> unknown
    assert classify_time(None, lower, upper) == "unknown"


def test_classify_time_unbounded_endpoints() -> None:
    """Classification supports unbounded lower and upper endpoints."""
    upper = datetime(2026, 10, 5, 0, 0, 0, tzinfo=UTC)
    lower = datetime(2026, 10, 1, 0, 0, 0, tzinfo=UTC)

    # lower=None (unbounded past)
    assert classify_time(datetime(2020, 1, 1, 0, 0, 0, tzinfo=UTC), None, upper) == "include"
    assert classify_time(datetime(2026, 10, 5, 0, 0, 0, tzinfo=UTC), None, upper) == "above"

    # upper=None (unbounded future)
    assert classify_time(datetime(2026, 10, 2, 0, 0, 0, tzinfo=UTC), lower, None) == "include"
    assert classify_time(datetime(2026, 9, 1, 0, 0, 0, tzinfo=UTC), lower, None) == "below"


@pytest.mark.parametrize(
    ("raw", "now", "expected"),
    [
        ("24 tháng 12", datetime(2027, 1, 5), datetime(2026, 12, 24)),
        ("6 tháng 1", datetime(2027, 1, 5, 12), datetime(2027, 1, 6)),
        ("7 tháng 1", datetime(2027, 1, 5, 12), datetime(2026, 1, 7)),
        ("29 tháng 2", datetime(2029, 1, 5), datetime(2028, 2, 29)),
        ("29 tháng 2", datetime(2028, 3, 1), datetime(2028, 2, 29)),
        ("24 tháng 12, 2027", datetime(2027, 1, 5), datetime(2027, 12, 24)),
    ],
)
def test_parse_time_year_less_date_is_not_in_the_future(
    raw: str, now: datetime, expected: datetime
) -> None:
    result = parse_time(raw, now.replace(tzinfo=UTC), UTC_ZONE)

    assert result.instant == expected.replace(tzinfo=UTC)


@pytest.mark.parametrize("now", [datetime(2027, 1, 5), datetime(2028, 1, 5)])
def test_parse_time_leap_day_without_a_recent_year_is_unknown(now: datetime) -> None:
    result = parse_time("29 tháng 2", now.replace(tzinfo=UTC), UTC_ZONE)

    assert result.confidence == "UNKNOWN"


@pytest.mark.parametrize(
    "raw",
    [
        "Sunday 8 March 2026 at 15:09",
        "Sunday, March 8, 2026 at 3:09 PM",
        "Sunday, March 8, 2026 at 3:09\u202fPM",
        "8 March 2026 at 15:09",
        "Chủ Nhật, 8 Tháng 3, 2026 lúc 15:09",
        "Chủ nhật, 8 tháng 3, 2026 lúc 15:09",
    ],
)
def test_parse_time_full_date_of_a_tooltip(raw: str) -> None:
    result = parse_time(raw, datetime(2026, 12, 30, tzinfo=UTC))

    assert result.instant == datetime(2026, 3, 8, 8, 9, tzinfo=UTC)
    assert result.confidence == "HIGH"


def test_parse_time_weekday_other_than_sunday() -> None:
    now = datetime(2026, 12, 30, tzinfo=UTC)
    expected = datetime(2022, 2, 26, 14, 4, tzinfo=UTC)

    assert parse_time("Thứ Bảy, 26 Tháng 2, 2022 lúc 21:04", now).instant == expected
    assert parse_time("Saturday 26 February 2022 at 21:04", now).instant == expected


@pytest.mark.parametrize("raw", ["March Madness 2026", "8 Marchers 2026", "31 February 2026"])
def test_parse_time_text_that_is_no_english_date_is_unknown(raw: str) -> None:
    assert parse_time(raw, datetime(2026, 12, 30, tzinfo=UTC)).confidence == "UNKNOWN"
