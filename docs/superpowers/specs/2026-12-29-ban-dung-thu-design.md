# Thiết kế: bản dùng thử có giao diện

Ngày: 2026-12-29. Trạng thái: chủ dự án đã duyệt ngày 2026-12-29.

Tài liệu này mô tả một bước trung gian của [thiết kế giai đoạn 1](2026-12-28-facebook-crawler-app-design.md) (gọi tắt là "thiết kế chính"). Chỗ nào không nói khác thì theo thiết kế chính.

**[Chốt]** là điều chủ dự án đã chọn. **[Đề xuất]** là lựa chọn của người viết, cần xem khi duyệt.

## 1. Mục đích

Lõi trình duyệt đã xong nhưng chưa dùng được qua giao diện, và việc đọc nhóm Facebook thật chưa được kiểm chứng. Bản này cho chủ dự án tự đăng nhập, thêm nhóm, bấm chạy và đối chiếu bài đã lưu với Facebook. [Chốt]

**Phải làm được:**

- Đăng nhập session, thêm nhóm, chạy, dừng và xem kết quả hoàn toàn trên giao diện.
- Biết lượt chạy đọc được bao nhiêu bài, dừng vì sao và thiếu gì.
- Dùng lại được phần lớn mã cho bản chính.
- Xem được giao diện của **mọi chức năng** trong thiết kế chính, kể cả phần chưa chạy được. [Chốt]

**Chỉ có giao diện chờ, chưa chạy được** (mục 5): lịch tự chạy, worker, chạy khi đóng app, khung giờ, bộ cấu hình, ưu tiên, quét hoạt động gần đây, lấy bài cũ, tải ảnh và video, Tổng quan, Báo cáo, nhập cookie, thiết lập lần đầu, kết nối SQL Server, PostgreSQL và MinIO.

**Không làm:** tìm kiếm nội dung và bộ cài Windows.

**Coi là thất bại nếu:**

- Người dùng tưởng một chức năng chờ là đã chạy, hoặc nhầm số liệu mẫu với số liệu thật.
- App báo "Đầy đủ" khi còn thiếu bài hoặc session đã chết.
- Chạy lại một nhóm tạo ra bài trùng.
- Phần crawl gắn chặt vào giao diện đến mức worker sau này phải viết lại.

## 2. Phương án đã cân nhắc

| Phương án | Đánh đổi | Kết quả |
|---|---|---|
| **A. SQLite trên máy, theo cấu trúc bảng của CLI** | Không cần cài database, không đụng dữ liệu thật. Sau này vẫn phải kiểm thử trên SQL Server | **Đã chọn** [Chốt] |
| B. SQL Server ngay | Sát bản chính, nhưng dùng thử muộn hơn và có thể ghi dữ liệu sai vào database thật | Không chọn |
| C. Giao diện trên `probe` | Ít việc nhất, nhưng `probe` không lưu nội dung nên gần như phải bỏ đi | Không chọn |

## 3. Cấu trúc

```
React ──HTTP──> FastAPI (127.0.0.1) ──> core: session, nhóm, lượt chạy ──> SQLite
                                                      └──> trình duyệt ──> Facebook
```

- Thêm `core/application` và `core/adapters/database`, `api/` và `web/` (React + TypeScript).
- **Phần chạy crawl nằm trong `core`** và không biết gì về API. Bản thử gọi nó trong tiến trình của app, sau này worker gọi đúng phần đó.
- Kiểu dữ liệu TypeScript sinh từ mô tả API. Giao diện hỏi tiến độ mỗi 2 giây. [Đề xuất]
- App chạy từ mã nguồn trên Linux/WSL hoặc Windows bằng một lệnh, rồi tự mở trang trong trình duyệt mặc định. Máy cần có Node.js để build giao diện. Cửa sổ riêng và file `.exe` để sau. [Đề xuất]
- Đóng thẻ trình duyệt không dừng lượt đang chạy; tắt lệnh thì dừng. Mở lần hai thì báo app đang chạy.
- Server chỉ nghe tại `127.0.0.1`. Mỗi lần mở sinh một mã bí mật; yêu cầu thiếu mã hoặc sai `Host` bị từ chối.

### Dữ liệu trên máy

Mặc định ở `%LOCALAPPDATA%\FacebookCrawler` hoặc `~/.local/share/facebook-crawler`, tách khỏi dữ liệu của `probe`. Thư mục gồm file cấu hình, file SQLite, thư mục trình duyệt của từng session, khóa và log.

