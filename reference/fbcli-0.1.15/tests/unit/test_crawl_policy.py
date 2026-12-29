"""Unit tests for crawl refresh policy and scheduling rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fbcli.domain.refresh import refresh_due


def test_refresh_due_failed_backoff() -> None:
    """Failure triggers 10 min backoff increasing up to 360 min."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    # First failure
    dec1 = refresh_due(
        outcome="FAILED", changed=False, previous_minutes=None, failure_count=0, now=now
    )
    assert dec1.failures == 1
    assert dec1.interval_minutes == 10
    assert dec1.next_at == now + timedelta(minutes=10)

    # Second failure doubles
    dec2 = refresh_due(
        outcome="FAILED", changed=False, previous_minutes=10, failure_count=1, now=now
    )
    assert dec2.failures == 2
    assert dec2.interval_minutes == 20
    assert dec2.next_at == now + timedelta(minutes=20)

    # High failure count caps at 360
    dec_high = refresh_due(
        outcome="FAILED", changed=False, previous_minutes=320, failure_count=10, now=now
    )
    assert dec_high.failures == 11
    assert dec_high.interval_minutes == 360
    assert dec_high.next_at == now + timedelta(minutes=360)

    # ERROR string also counts as failure
    dec_err = refresh_due(
        outcome="ERROR", changed=False, previous_minutes=20, failure_count=2, now=now
    )
    assert dec_err.failures == 3
    assert dec_err.interval_minutes == 40


def test_refresh_due_partial_or_unverified() -> None:
    """PARTIAL and UNVERIFIED outcomes retry after 10 minutes."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    dec_partial = refresh_due(
        outcome="PARTIAL", changed=False, previous_minutes=30, failure_count=0, now=now
    )
    assert dec_partial.interval_minutes == 10
    assert dec_partial.next_at == now + timedelta(minutes=10)

    dec_unverified = refresh_due(
        outcome="UNVERIFIED", changed=True, previous_minutes=60, failure_count=0, now=now
    )
    assert dec_unverified.interval_minutes == 10
    assert dec_unverified.next_at == now + timedelta(minutes=10)


def test_refresh_due_complete_with_changes() -> None:
    """COMPLETE with changes resets interval to 30 minutes and clears failures."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    dec = refresh_due(
        outcome="COMPLETE", changed=True, previous_minutes=240, failure_count=3, now=now
    )
    assert dec.failures == 0
    assert dec.interval_minutes == 30
    assert dec.next_at == now + timedelta(minutes=30)


def test_refresh_due_complete_unchanged_doubles_to_max() -> None:
    """COMPLETE unchanged doubles interval from 30 up to 10080 minutes (7 days)."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)

    # Initial unchanged when previous is None or 30 -> doubles to 60
    dec1 = refresh_due(
        outcome="COMPLETE", changed=False, previous_minutes=30, failure_count=0, now=now
    )
    assert dec1.failures == 0
    assert dec1.interval_minutes == 60
    assert dec1.next_at == now + timedelta(minutes=60)

    # 60 -> 120
    dec2 = refresh_due(
        outcome="COMPLETE", changed=False, previous_minutes=60, failure_count=0, now=now
    )
    assert dec2.interval_minutes == 120

    # Near max: 5040 -> 10080
    dec_near_max = refresh_due(
        outcome="COMPLETE", changed=False, previous_minutes=5040, failure_count=0, now=now
    )
    assert dec_near_max.interval_minutes == 10080

    # At max: caps at 10080
    dec_max = refresh_due(
        outcome="COMPLETE", changed=False, previous_minutes=10080, failure_count=0, now=now
    )
    assert dec_max.interval_minutes == 10080
    assert dec_max.next_at == now + timedelta(minutes=10080)

    # When previous_minutes is None, defaults to 30
    dec_none = refresh_due(
        outcome="COMPLETE", changed=False, previous_minutes=None, failure_count=0, now=now
    )
    assert dec_none.interval_minutes == 30


def test_refresh_due_max_failure_backoff_cap() -> None:
    """Failure backoff caps at 360 minutes even with high failure counts."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    dec = refresh_due(
        outcome="FAILED", changed=False, previous_minutes=360, failure_count=20, now=now
    )
    assert dec.interval_minutes == 360
    assert dec.failures == 21


def test_refresh_due_unknown_outcome_fallback() -> None:
    """Unknown outcome defaults to 10 minute retry interval."""
    now = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    dec = refresh_due(
        outcome="UNKNOWN_STATUS", changed=False, previous_minutes=30, failure_count=2, now=now
    )
    assert dec.interval_minutes == 10
    assert dec.failures == 2
