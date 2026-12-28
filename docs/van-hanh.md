# CI và secret

| Workflow | Khi nào chạy | Làm gì |
| --- | --- | --- |
| `CI` | PR vào `main`, push vào `main` | Kiểm tra định dạng và kiểu; test trên Linux và Windows |
| `Execute plan` | Chạy tay | Cho Claude thực thi một plan trên GitHub rồi mở PR, qua [plan-runner](https://github.com/Solo-Knowledge/plan-runner) |

CI không cần secret. Workflow build bản thử cho Windows nằm trong Task 7 của kế hoạch 1.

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
