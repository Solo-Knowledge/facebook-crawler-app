# Nghiệp vụ hệ thống: Facebook Crawler CLI

Tài liệu chi tiết về các quy trình nghiệp vụ, vòng đời dữ liệu, logic phân tích thời gian, chiến lược refresh, cơ chế khử trùng lặp và chi tiết các chế độ crawl.

---

## 1. Nghiệp vụ Quản lý Profile và Xác thực

Hệ thống quản lý tài khoản Facebook thông qua các browser profile lưu trữ cục bộ:

```
[ Nhập Profile ]
       |
       +---> Cách 1: Đăng nhập tương tác qua giao diện (fbcli profile open/create)
       |
       +---> Cách 2: Nhập hàng loạt file cookie Netscape (fbcli profile import-cookies)
       |
       v
[ Xác thực phiên (Session Check) ]
       |
       +---> Truy cập kiểm tra Facebook qua Playwright
       +---> Trích xuất Facebook Account ID (c_user)
       |
       v
[ Quét nhóm thành viên (Group Scan) ]
       |
       +---> Quét toàn bộ nhóm tài khoản đã tham gia
       +---> Ghi nhận ảnh chụp bất biến (Immutable Snapshot) lên server
       +---> Cập nhật bảng quyền truy cập (group_access_grants)
```

- **Xác thực phiên**: Định kỳ kiểm tra tính hợp lệ của cookie. Khi bị checkpoint hoặc hết hạn, profile chuyển sang trạng thái cảnh báo và cho phép người dùng mở trình duyệt (`open`) để giải quyết thử thách bảo mật.
- **Không chia sẻ cookie lên server**: Cookie và mật khẩu luôn lưu cục bộ trên máy worker, bảo đảm an toàn dữ liệu và chống lộ lọt tài khoản.

---

## 2. Nghiệp vụ Quản lý Target và Định tuyến (Routing)

Mục tiêu crawl được quản lý tập trung trên cơ sở dữ liệu máy chủ:

```
+-------------------------------------------------------------------------------+
|                             CƠ SỞ DỮ LIỆU SERVER                             |
|                                                                               |
|   [Nhóm Facebook: groups] <-----+                                             |
|                                 |                                             |
|   [Mục tiêu: crawl_targets] ----+ (Xác lập nhóm cần crawl)                    |
|                                 |                                             |
|   [Quyền truy cập: group_access_grants] (Account A có quyền nhóm X)           |
|                                 ^                                             |
+---------------------------------|---------------------------------------------+
                                  |
                                  | Liên kết quyền hạn
                                  |
+---------------------------------|---------------------------------------------+
|                             MÁY WORKER CỤC BỘ                                |
|                                                                               |
|   [Worker Profile: Tài khoản A đang online tại máy Worker 1]                  |
|                                                                               |
|   --> Worker 1 tự động nhận diện có thể crawl Target X                        |
+-------------------------------------------------------------------------------+
```

- **Định tuyến thông minh**: Một mục tiêu crawl không bị gắn chặt vào một profile tĩnh. Bất kỳ profile nào trên bất kỳ worker nào có `group_access_grants` hợp lệ đều có thể thực hiện thu thập cho target đó.
- **Tránh kết quả giả**: Nếu target chưa có profile nào hợp lệ trên worker, hệ thống báo trạng thái `WAITING_PROFILE` hoặc dừng lại ngay với mã lỗi rõ ràng, không chạy rỗng rồi báo hoàn tất ảo (False Completeness).

---

## 3. Phân biệt Chi tiết các Chế độ Crawl (Crawl Modes)

Hệ thống hỗ trợ 5 chế độ thu thập phục vụ các mục đích nghiệp vụ chuyên biệt:

```
+-------------------------------------------------------------------------------+
|                            CÁC CHẾ ĐỘ THU THẬP DỮ LIỆU                        |
+---------------+-------------------------------+-------------------------------+
| Chế độ        | Cơ chế tải feed / Mục tiêu    | Logic thu thập                |
+---------------+-------------------------------+-------------------------------+
| discover      | Mode: NEW_POSTS               | Quét các bài viết mới xuất    |
|               | (Sắp xếp theo bài viết mới)   | hiện trong khoảng [lower,     |
|               |                               | upper). Thêm bài mới vào DB.  |
+---------------+-------------------------------+-------------------------------+
| activity      | Mode: RECENT_ACTIVITY         | Quét các bài có tương tác mới |
|               | (Sắp xếp theo tương tác mới)  | phát sinh gần đây. Cập nhật   |
|               |                               | like, reaction, last_seen_at. |
+---------------+-------------------------------+-------------------------------+
| comments      | Truy cập trực tiếp permalink  | Quét bình luận và phản hồi    |
|               | của các bài viết đến hạn      | cho các bài viết có           |
|               | (due_posts)                   | refresh_due thỏa mãn.         |
+---------------+-------------------------------+-------------------------------+
| backfill      | Mode: NEW_POSTS               | Cuộn sâu về quá khứ theo mốc  |
|               | (Tăng scroll/post lên 1000)   | thời gian chỉ định [từ, đến). |
|               |                               | Dừng khi chạm mốc lower.      |
+---------------+-------------------------------+-------------------------------+
| run           | Chuỗi tự động 3 giai đoạn     | discover -> activity ->       |
|               | (Finite Sequence)             | comments theo thứ tự.         |
+---------------+-------------------------------+-------------------------------+
```

### 3.1. Chế độ Khám phá bài mới (`discover`)
- Chuyển chế độ xem nhóm sang `NEW_POSTS` bằng cách tương tác với bộ lọc của Facebook.
- Bóc tách các bài viết từ trên xuống dưới theo thứ tự thời gian xuất bản.
- Áp dụng bộ phân loại thời gian nửa mở `[lower, upper)`. Khi gặp bài viết cũ hơn mốc `lower`, lập tức dừng cuộn trang (`STOP_TIME_BOUNDARY_REACHED`).
- Bỏ qua các bài viết đã tồn tại trong database nếu không có thay đổi.

### 3.2. Chế độ Quét hoạt động gần đây (`activity`)
- Chuyển chế độ xem nhóm sang `RECENT_ACTIVITY` (hoạt động gần đây).
- Thu thập các bài viết có bình luận mới hoặc phản hồi mới nổi lên đầu bảng tin, kể cả khi bài viết đó đã được đăng từ nhiều ngày hoặc nhiều tuần trước.
- Cập nhật dấu vết thời gian quan sát (`last_seen_at`) và chuẩn bị danh sách bài viết cần làm mới bình luận.

### 3.3. Chế độ Làm mới bình luận (`comments`)
- Không cuộn feed mà truy vấn trực tiếp từ database server danh sách các bài viết đã đến hạn làm mới bình luận (`get_due_comment_posts`).
- Mở permalink từng bài viết, click mở rộng các nút xem thêm bình luận ("Xem thêm bình luận", "Xem tất cả bình luận", "Xem phản hồi").
- Thu thập bình luận phân cấp 2 tầng: Bình luận cấp 1 và Phản hồi cấp 2 (`parent_comment_id`).
- Giới hạn bởi `max_comments_per_post` và `max_refresh_posts`.

### 3.4. Chế độ Thu thập lịch sử lùi sâu (`backfill`)
- Phục vụ thu thập dữ liệu trong quá khứ theo khoảng thời gian tùy chọn qua cờ `--from` và `--until`.
- Hệ thống tự động nâng ngân sách mặc định từ 20 bài lên 1000 bài (`max_posts = 1000`) và số lần cuộn lên 1000 (`max_scrolls = 1000`).
- Cuộn trang liên tục, vượt qua các mốc bài viết mới hơn `upper` (phân loại `above`) và gom tất cả bài viết nằm trong khoảng `[lower, upper)` (phân loại `include`).
- Dừng ngay khi chạm bài viết cũ hơn `lower` (phân loại `below`).

---

## 4. Cơ chế Khử trùng lặp Dữ liệu (Deduplication Logic)

Để đảm bảo tính nhất quán và không trùng lặp khi chạy crawl lặp lại nhiều lần, hệ thống áp dụng cơ chế Upsert nguyên tử (`ingest_post`):

