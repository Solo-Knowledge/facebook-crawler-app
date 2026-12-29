# Màn hình thật và bản .exe cho Windows Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the trial into an app opened from `FacebookCrawler.exe` in its own window, with real Overview, Reports, setup, crawl profiles, group/session switches and cookie import.

**Architecture:** The FastAPI app, the in-process `CrawlQueue` and the React UI stay. New data goes in SQLite schema version 2, reached by an automatic upgrade. A new `fbcrawler.desktop` package runs the same server in a thread and shows it in a WebView2 window; PyInstaller packages it with the built web files.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Playwright, React 19 + TypeScript, TanStack Query, pywebview (Windows only), PyInstaller.

**Spec:** `docs/superpowers/specs/2026-12-29-ban-day-du-tren-may-design.md`. This plan is **stage 1 only** (section 4, and the parts of 7 and 8 that name stage 1). It refers to the main design `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md`.

## Global Constraints

- Follow `AGENTS.md`. UI text, messages, README and docs are Vietnamese; code and comments are English.
- `core/domain` imports only the standard library and itself; `core` never imports `fbcrawler.api` or `fbcrawler.desktop`.
- Never put cookies, passwords, tokens or post content in a log, an error message or a test fixture. Fixtures are synthetic.
- The server listens only on `127.0.0.1`; every `/api` call needs the token.
- Days are `Asia/Ho_Chi_Minh` (fixed UTC+7); storage is UTC.
- No figure that does not exist is shown as 0: say "Chưa có lịch", "Chưa triển khai" or "Không tách được theo session".
- No SQLite-only syntax outside `engine.py` and `migrations.py`.
- When a feature becomes real, delete its key from `web/src/pending/features.ts`, its unused samples from `samples.ts`, its file in `screens/pending/`, and its key from `EXPECTED` in `tests/ui/test_pending_screens.py`. A field that belongs to stage 2 or 3 stays visible, locked and labelled.
- After any API change run `uv run --locked python scripts/export_openapi.py` and `npm --prefix web run types`, and commit both generated files.
- Every task ends green on: `uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy`, the tests it names, and, when `web/` changed, `npm --prefix web run build`.
- **Not in this plan:** worker, schedule, Windows task, activity scan, media, backfill, automatic session choice, SQL Server, MinIO, installer, code signing.
- The runner is Linux. Never claim a Windows-only behaviour was checked; list it under `Cần người kiểm tra`.

## Review Focus

- A file from the trial app with real posts, groups and history is opened by the new app: everything is still there and a backup sits next to it (Task 1).
- A post is met at 23:59 and again at 00:01 Vietnam time: it counts on both days, by the right class on each (Task 6).
- A profile is deleted while a **removed** group still points at it, then the group is added back: it crawls with the replacement profile (Task 2).
- An imported cookie file whose cookies have no expiry (`0`) still leaves the session signed in after the browser closes and opens again (Task 5).
- The window is closed, or a second copy is started, while a crawl runs: the person is asked first, and the second copy never marks the running crawl as interrupted (Task 11).

---

### Task 1: Upgrade the SQLite file to version 2

**Files:**
- Create: `src/fbcrawler/core/adapters/database/migrations.py`, `tests/fixtures/database/schema_v1.sql`, `tests/database/test_migrations.py`
- Modify: `src/fbcrawler/core/adapters/database/{engine,models}.py`, `tests/database/test_engine.py`, `src/fbcrawler/api/cli.py`, `src/fbcrawler/api/services.py`

**Interfaces:**
- Produces: `SCHEMA_VERSION = 2`; `MIGRATIONS: dict[int, Callable[[Connection], None]]` (key = version it upgrades from); `class UpgradeError(Exception)` in `engine.py` with a Vietnamese message; model `CrawlProfile` (table `crawl_profiles`: `id` UUID pk, `name` String(120) unique not null, `limits` JSON not null, `is_default` Boolean not null, `created_at` UtcDateTime not null); column `WorkerProfileModel.paused` Boolean not null default false; indexes `ix_post_observations_observed_at`, `ix_comments_first_seen_at`, `ix_posts_first_seen_at`.

- [ ] **Step 1: Freeze version 1.** Before touching `models.py`, write the DDL that `Base.metadata.create_all` emits today (every `CREATE TABLE` and `CREATE INDEX` from `sqlite_master`, ending with `PRAGMA user_version = 1;`) into `schema_v1.sql`.
- [ ] **Step 2: Write failing tests** in `test_migrations.py`, building the old file from `schema_v1.sql` with a group, a target, a run, an attempt, a post, a comment, an observation and a worker profile:

