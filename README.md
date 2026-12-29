# facebook-crawler-app

App cho Windows để quản lý session Facebook và tự động thu thập bài đăng, bình luận, ảnh và video trong các nhóm mà tài khoản đã tham gia. App thay thế `facebook-crawler-cli`.

**Trạng thái:** đã chuyển phần đọc trang Facebook từ CLI và có bản thử chạy ngầm cho Windows (`fbcrawler-probe`), đang chờ chạy thử trên server. Chưa có app hoàn chỉnh.

## Cài đặt

Cần có [Git](https://git-scm.com/) và [uv](https://docs.astral.sh/uv/getting-started/installation/). uv tự tải Python 3.12 nếu máy chưa có. Các lệnh dưới đây dùng được trên cả PowerShell (Windows) và bash (Linux, WSL).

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

## Chạy từ mã nguồn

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

Dữ liệu mặc định nằm ở `%LOCALAPPDATA%\FacebookCrawlerProbe` (Windows) hoặc `~/.local/share/facebook-crawler-probe` (Linux), dùng chung với bản đã build trên cùng máy. Muốn tách riêng thì thêm `--data THƯ_MỤC` vào mọi lệnh `login`, `run` và `summary`.

> **Thư mục dữ liệu chứa phiên đăng nhập Facebook.** Không gửi cho ai và không đặt trong thư mục repo. Nên dùng tài khoản phụ, vì Facebook có thể yêu cầu xác minh.

## Kiểm tra mã

```bash
uv run --locked pytest                  # toàn bộ test, chạy song song, mất vài phút
uv run --locked pytest tests/unit       # chỉ test nhanh, vài giây
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
```

Test dùng trang Facebook giả, không cần đăng nhập.

## Build bản chạy trên Windows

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
- [Hướng dẫn thử nghiệm chạy ngầm](docs/thu-nghiem-chay-ngam.md)
- [CI và secret](docs/van-hanh.md)