```
                                [ Dữ liệu bóc tách từ DOM ]
                                             |
             +-------------------------------+-------------------------------+
             |                               |                               |
             v                               v                               v
      [ Bóc tách Actor ]              [ Bóc tách Post ]              [ Bóc tách Comment ]
             |                               |                               |
   Tìm kiếm theo identity_key      Tìm theo (group_id,              Tìm theo (post_id,
   (profile_url hoặc Facebook ID)   external_post_id)                external_comment_id)
             |                               |                               |
      +------+------+                 +------+------+                 +------+------+
      |             |                 |             |                 |             |
   Chưa có:       Đã có:           Chưa có:       Đã có:           Chưa có:       Đã có:
   Tạo mới UUID,  Cập nhật         Tạo mới UUID,  Cập nhật         Tạo mới UUID,  Cập nhật
   lưu thông tin  last_seen_at,    lưu bài viết,  last_seen_at.    lưu comment,   last_seen_at.
   tác giả.       display_name.    phân loại      Nếu nội dung     phân cấp cha/  Nếu sửa text,
                                   is_inserted.   đổi, cập nhật    con qua        cập nhật
                                                  content_changed  parent_id.     content_changed
```

### 4.1. Khử trùng lặp Tác giả (`Actor`)
- Khóa định danh: `identity_key` được tính từ URL trang cá nhân chuẩn hóa hoặc ID Facebook của người dùng.
- Nếu tác giả chưa tồn tại: Cấp UUID mới, lưu tên hiển thị (`display_name`), URL, mốc `first_seen_at` và `last_seen_at`.
- Nếu tác giả đã tồn tại: Cập nhật `last_seen_at` và cập nhật tên hiển thị mới nhất nếu có thay đổi.
- Hỗ trợ thành viên ẩn danh (`is_anonymous = True`): Gán nhãn ẩn danh, không tạo actor liên kết sai lệch.

### 4.2. Khử trùng lặp Bài viết (`Post`)
- Khóa định danh duy nhất: Cặp `(group_id, external_post_id)`.
- **Thêm mới (`is_inserted`)**: Nếu bài viết chưa từng xuất hiện trong nhóm, tạo bản ghi mới với `first_seen_at = now`.
- **Cập nhật (`is_updated`)**: Nếu bài viết đã tồn tại:
  - Luôn cập nhật `last_seen_at = now`.
  - So sánh nội dung bài viết: Nếu `content != post_row.content`, ghi nhận bài viết đã bị chỉnh sửa trên Facebook, cập nhật nội dung mới và đặt `content_changed_at = now`.
  - Cập nhật permalink, thời gian xuất bản và độ tin cậy thời gian nếu lượt bóc tách mới có độ chính xác cao hơn.

### 4.3. Khử trùng lặp Bình luận (`Comment`)
- Khóa định danh duy nhất: Cặp `(post_id, external_comment_id)`.
- Xử lý cấu trúc cây phân cấp:
  - Bình luận cấp 1 không có `parent_comment_id`.
  - Phản hồi cấp 2 liên kết với bình luận cấp 1 thông qua `external_parent_comment_id`. Hệ thống sử dụng cơ chế liên kết trễ (Delayed Parent Resolution) để tự động ánh xạ sang UUID của bình luận cha sau khi các bình luận cùng đợt được nạp vào DB.
- Khi bình luận bị chỉnh sửa: Cập nhật nội dung mới và ghi nhận `content_changed_at = now`.

---

## 5. Cơ chế Phân trang, Giới hạn và Điều kiện dừng (`Budgets & Stop Reasons`)

### 5.1. Phân trang cuộn vô tận và Xử lý ngoại lệ DOM
- **Tải lười (Infinite Scroll)**: Playwright điều khiển trình duyệt cuộn từng bước, chờ DOM kết xuất bài mới qua cơ chế chờ hiển thị (`visibility_wait`).
- **Xử lý cửa sổ bật lên (Interstitial Modals)**: Tự động phát hiện và đóng các popup cảnh báo, hộp thoại yêu cầu đăng nhập lại hoặc thông báo của Facebook (`handle_interstitial_modal`).
- **Phát hiện nút chết (Dead Controls)**: Khi bấm nút "Xem thêm bình luận" nhưng không có nội dung mới sinh ra sau nhiều lần thử, hệ thống tự động nhận diện phần tử đã cạn và dừng lại an toàn.