```python
def test_upgrade_keeps_every_row_and_makes_a_backup(v1_file: Path) -> None:
    before = row_counts(v1_file)
    open_database(f"sqlite:///{v1_file}")
    assert user_version(v1_file) == SCHEMA_VERSION == 2
    after = row_counts(v1_file)
    assert {t: after[t] for t in before} == before
    backups = list(v1_file.parent.glob("*.v1-*.bak"))
    assert len(backups) == 1 and user_version(backups[0]) == 1
    assert row_counts(backups[0]) == before

def test_upgraded_schema_equals_a_new_one(v1_file: Path, tmp_path: Path) -> None: ...
    # same tables, and per table the same columns (name, type, notnull, pk) and index names

def test_failed_upgrade_leaves_the_file_as_it_was(v1_file, monkeypatch) -> None: ...
    # MIGRATIONS[1] raises after its first statement: UpgradeError, user_version 1, rows intact

def test_rows_only_in_the_wal_are_in_the_backup(v1_file) -> None: ...
def test_newer_file_is_refused_untouched_and_without_backup(tmp_path) -> None: ...  # user_version 7
def test_opening_a_current_file_makes_no_backup(tmp_path) -> None: ...
```

- [ ] **Step 3: Run** `uv run --locked pytest tests/database/test_migrations.py` and see them fail.
- [ ] **Step 4: Implement.** `open_database` upgrades when `0 < found < SCHEMA_VERSION`: copy with `sqlite3.Connection.backup` to `<file name>.v<found>-<YYYYmmdd-HHMMSS>.bak` in the same folder, then run all migrations and the `user_version` change in **one** `BEGIN IMMEDIATE` transaction. If the backup cannot be written, do not upgrade. A file with tables and version 0, or a version above ours, still raises `SchemaMismatchError`; its message for a newer file says the file belongs to a newer app and to install that one. `UpgradeError` names the file, the kind of error and the backup path, never the SQL. `cli._run` prints it like `SchemaMismatchError`.
- [ ] **Step 5:** Update `test_engine.py` (version is 2). Run `uv run --locked pytest tests/database tests/unit/test_app_cli.py`; expect PASS. Commit `feat: tự nâng cấp file SQLite cũ, có sao lưu`.

### Task 2: Crawl profiles in core and API

**Files:**
- Create: `src/fbcrawler/core/adapters/database/profiles.py`, `src/fbcrawler/api/routes/profiles.py`, `tests/database/test_profiles.py`, `tests/api/test_profiles.py`
- Modify: `core/adapters/database/targets.py`, `core/application/queue.py`, `api/{app,services,schemas}.py`, `api/routes/{groups,system}.py`, `tests/unit/test_queue.py`, `tests/api/test_routes.py`, `web/src/screens/System.tsx`

**Interfaces:**
- Consumes: `CrawlProfile` (Task 1), `CrawlLimits`.
- Produces:

```python
@dataclass(frozen=True)
class ProfileView:
    id: UUID; name: str; limits: CrawlLimits; is_default: bool; group_count: int

class ProfileNameError(Exception): ...     # empty or already used (case-insensitive)
class ProfileInUseError(Exception): ...    # groups use it and no replacement was given
class DefaultProfileError(Exception): ...  # the default profile cannot be deleted

class ProfileRepository:
    async def ensure_default(self, limits: CrawlLimits) -> None
    async def list(self) -> list[ProfileView]          # default first, then by name
    async def create(self, name: str, limits: CrawlLimits) -> UUID
    async def update(self, profile_id: UUID, name: str, limits: CrawlLimits) -> None  # LookupError
    async def delete(self, profile_id: UUID, replacement: UUID | None) -> None
    async def limits_of(self, target_id: UUID) -> CrawlLimits  # own, else profile, else default
```

  `Target` gains `enabled: bool`, `profile_id: UUID | None` (None = default) and `own_limits: CrawlLimits | None`. `TargetRepository` gains `set_profile(target_ids, profile_id: UUID)` and `set_own_limits(target_ids, limits: CrawlLimits)`; each clears the other. Both live in `crawl_targets.config` under `profile_id` and `own_limits`, next to `session_id`. `CrawlQueue.__init__` takes `limits_of: Callable[[UUID], Awaitable[CrawlLimits]]` after `profile_dir`.

- [ ] **Step 1: Write failing repository tests:**

```python
async def test_default_profile_starts_from_the_saved_limits(database) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits(max_posts=12))
    await repo.ensure_default(CrawlLimits(max_posts=99))  # only the first call counts
    [only] = await repo.list()
    assert (only.name, only.is_default, only.limits.max_posts) == ("Mặc định", True, 12)

async def test_editing_a_profile_changes_every_group_that_uses_it(...) -> None: ...
async def test_own_limits_win_until_a_profile_is_chosen_again(...) -> None: ...
async def test_changing_session_keeps_the_profile(...) -> None: ...
async def test_profile_in_use_needs_a_replacement(...) -> None: ...      # ProfileInUseError
async def test_removed_group_follows_the_replacement(...) -> None:
    # assign P to group; remove group; delete P with replacement Q; add group back
    assert await repo.limits_of(target_id) == limits_q
async def test_default_cannot_be_deleted_and_names_are_unique(...) -> None: ...
```

  `group_count` and "in use" count only groups that are not removed; a deletion rewrites removed groups too (to the replacement, or to the default when none was given).
- [ ] **Step 2:** Run them (fail), implement, run again (pass).
- [ ] **Step 3: Queue.** Test in `test_queue.py`: two waiting groups get their own limits, and limits changed while a group waits apply to it. The crawler still receives `CrawlLimits`; a failure of `limits_of` halts the queue the way a settings failure does. `build_services` wires `profiles.limits_of`; `Services.profiles` is added; `Services.start()` calls `ensure_default(settings.load().limits)` first.
- [ ] **Step 4: API.** Failing tests, then code. `LimitsBody` is unchanged. Turning comments off is stored as `comment_posts = 0`; there is no separate flag.

