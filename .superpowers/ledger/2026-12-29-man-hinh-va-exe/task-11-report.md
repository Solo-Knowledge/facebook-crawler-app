# Task 11 report: the app in its own window

Status: DONE (Linux-verified; Windows-only parts written but NOT run, see below)
Commit: 1715b42 `feat: app chạy trong cửa sổ riêng` (branch man-hinh-va-exe, not pushed)

## What was built

- `src/fbcrawler/api/server.py`: shared server pieces (`bind_loopback` on 127.0.0.1 only,
  `build_server` with access log off and lifespan on, `port_message`, `failed_start_message`,
  `open_address`) and `AppServer` (thread + own `asyncio.run`, daemon thread). `start` returns
  the `/open?token=` address or raises `ServerStartError` after closing the services (bind
  failure: closes them directly; startup failure: the thread closes them because the lifespan
  never reached its shutdown). `stop` sets `should_exit`, joins, then `force_exit`. `is_working`
  = queue current or waiting, or any busy operation key.
- `src/fbcrawler/api/cli.py`: shared `StartError`, `data_folder`, `check_data_folder`,
  `open_app` (web build + `build_services`, mapping WebBuild/Settings/Schema/Unsupported/Upgrade
  errors to `StartError(str(error))`). `main`/`_run`/`_serve` use them and the server helpers;
  printed texts are unchanged. `tests/unit/test_app_cli.py` is unchanged and passes.
- `src/fbcrawler/desktop/`: `shell.py` (`Shell` Protocol, `TITLE`, pure `usable_webview2`),
  `app.py` (`run(argv, shell)`, `main`), `windows.py` (`WindowsShell`), `__main__.py`.
  Order in `run`: parse args -> refuse data folder in repo -> **take `app.lock`** -> only then
  `open_app` (migrations) and the server (lifespan `interrupt_unfinished`). Lock held by another
  process: `focus_running()` -> 0, else message "App đang chạy với thư mục dữ liệu ... ở nơi
  khác ..." -> 1. `may_close` = `not is_working() or confirm(CLOSE_QUESTION)`.
  No window support: WebView2 message, `open_browser`, then loop of the blocking message
  "App đang chạy trong trình duyệt. Bấm OK để tắt app." until `may_close()`.
- `src/fbcrawler/core/adapters/console.py`: `no_window()` = `0x08000000` on win32, else 0;
  used by `web_build._run` (npm) and `installed.browser_version`.
- Texts: 401 -> "Thiếu hoặc sai mã truy cập; hãy mở lại app"; banner -> "Mất kết nối với app.
  Hãy mở lại app."
- `web/src/App.tsx`: a document click handler opens links to another origin that lack
  `target="_blank"` with `window.open(..., "_blank", "noopener,noreferrer")`; together with
  pywebview's `OPEN_EXTERNAL_LINKS_IN_BROWSER = True` every Facebook link opens in the default
  browser (the existing Facebook links already use `target="_blank"`).
- `pyproject.toml`: `pywebview>=6,<7; sys_platform == 'win32'`, `[project.gui-scripts]
  fbcrawler-desktop`, mypy override for `webview`/`webview.*`; `uv lock` added pywebview 6.2.1
  (+ pythonnet, proxy-tools etc., win32 only); `uv sync --locked --all-groups` OK.
- `tests/unit/test_boundaries.py`: core also never imports `fbcrawler.desktop` or `webview`.

## TDD evidence

- `test_server.py`: RED `ModuleNotFoundError: fbcrawler.api.server` -> GREEN 6 passed.
- `test_desktop.py`: RED `fbcrawler.desktop.app` missing -> GREEN 15 passed. Mutation check:
  calling `open_app` before `lock.acquire()` makes both second-copy tests fail.
- no-window flag tests: RED (no `console` module / no `no_window` attr) -> GREEN 3 passed.
- 401 text (`tests/api/test_security.py`): RED (old text) -> GREEN.
- UI (`tests/ui/test_live_screens.py`): banner text and new
  `test_links_to_other_sites_open_outside_the_app`: RED (old text; no popup) -> GREEN.
- `usable_webview2` parametrised test was written right after the helper (not seen RED).

