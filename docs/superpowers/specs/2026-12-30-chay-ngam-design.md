# Thiết kế: chạy ngầm theo lịch (chặng 2)

Ngày: 2026-12-30. Trạng thái: chủ dự án đã duyệt ngày 2026-12-30.

Tài liệu này chi tiết hóa chặng 2 của [bản đầy đủ trên máy](2026-12-29-ban-day-du-tren-may-design.md) (gọi tắt là "bản trên máy") và mục 7, 8 của [thiết kế chính](2026-12-28-facebook-crawler-app-design.md). Chỗ nào khác hai tài liệu đó thì theo tài liệu này; các điểm khác được liệt kê ở mục 13.

**[Chốt]** là điều chủ dự án đã chọn. **[Đề xuất]** là lựa chọn của người viết, cần xem khi duyệt. Phần không gắn nhãn đã được duyệt ở hai tài liệu trên.

## 1. Mục đích

Nhóm được crawl đều đặn mà không cần ai mở app hay bấm nút. Bài mới và bình luận được cập nhật theo nhịp mặc định 2 giờ; chủ dự án không cần phản ứng nhanh hơn. [Chốt]

**Khi xong, chủ dự án có thể:**

- Bật lịch, đóng app và vẫn có dữ liệu mới, kể cả khi khóa màn hình.
- Bấm "Chạy ngay" rồi đóng app mà lượt vẫn chạy hết.
- Mở app là biết chạy ngầm còn hoạt động không, nhóm nào sắp chạy, nhóm nào đang chờ và vì sao.

**Coi là thất bại nếu:**

- Chạy ngầm đã dừng mà mở app không thấy.
- Hai tiến trình cùng crawl một nhóm, hoặc bị ngắt giữa chừng làm trùng hay mất bài đã lưu.
- App báo "Đầy đủ" khi chưa có bằng chứng.
- Một tài khoản Facebook bị dùng dày hơn trần đã đặt.

**Không làm:** chạy khi đã đăng xuất Windows, đánh thức máy đang ngủ, lượt riêng để cập nhật bình luận nhanh, ảnh và video, lấy bài cũ (chặng 3), SQL Server, gửi thông báo ra ngoài, tự cập nhật app.

## 2. Điều kiện trước khi viết mã

