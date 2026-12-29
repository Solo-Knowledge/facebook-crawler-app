"""How a step is named: the result rules and the texts of the stop reasons."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fbcrawler.core.domain.crawl import ScanOutcome
from fbcrawler.core.domain.observations import Observation
from fbcrawler.core.domain.page_state import PageState
from fbcrawler.core.domain.results import (
    RunResult,
    comments_result,
    feed_result,
    reason_text,
    sets_mark,
)

FACEBOOK = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "fbcrawler"
    / "core"
    / "adapters"
    / "browser"
    / "facebook"
)
# Words in those files that are outcomes, confidence levels or unicodedata forms, not reasons.
NOT_REASONS = {"COMPLETE", "PARTIAL", "FAILED", "UNVERIFIED", "HIGH", "UNKNOWN", "FALLBACK", "NFC"}


def outcome(stop: str, *, verified: bool, failed: bool = False) -> ScanOutcome:
    observation = Observation(
        content_outcome="FAILED" if failed else "COMPLETE",
        stop_reason=stop,
        evidence={"feed_mode_verified": verified},
    )
    return ScanOutcome(observation=observation, posts_seen=3, stop_reason=stop)


@pytest.mark.parametrize(
    ("verified", "stop", "has_mark", "expected"),
    [
        (True, "POST_BUDGET", False, "FIRST"),
        (True, "SCROLL_BUDGET", False, "FIRST"),
        (True, "EXHAUSTED", False, "FIRST"),
        (False, "EXHAUSTED", False, "PARTIAL"),
        (True, "FEED_STILL_LOADING", False, "PARTIAL"),
        (True, "POSTS_NOT_RENDERED", False, "PARTIAL"),
        (True, "TIME_LOWER_BOUND", True, "COMPLETE"),
        (True, "EXHAUSTED", True, "COMPLETE"),
        (True, "POST_BUDGET", True, "PARTIAL"),
        (False, "TIME_LOWER_BOUND", True, "PARTIAL"),
    ],
)
def test_feed_result(*, verified: bool, stop: str, has_mark: bool, expected: str) -> None:
    result = feed_result(outcome(stop, verified=verified), has_mark=has_mark)
    assert result is RunResult[expected]


@pytest.mark.parametrize("stop", ["ZERO_POSTS_EXTRACTED", "LOGIN_REQUIRED", "NAVIGATION_FAILED"])
@pytest.mark.parametrize("has_mark", [True, False])
def test_failed_scan_is_failed_with_or_without_a_mark(stop: str, *, has_mark: bool) -> None:
    scan = outcome(stop, verified=True, failed=True)
    assert feed_result(scan, has_mark=has_mark) is RunResult.FAILED


def test_comments_result() -> None:
    assert comments_result([]) is None
    assert comments_result(["COMPLETE", "COMPLETE"]) is RunResult.COMPLETE
    assert comments_result(["COMPLETE", "UNVERIFIED"]) is RunResult.PARTIAL
    assert comments_result(["COMPLETE", "FAILED"]) is RunResult.PARTIAL
    assert comments_result(["FAILED", "FAILED"]) is RunResult.FAILED


def test_only_first_and_complete_set_the_mark() -> None:
    assert {r for r in RunResult if sets_mark(r)} == {RunResult.FIRST, RunResult.COMPLETE}


def test_labels() -> None:
    assert [r.label for r in RunResult] == [
        "Lần đầu",
        "Đầy đủ",
        "Một phần",
        "Lỗi",
        "Đã dừng",
        "Bị ngắt",
    ]


def browser_codes() -> set[str]:
    codes = {state.value for state in PageState}
    for path in FACEBOOK.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value.isupper()
                and node.value.replace("_", "").isalpha()
            ):
                codes.add(node.value)
    return codes - NOT_REASONS


def test_every_stop_reason_in_the_browser_code_has_a_text() -> None:
    codes = browser_codes()
    assert {"POST_BUDGET", "LOGIN_REQUIRED", "COMMENTS_LOAD_FAILED"} <= codes
    assert not [code for code in sorted(codes) if reason_text(code).startswith("Lý do chưa rõ")]


@pytest.mark.parametrize(
    "code",
    [
        "STEP_TIMEOUT",
        "STOPPED_BY_USER",
        "APP_CLOSED",
        "BROWSER_FAILED",
        "SESSION_BUSY",
        "SESSION_MISSING",
        "UNREACHABLE",
        "UNEXPECTED_ERROR",
    ],
)
def test_codes_made_by_the_app_have_a_text(code: str) -> None:
    assert not reason_text(code).startswith("Lý do chưa rõ")


def test_unknown_code_is_shown() -> None:
    assert reason_text("ABC") == "Lý do chưa rõ (ABC)"
