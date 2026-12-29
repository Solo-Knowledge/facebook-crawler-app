### Task 5: Cấu hình và session

**Files:**
- Create: `core/config/settings.py`, `core/adapters/session_store.py`, `core/adapters/database/accounts.py`, `core/application/__init__.py`, `core/application/sessions.py`
- Test: `tests/unit/test_settings.py`, `tests/unit/test_session_store.py`, `tests/browser/test_session_service.py`

**Interfaces:**
- Consumes: `BrowserRuntime` (Task 1, 2), `TargetRepository` (Task 4), `interactive_login`, `check_session`.
- Produces:
  - `CrawlLimits(max_posts=50, max_scrolls=50, max_comments_per_post=100, comment_posts=20, step_seconds=900)`; `AppSettings(database_url: str, browser_path: str | None = None, headed_crawl: bool = False, limits: CrawlLimits)`; mọi giới hạn phải ≥ 1, riêng `comment_posts` ≥ 0.
  - `SettingsStore(paths)`: `load() -> AppSettings`, `save(settings)`; `SettingsError` khi file hỏng.
  - `SessionStore(paths)`: `list() -> list[StoredSession]`, `get(id)`, `adopt(account_id: str, browser_dir: Path) -> StoredSession`, `delete(id)`, `sweep()`. `StoredSession(id: UUID, name: str, account_id: str, browser_dir: str)`.
  - `AccountRepository(factory, device_id: str)`: `sync(sessions)`, `set_status(session_id, status, checked_at)`, `statuses() -> dict[UUID, SessionStatus]`, `reset_all()`; `SessionStatus(status: str, checked_at: datetime | None)`, `status` là `READY`, `LOGIN_REQUIRED`, `CHALLENGED` hoặc `UNCHECKED`.
  - `SessionService(paths, runtime, store, accounts, targets)`: `start()`, `list() -> list[SessionView]`, `login(session_id: UUID | None = None) -> LoginOutcome`, `check(session_id) -> SessionCheck`, `joined_groups(session_id) -> JoinedGroups`, `delete(session_id)`, `profile(session_id) -> Profile`, `record(session_id, status: str)`. `LoginOutcome(status, session_id, message)`, `JoinedGroups(groups, complete: bool, message)`. `SessionView(id, name, account_id, status, checked_at, group_count)`.

- [ ] **Step 1: Viết test**
  - Cấu hình: chưa có file → mặc định với `sqlite:///<base>/fbcrawler.db`; lưu rồi đọc lại giống nhau; file hỏng → `SettingsError` và file còn nguyên; giới hạn 0 → `ValueError`.
  - Kho session: tên tự đặt `session-01`, `session-02`, không dùng lại tên đang có; file mô tả chỉ có đúng các khóa `id`, `name`, `account_id`, `browser_dir`; `sweep` xóa thư mục trình duyệt không còn ai trỏ tới nhưng bỏ qua thư mục đang khóa.
  - Dịch vụ, dùng trang giả và thay `interactive_login`:

```python
async def test_new_login_becomes_a_ready_session(...)
async def test_closing_the_window_leaves_no_session_and_no_folder(...)
async def test_same_account_updates_the_existing_session(...):
    first = await service.login()
    await targets.add([GROUP], first.session_id)
    again = await service.login()
    assert again.session_id == first.session_id
    assert [s.group_count for s in await service.list()] == [1]
async def test_login_again_with_another_account_keeps_both(...)
    # login(session_id=A) but account B signs in: A keeps its groups and becomes LOGIN_REQUIRED,
    # B is a new READY session, and the message says so
async def test_unreachable_does_not_change_the_status(...)
async def test_checkpoint_is_recorded(...)                    # CHALLENGED
async def test_busy_session_cannot_be_opened_or_deleted(...)  # SessionBusyError, folder still there
async def test_delete_keeps_groups_without_a_session(...)
async def test_sessions_on_disk_appear_in_a_new_database(...) # start() on an empty file: UNCHECKED
```

- [ ] **Step 2:** Chạy ba file test → FAIL.
- [ ] **Step 3: Viết mã.** Bố cục trên máy: `profiles/<id>/session.json` và `profiles/<id>/<browser_dir>/`. Đăng nhập tài khoản mới thì mở thư mục mới; chỉ sau `READY` và khi trình duyệt đã đóng mới đổi `browser_dir` sang thư mục đó. Đăng nhập lại một session thì mở chính thư mục của nó, để Facebook nhận ra thiết bị cũ và để xử lý xác minh; nếu là tài khoản khác thì chuyển thư mục đó thành session mới, còn session cũ nhận một thư mục trống và trạng thái `LOGIN_REQUIRED`. File ghi qua file tạm rồi `os.replace`. `rename_known` được gọi sau khi quét nhóm.
- [ ] **Step 4:** Chạy lại → PASS. Commit `feat: cấu hình và quản lý session`.

