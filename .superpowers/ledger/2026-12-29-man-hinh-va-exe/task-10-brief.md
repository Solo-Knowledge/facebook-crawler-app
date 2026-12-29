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

