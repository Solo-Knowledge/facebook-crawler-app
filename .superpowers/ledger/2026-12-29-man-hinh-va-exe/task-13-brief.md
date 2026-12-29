### Task 13: Documentation and final checks

**Files:**
- Modify: `README.md`, `AGENTS.md`, `docs/dung-thu.md`, `docs/van-hanh.md`

- [ ] **Step 1:** Rewrite `docs/dung-thu.md` for the `.exe`: download `FacebookCrawler-windows` from Actions → App, unpack the whole folder to a fixed local place, the SmartScreen warning and "More info → Run anyway" only for a file from the project page, the setup steps, the real-Facebook comparison (keep its table and privacy rules), how to compare Tổng quan and Báo cáo with the runs, and how to update (close the app, replace the program folder; data stays in `%LOCALAPPDATA%\FacebookCrawler`, the database is upgraded with a backup). Say plainly that closing the app stops the crawl and that nothing runs on a schedule yet.
- [ ] **Step 2:** Update README (status, running from source, building), `AGENTS.md` (commands, layout, `desktop`, migrations: raise `SCHEMA_VERSION` and add a migration and a frozen fixture for every schema change) and `docs/van-hanh.md` (workflow `App`).
- [ ] **Step 3:** Run everything: `uv run --locked pytest`, ruff, format, mypy, `npm --prefix web run build`; regenerate the API files and expect `git diff --exit-code -- web/openapi.json web/src/api/schema.d.ts` clean. `PENDING` must hold exactly `schedule`, `upcoming`, `failed-files`, `backfill`, `windows-task`, `worker-limits`, `worker`.
- [ ] **Step 4:** Take screenshots of every screen and dialog at 1280 px and 900 px and look at each one; fix overlaps and cut text.
- [ ] **Step 5:** Record under `Cần người kiểm tra`: the `App` workflow and the Windows CI jobs on the pull request; the real window, SmartScreen, second start and close question on Windows; an upgrade of the owner's trial data; the five real-Facebook steps, which must pass before stage 2. Commit `docs: hướng dẫn bản .exe`.
