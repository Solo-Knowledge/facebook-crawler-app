# Thiết kế: app đầy đủ chạy trên máy Windows của chủ dự án

Ngày: 2026-12-29. Trạng thái: chủ dự án đã duyệt ngày 2026-12-29.

Tài liệu này là bước tiếp theo của [bản dùng thử](2026-12-29-ban-dung-thu-design.md) và bổ sung cho [thiết kế giai đoạn 1](2026-12-28-facebook-crawler-app-design.md) (gọi tắt là "thiết kế chính"). Chỗ nào không nói khác thì theo thiết kế chính.

**[Chốt]** là điều chủ dự án đã chọn. **[Đề xuất]** là lựa chọn của người viết, cần xem khi duyệt.

## 1. Mục đích

Biến bản dùng thử thành app đủ chức năng để chủ dự án chạy thử như người vận hành thật, trên máy Windows của mình và với dữ liệu thử riêng. [Chốt]

**Khi xong cả ba chặng, chủ dự án có thể:**

- Chép một thư mục vào máy Windows và mở app bằng `.exe`, không cần cài Python hay Node.js.
- Thiết lập, thêm session, thêm nhóm và đặt lịch hoàn toàn trên giao diện.
- Đóng app mà việc crawl theo lịch vẫn chạy.
- Xem việc cần xử lý, số liệu và báo cáo lấy từ dữ liệu thật.
- Có bài, bình luận, ảnh và bài cũ theo khoảng ngày.

**Không làm trong bản này:** SQL Server, PostgreSQL, MinIO, chạy sau khi đăng xuất Windows, bộ cài có trình gỡ cài đặt, tự cập nhật, ký số, tìm kiếm nội dung, xuất Excel, gửi thông báo ra ngoài.

**Coi là thất bại nếu:**

- App báo "Đầy đủ" khi thiếu bài, hoặc việc chạy ngầm đã dừng mà mở app không thấy.
- Số trên Tổng quan hoặc Báo cáo không khớp với dữ liệu đã lưu.
- Nâng cấp app làm mất bài, session hoặc cấu hình của lần thử trước.
- Phần chạy ngầm phải viết lại khi chuyển lên server.

## 2. Phương án đã cân nhắc

| Nơi chạy thử | Đánh đổi | Kết quả |
|---|---|---|
| **A. Máy Windows của chủ dự án, SQLite** | Dùng thử sớm, không đụng dữ liệu cũ. Hàng đợi phải kiểm thử lại trên SQL Server | **Đã chọn** [Chốt] |
| B. Server, SQL Server và MinIO | Sát bản chính, nhưng lâu hơn và cần database thử | Không chọn |

| Thứ tự làm | Đánh đổi | Kết quả |
|---|---|---|
| 1. Chạy ngầm trước | Báo cáo có dữ liệu dài ngày để đối chiếu, nhưng màn hình và `.exe` có muộn | Không chọn |
| **2. Màn hình và `.exe` trước** | Có app trông hoàn chỉnh và dễ mở sớm hơn. Tổng quan và Báo cáo phải bổ sung khi có lịch | **Đã chọn** [Chốt] |
| 3. Làm hết rồi giao một lần | Chỉ thử một lần, nhưng phát hiện lỗi đọc Facebook rất muộn | Không chọn |

## 3. Ba chặng

Mỗi chặng có kế hoạch riêng và kết thúc bằng một bản `.exe` dùng được. Chức năng chưa làm vẫn mang nhãn "Chưa triển khai" theo quy tắc ở mục 5 của thiết kế bản dùng thử.

| Chặng | Nội dung |
|---|---|
| 1. Màn hình và `.exe` | Cửa sổ riêng, `.exe`, Tổng quan, Báo cáo, thiết lập lần đầu, bộ cấu hình, bật/tắt nhóm, tạm dừng session, nhập cookie, ổ đĩa |
| 2. Chạy ngầm | Hàng đợi trong database, worker, tác vụ Windows, lịch, khung giờ, ưu tiên, quét hoạt động, cập nhật bình luận, tự chọn session, tạm dừng tất cả |
| 3. Đủ dữ liệu | Ảnh và video, file lỗi, lấy bài cũ |

**Đối chiếu với Facebook thật:** chủ dự án làm bước 1 đến 5 trong [hướng dẫn dùng thử](../../dung-thu.md) càng sớm càng tốt, muộn nhất là trên bản `.exe` của chặng 1. **Chưa đạt thì chưa bắt đầu chặng 2**; sửa phần đọc trang trước. [Đề xuất]

## 4. Chặng 1: màn hình và `.exe`