Bước 1 đến 5 của [hướng dẫn dùng thử](../../dung-thu.md) phải đạt trên bản `.exe` có phần sửa đọc Facebook (PR #5), nên thử với một nhóm sôi động. Đến lúc viết tài liệu này, dữ liệu trên máy chủ dự án chưa có lượt chạy nào bằng bản đó.

### Quy mô

Khoảng 20 tài khoản Facebook trên một máy. [Chốt] Chủ dự án chưa nói số nhóm. Với nhịp 2 giờ, khung giờ 16 tiếng và ước tính 6 phút mỗi lượt (chưa đo):

- Mỗi tài khoản nên theo dõi khoảng 10 nhóm; 20 nhóm là kín thời gian và chạm trần 10 lượt/giờ.
- Cả máy bị giới hạn bởi số trình duyệt chạy cùng lúc: mỗi trình duyệt kham tối đa khoảng 20 nhóm, nên tính khoảng 10 đến 15 để còn chỗ cho chạy bù. Mặc định 2 trình duyệt hợp với khoảng 20 đến 30 nhóm.
- Nhiều nhóm hơn thì tăng số trình duyệt (cho đặt từ 1 đến 10) hoặc giãn nhịp. Cuối phần A phải đo bộ nhớ và CPU của mỗi trình duyệt cùng thời gian thật của một lượt trên máy chủ dự án, rồi ghi mức nên dùng vào hướng dẫn. [Đề xuất]
- Các danh sách và màn hình phải dùng tốt với 20 tài khoản và 200 nhóm.

## 3. Phương án đã cân nhắc

| Phương án | Đánh đổi | Kết quả |
|---|---|---|
| **1. Windows gọi tiến trình ngầm, lịch ghi trên từng nhóm** | Tự chạy lại sau sự cố, khi rảnh không tốn bộ nhớ, dùng lại được khi lên server. Trễ tới 5 phút; app và tiến trình ngầm phải trao đổi qua database | **Đã chọn** [Chốt] |
| 2. Như trên, có bảng hàng đợi | Dễ thêm loại việc, nhưng phải giữ lịch và hàng đợi khớp nhau. Mỗi nhóm nay chỉ còn một loại việc nên chưa đáng | Không chọn |
| 3. App nằm ở khay hệ thống và tự crawl | Ít việc nhất, nhưng thoát app hoặc app treo là lịch dừng, và phải làm lại khi lên server | Không chọn |

| Cách chia lượt | Đánh đổi | Kết quả |
|---|---|---|
| **Gộp đọc bài và bình luận vào một lượt ghé** | Nhóm sôi động chỉ cần 8 lượt/ngày thay vì tới khoảng 43. Bình luận cập nhật theo nhịp ghé | **Đã chọn** [Chốt] |
| Tách bài mới, hoạt động, bình luận thành lượt riêng | Bình luận mới nhanh nhất 30 phút, nhưng một tài khoản chỉ đủ cho 3 đến 4 nhóm sôi động | Không chọn |

## 4. Ba phần giao hàng

Mỗi phần có kế hoạch riêng và kết thúc bằng một bản `.exe` dùng được. [Đề xuất]

| Phần | Nội dung | Dùng được gì |
|---|---|---|
| A. Tiến trình ngầm | Tiến trình ngầm, giữ chỗ, "Chạy ngay", dừng, tạm dừng tất cả, tác vụ Windows, trạng thái ở menu, sửa lỗi một trình duyệt treo chặn trình duyệt khác | Bấm "Chạy ngay" rồi đóng app; bị sập thì tự chạy lại |
| B. Lịch | Lịch, khung giờ, ưu tiên, lượt ghé gộp, quét hoạt động, hạn bình luận từng bài, tự chọn session, "Sắp tới" | Để app tự chạy cả ngày |
| C. Cảnh báo | Lỗi lặp lại, lịch vượt năng lực, Facebook đổi giao diện, lượt trễ trong Báo cáo | Biết lịch có đủ sức chạy không |

Riêng cảnh báo "chạy ngầm không hoạt động" phải có ngay ở phần B, cùng lúc với lịch. Phần chưa làm tiếp tục mang nhãn "Chưa triển khai".

Ở phần A, nội dung một lượt giữ như hiện nay (đọc bài rồi đọc bình luận của các bài vừa gặp). Lượt ghé ở mục 6 bắt đầu từ phần B.

## 5. Tiến trình ngầm

### Vai trò

- **Windows** chỉ gọi tiến trình ngầm mỗi 5 phút và khi đăng nhập.
- **Tiến trình ngầm** chọn nhóm đến hạn, giữ chỗ, crawl, ghi kết quả, đặt hạn kế tiếp. Không còn việc làm được ngay thì tự thoát.
- **App** hiển thị và ghi yêu cầu (chạy ngay, dừng, tạm dừng). App không tự crawl nữa. Đăng nhập, kiểm tra session, quét danh sách nhóm và mở thử trình duyệt vẫn do app làm.

App và tiến trình ngầm chỉ trao đổi qua database, không gọi nhau trực tiếp. Tiến độ trên màn hình trễ tối đa khoảng 2 giây.

### Một tiến trình cho mỗi thư mục dữ liệu

- Mở bản thứ hai thì bản đó thoát ngay, không báo lỗi. Khóa của tiến trình ngầm tách khỏi khóa của app.
- "Chạy ngay" ghi yêu cầu rồi khởi động tiến trình ngầm nếu chưa có, dù tác vụ Windows chưa cài. Yêu cầu không được rơi mất khi tiến trình ngầm đang thoát đúng lúc đó: còn yêu cầu mà không có tiến trình nào thì app khởi động lại.
- Tiến trình đang chạy phải thấy yêu cầu mới trong vài giây, không chờ xong lượt hiện tại nếu còn chỗ trống.

### Giữ chỗ

- Mỗi nhóm có tối đa một lượt đang chạy. Lấy nhóm và giữ chỗ là một thao tác nguyên vẹn: hai tiến trình cùng lấy thì chỉ một được.
- Giữ chỗ có hạn và được gia hạn trong lúc chạy. Hết hạn mà không gia hạn thì lượt bị ghi "Bị ngắt" và nhóm được chạy lại, kể cả lượt "Chạy ngay". "Bị ngắt" không tính là lỗi của nhóm.
- Tiến trình đã mất chỗ (ví dụ máy vừa ngủ dậy) phải dừng lượt đó và không được ghi thêm kết quả, mốc hay hạn kế tiếp.
- App khởi động không đụng tới lượt còn giữ chỗ.
- Lượt làm lại đọc từ đầu; bài và bình luận đã lưu được giữ và không trùng.
- Phần giữ chỗ nằm sau một lớp truy cập chung, không để cú pháp SQLite lẫn vào phần điều phối.

### Dừng và tạm dừng

- **Dừng một lượt:** xong trong 30 giây, giữ dữ liệu đã lưu, kết quả "Đã dừng". Lượt kế tiếp theo nhịp thường. Yêu cầu đang chờ mà bị hủy thì chỉ xóa yêu cầu.
- **Tạm dừng tất cả:** không nhận lượt mới, kể cả "Chạy ngay"; lượt đang chạy được làm nốt. Nút "Chạy ngay" bị khóa và ghi lý do.
- **Lịch bật/tắt** là công tắc riêng, mặc định tắt. Tắt lịch thì "Chạy ngay" vẫn dùng được. [Đề xuất]
- Đóng app khi đang crawl không hỏi lại nữa.

### Trình duyệt

- Mặc định 2 trình duyệt cùng lúc, chỉnh được từ 1 đến 10 ở Hệ thống. Mỗi session chỉ mở được một trình duyệt, nên các nhóm chung một session chạy lần lượt.
- Trình duyệt treo ở một nhóm không được chặn việc mở và đóng trình duyệt của nhóm khác.
- Lượt theo lịch luôn chạy ẩn. Tùy chọn hiện cửa sổ trình duyệt khi crawl chỉ áp dụng cho "Chạy ngay". [Đề xuất]
- Không mở được trình duyệt là lỗi hệ thống: không tính cho nhóm, tiến trình ngầm thoát và thử lại ở lần gọi sau.

### Tác vụ Windows

- Tạo bằng định nghĩa XML, đăng ký cho đúng người dùng hiện tại, kiểu đăng nhập `InteractiveToken`, quyền thường. Kiểu này chỉ chạy khi người dùng đã đăng nhập và không cần mật khẩu. Nút tạo tác vụ không được đòi quyền quản trị.
- Gọi mỗi 5 phút, gọi khi người dùng này đăng nhập, chạy cả khi dùng pin, không giới hạn thời gian chạy, không mở bản thứ hai, không đánh thức máy, không hiện cửa sổ.
- Hệ thống có nút cài, gỡ và tình trạng: chưa cài, đang hoạt động, bị tắt, trỏ sai thư mục, lần gọi gần nhất. Trỏ sai thư mục thì cho cài lại. Windows từ chối (ví dụ máy công ty) thì hiện lý do.
- Bật lịch khi chưa có tác vụ thì app đề nghị cài trước; trên Windows, chưa cài được thì lịch không bật. Thiết lập lần đầu có thêm bước cài tác vụ, được phép bỏ qua.
- Trên Linux/WSL không có tác vụ: "Chạy ngay" vẫn chạy, còn lịch vẫn bật được nhưng chỉ chạy khi gọi tiến trình ngầm bằng tay. Hệ thống ghi rõ điều này.
- Màn hình chờ hiện tại đang có ô mật khẩu Windows và câu "kể cả khi không ai đăng nhập"; cả hai phải bỏ.

### Nâng cấp và chuyển chỗ dữ liệu

- Chỉ app được nâng cấp cấu trúc database hoặc chuyển file database, và chỉ khi tiến trình ngầm không chạy. App chặn lượt mới, chờ hoặc dừng lượt đang chạy (tối đa 30 giây) rồi mới làm. Không dừng được thì báo và không nâng cấp.
- Tiến trình ngầm gặp database khác phiên bản với nó thì thoát, không sửa gì. Mở app là lịch chạy tiếp.
- Hệ thống cho biết lúc nào có thể thay thư mục app: đã tạm dừng và không còn lượt nào chạy. Hướng dẫn dùng thử phải thêm bước này.

## 6. Một lượt ghé nhóm

Các bước nối tiếp nhau trong một trình duyệt: [Chốt phần gộp; các con số là đề xuất]

1. **Kiểm tra session.**
2. **Đọc bài mới**, dừng theo mốc như hiện nay.
3. **Quét hoạt động gần đây**, chỉ khi đã qua 6 giờ từ lần quét trước, hoặc khi là "Chạy ngay".
4. **Đọc bình luận** của tối đa 20 bài đến hạn, dù bài đó có xuất hiện ở bước 2 và 3 hay không. Với "Chạy ngay", mọi bài vừa gặp ở bước 2 và 3 cũng coi là đến hạn, để bấm tay luôn thấy bình luận mới nhất. [Đề xuất]
5. **Đặt hạn kế tiếp.**

Mỗi bước có giới hạn thời gian riêng (15 phút) và kết quả riêng. Bước sau lỗi không xóa kết quả bước trước. Bước 2 lỗi thì bỏ bước 3 nhưng vẫn làm bước 4 nếu session và nhóm còn mở được. Kết quả của cả lượt vẫn lấy theo bước đọc bài mới.

Ước tính: mỗi bài mất khoảng 10 đến 15 giây để đọc bình luận, nên 20 bài mất 3 đến 5 phút, chưa kể đọc bảng tin.

### Quét hoạt động gần đây

Mục đích là tìm bài cũ vừa có người bình luận. Bảng tin không ghi giờ hoạt động, nên app so với thứ tự của lần quét trước: [Đề xuất]

- Bài đứng trước vùng có thứ tự giống lần trước là bài vừa có hoạt động, và đến hạn đọc bình luận ngay.
- Gặp 5 bài liên tiếp, không ghim, theo đúng thứ tự lần trước thì dừng, kết quả "Đầy đủ". Tới cuối bảng tin cũng là "Đầy đủ". Chạm giới hạn trước đó là "Một phần".
- Lần đầu chỉ ghi thứ tự, kết quả "Lần đầu".
- Bài chưa từng lưu gặp ở bước này được lưu như bài mới. Bước này không dời mốc của bài mới.

Phần B phải bắt đầu bằng việc thử cách này trên Facebook thật. Nếu thứ tự không ổn định thì dùng cách dự phòng: coi 20 bài đầu là vừa có hoạt động.

### Hạn đọc bình luận của từng bài

| Lần đọc gần nhất | Hạn kế tiếp |
|---|---|
| Chưa đọc lần nào | Ngay |
| Có bình luận mới hoặc nội dung đổi | Lượt ghé kế tiếp |
| Không đổi | 2 giờ, rồi tăng gấp đôi mỗi lần, tối đa 7 ngày |
| Một phần, chưa xác minh hoặc lỗi | Lượt kế tiếp, tối đa 3 lần liên tiếp; sau đó theo dòng "Không đổi" |
| Chưa kịp đọc (hết giờ, bị dừng, mất session) | Giữ nguyên hạn, không tính là một lần đọc |
| Chạm giới hạn 100 bình luận | Như có đổi hoặc không đổi, không coi là lỗi |
| Không tìm thấy bài 3 lần liên tiếp | Ngừng cập nhật |

- Quá 30 ngày không có hoạt động thì ngừng. Quét hoạt động gặp lại bài thì cập nhật trở lại. Hoạt động gồm: lúc đăng (không rõ thì lúc gặp lần đầu), lần cuối có bình luận mới, và lần cuối quét hoạt động thấy bài **được đẩy lên**. Bài chỉ được lướt qua ở vùng không đổi thì không tính.
- Quá 20 bài đến hạn thì lấy theo thứ tự: bài chưa đọc lần nào (mới nhất trước), bài vừa có hoạt động, rồi hạn cũ nhất. Phần còn lại chờ lượt sau và app hiện số bài đang chờ của nhóm.
- Bài đã có trước khi nâng cấp, còn trong 30 ngày, được trải hạn đều trong 7 ngày đầu và xếp sau các bài khác. Cảnh báo năng lực không tính số bài này. [Đề xuất]
- Nhóm tắt bình luận thì bỏ bước 4.

"Tối đa 3 lần" là cần thiết: khi thử thật, 2 trên 10 bài luôn "chưa xác minh" một cách hợp lệ (bình luận bị ẩn, bài khóa bình luận). Không có giới hạn này thì chúng chiếm chỗ mãi.

## 7. Lịch

- Lịch nằm trong **bộ cấu hình** cùng các giới hạn đã có: nhịp ghé (mặc định 2 giờ, từ 30 phút đến 7 ngày), nhịp quét hoạt động (6 giờ), khung giờ (07:00 đến 23:00, được qua nửa đêm, theo giờ Việt Nam), số ngày ngừng cập nhật bình luận (30). Nhóm "Tự đặt riêng" có các ô như vậy.
- **Ưu tiên** (Cao, Bình thường, Thấp) đặt trên từng nhóm, đặt được cho nhiều nhóm cùng lúc. [Đề xuất]
- **Thứ tự lấy nhóm:** "Chạy ngay" trước, rồi ưu tiên, rồi hạn cũ nhất.
- **Hạn kế tiếp** tính từ lúc bắt đầu lượt vừa xong. Trễ bao nhiêu nhịp cũng chỉ chạy bù một lần.
- **Ngoài khung giờ:** chờ tới khung kế tiếp; lượt đang chạy được làm nốt.
- **Giãn đều:** khi bật lịch và khi bắt đầu khung giờ, hạn của các nhóm được trải đều trong một nhịp, để 20 nhóm không cùng đến hạn lúc 07:00. [Đề xuất]
- **"Chạy ngay"** không xét khung giờ, làm đủ cả ba bước đọc. Nhóm đang chờ hay đang chạy thì không tạo thêm lượt. Nhịp thường tính tiếp từ lượt này.
- Đổi cấu hình có hiệu lực từ lượt kế tiếp và tính lại hạn. Tắt nhóm thì bỏ hạn; bật lại thì đến hạn ngay.

## 8. Chọn session

- Dùng session người dùng đã chọn cho nhóm, kể cả khi chưa có xác nhận quyền (lượt đầu chính là lần xác nhận).
- Session đó **đang tạm dừng**, cần đăng nhập, cần xác minh, đã xóa hoặc mất quyền vào nhóm thì dùng session khác **đã xác nhận có quyền** và đang dùng được; nhiều session thì chọn cái ít lượt nhất trong giờ qua. [Chốt cho trường hợp tạm dừng]
- Lựa chọn của người dùng không bị đổi: session gốc dùng lại được thì nhóm quay về session đó. Lượt chạy ghi session thật đã dùng.
- Session được chọn chỉ đang bận hoặc chạm trần thì nhóm chờ, không đổi session. [Đề xuất]
- "Đã xác nhận có quyền" nghĩa là session từng mở được nhóm, hoặc nhóm có trong danh sách đã tham gia mà app quét bằng session đó. Nhóm không cho vào thì xác nhận bị hủy. App phải lưu các xác nhận này; hiện chưa lưu.
- App tự quét danh sách nhóm đã tham gia sau khi thêm hoặc đăng nhập lại một session, để biết session nào thay được cho nhau. Session có từ trước thì có nút quét tất cả, chạy lần lượt. App không tự mở nhóm bằng mọi tài khoản để dò quyền. [Đề xuất]
- Trần mặc định 10 lượt mỗi giờ mỗi session, tính cả "Chạy ngay" và lượt lỗi, chỉnh được ở Hệ thống. Chạm trần thì "Chạy ngay" cũng chờ và hiện lý do.
- Session hỏng giữa lượt: nhóm được chạy lại bằng session khác, không tính lỗi cho nhóm. Không còn session nào thì nhóm thành "Không khả dụng".
- Người dùng đang đăng nhập hoặc kiểm tra một session thì nhóm dùng session đó chờ. Ngược lại, session đang crawl thì app cho chọn chờ lượt đó xong hoặc dừng lượt; trong lúc chờ, tiến trình ngầm không nhận lượt mới cho session này, để session bận liên tục vẫn đăng nhập lại được. [Đề xuất]
- App không bao giờ tự vượt checkpoint.

### Nhóm không khả dụng

- Nhóm không còn session nào có quyền và dùng được thì **ngừng chạy và mang nhãn "Không khả dụng"** kèm lý do, ví dụ "session-01 đang tạm dừng, không có session khác có quyền". [Chốt] Áp dụng giống nhau cho tạm dừng, cần đăng nhập, cần xác minh, đã xóa và mất quyền. [Đề xuất]
- Trạng thái này **tách khỏi công tắc bật/tắt** của người dùng, nên app tự gỡ nhãn và đưa nhóm chạy lại khi có session dùng được: session được bật lại, đăng nhập lại, được gán, hoặc lần quét nhóm mới xác nhận quyền. Nhóm người dùng tự tắt vẫn tắt. [Đề xuất]
- "Chạy ngay" bị khóa ở nhóm không khả dụng. Nhóm mất quyền ở mọi session được app thử lại bằng session đã chọn mỗi ngày một lần, và có nút "Kiểm tra lại".
- Bấm tạm dừng một session thì app kiểm tra ngay và cho biết hậu quả trước khi xác nhận:

```
Tạm dừng session-01?
  3 nhóm chuyển sang session khác
  2 nhóm sẽ không khả dụng: Chợ đồ cũ, Việc làm IT
  4 session chưa quét nhóm nên chưa biết có thay được không   [Quét]
                                          [Hủy]  [Tạm dừng]
```

- Lượt đang chạy bằng session vừa tạm dừng được làm nốt.

## 9. Lỗi và cảnh báo

- Lỗi tải trang được thử lại tối đa 2 lần trong lượt.
- Bước đọc bài mới lỗi thì cả lượt là lỗi: hẹn lại sau 10 phút, tăng gấp đôi đến 6 giờ, vẫn theo khung giờ. Thành công hoặc "Một phần" thì về nhịp thường. Chỉ bước hoạt động hay bình luận lỗi thì vẫn theo nhịp thường.

Xử lý theo từng loại: [Đề xuất]

| Chuyện xảy ra | Xử lý | Tính lỗi nhóm | Tính vào trần |
|---|---|---|---|
| Không đọc được bài nào, không mở được trang nhóm, quá thời gian mà chưa đọc được bài nào, lỗi không mong đợi | Hẹn lại 10 phút, tăng dần | Có | Có |
| Nhóm không cho session này vào | Hủy xác nhận, thử session khác. Hết session thì nhóm "Không khả dụng" | Không | Có |
| Session cần đăng nhập hoặc xác minh | Thử session khác. Hết session thì nhóm "Không khả dụng" | Không | Có |
| Session đang bận hoặc chạm trần | Chờ, không tạo lượt chạy | Không | Không |
| Không mở được trình duyệt, không mở được Facebook | Lỗi hệ thống, xem dưới | Không | Không |
| Bị ngắt | Chạy lại ngay. Từ lần thứ 3 liên tiếp của cùng nhóm thì hẹn lại như lỗi nhóm | Từ lần thứ 3 | Có |

**Lỗi hệ thống:** nhóm giữ nguyên hạn; tiến trình ngầm không nhận thêm nhóm, để các lượt đang chạy xong rồi thoát, và thử lại ở lần gọi sau. Lịch sử chỉ ghi một mục cho cả chuỗi lỗi giống nhau, không thêm một dòng mỗi 5 phút.

Mục mới trong "Cần xử lý", tự biến mất khi hết nguyên nhân:

| Cảnh báo | Khi nào | Phần |
|---|---|---|
| Tác vụ Windows thiếu, bị tắt hoặc trỏ sai | Lịch đang bật | B |
| Chạy ngầm không hoạt động | Có nhóm chạy được đã đến hạn mà tiến trình ngầm không có dấu hiệu gì quá 15 phút máy thức | B |
| Không mở được trình duyệt | Ngay lần đầu | A |
| Không mở được Facebook | 3 lần gọi liên tiếp | B |
| Nhóm không khả dụng | Gộp thành một mục cho mỗi nguyên nhân, kèm số nhóm. Session do người dùng tự tạm dừng thì chỉ hiện nhãn, không cảnh báo | B |
| Nhóm lỗi liên tiếp | 3 lần | C |
| "Một phần" liên tiếp | 3 lần đọc bài mới; gợi ý tăng giới hạn hoặc rút ngắn nhịp | C |
| Facebook có thể đã đổi giao diện | Từ 3 nhóm không đọc được bài nào trong một giờ dù session sẵn sàng | C |
| Lịch vượt năng lực | Xem dưới | C |

**Năng lực** được tính cho từng session và cho tổng số trình duyệt: thời gian lịch cần mỗi ngày (số lượt nhân thời gian trung bình của nhóm trong 7 ngày qua) so với thời gian có trong khung giờ, và số lượt mỗi giờ so với trần. Nhóm chưa có lượt nào thì dùng trung bình của các nhóm khác. Số bài chờ đọc bình luận của một nhóm tăng suốt 24 giờ cũng tính là vượt. Cảnh báo nêu rõ session hoặc nhóm nào và nên giảm gì. [Đề xuất]

**Lượt trễ** trong Báo cáo là lượt theo lịch bắt đầu muộn hơn hạn quá 30 phút, kể cả do máy ngủ hoặc tắt. Không tính "Chạy ngay". Kỳ trước khi có lịch ghi "Chưa có lịch", không ghi 0.

## 10. Màn hình

Giữ bố cục hiện có và thay các ô "Chưa triển khai" tương ứng.

```
Menu (luôn hiện)
  Chạy ngầm: đang chạy 2 nhóm          [Tạm dừng tất cả]
  hoặc: đang chờ, lượt tới 14:20 | đã tạm dừng | lịch đang tắt | không hoạt động

Lượt chạy > Sắp tới
  Nhóm                 Hạn      Tình trạng                      
  Cộng đồng Python     14:20    Chờ đến giờ                     [Chạy ngay]
  Việc làm IT          14:05    Session session-01 đang bận     [Chạy ngay]
  Chợ đồ cũ            07:10    Ngoài khung giờ                 [Chạy ngay]

Hệ thống > Chạy ngầm
  Lịch: [Bật]     Tác vụ Windows: đang hoạt động, gọi lúc 14:05   [Gỡ]
  Số trình duyệt cùng lúc [2]    Số lượt mỗi giờ mỗi session [10]  [Lưu]
```

- **Đang chạy:** hiện nhiều lượt cùng lúc, mỗi lượt có session thật, bước, tiến độ và nút Dừng.
- **Nhóm:** nhãn "Không khả dụng" kèm lý do, lọc được theo nhãn này; thêm cột nhịp, hạn kế tiếp, ưu tiên, số bài chờ đọc bình luận.
- **Chi tiết lượt chạy:** thêm bước "Quét hoạt động" và ghi là theo lịch hay chạy ngay.

## 11. Bảo mật và nhật ký

- Không hỏi, không lưu mật khẩu Windows. Tác vụ không chạy bằng quyền quản trị.
- Dòng lệnh của tác vụ, nhật ký và trạng thái trao đổi không chứa cookie hay nội dung crawl.
- Tiến trình ngầm có nhật ký riêng, giữ theo số ngày đã đặt. Lỗi lúc khởi động (không mở được database, cấu hình hỏng) cũng phải thấy được khi mở app.

## 12. Kiểm thử và nghiệm thu

Tự động, trên Linux và Windows, dùng Facebook giả và đồng hồ giả:

- Hai tiến trình cùng lúc không lấy trùng nhóm. Tắt ngang giữa lượt thì nhóm được làm lại, không trùng bài. Tiến trình mất chỗ không ghi được gì.
- App mở và đóng khi đang crawl không làm hỏng lượt. "Chạy ngay" đúng lúc tiến trình ngầm đang thoát vẫn được chạy.
- Một trình duyệt treo, trình duyệt khác vẫn mở và đóng được. Dừng xong trong 30 giây.
- Khung giờ qua nửa đêm, chạy bù một lần, giãn đều, hẹn lại khi lỗi, trần mỗi giờ, đổi session.
- Tạm dừng một session: nhóm có session thay thế vẫn chạy, nhóm không có thì mang nhãn và không chạy; bật lại thì nhóm tự chạy tiếp, nhóm người dùng đã tắt vẫn tắt.
- Bảng hạn bình luận ở mục 6, gồm bài luôn "chưa xác minh" và nhóm có nhiều hơn 20 bài đến hạn.
- Nâng cấp database từ bản hiện tại giữ đủ dữ liệu. App không nâng cấp khi tiến trình ngầm đang chạy.
- CI trên Windows cài, gọi, đọc tình trạng và gỡ tác vụ thật bằng bản `.exe`, trong thư mục có dấu cách và tiếng Việt.

Chủ dự án thử trên máy Windows:

| Phần | Việc thử |
|---|---|
| A | Bấm "Chạy ngay", đóng app, mở lại: lượt đã xong. Tắt tiến trình ngầm bằng Task Manager giữa lượt: nhóm tự chạy lại trong khoảng 10 phút. Cài tác vụ không bị hỏi mật khẩu hay quyền quản trị |
| B | Bật lịch, đóng app một ngày, có lúc khóa màn hình: lượt chạy đúng nhịp. Cho máy ngủ rồi mở: chỉ chạy bù một lần. Khởi động lại rồi đăng nhập: lịch tự chạy tiếp. Tạm dừng một tài khoản: nhóm được chuyển hoặc mang nhãn đúng như app báo trước. Bình luận mới ở một bài cũ xuất hiện trong app sau tối đa khoảng 8 giờ trong khung giờ |
| C | Đặt lịch dày hơn mức chạy nổi: có cảnh báo. Số lượt trễ khớp với danh sách lượt chạy |

## 13. Khác với các tài liệu trước

| Trước | Nay |
|---|---|
| Bị ngắt luôn chạy lại, không giới hạn | Từ lần thứ 3 liên tiếp thì hẹn lại như lỗi nhóm |
| Bốn loại việc riêng trong hàng đợi | Một lượt ghé gộp, lịch ghi trên từng nhóm; lấy bài cũ sẽ thêm ở chặng 3 |
| "Quét bài mới mỗi 2 giờ" | "Nhịp ghé" 2 giờ, gồm cả bình luận |
| Bình luận có đổi thì 30 phút, một phần thì 10 phút | Lượt ghé kế tiếp; một phần có giới hạn 3 lần |
| Nhóm dùng session tạm dừng thì không chạy | Chuyển sang session khác có quyền; không có thì "Không khả dụng" |
| Chọn session ít việc nhất | Ưu tiên session người dùng chọn (đã duyệt ở bản trên máy); bận hoặc chạm trần thì chờ |

Chặng 3 sẽ dùng cùng cách giữ chỗ theo nhóm: lấy bài cũ chạy khi nhóm không có lượt ghé nào đến hạn.

## 14. Để người xây dựng quyết định

Tên và cách gọi tiến trình ngầm (file `.exe` thứ hai hay tham số), bảng và cột, thời hạn giữ chỗ và nhịp gia hạn, nhịp đọc yêu cầu, tên tác vụ, cách trải đều hạn, cách lưu thứ tự quét hoạt động, bố cục chi tiết và câu chữ.
