# Lõi trình duyệt và bản thử chạy ngầm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chuyển phần đọc Facebook của CLI sang repo này, sửa các lỗi làm sai dữ liệu, và đóng gói thành một bản thử cho Windows để biết crawl chạy ngầm khi đã đăng xuất có dùng được hay không.

**Architecture:** Gói Python `fbcrawler` với `core/domain` (thuần Python), `core/adapters/browser` (Playwright) và `probe` (chương trình thử). Bản thử đăng nhập bằng cửa sổ thật, sau đó Task Scheduler gọi nó crawl ở chế độ ẩn bằng cùng profile. Kế hoạch này không đụng tới database, MinIO hay React.

**Tech Stack:** Python 3.12, uv, Playwright, portalocker, pytest (pytest-asyncio, pytest-xdist), ruff, mypy strict, PyInstaller, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md` (mục 5, 6, 8, 13.1)

**Nguồn chuyển code:** `reference/fbcli-0.1.15/`, bản chép của CLI v0.1.15 (commit `2fab346`), gọi tắt là `CLI/`. Không cần truy cập repo CLI. Xem `reference/README.md`.

**Trạng thái:** Task 1 đến 7 đã xong trên nhánh `loi-trinh-duyet`. Còn lại Step 6 của Task 7: chủ dự án chạy bản thử trên server.

## Global Constraints

- `reference/` chỉ để đọc: không import, không chạy, không sửa.
- App không gọi `fbcli`. Code được sao chép một lần rồi sửa tại đây, đổi `fbcli.` thành `fbcrawler.core.`.
- Repo công khai: không commit cookie, `.env`, thông tin kết nối hay nội dung thu thập. `reference/` đã được bỏ dữ liệu profile thật.
- Log và báo cáo không chứa cookie, mật khẩu, tên người, nội dung bài hay bình luận.
- `fbcrawler.core.domain` chỉ import thư viện chuẩn và chính nó.
- Luôn dùng Chromium của Playwright với `channel="chromium"` cho cả cửa sổ thật và chế độ ẩn. Không tìm Chrome hay Edge trên máy.
- App không tự vượt checkpoint.
- `mypy` chế độ strict, `ruff` độ dài dòng 99.
- Chữ hiện cho người dùng bằng tiếng Việt. Code và comment bằng tiếng Anh.
- Kết quả chỉ là `COMPLETE` khi đã xác minh chế độ sắp xếp và tới điểm dừng hợp lệ.

## Review Focus

1. Feed tải chậm vài giây: phải chờ rồi đọc tiếp, không báo hết bài (Task 4).
2. Session bị đăng xuất giữa lúc cuộn: kết quả là `FAILED` với `LOGIN_REQUIRED`, không phải hết bài (Task 4).
3. Bài mở trong hộp thoại trên nền feed: bình luận phải thuộc đúng bài trong permalink (Task 5).
4. Người dùng tự đóng cửa sổ khi đang đăng nhập: kết thúc gọn, profile dùng lại được, không hiện traceback (Task 3).
5. Thư mục dữ liệu có dấu cách và dấu tiếng Việt, ví dụ `C:\Dữ liệu crawl`: tác vụ Windows vẫn chạy (Task 6).

## File Structure

| File | Trách nhiệm |
|---|---|
| `src/fbcrawler/core/domain/` | `crawl`, `observations`, `groups`, `profiles`, `time_range`, `page_state` |
| `src/fbcrawler/core/config/` | `paths`, `redaction` |
| `src/fbcrawler/core/adapters/browser/facebook/` | Đọc bài, bình luận, đính kèm, feed, danh sách nhóm |
| `src/fbcrawler/core/adapters/browser/page_state.py` | Nhận ra trang đăng nhập, checkpoint, nhóm không xem được |
| `src/fbcrawler/core/adapters/browser/{runtime,session,login,profile_lock,cookies}.py` | Mở Chromium, kiểm tra session, đăng nhập tay, khóa profile, đọc file cookie |
| `src/fbcrawler/probe/{cli,runner,report,scheduler}.py` | Chương trình thử |
| `packaging/probe.spec`, `scripts/build_probe.py` | Đóng gói |
| `docs/thu-nghiem-chay-ngam.md` | Hướng dẫn thử trên server và tiêu chí kết luận |

---

### Task 1: Khung Python và CI

**Files:**
- Create: `pyproject.toml`, `uv.lock`, `.python-version` (`3.12`), `src/fbcrawler/__init__.py` (`__version__ = "0.1.0"`), `src/fbcrawler/core/__init__.py`, `src/fbcrawler/core/domain/__init__.py`, `.github/workflows/ci.yml`
- Modify: `.github/actions/plan-runner-setup/action.yml`, `AGENTS.md`, `docs/van-hanh.md`
- Test: `tests/unit/test_boundaries.py`

**Interfaces:**
- Produces: gói `fbcrawler`; lệnh `uv run --locked pytest`; hàm `imported_modules(path: Path) -> set[str]` trong file test.

- [x] **Step 1: Tạo `pyproject.toml`.** Build bằng hatchling, `requires-python = ">=3.12"`. Phụ thuộc: `playwright>=1.49,<2`, `portalocker>=3,<4`. Nhóm `dev`: pytest, pytest-asyncio, pytest-xdist, ruff, mypy. Nhóm `build`: `pyinstaller>=6,<7`. Pytest: `asyncio_mode = "auto"`, `testpaths = ["tests"]`, `addopts = "-n auto"`. Chép cấu hình ruff và mypy của `CLI/pyproject.toml`. Chạy `uv lock`.

- [x] **Step 2: Viết test ranh giới**

```python
def test_domain_imports_only_stdlib_and_itself() -> None:
    for path in (SRC / "core" / "domain").glob("*.py"):
        for module in imported_modules(path):
            top = module.split(".")[0]
            assert top in sys.stdlib_module_names or module.startswith("fbcrawler.core.domain")