### Đóng gói

- Kết quả là thư mục `FacebookCrawler` có file `FacebookCrawler.exe`, không mở cửa sổ dòng lệnh. CI build trên Windows và lưu dưới dạng file nén để tải về. [Đề xuất]
- Bản build chứa sẵn giao diện đã dựng, không gọi `npm`. Không kèm trình duyệt để crawl: người dùng chọn Chrome hoặc Edge như hiện nay.
- App mở trong **cửa sổ riêng** dùng WebView2 của Windows. Máy thiếu WebView2 thì app giải thích và mở trong trình duyệt mặc định. [Đề xuất]
- Lỗi lúc khởi động hiện trong hộp thoại, vì không có cửa sổ dòng lệnh để đọc.
- Mở lần hai thì đưa cửa sổ đang có lên trước.
- Đóng cửa sổ khi đang crawl thì app hỏi lại, vì ở chặng này đóng app sẽ dừng lượt đang chạy. Từ chặng 2 không cần hỏi nữa.
- App chưa ký số nên Windows có thể cảnh báo; hướng dẫn phải nói rõ điều này.
- Vẫn chạy được từ mã nguồn trên Linux/WSL bằng `fbcrawler-app`, mở trong trình duyệt như hiện nay.

### Dữ liệu và nâng cấp

- Bản `.exe` dùng cùng thư mục dữ liệu mặc định với bản chạy từ mã nguồn trên Windows. Dữ liệu ở WSL không dùng chung.
- Từ bản này, app **tự nâng cấp cấu trúc file SQLite**, thay cho cách từ chối file cũ trước đây. App sao lưu file trước khi nâng cấp; nâng cấp lỗi thì file cũ còn nguyên và app báo rõ. File của phiên bản mới hơn thì từ chối mở. [Đề xuất]

### Tổng quan

App mở vào màn hình này khi đã thiết lập xong. Thứ tự: việc cần xử lý, đang chạy, số liệu hôm nay, biểu đồ bài mới 7 ngày.

```
Cần xử lý (2)
  session-01 cần đăng nhập lại      3 nhóm không chạy được      [Đăng nhập]
  Việc làm IT Hà Nội: lượt gần nhất lỗi
  Không đọc được bài nào từ trang                               [Xem lượt chạy]
Đang chạy
  Cộng đồng Python · session-02 · Đang đọc bài: 32/50           [Dừng]
Hôm nay:  20 bài mới · 3 có thay đổi · 42 không đổi · tổng 1.331 · 57 bình luận mới
```

Danh sách cần xử lý được tính từ trạng thái hiện tại nên tự biến mất khi hết vấn đề. Ở chặng 1 gồm: chưa chọn hoặc không mở được trình duyệt, session cần đăng nhập hoặc xác minh, nhóm đang bật không có session, lượt gần nhất của nhóm bị lỗi, ổ đĩa còn dưới 1 GB. Không có gì thì ghi "Không có việc cần xử lý".

### Báo cáo

Định nghĩa bốn số liệu bài theo mục 10 của thiết kế chính. Các quy ước thêm: [Đề xuất]

- Ngày tính theo `Asia/Ho_Chi_Minh`. Mặc định xem 7 ngày gần nhất.
- "Tổng cộng" là số bài có lần gặp đầu tiên trước cuối kỳ. Khi lọc theo session, đó là số bài khác nhau mà session đó từng gặp tới cuối kỳ. Hai session gặp cùng một bài thì tổng các session có thể lớn hơn tổng chung, và giao diện ghi rõ.
- Khi lọc theo nhóm hoặc session, mỗi bài vẫn được tính một lần mỗi ngày trong phạm vi lọc.
- Nhóm hoặc session đã xóa vẫn có trong báo cáo nếu có số liệu trong kỳ.
- Tỷ lệ đầy đủ/một phần/lỗi tính trên kết quả đọc bài, không tính lượt đang chạy. "Lần đầu", "Đã dừng" và "Bị ngắt" đếm riêng. Kết quả đọc bình luận có dòng riêng.
- So với kỳ liền trước có cùng số ngày.
- "Lượt trễ hơn 30 phút" ghi "Chưa có lịch" cho tới chặng 2; số file ghi "Chưa triển khai" cho tới chặng 3. Không ghi 0.

### Thiết lập lần đầu

Các bước: chọn và mở thử trình duyệt, thêm session, thêm nhóm, chạy thử một lượt. Mỗi bước chỉ xong khi kiểm tra thật thành công. Đóng giữa chừng được và mở lại từ Hệ thống. Chặng 2 thêm bước cài tác vụ Windows. Phần SQL Server và MinIO không nằm trong các bước này.

