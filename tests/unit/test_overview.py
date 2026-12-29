"""The attention list: what needs the person, in a fixed order, and silent when it does not."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fbcrawler.core.adapters.database.runs import RunView, StepView
from fbcrawler.core.adapters.database.targets import Target
from fbcrawler.core.application.overview import LOW_DISK_BYTES, Attention, attention
from fbcrawler.core.application.sessions import SessionView
from fbcrawler.core.domain.results import RunResult

NOW = datetime(2026, 12, 29, tzinfo=UTC)
ENOUGH = LOW_DISK_BYTES


def session(status: str = "READY", *, paused: bool = False, name: str = "s1") -> SessionView:
    return SessionView(uuid4(), name, "100", status, NOW, 0, paused)


def target(session_id: UUID | None, *, enabled: bool = True, name: str = "Nhóm A") -> Target:
    return Target(
        uuid4(), uuid4(), "1", name, "https://x", session_id, enabled, None, None, None, 0
    )


def run(target_id: UUID, result: RunResult, reason: str = "", kind: str = "DISCOVER") -> RunView:
    step = StepView(kind, result, reason, {})
    return RunView(uuid4(), target_id, "Nhóm A", "s1", NOW, NOW, (step,))


def codes(items: list[Attention]) -> list[str]:
    return [i.code for i in items]


def check(**given: object) -> list[Attention]:
    base: dict[str, object] = {
        "browser_path": "/b",
        "halted_reason": None,
        "halted_by_browser": True,
        "skipped": frozenset(),
        "sessions": [],
        "targets": [],
        "latest": {},
        "free_bytes": ENOUGH,
    }
    return attention(**{**base, **given})  # type: ignore[arg-type]


def test_nothing_wrong_is_an_empty_list() -> None:
    s = session()
    assert check(sessions=[s], targets=[target(s.id)]) == []


def test_browser_not_set_has_no_target() -> None:
    items = check(browser_path=None)
    assert codes(items) == ["BROWSER_NOT_SET"]
    assert check(browser_path="/b") == []


def test_browser_failed_from_halt_or_latest_run_is_one_item() -> None:
    s = session()
    t1, t2 = target(s.id), target(s.id, name="B")
    latest = {t1.id: run(t1.id, RunResult.FAILED, "BROWSER_FAILED")}
    assert codes(check(halted_reason="x", sessions=[s], targets=[t1, t2])) == ["BROWSER_FAILED"]
    assert codes(check(sessions=[s], targets=[t1], latest=latest)) == ["BROWSER_FAILED"]
    both = {**latest, t2.id: run(t2.id, RunResult.FAILED, "BROWSER_FAILED")}
    assert codes(check(halted_reason="x", sessions=[s], targets=[t1, t2], latest=both)) == [
        "BROWSER_FAILED"
    ]


def test_browser_failed_run_of_disabled_or_removed_group_is_silent() -> None:
    s = session()
    off = target(s.id, enabled=False)
    gone = uuid4()
    latest = {
        off.id: run(off.id, RunResult.FAILED, "BROWSER_FAILED"),
        gone: run(gone, RunResult.FAILED, "BROWSER_FAILED"),
    }
    assert check(sessions=[s], targets=[off], latest=latest) == []


def test_session_login_and_challenged_count_enabled_groups() -> None:
    a, b = session("LOGIN_REQUIRED", name="a"), session("CHALLENGED", name="b")
    targets = [target(a.id), target(a.id, name="2"), target(a.id, enabled=False, name="3")]
    items = check(sessions=[a, b], targets=targets)
    assert codes(items) == ["SESSION_LOGIN", "SESSION_CHALLENGED"]
    assert items[0].subject == "a"
    assert "2 nhóm" in items[0].detail
    assert items[0].target_id is None


def test_paused_or_ready_or_unchecked_sessions_are_silent() -> None:
    paused = session("LOGIN_REQUIRED", paused=True)
    assert check(sessions=[paused, session("READY"), session("UNCHECKED")]) == []


def test_group_without_a_session_that_exists() -> None:
    s = session()
    none, dangling = target(None, name="N"), target(uuid4(), name="D")
    off = target(None, enabled=False, name="O")
    items = check(sessions=[s], targets=[none, dangling, off])
    assert codes(items) == ["GROUP_NO_SESSION", "GROUP_NO_SESSION"]
    assert [i.subject for i in items] == ["N", "D"]
    assert [i.target_id for i in items] == [none.id, dangling.id]


def test_run_failed_carries_the_run_id_and_skips_known_reasons() -> None:
    s = session()
    t = target(s.id)
    failed = run(t.id, RunResult.FAILED, "UNEXPECTED_ERROR")
    items = check(sessions=[s], targets=[t], latest={t.id: failed})
    assert codes(items) == ["RUN_FAILED"]
    assert items[0].target_id == failed.id
    for reason in ("LOGIN_REQUIRED", "CHALLENGED", "SESSION_MISSING", "BROWSER_FAILED"):
        latest = {t.id: run(t.id, RunResult.FAILED, reason)}
        assert "RUN_FAILED" not in codes(check(sessions=[s], targets=[t], latest=latest))


def test_run_failed_needs_a_failed_feed_step_of_an_enabled_group() -> None:
    s = session()
    t, off = target(s.id), target(s.id, enabled=False)
    comments_only = run(t.id, RunResult.FAILED, "UNEXPECTED_ERROR", kind="COMMENTS")
    partial = run(t.id, RunResult.PARTIAL, "SCROLL_BUDGET")
    disabled = run(off.id, RunResult.FAILED, "UNEXPECTED_ERROR")
    assert check(sessions=[s], targets=[t], latest={t.id: comments_only}) == []
    assert check(sessions=[s], targets=[t], latest={t.id: partial}) == []
    assert check(sessions=[s], targets=[off], latest={off.id: disabled}) == []


def test_a_good_latest_run_clears_the_item() -> None:
    s = session()
    t = target(s.id)
    bad = {t.id: run(t.id, RunResult.FAILED, "UNEXPECTED_ERROR")}
    good = {t.id: run(t.id, RunResult.COMPLETE, "EXHAUSTED")}
    assert codes(check(sessions=[s], targets=[t], latest=bad)) == ["RUN_FAILED"]
    assert check(sessions=[s], targets=[t], latest=good) == []


def test_disk_low_below_the_limit_only() -> None:
    assert codes(check(free_bytes=LOW_DISK_BYTES - 1)) == ["DISK_LOW"]
    assert check(free_bytes=LOW_DISK_BYTES) == []


def test_order_is_fixed() -> None:
    a, b = session("LOGIN_REQUIRED"), session("CHALLENGED")
    t = target(None)
    failed = target(a.id, name="F")
    items = check(
        browser_path=None,
        halted_reason="x",
        sessions=[b, a],
        targets=[t, failed],
        latest={failed.id: run(failed.id, RunResult.FAILED, "UNEXPECTED_ERROR")},
        free_bytes=0,
    )
    assert codes(items) == [
        "BROWSER_NOT_SET",
        "BROWSER_FAILED",
        "SESSION_LOGIN",
        "SESSION_CHALLENGED",
        "GROUP_NO_SESSION",
        "RUN_FAILED",
        "DISK_LOW",
    ]


def test_a_group_skipped_for_its_limits_is_named_and_the_browser_is_not_blamed() -> None:
    s = session()
    t, off = target(s.id), target(s.id, enabled=False)
    items = check(sessions=[s], targets=[t, off], skipped=frozenset({t.id, off.id}))
    assert codes(items) == ["GROUP_SKIPPED"]
    assert (items[0].subject, items[0].target_id) == (t.name, t.id)


def test_a_halt_that_is_not_the_browser_is_told_with_its_reason() -> None:
    items = check(halted_reason="File cấu hình hỏng", halted_by_browser=False)
    assert codes(items) == ["QUEUE_HALTED"]
    assert "File cấu hình hỏng" in items[0].detail
