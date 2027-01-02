# Hướng dẫn dùng thử bản .exe

Dành cho chủ dự án. Bản này là `FacebookCrawler.exe` chạy trên Windows, không cần cài Python, uv hay Node.js. App đọc nhóm Facebook thật bằng session của bạn, lưu vào SQLite trên máy và cho xem kết quả trong cửa sổ riêng. Một số phần còn chờ làm; chúng có nhãn "Chưa làm", nút bị khóa và dữ liệu mẫu ghi rõ "Ví dụ".

> **Nên dùng tài khoản Facebook phụ.** Facebook có thể yêu cầu xác minh (checkpoint) hoặc khóa tài khoản đọc nhiều. App không tự vượt checkpoint: nó dừng và chờ bạn xử lý. Đừng thử bằng tài khoản chính.

> **Đóng app không dừng crawl.** Lượt crawl do một tiến trình chạy ngầm (`FacebookCrawler.exe --worker`, không có cửa sổ) làm, nên đóng cửa sổ app thì lượt đang chạy vẫn chạy tiếp và app mở lại sẽ thấy kết quả. Muốn dừng thì bấm **Dừng** hoặc **Tạm dừng tất cả** trước. Chưa có gì chạy theo lịch: lượt chỉ chạy khi bạn bấm chạy, hoặc khi tác vụ Windows gọi chạy ngầm để làm tiếp phần còn dở. Nhật ký của tiến trình chạy ngầm nằm ở `logs\worker.log`.

## 1. Tải và giải nén

