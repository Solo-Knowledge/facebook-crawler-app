# Thiết kế: Facebook Crawler App, giai đoạn 1 (vận hành crawl)

Ngày: 2026-12-28. Trạng thái: chủ dự án đã cho lập kế hoạch triển khai ngày 2026-12-28. Còn một giả định chưa xác nhận: chính sách server cho phép dùng chung tài khoản Windows và lưu mật khẩu trong Task Scheduler.

Ký hiệu nguồn gốc: **[Chốt]** là điều chủ dự án đã quyết định hoặc đồng ý trong trao đổi. **[Đề xuất]** là lựa chọn của người viết, cần được kiểm tra khi duyệt. Phần không có ký hiệu là mô tả hoặc hệ quả kỹ thuật.

## 1. Mục đích

CLI `fbcli` (repo `~/projects/facebook-crawler-cli`, v0.1.15) thu thập được bài đăng, bình luận, ảnh và video trong các nhóm Facebook mà tài khoản đã tham gia, nhưng khó dùng với người vận hành và không tự chạy theo lịch. App này thay thế CLI bằng một giao diện quản lý session, nhóm, cấu hình crawl, và một bộ chạy ngầm tự thu thập.

### Mục tiêu giai đoạn 1 [Chốt]

- Vận hành crawl hoàn chỉnh qua giao diện, không cần dòng lệnh.
- Crawl chạy ngầm theo lịch, kể cả khi đóng app, ngắt remote hoặc đăng xuất.
- Mở rộng được theo số session và số nhóm nhờ hàng đợi ngay từ đầu.
- Tổng quan và báo cáo vận hành: dữ liệu mới, cũ và tổng cộng.

### Ngoài phạm vi giai đoạn 1

- Xem, tìm kiếm, trực quan hóa nội dung bài đăng. Làm sau khi rõ nhu cầu thực tế. [Chốt]
- Gửi thông báo ra ngoài (Telegram, email). Cảnh báo chỉ hiện khi mở app. [Chốt]
- Nhiều máy cùng crawl, truy cập app từ máy khác, phân quyền nhiều người dùng.
- Xuất Excel/CSV, tự cập nhật phiên bản, tự xóa dữ liệu đã thu thập.
- Tự tham gia nhóm, tự vượt checkpoint, đăng bài hoặc tương tác trên Facebook.

### Coi là thất bại nếu

- App báo thành công trong khi thực tế thiếu dữ liệu hoặc session đã chết.
- Việc chạy ngầm dừng mà người vận hành mở app vẫn không biết.
- Người vận hành phải mở dòng lệnh hoặc sửa file để làm việc hằng ngày.

## 2. Môi trường và ràng buộc

- Một bản cài duy nhất trên một server Windows, người vận hành vào bằng Remote Desktop. [Chốt]
- Dùng chung một tài khoản Windows dành riêng cho việc crawl (ví dụ `crawler`). Trình duyệt trên Windows mã hóa cookie theo tài khoản Windows, nên đăng nhập Facebook và chạy ngầm phải cùng tài khoản. [Đề xuất, **cần xác nhận chính sách server cho phép**]
- Database là SQL Server hoặc PostgreSQL, file lưu ở MinIO, tiếp tục dùng database và bucket hiện có. Cấu hình CLI hiện tại đang trỏ tới SQL Server, nên SQL Server là đích kiểm thử chính, PostgreSQL vẫn phải chạy được.
- Repo đang công khai: không đưa vào Git cookie, thông tin kết nối hay nội dung thu thập thật. Dữ liệu mẫu cho test phải được ẩn danh.
- Giao diện tiếng Việt. Giờ hiển thị và ranh giới ngày theo `Asia/Ho_Chi_Minh`, lưu trữ theo UTC. [Đề xuất]

## 3. Các phương án đã cân nhắc

| Phương án | Được | Mất | Kết quả |
|---|---|---|---|
| **Python + React** | Dùng lại lõi crawl; giao diện linh hoạt, thuận cho phần xem dữ liệu sau này | Hai ngôn ngữ, thêm lớp API | **Đã chọn** |
| Python + NiceGUI | Một ngôn ngữ, dùng lại lõi | Khó tùy biến giao diện sâu | Không chọn |
| TypeScript hoặc C# toàn bộ | Một ngôn ngữ | Viết lại khoảng 11.700 dòng lõi, rủi ro thiếu hoặc trùng dữ liệu | Không chọn |
| Electron gọi `fbcli.exe` | Giữ nguyên CLI | Phụ thuộc kết quả lệnh, không có tiến độ trực tiếp | Loại: chủ dự án không muốn app gọi CLI |

