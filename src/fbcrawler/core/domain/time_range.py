"""Time parsing and half-open classification for Facebook timestamps."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

# Facebook writes times in the zone of the browser, so the browser is opened in the zone that
# they are read in.
PAGE_TIMEZONE = "Asia/Ho_Chi_Minh"
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = (
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_EN_DATE = re.compile(
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?"
    rf"(?:(?P<day>\d{{1,2}})\s+{_MONTH}|{_MONTH.replace('month', 'month2')}\s+(?P<day2>\d{{1,2}}))"
    r"(?:,?\s+(?P<year>\d{4}))?"
    r"(?:,?\s+(?:at\s+)?(?P<hour>\d{1,2}):(?P<minute>\d{2})(?:\s*(?P<half>[ap])m)?)?",
    re.IGNORECASE,
)
_VI_WEEKDAY = re.compile(r"^(?:thứ\s+\S+|chủ nhật),?\s+", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedTime:
    """Normalized parse result for a timestamp candidate."""

    instant: datetime | None
    confidence: str
    reason: str


class TimeStatus(str):
    """String subclass that matches both legacy lowercase and contract uppercase time bounds."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            s = self.lower()
            o = other.lower()
            if s == o:
                return True
            mapping = {
                "below": {"below", "before"},
                "above": {"above", "after"},
                "include": {"include", "in_range"},
                "unknown": {"unknown"},
            }
            return o in mapping.get(s, {s})
        return super().__eq__(other)

    def __hash__(self) -> int:
        return hash(self.lower())


def _date(
    text: str,
    year: int | None,
    month: int,
    day: int,
    hour: int,
    minute: int,
    ref: datetime,
    tz: ZoneInfo,
) -> ParsedTime | None:
    # A date written without a year is the last such date: this year's, unless that is
    # still to come, in which case last year's. A day of slack covers clock differences.
    this_year = ref.astimezone(tz).year
    years = (year,) if year is not None else (this_year, this_year - 1)
    for candidate in years:
        try:
            dt = datetime(candidate, month, day, hour, minute, tzinfo=tz)
        except ValueError:
            continue
        if year is None and dt > ref + timedelta(days=1):
            continue
        confidence = "HIGH" if year is not None else "MEDIUM"
        return ParsedTime(dt.astimezone(UTC), confidence, f"date parsed: {text}")
    return None


