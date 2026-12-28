# Thử nghiệm chạy ngầm trên Windows

Bản thử `fbcrawler-probe` trả lời một câu hỏi: **khi đã đăng xuất Windows, Task Scheduler có chạy được trình duyệt ẩn để đọc bài và bình luận trong nhóm Facebook không?** Kết quả quyết định bước tiếp theo của dự án.

Thời gian: khoảng nửa giờ thao tác, sau đó server tự chạy hơn một ngày.

## Cần chuẩn bị

- Một server Windows còn chạy được liên tục và được khởi động lại một lần trong đợt thử.
- **Một tài khoản Windows riêng cho crawl**, có mật khẩu (không để trống), thuộc nhóm Administrators trong lúc thử. Trong đợt thử không đổi và không đặt lại mật khẩu này.
- **Một tài khoản Facebook chấp nhận được rủi ro bị yêu cầu xác minh.** Đừng dùng tài khoản chính hay tài khoản quản trị nhóm quan trọng.
- Từ 1 đến 3 nhóm mà tài khoản Facebook đó đã tham gia. Chọn nhóm mà **các bài gần đây có bình luận**: một lượt chỉ được tính là tốt khi ở mỗi nhóm đọc được bình luận của ít nhất một bài.
- Tệp `fbcrawler-probe-windows.zip`, tải từ trang GitHub của dự án: tab **Actions** → **Probe** → lượt chạy thành công mới nhất → mục **Artifacts**. GitHub giữ tệp 14 ngày. Muốn build mới thì bấm **Run workflow** trên trang đó.

Đăng nhập vào server (qua Remote Desktop cũng được) **bằng tài khoản crawl** và làm mọi bước bên dưới bằng tài khoản đó.

Chương trình và dữ liệu phải nằm trên ổ đĩa cố định của server, ở đường dẫn ngắn. Không dùng ổ mạng được ánh xạ (mapped drive) hay đường dẫn `\\máy\thư-mục`: sau khi đăng xuất chúng không còn.

Tài liệu này đặt chương trình ở `C:\fbprobe` và không dùng tùy chọn `--data`, nên dữ liệu nằm ở `%LOCALAPPDATA%\FacebookCrawlerProbe` của tài khoản crawl. Nếu bạn dùng `--data`, phải dùng **đúng một thư mục** cho `login`, `run`, `install-task` và `summary`. `login`, `run` và `install-task` cũng phải chạy bằng **cùng một tài khoản Windows**: phiên đăng nhập Facebook lưu cho tài khoản này thì tài khoản khác không đọc được.

> **Không gửi thư mục dữ liệu cho bất kỳ ai** (kể cả nén lại để "nhờ xem lỗi"). Trong đó có phiên đăng nhập Facebook: ai có nó có thể dùng tài khoản. Thứ duy nhất cần gửi về là **chữ** mà lệnh `summary` in ra.

## Bước 1. Giải nén và kiểm tra

Mở **PowerShell** (không cần quyền quản trị). Kiểm tra ổ `C:` là ổ cố định:

```powershell
(Get-Volume -DriveLetter C).DriveType
```

Phải thấy `Fixed`.

Giải nén tệp đã tải (sửa đường dẫn nếu bạn để tệp ở chỗ khác):

```powershell
Unblock-File "$HOME\Downloads\fbcrawler-probe-windows.zip"
Expand-Archive "$HOME\Downloads\fbcrawler-probe-windows.zip" -DestinationPath C:\fbprobe
dir C:\fbprobe
```

Phải thấy `fbcrawler-probe.exe` và thư mục `_internal`.

```powershell
C:\fbprobe\fbcrawler-probe.exe selftest
```

Phải thấy một dòng dạng `Đạt: Chrome/<số phiên bản> chạy ẩn và đọc đúng trang thử.` Bước này không dùng mạng và không đụng tới phiên đăng nhập. Nếu thấy `Lỗi: Không chạy được Chromium đi kèm: ...` thì dừng lại và gửi nguyên dòng đó về.

Chương trình **chưa được ký số**, nên Windows SmartScreen hoặc phần mềm diệt virus có thể cảnh báo. Nếu hiện hộp "Windows protected your PC", bấm **More info** → **Run anyway**, với điều kiện tệp được tải từ đúng trang dự án ở trên.

## Bước 2. Đăng nhập Facebook

```powershell
C:\fbprobe\fbcrawler-probe.exe login
```

Một cửa sổ Chromium mở ra. Đăng nhập Facebook trong đó như bình thường. Cửa sổ tự đóng khi xong, và PowerShell in:

```text
Đăng nhập thành công, phiên đã được lưu.
```

Chương trình chờ tối đa 15 phút. Nếu bạn đóng cửa sổ sớm hoặc quá giờ, nó báo như vậy và bạn chạy lại lệnh. Nếu Facebook yêu cầu xác minh, **dừng thử và báo chủ dự án**.

## Bước 3. Chạy tay một lượt và nhìn kết quả

Thay địa chỉ bằng nhóm của bạn. Lượt chạy mất vài phút và không mở cửa sổ nào.