1. Mở trang GitHub của dự án, tab **Actions**, chọn workflow **App**, mở một lần chạy gần nhất có dấu tích xanh. Nếu chưa có lần chạy nào xanh (workflow chưa chạy trên Windows), đừng dùng bản tải về.
2. Ở cuối trang, mục **Artifacts**, tải `FacebookCrawler-windows`. Tệp chỉ được giữ vài ngày; hết hạn thì nhờ người làm dự án chạy lại workflow (**Run workflow**).
3. Giải nén vào một chỗ cố định trên ổ máy, ví dụ ổ `C:\`. Tệp nén chứa sẵn một thư mục `FacebookCrawler` (thành `C:\FacebookCrawler`); giữ nguyên **cả thư mục**. Đừng chạy thẳng từ bên trong tệp nén, và đừng đặt trong thư mục tải về hay thư mục đồng bộ (OneDrive). Đừng tách riêng `FacebookCrawler.exe`: nó cần các tệp đi kèm trong cùng thư mục (khoảng vài trăm MB).
4. Dữ liệu của app không nằm trong thư mục này (xem mục 7).

Muốn chạy từ mã nguồn thay cho `.exe` (Windows, WSL, Linux) thì xem README.

## 2. Mở lần đầu và cảnh báo SmartScreen

App chưa được ký số nên Windows SmartScreen có thể hiện "Windows protected your PC" khi mở `FacebookCrawler.exe` lần đầu. Chỉ khi bạn chắc tệp tải từ trang Actions của dự án này, bấm **More info** (Thông tin thêm) rồi **Run anyway** (Vẫn chạy). Tệp từ nguồn nào khác thì đừng mở.

App mở trong cửa sổ riêng (dùng Microsoft Edge WebView2 Runtime có sẵn trên Windows 10/11 mới). Nếu máy thiếu WebView2, app nói rõ và mở trong trình duyệt mặc định; cài WebView2 Runtime rồi mở lại nếu muốn có cửa sổ riêng. Mở app lần hai thì cửa sổ đang có được đưa lên trước, không có hai app cùng chạy. Lỗi lúc khởi động hiện trong một hộp thoại.

## 3. Thiết lập lần đầu

App dẫn qua bốn bước; mỗi bước chỉ xong khi kiểm tra thật thành công. Có thể đóng giữa chừng và mở lại từ màn hình **Hệ thống**.

1. **Trình duyệt:** chọn Chrome hoặc Edge tìm thấy trên máy (hoặc nhập đường dẫn tới tệp chạy), bấm **Mở thử và lưu**. App mở thử ở cả chế độ có cửa sổ và chế độ ẩn; đạt thì tự lưu và bước này xong. Trình duyệt khác phiên bản với app vẫn dùng được nếu mở thử đạt. Chưa chọn trình duyệt thì các nút đăng nhập và chạy bị khóa.
2. **Session:** thêm session và tự đăng nhập Facebook trong cửa sổ trình duyệt hiện ra, hoặc nhập cookie từ file Netscape hay một thư mục (chỉ đọc file `.txt`; app kiểm tra từng file và ghi lý do cạnh file không nhập được; file hỏng không ảnh hưởng file khác).
3. **Nhóm:** thêm ít nhất một nhóm Facebook và gán session. Bước này được tính là xong ngay khi đã có một nhóm.
4. **Chạy thử** một lượt.

## 4. Sáu bước đối chiếu với Facebook thật

Làm lần lượt và điền kết quả vào bảng. Ghi rõ chỗ sai (bài nào, thiếu gì), không ghi nội dung bài. Bước 1 đến 5 phải đạt trước khi hợp nhất phần chạy ngầm (mục 5).

| # | Việc cần làm | Kết quả mong đợi | Đạt / Không đạt | Ghi chú |
| --- | --- | --- | --- | --- |
| 1 | Đăng nhập, tắt app, mở lại | Session vẫn sẵn sàng, không phải đăng nhập lại | | |
| 2 | Thêm một nhóm và chạy. So 20 bài đầu với Facebook | Đủ bài, đúng nội dung, tác giả và giờ đăng | | |
| 3 | So bình luận của 3 bài, trong đó có một bài có trả lời | Đủ bình luận, đúng thứ bậc trả lời | | |
| 4 | Chạy lại ngay | Không có bài trùng; bước đọc bài là "Đầy đủ" | | |
| 5 | Bấm **Dừng** giữa chừng | Bài đã đọc vẫn còn; chạy lại được | | |
| 6 | Xem qua các phần chờ | Ghi lại chỗ muốn đổi trước khi chức năng được làm thật | | |

## 5. Thử phần chạy ngầm

Làm sau khi bước 1 đến 5 ở mục 4 đã đạt. Điền kết quả vào bảng; ghi rõ chỗ sai, không ghi nội dung bài.

| # | Việc cần làm | Kết quả mong đợi | Đạt / Không đạt | Ghi chú |
| --- | --- | --- | --- | --- |
| 1 | Bấm "Chạy ngay", đóng app, mở lại | Lượt đã xong hoặc vẫn đang chạy | | |
| 2 | Tắt `FacebookCrawler.exe` chạy ngầm bằng Task Manager giữa lượt | Nhóm tự chạy lại trong khoảng 10 phút, không có bài trùng | | |
| 3 | Cài tác vụ ở màn hình Hệ thống | Không bị hỏi mật khẩu hay quyền quản trị; sau 5 phút có "Lần gọi gần nhất" | | |
| 4 | Bấm "Tạm dừng tất cả" khi đang chạy | Lượt đang chạy chạy nốt, nhóm đang chờ không chạy | | |
| 5 | Dừng một nhóm khi hai nhóm đang chạy | Nhóm đó dừng trong 30 giây, nhóm kia chạy tiếp | | |
| 6 | Mở `logs\worker.log`, chép số giây, MB và CPU của 5 lượt (dòng "Visit ended"); đặt 2, rồi 4 trình duyệt cùng lúc và ghi máy có chậm không | Có đủ số liệu; máy vẫn dùng được | | |

## 6. Đối chiếu Tổng quan và Báo cáo với các lượt chạy

Sau các lượt ở bước 2, 4 và 5:

- Mở **Lượt chạy** và ghi lại, cho từng lượt, số bài mới, bài có thay đổi, bài không đổi và kết quả (đầy đủ, một phần, lỗi, đã dừng).
- Mở **Tổng quan**: mỗi bài chỉ được tính **một lần** trong ngày (giờ Việt Nam), theo loại tốt nhất của nó trong ngày: mới, rồi có thay đổi, rồi không đổi. Vì vậy số liệu "Hôm nay" có thể **nhỏ hơn** tổng các lượt chạy: bài đọc lại ở lượt sau cùng ngày không được cộng thêm. Phần "Cần xử lý" phải đúng với những gì bạn thấy (ví dụ session cần đăng nhập lại, lượt gần nhất của nhóm bị lỗi).
- Mở **Báo cáo** với kỳ 7 ngày gần nhất: mỗi bài chỉ được tính một lần trong kỳ (với mỗi nhóm hoặc session khi lọc), theo loại tốt nhất: mới, rồi có thay đổi, rồi không đổi. Số này có thể nhỏ hơn tổng các lượt, không phải bằng tổng. Hãy đối chiếu theo số bài khác nhau bạn thấy ở các lượt; lọc theo nhóm hoặc session thì chỉ còn số của nhóm hoặc session đó. Chạy lại ngay một nhóm (bước 4) trong cùng ngày thì số bài mới, có thay đổi và không đổi **đều không đổi** (bài đã tính rồi), kể cả "không đổi" cũng không tăng; chỉ màn hình **Lượt chạy** ghi thêm lượt mới.
- Ghi lại mọi chỗ lệch (số nào, kỳ nào), không ghi nội dung bài.

## 7. Nâng cấp lên bản mới

1. Bấm Tạm dừng tất cả, đợi Hệ thống báo có thể thay thư mục app.
2. Đóng app (tiến trình chạy ngầm tự rời đi khi app thay thư mục; app đợi tối đa 30 giây).
3. Tải bản mới như mục 1.
4. Xóa thư mục chương trình cũ và giải nén bản mới vào cùng chỗ (hoặc đổi tên thư mục cũ để giữ lại).
5. Mở lại app, rồi bấm Tiếp tục.

Dữ liệu (session, nhóm, kết quả đã đọc, cài đặt, nhật ký) nằm ở `%LOCALAPPDATA%\FacebookCrawler`, tách khỏi thư mục chương trình nên thay chương trình không mất dữ liệu. Khi bản mới có cấu trúc dữ liệu mới, app tự nâng cấp file SQLite và **sao lưu file cũ trước** (bản sao nằm cạnh file dữ liệu). Nâng cấp lỗi thì file cũ còn nguyên và app báo rõ. Dữ liệu của phiên bản mới hơn thì bản cũ từ chối mở; hãy dùng bản mới. Đừng tự xóa hoặc chép thư mục dữ liệu đi nơi khác.

Muốn để file SQLite (nhóm, bài, bình luận, lượt chạy) ở ổ khác, vào **Hệ thống**, mục **Nơi lưu dữ liệu**, nhập thư mục mới, bấm **Đổi nơi lưu** rồi đóng và mở lại app. App chép dữ liệu sang lúc mở lại và giữ nguyên file cũ; chuyển không được thì app dùng tiếp file cũ và báo lý do. Session, cài đặt và nhật ký vẫn ở `%LOCALAPPDATA%\FacebookCrawler`. Không dùng được ổ mạng.

## 8. Gửi lại lỗi mà không gửi thư mục dữ liệu

**Không gửi thư mục dữ liệu**: nó chứa phiên đăng nhập Facebook và nội dung thật đã thu thập. Chỉ gửi:

1. Chưa có nút xuất báo cáo lỗi. Hãy chụp màn hình thông báo lỗi và kết quả của lượt chạy, che tên người và nội dung bài trước khi gửi.
2. Các bước bạn đã làm trước khi lỗi, giờ xảy ra lỗi, phiên bản Windows và trình duyệt đã chọn.
3. Nếu cần xem nhật ký, mở thư mục nhật ký bằng nút ở màn hình **Hệ thống** (`logs\app.log`) và chỉ chép vài dòng quanh thời điểm lỗi. Nhật ký không ghi cookie hay nội dung bài, nhưng hãy đọc lại trước khi gửi.

Không gửi: cookie, các thư mục `profiles` và `staging` (chứa phiên đăng nhập Facebook), tệp cơ sở dữ liệu và bản sao lưu của nó, tệp cài đặt, mọi tệp ngoài `logs\app.log`, ảnh chụp chưa che nội dung bài hay tên người khác.

## 9. Hạn chế đã biết

- **Đã chạy ngầm nhưng chưa có lịch.** Lượt chạy tiếp khi đóng app, nhưng chưa có gì tự bắt đầu theo giờ; các phần "Lịch chạy", "Lượt chạy sắp tới", "Giới hạn chạy ngầm" vẫn chỉ là giao diện chờ. Nhóm bị gián đoạn ba lần liền chưa được hoãn 10 phút (cần lịch). Phần chạy ngầm chưa được thử trên Windows thật.
- Chưa tải ảnh và video; chưa lấy bài cũ.
- **Đọc bình luận chậm:** khoảng 10 đến 15 giây mỗi bài, nên 20 bài mất chừng 4 đến 5 phút.
- Đã thử với Facebook hiển thị tiếng Anh. Tiếng Việt dựa trên các nhãn đã biết nhưng chưa thử lại với giao diện hiện nay.
- **Một nhóm có thể bị tính hai lần.** Nhóm thêm bằng tên trong URL (`/groups/yeucaycanh`) và bằng ID số (`/groups/123456789`) được coi là hai nhóm, vì chưa có cách đọc ID số đáng tin. Hãy thêm mỗi nhóm bằng một kiểu duy nhất.
- Dữ liệu thử nằm trong SQLite cục bộ và không tự chuyển sang database chính.
- Workflow `App` build và tự kiểm tra bản `.exe`, nhưng lần chạy đầu tiên trên `windows-latest` ở pull request chưa chạy khi viết tài liệu này; chỉ dựa vào bản tải về khi lần chạy đó xanh. Việc mở cửa sổ thật, SmartScreen và hộp thoại khi đóng chưa được thử bằng tay trên Windows.