### 5.2. Các giới hạn ngân sách (Budgets)
- `max_posts`: Số lượng bài viết tối đa cần lấy trong một lần chạy (mặc định 20, backfill 1000).
- `max_scrolls`: Số lần cuộn trang tối đa cho phép (mặc định 20, backfill 1000).
- `max_comments_per_post`: Số bình luận tối đa bóc tách trên một bài viết (mặc định 100).
- `max_refresh_posts`: Số bài viết tối đa được quét làm mới bình luận trong một lượt (mặc định 50).
- `timeout_seconds`: Thời gian tối đa cho toàn bộ phiên chạy (mặc định 900 giây).

### 5.3. Bảng mã lý do dừng (`Stop Reasons`)
| Mã lý do dừng | Nguyên nhân kích hoạt |
|---|---|
| `STOP_BUDGET_REACHED` | Đạt ngưỡng tối đa về số bài viết (`max_posts`) hoặc số lần cuộn (`max_scrolls`). |
| `STOP_TIME_BOUNDARY_REACHED` | Phát hiện bài viết có thời gian xuất bản cũ hơn mốc giới hạn dưới (`instant < lower`). |
| `STOP_TIMEOUT` | Thời gian thực thi vượt quá ngưỡng `timeout_seconds` quy định. |
| `STOP_EMPTY_FEED` | Cuộn trang nhiều lần liên tiếp nhưng Facebook không trả về thêm bài viết nào. |
| `ZERO_DUE_POSTS` | Không có bài viết nào đến hạn làm mới bình luận trong database. |
| `ZERO_POSTS_EXTRACTED` | Quá trình cuộn hoàn tất nhưng không trích xuất được bài viết nào hợp lệ. |

---

## 6. Chính sách Làm mới Bình luận thông minh (`Refresh Policy`)

Hệ thống tính toán thời điểm và khoảng thời gian chờ cho lần làm mới bình luận tiếp theo (`RefreshDecision`) dựa trên kết quả lượt chạy trước đó:

```
[ Kết quả lượt quét bình luận ]
              |
              +---> Lỗi / Thất bại (FAILED / ERROR):
              |     Áp dụng Exponential Backoff: 10m * 2^(failures-1), tối đa 360 phút (6 giờ).
              |
              +---> Một phần / Chưa xác minh (PARTIAL / UNVERIFIED):
              |     Cố định thử lại sau 10 phút.
              |
              +---> Thành công và có dữ liệu mới (COMPLETE, changed=True):
              |     Đặt lịch làm mới sau 30 phút.
              |
              +---> Thành công nhưng dữ liệu không đổi (COMPLETE, changed=False):
                    Nhân đôi khoảng thời gian chờ trước đó (tối thiểu 30m), tối đa 7 ngày (10080 phút).
```

---

## 7. Điều khiển Tiến trình, Concurrency và Bảo vệ Tài nguyên

- **Giới hạn số trình duyệt đồng thời**: Sử dụng Semaphore khống chế tối đa 2 instance trình duyệt Playwright chạy song song (`asyncio.Semaphore(2)`), chống tràn bộ nhớ RAM máy worker.
- **Khóa an toàn trên từng Profile**: Mỗi profile có một `asyncio.Lock` riêng biệt. Hai tác vụ không bao giờ được phép mở cùng một thư mục profile tại một thời điểm.
- **Cơ chế Retry với Jitter**: Khi gặp sự cố mạng hoặc tải trang thất bại, hệ thống tự động thử lại tối đa `retries` lần (mặc định 2). Mỗi lần thử lại giãn cách theo công thức exponential backoff kết hợp biến thiên ngẫu nhiên (Jitter) `2 * attempt_num * random(0.5, 1.5)` để tránh bão request lên Facebook.
- **Lọc sạch mã độc và mật khẩu trong Log**: Toàn bộ chuỗi lỗi trước khi lưu vào database hoặc in ra console đều được quét qua bộ lọc `_sanitize_error_message`, tự động che dấu token, cookie `c_user`, `xs`, `fr`, mật khẩu database và MinIO secret key.