Về vỏ ứng dụng, đã cân nhắc giữ khung Electron chuyển từ `n2a-app` (có sẵn bộ cài, tự cập nhật, CI) và khởi động phần Python từ đó. Chọn **bỏ khung Electron**, app Python tự mở cửa sổ: ít thành phần hơn, đổi lại phải làm lại bộ cài và CI. [Chốt]

Về lịch chạy, đã cân nhắc lịch cố định cho cả lượt và hàng đợi theo từng nhóm. Chọn **hàng đợi**, vì nhu cầu chắc chắn sẽ tăng. [Chốt]

Về lõi crawl, đã cân nhắc dùng chung gói với CLI và sao chép một lần. Chọn **sao chép một lần sang repo này, CLI dừng phát triển**. [Chốt]

## 4. Kiến trúc

```
React ──HTTP + kết nối đẩy tiến độ──> App (Python) ──> Database <── Worker (Python) ──> Facebook
                                       │ mở trình duyệt để đăng nhập      │              MinIO
                                       └──── đánh thức qua Task Scheduler ┘
```

```
core/     lõi: session, nhóm, crawl, file, hàng đợi, báo cáo, chẩn đoán
api/      nhận yêu cầu từ giao diện, gọi core
worker/   bộ chạy ngầm, gọi core
web/      giao diện React, build thành file tĩnh
```

- **App:** một file chạy Python. Khi mở, nó chạy server tại `127.0.0.1` trên một cổng trống, phục vụ file React và mở cửa sổ app. Đóng cửa sổ thì server tắt. Mở lần hai thì đưa cửa sổ đang có lên trước.
- **Worker:** một file chạy riêng, không phụ thuộc app. App tắt hay lỗi thì worker vẫn chạy.
- **App và worker không gọi thẳng nhau.** Mọi yêu cầu (chạy, dừng, tạm dừng) đi qua database.
- **Giao diện không chứa nghiệp vụ.** Kiểu dữ liệu TypeScript sinh từ mô tả API.
- Giữ cách phân lớp của CLI: `domain`, `application`, `adapters`. `domain` không phụ thuộc thư viện ngoài.
- Server không cần cài Python, Node.js hay CLI, nhưng cần có một trình duyệt họ Chromium (mục 6).

### Phần lấy từ CLI

| Phần | Cách xử lý |
|---|---|
| Đọc trang Facebook, phân tích thời gian, chống trùng, tải và xác minh file | Chuyển sang cùng test, giữ hành vi trừ các lỗi ở mục 5 |
| Truy cập database server và chuỗi migration (đang ở `s002`) | Chuyển sang, viết tiếp từ `s003` |
| Kiểm tra và mở session, điều phối lượt crawl | Viết lại |
| Chẩn đoán môi trường (đang nằm trong lệnh `doctor`) | Tách phần kiểm tra vào `core` |
| Trạng thái trong SQLite | Dồn về database server. Máy chỉ còn thư mục trình duyệt, file tạm, log và cấu hình kết nối |
| Lệnh, menu, wizard | Bỏ |

## 5. Lỗi của CLI phải sửa khi chuyển

1. Kiểm tra session chỉ xem cookie `c_user`, không mở Facebook, nên session chết vẫn báo `READY`.
2. Mở session để đăng nhập thì cửa sổ đóng ngay sau khi kiểm tra.
3. Lượt crawl không khóa profile giữa các tiến trình.
4. Một nhóm lỗi hết số lần thử sẽ hủy các nhóm còn lại.
5. Quét feed và bình luận không nhận ra trang đăng nhập hoặc checkpoint.
6. Lấy bài cũ dùng chế độ "Hoạt động gần đây", không dừng ở mốc đầu và vẫn lưu bài cũ hơn mốc.
7. Số bài ghi cho từng nhóm là số cộng dồn của cả lượt.
8. Tùy chọn tải file đính kèm và số trình duyệt song song không có tác dụng.
9. Cập nhật bình luận luôn coi là có thay đổi, nên lịch giãn dần đến 7 ngày không hoạt động.
10. Mở bài để lấy bình luận mà không đọc được bài thì vẫn lưu một bài giả có ID là "1". Khi Facebook mở bài trong hộp thoại đè lên feed, bình luận có thể bị gán cho bài khác nằm phía sau.
11. Feed tải chậm hơn khoảng một giây có thể bị coi là đã hết bài và báo "Đầy đủ".
12. Nhóm có bài ghim luôn bị báo "Một phần" dù đã quét tới mốc.

