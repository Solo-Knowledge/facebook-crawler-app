### Task 4: Nhóm, lượt chạy và quy tắc kết quả

**Files:**
- Create: `core/domain/results.py`, `core/adapters/database/targets.py`, `core/adapters/database/runs.py`
- Modify: `core/domain/groups.py`, `probe/runner.py` (dùng hàm phân tích URL chung, giữ `InputError`)
- Test: `tests/unit/test_results.py`, `tests/unit/test_group_url.py`, `tests/database/test_targets.py`, `tests/database/test_runs.py`

**Interfaces:**
- Produces:
  - `parse_group_url(text: str) -> GroupInfo` trong `domain/groups.py`, raise `ValueError`; ID viết thường, URL chuẩn `https://www.facebook.com/groups/<id>/`.
  - `class RunResult(str, Enum)`: `FIRST`, `COMPLETE`, `PARTIAL`, `FAILED`, `STOPPED`, `INTERRUPTED`; thuộc tính `label` (Lần đầu, Đầy đủ, Một phần, Lỗi, Đã dừng, Bị ngắt).
  - `feed_result(outcome: ScanOutcome, *, has_mark: bool) -> RunResult`; `comments_result(outcomes: Sequence[str]) -> RunResult | None`; `sets_mark(result: RunResult) -> bool`; `reason_text(code: str) -> str`.
  - `TargetRepository(factory)`: `add(groups: Sequence[GroupInfo], session_id: UUID)`, `list() -> list[Target]`, `get(target_id) -> Target | None`, `assign(target_ids, session_id: UUID | None)`, `unassign_session(session_id)`, `remove(target_ids)`, `set_mark(target_id, mark: datetime)`, `rename_known(groups)`; tất cả async. `Target(id, group_id, external_id, name, url, session_id, mark, post_count)`.
  - `RunRepository(factory)`: `start(target_id, session_id, limits: dict[str, object]) -> UUID`, `start_step(run_id, kind: str) -> UUID` (`DISCOVER`, `COMMENTS`), `finish_step(attempt_id, result: RunResult, reason: str, counts: dict[str, int])`, `finish(run_id)`, `interrupt_unfinished() -> int`, `list(limit: int = 100) -> list[RunView]`, `get(run_id) -> RunView | None`; tất cả async.
  - `RunView(id, target_id, group_name, session_name, started_at, finished_at, steps: tuple[StepView, ...])`, `StepView(kind, result: RunResult | None, reason, counts)`. `counts` dùng các khóa `new`, `changed`, `unchanged`, `comments`, `comment_posts`, `comment_posts_at_limit`, `unreadable`, `truncated`.

- [ ] **Step 1: Viết test quy tắc kết quả**

```python
@pytest.mark.parametrize(("verified", "stop", "has_mark", "expected"), [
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
])
def test_feed_result(...): ...

def test_failed_scan_is_failed_with_or_without_a_mark(): ...   # ZERO_POSTS_EXTRACTED, LOGIN_REQUIRED

def test_comments_result():
    assert comments_result([]) is None
    assert comments_result(["COMPLETE", "COMPLETE"]) is RunResult.COMPLETE
    assert comments_result(["COMPLETE", "UNVERIFIED"]) is RunResult.PARTIAL
    assert comments_result(["FAILED", "FAILED"]) is RunResult.FAILED

def test_only_first_and_complete_set_the_mark(): ...

def test_every_stop_reason_in_the_browser_code_has_a_text():
    # collect the codes with ast from core/adapters/browser/facebook/*.py and PageState
    assert not [code for code in codes if reason_text(code).startswith("Lý do chưa rõ")]

def test_unknown_code_is_shown(): assert reason_text("ABC") == "Lý do chưa rõ (ABC)"
```

- [ ] **Step 2: Viết test URL và database**

```python
@pytest.mark.parametrize("text", [
    "https://www.facebook.com/groups/YeuCayCanh/", "m.facebook.com/groups/yeucaycanh",
    "https://facebook.com/groups/yeucaycanh/posts/12/?ref=share", " https://web.facebook.com/groups/yeucaycanh ",
])
def test_same_group_from_any_url(text): assert parse_group_url(text).external_id == "yeucaycanh"
```

  Từ chối `https://evil.com/groups/1`, `/groups/feed`, chuỗi trống. Database: thêm lại nhóm đã xóa nối với bài cũ, giữ `mark` và đổi sang session mới; thêm trùng không đổi tên đã biết thành ID; `post_count` đúng; `remove` không xóa bài; `unassign_session` cho `session_id is None`; `interrupt_unfinished` chuyển bước đang chạy thành `INTERRUPTED` và đặt `finished_at`, không đụng lượt đã xong; `list` xếp mới nhất trước.

- [ ] **Step 3:** `uv run --locked pytest tests/unit tests/database` → FAIL.
- [ ] **Step 4: Viết mã.** Session của nhóm lưu ở `crawl_targets.config["session_id"]`, mốc ở `crawl_targets.checkpoint["mark"]` (ISO, UTC). Kết quả bước lưu ở `crawl_attempts.runtime_status`, lý do ở `error_code`, số đếm ở `metrics`. Tên session chụp vào `crawl_runs.summary` để lịch sử vẫn đọc được sau khi xóa session. Các mã do app tự sinh cũng cần câu chữ: `STEP_TIMEOUT`, `STOPPED_BY_USER`, `APP_CLOSED`, `BROWSER_FAILED`, `SESSION_BUSY`, `SESSION_MISSING`, `UNREACHABLE`, `UNEXPECTED_ERROR`.
- [ ] **Step 5:** Chạy lại, thêm `tests/unit/test_probe_cli.py tests/browser/test_probe_runner.py` → PASS. Commit `feat: nhóm, lượt chạy và quy tắc kết quả`.

