### Task 8: API và lệnh `fbcrawler-app`

**Files:**
- Create: `api/__init__.py`, `app.py`, `security.py`, `schemas.py`, `operations.py`, `services.py`, `cli.py`, `web_build.py`, `routes/{sessions,groups,runs,system}.py`; `scripts/export_openapi.py`
- Modify: `pyproject.toml` (`fastapi`, `uvicorn`; `httpx` cho test; script `fbcrawler-app = "fbcrawler.api.cli:main"`), `tests/unit/test_boundaries.py`
- Test: `tests/api/__init__.py`, `tests/api/conftest.py`, `tests/api/test_security.py`, `tests/api/test_routes.py`, `tests/unit/test_app_cli.py`

**Interfaces:**
- Produces:
  - `Services` (dataclass chứa các dịch vụ và hàng chờ), `build_services(paths) -> Services`, `create_app(services: Services, token: str, web_dir: Path | None) -> FastAPI`.
  - `ensure_web_built(repo: Path) -> Path` trả về `web/dist`.
  - `scripts/export_openapi.py` ghi `web/openapi.json`, không cần dịch vụ hay thư mục dữ liệu.
  - Các đường dẫn:

| Phương thức | Đường dẫn | Việc |
|---|---|---|
| GET | `/open?token=` | Đặt cookie rồi chuyển về `/#/nhom` |
| GET | `/api/setup` | `{browser, session, group}`: phần nào đã có |
| GET | `/api/sessions` | Danh sách |
| POST | `/api/sessions/login` | Thân `{session_id?}`, trả `Operation` |
| POST | `/api/sessions/{id}/check`, `/api/sessions/{id}/joined-groups` | Trả `Operation` |
| DELETE | `/api/sessions/{id}` | 204 |
| GET, POST | `/api/operations/{id}`, `/api/operations/{id}/cancel` | Xem, hủy |
| GET, POST | `/api/groups` | Danh sách; thêm `{session_id, urls, joined}` |
| POST | `/api/groups/assign`, `/api/groups/remove` | `{group_ids, session_id}`, `{group_ids}` |
| POST | `/api/runs` | `{group_ids}`, trả `{added}` |
| GET | `/api/runs`, `/api/runs/{id}`, `/api/runs/{id}/posts`, `/api/posts/{id}` | Lịch sử và bài |
| GET, POST | `/api/queue`, `/api/queue/stop` | Tiến độ; `{all: bool}` |
| GET, PUT | `/api/system` | Cấu hình và nơi lưu dữ liệu |
| GET, POST | `/api/browsers`, `/api/browsers/test` | Gợi ý; mở thử `{path}`, trả `Operation` |

  - `Operation(id, kind, session_id, status: RUNNING|DONE|FAILED|CANCELLED, message, joined: list[JoinedGroup] | None, complete: bool | None)`.
  - Lỗi luôn là `{"code": str, "message": str}`, `message` tiếng Việt.

- [ ] **Step 1: Viết test bảo mật:** `/api/*` không có cookie hoặc sai mã → 401; `Host: evil.com` → 400; yêu cầu không phải GET với `Origin` khác địa chỉ của app → 403; `/open` sai mã → 401 và không đặt cookie; cookie có `HttpOnly`, `SameSite=Strict`, tên gồm số cổng; mã không xuất hiện trong log.
- [ ] **Step 2: Viết test đường dẫn** với dịch vụ thật trên SQLite tạm và crawler giả: thêm hai URL cùng nhóm → một nhóm; một URL sai trong nhiều URL → 422, nêu đúng URL đó, không thêm nhóm nào; chạy khi chưa chọn trình duyệt → 409 `BROWSER_NOT_SET`; nhóm chưa có session → 409 nêu tên nhóm; xóa session đang bận → 409 `SESSION_BUSY`; đổi `browser_path` → mọi session `UNCHECKED`, đổi giới hạn thì không; giới hạn 0 → 422; xóa nhóm đang chạy hoặc đang chờ → 409; đường dẫn lạ dưới `/api` → 404 dạng JSON.
- [ ] **Step 3: Viết test lệnh:** app thứ hai trên cùng thư mục dữ liệu thoát mã 1, in "App đang chạy" và không ngắt lượt của app thứ nhất; thư mục dữ liệu nằm trong repo → từ chối; `SchemaMismatchError` và `SettingsError` in đường dẫn file và cách xử lý, không in traceback; `ensure_web_built` chạy `npm ci` khi thiếu `node_modules` hoặc file khóa mới hơn, chạy build khi `dist` thiếu hoặc cũ hơn nguồn, không chạy gì khi đã mới, và báo rõ khi máy không có npm.
- [ ] **Step 4:** `uv run --locked pytest tests/api tests/unit/test_app_cli.py` → FAIL.
- [ ] **Step 5: Viết mã.**
  - `fbcrawler-app [--data THƯ_MỤC] [--port SỐ] [--no-browser]`; cổng mặc định 0 (tự chọn). Thư mục mặc định `%LOCALAPPDATA%\FacebookCrawler` hoặc `~/.local/share/facebook-crawler`. Luôn in địa chỉ `/open?token=…`, vì WSL có thể không tự mở được trình duyệt.
  - Thứ tự khởi động: khóa `app.lock` → mở database → `interrupt_unfinished` → `SessionService.start` → nghe cổng. Tắt thì `queue.close()`, hủy thao tác đang chạy, đóng trình duyệt.
  - Tắt access log của uvicorn vì địa chỉ `/open` chứa mã. Tìm npm bằng `shutil.which`, vì trên Windows nó là `npm.cmd`. Build giữ khóa file để hai tiến trình test không build cùng lúc.
  - Mỗi session chỉ có một `Operation` đang chạy. Log ghi vào `logs/app.log`, xoay vòng 5 MB × 5, qua bộ lọc `redaction`.
- [ ] **Step 6:** Chạy lại, thêm test ranh giới `core` không import `api` → PASS. Commit `feat: API và lệnh chạy app`.