## 6. Session

| Trạng thái | Nghĩa | Hành vi |
|---|---|---|
| Sẵn sàng | Đã mở Facebook và xác nhận còn đăng nhập | Được giao việc |
| Cần đăng nhập | Cookie hết hạn hoặc bị từ chối | Ngừng giao việc, vào danh sách cần xử lý |
| Cần xác minh | Facebook yêu cầu checkpoint | Dừng hẳn, chờ người xử lý |
| Tạm dừng | Người vận hành tắt | Không dùng |

- **Thêm:** đăng nhập trong cửa sổ trình duyệt, nhập một file cookie Netscape, hoặc nhập cả thư mục. Trùng tài khoản Facebook thì cập nhật session đang có, không tạo thêm.
- **Đăng nhập:** cửa sổ mở đến khi app xác nhận đăng nhập thành công, người dùng đóng, hoặc quá 15 phút. App chạy trong phiên Remote Desktop nên mở được cửa sổ, worker thì không.
- **Kiểm tra:** mở trang Facebook và xem kết quả thật. Lỗi mạng không được đổi trạng thái session. Thực hiện đầu mỗi việc, khi bấm nút, và ngay khi trang đang quét chuyển sang đăng nhập hoặc checkpoint.
- **Quét nhóm đã tham gia:** chạy sau khi thêm hoặc đăng nhập lại, và khi bấm nút. Kết quả cập nhật quyền truy cập nhóm của session. Danh sách quét chưa đầy đủ thì không được xóa quyền cũ.
- **Khóa:** một session chỉ được mở bởi một tiến trình, bằng khóa file của hệ điều hành để tự nhả khi tiến trình chết. Nếu worker đang dùng, app cho chọn chờ hoặc dừng việc đang chạy.
- **Xóa:** xóa thư mục trình duyệt trên máy, giữ dữ liệu đã thu thập.
- Cookie không bao giờ ghi vào database hay log.
- Đăng nhập và chạy ngầm luôn dùng cùng một trình duyệt, theo đường dẫn ở phần dưới. Chạy ngầm dùng "chế độ ẩn mới", không dùng bản rút gọn `headless shell`. [Đề xuất]
- Session của CLI không mang sang được, phải đăng nhập hoặc nhập cookie lại. Bản ghi tài khoản cũ trong database được giữ và nối lại theo ID tài khoản Facebook khi thêm session. Quyền vào nhóm cũ chỉ được dùng sau khi quét lại nhóm. Trước đó, nhóm ở trạng thái chờ session. [Đề xuất]

### Trình duyệt (cập nhật 2026-12-29)

- Người vận hành cấu hình được đường dẫn tới file chạy của trình duyệt (`chrome.exe`, `msedge.exe` hoặc Chromium). [Chốt]
- Bộ cài không kèm Chromium nữa. Bản thử ngày 2026-12-29 nặng 864 MB, trong đó Chromium chiếm khoảng 721 MB; bỏ đi còn khoảng 140 MB. [Đề xuất]
- Đường dẫn là cấu hình chung cho mọi session, lưu trong cấu hình trên máy, không lưu ở database. App có thể gợi ý Chrome hoặc Edge tìm thấy trên máy, nhưng chỉ dùng sau khi người vận hành chọn. [Đề xuất]
- **Không chặn trước theo phiên bản.** Trình duyệt lệch phiên bản với Playwright vẫn được lưu và dùng thử. Lỗi được báo khi mở hoặc điều khiển trình duyệt thất bại. [Chốt]
- Thông báo lỗi nêu đường dẫn, phiên bản trình duyệt nếu đọc được, phiên bản Chromium mà Playwright hỗ trợ và lý do. Lệch phiên bản chỉ được nêu là nguyên nhân có thể, không khẳng định. [Đề xuất]
- Không tự chuyển sang trình duyệt khác khi lỗi, vì các trình duyệt có thể không đọc được thư mục session của nhau. [Đề xuất]
- Đổi đường dẫn có hiệu lực từ lần mở trình duyệt tiếp theo. App báo trước rằng các session có thể phải đăng nhập lại, và kiểm tra lại từng session trước khi giao việc. [Đề xuất]
- **Đánh đổi:** Chrome và Edge tự cập nhật, nên trình duyệt đang chạy tốt có thể hỏng sau một lần cập nhật. Cách xử lý là chọn trình duyệt khác hoặc nâng cấp app.

