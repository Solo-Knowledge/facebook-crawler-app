# Task 4 report

Status: DONE (with concern below).

RED: tests/ui/test_group_settings.py first run: 7 failed (UI absent). GREEN after implementation: tests/ui 31 passed.
Also green: npm --prefix web run build, ruff check, ruff format --check, mypy.

Done: LimitsFields (checkbox "Đọc bình luận", off=0, on=20, minutes<->seconds), useProfiles, dialogs/ProfilesDialog (list, create, edit, delete with replacement select required when group_count>0, default not deletable, API errors in dialog), dialogs/GroupConfig (profile or "Tự đặt riêng"), Groups (Bật/Tắt/Cấu hình, "Cấu hình" column with name + "N bài · M phút", "Đã tắt", "(tạm dừng)" beside session), Sessions (Tạm dừng/Tiếp tục + "Tạm dừng" tag), ScheduleDialog (stage 2/3 only, button "Đặt lịch", still pending/locked/labelled). Removed keys crawl-profiles, group-toggle, session-pause (features.ts, EXPECTED, OPENERS); deleted screens/pending/ProfilesDialog.tsx. No samples became unused.

Choices where brief silent: schedule pending title now "Lịch chạy của nhóm"; the Groups top button "Đặt lịch và giới hạn" renamed "Đặt lịch"; profile form is always visible under the list; dialog "Cấu hình nhóm" with 1 group that has own limits opens in own mode.
Note: UI test for pause calls services.sessions.start() first (app does this at launch), otherwise the API returns 500 LookupError for an adopted-but-unsynced session.
Not visually inspected.

Concern: a full `uv run --locked pytest` (no path) did not finish within ~10 min in this sandbox; tests/ui and tests/api finish fine. Cause not investigated.