| Call | Body → result | Errors |
|---|---|---|
| `GET /profiles` | → `list[ProfileOut]` (`id, name, limits, is_default, group_count`) | |
| `POST /profiles` | `ProfileBody{name, limits}` → `ProfileOut` | 409 `PROFILE_NAME` |
| `PUT /profiles/{id}` | `ProfileBody` → `ProfileOut` | 404 `PROFILE_NOT_FOUND`, 409 `PROFILE_NAME` |
| `DELETE /profiles/{id}?replacement=` | → 204 | 404, 409 `PROFILE_IN_USE`, 409 `PROFILE_DEFAULT` |
| `POST /groups/config` | `{group_ids, profile_id?, limits?}` → 204 | 422 `CONFIG_CHOICE` unless exactly one is given; 404 |

  `GroupOut` gains `enabled`, `profile_id`, `profile_name`, `own_limits`. Remove `limits` from `SystemOut` and `SystemUpdate`; `PUT /system` must keep `AppSettings.limits` in the file, because it seeds the default profile.
- [ ] **Step 5:** Drop the limits block from `System.tsx` and point to "Bộ cấu hình" on the Nhóm screen, so the web build stays green. Regenerate the API files. Run `uv run --locked pytest tests/unit tests/database tests/api tests/ui`; commit `feat: bộ cấu hình crawl cho từng nhóm`.

### Task 3: Turn groups off and pause sessions

**Files:**
- Modify: `core/adapters/database/{targets,accounts}.py`, `core/application/{queue,sessions}.py`, `api/schemas.py`, `api/routes/{groups,sessions,runs}.py`
- Test: `tests/database/test_targets.py`, `tests/database/test_accounts.py`, `tests/unit/test_queue.py`, `tests/api/test_routes.py`

**Interfaces:**
- Produces: `TargetRepository.set_enabled(target_ids, enabled: bool)`; `AccountRepository.set_paused(session_id, paused: bool)` and `SessionStatus.paused: bool = False`; `SessionView.paused`; `SessionService.set_paused(session_id, paused)`; `CrawlQueue.discard(target_ids: Collection[UUID]) -> int` (waiting groups only, never the running one); `SessionOut.paused`; `POST /groups/enabled {group_ids, enabled}` → 204; `POST /sessions/{id}/paused {paused}` → 204.

- [ ] **Step 1: Write failing tests:** a paused session keeps its login status through `set_status`, `reset_all`, `sync` and a new login; check and login still work while paused; `POST /runs` with a disabled group gives 409 `GROUP_DISABLED`, with a paused session 409 `SESSION_PAUSED`, each naming the groups and queueing nothing; disabling a waiting group, or pausing its session, takes it out of the queue; the group that already runs is not stopped; adding a removed group back enables it.
- [ ] **Step 2:** Run (fail), implement, run (pass). Regenerate the API files.
- [ ] **Step 3:** Commit `feat: bật tắt nhóm và tạm dừng session`.

### Task 4: Screens for profiles, groups and sessions

**Files:**
- Create: `web/src/screens/dialogs/ProfilesDialog.tsx`, `web/src/screens/dialogs/GroupConfig.tsx`, `web/src/components/LimitsFields.tsx`, `tests/ui/test_group_settings.py`
- Modify: `web/src/screens/{Groups,Sessions}.tsx`, `web/src/screens/pending/ScheduleDialog.tsx`, `web/src/api/queries.ts`, `web/src/pending/features.ts`, `tests/ui/test_pending_screens.py`
- Delete: `web/src/screens/pending/ProfilesDialog.tsx`

**Interfaces:**
- Consumes: Tasks 2 and 3 endpoints.
- Produces: `LimitsFields({ value: Limits, onChange })`, with checkbox "Đọc bình luận" (off = `comment_posts` 0; on again = 20) and the time shown in minutes, stored in seconds; hook `useProfiles()`.

Sketch of the group list:

```
[Chạy ngay] [Bật] [Tắt] [Cấu hình] [Đổi session] [Xóa nhóm]        [Bộ cấu hình] [Đặt lịch] [Thêm nhóm]
□ Nhóm                Session                  Cấu hình        Bài   Mốc     Trạng thái
□ Việc làm IT         session-01               Mặc định        120   14:02   Rảnh
□ Chợ đồ cũ           session-02 (tạm dừng)    Tự đặt riêng     40   …       Đã tắt
```

- [ ] **Step 1: Write failing UI tests:** create a profile, give it to two selected groups and see its name on both rows; edit it once and see the new values in both; "Tự đặt riêng" for one group; delete a used profile only after choosing a replacement; turn a group off, see "Đã tắt", and see the API message when running it; pause a session, see "Tạm dừng" beside its login status, resume it. Every API error is shown in the dialog.
- [ ] **Step 2:** Implement. `ScheduleDialog` keeps only stage 2 and 3 fields (intervals, hours, stop refreshing after 30 days, priority, media, backfill) and its button becomes "Đặt lịch". Remove keys `crawl-profiles`, `group-toggle`, `session-pause`.
- [ ] **Step 3:** Run `npm --prefix web run build` and `uv run --locked pytest tests/ui`; commit `feat: màn hình bộ cấu hình, bật tắt nhóm, tạm dừng session`.

