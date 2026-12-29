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

