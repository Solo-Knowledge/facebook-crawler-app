### Task 1: Mở trình duyệt theo đường dẫn

**Files:**
- Create: `core/adapters/browser/installed.py`, `core/adapters/browser/process.py` (dưới `src/fbcrawler/`, các task sau cũng vậy)
- Modify: `core/adapters/browser/runtime.py`, `pyproject.toml` (thêm `psutil`, kiểu `types-psutil`), `AGENTS.md`
- Test: `tests/browser/test_browser_path.py`, `tests/unit/test_installed.py`

**Interfaces:**
- Produces:
  - `BrowserRuntime(paths: Paths, browser_path: Callable[[], str | None] | None = None)`. Bỏ trống thì giữ `channel="chromium"` như hiện nay; có thì đọc lại đường dẫn ở mỗi lần `open` và dùng `executable_path`.
  - `class BrowserLaunchError(Exception)` trong `installed.py`, thuộc tính `path: str | None`, `browser_version: str | None`, `supported_version: str`, `reason: str`; `str()` là câu tiếng Việt.
  - `find_browsers() -> list[InstalledBrowser]` với `InstalledBrowser(name: str, path: str, version: str | None)`.
  - `browser_version(path: Path) -> str | None`, `supported_version() -> str`.
  - `async try_browser(path: str) -> None`: mở và chạy một phép tính trên trang trống, có cửa sổ rồi ẩn, trong thư mục tạm; lỗi thì raise `BrowserLaunchError`.
  - `kill_browsers(profile_dir: Path) -> int` trong `process.py`: tắt mọi tiến trình có `--user-data-dir` đúng bằng thư mục đó cùng tiến trình con, trả về số tiến trình.

- [ ] **Step 1: Viết test**

```python
async def test_opens_the_configured_browser_in_both_modes(tmp_path, chromium_path):
    for headed in (False, True):
        runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
        ref = await runtime.open(make_profile(), headed)
        assert launched_with()["executable_path"] == chromium_path
        assert "channel" not in launched_with()
        await runtime.close(ref)

@pytest.mark.parametrize("path", [None, "/khong/co/chrome"])
async def test_bad_path_is_a_browser_error_and_frees_the_profile(tmp_path, path):
    with pytest.raises(BrowserLaunchError) as caught:
        await runtime.open(profile)
    assert caught.value.path == path
    assert_lock_free(tmp_path, profile)

async def test_a_program_that_is_not_a_browser_is_a_browser_error(...)  # sys.executable
async def test_busy_profile_is_still_session_busy(...)                   # SessionBusyError, not BrowserLaunchError
async def test_kill_browsers_ends_only_that_profile(...)
    # two open profiles; kill the first; first process count 0, second still evaluates 1 + 1
async def test_closing_after_a_kill_frees_the_lock(...)
def test_message_names_path_versions_and_possible_cause():
    text = str(BrowserLaunchError("/x/chrome", "120.0.1.2", "161.0.8219.4", "Không khởi động được"))
    assert all(part in text for part in ("/x/chrome", "120.0.1.2", "161.0.8219.4", "có thể"))
```

`chromium_path` lấy từ `playwright.chromium.executable_path`; `launched_with()` bọc `BrowserType.launch_persistent_context` như `real_launch` trong `test_runtime.py`. Test có cửa sổ bỏ qua khi Linux không có `DISPLAY`.

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_browser_path.py tests/unit/test_installed.py` → FAIL vì thiếu module.
- [ ] **Step 3: Viết mã.** Danh sách nơi tìm trình duyệt lấy từ `CLI/adapters/browser/system_browsers.py`, bỏ phần macOS và biến môi trường, thêm Chromium của Playwright nếu file tồn tại. Phiên bản: trên Windows đọc tên thư mục dạng `1.2.3.4` cạnh file chạy (`chrome.exe --version` mở cửa sổ thật nên không dùng); trên Linux chạy `--version`, tối đa 5 giây. `supported_version()` đọc `browserVersion` của `chromium` trong `playwright/driver/package/browsers.json`. Lỗi nêu nguyên nhân có thể là lệch phiên bản, không khẳng định.
- [ ] **Step 4:** Chạy lại hai file test và `tests/browser/test_runtime.py` → PASS.
- [ ] **Step 5:** Sửa quy tắc trình duyệt trong `AGENTS.md`: app dùng đường dẫn đã cấu hình, chỉ `probe` dùng `channel="chromium"`. Commit `feat: mở trình duyệt theo đường dẫn cấu hình`.