### Task 5: Import cookies

**Files:**
- Create: `web/src/screens/dialogs/CookieImport.tsx`, `tests/browser/test_cookie_import.py`, `tests/ui/test_cookie_import.py`
- Modify: `core/adapters/browser/cookies.py`, `core/application/sessions.py`, `api/{schemas,operations}.py`, `api/routes/sessions.py`, `web/src/screens/Sessions.tsx`, `web/src/pending/features.ts`, `tests/unit/test_cookies.py`, `tests/api/test_routes.py`
- Delete: `web/src/screens/pending/CookieImport.tsx`

**Interfaces:**
- Produces:

```python
def parse_netscape(text: str, now: datetime | None = None) -> list[dict[str, object]]
def facebook_cookies(cookies: list[dict[str, object]], now: datetime) -> list[dict[str, object]]
    # only facebook.com and its subdomains; a cookie without expiry gets now + 365 days,
    # because Chromium drops session cookies when it closes

@dataclass(frozen=True)
class ImportOutcome:
    ok: bool; session_id: UUID | None; message: str

SessionService.import_cookies(self, text: str) -> ImportOutcome
```

  `POST /sessions/import-cookies {files: [{name, content}]}` → `Operation` with key `cookie-import`; 1 to 50 files, each at most 1 MB. `Operation.imports: list[ImportedOut{file, ok, message}] | None`, also on `Outcome`.

- [ ] **Step 1: Write failing tests:**

```python
async def test_import_makes_a_ready_session_that_survives_reopening(env, monkeypatch) -> None: ...
    # expiry column is 0; reopen the profile and find c_user in the context
async def test_known_account_is_updated_only_when_the_cookies_work(...) -> None: ...
    # LOGIN_REQUIRED, CHALLENGED and unreachable: browser_dir and status of the session unchanged
async def test_lookalike_domains_are_dropped(...) -> None: ...  # facebook.com.evil.test, notfacebook.com
async def test_failed_import_leaves_no_staging_folder(...) -> None: ...
async def test_no_cookie_value_reaches_log_or_message(...) -> None: ...
```

  API: one bad file among three gives two good results and one bad one; the operation is DONE when at least one worked, FAILED otherwise; no cookie content in any response.
- [ ] **Step 2:** Implement. Parse, require `c_user` and `xs`, open a staging folder headless as `login()` does (share that code), add the cookies, `check_session`, close, then `adopt`, `sync`, status READY, `sweep`. Files go one after another. `read_netscape(path)` stays as a thin wrapper. Messages: "Đã nhập session-03", "Đã cập nhật session-01", "File không có cookie Facebook dùng được", "Cookie đã hết hạn hoặc bị từ chối", "Facebook yêu cầu xác minh tài khoản", "Không tải được Facebook; chưa lưu gì".
- [ ] **Step 3: Screen.** Two pickers, "Chọn file" (`multiple`) and "Chọn thư mục" (`webkitdirectory`, only `.txt`), file content read in the page, a result line per file, and "App không giữ bản sao file cookie". The content is dropped from page state once sent. Remove key `cookie-import`.
- [ ] **Step 4:** Run `uv run --locked pytest tests/unit/test_cookies.py tests/browser/test_cookie_import.py tests/browser/test_session_service.py tests/api tests/ui`; commit `feat: nhập cookie từ file hoặc thư mục`.

### Task 6: Report figures

**Files:**
- Create: `src/fbcrawler/core/domain/report_days.py`, `src/fbcrawler/core/adapters/database/reports.py`, `src/fbcrawler/api/routes/reports.py`, `tests/unit/test_report_days.py`, `tests/database/test_reports.py`, `tests/api/test_reports.py`
- Modify: `api/{app,schemas,services}.py`

**Interfaces:**
- Produces:

```python
VIETNAM: timezone                                   # UTC+7
def day_of(moment: datetime) -> date
def bounds(start: date, end: date) -> tuple[datetime, datetime]   # [start 00:00, end+1 00:00) in UTC

@dataclass(frozen=True)
class PostCounts:
    new: int; changed: int; unchanged: int; total: int; comments_new: int | None
@dataclass(frozen=True)
class DayRow: day: date; counts: PostCounts
@dataclass(frozen=True)
class GroupRow: target_id: UUID; name: str; removed: bool; counts: PostCounts
@dataclass(frozen=True)
class SessionRow: session_id: UUID; name: str; group_count: int; counts: PostCounts
@dataclass(frozen=True)
class RunFigures:
    runs: int; feed: dict[str, int]; comments: dict[str, int]   # keyed by RunResult value
    average_seconds: int | None; top_reason: str | None
@dataclass(frozen=True)
class Report:
    days: list[DayRow]; groups: list[GroupRow]; sessions: list[SessionRow]
    figures: RunFigures; previous: RunFigures

class ReportRepository:
    async def report(self, start: date, end: date, target_id: UUID | None = None,
                     session_id: UUID | None = None) -> Report
    async def options(self) -> tuple[list[tuple[UUID, str, bool]], list[tuple[UUID, str]]]
```

  Rules the tests pin:
  - A post counts once per day and scope, by the best class seen that day: NEW, then CHANGED, then UNCHANGED (`post_observations.content_change`, `observed_at`). Filters apply before this choice.
  - `total` = posts whose `first_seen_at` is before the end of the row's day (group and session rows: end of the period). With a session filter, and in session rows: distinct posts that session observed before that time.
  - `comments_new` = comments by `first_seen_at`; `None` whenever the scope is a session.
  - Session = `crawl_attempts.profile_reference`; its name comes from the newest run's `summary["session_name"]`; the all-zero id is left out. A row appears when the group or session has an observation or a run in the period, also when it was removed.
  - `figures` counts runs by `started_at`. `feed` uses the DISCOVER attempt, `comments` the COMMENTS attempt; running ones are left out. `average_seconds` covers finished runs except INTERRUPTED. `top_reason` is the most frequent DISCOVER reason. `previous` is the same number of days right before `start`.

- [ ] **Step 1: Write failing tests.** Insert rows with fixed times, no clock. At least: 16:59Z and 17:01Z on the same UTC date fall on two Vietnam days and count on both; three observations in one day count once as NEW; group and session filters; removed group and deleted session still listed; two sessions that met the same post; days without data are present with zeros and the right `total`; previous period. Also one test that builds about 200 random observations (fixed seed) and compares `days` with a naive Python count written in the test.
- [ ] **Step 2:** Run (fail), implement with period-bounded queries and no query per post, run (pass).
- [ ] **Step 3: API.** `GET /reports?start&end&group_id&session_id` (`group_id` is the target id) → `ReportOut`, mirroring the dataclasses, with `top_reason_text`, `late_runs: null`, `files_new: null`; 422 `BAD_PERIOD` when `end < start` or the period exceeds 366 days. `GET /reports/options` → `{groups: [{id, name, removed}], sessions: [{id, name}]}`. Add `Services.reports`. Regenerate the API files.
- [ ] **Step 4:** Run `uv run --locked pytest tests/unit/test_report_days.py tests/database tests/api`; commit `feat: số liệu báo cáo`.

### Task 7: Reports screen

**Files:**
- Modify: `web/src/screens/Reports.tsx` (split parts into `web/src/screens/reports/` if it passes 250 lines), `web/src/api/queries.ts`, `web/src/format.ts`, `web/src/pending/{features,samples}.ts`, `tests/ui/test_pending_screens.py`
- Create: `tests/ui/test_reports.py`

- [ ] **Step 1: Write failing UI tests** over seeded data: the default is the last 7 Vietnam days including today; the four tables show the seeded figures; filters by group and session change them; a removed group is still selectable, marked "(đã xóa)"; with a session filter new comments say "Không tách được theo session"; late runs say "Chưa có lịch" and files "Chưa triển khai"; no data shows "Chưa có dữ liệu trong khoảng này"; an API error is shown.
- [ ] **Step 2:** Implement with the tables that exist now. Percentages are of COMPLETE + PARTIAL + FAILED, "—" when that is 0; first, stopped and interrupted runs have rows of their own, and comment results one row. Keep the sentence "Mỗi bài tính một lần mỗi ngày, theo thứ tự mới, có thay đổi, không đổi. Số của nhiều ngày là tổng các ngày." and add "Một bài có thể được nhiều session gặp, nên tổng các session có thể lớn hơn tổng chung." Refetch when the queue changes. Remove key `reports` and the unused samples.
- [ ] **Step 3:** Build, run `uv run --locked pytest tests/ui`, commit `feat: màn hình Báo cáo dùng số liệu thật`.

### Task 8: Overview

**Files:**
- Create: `src/fbcrawler/core/application/overview.py`, `src/fbcrawler/core/adapters/disk.py`, `src/fbcrawler/api/routes/overview.py`, `tests/unit/test_overview.py`, `tests/api/test_overview.py`, `tests/ui/test_overview.py`
- Modify: `core/adapters/database/runs.py`, `api/{app,schemas}.py`, `web/src/screens/Overview.tsx`, `web/src/App.tsx`, `web/src/api/queries.ts`, `web/src/pending/{features,samples}.ts`, `tests/ui/{test_pending_screens,test_live_screens}.py`

**Interfaces:**
- Consumes: `ReportRepository`, `SessionView`, `Target`, `RunView`.
- Produces:

```python
LOW_DISK_BYTES = 1_000_000_000
@dataclass(frozen=True)
class Attention:
    code: str; subject: str; detail: str; target_id: UUID | None = None
def attention(*, browser_path: str | None, halted_reason: str | None, sessions: Sequence[SessionView],
              targets: Sequence[Target], latest: Mapping[UUID, RunView], free_bytes: int) -> list[Attention]
RunRepository.latest_finished(self) -> dict[UUID, RunView]   # newest finished run per target
def free_bytes(folder: Path) -> int
```

  `GET /overview` → `{attention, today: PostCountsOut, week: list[DayRowOut]}` (7 days ending today).

