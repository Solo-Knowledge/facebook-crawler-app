# facebook-crawler-app

App cho Windows để quản lý session Facebook và tự động thu thập bài đăng, bình luận, ảnh và video trong các nhóm mà tài khoản đã tham gia. App thay thế `facebook-crawler-cli`.

**Trạng thái:** bản dùng thử cho Windows: có `FacebookCrawler.exe` mở trong cửa sổ riêng, giao diện đầy đủ các màn hình Tổng quan, Báo cáo, Nhóm, Session, Lượt chạy, Hệ thống và thiết lập lần đầu, dữ liệu lưu trong SQLite trên máy (tự nâng cấp có sao lưu). Lượt crawl do tiến trình chạy ngầm (`FacebookCrawler.exe --worker`) làm nên đóng app không dừng crawl; có thể cài tác vụ Windows 5 phút gọi một lần. **Chưa có lịch chạy hay SQL Server.** Các phần còn chờ làm được đánh dấu "Chưa làm". Chưa được đối chiếu với Facebook thật; xem [hướng dẫn dùng thử bản .exe](docs/dung-thu.md). Bản thử chạy ngầm (`fbcrawler-probe`) vẫn còn, đang chờ chạy thử trên server.

## Cài đặt

Cần có [Git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/getting-started/installation/) và [Node.js](https://nodejs.org) 24 (để dựng giao diện web; xem `.nvmrc`). uv tự tải Python 3.12 nếu máy chưa có. Các lệnh dưới đây dùng được trên cả PowerShell (Windows) và bash (Linux, WSL).

```bash
git clone https://github.com/Solo-Knowledge/facebook-crawler-app.git
cd facebook-crawler-app
uv sync --locked --all-groups
uv run --locked playwright install --no-shell chromium
```

Trên Linux, nếu Chromium báo thiếu thư viện hệ thống, chạy thêm (cần quyền `sudo`):

```bash
uv run --locked playwright install-deps chromium
```

## Chạy app

```bash
uv run --locked fbcrawler-app
```

App in một địa chỉ có mã truy cập và tự mở trình duyệt; lần đầu sẽ dựng giao diện bằng `npm`. Thêm `--no-browser`, `--data THƯ_MỤC` hoặc `--port CỔNG` khi cần. Trên Windows, lệnh `uv run --locked fbcrawler-desktop` mở app trong cửa sổ riêng như bản `.exe` (cần WebView2). Cách dùng thử và 6 bước đối chiếu: [hướng dẫn dùng thử bản .exe](docs/dung-thu.md).

**Hạn chế đã biết:** một nhóm thêm bằng tên trong URL (`/groups/yeucaycanh`) và bằng ID số được coi là hai nhóm; hãy thêm mỗi nhóm bằng một kiểu duy nhất.

## Chạy bản thử chạy ngầm từ mã nguồn

Không cần build. Sửa mã trong `src/` xong, chạy lại lệnh là có hiệu lực ngay.

```bash
uv run --locked fbcrawler-probe selftest    # kiểm tra Chromium, không dùng mạng
uv run --locked fbcrawler-probe login       # mở cửa sổ để bạn tự đăng nhập, chờ tối đa 15 phút
uv run --locked fbcrawler-probe run --group https://www.facebook.com/groups/TEN-NHOM
uv run --locked fbcrawler-probe summary     # tổng hợp các lượt đã chạy
```

- `run` đọc nhóm ở chế độ ẩn; lặp lại `--group` cho tối đa 3 nhóm. Mã thoát: `0` lượt tốt, `3` lượt không tốt, `1` lỗi chương trình.
- `login` cần màn hình. Trên WSL phải có WSLg.
- Thêm `--help` sau mỗi lệnh để xem đủ tùy chọn.
- `install-task` và `remove-task` tạo và xóa tác vụ định kỳ, chỉ dùng trên Windows. Khi thử chạy ngầm, hãy dùng bản đã build theo [hướng dẫn thử nghiệm](docs/thu-nghiem-chay-ngam.md).

Dữ liệu của bản thử chạy ngầm mặc định nằm ở `%LOCALAPPDATA%\FacebookCrawlerProbe` (Windows) hoặc `~/.local/share/facebook-crawler-probe` (Linux), dùng chung với bản đã build trên cùng máy. Muốn tách riêng thì thêm `--data THƯ_MỤC` vào mọi lệnh `login`, `run` và `summary`.

> **Thư mục dữ liệu chứa phiên đăng nhập Facebook.** Không gửi cho ai và không đặt trong thư mục repo. Nên dùng tài khoản phụ, vì Facebook có thể yêu cầu xác minh.

## Kiểm tra mã

```bash
uv run --locked pytest                  # toàn bộ test, chạy song song, mất vài phút (cần Node.js)
uv run --locked pytest tests/unit       # chỉ test nhanh, vài giây
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
npm --prefix web run build              # kiểm tra kiểu và dựng giao diện
```

Test dùng trang Facebook giả, không cần đăng nhập.

## Build bản chạy trên Windows

### FacebookCrawler.exe

```powershell
uv run --locked --all-groups python scripts/build_app.py
.\dist\FacebookCrawler\FacebookCrawler.exe
```

Script dựng giao diện web (cần Node.js), chạy PyInstaller rồi kiểm tra thư mục kết quả `dist\FacebookCrawler`. Bản build không kèm trình duyệt để crawl (chọn Chrome hoặc Edge của máy) và không cần Node.js hay Python khi chạy; khi chuyển máy phải chép **cả thư mục**. Tải sẵn: `FacebookCrawler-windows` ở tab **Actions** → **App**, chỉ khi lần chạy đó xanh (workflow `App` chưa chạy trên Windows khi viết dòng này). Dữ liệu nằm ở `%LOCALAPPDATA%\FacebookCrawler`, tách khỏi thư mục chương trình.

### Phát hành phiên bản

1. Sửa `__version__` trong `src/fbcrawler/__init__.py` (dạng `X.Y.Z`) rồi đưa lên `main`. Đây là nơi duy nhất ghi version; thay đổi chỉ gồm tệp này không chạy CI.
2. Mở tab **Actions** → **Release** → **Run workflow**, chọn nhánh `main`.

Workflow build và tự kiểm tra bản `.exe`, rồi tạo tag `vX.Y.Z` và release kèm tệp `.zip`. Nếu tag của version đó đã có, workflow dừng lại.

### Bản thử chạy ngầm

Build ngay trên Windows, vì PyInstaller không tạo được tệp `.exe` từ Linux:

```powershell
uv run --locked --all-groups python scripts/build_probe.py
.\dist\fbcrawler-probe\fbcrawler-probe.exe selftest
```

Kết quả là thư mục `dist\fbcrawler-probe` (khoảng 830 MB, gồm cả Python và Chromium). Khi chuyển sang máy khác phải chép **cả thư mục**; máy đó không cần cài Python hay uv.

Không muốn tự build thì tải `fbcrawler-probe-windows` ở tab **Actions** → **Probe** trên GitHub. Tệp chỉ được giữ vài ngày; hết hạn thì bấm **Run workflow** để build lại.

## Tài liệu

- [Thiết kế giai đoạn 1](docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md)
- [Kế hoạch 1: lõi trình duyệt và bản thử chạy ngầm](docs/superpowers/plans/2026-12-28-loi-trinh-duyet-va-ban-thu-chay-ngam.md)
- [Hướng dẫn dùng thử bản .exe](docs/dung-thu.md)
- [Thiết kế app đầy đủ chạy trên máy Windows](docs/superpowers/specs/2026-12-29-ban-day-du-tren-may-design.md)
- [Thiết kế bản dùng thử](docs/superpowers/specs/2026-12-29-ban-dung-thu-design.md)
- [Thiết kế chạy ngầm, giai đoạn 2](docs/superpowers/specs/2026-12-30-chay-ngam-design.md)
- [Hướng dẫn thử nghiệm chạy ngầm](docs/thu-nghiem-chay-ngam.md)
- [CI và secret](docs/van-hanh.md)