def test_imported_modules_sees_nested_imports(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("def f():\n    import playwright.async_api\n")
    assert imported_modules(f) == {"playwright.async_api"}
```

`imported_modules` dùng `ast.walk`.

- [x] **Step 3: Chạy** `uv run --locked pytest tests/unit`. Expected: PASS.

- [x] **Step 4: Viết `ci.yml`.** Chạy khi có PR vào `main` và push `main`. Ba job chạy song song, `PYTHONUTF8=1`: `quality` (Ubuntu: ruff check, ruff format --check, mypy `src`), `unit` (Ubuntu và Windows: `pytest tests/unit`), `browser` (Ubuntu và Windows: `playwright install --no-shell chromium`, trên Ubuntu thêm `--with-deps`, rồi `pytest tests/browser`). Job `browser` thêm vào ở Task 2, khi thư mục đó tồn tại.

- [x] **Step 5: Sửa `plan-runner-setup`.** Thay Node/npm bằng cài uv, `uv sync --locked --all-groups`, `uv run --locked playwright install --with-deps --no-shell chromium`. Giữ `.nvmrc` cho phần React sau này.

- [x] **Step 6: Cập nhật** các lệnh trong `AGENTS.md` và bảng workflow trong `docs/van-hanh.md`.

- [x] **Step 7: Chạy** `uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy src`. Expected: không lỗi. **Commit** `build: khung Python và CI`.

---

### Task 2: Chuyển domain và các bộ đọc trang

**Files:**
- Create (chép rồi đổi import): `core/domain/{crawl,observations,groups,profiles,time_range}.py`, `core/config/{paths,redaction}.py`, `core/adapters/browser/facebook/{attachment_parser,comment_parser,post_parser,groups}.py`, `core/adapters/browser/cookies.py` (từ `CLI/src/fbcli/adapters/browser/profiles.py`)
- Test (chép rồi đổi import): `tests/browser/test_{attachment,comment,post}_parser.py`, `tests/unit/test_{time_range,cookies,redaction}.py`, `tests/fixtures/pages/`, `tests/fixtures/cookies/`

**Interfaces:**
- Produces: `parse_post(article) -> PostDraft | None`, `parse_comments(container, post_id, max_count) -> list[CommentDraft]`, `extract_post_id_from_url(url) -> str | None`, `parse_time(raw, reference, timezone) -> ParsedTime`, `classify_time(instant, lower, upper) -> TimeStatus`, `read_netscape(path, now=None) -> list[dict[str, object]]`, `redact(value) -> str`, `CrawlConfig`, `ScanOutcome`, `Observation`, `PostDraft`, `Profile`, `BrowserRef`, `SessionCheck`, `Paths.create(base) -> Paths`. Tên và kiểu giữ như CLI.

- [x] **Step 1: Chép fixture và test.** Mở từng file cookie và trang HTML, xác nhận dữ liệu là giả trước khi thêm vào Git. Test cookie của CLI lấy hàm qua `require_callable`: thay bằng import trực tiếp, giữ nguyên assertion.

- [x] **Step 2: Chạy** `uv run --locked pytest tests/unit tests/browser`. Expected: FAIL vì thiếu module.

- [x] **Step 3: Chép các module.** Không đổi hành vi. Bỏ khỏi `Paths` trường `state_db`. Không chép các lớp trong `groups.py` và `profiles.py` chỉ phục vụ SQLite, routing hay nhập hàng loạt (`TargetRouting`, `Target`, `Candidate`, `AddResult`, `CookieCandidate`, `CandidateImportStatus`, `ProfileCreationResult`).

- [x] **Step 4: Chạy lại** lệnh ở Step 2, rồi ruff và mypy. Expected: PASS. Bật job `browser` trong CI.

- [x] **Step 5: Commit** `feat: chuyển domain và bộ đọc trang từ CLI`.

---

> **Ghi chú khi thực hiện Task 1 và 2:** cấu hình có thêm `tzdata` cho Windows vì `ZoneInfo` cần nó. Test trình duyệt chạy với `channel="chromium"` và đường dẫn `as_uri()`. Đã bỏ thêm `GroupScan` và `UnroutedTarget`. `errors.py` chưa được chuyển vì chưa có gì dùng. `CrawlConfig` giữ nguyên trường của CLI, kể cả trường chưa dùng.

### Task 3: Mở trình duyệt, khóa profile, kiểm tra và đăng nhập session

**Files:**
- Create: `core/domain/page_state.py`, `core/adapters/browser/{page_state,profile_lock,runtime,session,login}.py`
- Test: `tests/browser/test_{page_state,runtime,session,login}.py`, `tests/unit/test_profile_lock.py`, `tests/support/facebook.py`

**Interfaces:**
- Consumes: `Paths`, `Profile`, `BrowserRef`, `SessionCheck` (Task 2).
- Produces:

```python
class PageState(str, Enum):  # core/domain/page_state.py
    OK = "OK"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    CHALLENGED = "CHALLENGED"
    GROUP_UNAVAILABLE = "GROUP_UNAVAILABLE"

async def detect_page_state(page: Page) -> PageState

class SessionBusyError(Exception): ...
class ProfileLock:                       # OS file lock, freed when the process dies
    def __init__(self, paths: Paths, profile_id: UUID) -> None
    def acquire(self) -> None            # raises SessionBusyError within 1 second
    def release(self) -> None

class BrowserRuntime:
    def __init__(self, paths: Paths) -> None
    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef
    async def close(self, ref: BrowserRef) -> None
    def get_context(self, ref: BrowserRef) -> BrowserContext

async def check_session(context: BrowserContext) -> SessionCheck
# status: READY | LOGIN_REQUIRED | CHALLENGED | UNREACHABLE

@dataclass(frozen=True)
class LoginResult:
    status: str  # READY | CLOSED_BY_USER | TIMED_OUT
    account_id: str | None = None

async def interactive_login(
    context: BrowserContext, timeout_seconds: float = 900, poll_seconds: float = 2
) -> LoginResult

# tests/support/facebook.py
async def serve(context: BrowserContext, url: str, html: str, *, logged_in: bool = True) -> None
```

`serve` dùng `context.route` để trả HTML cho đúng `url` trên `https://www.facebook.com`, chặn mọi yêu cầu khác, và đặt cookie `c_user=100000000000001` khi `logged_in`.

- [x] **Step 1: Viết test nhận diện trang**

| Trang | Kết quả |
|---|---|
| URL có đường dẫn bắt đầu bằng `/login` | `LOGIN_REQUIRED` |
| URL có đường dẫn bắt đầu bằng `/checkpoint` hoặc `/two_step_verification` | `CHALLENGED` |
| Trang có cả `input[name="email"]` và `input[name="pass"]` | `LOGIN_REQUIRED` |
| Trang nhóm trên `facebook.com` nhưng không có cookie `c_user` | `LOGIN_REQUIRED` |
| Có chữ "Bạn hiện không xem được nội dung này" hoặc "This content isn't available right now", và không có bài nào | `GROUP_UNAVAILABLE` |
| Như trên nhưng vẫn có bài | `OK` |
| Fixture `file://` không có cookie | `OK` |

- [x] **Step 2: Viết test khóa và runtime**

```python
def test_second_process_cannot_take_the_lock(tmp_path):
    ...
    # child process holds the lock -> acquire() raises SessionBusyError in under 3 seconds


def test_lock_is_free_after_holder_is_killed(tmp_path):
    ...
    # child.kill(); child.wait() -> acquire() succeeds


async def test_open_uses_bundled_chromium_in_both_modes():
    ...
    # patched launch_persistent_context receives channel="chromium", no executable_path,
    # headless=True when headed=False and headless=False when headed=True


async def test_failed_launch_releases_lock(tmp_path): ...
async def test_cookie_survives_reopen(tmp_path):
    ...
    # persistent cookie added, closed, reopened headless -> cookie still present
```

- [x] **Step 3: Viết test session và đăng nhập**

```python
async def test_check_session_rejects_cookie_that_facebook_refuses():
    ...
    # c_user present but the home page shows the login form -> LOGIN_REQUIRED


async def test_check_session_network_error_is_unreachable(): ...  # route.abort() -> UNREACHABLE
async def test_login_waits_until_logged_in():
    ...
    # login page first, cookie + home page after 1 second -> READY, account_id == "100000000000001"


async def test_login_during_checkpoint_keeps_waiting(): ...  # /checkpoint/ -> TIMED_OUT, not READY
async def test_login_closed_by_user():
    ...
    # context.close() while waiting -> CLOSED_BY_USER, no exception, profile opens again
```

- [x] **Step 4: Chạy test.** Expected: FAIL vì thiếu module.

- [x] **Step 5: Viết code.** `ProfileLock` dùng `portalocker` trên `<base>/locks/profile_<id>.lock`. Không chép `locks.py` của CLI: nó gắn khóa với contextvar nên lỗi khi `open` và `close` nằm ở hai task khác nhau. `check_session` mở `https://www.facebook.com/` rồi gọi `detect_page_state`. `interactive_login` không đọc hay ghi nội dung ô nhập.

- [x] **Step 6: Chạy lại test, ruff, mypy.** Expected: PASS. **Commit** `feat: runtime trình duyệt, khóa profile và đăng nhập session`.

---

### Task 4: Quét feed đúng điểm dừng

**Files:**
- Create: `core/adapters/browser/facebook/feed.py` (từ CLI)
- Modify: `core/adapters/browser/runtime.py`
- Test: `tests/browser/test_feed_scanning.py` (chép từ CLI), `tests/browser/test_feed_boundaries.py`

**Interfaces:**
- Consumes: `detect_page_state`, `serve`, `BrowserRuntime`.
- Produces:

```python
async def scan_feed(
    context: BrowserContext, config: CrawlConfig,
    on_post: Callable[[PostDraft, Observation], Awaitable[None]],
    url: str, check_active: Callable[[], None] | None = None,
    end_wait_ms: int = 5000,
) -> ScanOutcome
# BrowserRuntime.scan_feed(ref, config, on_post, url, check_active=None, end_wait_ms=5000)
```

Quy tắc kết quả, áp dụng theo thứ tự:

| Tình huống | `content_outcome` | `stop_reason` |
|---|---|---|
| Không mở được trang | `FAILED` | `NAVIGATION_FAILED` |
| Trạng thái trang khác `OK`, kiểm tra sau khi mở và mỗi vòng cuộn không có bài mới | `FAILED` | tên trạng thái |
| Không đọc được bài nào, kể cả bài ngoài khoảng ngày | `FAILED` | `ZERO_POSTS_EXTRACTED` |
| Không xác minh được chế độ sắp xếp | `UNVERIFIED` | lý do dừng thực tế |
| Chạm giới hạn | `PARTIAL` | `POST_BUDGET` hoặc `SCROLL_BUDGET` |
| Tới mốc thời gian, hoặc hết feed | `COMPLETE` | `TIME_LOWER_BOUND` hoặc `EXHAUSTED` |

- [x] **Step 1: Chép test của CLI, viết test mới**

```python
async def test_backfill_uses_new_posts_sort(): ...
async def test_backfill_keeps_only_posts_in_range():
    ...
    # posts newer than upper, in range, older than lower -> only in-range ids reach on_post


async def test_backfill_stops_after_five_consecutive_older_posts():
    ...
    # 4 older, 1 in range, 5 older, 1 in range -> stops before the last one, COMPLETE


async def test_backfill_ignores_pinned_old_posts_as_evidence(): ...
async def test_backfill_keeps_undated_post_with_unknown_confidence(): ...
async def test_discover_with_pinned_post_can_be_complete(): ...
async def test_slow_feed_is_not_reported_as_exhausted():
    ...
    # next batch appended 2 seconds after scrolling -> its posts are included


async def test_logout_while_scrolling_is_failed():
    ...
    # login form replaces the feed after the first batch -> FAILED / LOGIN_REQUIRED, first batch kept


async def test_empty_feed_is_failed(): ...
```

- [x] **Step 2: Chạy test.** Expected: test mới FAIL.

- [x] **Step 3: Viết code** theo bảng trên. "Hết feed" chỉ được kết luận khi đã chờ đủ `end_wait_ms` mà chiều cao trang và số bài không tăng; kiểm tra mỗi 250 ms để tiếp tục ngay khi có bài. Test không nhằm vào việc chờ thì truyền `end_wait_ms=300`.

- [x] **Step 4: Chạy lại test, ruff, mypy.** Expected: PASS. **Commit** `feat: quét feed với điểm dừng có bằng chứng`.

---

### Task 5: Đọc bình luận của đúng bài

**Files:**
- Create: `core/adapters/browser/facebook/comments.py` (từ CLI)
- Modify: `core/adapters/browser/runtime.py`
- Test: `tests/browser/test_comment_refresh.py` (chép từ CLI), `tests/browser/test_comment_target.py`

**Interfaces:**
- Produces: `refresh_comments(context, permalink, config, on_snapshot, check_active=None) -> ScanOutcome` và `BrowserRuntime.refresh_comments(ref, permalink, config, on_snapshot, check_active=None)`. `ScanOutcome.checkpoint["comments_count"]: int`.

- [x] **Step 1: Chép test của CLI, viết test mới.** Test của CLI mở `file://`; đổi sang `serve` tại permalink có ID khớp với bài trong fixture.

```python
async def test_unreadable_post_is_never_saved():
    ...
    # page without an article and a permalink without an id -> on_snapshot not called,
    # FAILED / POST_NOT_FOUND


async def test_dialog_over_feed_uses_the_permalink_post():
    ...
    # background feed post 111, dialog post 222, permalink .../posts/222/
    # -> snapshot.external_id == "222", comments only from the dialog


async def test_only_background_post_readable_keeps_id_without_content():
    ...
    # only post 111 parses -> external_id == "222", content is None, actor is None


async def test_logged_out_permalink_is_failed(): ...  # FAILED / LOGIN_REQUIRED, no snapshot
async def test_navigation_error_is_failed(): ...  # content and comments outcome both FAILED
```

- [x] **Step 2: Chạy test.** Expected: test mới FAIL.

- [x] **Step 3: Viết code.** ID bài lấy từ permalink bằng `extract_post_id_from_url`; chỉ khi permalink không có ID mới lấy từ bài đọc được. Nếu có hộp thoại chứa bài thì mọi thao tác (đổi bộ lọc, mở thêm, đọc) giới hạn trong hộp thoại đó.

- [x] **Step 4: Chạy lại test, ruff, mypy.** Expected: PASS. **Commit** `feat: đọc bình luận của đúng bài`.

---

### Task 6: Chương trình thử

**Files:**
- Create: `src/fbcrawler/probe/{__init__,__main__,cli,runner,report,scheduler}.py`
- Test: `tests/unit/test_probe_{cli,report,scheduler}.py`, `tests/browser/test_probe_runner.py`

**Interfaces:**
- Consumes: `BrowserRuntime`, `check_session`, `interactive_login`, `scan_feed`, `refresh_comments`.
- Produces:

```python
@dataclass(frozen=True)
class ProbeConfig:
    group_urls: tuple[str, ...]     # 1 to 3
    max_posts: int = 10
    comment_posts: int = 2

@dataclass(frozen=True)
class GroupResult:
    group: str                      # id or slug from the URL
    feed_outcome: str
    feed_stop_reason: str
    posts_seen: int
    posts_with_content: int
    posts_with_time: int
    comment_outcomes: tuple[str, ...]
    comments_seen: int
    seconds: float

@dataclass(frozen=True)
class ProbeRun:
    started_at: str                 # UTC ISO 8601
    session_status: str
    windows_session_id: int | None  # 0 means no desktop
    boot_id: str
    groups: tuple[GroupResult, ...]
    error: str | None = None        # redacted

async def run_probe(paths: Paths, config: ProbeConfig) -> ProbeRun
def append_run(path: Path, run: ProbeRun) -> None        # one JSON line, flushed
def summarize(path: Path) -> str
def create_command(exe: Path, config_path: Path, minutes: int, user: str) -> list[str]
```

Lệnh của `fbcrawler-probe` (argparse, đều nhận `--data <thư mục>`):

| Lệnh | Việc làm |
|---|---|
| `login` | Mở cửa sổ, chờ đăng nhập, in kết quả |
| `run [--group URL ...]` | Crawl một lượt ở chế độ ẩn, ghi thêm vào `probe-runs.jsonl` |
| `install-task --group URL ... [--every-minutes 120]` | Lưu `probe.json`, tạo tác vụ `FacebookCrawlerProbe` |
| `remove-task` | Xóa tác vụ |
| `summary` | In bảng tổng hợp |
| `selftest` | Mở Chromium đi kèm ở chế độ ẩn với một trang tĩnh, thoát 0 nếu đọc được |

- [x] **Step 1: Viết test**

```python
def test_report_has_no_content_or_cookie():
    ...
    # drafts with content "NOIDUNG", author "TENNGUOI", cookie "BIMAT" -> none appear in the JSONL


def test_error_text_is_redacted(): ...
def test_summary_counts_background_runs():
    ...
    # counts total runs, good runs, runs with windows_session_id == 0, and distinct boot_id


def test_task_command_never_contains_a_password():
    ...
    # "/RP" is followed by "*"


def test_task_command_handles_spaces_and_vietnamese():
    ...
    # C:\Dữ liệu crawl\probe.json -> path quoted in /TR, /TR at most 261 characters


def test_install_rejects_more_than_three_groups(): ...
async def test_dead_session_skips_groups():
    ...
    # session_status LOGIN_REQUIRED, groups == ()


async def test_one_failing_group_does_not_stop_the_next(): ...
async def test_logout_in_first_group_skips_the_rest(): ...
```

Một lượt "tốt" khi `session_status == "READY"` và mọi nhóm có `feed_outcome` là `COMPLETE` hoặc `PARTIAL`, `posts_seen > 0`, và ít nhất một kết quả bình luận là `COMPLETE` hoặc `PARTIAL`.

- [x] **Step 2: Chạy test.** Expected: FAIL.

- [x] **Step 3: Viết code.** Đặt stdout và stderr sang UTF-8. Tạo tác vụ bằng `schtasks /Create /SC MINUTE /MO <n> /RU <user> /RP * /F`: Windows tự hỏi mật khẩu, chương trình không nhìn thấy. Lệnh trong `/TR` chỉ gồm exe và `run --config <probe.json>`. `windows_session_id` lấy bằng `ProcessIdToSessionId`, `boot_id` là thời điểm khởi động làm tròn đến phút; ngoài Windows lần lượt là `None` và chuỗi rỗng. Mã thoát của `run`: 0 lượt tốt, 3 không tốt, 1 lỗi chương trình.

- [x] **Step 4: Chạy lại test, ruff, mypy.** Expected: PASS. **Commit** `feat: chương trình thử chạy ngầm`.

---

### Task 7: Đóng gói cho Windows và hướng dẫn thử

**Files:**
- Create: `packaging/probe.spec`, `scripts/build_probe.py`, `.github/workflows/probe.yml`, `docs/thu-nghiem-chay-ngam.md`
- Modify: `README.md`, `docs/van-hanh.md`

**Interfaces:**
- Consumes: `fbcrawler.probe.__main__`, lệnh `selftest`.
- Produces: artifact `fbcrawler-probe-windows` gồm `fbcrawler-probe.exe`, `_internal/` và Chromium.

- [x] **Step 1: Viết `build_probe.py` và spec.** Đặt `PLAYWRIGHT_BROWSERS_PATH=0`, chạy `playwright install --no-shell chromium`, rồi PyInstaller `onedir` có console, tắt UPX. Script dừng với lỗi nếu trong `dist` không có `chrome.exe` (trên Windows), hoặc nếu có thư mục `chromium_headless_shell`.

- [x] **Step 2: Viết `probe.yml`.** Chạy tay và khi PR đụng `packaging/`, `scripts/build_probe.py` hoặc `src/fbcrawler/`. Trên `windows-latest`: build, chép `dist` sang `C:\Thử nghiệm crawl`, xóa biến `PLAYWRIGHT_BROWSERS_PATH`, chạy `fbcrawler-probe.exe selftest`, lưu artifact 14 ngày. Expected: mã thoát 0.

- [x] **Step 3: Viết `docs/thu-nghiem-chay-ngam.md`** cho người vận hành, từng bước bằng PowerShell:
  1. Dùng tài khoản Windows riêng cho crawl, và một tài khoản Facebook chấp nhận được rủi ro bị yêu cầu xác minh.
  2. Giải nén, chạy `selftest`.
  3. `login`, rồi `run` với một nhóm để kiểm tra bằng mắt là số bài hợp lý.
  4. Mở PowerShell bằng quyền quản trị, chạy `install-task`.
  5. **Đăng xuất Windows**, không chỉ ngắt Remote Desktop. Để ít nhất 24 giờ.
  6. Khởi động lại server một lần, không đăng nhập trong ít nhất 4 giờ.
  7. `summary`, gửi lại kết quả, rồi `remove-task`. Nêu rõ thư mục dữ liệu chứa session đăng nhập, không gửi cho ai.

- [x] **Step 4: Ghi tiêu chí kết luận vào cùng tài liệu**

| Kết quả | Kết luận |
|---|---|
| Ít nhất 12 lượt không có màn hình (`windows_session_id = 0`), từ 90% là lượt tốt, có lượt tốt sau khi khởi động lại, session vẫn sẵn sàng | Đạt, viết kế hoạch 2 |
| Session chết ngay lượt đầu sau khi đăng xuất | Không đọc được cookie: xem lại tài khoản và cách lưu mật khẩu của tác vụ |
| Chạy tay tốt, chạy ngầm không tốt | Chế độ không màn hình không dùng được: hỏi chủ dự án về phương án dự phòng ở mục 13.1 của thiết kế |
| Facebook yêu cầu xác minh | Dừng thử, hỏi chủ dự án |

- [x] **Step 5: Cập nhật** `README.md` và bảng workflow. **Commit** `build: đóng gói bản thử cho Windows`.

- [ ] **Step 6: Bàn giao.** Chủ dự án chạy bản thử theo tài liệu. Kế hoạch 2 chỉ bắt đầu sau khi có kết luận.

---

## Các kế hoạch tiếp theo

Mỗi kế hoạch cho ra một phần chạy được, và được viết khi kế hoạch trước đã xong.

| # | Nội dung | Mục trong thiết kế |
|---|---|---|
| 2 | Database, lưu bài và bình luận, chống trùng, file lên MinIO | 4, 5, 8 (file) |
| 3 | Session, nhóm, bộ cấu hình, hàng đợi và worker | 6, 7, 8 |
| 4 | API, khung React, màn hình Session, Nhóm, Lượt chạy | 4, 9, 11 (truy cập) |
| 5 | Tổng quan, báo cáo, Hệ thống, thiết lập lần đầu | 9, 10, 11 |
| 6 | Bộ cài và nghiệm thu trên Windows Server | 11, 12 |
