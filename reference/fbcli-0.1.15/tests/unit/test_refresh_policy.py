"""TC-UNIT-06: D01 business schedule, independently calculated literal outcomes."""

from datetime import UTC, datetime

import pytest

from tests.support.clock import FakeClock
from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract


@pytest.mark.parametrize(
    ("outcome", "changed", "previous", "failures", "minutes", "next_hour", "next_minute"),
    [
        ("FAILED", False, None, 0, 10, 12, 10),
        ("FAILED", False, 320, 20, 360, 18, 0),
        ("PARTIAL", True, 1440, 4, 10, 12, 10),
        ("UNVERIFIED", False, 1440, 4, 10, 12, 10),
        ("COMPLETE", True, 1440, 4, 30, 12, 30),
        ("COMPLETE", False, 30, 0, 60, 13, 0),
        ("COMPLETE", False, 360, 0, 720, 0, 0),
    ],
    ids=[
        "first-error",
        "error-cap",
        "partial",
        "unverified",
        "changed",
        "unchanged-double",
        "unchanged-day-rollover",
    ],
)
def test_refresh_outcomes_use_business_policy(
    outcome: str,
    changed: bool,
    previous: int | None,
    failures: int,
    minutes: int,
    next_hour: int,
    next_minute: int,
) -> None:
    refresh_due = require_callable(
        "fbcli.domain.refresh", "refresh_due", tc_id="TC-UNIT-06", business_task="B13"
    )
    clock = FakeClock(datetime(2026, 10, 24, 12, tzinfo=UTC))
    decision = refresh_due(outcome, changed, previous, failures, clock.now())
    assert decision.interval_minutes == minutes
    assert decision.next_at == datetime(
        2026, 10, 25 if minutes == 720 else 24, next_hour, next_minute, tzinfo=UTC
    )
    # No refresh jitter; repeat identical inputs on the same explicit clock.
    repeated = refresh_due(outcome, changed, previous, failures, clock.now())
    assert repeated == decision
    if outcome == "FAILED":
        assert decision.failures == failures + 1
    elif outcome == "COMPLETE":
        assert decision.failures == 0


def test_unchanged_refresh_caps_at_seven_days() -> None:
    refresh_due = require_callable(
        "fbcli.domain.refresh", "refresh_due", tc_id="TC-UNIT-06", business_task="B13"
    )
    decision = refresh_due("COMPLETE", False, 10080, 0, datetime(2026, 10, 24, 12, tzinfo=UTC))
    assert decision.interval_minutes == 10080
    assert decision.next_at == datetime(2026, 10, 31, 12, tzinfo=UTC)
    assert decision.failures == 0