## 7. Nhóm và cấu hình

- Thêm nhóm từ danh sách đã tham gia hoặc bằng URL/ID. Thêm bằng URL thì app thử mở nhóm bằng các session sẵn sàng để tìm session có quyền. Không có thì nhóm ở trạng thái chờ session.
- Bật, tắt, xóa (giữ dữ liệu). Thao tác được trên nhiều nhóm cùng lúc.
- **Bộ cấu hình** dùng chung cho nhiều nhóm. Sửa bộ cấu hình thì mọi nhóm đang dùng nó đổi theo. Một nhóm có thể chọn "Tự đặt riêng".

Giá trị mặc định theo nhóm [Đề xuất]. Giới hạn chung (số trình duyệt, trần mỗi session, số ngày giữ log) nằm ở màn hình Hệ thống. Các ngưỡng cảnh báo là cố định, không có trên giao diện.

| Cấu hình | Mặc định |
|---|---|
| Quét bài mới | mỗi 2 giờ |
| Quét hoạt động gần đây | mỗi 6 giờ |
| Khung giờ chạy | 07:00 đến 23:00, cho phép qua nửa đêm |
| Bình luận | bật, tối đa 100 mỗi bài (tính cả trả lời), 20 bài mỗi việc |
| Ngừng cập nhật bình luận của bài | sau 30 ngày không thấy hoạt động mới |
| Ảnh và video | tải về |
| Giới hạn mỗi lượt | 50 bài, 50 lần cuộn, 15 phút |
| Ưu tiên | Bình thường (có Cao, Thấp) |

Quy tắc ngừng sau 30 ngày cần thiết khi mở rộng: nếu không có, mỗi bài đã lưu đều phải mở lại ít nhất 7 ngày một lần và khối lượng tăng mãi. Bài được cập nhật trở lại khi lượt quét hoạt động gần đây gặp nó.

## 8. Hàng đợi và worker

### Việc

Một việc là một nhóm cộng một loại quét: bài mới, hoạt động, bình luận, lấy bài cũ. Mỗi lần thực hiện một việc tạo một bản ghi lượt chạy. Mỗi nhóm có tối đa một việc đang chờ cho mỗi loại, và tối đa một việc đang chạy.

- **Thứ tự lấy việc:** chạy ngay, bài mới, hoạt động, bình luận, lấy bài cũ. Cùng loại thì theo ưu tiên nhóm, rồi hạn cũ nhất trước.
- **Chạy ngay:** quét bài mới, hoạt động và bình luận đến hạn của nhóm, không xét khung giờ. Nếu việc đã có trong hàng đợi thì nâng lên đầu, không tạo thêm.
- **Hạn tiếp theo** tính từ lúc bắt đầu lượt vừa xong. Việc trễ chỉ chạy bù một lần.
- **Ngoài khung giờ:** việc theo lịch chờ đến khung giờ kế tiếp. Việc đang chạy được làm nốt.
- **Bình luận:** việc được tạo khi nhóm có bài đến hạn, cách nhau ít nhất 30 phút. Hạn từng bài: có thay đổi thì 30 phút, không đổi thì tăng gấp đôi đến 7 ngày, một phần hoặc chưa xác minh thì 10 phút. Có thay đổi nghĩa là có bình luận mới hoặc nội dung bình luận khác lần trước.
- **Lấy bài cũ:** người vận hành chọn nhóm và khoảng ngày `[từ, đến)`. Chỉ chạy khi không còn việc khác đến hạn, trong khung giờ của nhóm. Giới hạn mặc định 1.000 bài, 1.000 lần cuộn, 2 giờ. Bị ngắt thì phải cuộn lại từ đầu, chống trùng bảo đảm không tạo bản ghi lặp.
  - Dùng chế độ sắp xếp "Bài viết mới". Không lưu bài ngoài khoảng ngày. Bài không rõ ngày thì lưu và đánh dấu. [Đề xuất]
  - "Đầy đủ" khi đã xác minh chế độ sắp xếp và gặp 5 bài liên tiếp, không ghim, rõ ngày, cũ hơn mốc đầu; hoặc đã tới cuối feed. [Đề xuất]

