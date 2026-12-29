### Task 11: CI, tài liệu và bàn giao

**Files:**
- Modify: `.github/workflows/ci.yml`, `.github/actions/plan-runner-setup/action.yml`, `.gitignore` (nếu cần), `README.md`, `AGENTS.md`, `docs/van-hanh.md`
- Create: `docs/dung-thu.md`

- [ ] **Step 1: CI.** Thêm `web/**` vào cả hai danh sách `paths`. Job `web` (Ubuntu): `setup-node` theo `.nvmrc`, `npm ci`, sinh lại `openapi.json` và `schema.d.ts` rồi `git diff --exit-code`, `npm run build`. Job `unit` chạy thêm `tests/database tests/api`; job `browser` cài Node và chạy thêm `tests/ui`; cả hai trên Ubuntu và Windows. Thêm Node vào bước chuẩn bị của plan-runner.
- [ ] **Step 2: Viết `docs/dung-thu.md`** cho chủ dự án: cài và chạy trên WSL và Windows, chọn trình duyệt, 6 bước đối chiếu ở mục 9 của thiết kế dưới dạng bảng để điền, cách gửi lại lỗi mà không gửi thư mục dữ liệu, cảnh báo nên dùng tài khoản phụ, và hạn chế về ID nhóm ở đầu kế hoạch này.
- [ ] **Step 3:** Cập nhật `README.md` (trạng thái, lệnh `uv run --locked fbcrawler-app`, cần Node.js 24), `AGENTS.md` (cấu trúc, lệnh, quy tắc giao diện chờ: làm xong chức năng thì xóa khóa trong `features.ts` và dữ liệu mẫu) và `docs/van-hanh.md` (bảng workflow).
- [ ] **Step 4: Kiểm tra toàn bộ**

```bash
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
npm --prefix web run build && uv run --locked pytest
```

  Kết quả mong đợi: tất cả đạt. Sau đó chạy `fbcrawler-app` với thư mục tạm, chọn Chrome trên máy và bấm "Mở thử" → báo mở được ở cả hai chế độ.
- [ ] **Step 5:** Commit `docs: hướng dẫn dùng thử; ci: kiểm tra giao diện`.
- [ ] **Step 6: Bàn giao.** Chủ dự án làm 6 bước đối chiếu với Facebook thật. Không được báo phần này đã đạt khi chưa có kết quả của họ.
