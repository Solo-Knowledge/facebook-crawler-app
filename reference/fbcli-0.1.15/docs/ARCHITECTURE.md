# Kiến trúc hệ thống: Facebook Crawler CLI

Tài liệu mô tả kiến trúc tổng thể, mô hình phân lớp, cơ chế phân tách bất đồng bộ và kiến trúc client phi trạng thái (stateless local).

---

## 1. Mô hình phân lớp tổng thể

Hệ thống được thiết kế theo nguyên lý Clean Architecture, chia tách ranh giới rõ ràng giữa các tầng:

```
+-----------------------------------------------------------------------+
|                              CLI Layer                                |
|  - Typer entrypoints (app.py, commands/)                              |
|  - Validation tham số, Rich Console UI, xuất JSON                     |
|  - Không chứa SQL query, không chứa retry nghiệp vụ                   |
+-----------------------------------------------------------------------+
                                   |
                                   v (gọi)
+-----------------------------------------------------------------------+
|                          Application Layer                            |
|  - Use Case Services (crawling, profiles, groups, runs, transfers)    |
|  - Định nghĩa Interfaces / Protocols (ports.py)                       |
|  - Điều phối luồng nghiệp vụ qua abstraction, không import adapter    |
+-----------------------------------------------------------------------+
        |                                                   |
        v (sử dụng)                                         v (triển khai cổng)
+-------------------------------+   +-----------------------------------+
|         Domain Layer          |   |          Adapters Layer           |
| - Pure models, DTOs, entities |   | - Database: PostgreSQL, SQLite,   |
| - Rules, outcomes, errors     |   |   SQL Server (SQLAlchemy sync)    |
| - Không phụ thuộc framework   |   | - Browser: Playwright (async)     |
|   ngoài (Typer, MinIO, SQL)   |   | - Storage: MinIO SDK (sync)       |
|                               |   | - Runtime: Locks, Process control |
+-------------------------------+   +-----------------------------------+
                                                      ^
                                                      | (ráp phụ thuộc)
+-----------------------------------------------------+-----------------+
|                       Bootstrap (Composition Root)                    |
|  - Đọc cấu hình (.env, biến môi trường)                              |
|  - Khởi tạo kết nối DB, client MinIO, browser runtime                 |
|  - Cung cấp adapter cụ thể cho Application Service theo capability    |
+-----------------------------------------------------------------------+
```

### Ranh giới các tầng

1. **`fbcli.cli`**:
   - Nhận lệnh từ người dùng, parse tham số và kiểm tra đầu vào.
   - Gọi Application Service tương ứng và hiển thị kết quả bằng bảng Rich hoặc định dạng JSON.
   - Tuyệt đối không giữ SQLAlchemy Session, không viết truy vấn SQL trực tiếp.

2. **`fbcli.application`**:
   - Trung tâm điều phối các ca sử dụng (Use Cases).
   - Chỉ phụ thuộc vào các giao diện trừu tượng (`ports.py`).
   - Định đoạt phạm vi Transaction (Unit of Work). Không phụ thuộc trực tiếp vào Playwright hay SQLAlchemy engine.

3. **`fbcli.domain`**:
   - Chứa thực thể thuần túy (Entities, Value Objects, DTOs, Enums, Domain Errors).
   - Độc lập hoàn toàn, không import bất kỳ thư viện bên ngoài nào (không Typer, SQLAlchemy, Playwright, MinIO).

4. **`fbcli.adapters`**:
   - Triển khai cụ thể các cổng kết nối ngoại vi.
   - Quản lý driver trình duyệt (Playwright), kết nối cơ sở dữ liệu (PostgreSQL, SQL Server, SQLite), lưu trữ object (MinIO SDK) và cơ chế khóa file/process.

5. **`fbcli.bootstrap`**:
   - Điểm cấu hình phụ thuộc duy nhất (Composition Root).
   - Ráp nối adapters cụ thể vào application services dựa theo yêu cầu của từng lệnh CLI.

---

## 2. Mô hình phân tách Async và Sync

Hệ thống kết hợp giữa tự động hóa trình duyệt bất đồng bộ và truy xuất dữ liệu/lưu trữ đồng bộ:

```
+---------------------------------------------------------------------------+
|                              TIẾN TRÌNH CLI                               |
|                                                                           |
|  [Luồng chính: Async Event Loop]                                          |
|         |                                                                 |
|         +---> Playwright Browser Runtime (Async)                          |
|         |     - Điều khiển Chromium, tải feed, scroll trang                |
|         |     - Trích xuất DOM posts, comments, attachments               |
|         |                                                                 |
|         +---> Application Orchestrator                                    |
|               |                                                           |
|               | (Đẩy tác vụ I/O qua Bounded ThreadPoolExecutor)           |
|               v                                                           |
|  [Thread Pool riêng biệt: Sync Execution]                                 |
|         |                                                                 |
|         +---> SQLAlchemy ORM Engines (Sync)                               |
|         |     - Lưu Post, Comment, Actor, Run states                      |
|         |     - Quản lý Transaction, không chuyển Session giữa các thread |
|         |                                                                 |
|         +---> MinIO Storage SDK (Sync)                                    |
|               - Tải lên file nhị phân, attachment versions                |
|               - Tạo presigned download URL                                |
+---------------------------------------------------------------------------+
```

- **Async Browser Engine**: Chạy trên event loop riêng của Playwright. Thu thập bài viết, cuộn trang, chụp ảnh bằng chứng và bóc tách DOM.
- **Sync DB & Storage**: SQLAlchemy và MinIO SDK chạy đồng bộ trên ThreadPoolExecutor có giới hạn. Giữ event loop của trình duyệt không bị block khi đọc ghi database hoặc upload file lớn.
- **Cô lập Session**: Không chia sẻ SQLAlchemy Session qua lại giữa các thread. Mỗi tác vụ tự mở và đóng session riêng biệt.

---

## 3. Kiến trúc Client phi trạng thái (Stateless Local Client)

Phiên bản hiện tại tập trung toàn bộ dữ liệu quản trị trên máy chủ, loại bỏ sự phân mảnh dữ liệu giữa máy cục bộ và server:

```
[ MÁY WORKER CỤC BỘ ]                                [ DATABASE MÁY CHỦ ]
+------------------------------------+               +--------------------------------------+
| Thư mục .local/                    |               | PostgreSQL / SQL Server              |
|                                    |               |                                      |
| +-- profiles/<profile_id>/         |               | +-- groups                           |
| |   +-- cookies & session data     |               | +-- crawl_targets (quản lý mục tiêu) |
| |   +-- profile.json (metadata)    |               | +-- group_access_grants (phân quyền) |
|                                    |               | +-- worker_profiles (đăng ký worker) |
| +-- staging/                       | Ghi nhận      | +-- posts & comments                 |
|     +-- file tải tạm trước khi đẩy |-- trạng thái->| +-- crawl_runs & attempts            |
|                                    |               | +-- attachments & versions           |
+------------------------------------+               +--------------------------------------+
                                                                 ^
                                                                 | Upload file
                                                     +--------------------------------------+
                                                     | MinIO Object Storage                 |
                                                     | +-- raw attachments, media, proofs   |
                                                     +--------------------------------------+
```

- **Client cục bộ**: Chỉ lưu trữ thư mục phiên người dùng Chromium (cookies, cache trình duyệt) và file nhị phân tạm thời tại thư mục `staging/`. Không còn lưu metadata mục tiêu trong SQLite local.
- **Database máy chủ**: Là nguồn chân lý duy nhất (Single Source of Truth). Quản lý danh sách group, mục tiêu crawl (`crawl_targets`), quyền truy cập (`group_access_grants`), lịch sử chạy (`crawl_runs`), nội dung bài viết và quan hệ file.
- **Định danh toàn cục**: Tài khoản Facebook được định danh qua Facebook Account ID (`c_user`). Nhờ đó khi chuyển sang máy khác, chỉ cần nhập cookie là kế thừa ngay quyền truy cập các mục tiêu đã đăng ký trên server.

---

## 4. Luồng xử lý dữ liệu của một phiên Crawl

```
1. Khởi động: fbcli crawl run --target-id <ID>
      |
      v
2. Bootstrap kiểm tra kết nối DB và quyền truy cập của Profile
      |
      +---> Thất bại: Báo lỗi cấu hình hoặc thiếu quyền, dừng ngay
      |
      v
3. Mở Chromium qua Playwright bằng Profile đã chọn
      |
      v
4. Giai đoạn 1: Discovery (Quét feed bài mới trong khung thời gian)
      |
      v
5. Giai đoạn 2: Activity (Quét tương tác và bài viết cập nhật gần đây)
      |
      v
6. Giai đoạn 3: Comment Refresh (Lấy bình luận và phản hồi cho các bài đến hạn)
      |
      v
7. Giai đoạn 4: Staging & Storage Transfer (Tải attachment, đẩy lên MinIO)
      |
      v
8. Hoàn tất: Ghi nhận kết quả vào crawl_runs, giải phóng trình duyệt và lock
```
