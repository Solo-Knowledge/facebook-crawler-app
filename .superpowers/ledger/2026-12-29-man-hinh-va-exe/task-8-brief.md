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