Mỗi thư mục session có một file nhỏ ghi tên và ID tài khoản, không chứa cookie. Nhờ vậy khi đổi sang database khác, app nhận lại được các session đang có. [Đề xuất]

## 4. Database

- Nơi lưu là một địa chỉ kết nối trong file cấu hình, mặc định là SQLite. [Chốt] Bản này gặp địa chỉ khác SQLite thì báo chưa hỗ trợ và không chạy.
- Mang sang các bảng của CLI cho nhóm, session, lượt chạy, bài, bình luận và quan sát. Mã truy cập không dùng cú pháp riêng của SQLite.
- File SQLite được tạo thẳng từ mô tả bảng và ghi số phiên bản. Chuỗi migration cho database server làm ở bước SQL Server. Nếu cấu trúc đổi trong thời gian thử, app từ chối mở file cũ và hướng dẫn đổi sang file mới, không tự sửa hay xóa. [Đề xuất]
- Thời gian lưu theo UTC. SQLite không giữ múi giờ nên lớp truy cập phải gắn lại UTC khi đọc.

### Quy tắc lưu

- Lưu từng bài ngay khi đọc xong, mỗi bài một giao dịch. Dừng hoặc lỗi giữa chừng không làm mất bài đã lưu.
- Chống trùng theo nhóm và ID bài; bình luận theo bài và ID bình luận.
- Mỗi lần gặp bài ghi rõ là **mới**, **có thay đổi** hoặc **không đổi**, theo mục 10 của thiết kế chính.
- Lần đọc bị cắt chữ hoặc không có nội dung **không được ghi đè** nội dung đầy đủ đã lưu, và không tính là có thay đổi. Mã của CLI chỉ xử lý trường hợp không có nội dung, nên phải sửa khi chuyển.
- Ảnh và video không được lưu, kể cả đường dẫn. App chỉ ghi số lượng để đối chiếu. [Đề xuất]

## 5. Màn hình

Dùng bố cục và màu của bản phác thảo đã đồng ý. Có đủ 6 màn hình của thiết kế chính. App mở vào màn hình Nhóm, vì Tổng quan chưa có số liệu thật.

| Màn hình | Chạy thật | Giao diện chờ |
|---|---|---|
| Tổng quan | | Việc cần xử lý, đang chạy, số liệu hôm nay, biểu đồ 7 ngày |
| Session | Danh sách, trạng thái, đăng nhập, đăng nhập lại (gồm xác minh), kiểm tra, quét nhóm, xóa | Nhập file hoặc thư mục cookie, tạm dừng |
| Nhóm | Danh sách, thêm, chọn nhiều, chạy ngay, đổi session, xóa | Bật/tắt, bộ cấu hình, hộp thoại lịch và giới hạn (quét bài mới, hoạt động, khung giờ, bình luận, ảnh và video, ưu tiên) |
| Lượt chạy | Đang chạy, đang chờ, dừng, lịch sử, chi tiết, bài đã gặp | Lịch sắp tới, file lỗi và thử lại, lấy bài cũ |
| Báo cáo | | Theo ngày, nhóm, session và chỉ số vận hành, kèm bộ lọc |
| Hệ thống | Đường dẫn trình duyệt, mở thử, hiện cửa sổ khi crawl, giới hạn mỗi lượt, nơi lưu dữ liệu | Kết nối database và MinIO, tác vụ Windows, ổ đĩa, giới hạn chạy ngầm, thiết lập lần đầu |
| Menu | | Trạng thái chạy ngầm, tạm dừng tất cả |

### Quy tắc của giao diện chờ [Đề xuất]

- Mỗi phần chờ có nhãn **"Chưa triển khai"**. Mở được màn hình, thẻ và hộp thoại để xem, nhưng nút thực hiện và nút lưu bị khóa. Không nút nào giả vờ thành công.
- Tổng quan, Báo cáo và các thẻ hoàn toàn chờ dùng **số liệu mẫu**, có dải "Dữ liệu mẫu, không phải kết quả thật" luôn nhìn thấy. Tên nhóm và session trong đó ghi rõ là ví dụ.
- Không trộn số liệu mẫu và số liệu thật trong cùng màn hình hoặc thẻ. Phần chờ nằm trong một màn hình thật thì để trống hoặc hiện giá trị mặc định, không có số liệu mẫu.
- Trạng thái chạy ngầm ở menu ghi "Chưa triển khai", không ghi "đang bật" hay "tạm dừng".
- Số liệu mẫu chỉ nằm trong mã giao diện. API không trả dữ liệu giả và không có đường dẫn cho chức năng chưa làm.
- Danh sách phần chờ khai báo ở một chỗ. Khi làm xong một chức năng thì gỡ nó khỏi danh sách, xóa số liệu mẫu và nối API.
- Giao diện chờ được làm đủ để xem bố cục, câu chữ và luồng bấm. Chi tiết có thể đổi khi chức năng được làm thật.

