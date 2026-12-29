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

