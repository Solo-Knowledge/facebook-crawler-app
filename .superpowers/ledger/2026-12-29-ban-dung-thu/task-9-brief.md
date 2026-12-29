### Task 9: Giao diện chạy thật

**Files:**
- Create: `web/package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `index.html`, `web/openapi.json`, `web/src/{main,App}.tsx`, `styles.css`, `format.ts`, `route.ts`, `api/{schema.d.ts,client.ts,queries.ts}`, `components/{Nav,Table,Dialog,Tag,Tabs,Confirm}.tsx`, `screens/{Sessions,Groups,Runs,RunDetail,System}.tsx`, `screens/dialogs/{AddGroups,AssignSession}.tsx`
- Test: `tests/ui/__init__.py`, `tests/ui/conftest.py`, `tests/ui/test_live_screens.py`

**Interfaces:**
- Consumes: API ở Task 8.
- Produces: `useRoute(): [Route, (to: Route) => void]` theo hash với `tong-quan`, `session`, `nhom`, `luot-chay`, `luot-chay/<id>`, `bao-cao`, `he-thong`; `Tabs`, `Dialog`, `Table`, `Tag` cho Task 10; fixture `app_page` (trang đã mở qua `/open`, server thật trong luồng riêng, crawler giả điều khiển được).

- [ ] **Step 1: Dựng khung.** Script npm: `types` (openapi-typescript từ `openapi.json` ra `src/api/schema.d.ts`), `check` (`tsc --noEmit`), `build` (`tsc --noEmit && vite build`). `client.ts` là lớp mỏng trên `fetch`, kiểu lấy từ `schema.d.ts`, lỗi thành `ApiError(code, message)`. Không dùng thư viện điều hướng hay bộ component. Chạy `npm run build` → tạo `web/dist`.
- [ ] **Step 2: Viết test giao diện**

```python
async def test_first_open_shows_the_next_step(...)     # "Chọn trình duyệt" → "Đăng nhập tài khoản" → "Thêm nhóm"
async def test_add_groups_by_url_and_run(...):
    # paste two URLs, pick session-01, select both, "Chạy ngay"; progress "32/50" appears within 3 s; the second shows "Đang chờ"
async def test_add_from_joined_groups_says_when_the_list_is_incomplete(...)
async def test_reload_keeps_the_running_crawl_on_screen(...)
async def test_stop_current_and_stop_all(...)
async def test_run_detail(...):   # result, reason, "Cần chú ý", posts; opening a post shows its comments with replies indented
async def test_post_text_is_not_run_as_html(...):      # content "<img src=x onerror=window.hacked=1>" is shown literally
async def test_delete_session_asks_first(...)
async def test_browser_test_failure_shows_the_message(...)
async def test_server_gone_is_shown(...)               # "Mất kết nối với app" once the server stops
async def test_no_console_errors_on_any_screen(...)
```

- [ ] **Step 3:** `uv run --locked pytest tests/ui` → FAIL.
- [ ] **Step 4: Viết các màn hình** theo mục 5 của thiết kế. Màu, khoảng cách, bảng, nhãn và menu lấy từ bản phác thảo:
  - Biến màu: `--bg:#eef1f3; --panel:#fff; --ink:#17242b; --mute:#576870; --line:#d5dde1; --accent:#0b6170; --accent-soft:#dcedef; --ok:#23704a; --ok-bg:#e1f1e8; --warn:#875200; --warn-bg:#fbeed3; --bad:#a92f26; --bad-bg:#fae4e1`.
  - Chữ `14px/1.5 "Segoe UI", system-ui, sans-serif`; menu trái rộng 200px, dưới 900px chuyển lên trên; khung bo 8px, nút bo 6px.
  - Hàng chờ và thao tác đang chạy hỏi lại mỗi 2 giây; các danh sách tải lại khi hàng chờ đổi. Hộp thoại dùng `<dialog>`; mọi nút và ô nhập có nhãn đọc được; liên kết Facebook mở thẻ mới với `rel="noreferrer"`.
  - Đăng nhập hiện "Cửa sổ trình duyệt đã mở, hãy đăng nhập ở đó" kèm nút Hủy.
- [ ] **Step 5:** `npm --prefix web run build && uv run --locked pytest tests/ui` → PASS. Mở app thật với dữ liệu tạm, chụp từng màn hình ở 1280px và 800px và xem lại bằng mắt.
- [ ] **Step 6:** Commit `feat: giao diện Session, Nhóm, Lượt chạy, Hệ thống`.