def parse_time(
    raw: str | None,
    reference: datetime,
    timezone: ZoneInfo | str = ZoneInfo(PAGE_TIMEZONE),
) -> ParsedTime:
    """Parse a candidate timestamp into UTC instant and confidence."""
    if not raw or not raw.strip():
        return ParsedTime(None, "UNKNOWN", "empty or null raw candidate")

    tz = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
    text = raw.strip()
    ref = reference if reference.tzinfo is not None else reference.replace(tzinfo=UTC)

    # 1. Numeric epoch timestamps (10 digits seconds, 13 digits ms)
    if re.fullmatch(r"\d{10}", text):
        return ParsedTime(
            datetime.fromtimestamp(int(text), UTC),
            "HIGH",
            "epoch timestamp parsed",
        )
    if re.fullmatch(r"\d{13}", text):
        return ParsedTime(
            datetime.fromtimestamp(int(text) / 1000.0, UTC),
            "HIGH",
            "epoch timestamp parsed",
        )

    # 2. ISO 8601 strings
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        try:
            iso_str = text.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            return ParsedTime(dt.astimezone(UTC), "HIGH", "ISO 8601 parsed")
        except ValueError:
            pass

    # 3. Relative patterns: minutes, hours, days, weeks
    relative_patterns: list[tuple[str, int]] = [
        (r"^(\d+)\s*(?:phút|phut|min(?:ute)?s?|m)\s*(?:trước|ago)?$", 60),
        (r"^(\d+)\s*(?:giờ|gio|hour|hr|h)\s*(?:trước|ago)?$", 3600),
        (r"^(\d+)\s*(?:ngày|day|d)\s*(?:trước|ago)?$", 86400),
        (r"^(\d+)\s*(?:tuần|tuan|week|w)\s*(?:trước|ago)?$", 7 * 86400),
    ]
    for pattern, multiplier in relative_patterns:
        match = re.match(pattern, text, re.IGNORECASE)
        if match:
            n = int(match.group(1))
            instant = ref - timedelta(seconds=n * multiplier)
            return ParsedTime(instant.astimezone(UTC), "MEDIUM", f"relative: {text}")

    # 4. Yesterday / Hôm qua with optional time suffix ("Hôm qua lúc 14:00", "Yesterday at 3:00 PM")
    yesterday_match = re.match(
        r"^(hôm qua|yesterday)(?:\s+(?:lúc|at)\s+(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*([ap]m))?)?$",
        text,
        re.IGNORECASE,
    )
    if yesterday_match:
        if yesterday_match.group(2) and yesterday_match.group(3):
            ref_local = ref.astimezone(tz) - timedelta(days=1)
            hour = int(yesterday_match.group(2))
            minute = int(yesterday_match.group(3))
            ampm = yesterday_match.group(4)
            if ampm:
                ampm_lower = ampm.lower()
                if ampm_lower == "pm" and hour < 12:
                    hour += 12
                elif ampm_lower == "am" and hour == 12:
                    hour = 0
            try:
                dt = datetime(
                    ref_local.year,
                    ref_local.month,
                    ref_local.day,
                    hour,
                    minute,
                    tzinfo=tz,
                )
                return ParsedTime(
                    dt.astimezone(UTC),
                    "MEDIUM",
                    f"relative: yesterday with time {text}",
                )
            except ValueError:
                pass
        instant = ref - timedelta(days=1)
        return ParsedTime(instant.astimezone(UTC), "MEDIUM", "relative: yesterday")

    # 5. Vietnamese date formats: "24 tháng 10 lúc 14:00", "24 thg 10, 2026 lúc 14:00"
    vn_date_match = re.match(
        r"^(\d{1,2})\s+(?:tháng|thg)\s+(\d{1,2})(?:[,\s]+(\d{4}))?(?:\s+(?:lúc|at)\s+(\d{1,2}):(\d{2}))?",
        _VI_WEEKDAY.sub("", text),
        re.IGNORECASE,
    )
    if vn_date_match:
        day = int(vn_date_match.group(1))
        month = int(vn_date_match.group(2))
        year = int(vn_date_match.group(3)) if vn_date_match.group(3) else None
        hour = int(vn_date_match.group(4)) if vn_date_match.group(4) else 0
        minute = int(vn_date_match.group(5)) if vn_date_match.group(5) else 0
        if found := _date(text, year, month, day, hour, minute, ref, tz):
            return found

    # 6. English dates: "Sunday 8 March 2026 at 15:09", "March 8, 2026 at 3:09 PM"
    if en := _EN_DATE.fullmatch(text):
        hour, half = int(en["hour"] or 0), (en["half"] or "").lower()
        if half and hour <= 12:
            hour = hour % 12 + (12 if half == "p" else 0)
        found = _date(
            text,
            int(en["year"]) if en["year"] else None,
            _MONTHS.index((en["month"] or en["month2"])[:3].lower()) + 1,
            int(en["day"] or en["day2"]),
            hour,
            int(en["minute"] or 0),
            ref,
            tz,
        )
        if found:
            return found

    return ParsedTime(None, "UNKNOWN", f"unrecognized format: {text[:60]}")


def classify_time(
    instant: datetime | None,
    lower: datetime | None,
    upper: datetime | None,
) -> TimeStatus:
    """Classify an instant against [lower, upper) half-open bounds.

    Interval bounds:
    - lower: inclusive (instant >= lower). None means unbounded past.
    - upper: exclusive (instant < upper). None means unbounded future.

    Returns:
    - 'include': within [lower, upper)
    - 'above': instant >= upper (newer than upper bound)
    - 'below': instant < lower (older than lower bound)
    - 'unknown': instant is None
    """
    if instant is None:
        return TimeStatus("unknown")

    t = instant if instant.tzinfo is not None else instant.replace(tzinfo=UTC)
    t = t.astimezone(UTC)

    if upper is not None:
        up = upper if upper.tzinfo is not None else upper.replace(tzinfo=UTC)
        up = up.astimezone(UTC)
        if t >= up:
            return TimeStatus("above")

    if lower is not None:
        low = lower if lower.tzinfo is not None else lower.replace(tzinfo=UTC)
        low = low.astimezone(UTC)
        if t < low:
            return TimeStatus("below")

    return TimeStatus("include")
