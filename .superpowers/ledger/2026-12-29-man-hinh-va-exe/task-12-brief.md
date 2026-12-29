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