Lần đầu mở app, nếu chưa có trình duyệt, session hoặc nhóm, màn hình Nhóm chỉ rõ việc cần làm tiếp theo.

### Session

- Bốn trạng thái: Sẵn sàng, Cần đăng nhập, Cần xác minh, Chưa kiểm tra. Lỗi mạng không đổi trạng thái.
- Đăng nhập mở cửa sổ trình duyệt thật và chờ tối đa 15 phút. Trùng tài khoản Facebook thì cập nhật session đang có.
- Session đang bận thì app báo đang bận vì việc gì, không mở lần hai.
- Xóa session thì xóa thư mục trình duyệt sau khi xác nhận. Bài đã lưu và nhóm được giữ; nhóm chuyển sang "Chưa có session".

### Nhóm

- **Thêm:** chọn một session, rồi chọn từ danh sách nhóm đã tham gia hoặc dán một hay nhiều URL. Quét danh sách không đầy đủ thì app nói rõ.
- **Mỗi nhóm dùng một session do người dùng chọn.** Tự chọn và tự chuyển session để dành cho phần hàng đợi. [Đề xuất]
- Xóa nhóm giữ lại bài đã lưu. Thêm lại thì nối với dữ liệu cũ.

### Chi tiết lượt chạy

```
Việc làm IT Hà Nội · session-01 · 14:02, 6 phút
Bài:        Lần đầu     50 bài: 50 mới
Bình luận:  Một phần    137 bình luận ở 20 bài. 2 bài chạm giới hạn 100 bình luận
Dừng vì:    Đã đủ 50 bài theo giới hạn
Cần chú ý:  3 bài không đọc được, 1 bài bị cắt chữ

Bài đã gặp            Tác giả      Đăng lúc      Bình luận  Ảnh/video
Tuyển lập trình…      Người A      13:40 hôm nay        12          1   [Mở trên Facebook]
```

Bấm vào một bài để xem toàn bộ nội dung và bình luận. Nội dung hiển thị dạng chữ thuần, không chạy HTML từ Facebook.

## 6. Một lượt chạy

1. Bấm "Chạy ngay" đưa các nhóm đã chọn vào hàng chờ trong bộ nhớ. Nhóm đang chờ hoặc đang chạy thì không thêm lần nữa. App chạy **từng nhóm một**. Hàng chờ mất khi tắt app. [Đề xuất]
2. Kiểm tra session thật trên Facebook. Không sẵn sàng thì bỏ qua các nhóm dùng session đó kèm lý do, vẫn chạy nhóm của session khác. Lỗi mạng hoặc session đang bận chỉ làm hỏng lượt của nhóm hiện tại.
3. Quét bài mới theo chế độ "Bài viết mới" và lưu từng bài.
4. Đọc bình luận của các bài vừa gặp, theo thứ tự trên feed.

Giới hạn mặc định, sửa được cho tất cả nhóm ở Hệ thống: 50 bài, 50 lần cuộn, 100 bình luận mỗi bài, 20 bài đọc bình luận, và 15 phút cho mỗi bước 3 và 4.

### Kết quả

Bài và bình luận có kết quả riêng, lưu thành hai việc như thiết kế chính.

| Kết quả của bài | Khi nào |
|---|---|
| Lần đầu | Nhóm chưa có mốc, đã xác minh cách sắp xếp, đọc được bài, và dừng ở giới hạn bài, giới hạn cuộn hoặc cuối feed |
| Đầy đủ | Đã xác minh cách sắp xếp và tới mốc lần trước lùi 30 phút, hoặc tới cuối feed |
| Một phần | Dừng sớm hơn, hoặc không xác minh được cách sắp xếp |
| Lỗi | Không đọc được bài nào, mất session, hoặc lỗi chương trình |
| Đã dừng | Người dùng bấm Dừng |
| Bị ngắt | App tắt giữa chừng; được ghi khi mở lại app |