### Bộ cấu hình

- Có sẵn bộ "Mặc định", lấy giá trị từ giới hạn đang đặt ở Hệ thống. Ô giới hạn ở Hệ thống được thay bằng bộ này để chỉ có một nơi sửa. [Đề xuất]
- Tạo, đổi tên, sửa và xóa bộ. Bộ đang được nhóm dùng thì phải chọn bộ thay thế trước khi xóa. Không xóa được "Mặc định".
- Một nhóm dùng một bộ hoặc "Tự đặt riêng". Đặt được cho nhiều nhóm cùng lúc.
- Chặng 1 có: bật/tắt bình luận, giới hạn bài, cuộn, bình luận, số bài đọc bình luận và thời gian. Lịch thêm ở chặng 2; ảnh, video và lấy bài cũ thêm ở chặng 3.
- Thay đổi có hiệu lực từ lượt kế tiếp. Mỗi lượt lưu lại cấu hình đã dùng.

### Nhóm và session

- **Tắt nhóm:** nhóm không chạy, kể cả "Chạy ngay". Lượt đang chạy được làm nốt. [Đề xuất]
- **Tạm dừng session:** không dùng cho crawl. Vẫn đăng nhập và kiểm tra được. Tạm dừng tách khỏi trạng thái đăng nhập, nên bật lại thì trạng thái cũ còn đó. Nhóm dùng session tạm dừng không chạy và hiện lý do.
- **Nhập cookie:** chọn một hoặc nhiều file Netscape, hoặc một thư mục. App mở Facebook kiểm tra từng file rồi mới lưu, và báo kết quả từng file. File hỏng hoặc hết hạn không ảnh hưởng file khác. Trùng tài khoản thì chỉ thay session đang có khi cookie mới dùng được. App không giữ bản sao file cookie.

### Hệ thống

- Ổ đĩa: dung lượng còn trống và dung lượng app đang dùng.
- Số ngày giữ log, mặc định 90.
- Nút mở thư mục log.
- Phần kết nối database và MinIO đổi thành một dòng "Dành cho bản chạy trên server".

## 5. Chặng 2: chạy ngầm

Theo mục 8 của thiết kế chính, gồm loại việc, thứ tự, khung giờ, chọn session, giữ chỗ, xử lý lỗi và dừng. Khác biệt cho bản này:

- **Chạy khi tài khoản Windows đang đăng nhập**, kể cả khi khóa màn hình hoặc đã đóng app. Không hỏi và không lưu mật khẩu Windows. Đăng xuất, ngủ hoặc tắt máy thì lịch dừng; khi quay lại, việc trễ chỉ chạy bù một lần. [Đề xuất]
- Vì vậy chặng này **không chờ kết quả thử trên server**, khác với thứ tự ở mục 13 của thiết kế chính. Kết quả đó vẫn bắt buộc trước khi chuyển app lên server. [Đề xuất]
- Task Scheduler đánh thức worker mỗi 5 phút, không hiện cửa sổ, chạy cả khi dùng pin, không đánh thức máy đang ngủ. Hệ thống có nút cài, gỡ và xem tình trạng tác vụ. Nếu thư mục app bị chuyển chỗ, app phát hiện tác vụ trỏ sai và cho cài lại.
- **Mọi việc crawl chuyển sang worker**, kể cả "Chạy ngay". Khi có "Chạy ngay", app khởi động worker nếu worker chưa chạy, dù tác vụ Windows chưa được cài. Hàng chờ trong bộ nhớ bị bỏ.
- App khởi động không được đánh dấu "Bị ngắt" cho lượt mà worker đang chạy; chỉ lượt có giữ chỗ hết hạn mới bị ngắt.
- Hàng đợi và giữ chỗ viết sau một lớp truy cập chung, không để cú pháp SQLite lẫn vào phần điều phối, để kiểm thử lại trên SQL Server.
- **Chọn session:** session người dùng đã chọn cho nhóm được ưu tiên. Session đó không dùng được thì worker chọn session khác đã xác nhận có quyền vào nhóm. [Đề xuất]
- Lần đầu có chức năng này, lịch ở trạng thái **tạm dừng** cho tới khi người dùng bật.
- Phải sửa trước: một trình duyệt bị treo đang chặn việc mở và đóng các trình duyệt khác.