### Chọn session

Session hợp lệ khi sẵn sàng, có quyền vào nhóm, không bị khóa và chưa chạm trần lượt quét mỗi giờ (mặc định 10). Chọn session ít việc nhất trong giờ qua. Session hỏng giữa chừng thì việc quay lại hàng đợi và session khác được chọn. Không có session hợp lệ thì việc chờ, kèm lý do hiển thị được.

### Điểm dừng của quét bài mới

- Mỗi nhóm lưu mốc của lần quét đầy đủ gần nhất. Lượt sau quét đến mốc đó lùi thêm 30 phút.
- Chạm giới hạn trước khi tới mốc thì kết quả là "Một phần" và **mốc không được tiến lên**. Ba lần liên tiếp như vậy thì báo lịch quá thưa hoặc giới hạn quá thấp.
- **Lần quét đầu tiên** của nhóm có kết quả riêng là "Lần đầu": dừng ở giới hạn hoặc cuối feed, lấy thời điểm bắt đầu làm mốc, không tính là "Một phần" và không tính vào cảnh báo ba lần liên tiếp. Nhóm lấy từ dữ liệu CLI cũng được coi là quét lần đầu, không dùng `checkpoint` cũ. [Đề xuất]
- Bài ghim không được dùng làm bằng chứng đã tới mốc.

### Lỗi

- Trong một việc: lỗi mạng hoặc tải trang được thử lại tối đa 2 lần.
- Cả việc lỗi: hẹn lại sau 10 phút, tăng gấp đôi đến 6 giờ. Thành công thì về lịch thường.
- Lỗi 3 lần liên tiếp thì vào danh sách cần xử lý, vẫn tiếp tục thử theo nhịp trên.
- Session hỏng hoặc thiếu session không tính là lỗi của nhóm.
- Không mở được trình duyệt (chưa cấu hình, sai đường dẫn, không tương thích) là lỗi của hệ thống: không tính lỗi cho nhóm, không đổi trạng thái session. Việc quay lại hàng đợi, worker ngừng nhận việc và đưa một mục vào danh sách cần xử lý. Mỗi lần được đánh thức, worker thử mở lại trình duyệt và tự chạy tiếp khi mở được. [Đề xuất]
- Không đọc được bài nào là lỗi, không phải thành công.
- Từ 3 nhóm trở lên không đọc được bài nào trong một giờ dù session vẫn sẵn sàng thì cảnh báo "Facebook có thể đã đổi giao diện".

### Worker

- Task Scheduler đánh thức mỗi 5 phút, tính cả sau khi khởi động lại máy, không giới hạn thời gian chạy, không mở bản thứ hai. App đánh thức ngay khi có việc "Chạy ngay". Hết việc đến hạn thì worker tự thoát.
- Tác vụ chạy cả khi không ai đăng nhập, **có lưu mật khẩu Windows trong Task Scheduler**. Không dùng tùy chọn "không lưu mật khẩu", vì khi đó không giải mã được cookie. App chuyển mật khẩu cho Windows và không tự lưu. Khi mật khẩu Windows đổi, app phát hiện tác vụ không chạy được và cho nhập lại ở màn hình Hệ thống.
- Mặc định chạy 2 trình duyệt cùng lúc, đọc lại cấu hình trước mỗi việc.
- Worker giữ việc bằng một khoảng giữ chỗ được gia hạn định kỳ. Worker chết thì việc được trả lại hàng đợi khi khoảng này hết hạn.
- **Dừng một lượt:** worker kiểm tra yêu cầu dừng thường xuyên, dừng trong vòng 30 giây, giữ dữ liệu đã lưu.
- **Tạm dừng tất cả:** không nhận việc mới, việc đang chạy được làm nốt.
- **Năng lực:** ước tính từ thời gian chạy thực tế 7 ngày qua, so với số lượt mà lịch yêu cầu. Lịch vượt năng lực thì cảnh báo.