- Chỉ "Lần đầu" và "Đầy đủ" mới đặt mốc mới, là thời điểm bắt đầu lượt.
- Bài không đọc được hoặc bị cắt chữ luôn hiện ở "Cần chú ý", kể cả khi kết quả là "Đầy đủ".
- **Dừng:** hoàn tất trong vòng 30 giây. Trình duyệt treo thì bị buộc tắt và session được nhả khóa. Có nút dừng nhóm đang chạy và nút dừng tất cả.
- Mọi lý do dừng có câu tiếng Việt dễ hiểu. Mã lạ hiện là "Lý do chưa rõ" kèm mã.
- App không tự thử lại, để lỗi hiện ra ngay trong lúc thử. [Đề xuất]

## 7. Trình duyệt

Làm theo mục "Trình duyệt" của thiết kế chính: người dùng chọn đường dẫn, không chặn theo phiên bản, không tự đổi sang trình duyệt khác.

- App gợi ý Chrome, Edge và Chromium của Playwright nếu tìm thấy, nhưng chỉ dùng sau khi người dùng chọn.
- "Mở thử" mở và điều khiển trình duyệt ở cả chế độ có cửa sổ lẫn chế độ ẩn, bằng một thư mục tạm.
- Đổi trình duyệt thì mọi session chuyển sang "Chưa kiểm tra". Đang crawl hoặc đang dùng session thì app không cho đổi. Lỗi trình duyệt không đổi trạng thái session và làm dừng cả hàng chờ.
- Mặc định crawl ở chế độ ẩn như bản chính. Tùy chọn "Hiện cửa sổ khi crawl" để nhìn trực tiếp app đang đọc gì. [Đề xuất]
- `probe` giữ nguyên cách mở Chromium đi kèm.

## 8. Bảo mật

- Không ghi cookie, mật khẩu hay nội dung bài vào log. Lỗi chỉ ghi loại lỗi và mã.
- Thư mục dữ liệu chứa phiên đăng nhập và nội dung thật, không được nằm trong repo.
- Gặp checkpoint thì dừng và chờ người dùng xử lý. Nên thử bằng tài khoản phụ.

## 9. Kiểm thử và nghiệm thu

Tự động, dùng trang Facebook giả và SQLite thật:

- Chạy hai lần không tạo bài hay bình luận trùng; phân loại mới, có thay đổi, không đổi đúng.
- Lần đọc bị cắt chữ không ghi đè nội dung đầy đủ.
- Mốc chỉ tiến khi kết quả là "Lần đầu" hoặc "Đầy đủ".
- Dừng, mất session, trình duyệt lỗi và tắt app giữa chừng đều cho đúng kết quả và nhả khóa.
- Mở được mọi màn hình; mọi phần chờ có nhãn, nút bị khóa và không gửi yêu cầu nào tới API.
- API từ chối yêu cầu thiếu mã. Luồng chính trên giao diện: thêm nhóm, chạy, xem kết quả.
- CI chạy thêm phần kiểm tra và build giao diện, trên cả Linux và Windows.

Chủ dự án thử với Facebook thật:

1. Đăng nhập, tắt và mở lại app, session vẫn sẵn sàng.
2. Chạy một nhóm. So 20 bài đầu với Facebook: đủ bài, đúng nội dung, tác giả và giờ đăng.
3. So bình luận của 3 bài, gồm một bài có trả lời.
4. Chạy lại ngay: không có bài trùng và kết quả là "Đầy đủ".
5. Bấm Dừng giữa chừng: bài đã đọc vẫn còn, chạy lại được.
6. Xem qua các phần chờ và ghi lại chỗ muốn đổi trước khi chức năng được làm thật.

## 10. Sau bản thử

- Bản này làm **trước** khi có kết quả thử chạy ngầm trên server, khác với thứ tự ghi trong kế hoạch 1. Lý do: nó không phụ thuộc việc chạy ngầm. Kết quả đó vẫn bắt buộc trước khi làm lịch và worker.
- Nếu bài đọc về đúng, bước kế tiếp là SQL Server: migration, kiểm thử trên server thật, mã hóa thông tin kết nối. Sau đó tới hàng đợi và worker.
- Dữ liệu thử không tự chuyển sang database chính.

## 11. Để người xây dựng quyết định

Thư viện giao diện, tên bảng và cột mới, cách chia mã, tên lệnh, chi tiết bố cục và câu chữ.