Tổng quan có thêm: worker không hoạt động quá 15 phút khi có việc đến hạn, nhóm lỗi ba lần liên tiếp, "Một phần" ba lần liên tiếp, lịch vượt năng lực, và Facebook có thể đã đổi giao diện. Báo cáo có thêm lượt trễ. Menu hiện tình trạng chạy ngầm và nút tạm dừng tất cả.

## 6. Chặng 3: đủ dữ liệu

### Ảnh và video

- Lưu vào một thư mục trong thư mục dữ liệu, thay cho MinIO. Mỗi file được kiểm tra SHA-256; nội dung trùng chỉ lưu một lần. Phần lưu file nằm sau một giao diện chung để sau này thay bằng MinIO. [Đề xuất]
- Tải trong lúc trình duyệt của việc còn mở. File lỗi không làm hỏng lượt crawl, được tự thử lại và thử lại được bằng tay.
- Địa chỉ file của Facebook có hạn. Địa chỉ hết hạn thì app phải mở lại bài để lấy địa chỉ mới, không thử mãi địa chỉ cũ.
- **Giới hạn đã biết:** mã hiện tại chỉ lấy ảnh theo kích thước hiển thị trên trang, và không đọc được địa chỉ của video phát theo luồng (`blob:`). Đầu chặng 3 phải thử trên Facebook thật để biết lấy được ảnh gốc và video tới đâu. Nếu video không lấy được một cách ổn định thì dừng lại hỏi chủ dự án. Trong mọi trường hợp, file không lấy được phải được đếm và nêu lý do, không im lặng bỏ qua.
- Chi tiết bài hiện ảnh đã tải. Video có nút mở.
- Dừng tải khi ổ đĩa còn dưới 1 GB; việc đọc bài vẫn tiếp tục.

### Lấy bài cũ

Theo mục 8 của thiết kế chính. Phải sửa trước: phần quét feed đang đọc lại mọi bài ở mỗi lần cuộn, nên quét 1.000 bài sẽ quá chậm.

## 7. Bảo mật

Giữ mục 8 của bản dùng thử và mục 11 của thiết kế chính, trừ phần mật khẩu Windows và thông tin kết nối vì bản này không có. Ngoài ra, ảnh và video chỉ được trả qua API có mã truy cập, và không bao giờ được chạy như trang web hay chương trình.

Vượt checkpoint, đăng bài và tương tác vẫn nằm ngoài phạm vi. Nên thử bằng tài khoản phụ.

## 8. Kiểm thử và nghiệm thu

Tự động, trên Linux và Windows, dùng Facebook giả:

- **Chặng 1:** nâng cấp file SQLite cũ mà giữ đủ dữ liệu; số báo cáo khớp với truy vấn độc lập, có bài gặp nhiều lần trong ngày và quanh nửa đêm giờ Việt Nam; bộ cấu hình áp dụng đúng nhóm; nhập cookie hỏng không đụng session đang có. CI mở được bản `.exe` từ thư mục có dấu cách và tiếng Việt, không có Node.js trong `PATH`.
- **Chặng 2:** hai worker cùng lúc không lấy trùng việc; tắt worker giữa chừng thì việc được làm lại và không có bài trùng; khung giờ, chạy bù và hẹn lại dùng đồng hồ giả.
- **Chặng 3:** tải lỗi, địa chỉ hết hạn, file trùng, ổ đĩa đầy; lấy bài cũ không lưu bài rõ ngày nằm ngoài khoảng.

Chủ dự án thử trên máy Windows:

| Chặng | Việc thử |
|---|---|
| 1 | Mở `.exe`, đi hết phần thiết lập, làm bước 1 đến 5 của hướng dẫn dùng thử, xem Tổng quan và Báo cáo có khớp với các lượt vừa chạy |
| 2 | Bật lịch, đóng app một ngày: lượt vẫn chạy khi khóa màn hình. Cho máy ngủ rồi mở lại: việc trễ chỉ chạy bù một lần. Tắt máy rồi đăng nhập lại: lịch tự chạy tiếp |
| 3 | So ảnh của 5 bài với Facebook; lấy bài cũ của một nhóm trong 3 ngày và so số bài |

## 9. Sau bản này

Thử chạy ngầm trên server theo [hướng dẫn](../../thu-nghiem-chay-ngam.md), rồi SQL Server, MinIO, chạy sau khi đăng xuất và bộ cài. Dữ liệu thử không tự chuyển sang database chính.

## 10. Để người xây dựng quyết định

Thư viện cửa sổ (`pywebview` là ứng viên), cấu trúc bảng, cách nâng cấp SQLite, thời hạn giữ chỗ, cách tạo tác vụ, tên lệnh, chi tiết bố cục và câu chữ.