### File ảnh và video

Tải trong lúc trình duyệt của việc còn mở, giữ quy trình của CLI: tải về thư mục tạm, tính SHA-256, đưa lên MinIO, xác minh, rồi mới xóa file tạm. File lỗi không làm hỏng việc crawl, được thử lại tự động và thử lại được bằng tay.

## 9. Màn hình

Bản phác thảo bấm được đã được xem và đồng ý về tổng thể; chi tiết sẽ chỉnh khi làm tới. File nằm trong `.superpowers/brainstorm/743562-1798470789/content/app-v1.html` (chỉ có trên máy, không đưa vào Git).

| Màn hình | Nội dung |
|---|---|
| Tổng quan | Việc cần xử lý, đang chạy, số liệu hôm nay, biểu đồ 7 ngày |
| Session | Danh sách, trạng thái, thêm, đăng nhập, xác minh, quét nhóm, tạm dừng, xóa |
| Nhóm | Danh sách, thêm, chọn nhiều, chạy ngay, đặt lịch và giới hạn, bật/tắt, xóa |
| Lượt chạy | Đang chạy, sắp tới, lịch sử kèm nhật ký, file lỗi, lấy bài cũ |
| Báo cáo | Theo ngày, nhóm, session và chỉ số vận hành |
| Hệ thống | Kết nối, đường dẫn trình duyệt kèm nút mở thử, tác vụ Windows, ổ đĩa, giới hạn chạy ngầm |

- Tổng quan theo kiểu **việc cần xử lý trước** (phương án A). [Đề xuất: chủ dự án duyệt chung, chưa chọn riêng A hay B]
- Khu vực trạng thái chạy ngầm luôn hiện ở menu. Nếu worker không có dấu hiệu hoạt động quá 15 phút trong khi có việc đến hạn, hiện cảnh báo nổi bật.
- Mỗi mục cần xử lý nêu vấn đề, ảnh hưởng và có nút xử lý. Mục tự biến mất khi vấn đề đã hết.
- Tiến độ trên màn hình trễ tối đa khoảng 2 giây.

## 10. Báo cáo

| Số liệu | Định nghĩa |
|---|---|
| Mới | Bài được thu thập lần đầu trong ngày |
| Cũ, có thay đổi | Bài đã có, nội dung khác lần trước |
| Cũ, không đổi | Bài đã có, gặp lại y nguyên |
| Tổng cộng | Số bài đang lưu tính đến cuối kỳ |

- Mỗi bài tính một lần mỗi ngày, theo thứ tự mới, có thay đổi, không đổi. Số của nhiều ngày là tổng các ngày, giao diện ghi rõ cách tính này.
- Phân loại được lưu trên từng bản ghi quan sát lúc crawl, không suy ngược về sau.
- Dữ liệu do CLI thu thập trước đây có số mới và tổng cộng. Hai loại còn lại hiển thị "không có dữ liệu" cho giai đoạn đó, không hiển thị 0.
- Bình luận và file có số mới và tổng cộng.
- Chỉ số vận hành, so với kỳ trước: số lượt, tỷ lệ đầy đủ/một phần/lỗi, số lượt lần đầu, thời gian trung bình, lượt trễ hơn 30 phút, lý do dừng.
- Lọc theo khoảng ngày, nhóm, session.

Kết quả lượt chạy chỉ là "Đầy đủ" khi đã xác minh được chế độ sắp xếp của Facebook và đã tới điểm dừng hợp lệ. Lần quét đầu tiên của nhóm là "Lần đầu" (mục 8), trong báo cáo được đếm riêng. Mọi trường hợp khác là "Một phần" hoặc "Lỗi", kèm lý do bằng tiếng Việt dễ hiểu.

## 11. Thiết lập lần đầu, bảo mật, nâng cấp

