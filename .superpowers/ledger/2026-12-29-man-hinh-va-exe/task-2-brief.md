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

