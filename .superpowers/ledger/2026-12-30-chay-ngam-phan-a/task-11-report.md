# Task 11 report
Status: DONE_WITH_CONCERNS. Commit: "test: kiểm tra tiến trình ngầm và tác vụ trên bản đóng gói".
- selftest.py: worker check (ProcessStarter.ensure, then within 60 s last_seen_at set and worker not running), Windows task check (install, ACTIVE, run_now, wait for last_task_wake_at, remove in finally, NOT_INSTALLED), SKIP prefix only for the wake line.
- windows_task.py: added WindowsTask.run_now() (schtasks /Run) so the selftest and fakes have a way to wake it.
- run_selftest gained optional starter/task parameters (tests inject fakes); task check runs by default only on win32.
- app.yml: new step fails when schtasks /Query lists FacebookCrawler-.
- Local: ruff, format, mypy, mypy --platform win32 green; test_selftest 12 passed; build_app + packaged --selftest on Linux exit 0 (worker line passed).
## needs-human-check (Windows)
- Task install/ACTIVE/run/remove line; whether wake passed or was skipped on the CI runner (write in PR); schtasks /Query step in app.yml (pwsh syntax, output parsing); no FacebookCrawler- task left.