Desktop tests cover: normal start (address shown, `/open` gives 303, lock held during, closing
idle asks nothing, server gone and lock free after); crawl running: "no" keeps the window,
"yes" ends the run STOPPED with its post kept; second copy focuses -> 0 with the first's
unfinished run untouched and the data never opened; nothing to focus -> message, 1; damaged
settings, newer database, failed upgrade each give exactly the text `fbcrawler-app` prints
(compared against `cli.main` stderr); port in use and failing lifespan startup give the
command's texts; data folder in repo; bad argument; no WebView2 path (exact call sequence:
message, browser, OK/no/OK/yes, run STOPPED); window failure falls back to the browser;
`sys.stdout`/`sys.stderr` = None; `main` on Linux points to `fbcrawler-app`.

## Verification

- `uv run --locked pytest tests/unit tests/api`: 458 passed. `tests/ui`: 59 passed.
  desktop+server+app_cli run 3 times under xdist: 50 passed each.
- `ruff check .`, `ruff format --check .`, `mypy` (Linux): clean.
- `mypy --platform win32`: clean, and it does check `windows.py` (an injected type error was
  reported). On Linux `windows.py` is skipped by the module-level
  `assert sys.platform == "win32"`; `main` keeps the Windows branch inside
  `if sys.platform == "win32":` for the same reason.
- pywebview names were checked against the real 6.2.1 wheel source (downloaded, read only):
  `create_window(title, url, width, height, min_size)`, `start(gui="edgechromium",
  private_mode=True)`, `settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"]`, `window.events.closing`
  (lock event; a handler returning False cancels the close in winforms `on_closing`), event
  handlers with zero parameters are called without arguments. Context7 was not available.

## NOT verified (Windows only, never run)

- `WindowsShell` as a whole: the pywebview window, WebView2/edgechromium start, `closing`
  behaviour, `private_mode`, sizes; `MessageBoxW` flags; `FindWindowW`/`IsIconic`/`ShowWindow`/
  `SetForegroundWindow` (Windows foreground rules may block focusing from the second process);
  the registry lookup of WebView2 `pv`; `webbrowser.open` from a GUI process.
- That `CREATE_NO_WINDOW` really hides the npm console under `pythonw`/gui-script, and that
  the gui-script entry point starts correctly.
- That a `target="_blank"` / `window.open` link inside WebView2 reaches the default browser.

## Decisions where the brief was silent

- `fbcrawler-desktop` accepts `--data` and `--port` (no `--no-browser`); argparse errors become
  a message box ("Tham số không hợp lệ: ...") instead of a silent exit.
- The close question is the brief's crawl text, asked whenever `is_working()` is true, also
  when only an operation (login, check, scan) runs.
- `focus_running` restores only a minimised window (`IsIconic` then `SW_RESTORE`), because
  `SW_RESTORE` would un-maximise a maximised window.
- Message boxes have no owner window and use `MB_TOPMOST | MB_SETFOREGROUND`; the confirm
  defaults to "No" (`MB_DEFBUTTON2`) so Enter does not stop a crawl.
- If `shell.show` raises, the app logs the kind, says so and falls back to the browser path.
- `main` on Windows catches any unexpected exception and shows its kind in a message box.
- If a `may_close` call itself fails inside pywebview's `closing`, the kind is logged and the
  window closes (otherwise it could never be closed).
- The no-window helper lives in `core/adapters/console.py` (core must not import the api).
- The probe (`fbcrawler.probe`, `scripts/build_probe.py`) was left alone: it is a separate
  console program whose children share its console; `disk.open_folder` uses `os.startfile` on
  Windows and `xdg-open` only elsewhere.

## Concerns

- `FindWindowW(None, TITLE)` matches any window titled "Facebook Crawler", including a copy
  opened with another data folder; a second copy for folder A could focus folder B's window.
- `is_working` reads queue/operation state from the GUI thread without a lock (values are
  replaced whole, so at worst stale).
- `web_build`'s npm failure text still says "xem thông báo ở trên", which has no meaning in
  the window (npm output goes nowhere there); relevant only when running from source.
- Uvicorn's own "Application startup failed" log line includes the exception traceback in
  `app.log` (same as before this task for `fbcrawler-app`).
- `stop()` gives up after its timeout; the daemon thread then dies with the process, so a
  hung browser close could leave a run open until the next start marks it interrupted.
