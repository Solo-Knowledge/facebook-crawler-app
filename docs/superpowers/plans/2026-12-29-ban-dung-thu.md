# Bản dùng thử có giao diện Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Một app chạy trên máy, cho người dùng đăng nhập Facebook, thêm nhóm, bấm chạy, xem bài đã lưu để đối chiếu, và xem trước giao diện của mọi chức năng còn lại.

**Architecture:** `core/application` điều phối session, lượt crawl và hàng chờ; `core/adapters/database` lưu vào SQLite qua SQLAlchemy theo bảng của CLI; `api` là FastAPI tại `127.0.0.1` và phục vụ giao diện React đã build. `GroupCrawler` không biết gì về API hay hàng chờ, để worker sau này gọi lại nguyên vẹn.

**Tech Stack:** Python 3.12, uv, Playwright, SQLAlchemy 2, FastAPI, uvicorn, psutil, portalocker; React 19, TypeScript 5.9, Vite 8, TanStack Query 5, openapi-typescript 7; pytest, ruff, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-29-ban-dung-thu-design.md` ("thiết kế"), dựa trên `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md` ("thiết kế chính").

**Nguồn chuyển code:** `reference/fbcli-0.1.15/src/fbcli/`, gọi tắt là `CLI/`.

## Global Constraints

- `reference/` chỉ để đọc: không import, không chạy, không sửa. App không gọi `fbcli`.
- Repo công khai: không commit cookie, `.env`, thông tin kết nối hay nội dung thu thập. Dữ liệu test là bịa.
- Log và thông báo lỗi không chứa cookie, mật khẩu, tên người, nội dung bài hay bình luận. Lỗi lạ chỉ ghi tên loại lỗi.
- `fbcrawler.core.domain` chỉ import thư viện chuẩn và chính nó. `fbcrawler.core` không import `fbcrawler.api`.
- App mở trình duyệt theo đường dẫn người dùng chọn, không tự đổi sang trình duyệt khác, không chặn theo phiên bản. `probe` vẫn dùng `channel="chromium"`.
- App không tự vượt checkpoint và không tự thử lại lượt lỗi.
- Server chỉ nghe tại `127.0.0.1`.
- Thời gian lưu UTC, hiển thị theo `Asia/Ho_Chi_Minh`.
- Chữ cho người dùng bằng tiếng Việt; code và comment bằng tiếng Anh. `mypy` strict, `ruff` dòng 99.
- Giới hạn mặc định: 50 bài, 50 lần cuộn, 100 bình luận mỗi bài, 20 bài đọc bình luận, 900 giây mỗi bước.
- Thư viện mới thêm bằng `uv add` và `npm install`, commit file khóa. TypeScript giữ ở `~5.9` vì `openapi-typescript` 7 yêu cầu bản 5.

## Review Focus

1. Dán cùng một nhóm dưới nhiều dạng URL (`m.facebook.com`, chữ hoa, có `/posts/…`): chỉ tạo một nhóm (Task 4).
2. Lần đọc bình luận thấy nội dung bài hơi khác so với feed: lần chạy sau không được báo bài "có thay đổi" (Task 3).
3. Đăng nhập nhầm sang tài khoản đã có: cập nhật session cũ, không mất nhóm đang gán (Task 5).
4. Trình duyệt treo khi đóng: lượt vẫn kết thúc và session dùng lại được (Task 1, 6).
5. Mở app lần hai, hoặc tải lại trang khi đang crawl: lượt đang chạy không bị ảnh hưởng (Task 8, 9).

**Hạn chế đã biết:** một nhóm thêm bằng tên trong URL (`/groups/yeucaycanh`) và bằng ID số được coi là hai nhóm, vì chưa có cách đọc ID số đáng tin. README phải nói điều này.

## File Structure

| File | Trách nhiệm |
|---|---|
| `src/fbcrawler/core/domain/results.py` | Quy tắc kết quả lượt chạy và câu chữ cho lý do dừng |
| `src/fbcrawler/core/domain/groups.py` | Thêm phân tích URL nhóm |
| `src/fbcrawler/core/config/settings.py` | Cấu hình trên máy |
| `src/fbcrawler/core/adapters/browser/installed.py` | Tìm trình duyệt trên máy, đọc phiên bản, mở thử |
| `src/fbcrawler/core/adapters/browser/process.py` | Tắt trình duyệt bị treo theo thư mục profile |
| `src/fbcrawler/core/adapters/database/{engine,models,content,targets,runs,accounts}.py` | SQLite, bảng, lưu bài, nhóm, lượt chạy, trạng thái session |
| `src/fbcrawler/core/adapters/session_store.py` | Thư mục và file mô tả của từng session |
| `src/fbcrawler/core/application/{sessions,crawl,queue}.py` | Đăng nhập và kiểm tra, crawl một nhóm, hàng chờ |
| `src/fbcrawler/api/{app,security,schemas,operations}.py`, `api/routes/*.py` | API |
| `src/fbcrawler/api/{cli,web_build}.py` | Lệnh `fbcrawler-app`, build giao diện khi cần |
| `web/src/api/`, `web/src/screens/`, `web/src/components/` | Giao diện |
| `web/src/pending/` | Danh sách phần chờ và dữ liệu mẫu |
| `tests/ui/` | Test giao diện bằng Playwright |

---

### Task 1: Mở trình duyệt theo đường dẫn

**Files:**
- Create: `core/adapters/browser/installed.py`, `core/adapters/browser/process.py` (dưới `src/fbcrawler/`, các task sau cũng vậy)
- Modify: `core/adapters/browser/runtime.py`, `pyproject.toml` (thêm `psutil`, kiểu `types-psutil`), `AGENTS.md`
- Test: `tests/browser/test_browser_path.py`, `tests/unit/test_installed.py`

**Interfaces:**
- Produces:
  - `BrowserRuntime(paths: Paths, browser_path: Callable[[], str | None] | None = None)`. Bỏ trống thì giữ `channel="chromium"` như hiện nay; có thì đọc lại đường dẫn ở mỗi lần `open` và dùng `executable_path`.
  - `class BrowserLaunchError(Exception)` trong `installed.py`, thuộc tính `path: str | None`, `browser_version: str | None`, `supported_version: str`, `reason: str`; `str()` là câu tiếng Việt.
  - `find_browsers() -> list[InstalledBrowser]` với `InstalledBrowser(name: str, path: str, version: str | None)`.
  - `browser_version(path: Path) -> str | None`, `supported_version() -> str`.
  - `async try_browser(path: str) -> None`: mở và chạy một phép tính trên trang trống, có cửa sổ rồi ẩn, trong thư mục tạm; lỗi thì raise `BrowserLaunchError`.
  - `kill_browsers(profile_dir: Path) -> int` trong `process.py`: tắt mọi tiến trình có `--user-data-dir` đúng bằng thư mục đó cùng tiến trình con, trả về số tiến trình.

- [ ] **Step 1: Viết test**

```python
async def test_opens_the_configured_browser_in_both_modes(tmp_path, chromium_path):
    for headed in (False, True):
        runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
        ref = await runtime.open(make_profile(), headed)
        assert launched_with()["executable_path"] == chromium_path
        assert "channel" not in launched_with()
        await runtime.close(ref)

@pytest.mark.parametrize("path", [None, "/khong/co/chrome"])
async def test_bad_path_is_a_browser_error_and_frees_the_profile(tmp_path, path):
    with pytest.raises(BrowserLaunchError) as caught:
        await runtime.open(profile)
    assert caught.value.path == path
    assert_lock_free(tmp_path, profile)

async def test_a_program_that_is_not_a_browser_is_a_browser_error(...)  # sys.executable
async def test_busy_profile_is_still_session_busy(...)                   # SessionBusyError, not BrowserLaunchError
async def test_kill_browsers_ends_only_that_profile(...)
    # two open profiles; kill the first; first process count 0, second still evaluates 1 + 1
async def test_closing_after_a_kill_frees_the_lock(...)
def test_message_names_path_versions_and_possible_cause():
    text = str(BrowserLaunchError("/x/chrome", "120.0.1.2", "161.0.8219.4", "Không khởi động được"))
    assert all(part in text for part in ("/x/chrome", "120.0.1.2", "161.0.8219.4", "có thể"))
```

`chromium_path` lấy từ `playwright.chromium.executable_path`; `launched_with()` bọc `BrowserType.launch_persistent_context` như `real_launch` trong `test_runtime.py`. Test có cửa sổ bỏ qua khi Linux không có `DISPLAY`.

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_browser_path.py tests/unit/test_installed.py` → FAIL vì thiếu module.
- [ ] **Step 3: Viết mã.** Danh sách nơi tìm trình duyệt lấy từ `CLI/adapters/browser/system_browsers.py`, bỏ phần macOS và biến môi trường, thêm Chromium của Playwright nếu file tồn tại. Phiên bản: trên Windows đọc tên thư mục dạng `1.2.3.4` cạnh file chạy (`chrome.exe --version` mở cửa sổ thật nên không dùng); trên Linux chạy `--version`, tối đa 5 giây. `supported_version()` đọc `browserVersion` của `chromium` trong `playwright/driver/package/browsers.json`. Lỗi nêu nguyên nhân có thể là lệch phiên bản, không khẳng định.
- [ ] **Step 4:** Chạy lại hai file test và `tests/browser/test_runtime.py` → PASS.
- [ ] **Step 5:** Sửa quy tắc trình duyệt trong `AGENTS.md`: app dùng đường dẫn đã cấu hình, chỉ `probe` dùng `channel="chromium"`. Commit `feat: mở trình duyệt theo đường dẫn cấu hình`.

### Task 2: Quét nhóm đã tham gia có bằng chứng

Hàm hiện tại coi trang đăng nhập hoặc trang tải chậm là "đã quét xong, 0 nhóm".

**Files:**
- Modify: `core/adapters/browser/facebook/groups.py`, `core/adapters/browser/runtime.py`
- Test: `tests/browser/test_joined_groups.py`

**Interfaces:**
- Consumes: `detect_page_state`, `ticks` (`page_helpers.py`), `serve` (`tests/support/facebook.py`).
- Produces: `scan_joined_groups(context, max_scrolls: int, on_batch, url: str | None = None, end_wait_ms: int = 5000) -> ScanEvidence`; `BrowserRuntime.scan_joined_groups(ref, on_batch, max_scrolls: int = 100, end_wait_ms: int = 5000) -> ScanEvidence`.

- [ ] **Step 1: Viết test**

```python
async def test_login_page_is_a_failure(...):       # (outcome, stop_reason) == ("FAILED", "LOGIN_REQUIRED")
async def test_checkpoint_is_a_failure(...):       # ("FAILED", "CHALLENGED")
async def test_no_groups_is_not_complete(...):     # ("UNVERIFIED", "NO_GROUPS_FOUND")
async def test_waits_for_a_slow_batch(...):        # second batch 1.5 s after scrolling, end_wait_ms=3000: both groups, COMPLETE
async def test_scroll_budget_is_partial(...):      # ("PARTIAL", "SCROLL_BUDGET")
async def test_name_comes_from_the_link_with_text(...):
    # image link without text first, then "Nhóm giả\nLần hoạt động gần nhất: 2 giờ trước"
    assert found == [GroupInfo("123", "Nhóm giả", "https://www.facebook.com/groups/123/")]
async def test_post_links_do_not_name_a_group(...) # /groups/123/posts/9/ alone yields nothing
```

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_joined_groups.py` → FAIL.
- [ ] **Step 3: Sửa hàm.** Mỗi nhóm chỉ giao một lần, khi đã có tên hoặc khi kết thúc quét. Kiểm tra trạng thái trang sau khi mở và trước khi kết luận hết. Lỗi mở trang chỉ ghi `NAVIGATION_FAILED`, không kèm thông điệp.
- [ ] **Step 4:** Chạy lại → PASS.
- [ ] **Step 5:** Commit `fix: quét nhóm đã tham gia không báo đủ khi thiếu bằng chứng`.

### Task 3: SQLite và lưu bài

**Files:**
- Create: `core/adapters/database/__init__.py`, `engine.py`, `models.py`, `content.py`
- Modify: `pyproject.toml` (thêm `sqlalchemy>=2,<3`), `core/domain/observations.py`
- Test: `tests/database/__init__.py`, `tests/database/conftest.py`, `tests/database/test_engine.py`, `tests/database/test_content.py`

**Interfaces:**
- Produces:
  - `open_database(url: str) -> SessionFactory`; `SCHEMA_VERSION = 1`; `UnsupportedDatabaseError`, `SchemaMismatchError` (có `path`).
  - `ContentRepository(factory).ingest_post(attempt_id: UUID, group_id: UUID, draft: PostDraft, observation: Observation) -> PersistResult` (async) cho bước đọc feed.
  - `ContentRepository.ingest_comments(attempt_id, group_id, draft, observation) -> PersistResult` (async) cho bước đọc bình luận.
  - `ContentRepository.posts_of_run(run_id: UUID) -> list[PostRow]`, `post_detail(post_id: UUID) -> PostDetail | None` (async, dataclass).
    - `PostRow(id, permalink, author, content, published_at, published_at_raw, change, comment_count, media_count, truncated)`
    - `PostDetail(post: PostRow, comments: tuple[CommentRow, ...])`, `CommentRow(id, parent_id, author, content, published_at, published_at_raw)`
  - `PersistResult` thêm `change: str` (`NEW`, `CHANGED`, `UNCHANGED`).
  - Fixture `database` (SessionFactory trên file SQLite tạm) và `attempt` (nhóm và lượt có sẵn).

- [ ] **Step 1: Viết test cho engine:** mở hai lần file cũ vẫn dùng được; `PRAGMA user_version` khác 1 trên file có bảng → `SchemaMismatchError` và file không đổi từng byte; `mssql+pymssql://…` và `postgresql+psycopg://…` → `UnsupportedDatabaseError` và thông báo không chứa mật khẩu; datetime đọc ra có `tzinfo` UTC; ghi datetime không có múi giờ → `ValueError`.
- [ ] **Step 2: Viết test cho lưu bài**

```python
async def test_change_classes(...):
    assert (await ingest(content="A")).change == "NEW"
    assert (await ingest(content="A")).change == "UNCHANGED"
    assert (await ingest(content="B")).change == "CHANGED"
    assert count(Post) == 1

async def test_truncated_read_keeps_the_full_text(...):
    await ingest(content="Nội dung đầy đủ")
    result = await ingest(content="Nội dung…", truncated=True)
    assert result.change == "UNCHANGED"
    assert stored().content == "Nội dung đầy đủ"

async def test_full_read_replaces_a_truncated_one_without_counting_as_a_change(...)
async def test_missing_content_keeps_the_stored_text(...)
async def test_comments_step_does_not_touch_the_post(...):
    await ingest(content="A", author="Người A")
    await ingest_comments(content="A khác", author=None)
    assert (stored().content, stored_author()) == ("A", "Người A")
    assert (await ingest(content="A")).change == "UNCHANGED"

async def test_comments_are_not_duplicated_and_replies_find_their_parent(...)
async def test_truncated_comments_keep_the_longer_stored_text(...)
async def test_same_post_id_in_two_groups_is_two_posts(...)
async def test_media_are_counted_but_not_stored(...):   # media_count == 2 and no source_url anywhere in the file
async def test_failure_inside_one_post_saves_nothing_of_it(...)
```

- [ ] **Step 3:** `uv run --locked pytest tests/database` → FAIL.
- [ ] **Step 4: Viết mã.** Chuyển từ `CLI/adapters/database/server/`: các bảng `app_metadata`, `groups`, `crawl_targets`, `worker_nodes`, `profile_accounts`, `worker_profiles`, `group_access_grants`, `actors`, `posts`, `comments`, `crawl_runs`, `crawl_attempts`, `post_observations`; giữ tên bảng, cột và ràng buộc. Không tạo bảng file, đính kèm, lease và coverage. Thêm cột:
  - `posts.content_truncated` (bool, mặc định false)
  - `post_observations.content_change` (String 16, null được), `post_observations.media_count` (int, null được)

  Cột thời gian dùng một `TypeDecorator` gắn UTC. Mỗi kết nối bật `foreign_keys=ON`, `journal_mode=WAL`, chờ khóa 5 giây. Bài bị cắt chữ khi `evidence["is_truncated"]` là true. Với bình luận, `evidence["truncated_comments"] > 0` thì không thay nội dung đã lưu bằng nội dung ngắn hơn. `ingest_comments` chỉ tạo bài nếu bài chưa có; `media_count` tính ảnh và video của bài. Một bài được đọc lại trong cùng một lượt giữ phân loại đầu tiên.
- [ ] **Step 5:** Chạy lại → PASS. Commit `feat: lưu bài và bình luận vào SQLite`.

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

### Task 5: Cấu hình và session

**Files:**
- Create: `core/config/settings.py`, `core/adapters/session_store.py`, `core/adapters/database/accounts.py`, `core/application/__init__.py`, `core/application/sessions.py`
- Test: `tests/unit/test_settings.py`, `tests/unit/test_session_store.py`, `tests/browser/test_session_service.py`

**Interfaces:**
- Consumes: `BrowserRuntime` (Task 1, 2), `TargetRepository` (Task 4), `interactive_login`, `check_session`.
- Produces:
  - `CrawlLimits(max_posts=50, max_scrolls=50, max_comments_per_post=100, comment_posts=20, step_seconds=900)`; `AppSettings(database_url: str, browser_path: str | None = None, headed_crawl: bool = False, limits: CrawlLimits)`; mọi giới hạn phải ≥ 1, riêng `comment_posts` ≥ 0.
  - `SettingsStore(paths)`: `load() -> AppSettings`, `save(settings)`; `SettingsError` khi file hỏng.
  - `SessionStore(paths)`: `list() -> list[StoredSession]`, `get(id)`, `adopt(account_id: str, browser_dir: Path) -> StoredSession`, `delete(id)`, `sweep()`. `StoredSession(id: UUID, name: str, account_id: str, browser_dir: str)`.
  - `AccountRepository(factory, device_id: str)`: `sync(sessions)`, `set_status(session_id, status, checked_at)`, `statuses() -> dict[UUID, SessionStatus]`, `reset_all()`; `SessionStatus(status: str, checked_at: datetime | None)`, `status` là `READY`, `LOGIN_REQUIRED`, `CHALLENGED` hoặc `UNCHECKED`.
  - `SessionService(paths, runtime, store, accounts, targets)`: `start()`, `list() -> list[SessionView]`, `login(session_id: UUID | None = None) -> LoginOutcome`, `check(session_id) -> SessionCheck`, `joined_groups(session_id) -> JoinedGroups`, `delete(session_id)`, `profile(session_id) -> Profile`, `record(session_id, status: str)`. `LoginOutcome(status, session_id, message)`, `JoinedGroups(groups, complete: bool, message)`. `SessionView(id, name, account_id, status, checked_at, group_count)`.

- [ ] **Step 1: Viết test**
  - Cấu hình: chưa có file → mặc định với `sqlite:///<base>/fbcrawler.db`; lưu rồi đọc lại giống nhau; file hỏng → `SettingsError` và file còn nguyên; giới hạn 0 → `ValueError`.
  - Kho session: tên tự đặt `session-01`, `session-02`, không dùng lại tên đang có; file mô tả chỉ có đúng các khóa `id`, `name`, `account_id`, `browser_dir`; `sweep` xóa thư mục trình duyệt không còn ai trỏ tới nhưng bỏ qua thư mục đang khóa.
  - Dịch vụ, dùng trang giả và thay `interactive_login`:

```python
async def test_new_login_becomes_a_ready_session(...)
async def test_closing_the_window_leaves_no_session_and_no_folder(...)
async def test_same_account_updates_the_existing_session(...):
    first = await service.login()
    await targets.add([GROUP], first.session_id)
    again = await service.login()
    assert again.session_id == first.session_id
    assert [s.group_count for s in await service.list()] == [1]
async def test_login_again_with_another_account_keeps_both(...)
    # login(session_id=A) but account B signs in: A keeps its groups and becomes LOGIN_REQUIRED,
    # B is a new READY session, and the message says so
async def test_unreachable_does_not_change_the_status(...)
async def test_checkpoint_is_recorded(...)                    # CHALLENGED
async def test_busy_session_cannot_be_opened_or_deleted(...)  # SessionBusyError, folder still there
async def test_delete_keeps_groups_without_a_session(...)
async def test_sessions_on_disk_appear_in_a_new_database(...) # start() on an empty file: UNCHECKED
```

- [ ] **Step 2:** Chạy ba file test → FAIL.
- [ ] **Step 3: Viết mã.** Bố cục trên máy: `profiles/<id>/session.json` và `profiles/<id>/<browser_dir>/`. Đăng nhập tài khoản mới thì mở thư mục mới; chỉ sau `READY` và khi trình duyệt đã đóng mới đổi `browser_dir` sang thư mục đó. Đăng nhập lại một session thì mở chính thư mục của nó, để Facebook nhận ra thiết bị cũ và để xử lý xác minh; nếu là tài khoản khác thì chuyển thư mục đó thành session mới, còn session cũ nhận một thư mục trống và trạng thái `LOGIN_REQUIRED`. File ghi qua file tạm rồi `os.replace`. `rename_known` được gọi sau khi quét nhóm.
- [ ] **Step 4:** Chạy lại → PASS. Commit `feat: cấu hình và quản lý session`.

### Task 6: Crawl một nhóm

**Files:**
- Create: `core/application/crawl.py`
- Test: `tests/browser/test_group_crawler.py`; chuyển `Site` và fixture `site` từ `tests/browser/test_probe_runner.py` sang `tests/support/site.py` để dùng chung

**Interfaces:**
- Consumes: các repository ở Task 3, 4; `SessionService.profile`, `.record`; `CrawlLimits`; `kill_browsers`.
- Produces:
  - `CrawlProgress(step: str, posts_seen: int, posts_limit: int, new: int, changed: int, unchanged: int, comment_posts_done: int, comment_posts_total: int, comments: int)`.
  - `GroupCrawler(runtime, sessions, targets, content, runs, end_wait_ms: int = 5000, close_seconds: float = 15)`.
  - `async crawl(target_id: UUID, limits: CrawlLimits, headed: bool, on_progress: Callable[[UUID, CrawlProgress], None]) -> UUID` trả về `run_id`. Hủy task thì lượt được ghi `STOPPED` rồi `CancelledError` đi tiếp. `BrowserLaunchError` cũng được ghi rồi raise tiếp. Lỗi khác được ghi vào lượt, không raise.

- [ ] **Step 1: Viết test** (trang giả, `end_wait_ms=300`)

```python
async def test_first_run_saves_posts_and_comments(...):       # DISCOVER FIRST, new == 3; COMMENTS COMPLETE; mark == run start
async def test_second_run_adds_nothing(...):                  # DISCOVER COMPLETE, new == 0; row counts unchanged
async def test_second_run_stops_thirty_minutes_before_the_mark(...):  # the config given to scan_feed: mode "discover", lower == mark - 30 min
async def test_partial_run_keeps_the_mark(...)
async def test_dead_session_opens_no_group_page(...):         # FAILED LOGIN_REQUIRED, session status recorded
async def test_known_bad_session_opens_no_browser(...):       # status CHALLENGED before the run: site.opened == []
async def test_session_lost_during_the_feed_keeps_saved_posts(...)   # FAILED LOGIN_REQUIRED, posts still stored, no comments step
async def test_network_failure_keeps_the_session_status(...)  # FAILED UNREACHABLE
async def test_busy_session_fails_only_this_run(...)          # FAILED SESSION_BUSY
async def test_browser_failure_is_recorded_and_raised(...)    # FAILED BROWSER_FAILED, session status unchanged
async def test_cancel_records_stopped_and_frees_the_profile(...)
async def test_step_timeout_is_partial_when_posts_were_saved(...)    # step_seconds=1: PARTIAL STEP_TIMEOUT; without posts FAILED
async def test_one_broken_post_does_not_stop_the_comments(...)
async def test_browser_that_never_closes_is_killed(...):      # context.close hangs, close_seconds=0.5: run finishes, profile lock free
async def test_errors_carry_no_page_content(...)              # raise RuntimeError("bí mật"): not in the database file nor caplog
```

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_group_crawler.py` → FAIL.
- [ ] **Step 3: Viết mã.** Trình tự ở mục 6 của thiết kế. Trạng thái đã lưu là `LOGIN_REQUIRED` hoặc `CHALLENGED` thì ghi lỗi ngay, không mở trình duyệt; đây cũng là cách hàng chờ bỏ qua các nhóm còn lại của session vừa hỏng. Mốc mới là thời điểm bắt đầu lượt. Bình luận đọc cho tối đa `comment_posts` bài đầu tiên đã giao, theo thứ tự feed. Mỗi bước bọc trong `asyncio.timeout(step_seconds)`. Đóng trình duyệt chờ `close_seconds`, quá thì `kill_browsers` rồi chờ đóng xong. Việc ghi kết quả khi bị hủy phải được `asyncio.shield`.
- [ ] **Step 4:** Chạy lại, thêm `tests/browser/test_probe_runner.py` → PASS. Commit `feat: crawl một nhóm và ghi kết quả`.

### Task 7: Hàng chờ

**Files:**
- Create: `core/application/queue.py`
- Test: `tests/unit/test_queue.py` (dùng crawler giả)

**Interfaces:**
- Consumes: `GroupCrawler.crawl` qua một `Protocol` cùng chữ ký; `SettingsStore.load`; `kill_browsers`.
- Produces: `CrawlQueue(crawler, settings, profile_dir: Callable[[UUID], Awaitable[Path | None]], stop_seconds: float = 15)`: `add(target_ids: Sequence[UUID]) -> int` (số nhóm thực sự được thêm), `async stop_current()`, `async stop_all()`, `async close()`, `snapshot() -> QueueSnapshot`. `QueueSnapshot(current: CurrentRun | None, waiting: tuple[UUID, ...], halted_reason: str | None)`, `CurrentRun(target_id, run_id, started_at, progress, stopping: bool)`.

- [ ] **Step 1: Viết test**

```python
async def test_runs_one_group_at_a_time_in_order(...)
async def test_group_already_waiting_or_running_is_not_added_again(...)   # add returns 0
async def test_stop_current_moves_on_to_the_next(...)
async def test_stop_all_empties_the_queue(...)
async def test_browser_failure_halts_the_queue_until_the_next_add(...)
async def test_unexpected_crawler_error_does_not_end_the_queue(...)
async def test_settings_are_read_before_each_group(...)
async def test_stuck_crawl_is_killed_after_the_grace_period(...)          # stop_seconds=0.1: kill_browsers called with the profile folder
```

- [ ] **Step 2:** `uv run --locked pytest tests/unit/test_queue.py` → FAIL.
- [ ] **Step 3: Viết mã** bằng một task nền duy nhất. `halted_reason` là chuỗi của `BrowserLaunchError`.
- [ ] **Step 4:** Chạy lại → PASS. Commit `feat: hàng chờ chạy từng nhóm`.

### Task 8: API và lệnh `fbcrawler-app`

**Files:**
- Create: `api/__init__.py`, `app.py`, `security.py`, `schemas.py`, `operations.py`, `services.py`, `cli.py`, `web_build.py`, `routes/{sessions,groups,runs,system}.py`; `scripts/export_openapi.py`
- Modify: `pyproject.toml` (`fastapi`, `uvicorn`; `httpx` cho test; script `fbcrawler-app = "fbcrawler.api.cli:main"`), `tests/unit/test_boundaries.py`
- Test: `tests/api/__init__.py`, `tests/api/conftest.py`, `tests/api/test_security.py`, `tests/api/test_routes.py`, `tests/unit/test_app_cli.py`

**Interfaces:**
- Produces:
  - `Services` (dataclass chứa các dịch vụ và hàng chờ), `build_services(paths) -> Services`, `create_app(services: Services, token: str, web_dir: Path | None) -> FastAPI`.
  - `ensure_web_built(repo: Path) -> Path` trả về `web/dist`.
  - `scripts/export_openapi.py` ghi `web/openapi.json`, không cần dịch vụ hay thư mục dữ liệu.
  - Các đường dẫn:

| Phương thức | Đường dẫn | Việc |
|---|---|---|
| GET | `/open?token=` | Đặt cookie rồi chuyển về `/#/nhom` |
| GET | `/api/setup` | `{browser, session, group}`: phần nào đã có |
| GET | `/api/sessions` | Danh sách |
| POST | `/api/sessions/login` | Thân `{session_id?}`, trả `Operation` |
| POST | `/api/sessions/{id}/check`, `/api/sessions/{id}/joined-groups` | Trả `Operation` |
| DELETE | `/api/sessions/{id}` | 204 |
| GET, POST | `/api/operations/{id}`, `/api/operations/{id}/cancel` | Xem, hủy |
| GET, POST | `/api/groups` | Danh sách; thêm `{session_id, urls, joined}` |
| POST | `/api/groups/assign`, `/api/groups/remove` | `{group_ids, session_id}`, `{group_ids}` |
| POST | `/api/runs` | `{group_ids}`, trả `{added}` |
| GET | `/api/runs`, `/api/runs/{id}`, `/api/runs/{id}/posts`, `/api/posts/{id}` | Lịch sử và bài |
| GET, POST | `/api/queue`, `/api/queue/stop` | Tiến độ; `{all: bool}` |
| GET, PUT | `/api/system` | Cấu hình và nơi lưu dữ liệu |
| GET, POST | `/api/browsers`, `/api/browsers/test` | Gợi ý; mở thử `{path}`, trả `Operation` |

  - `Operation(id, kind, session_id, status: RUNNING|DONE|FAILED|CANCELLED, message, joined: list[JoinedGroup] | None, complete: bool | None)`.
  - Lỗi luôn là `{"code": str, "message": str}`, `message` tiếng Việt.

- [ ] **Step 1: Viết test bảo mật:** `/api/*` không có cookie hoặc sai mã → 401; `Host: evil.com` → 400; yêu cầu không phải GET với `Origin` khác địa chỉ của app → 403; `/open` sai mã → 401 và không đặt cookie; cookie có `HttpOnly`, `SameSite=Strict`, tên gồm số cổng; mã không xuất hiện trong log.
- [ ] **Step 2: Viết test đường dẫn** với dịch vụ thật trên SQLite tạm và crawler giả: thêm hai URL cùng nhóm → một nhóm; một URL sai trong nhiều URL → 422, nêu đúng URL đó, không thêm nhóm nào; chạy khi chưa chọn trình duyệt → 409 `BROWSER_NOT_SET`; nhóm chưa có session → 409 nêu tên nhóm; xóa session đang bận → 409 `SESSION_BUSY`; đổi `browser_path` → mọi session `UNCHECKED`, đổi giới hạn thì không; giới hạn 0 → 422; xóa nhóm đang chạy hoặc đang chờ → 409; đường dẫn lạ dưới `/api` → 404 dạng JSON.
- [ ] **Step 3: Viết test lệnh:** app thứ hai trên cùng thư mục dữ liệu thoát mã 1, in "App đang chạy" và không ngắt lượt của app thứ nhất; thư mục dữ liệu nằm trong repo → từ chối; `SchemaMismatchError` và `SettingsError` in đường dẫn file và cách xử lý, không in traceback; `ensure_web_built` chạy `npm ci` khi thiếu `node_modules` hoặc file khóa mới hơn, chạy build khi `dist` thiếu hoặc cũ hơn nguồn, không chạy gì khi đã mới, và báo rõ khi máy không có npm.
- [ ] **Step 4:** `uv run --locked pytest tests/api tests/unit/test_app_cli.py` → FAIL.
- [ ] **Step 5: Viết mã.**
  - `fbcrawler-app [--data THƯ_MỤC] [--port SỐ] [--no-browser]`; cổng mặc định 0 (tự chọn). Thư mục mặc định `%LOCALAPPDATA%\FacebookCrawler` hoặc `~/.local/share/facebook-crawler`. Luôn in địa chỉ `/open?token=…`, vì WSL có thể không tự mở được trình duyệt.
  - Thứ tự khởi động: khóa `app.lock` → mở database → `interrupt_unfinished` → `SessionService.start` → nghe cổng. Tắt thì `queue.close()`, hủy thao tác đang chạy, đóng trình duyệt.
  - Tắt access log của uvicorn vì địa chỉ `/open` chứa mã. Tìm npm bằng `shutil.which`, vì trên Windows nó là `npm.cmd`. Build giữ khóa file để hai tiến trình test không build cùng lúc.
  - Mỗi session chỉ có một `Operation` đang chạy. Log ghi vào `logs/app.log`, xoay vòng 5 MB × 5, qua bộ lọc `redaction`.
- [ ] **Step 6:** Chạy lại, thêm test ranh giới `core` không import `api` → PASS. Commit `feat: API và lệnh chạy app`.

### Task 9: Giao diện chạy thật

**Files:**
- Create: `web/package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `index.html`, `web/openapi.json`, `web/src/{main,App}.tsx`, `styles.css`, `format.ts`, `route.ts`, `api/{schema.d.ts,client.ts,queries.ts}`, `components/{Nav,Table,Dialog,Tag,Tabs,Confirm}.tsx`, `screens/{Sessions,Groups,Runs,RunDetail,System}.tsx`, `screens/dialogs/{AddGroups,AssignSession}.tsx`
- Test: `tests/ui/__init__.py`, `tests/ui/conftest.py`, `tests/ui/test_live_screens.py`

**Interfaces:**
- Consumes: API ở Task 8.
- Produces: `useRoute(): [Route, (to: Route) => void]` theo hash với `tong-quan`, `session`, `nhom`, `luot-chay`, `luot-chay/<id>`, `bao-cao`, `he-thong`; `Tabs`, `Dialog`, `Table`, `Tag` cho Task 10; fixture `app_page` (trang đã mở qua `/open`, server thật trong luồng riêng, crawler giả điều khiển được).

- [ ] **Step 1: Dựng khung.** Script npm: `types` (openapi-typescript từ `openapi.json` ra `src/api/schema.d.ts`), `check` (`tsc --noEmit`), `build` (`tsc --noEmit && vite build`). `client.ts` là lớp mỏng trên `fetch`, kiểu lấy từ `schema.d.ts`, lỗi thành `ApiError(code, message)`. Không dùng thư viện điều hướng hay bộ component. Chạy `npm run build` → tạo `web/dist`.
- [ ] **Step 2: Viết test giao diện**

```python
async def test_first_open_shows_the_next_step(...)     # "Chọn trình duyệt" → "Đăng nhập tài khoản" → "Thêm nhóm"
async def test_add_groups_by_url_and_run(...):
    # paste two URLs, pick session-01, select both, "Chạy ngay"; progress "32/50" appears within 3 s; the second shows "Đang chờ"
async def test_add_from_joined_groups_says_when_the_list_is_incomplete(...)
async def test_reload_keeps_the_running_crawl_on_screen(...)
async def test_stop_current_and_stop_all(...)
async def test_run_detail(...):   # result, reason, "Cần chú ý", posts; opening a post shows its comments with replies indented
async def test_post_text_is_not_run_as_html(...):      # content "<img src=x onerror=window.hacked=1>" is shown literally
async def test_delete_session_asks_first(...)
async def test_browser_test_failure_shows_the_message(...)
async def test_server_gone_is_shown(...)               # "Mất kết nối với app" once the server stops
async def test_no_console_errors_on_any_screen(...)
```

- [ ] **Step 3:** `uv run --locked pytest tests/ui` → FAIL.
- [ ] **Step 4: Viết các màn hình** theo mục 5 của thiết kế. Màu, khoảng cách, bảng, nhãn và menu lấy từ bản phác thảo:
  - Biến màu: `--bg:#eef1f3; --panel:#fff; --ink:#17242b; --mute:#576870; --line:#d5dde1; --accent:#0b6170; --accent-soft:#dcedef; --ok:#23704a; --ok-bg:#e1f1e8; --warn:#875200; --warn-bg:#fbeed3; --bad:#a92f26; --bad-bg:#fae4e1`.
  - Chữ `14px/1.5 "Segoe UI", system-ui, sans-serif`; menu trái rộng 200px, dưới 900px chuyển lên trên; khung bo 8px, nút bo 6px.
  - Hàng chờ và thao tác đang chạy hỏi lại mỗi 2 giây; các danh sách tải lại khi hàng chờ đổi. Hộp thoại dùng `<dialog>`; mọi nút và ô nhập có nhãn đọc được; liên kết Facebook mở thẻ mới với `rel="noreferrer"`.
  - Đăng nhập hiện "Cửa sổ trình duyệt đã mở, hãy đăng nhập ở đó" kèm nút Hủy.
- [ ] **Step 5:** `npm --prefix web run build && uv run --locked pytest tests/ui` → PASS. Mở app thật với dữ liệu tạm, chụp từng màn hình ở 1280px và 800px và xem lại bằng mắt.
- [ ] **Step 6:** Commit `feat: giao diện Session, Nhóm, Lượt chạy, Hệ thống`.

### Task 10: Giao diện chờ

**Files:**
- Create: `web/src/pending/{features.ts,samples.ts,Pending.tsx,SampleBanner.tsx}`, `web/src/screens/{Overview,Reports}.tsx`, `web/src/screens/pending/{Upcoming,FailedFiles,Backfill,ScheduleDialog,ProfilesDialog,CookieImport,Connections,WindowsTask,WorkerLimits,SetupWizard}.tsx`, `web/src/components/BarChart.tsx`
- Modify: `Nav.tsx` và bốn màn hình ở Task 9
- Test: `tests/ui/test_pending_screens.py`

**Interfaces:**
- Consumes: component và điều hướng ở Task 9.
- Produces: `PENDING: Record<PendingKey, { title: string; where: Route }>` là nơi duy nhất khai báo phần chờ; `<Pending feature={key}>` hiện nhãn "Chưa triển khai", gắn `data-pending={key}` và khóa mọi nút thực hiện, nút lưu, ô nhập bên trong bằng `<fieldset disabled>`; `<SampleBanner />` hiện "Dữ liệu mẫu, không phải kết quả thật".

`PendingKey` và nơi hiện:

| Khóa | Màn hình | Kiểu |
|---|---|---|
| `overview` | Tổng quan: việc cần xử lý, đang chạy, số liệu hôm nay, biểu đồ 7 ngày | Mẫu |
| `cookie-import`, `session-pause` | Session: hộp thoại nhập file hoặc thư mục; nút Tạm dừng | Trống |
| `group-toggle`, `crawl-profiles`, `schedule` | Nhóm: nút Bật/Tắt; hộp thoại bộ cấu hình; hộp thoại lịch và giới hạn | Giá trị mặc định |
| `upcoming`, `failed-files` | Lượt chạy: hai thẻ riêng | Mẫu |
| `backfill` | Lượt chạy: hộp thoại chọn nhóm và khoảng ngày `[từ, đến)` | Trống |
| `reports` | Báo cáo: theo ngày, nhóm, session, vận hành và bộ lọc | Mẫu |
| `connections`, `windows-task`, `disk`, `worker-limits`, `setup-wizard` | Hệ thống | Trống hoặc giá trị mặc định |
| `worker` | Menu: trạng thái chạy ngầm và "Tạm dừng tất cả" | Chỉ có nhãn |

- [ ] **Step 1: Viết test**

```python
async def test_every_pending_feature_is_reachable_and_labelled(...):
    # for each key exported on window.__PENDING__: go to `where`, open its tab or dialog via [data-opens=key]
    # its [data-pending=key] is visible and contains "Chưa triển khai"
async def test_pending_controls_are_disabled_and_send_nothing(...):
    # inside each [data-pending]: every button except [data-close], every input and select is disabled; no non-GET request was sent
async def test_sample_data_is_always_announced(...):
    # overview, reports, upcoming, failed-files: banner visible at the top and after scrolling to the bottom
async def test_no_sample_values_on_live_screens(...):  # names from samples.ts never appear on session, nhom, he-thong
async def test_worker_state_is_not_claimed(...):       # menu shows "Chưa triển khai", not "đang bật"
async def test_app_opens_on_groups(...)
```

- [ ] **Step 2:** `uv run --locked pytest tests/ui/test_pending_screens.py` → FAIL.
- [ ] **Step 3: Viết mã.** Nội dung hộp thoại lịch theo bảng mặc định ở mục 7 của thiết kế chính: bài mới mỗi 2 giờ, hoạt động mỗi 6 giờ, 07:00 đến 23:00, 100 bình luận mỗi bài, tải ảnh và video, 50 bài, 50 lần cuộn, ưu tiên Bình thường. Lấy bài cũ: 1.000 bài, 1.000 lần cuộn, 2 giờ. Giới hạn chạy ngầm: 2 trình duyệt, 10 lượt mỗi giờ mỗi session, giữ nhật ký 90 ngày. Thiết lập lần đầu có 6 bước theo mục 11. Tổng quan theo phương án "việc cần xử lý trước". Trong `samples.ts`, tên nhóm và session bắt đầu bằng "Ví dụ:". Bảng báo cáo ghi rõ mỗi bài tính một lần mỗi ngày.
- [ ] **Step 4:** Chạy cả `tests/ui` → PASS. Chụp và xem lại từng phần chờ ở 1280px và 800px.
- [ ] **Step 5:** Commit `feat: giao diện chờ cho các chức năng chưa triển khai`.

### Task 11: CI, tài liệu và bàn giao

**Files:**
- Modify: `.github/workflows/ci.yml`, `.github/actions/plan-runner-setup/action.yml`, `.gitignore` (nếu cần), `README.md`, `AGENTS.md`, `docs/van-hanh.md`
- Create: `docs/dung-thu.md`

- [ ] **Step 1: CI.** Thêm `web/**` vào cả hai danh sách `paths`. Job `web` (Ubuntu): `setup-node` theo `.nvmrc`, `npm ci`, sinh lại `openapi.json` và `schema.d.ts` rồi `git diff --exit-code`, `npm run build`. Job `unit` chạy thêm `tests/database tests/api`; job `browser` cài Node và chạy thêm `tests/ui`; cả hai trên Ubuntu và Windows. Thêm Node vào bước chuẩn bị của plan-runner.
- [ ] **Step 2: Viết `docs/dung-thu.md`** cho chủ dự án: cài và chạy trên WSL và Windows, chọn trình duyệt, 6 bước đối chiếu ở mục 9 của thiết kế dưới dạng bảng để điền, cách gửi lại lỗi mà không gửi thư mục dữ liệu, cảnh báo nên dùng tài khoản phụ, và hạn chế về ID nhóm ở đầu kế hoạch này.
- [ ] **Step 3:** Cập nhật `README.md` (trạng thái, lệnh `uv run --locked fbcrawler-app`, cần Node.js 24), `AGENTS.md` (cấu trúc, lệnh, quy tắc giao diện chờ: làm xong chức năng thì xóa khóa trong `features.ts` và dữ liệu mẫu) và `docs/van-hanh.md` (bảng workflow).
- [ ] **Step 4: Kiểm tra toàn bộ**

```bash
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
npm --prefix web run build && uv run --locked pytest
```

  Kết quả mong đợi: tất cả đạt. Sau đó chạy `fbcrawler-app` với thư mục tạm, chọn Chrome trên máy và bấm "Mở thử" → báo mở được ở cả hai chế độ.
- [ ] **Step 5:** Commit `docs: hướng dẫn dùng thử; ci: kiểm tra giao diện`.
- [ ] **Step 6: Bàn giao.** Chủ dự án làm 6 bước đối chiếu với Facebook thật. Không được báo phần này đã đạt khi chưa có kết quả của họ.