```powershell
C:\fbprobe\fbcrawler-probe.exe run --group "https://www.facebook.com/groups/TEN-NHOM"
```

Kết quả có dạng (số sẽ khác):

```text
Trạng thái phiên: READY
Nhóm TEN-NHOM: feed PARTIAL (POST_BUDGET), 10 bài, 23 bình luận (đọc bài: COMPLETE, PARTIAL)
Lượt tốt. Đã ghi vào C:\Users\<tài khoản>\AppData\Local\FacebookCrawlerProbe\probe-runs.jsonl
```

`PARTIAL (POST_BUDGET)` là bình thường: bản thử dừng khi đủ số bài. Kiểm tra bằng mắt: mỗi lượt đọc tối đa 10 bài của mỗi nhóm và bình luận của 2 bài. Số bài có hợp lý so với nhóm đó không? Có bình luận không? Nếu thấy `Lượt không tốt`, xem bảng trạng thái ở cuối tài liệu, đổi nhóm khác hoặc báo lại trước khi làm tiếp.

Muốn thử nhiều nhóm thì lặp `--group`, tối đa 3 lần.

## Bước 4. Tạo tác vụ định kỳ

Bấm Start, gõ `PowerShell`, chuột phải → **Run as administrator**. Trong cửa sổ quản trị, kiểm tra đúng tài khoản crawl:

```powershell
whoami
```

Phải là tên tài khoản crawl. Nếu Windows đã hỏi tên và mật khẩu của một tài khoản **khác** để mở cửa sổ này thì đóng lại: tác vụ sẽ thuộc nhầm tài khoản.

```powershell
C:\fbprobe\fbcrawler-probe.exe install-task --group "https://www.facebook.com/groups/TEN-NHOM" --every-minutes 120
```

Chương trình báo Windows sẽ hỏi mật khẩu. Sau đó chính Windows (`schtasks`) hỏi mật khẩu của tài khoản; gõ rồi Enter (màn hình không hiện ký tự). Chương trình thử không nhìn thấy mật khẩu. Khi xong:

```text
SUCCESS: The scheduled task "FacebookCrawlerProbe" has successfully been created.
Đã tạo tác vụ, chạy mỗi 120 phút. Cấu hình: C:\Users\<tài khoản>\AppData\Local\FacebookCrawlerProbe\probe.json
Tác vụ dùng phiên đăng nhập của đúng tài khoản Windows này và thư mục dữ liệu này.
```

(Dòng `SUCCESS` là của Windows, có thể khác theo ngôn ngữ của máy.)

**Quyền "Log on as a batch job".** Tài khoản chạy tác vụ khi đã đăng xuất cần quyền này; Windows thường tự cấp khi người quản trị tạo tác vụ. Nếu chính sách của máy cấm, bạn sẽ thấy cảnh báo về quyền này lúc tạo, hoặc tác vụ không chạy và `Last Result` là `2147943785` (`0x80070569`, "the user has not been granted the requested logon type"). Khi đó nhờ người quản trị miền hoặc máy cấp quyền trong `secpol.msc` → Local Policies → User Rights Assignment → **Log on as a batch job** (đồng thời tài khoản không nằm trong "Deny log on as a batch job"), rồi chạy lại `install-task`.

**Kiểm tra tác vụ** (vẫn trong cửa sổ quản trị):

```powershell
schtasks /Query /TN FacebookCrawlerProbe /V /FO LIST
```

Cần thấy `Run As User` là tài khoản crawl, `Logon Mode: Interactive/Background`, và `Task To Run` trỏ tới `C:\fbprobe\fbcrawler-probe.exe`.

**Máy laptop hoặc máy chạy pin:** mặc định tác vụ chỉ khởi động khi máy cắm điện, và dừng khi chuyển sang pin. Hãy cắm điện suốt đợt thử, hoặc mở `taskschd.msc` → tác vụ `FacebookCrawlerProbe` → **Properties** → **Conditions** → bỏ chọn **Start the task only if the computer is on AC power**. Server thường không bị ảnh hưởng. Cũng cần tắt chế độ tự ngủ (sleep) của máy.

**Chạy thử tác vụ một lần:**

```powershell
schtasks /Run /TN FacebookCrawlerProbe
```

Đợi đến khi `Last Result` không còn là `267009` (đang chạy), rồi xem:

```powershell
schtasks /Query /TN FacebookCrawlerProbe /V /FO LIST
C:\fbprobe\fbcrawler-probe.exe summary
```

`Last Result` là `0` nếu lượt tốt, `3` nếu lượt không tốt, `1` nếu lỗi. Trong `summary`, lượt vừa chạy phải ghi `không màn hình` và `tốt`. Nếu `2147943726` (`0x8007052E`) là sai mật khẩu: chạy lại `install-task`. Trong lúc tác vụ đang chạy, đừng chạy `login` hay `run` bằng tay (sẽ báo `BUSY`).

## Bước 5. Đăng xuất Windows và để yên ít nhất 24 giờ

```powershell
logoff
```

Phải **đăng xuất**. Đóng cửa sổ Remote Desktop chỉ là ngắt kết nối, phiên Windows vẫn còn và đợt thử không có giá trị.

