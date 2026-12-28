"""The probe log and its summary."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fbcrawler.probe import report
from fbcrawler.probe.report import (
    GroupResult,
    ProbeRun,
    RunRecorder,
    append_run,
    describe_error,
    is_good,
    summarize,
)
from fbcrawler.probe.runner import boot_id_at

GROUP = GroupResult(
    group="123",
    feed_outcome="COMPLETE",
    feed_stop_reason="EXHAUSTED",
    posts_seen=3,
    posts_with_content=3,
    posts_with_time=3,
    comment_outcomes=("COMPLETE",),
    comments_seen=2,
    seconds=1.5,
)
RUN = ProbeRun(
    started_at="2026-12-28T01:00:00+00:00",
    session_status="READY",
    windows_session_id=0,
    boot_id="2026-12-27T00:00Z",
    groups=(GROUP,),
)


def write(tmp_path: Path, *runs: ProbeRun) -> Path:
    path = tmp_path / "probe-runs.jsonl"
    for run in runs:
        append_run(path, run)
    return path


@pytest.mark.parametrize(
    ("run", "good"),
    [
        (RUN, True),
        (replace(RUN, groups=(replace(GROUP, feed_outcome="PARTIAL"),)), True),
        (replace(RUN, groups=(replace(GROUP, comment_outcomes=("FAILED", "PARTIAL")),)), True),
        (replace(RUN, session_status="LOGIN_REQUIRED"), False),
        (replace(RUN, groups=()), False),
        (replace(RUN, groups=(replace(GROUP, feed_outcome="UNVERIFIED"),)), False),
        (replace(RUN, groups=(replace(GROUP, posts_seen=0),)), False),
        (replace(RUN, groups=(replace(GROUP, comment_outcomes=()),)), False),
        (replace(RUN, groups=(GROUP, replace(GROUP, comment_outcomes=("UNVERIFIED",)))), False),
    ],
)
def test_good_run_rule(run: ProbeRun, good: bool) -> None:
    assert is_good(run) is good


def test_append_writes_one_utf8_line_per_run(tmp_path: Path) -> None:
    path = tmp_path / "new" / "folder" / "probe-runs.jsonl"
    append_run(path, replace(RUN, error="Lỗi giả"))
    append_run(path, RUN)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "Lỗi giả" in lines[0]
    assert json.loads(lines[1]) == json.loads(json.dumps(asdict(RUN)))


def test_append_after_a_torn_line_starts_a_new_one(tmp_path: Path) -> None:
    path = tmp_path / "probe-runs.jsonl"
    path.write_bytes(b'{"started_at": "\xe1')
    append_run(path, RUN)
    text = summarize(path)
    assert "Tổng số lượt: 1" in text
    assert "Bỏ qua 1 dòng hỏng" in text


def test_summary_of_a_missing_file(tmp_path: Path) -> None:
    assert "Chưa có lượt nào" in summarize(tmp_path / "probe-runs.jsonl")


def test_summary_skips_corrupt_lines(tmp_path: Path) -> None:
    path = write(tmp_path, RUN)
    with path.open("a", encoding="utf-8") as file:
        file.write('not json\n[1]\n{"started_at": 1}\n{"started_at": "2026-')
    text = summarize(path)
    assert "Tổng số lượt: 1" in text
    assert "Bỏ qua 4 dòng hỏng" in text


def test_summary_counts_background_runs(tmp_path: Path) -> None:
    failed = replace(RUN, groups=(replace(GROUP, feed_outcome="FAILED"),))
    text = summarize(
        write(
            tmp_path,
            replace(RUN, windows_session_id=2),
            replace(RUN, windows_session_id=None, boot_id=""),
            RUN,
            failed,
            replace(RUN, boot_id="2026-12-28T05:00Z"),
        )
    )
    assert "Tổng số lượt: 5" in text
    assert "Lượt tốt: 4" in text
    assert "Lượt không có màn hình: 3, trong đó tốt: 2 (66.7%)" in text
    assert "Số lần khởi động máy: 2" in text
    assert "Có lượt tốt không màn hình sau khi khởi động lại: có" in text
    assert "Trạng thái phiên ở lượt cuối: READY" in text


def test_summary_without_background_runs(tmp_path: Path) -> None:
    text = summarize(write(tmp_path, replace(RUN, windows_session_id=None)))
    assert "Lượt không có màn hình: 0, trong đó tốt: 0\n" in text
    assert "sau khi khởi động lại: chưa" in text


def test_boot_ids_a_minute_or_two_apart_are_one_boot(tmp_path: Path) -> None:
    # Rounding at a minute edge and clock corrections move the computed boot time.
    ids = ("2026-12-27T00:00Z", "2026-12-27T00:01Z", "2026-12-26T23:59Z", "2026-12-27T00:02Z")
    text = summarize(write(tmp_path, *(replace(RUN, boot_id=boot) for boot in ids)))
    assert "Số lần khởi động máy: 1" in text
    assert "sau khi khởi động lại: chưa" in text


def test_runs_of_one_boot_give_one_boot(tmp_path: Path) -> None:
    booted = datetime(2026, 12, 27, 0, 0, 30, tzinfo=UTC)
    ids = []
    for hours, drift_ms in ((2, -900), (4, 900)):
        uptime = timedelta(hours=hours)
        now = booted + uptime + timedelta(milliseconds=drift_ms)
        ids.append(boot_id_at(now, uptime // timedelta(milliseconds=1)))
    # The rounding edge: less than two seconds apart, yet a different minute.
    assert ids == ["2026-12-27T00:00Z", "2026-12-27T00:01Z"]
    text = summarize(write(tmp_path, *(replace(RUN, boot_id=boot) for boot in ids)))
    assert "Số lần khởi động máy: 1" in text


def test_a_good_desktop_run_after_reboot_does_not_count(tmp_path: Path) -> None:
    later = replace(RUN, boot_id="2026-12-28T05:00Z", windows_session_id=1)
    assert "sau khi khởi động lại: chưa" in summarize(write(tmp_path, RUN, later))


def test_summary_lists_failure_reasons_and_the_last_runs(tmp_path: Path) -> None:
    dead = replace(RUN, session_status="LOGIN_REQUIRED", groups=())
    bad = replace(
        RUN,
        groups=(
            replace(
                GROUP,
                feed_outcome="FAILED",
                feed_stop_reason="TIMED_OUT",
                posts_seen=0,
                comment_outcomes=(),
            ),
        ),
    )
    broken = replace(RUN, session_status="BROWSER_FAILED", groups=(), error="Error: hỏng")
    runs = [replace(RUN, started_at=f"2026-12-01T00:{i:02}:00+00:00") for i in range(12)]
    text = summarize(write(tmp_path, *runs, dead, dead, bad, broken))
    assert "- 2 × LOGIN_REQUIRED" in text
    assert "- 1 × 123: feed FAILED (TIMED_OUT)" in text
    assert "- 1 × BROWSER_FAILED: Error: hỏng" in text
    assert local(datetime(2026, 12, 1, 0, 5, tzinfo=UTC)) not in text
    assert local(datetime(2026, 12, 1, 0, 6, tzinfo=UTC)) in text


def test_summary_shows_how_much_each_run_read(tmp_path: Path) -> None:
    empty_posts = replace(RUN, groups=(replace(GROUP, posts_with_content=0),))
    no_comments = replace(RUN, groups=(GROUP, replace(GROUP, comments_seen=0)))
    bad = replace(RUN, groups=(replace(GROUP, posts_seen=0, posts_with_content=0),))
    text = summarize(write(tmp_path, RUN, empty_posts, no_comments, bad))
    assert "123: 3 bài (3 có nội dung, 3 có thời gian), 2 bình luận" in text
    assert "Lượt tốt nhưng bằng chứng yếu (nhóm 0 bài có nội dung hoặc 0 bình luận): 2" in text


def test_summary_shows_why_comments_were_not_read(tmp_path: Path) -> None:
    group = replace(
        GROUP,
        comment_outcomes=("UNVERIFIED", "FAILED"),
        comment_stop_reasons=("UNVERIFIED_FILTER", "TIMED_OUT"),
    )
    text = summarize(write(tmp_path, replace(RUN, groups=(group,))))
    assert "123: không đọc được bình luận (UNVERIFIED_FILTER, TIMED_OUT)" in text


def test_a_line_without_comment_stop_reasons_still_parses(tmp_path: Path) -> None:
    data = asdict(RUN)
    del data["groups"][0]["comment_stop_reasons"]
    path = tmp_path / "probe-runs.jsonl"
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert "Lượt tốt: 1" in summarize(path)


def test_a_line_without_the_evidence_fields_still_parses(tmp_path: Path) -> None:
    data = asdict(RUN)
    evidence = (
        "unreadable_posts",
        "has_pinned_posts",
        "feed_mode_verified",
        "unreadable_comments",
        "foreign_comments",
        "truncated_posts",
        "truncated_comments",
    )
    for name in evidence:
        del data["groups"][0][name]
    path = tmp_path / "probe-runs.jsonl"
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    text = summarize(path)
    assert "Lượt tốt: 1" in text
    assert "Lượt có nhóm không xác nhận được thứ tự sắp xếp bài: 0" in text


@pytest.mark.parametrize(
    ("name", "value"),
    [("unreadable_posts", "nội dung"), ("feed_mode_verified", "x"), ("has_pinned_posts", None)],
)
def test_evidence_of_another_type_is_a_damaged_line(
    tmp_path: Path, name: str, value: object
) -> None:
    data = asdict(RUN)
    data["groups"][0][name] = value
    path = tmp_path / "probe-runs.jsonl"
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert "Bỏ qua 1 dòng hỏng" in summarize(path)


def test_summary_shows_what_could_not_be_read(tmp_path: Path) -> None:
    lossy = replace(
        GROUP,
        unreadable_posts=4,
        truncated_posts=3,
        unreadable_comments=6,
        truncated_comments=5,
    )
    text = summarize(write(tmp_path, RUN, replace(RUN, groups=(lossy,))))
    plain, full = text.splitlines()[-2:]
    assert plain.endswith("2 bình luận")
    assert full.endswith(
        "2 bình luận, 4 bài không đọc được, 3 bài bị cắt chữ, "
        "6 bình luận không đọc được, 5 bình luận bị cắt chữ"
    )


def test_summary_counts_runs_with_an_unverified_sort(tmp_path: Path) -> None:
    unverified = replace(GROUP, feed_outcome="UNVERIFIED", feed_mode_verified=False)
    runs = [
        RUN,
        replace(RUN, groups=(replace(GROUP, feed_mode_verified=True),)),
        replace(RUN, groups=(unverified, unverified)),
    ]
    text = summarize(write(tmp_path, *runs))
    assert "Lượt có nhóm không xác nhận được thứ tự sắp xếp bài: 1" in text


def test_a_log_that_cannot_be_opened_goes_to_a_second_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "probe-runs.jsonl"
    append_run(path, RUN)
    real_open = Path.open
    attempts: list[Path] = []

    def locked(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == path:
            attempts.append(self)
            raise PermissionError("locked")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked)
    monkeypatch.setattr(report.time, "sleep", lambda _: None)
    later = replace(RUN, started_at="2026-12-28T03:00:00+00:00", session_status="BUSY")
    assert append_run(path, later) == tmp_path / "probe-runs-2.jsonl"
    assert len(attempts) > 1
    monkeypatch.undo()
    text = summarize(path)
    assert "Tổng số lượt: 2" in text
    assert "Trạng thái phiên ở lượt cuối: BUSY" in text


def test_the_recorder_writes_exactly_one_line(tmp_path: Path) -> None:
    path = tmp_path / "probe-runs.jsonl"
    hung = replace(RUN, session_status="HUNG", groups=())
    recorder = RunRecorder(path, hung)
    recorder.add_group(GROUP)
    assert recorder.hang() == replace(hung, groups=(GROUP,))
    recorder.write(RUN)
    assert recorder.hang().session_status == "HUNG"
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1

    other = RunRecorder(tmp_path / "other.jsonl", hung)
    other.write(RUN)
    assert other.hang() == RUN
    assert len(other.path.read_text(encoding="utf-8").splitlines()) == 1


def test_browser_launch_errors_keep_the_telling_lines() -> None:
    message = (
        "BrowserType.launch_persistent_context: Target page, context or browser has been closed\n"
        "Browser logs:\n\nCall log:\n"
        "  - <launching> /home/tennguoi/chrome --user-data-dir=/x\n"
        "  - <launched> pid=12\n"
        "  - [pid=12][err] cannot open C:\\Users\\Tên Người\\p: access denied\n"
        "  - [pid=12][err] second\n"
        "  - [pid=12] <process did exit: exitCode=21, signal=null>\n"
    )
    text = describe_error(RuntimeError(message))
    assert "access denied" in text
    assert "exitCode=21" in text
    for gone in ("Tên Người", "tennguoi", "<launching>", "second"):
        assert gone not in text
    long = describe_error(RuntimeError("x y\n[err] " + "dài " * 500))
    assert len(long) <= 450


@pytest.mark.parametrize(
    ("message", "kept", "gone"),
    [
        (
            "Executable doesn't exist at C:\\Users\\Nguyễn Văn A\\AppData\\chrome.exe",
            "Executable doesn't exist",
            "Nguyễn",
        ),
        ("cannot read /home/tennguoi/x now", "cannot read", "tennguoi"),
        ("request failed: c_user=123; xs=BIMAT", "request failed", "BIMAT"),
        ("connect postgresql://u:BIMAT@host/db failed", "connect", "BIMAT"),
        ("first line\nsecond BIMAT line", "first line", "BIMAT"),
    ],
)
def test_error_text_is_redacted(message: str, kept: str, gone: str) -> None:
    text = describe_error(RuntimeError(message))
    assert text.startswith("RuntimeError: ")
    assert kept in text
    assert gone not in text


def test_error_text_stays_short_and_names_the_kind() -> None:
    assert describe_error(TimeoutError()) == "TimeoutError"
    assert len(describe_error(RuntimeError("dài " * 500))) <= 250


def moment(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 28, hour, minute, tzinfo=UTC)


def at(hour: int, **changes: Any) -> ProbeRun:
    return replace(RUN, started_at=moment(hour).isoformat(), **changes)


def local(value: datetime) -> str:
    return value.astimezone().isoformat(sep=" ", timespec="seconds")


def test_summary_of_a_window_counts_only_its_runs(tmp_path: Path) -> None:
    dead = at(2, session_status="LOGIN_REQUIRED", groups=())
    path = write(tmp_path, at(0), at(1), dead, at(3), at(4, session_status="BUSY", groups=()))
    text = summarize(path, since=moment(1), until=moment(4))
    header = text.splitlines()[0]
    assert header.startswith("Chỉ tính các lượt từ ")
    assert f"{moment(1).astimezone():%Y-%m-%d %H:%M}" in header
    assert f"đến trước {moment(4).astimezone():%Y-%m-%d %H:%M}" in header
    assert "giờ của máy này, UTC" in header
    assert header.endswith("Không tính 2 lượt ngoài khoảng này.")
    assert "Tổng số lượt: 3" in text
    assert "Lượt không có màn hình: 3, trong đó tốt: 2 (66.7%)" in text
    assert "Trạng thái phiên ở lượt cuối: READY" in text
    assert "BUSY" not in text
    for hour in (1, 2, 3):  # the start is in the window, the end is not
        assert local(moment(hour)) in text
    assert local(moment(0)) not in text and local(moment(4)) not in text


def test_summary_of_a_window_lists_all_of_its_runs(tmp_path: Path) -> None:
    path = write(tmp_path, *(at(hour) for hour in range(14)))
    text = summarize(path, since=moment(1))
    assert "13 lượt trong khoảng (giờ của máy này):" in text
    assert all(local(moment(hour)) in text for hour in range(1, 14))
    assert "Không tính 1 lượt" in text
    assert "10 lượt gần nhất (giờ của máy này):" in summarize(path)


def test_a_window_after_the_reboot_still_sees_the_reboot(tmp_path: Path) -> None:
    path = write(tmp_path, at(0), at(5, boot_id="2026-12-28T04:00Z"))
    text = summarize(path, since=moment(4))
    assert "Tổng số lượt: 1" in text
    assert "sau khi khởi động lại: có" in text
    assert "sau khi khởi động lại: chưa" in summarize(path, until=moment(4))


def test_summary_of_an_empty_window(tmp_path: Path) -> None:
    text = summarize(write(tmp_path, at(0)), since=moment(1), until=moment(2))
    assert "Không có lượt nào trong khoảng này." in text
    assert "Không tính 1 lượt" in text


def test_a_start_time_that_is_no_time_is_a_damaged_line(tmp_path: Path) -> None:
    path = write(
        tmp_path, RUN, replace(RUN, started_at="x"), replace(RUN, started_at="2026-12-28T01:00")
    )
    text = summarize(path, since=moment(0))
    assert "Tổng số lượt: 1" in text
    assert "Bỏ qua 2 dòng hỏng" in text


def test_a_failed_fsync_does_not_write_the_run_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fsync(_: int) -> None:
        raise OSError("disk")

    monkeypatch.setattr(report.os, "fsync", fsync)
    path = tmp_path / "probe-runs.jsonl"
    recorder = RunRecorder(path, replace(RUN, session_status="HUNG"))
    assert recorder.write(RUN) == RUN
    assert recorder.hang() == RUN
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_giving_up_does_not_wait_forever_for_a_stuck_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck, release = threading.Event(), threading.Event()

    def append(path: Path, run: ProbeRun) -> Path:
        stuck.set()
        release.wait(30)
        return path

    monkeypatch.setattr(report, "append_run", append)
    monkeypatch.setattr(report, "_LOCK_WAIT_SECONDS", 0.1)
    recorder = RunRecorder(tmp_path / "probe-runs.jsonl", RUN)
    writer = threading.Thread(target=recorder.write, args=[RUN])
    writer.start()
    try:
        assert stuck.wait(10)
        started = time.monotonic()
        assert recorder.hang() is None
        assert time.monotonic() - started < 10
    finally:
        release.set()
        writer.join()


@pytest.mark.parametrize(
    ("outcome", "reason", "counted"),
    [
        ("UNVERIFIED", "EXHAUSTED", 1),
        ("FAILED", "ZERO_POSTS_EXTRACTED", 1),
        ("FAILED", "LOGIN_REQUIRED", 0),
        ("FAILED", "CHALLENGED", 0),
        ("FAILED", "NAVIGATION_FAILED", 0),
        ("FAILED", "PAGE_STATE_UNREADABLE", 0),
    ],
)
def test_feeds_that_never_got_to_sorting_are_not_unsorted(
    tmp_path: Path, outcome: str, reason: str, counted: int
) -> None:
    group = replace(GROUP, feed_outcome=outcome, feed_stop_reason=reason, feed_mode_verified=False)
    text = summarize(write(tmp_path, replace(RUN, groups=(group,))))
    assert f"không xác nhận được thứ tự sắp xếp bài: {counted}" in text
