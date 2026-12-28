"""TC-UNIT-04: half-open UTC boundaries and explicit Vietnam date interpretation."""

from datetime import UTC, datetime

import pytest

from tests.support.clock import FakeClock
from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (datetime(2026, 10, 23, 16, 59, 59, tzinfo=UTC), "BEFORE"),
        (datetime(2026, 10, 23, 17, tzinfo=UTC), "IN_RANGE"),
        (datetime(2026, 10, 24, 16, 59, 59, tzinfo=UTC), "IN_RANGE"),
        (datetime(2026, 10, 24, 17, tzinfo=UTC), "AFTER"),
        (None, "UNKNOWN"),
    ],
    ids=["before-from", "exactly-from", "before-until", "exactly-until", "unknown"],
)
def test_time_range_is_from_inclusive_until_exclusive(instant, expected: str) -> None:
    classify_time = require_callable(
        "fbcli.domain.time_range", "classify_time", tc_id="TC-UNIT-04", business_task="B10"
    )
    assert (
        classify_time(
            instant,
            datetime(2026, 10, 23, 17, tzinfo=UTC),
            datetime(2026, 10, 24, 17, tzinfo=UTC),
        )
        == expected
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-10-24", datetime(2026, 10, 23, 17, tzinfo=UTC)),
        ("2026-10-25", datetime(2026, 10, 24, 17, tzinfo=UTC)),
    ],
    ids=["from-date", "until-date-no-extra-day"],
)
def test_date_only_uses_vietnam_midnight(raw: str, expected: datetime) -> None:
    parse_time = require_callable(
        "fbcli.domain.time_range", "parse_time", tc_id="TC-UNIT-04", business_task="B10"
    )
    clock = FakeClock(datetime(2026, 10, 26, 12, tzinfo=UTC))
    parsed = parse_time(raw, clock.now(), "Asia/Ho_Chi_Minh")
    assert parsed.instant == expected
    assert parsed.instant.utcoffset().total_seconds() == 0
