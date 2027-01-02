"""How one step of a run is named, and the words for why it stopped."""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum

from fbcrawler.core.domain.crawl import ScanOutcome


class RunResult(str, Enum):
    """What a step achieved. Only FIRST and COMPLETE move the mark."""

    FIRST = "FIRST"
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    STOPPED = "STOPPED"
    INTERRUPTED = "INTERRUPTED"

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    RunResult.FIRST: "Lần đầu",
    RunResult.COMPLETE: "Đầy đủ",
    RunResult.PARTIAL: "Một phần",
    RunResult.FAILED: "Lỗi",
    RunResult.STOPPED: "Đã dừng",
    RunResult.INTERRUPTED: "Bị ngắt",
}

# Where a first read (no mark yet) may end and still count as the first mark.
_FIRST_STOPS = frozenset({"POST_BUDGET", "SCROLL_BUDGET", "EXHAUSTED"})
# Where a read that has a mark proves it went back to the mark.
_COMPLETE_STOPS = frozenset({"TIME_LOWER_BOUND", "EXHAUSTED"})


def feed_result(outcome: ScanOutcome, *, has_mark: bool) -> RunResult:
    """Name a feed scan. A result that is not backed by evidence is PARTIAL."""
    if outcome.observation.content_outcome == "FAILED":
        return RunResult.FAILED
    if outcome.observation.evidence.get("feed_mode_verified") is not True:
        return RunResult.PARTIAL
    if has_mark:
        return RunResult.COMPLETE if outcome.stop_reason in _COMPLETE_STOPS else RunResult.PARTIAL
    return RunResult.FIRST if outcome.stop_reason in _FIRST_STOPS else RunResult.PARTIAL


def comments_result(outcomes: Sequence[str]) -> RunResult | None:
    """Name the comment step from the outcome of each post; None when no post was read."""
    if not outcomes:
        return None
    if all(item == "COMPLETE" for item in outcomes):
        return RunResult.COMPLETE
    if all(item == "FAILED" for item in outcomes):
        return RunResult.FAILED
    return RunResult.PARTIAL


def sets_mark(result: RunResult) -> bool:
    return result in (RunResult.FIRST, RunResult.COMPLETE)


_UNKNOWN = "Lý do chưa rõ"

_REASONS = {
    # Ends of a read
    "EXHAUSTED": "Đã đọc hết những gì nhóm hiển thị",
    "POST_BUDGET": "Đã đủ số bài tối đa",
    "SCROLL_BUDGET": "Đã cuộn đủ số lần tối đa",
    "TIME_LOWER_BOUND": "Đã đọc tới mốc thời gian",
    "COMMENT_BUDGET": "Đã đủ số bình luận tối đa",
    "EXPAND_BUDGET": "Đã mở rộng bình luận đủ số lần tối đa",
    "EXPANSION_EMPTY": "Không còn bình luận nào để mở thêm",
    # Not enough evidence
    "FEED_STILL_LOADING": "Trang vẫn đang tải thêm bài",
    "FEED_LOAD_FAILED": "Trang không tải được thêm bài",
    "POSTS_NOT_RENDERED": "Bài chưa hiển thị đủ để đọc",
    "COMMENTS_STILL_LOADING": "Bình luận vẫn đang tải thêm",
    "COMMENTS_LOAD_FAILED": "Bình luận không tải được",
    "UNVERIFIED_FILTER": "Không xác nhận được bộ lọc bình luận",
    "UNREADABLE_COMMENTS": "Có bình luận không đọc được",
    "FOREIGN_COMMENTS": "Có bình luận của bài khác lẫn vào",
    "NO_COMMENTS_READ": "Không đọc được bình luận nào",
    "POST_UNVERIFIED": "Không xác nhận được bài viết",
    "POST_NOT_FOUND": "Không tìm thấy bài viết",
    # Failures
    "ZERO_POSTS_EXTRACTED": "Không đọc được bài nào từ trang",
    "NAVIGATION_FAILED": "Không mở được trang",
    "PAGE_STATE_UNREADABLE": "Không nhận ra trang đang hiển thị",
    "PAGE_UNREADABLE": "Không đọc được trang",
    "NO_GROUPS_FOUND": "Không tìm thấy nhóm nào",
    "LOGIN_REQUIRED": "Phiên đăng nhập đã hết hạn",
    "CHALLENGED": "Facebook yêu cầu xác minh tài khoản",
    "GROUP_UNAVAILABLE": "Không truy cập được nhóm",
    "OK": "Trang bình thường",
    # Made by the app
    "STEP_TIMEOUT": "Bước chạy quá thời gian cho phép",
    "STOPPED_BY_USER": "Người dùng đã dừng",
    "APP_CLOSED": "Ứng dụng bị đóng khi đang chạy",
    "WORKER_LOST": "Tiến trình chạy ngầm bị ngắt giữa chừng",
    "BROWSER_FAILED": "Không mở được trình duyệt",
    "SESSION_BUSY": "Phiên đang được dùng ở nơi khác",
    "SESSION_MISSING": "Nhóm chưa có phiên hoặc phiên đã bị xóa",
    "UNREACHABLE": "Không truy cập được nhóm bằng phiên này",
    "UNEXPECTED_ERROR": "Lỗi không mong đợi",
}


def reason_text(code: str) -> str:
    """Words for a stop or failure code; a code with no words is shown as it is."""
    return _REASONS.get(code) or f"{_UNKNOWN} ({code})"
