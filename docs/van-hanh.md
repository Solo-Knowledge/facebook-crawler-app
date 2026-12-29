# CI và secret

| Workflow | Khi nào chạy | Làm gì |
| --- | --- | --- |
| `CI` | PR vào `main` hoặc push vào `main`, khi có đụng `src/`, `tests/`, `scripts/`, `packaging/`, `web/`, `pyproject.toml`, `uv.lock`, `.python-version`, `.nvmrc` hoặc chính workflow | Job `quality`: định dạng và kiểu. Job `unit`: `tests/unit`, `tests/database`, `tests/api` trên Linux và Windows. Job `browser`: `tests/browser` và `tests/ui` trên Linux và Windows (cần Node.js theo `.nvmrc`). Job `web`: dựng lại `openapi.json` và `schema.d.ts` rồi so với bản đã commit, sau đó build giao diện |
| `Probe` | Chạy tay; PR đụng `packaging/`, `scripts/build_probe.py`, `src/fbcrawler/`, `pyproject.toml`, `uv.lock` hoặc chính workflow | Build bản thử cho Windows, chạy `selftest` từ một thư mục khác, lưu artifact `fbcrawler-probe-windows` 14 ngày (hiện cài đặt của repo giới hạn còn 3 ngày) |
| `App` | Chạy tay; PR đụng `packaging/`, `scripts/build_app.py`, `src/fbcrawler/`, `web/`, `pyproject.toml`, `uv.lock` hoặc chính workflow | Build `FacebookCrawler.exe` cho Windows, chép sang `C:\Thử app crawl`, bỏ Node.js, uv và Python khỏi `PATH`, chạy `--selftest` (có mở cửa sổ app và thử Edge của máy), kiểm tra không còn tiến trình, lưu artifact `FacebookCrawler-windows` 14 ngày |
| `Execute plan` | Chạy tay | Cho Claude thực thi một plan trên GitHub rồi mở PR, qua [plan-runner](https://github.com/Solo-Knowledge/plan-runner) |

Chỉ sửa tài liệu thì `CI`, `Probe` và `App` không chạy. Khi thêm thư mục mã nguồn mới, nhớ thêm vào `paths` của `ci.yml` (cả hai danh sách, phải giống nhau). Nếu sau này đặt `CI` làm check bắt buộc cho `main`, PR chỉ sửa tài liệu sẽ bị kẹt ở trạng thái chờ; khi đó cần đổi cách lọc.

`CI`, `Probe` và `App` không cần secret. Cách dùng artifact của `Probe`: [hướng dẫn thử nghiệm chạy ngầm](thu-nghiem-chay-ngam.md); của `App`: [hướng dẫn dùng thử bản .exe](dung-thu.md). Trên máy, bản `.exe` build bằng `uv run --locked --all-groups python scripts/build_app.py` (kết quả ở `dist/FacebookCrawler`, cần Node.js). Job `App` được thiết kế để chứng minh bản build mở được, tự kiểm tra và dọn sạch tiến trình trên runner, nhưng lần chạy đầu tiên trên `windows-latest` ở pull request phải xanh thì mới tin được (chưa chạy khi viết dòng này); nó không thay cho việc thử bằng tay trên máy Windows thật (cửa sổ, SmartScreen, mở lần hai, hộp hỏi khi đóng).

Build bản thử trên máy (kết quả ở `dist/fbcrawler-probe`, trên Linux chỉ để kiểm tra):

```bash
uv run --locked --all-groups python scripts/build_probe.py
```

`Execute plan` cần hai secret:

| Secret | Là gì |
| --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | Token gói đăng ký Claude, tạo bằng `claude setup-token`. Có thể thay bằng `ANTHROPIC_API_KEY` |
| `PLAN_RUNNER_TOKEN` | GitHub PAT fine-grained, có quyền Contents, Pull requests và Workflows (read/write) trên repo này |

```bash
gh secret set CLAUDE_CODE_OAUTH_TOKEN -R Solo-Knowledge/facebook-crawler-app
gh secret set PLAN_RUNNER_TOKEN -R Solo-Knowledge/facebook-crawler-app
```

Lệnh sẽ hỏi giá trị; đừng ghi giá trị vào dòng lệnh. Repo này public: không commit `.env`, cookie hay dữ liệu đã thu thập.