| Code, in this order | When | Button |
|---|---|---|
| `BROWSER_NOT_SET` | no browser path | "Chọn trình duyệt" → he-thong |
| `BROWSER_FAILED` | queue halted, or the latest run of an enabled group ended `BROWSER_FAILED`; one item in all | "Mở Hệ thống" → he-thong |
| `SESSION_LOGIN`, `SESSION_CHALLENGED` | session not paused with that status; detail says how many enabled groups use it | "Đăng nhập" / "Xác minh" → session |
| `GROUP_NO_SESSION` | enabled group without a session that exists | "Chọn session" → nhom |
| `RUN_FAILED` | latest finished run of an enabled group has a FAILED feed step, unless its reason is `LOGIN_REQUIRED`, `CHALLENGED`, `SESSION_MISSING` or `BROWSER_FAILED` | "Xem lượt chạy" → luot-chay/<run id> |
| `DISK_LOW` | `free_bytes < LOW_DISK_BYTES` | "Mở Hệ thống" → he-thong |

  For `RUN_FAILED`, `target_id` carries the run id.

- [ ] **Step 1: Write failing unit tests** for each row, for disabled, removed and paused ones being silent, and for each item disappearing once its cause is gone.
- [ ] **Step 2:** Implement core and API; test that `today` equals the report for today.
- [ ] **Step 3: Screen.** Order: Cần xử lý (n), Đang chạy, Số liệu hôm nay, Bài mới trong 7 ngày. "Không có việc cần xử lý" only after a successful answer, never while loading or on error. Running comes from `useQueue()`, with a stop button. Poll `/overview` every 10 seconds. UI tests: a problem appears, its button goes to the right screen, it disappears when solved; figures match the seed.
- [ ] **Step 4: Landing.** `/open` redirects to `/#/`. In the page an empty route means `tong-quan` when `/setup` says all three are done, else `nhom` (Task 10 changes that one). Remove key `overview`; replace `test_app_opens_on_groups` by both cases.
- [ ] **Step 5:** Build, run `uv run --locked pytest tests/unit tests/api tests/ui`, commit `feat: màn hình Tổng quan`.

### Task 9: Disk, logs and connections on the System screen

**Files:**
- Create: `src/fbcrawler/core/config/logs.py`, `tests/unit/test_logs.py`, `tests/ui/test_system.py`
- Modify: `core/adapters/disk.py`, `core/config/settings.py`, `api/cli.py`, `api/schemas.py`, `api/routes/system.py`, `web/src/screens/System.tsx`, `web/src/screens/pending/WorkerLimits.tsx`, `web/src/pending/features.ts`, `tests/ui/test_pending_screens.py`
- Delete: `web/src/screens/pending/{Disk,Connections}.tsx`

**Interfaces:**
- Produces: `AppSettings.log_days: int = 90` (1 to 3650; absent in old files = 90); `start_logging(folder: Path, days: int) -> logging.Handler`, `stop_logging(handler)`, `prune_logs(folder: Path, days: int, now: datetime) -> int` in `logs.py`, moved out of `cli.py`; `used_bytes(folder: Path) -> int`; `GET /system/disk` → `{free_bytes, total_bytes, used_bytes}`; `POST /system/open-logs` → 204 or 409 `OPEN_FAILED`; `SystemOut.log_days` and `SystemUpdate.log_days`.

- [ ] **Step 1: Write failing tests:** the log rolls over at midnight to `app.log.YYYY-MM-DD` with `RedactionFilter` still on; `prune_logs` removes only `app.log.*` files older than the limit and never `app.log` or another file; saving fewer days prunes at once; `used_bytes` survives a file that vanishes while it counts and does not follow links; old settings files load; the browser and the headed option still save.
- [ ] **Step 2:** Implement: `TimedRotatingFileHandler(when="midnight", backupCount=days)` plus `prune_logs` at start and on save. The folder is opened with `os.startfile` on Windows, else `xdg-open`, never through a shell.
- [ ] **Step 3: Screen.** Disk shows free space and the space the app uses, with "Đọc lại". Logs: number of days and "Mở thư mục nhật ký". Connections become one line: "Kết nối SQL Server, PostgreSQL và MinIO: dành cho bản chạy trên server." `WorkerLimits` loses its log field. Remove keys `disk` and `connections`.
- [ ] **Step 4:** Build, run `uv run --locked pytest tests/unit tests/api tests/ui`, commit `feat: ổ đĩa và nhật ký ở màn hình Hệ thống`.

### Task 10: First-time setup

**Files:**
- Create: `web/src/screens/Setup.tsx`, `web/src/components/BrowserPicker.tsx`, `tests/ui/test_setup.py`
- Modify: `web/src/App.tsx`, `web/src/route.ts`, `web/src/screens/{System,Groups,Sessions}.tsx`, `web/src/screens/dialogs/AddGroups.tsx`, `api/routes/sessions.py`, `api/schemas.py`, `core/config/settings.py`, `api/routes/system.py`, `web/src/pending/features.ts`, `tests/ui/{test_pending_screens,test_live_screens}.py`
- Delete: `web/src/screens/pending/SetupWizard.tsx`

