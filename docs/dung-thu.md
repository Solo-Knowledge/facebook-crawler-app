# Hướng dẫn dùng thử bản đầu

Dành cho chủ dự án. Bản này đọc nhóm Facebook thật bằng session của bạn, lưu vào SQLite trên máy và cho xem kết quả trên giao diện web chạy cục bộ. Nhiều phần trên giao diện còn chờ làm; chúng có nhãn "Chưa làm", nút bị khóa và dữ liệu mẫu ghi rõ "Ví dụ".

> **Nên dùng tài khoản Facebook phụ.** Facebook có thể yêu cầu xác minh (checkpoint) hoặc khóa tài khoản đọc nhiều. App không tự vượt checkpoint: nó dừng và chờ bạn xử lý. Đừng thử bằng tài khoản chính.

## 1. Cài đặt

Cần [Git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/getting-started/installation/) và [Node.js](https://nodejs.org) 24 (giao diện được dựng lần chạy đầu bằng `npm`). Các lệnh dùng được trên PowerShell (Windows) và bash (WSL).

```bash
git clone https://github.com/Solo-Knowledge/facebook-crawler-app.git
cd facebook-crawler-app
uv sync --locked --all-groups
uv run --locked playwright install --no-shell chromium
```

Trên WSL, nếu Chromium báo thiếu thư viện: `uv run --locked playwright install-deps chromium` (cần `sudo`). Đăng nhập Facebook cần mở cửa sổ trình duyệt nên WSL phải có WSLg.

## 2. Chạy app

```bash
uv run --locked fbcrawler-app
```

Lần đầu mất một lúc để dựng giao diện. App in một địa chỉ dạng `http://127.0.0.1:CỔNG/open?token=...` và tự mở trình duyệt. Nếu không tự mở (thường gặp trên WSL), sao chép địa chỉ đó vào trình duyệt. Địa chỉ chứa mã truy cập riêng cho lần chạy này; đừng chia sẻ.

- `--no-browser`: không tự mở trình duyệt.
- `--data THƯ_MỤC`: chọn thư mục dữ liệu. Mặc định `%LOCALAPPDATA%\FacebookCrawler` (Windows) hoặc `~/.local/share/facebook-crawler` (Linux, WSL). App từ chối thư mục nằm trong thư mục mã nguồn.
- `--port CỔNG`: chọn cổng.
- Mỗi thư mục dữ liệu chỉ chạy được một app. Muốn dừng, nhấn Ctrl+C ở cửa sổ lệnh.

Windows và WSL là hai máy riêng về dữ liệu: session đăng nhập ở bên này không có ở bên kia.

## 3. Chọn trình duyệt

Vào màn hình **Hệ thống**, mục **Trình duyệt**. Chọn một trình duyệt tìm thấy trên máy (Chrome, Edge...) hoặc nhập đường dẫn tới tệp chạy, rồi bấm **Mở thử**. App phải báo mở được ở cả chế độ có cửa sổ và chế độ ẩn (máy Linux không có màn hình chỉ thử chế độ ẩn và nói rõ điều đó) thì mới đăng nhập và đọc nhóm được. Chưa chọn trình duyệt thì các nút đăng nhập và chạy bị khóa.

## 4. Sáu bước đối chiếu với Facebook thật

Làm lần lượt và điền kết quả vào bảng. Ghi rõ chỗ sai (bài nào, thiếu gì), không ghi nội dung bài.

| # | Việc cần làm | Kết quả mong đợi | Đạt / Không đạt | Ghi chú |
| --- | --- | --- | --- | --- |
| 1 | Đăng nhập, tắt app, mở lại | Session vẫn sẵn sàng, không phải đăng nhập lại | | |
| 2 | Thêm một nhóm và chạy. So 20 bài đầu với Facebook | Đủ bài, đúng nội dung, tác giả và giờ đăng | | |
| 3 | So bình luận của 3 bài, trong đó có một bài có trả lời | Đủ bình luận, đúng thứ bậc trả lời | | |
| 4 | Chạy lại ngay | Không có bài trùng; bước đọc bài là "Đầy đủ" | | |
| 5 | Bấm **Dừng** giữa chừng | Bài đã đọc vẫn còn; chạy lại được | | |
| 6 | Xem qua các phần chờ | Ghi lại chỗ muốn đổi trước khi chức năng được làm thật | | |

## 5. Gửi lại lỗi mà không gửi thư mục dữ liệu

**Không gửi thư mục dữ liệu**: nó chứa phiên đăng nhập Facebook và nội dung thật đã thu thập. Chỉ gửi:

1. Chưa có nút xuất báo cáo lỗi. Hãy chụp màn hình thông báo lỗi và kết quả của lượt chạy, che tên người và nội dung bài trước khi gửi.
2. Các bước bạn đã làm trước khi lỗi, giờ xảy ra lỗi, hệ điều hành (Windows hay WSL) và trình duyệt đã chọn.
3. Nếu cần xem nhật ký, mở `logs/app.log` trong thư mục dữ liệu và chỉ chép vài dòng quanh thời điểm lỗi. Nhật ký không ghi cookie hay nội dung bài, nhưng hãy đọc lại trước khi gửi.

Không gửi: cookie, các thư mục `profiles` và `staging` (chứa phiên đăng nhập Facebook), tệp cơ sở dữ liệu, tệp cài đặt, mọi tệp ngoài `logs/app.log`, ảnh chụp chưa che nội dung bài hay tên người khác.

## 6. Hạn chế đã biết

- **Một nhóm có thể bị tính hai lần.** Nhóm thêm bằng tên trong URL (`/groups/yeucaycanh`) và bằng ID số (`/groups/123456789`) được coi là hai nhóm, vì chưa có cách đọc ID số đáng tin. Hãy thêm mỗi nhóm bằng một kiểu duy nhất.
- Dữ liệu thử nằm trong SQLite cục bộ và không tự chuyển sang database chính.
- Các phần ghi "Chưa làm" chỉ là giao diện chờ.