Ghi lại giờ bạn đăng xuất. Với `--every-minutes 120`, **12 lượt mất 24 giờ**. Lượt bạn chạy thử ở bước 4 cũng được đếm là `không màn hình`, nên hãy để khoảng 26 giờ để có đủ 12 lượt sau khi đăng xuất.

## Bước 6. Khởi động lại server một lần

Đăng nhập lại, mở PowerShell bằng quyền quản trị:

```powershell
Restart-Computer
```

Sau đó **không đăng nhập trong ít nhất 4 giờ** (đủ để tác vụ chạy 2 lượt).

## Bước 7. Lấy kết quả và gỡ tác vụ

Đăng nhập bằng tài khoản crawl:

```powershell
C:\fbprobe\fbcrawler-probe.exe summary
```

Ví dụ:

```text
Tổng số lượt: 17
Lượt tốt: 17
Lượt tốt nhưng bằng chứng yếu (nhóm 0 bài có nội dung hoặc 0 bình luận): 0
Lượt không có màn hình: 16, trong đó tốt: 16 (100.0%)
Số lần khởi động máy: 2
Có lượt tốt không màn hình sau khi khởi động lại: có
Trạng thái phiên ở lượt cuối: READY
10 lượt gần nhất (giờ UTC):
  ...
```

Giờ trong bảng là giờ UTC (giờ Việt Nam trừ 7). Nếu có lượt hỏng, bảng có thêm mục `Lý do thất bại thường gặp`.

Bôi đen toàn bộ chữ bằng chuột trong cửa sổ PowerShell, nhấn Enter để sao chép, rồi **gửi đoạn chữ đó** cho chủ dự án. Chữ này chỉ có số đếm, trạng thái, id nhóm và dòng lỗi đã lược thông tin nhạy cảm. Tệp ghi đầy đủ là `%LOCALAPPDATA%\FacebookCrawlerProbe\probe-runs.jsonl` (nếu tệp bị chương trình khác giữ, có thêm `probe-runs-2.jsonl`; `summary` đọc cả hai).

Gỡ tác vụ, trong PowerShell quản trị:

```powershell
C:\fbprobe\fbcrawler-probe.exe remove-task
```

Phải thấy `Đã xóa tác vụ.` Giữ nguyên thư mục dữ liệu cho tới khi có kết luận; không gửi nó cho ai.

## Tiêu chí kết luận

| Kết quả | Kết luận |
|---|---|
| Ít nhất 12 lượt không có màn hình (`windows_session_id = 0`), từ 90% là lượt tốt, có lượt tốt sau khi khởi động lại, session vẫn sẵn sàng | Đạt, viết kế hoạch 2 |
| Session chết ngay lượt đầu sau khi đăng xuất | Không đọc được cookie: xem lại tài khoản và cách lưu mật khẩu của tác vụ |
| Chạy tay tốt, chạy ngầm không tốt | Chế độ không màn hình không dùng được: hỏi chủ dự án về phương án dự phòng ở mục 13.1 của thiết kế |
| Facebook yêu cầu xác minh | Dừng thử, hỏi chủ dự án |

Đối chiếu với `summary`: dòng `Lượt không có màn hình` (số lượt và phần trăm tốt), dòng `Có lượt tốt không màn hình sau khi khởi động lại` và dòng `Trạng thái phiên ở lượt cuối`. Nếu có lượt "bằng chứng yếu", hãy nói rõ khi gửi kết quả.

Nếu `summary` cho thấy `CHALLENGED`, chạy `remove-task` ngay. Chương trình không tìm cách vượt qua yêu cầu xác minh.

## Ý nghĩa các trạng thái

| Trạng thái | Nghĩa là | Nên làm gì |
|---|---|---|
| `READY` | Phiên đăng nhập dùng được. Lượt vẫn có thể không tốt nếu nhóm không đọc được | Xem dòng lý do của nhóm |
| `LOGIN_REQUIRED` | Chưa đăng nhập hoặc phiên đã hết | Kiểm tra đúng tài khoản Windows và thư mục dữ liệu; chạy lại `login` |
| `CHALLENGED` | Facebook yêu cầu xác minh | Dừng thử, hỏi chủ dự án |
| `UNREACHABLE` | Không mở được Facebook (mạng, proxy, tường lửa, Facebook lỗi) | Kiểm tra mạng của server |
| `BUSY` | Phiên đang được lượt khác hoặc cửa sổ đăng nhập sử dụng | Đợi hoặc đóng cái kia. Thỉnh thoảng một lần là bình thường |
| `BROWSER_FAILED` | Không mở được trình duyệt | Chạy `selftest`; gửi dòng lý do về |
| `SESSION_CHECK_FAILED` | Kiểm tra phiên quá thời gian cho phép | Xem mạng và tải của server; nếu lặp lại thì gửi về |
| `HUNG` | Cả lượt bị treo, chương trình tự kết thúc | Nếu lặp lại thì gửi về |
| `CONFIG_ERROR` | Tác vụ không đọc được `probe.json` | Chạy lại `install-task` |
| `PROGRAM_ERROR` | Lỗi của chính chương trình | Gửi kết quả `summary` về |
