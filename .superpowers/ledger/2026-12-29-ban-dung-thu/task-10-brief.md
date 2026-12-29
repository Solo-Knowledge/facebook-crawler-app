### Task 10: Giao diện chờ

**Files:**
- Create: `web/src/pending/{features.ts,samples.ts,Pending.tsx,SampleBanner.tsx}`, `web/src/screens/{Overview,Reports}.tsx`, `web/src/screens/pending/{Upcoming,FailedFiles,Backfill,ScheduleDialog,ProfilesDialog,CookieImport,Connections,WindowsTask,WorkerLimits,SetupWizard}.tsx`, `web/src/components/BarChart.tsx`
- Modify: `Nav.tsx` và bốn màn hình ở Task 9
- Test: `tests/ui/test_pending_screens.py`

**Interfaces:**
- Consumes: component và điều hướng ở Task 9.
- Produces: `PENDING: Record<PendingKey, { title: string; where: Route }>` là nơi duy nhất khai báo phần chờ; `<Pending feature={key}>` hiện nhãn "Chưa triển khai", gắn `data-pending={key}` và khóa mọi nút thực hiện, nút lưu, ô nhập bên trong bằng `<fieldset disabled>`; `<SampleBanner />` hiện "Dữ liệu mẫu, không phải kết quả thật".

`PendingKey` và nơi hiện:

| Khóa | Màn hình | Kiểu |
|---|---|---|
| `overview` | Tổng quan: việc cần xử lý, đang chạy, số liệu hôm nay, biểu đồ 7 ngày | Mẫu |
| `cookie-import`, `session-pause` | Session: hộp thoại nhập file hoặc thư mục; nút Tạm dừng | Trống |
| `group-toggle`, `crawl-profiles`, `schedule` | Nhóm: nút Bật/Tắt; hộp thoại bộ cấu hình; hộp thoại lịch và giới hạn | Giá trị mặc định |
| `upcoming`, `failed-files` | Lượt chạy: hai thẻ riêng | Mẫu |
| `backfill` | Lượt chạy: hộp thoại chọn nhóm và khoảng ngày `[từ, đến)` | Trống |
| `reports` | Báo cáo: theo ngày, nhóm, session, vận hành và bộ lọc | Mẫu |
| `connections`, `windows-task`, `disk`, `worker-limits`, `setup-wizard` | Hệ thống | Trống hoặc giá trị mặc định |
| `worker` | Menu: trạng thái chạy ngầm và "Tạm dừng tất cả" | Chỉ có nhãn |

- [ ] **Step 1: Viết test**

```python
async def test_every_pending_feature_is_reachable_and_labelled(...):
    # for each key exported on window.__PENDING__: go to `where`, open its tab or dialog via [data-opens=key]
    # its [data-pending=key] is visible and contains "Chưa triển khai"
async def test_pending_controls_are_disabled_and_send_nothing(...):
    # inside each [data-pending]: every button except [data-close], every input and select is disabled; no non-GET request was sent
async def test_sample_data_is_always_announced(...):
    # overview, reports, upcoming, failed-files: banner visible at the top and after scrolling to the bottom
async def test_no_sample_values_on_live_screens(...):  # names from samples.ts never appear on session, nhom, he-thong
async def test_worker_state_is_not_claimed(...):       # menu shows "Chưa triển khai", not "đang bật"
async def test_app_opens_on_groups(...)
```

- [ ] **Step 2:** `uv run --locked pytest tests/ui/test_pending_screens.py` → FAIL.
- [ ] **Step 3: Viết mã.** Nội dung hộp thoại lịch theo bảng mặc định ở mục 7 của thiết kế chính: bài mới mỗi 2 giờ, hoạt động mỗi 6 giờ, 07:00 đến 23:00, 100 bình luận mỗi bài, tải ảnh và video, 50 bài, 50 lần cuộn, ưu tiên Bình thường. Lấy bài cũ: 1.000 bài, 1.000 lần cuộn, 2 giờ. Giới hạn chạy ngầm: 2 trình duyệt, 10 lượt mỗi giờ mỗi session, giữ nhật ký 90 ngày. Thiết lập lần đầu có 6 bước theo mục 11. Tổng quan theo phương án "việc cần xử lý trước". Trong `samples.ts`, tên nhóm và session bắt đầu bằng "Ví dụ:". Bảng báo cáo ghi rõ mỗi bài tính một lần mỗi ngày.
- [ ] **Step 4:** Chạy cả `tests/ui` → PASS. Chụp và xem lại từng phần chờ ở 1280px và 800px.
- [ ] **Step 5:** Commit `feat: giao diện chờ cho các chức năng chưa triển khai`.

