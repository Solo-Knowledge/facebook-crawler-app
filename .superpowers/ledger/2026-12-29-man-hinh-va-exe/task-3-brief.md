### Task 3: Turn groups off and pause sessions

**Files:**
- Modify: `core/adapters/database/{targets,accounts}.py`, `core/application/{queue,sessions}.py`, `api/schemas.py`, `api/routes/{groups,sessions,runs}.py`
- Test: `tests/database/test_targets.py`, `tests/database/test_accounts.py`, `tests/unit/test_queue.py`, `tests/api/test_routes.py`

**Interfaces:**
- Produces: `TargetRepository.set_enabled(target_ids, enabled: bool)`; `AccountRepository.set_paused(session_id, paused: bool)` and `SessionStatus.paused: bool = False`; `SessionView.paused`; `SessionService.set_paused(session_id, paused)`; `CrawlQueue.discard(target_ids: Collection[UUID]) -> int` (waiting groups only, never the running one); `SessionOut.paused`; `POST /groups/enabled {group_ids, enabled}` → 204; `POST /sessions/{id}/paused {paused}` → 204.

- [ ] **Step 1: Write failing tests:** a paused session keeps its login status through `set_status`, `reset_all`, `sync` and a new login; check and login still work while paused; `POST /runs` with a disabled group gives 409 `GROUP_DISABLED`, with a paused session 409 `SESSION_PAUSED`, each naming the groups and queueing nothing; disabling a waiting group, or pausing its session, takes it out of the queue; the group that already runs is not stopped; adding a removed group back enables it.
- [ ] **Step 2:** Run (fail), implement, run (pass). Regenerate the API files.
- [ ] **Step 3:** Commit `feat: bật tắt nhóm và tạm dừng session`.

