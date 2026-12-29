### Task 4: Screens for profiles, groups and sessions

**Files:**
- Create: `web/src/screens/dialogs/ProfilesDialog.tsx`, `web/src/screens/dialogs/GroupConfig.tsx`, `web/src/components/LimitsFields.tsx`, `tests/ui/test_group_settings.py`
- Modify: `web/src/screens/{Groups,Sessions}.tsx`, `web/src/screens/pending/ScheduleDialog.tsx`, `web/src/api/queries.ts`, `web/src/pending/features.ts`, `tests/ui/test_pending_screens.py`
- Delete: `web/src/screens/pending/ProfilesDialog.tsx`

**Interfaces:**
- Consumes: Tasks 2 and 3 endpoints.
- Produces: `LimitsFields({ value: Limits, onChange })`, with checkbox "Đọc bình luận" (off = `comment_posts` 0; on again = 20) and the time shown in minutes, stored in seconds; hook `useProfiles()`.

Sketch of the group list:

```
[Chạy ngay] [Bật] [Tắt] [Cấu hình] [Đổi session] [Xóa nhóm]        [Bộ cấu hình] [Đặt lịch] [Thêm nhóm]
□ Nhóm                Session                  Cấu hình        Bài   Mốc     Trạng thái
□ Việc làm IT         session-01               Mặc định        120   14:02   Rảnh
□ Chợ đồ cũ           session-02 (tạm dừng)    Tự đặt riêng     40   …       Đã tắt
```

- [ ] **Step 1: Write failing UI tests:** create a profile, give it to two selected groups and see its name on both rows; edit it once and see the new values in both; "Tự đặt riêng" for one group; delete a used profile only after choosing a replacement; turn a group off, see "Đã tắt", and see the API message when running it; pause a session, see "Tạm dừng" beside its login status, resume it. Every API error is shown in the dialog.
- [ ] **Step 2:** Implement. `ScheduleDialog` keeps only stage 2 and 3 fields (intervals, hours, stop refreshing after 30 days, priority, media, backfill) and its button becomes "Đặt lịch". Remove keys `crawl-profiles`, `group-toggle`, `session-pause`.
- [ ] **Step 3:** Run `npm --prefix web run build` and `uv run --locked pytest tests/ui`; commit `feat: màn hình bộ cấu hình, bật tắt nhóm, tạm dừng session`.