**Interfaces:**
- Produces: route `thiet-lap`; `BrowserPicker({ onSaved })`, taken out of `System.tsx` and used by both; `AppSettings.tested_browser: str | None`, set to the path when `/browsers/test` succeeds; `SetupOut` = `{browser, session, group, run}`.

| Step | Done when |
|---|---|
| 1. Trình duyệt | a path is saved and `tested_browser` equals it |
| 2. Session | at least one session is READY |
| 3. Nhóm | at least one group |
| 4. Chạy thử | some finished run has a feed step FIRST, COMPLETE or PARTIAL |

- [ ] **Step 1: Write failing tests:** a new app opens on `#/thiet-lap`; each step unlocks after the one before; saving a path without a successful test does not finish step 1; a failed trial run shows its reason and does not finish step 4; "Để sau" goes to Nhóm; after all four a reload opens Tổng quan; the button in Hệ thống opens it again; a trial user who already has all of this lands on Tổng quan without passing the setup. For that last case, step 1 also counts as done when a finished run already read posts.
- [ ] **Step 2:** Implement, reusing the login, cookie import and add-group dialogs. Step 4 runs one chosen group with the default profile and links to its run. The landing rule of Task 8 now sends an unfinished app to `thiet-lap`. Remove key `setup-wizard`.
- [ ] **Step 3:** Build, run `uv run --locked pytest tests/api tests/ui`, commit `feat: thiết lập lần đầu`.

### Task 11: The app in its own window

**Files:**
- Create: `src/fbcrawler/api/server.py`, `src/fbcrawler/desktop/{__init__,__main__,app,shell,windows}.py`, `tests/unit/test_desktop.py`, `tests/unit/test_server.py`
- Modify: `src/fbcrawler/api/cli.py`, `pyproject.toml`, `uv.lock`, `core/adapters/browser/installed.py`, `web/src/App.tsx`, `src/fbcrawler/api/security.py`

**Interfaces:**
- Produces:

```python
class AppServer:                       # server.py: runs the API in a thread with its own asyncio.run
    def __init__(self, services: Services, token: str, web_dir: Path) -> None
    def start(self, port: int = 0, timeout: float = 60) -> str   # the /open address; ServerStartError
    def stop(self, timeout: float = 60) -> None                  # lifespan shutdown closes services
    def is_working(self) -> bool       # queue current or waiting, or an operation running

class Shell(Protocol):                 # shell.py
    def message(self, text: str) -> None
    def confirm(self, text: str) -> bool
    def focus_running(self) -> bool
    def has_window_support(self) -> bool
    def show(self, url: str, may_close: Callable[[], bool]) -> None   # blocks until closed
    def open_browser(self, url: str) -> None

def run(argv: Sequence[str], shell: Shell) -> int      # app.py
class WindowsShell: ...                                # windows.py, imported only on Windows
TITLE = "Facebook Crawler"
```

- [ ] **Step 1: Write failing tests** with a fake `Shell`:
  - normal start shows the address, and closing stops the server and frees `app.lock`;
  - while a crawl runs, `may_close` asks "Đang crawl. Đóng app sẽ dừng lượt đang chạy; bài đã đọc vẫn được giữ. Đóng app?"; "no" keeps it, "yes" ends the run as STOPPED with its saved posts kept;
  - a second start with the same data folder calls `focus_running`, returns 0, and leaves the unfinished run of the first untouched;
  - when nothing can be focused, the message says the app already runs elsewhere, and the code is 1;
  - damaged settings, a failed upgrade, a newer database file and a server that cannot start each give `message(...)` with the same text the command prints, and code 1;
  - without window support: a message explains WebView2 is missing, the default browser opens, and a blocking message "App đang chạy trong trình duyệt. Bấm OK để tắt app." ends the app after the same question about a running crawl;
  - everything works with `sys.stdout` and `sys.stderr` set to `None`.
- [ ] **Step 2:** Implement `run`. Keep `fbcrawler-app` behaving as it does (its tests pass unchanged); share what both need instead of copying it.
- [ ] **Step 3:** Implement `WindowsShell`. Add `pywebview>=6,<7; sys_platform == 'win32'` (6.2.1 is the newest on PyPI; its online docs already describe 7, so check names against the installed package) and the script `fbcrawler-desktop = "fbcrawler.desktop.app:main"` under `[project.gui-scripts]`; `main` on another system says to use `fbcrawler-app`. Read the pywebview docs through Context7 first. Decisions: `gui="edgechromium"` (6.x may otherwise fall back to the old MSHTML engine), `private_mode=True`, window 1280×800, minimum 900×600; `events.closing` returns `may_close()`; messages use `MessageBoxW` through `ctypes`, because pywebview dialogs cannot run inside `closing`; `focus_running` uses `FindWindowW(None, TITLE)`, `ShowWindow(SW_RESTORE)`, `SetForegroundWindow`; WebView2 is found through the `pv` value of EdgeUpdate client `{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` (HKLM, HKLM WOW6432Node, HKCU; empty or `0.0.0.0` = missing). Add a mypy override for `webview`.
- [ ] **Step 4:** Every `subprocess` call of the app that can run on Windows passes `CREATE_NO_WINDOW`, so no console flashes. Texts that say "cửa sổ lệnh" now also fit the window: "Mất kết nối với app. Hãy mở lại app."; the 401 message: "Thiếu hoặc sai mã truy cập; hãy mở lại app". Links to Facebook must open in the default browser, not in the app window.
- [ ] **Step 5:** Run `uv lock` and `uv sync --locked --all-groups`, then `uv run --locked pytest tests/unit tests/api tests/ui`; commit `feat: app chạy trong cửa sổ riêng`.