- **Thiết lập:** màn hình hướng dẫn từng bước gồm database, MinIO, cập nhật cấu trúc database, đường dẫn trình duyệt, cài tác vụ Windows, thêm session đầu tiên. Mỗi bước có kiểm tra thật. Có thể nhập từ file `.env` của CLI.
- **Dùng lại dữ liệu cũ:** nhóm trong database hiện ra ngay với bộ cấu hình mặc định. Chạy ngầm ở trạng thái **tạm dừng cho đến khi người vận hành bật lần đầu**, để không đồng loạt chạy ngoài ý muốn.
- Trước khi cập nhật cấu trúc database, app hiện phiên bản và yêu cầu xác nhận đã sao lưu. Không chạy CLI và app cùng lúc trên một database.
- **Bí mật:** thông tin kết nối được mã hóa theo tài khoản Windows. Log che mật khẩu, token, cookie.
- **Truy cập:** server chỉ nghe tại `127.0.0.1`, mỗi lần mở app sinh một mã bí mật, yêu cầu không có mã bị từ chối.
- **Vị trí:** chương trình và dữ liệu nằm ở hai thư mục riêng, để nâng cấp không đụng session, file tạm và cấu hình.
- Log giữ 90 ngày. Lịch sử lượt chạy trong database không tự xóa.
- **Dung lượng:** ngừng tải file khi ổ đĩa còn dưới 1 GB và đưa vào danh sách cần xử lý, việc crawl nội dung vẫn tiếp tục.

## 12. Kiểm thử và nghiệm thu

- Mang theo test hiện có của phần được chuyển. Mỗi lỗi ở mục 5 có test chứng minh đã sửa.
- Test hàng đợi, giữ chỗ và khóa bằng nhiều tiến trình trên SQL Server thật, chạy lại trên PostgreSQL.
- Test giao diện cho các luồng chính với Facebook giả lập.

Nghiệm thu trên Windows Server:

1. Đăng nhập một session trong Remote Desktop, đăng xuất Windows, và lượt chạy theo lịch vẫn dùng được session đó.
2. Tắt worker giữa chừng: việc được làm lại, không có bài trùng.
3. Làm hỏng một session: nhóm của nó chuyển sang session khác hoặc chờ, các nhóm khác không bị ảnh hưởng.
4. Khởi động lại server: lịch tự chạy tiếp, không dồn việc.
5. Mở đăng nhập một session worker đang dùng: không hỏng profile.
6. Số trong báo cáo khớp với truy vấn trực tiếp database.
7. Đặt sai đường dẫn trình duyệt: app báo lỗi rõ ràng, session và nhóm không bị đánh dấu lỗi. Sửa lại đường dẫn thì worker tự chạy tiếp.

## 13. Thứ tự thực hiện

1. **Thử nghiệm rủi ro trước:** dùng đúng trình duyệt sẽ cấu hình trên server, đăng nhập trong Remote Desktop, đăng xuất Windows, rồi từ Task Scheduler chạy **trọn một lượt quét feed và bình luận ở chế độ ẩn** bằng session đó. Kiểm tra cookie còn sống là chưa đủ. Chưa có bằng chứng chế độ ẩn chạy ổn định lâu dài trên Facebook. Nếu thất bại, dừng lại hỏi chủ dự án. Phương án dự phòng là chạy trong phiên Windows vẫn đăng nhập nhưng ngắt kết nối, đổi lại sẽ mất khả năng chạy sau khi đăng xuất hoặc khởi động lại.
2. Dựng khung Python + React và CI mới. Khung Electron đã được xóa ngày 2026-12-28 theo yêu cầu của chủ dự án.
3. Chuyển lõi, sửa lỗi, mở rộng cấu trúc database.
4. Hàng đợi và worker.
5. API, khung giao diện, màn hình Session, Nhóm, Lượt chạy.
6. Tổng quan, Báo cáo, Hệ thống, thiết lập lần đầu.
7. Đóng gói và nghiệm thu trên Windows Server.

## 14. Để người xây dựng quyết định

- Thư viện giao diện, biểu đồ, framework API, cách mở cửa sổ app, cách đẩy tiến độ.
- Cấu trúc bảng và cột cụ thể, miễn giữ dữ liệu cũ và các quy tắc ở mục 8. Database đã có `crawl_targets` (ưu tiên, `next_discovery_at`, `next_activity_at`, `checkpoint`) và `crawl_leases` để tận dụng.
- Thời hạn giữ chỗ, nhịp ghi tiến độ, định dạng bộ cài, tên file chạy.
- Chi tiết bố cục và câu chữ trong từng màn hình.
