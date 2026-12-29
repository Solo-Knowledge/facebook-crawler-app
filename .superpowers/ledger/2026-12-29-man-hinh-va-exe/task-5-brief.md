### Task 5: Import cookies

**Files:**
- Create: `web/src/screens/dialogs/CookieImport.tsx`, `tests/browser/test_cookie_import.py`, `tests/ui/test_cookie_import.py`
- Modify: `core/adapters/browser/cookies.py`, `core/application/sessions.py`, `api/{schemas,operations}.py`, `api/routes/sessions.py`, `web/src/screens/Sessions.tsx`, `web/src/pending/features.ts`, `tests/unit/test_cookies.py`, `tests/api/test_routes.py`
- Delete: `web/src/screens/pending/CookieImport.tsx`

**Interfaces:**
- Produces:

```python
def parse_netscape(text: str, now: datetime | None = None) -> list[dict[str, object]]
def facebook_cookies(cookies: list[dict[str, object]], now: datetime) -> list[dict[str, object]]
    # only facebook.com and its subdomains; a cookie without expiry gets now + 365 days,
    # because Chromium drops session cookies when it closes

@dataclass(frozen=True)
class ImportOutcome:
    ok: bool; session_id: UUID | None; message: str

SessionService.import_cookies(self, text: str) -> ImportOutcome
```

  `POST /sessions/import-cookies {files: [{name, content}]}` → `Operation` with key `cookie-import`; 1 to 50 files, each at most 1 MB. `Operation.imports: list[ImportedOut{file, ok, message}] | None`, also on `Outcome`.

- [ ] **Step 1: Write failing tests:**

```python
async def test_import_makes_a_ready_session_that_survives_reopening(env, monkeypatch) -> None: ...
    # expiry column is 0; reopen the profile and find c_user in the context
async def test_known_account_is_updated_only_when_the_cookies_work(...) -> None: ...
    # LOGIN_REQUIRED, CHALLENGED and unreachable: browser_dir and status of the session unchanged
async def test_lookalike_domains_are_dropped(...) -> None: ...  # facebook.com.evil.test, notfacebook.com
async def test_failed_import_leaves_no_staging_folder(...) -> None: ...
async def test_no_cookie_value_reaches_log_or_message(...) -> None: ...
```

  API: one bad file among three gives two good results and one bad one; the operation is DONE when at least one worked, FAILED otherwise; no cookie content in any response.
- [ ] **Step 2:** Implement. Parse, require `c_user` and `xs`, open a staging folder headless as `login()` does (share that code), add the cookies, `check_session`, close, then `adopt`, `sync`, status READY, `sweep`. Files go one after another. `read_netscape(path)` stays as a thin wrapper. Messages: "Đã nhập session-03", "Đã cập nhật session-01", "File không có cookie Facebook dùng được", "Cookie đã hết hạn hoặc bị từ chối", "Facebook yêu cầu xác minh tài khoản", "Không tải được Facebook; chưa lưu gì".
- [ ] **Step 3: Screen.** Two pickers, "Chọn file" (`multiple`) and "Chọn thư mục" (`webkitdirectory`, only `.txt`), file content read in the page, a result line per file, and "App không giữ bản sao file cookie". The content is dropped from page state once sent. Remove key `cookie-import`.
- [ ] **Step 4:** Run `uv run --locked pytest tests/unit/test_cookies.py tests/browser/test_cookie_import.py tests/browser/test_session_service.py tests/api tests/ui`; commit `feat: nhập cookie từ file hoặc thư mục`.