### Task 12: Build FacebookCrawler.exe

**Files:**
- Create: `packaging/app.spec`, `scripts/build_app.py`, `src/fbcrawler/desktop/selftest.py`, `.github/workflows/app.yml`, `tests/unit/test_build_app.py`, `tests/unit/test_selftest.py`
- Modify: `src/fbcrawler/desktop/app.py`, `scripts/build_probe.py` (only to share helpers)

**Interfaces:**
- Produces: `bundled_web() -> Path | None` (`<sys._MEIPASS>/web/dist` when frozen); option `--selftest REPORT_FILE [--browser PATH]`, which writes one line per check, `Đạt: ...` or `Lỗi: ...`, and exits 0 or 1; `dist/FacebookCrawler/FacebookCrawler[.exe]`.

- [ ] **Step 1: Write failing tests.** `check_dist(dist, windows)` names a missing program, a missing `_internal/web/dist/index.html`, a missing Playwright driver and any bundled `.local-browsers`. The self-test passes against a real server on Linux, reports a missing page as an error, and leaves no process and no lock behind.
- [ ] **Step 2: Implement.** `build_app.py` builds the web files, runs PyInstaller and `check_dist`. Spec: `name="FacebookCrawler"`, `console=False`, the icon, `web/dist` and `tzdata` as data. **Filter `.local-browsers` out of the collected files:** `build_probe.py` installs Chromium inside the Playwright package, so it would slip in. When frozen, the app never calls npm and refuses a data folder inside its own program folder.
- [ ] **Step 3: Self-test checks:** open the database in the given `--data`; get `/open`, `/` and `/api/setup` over HTTP; start and stop the Playwright driver; on Windows open the window, wait for `loaded` at most 60 seconds, close it; with `--browser`, run `try_browser(path)`.
- [ ] **Step 4: Workflow `App`** on `windows-latest`: by hand, and on pull requests touching `packaging/**`, `scripts/build_app.py`, `src/fbcrawler/**`, `web/**`, `pyproject.toml`, `uv.lock` or itself. Copy the build to `C:\Thử app crawl`, take Node.js, uv and Python out of `PATH`, start the program with `Start-Process -Wait -PassThru` (it has no console) using `--data "C:\Dữ liệu app"`, `--selftest` and the Edge path of the machine, print the report and fail on a non-zero code. Then check no `FacebookCrawler`, `node` or automated browser process started by it is left. Upload artifact `FacebookCrawler-windows` for 14 days.
- [ ] **Step 5:** Run `uv run --locked --all-groups python scripts/build_app.py` and the built program's `--selftest` on Linux; both must succeed. Run `uv run --locked pytest tests/unit`. Commit `feat: build FacebookCrawler.exe`.

### Task 13: Documentation and final checks

**Files:**
- Modify: `README.md`, `AGENTS.md`, `docs/dung-thu.md`, `docs/van-hanh.md`

- [ ] **Step 1:** Rewrite `docs/dung-thu.md` for the `.exe`: download `FacebookCrawler-windows` from Actions → App, unpack the whole folder to a fixed local place, the SmartScreen warning and "More info → Run anyway" only for a file from the project page, the setup steps, the real-Facebook comparison (keep its table and privacy rules), how to compare Tổng quan and Báo cáo with the runs, and how to update (close the app, replace the program folder; data stays in `%LOCALAPPDATA%\FacebookCrawler`, the database is upgraded with a backup). Say plainly that closing the app stops the crawl and that nothing runs on a schedule yet.
- [ ] **Step 2:** Update README (status, running from source, building), `AGENTS.md` (commands, layout, `desktop`, migrations: raise `SCHEMA_VERSION` and add a migration and a frozen fixture for every schema change) and `docs/van-hanh.md` (workflow `App`).
- [ ] **Step 3:** Run everything: `uv run --locked pytest`, ruff, format, mypy, `npm --prefix web run build`; regenerate the API files and expect `git diff --exit-code -- web/openapi.json web/src/api/schema.d.ts` clean. `PENDING` must hold exactly `schedule`, `upcoming`, `failed-files`, `backfill`, `windows-task`, `worker-limits`, `worker`.
- [ ] **Step 4:** Take screenshots of every screen and dialog at 1280 px and 900 px and look at each one; fix overlaps and cut text.
- [ ] **Step 5:** Record under `Cần người kiểm tra`: the `App` workflow and the Windows CI jobs on the pull request; the real window, SmartScreen, second start and close question on Windows; an upgrade of the owner's trial data; the five real-Facebook steps, which must pass before stage 2. Commit `docs: hướng dẫn bản .exe`.
