### Task 7: Reports screen

**Files:**
- Modify: `web/src/screens/Reports.tsx` (split parts into `web/src/screens/reports/` if it passes 250 lines), `web/src/api/queries.ts`, `web/src/format.ts`, `web/src/pending/{features,samples}.ts`, `tests/ui/test_pending_screens.py`
- Create: `tests/ui/test_reports.py`

- [ ] **Step 1: Write failing UI tests** over seeded data: the default is the last 7 Vietnam days including today; the four tables show the seeded figures; filters by group and session change them; a removed group is still selectable, marked "(đã xóa)"; with a session filter new comments say "Không tách được theo session"; late runs say "Chưa có lịch" and files "Chưa triển khai"; no data shows "Chưa có dữ liệu trong khoảng này"; an API error is shown.
- [ ] **Step 2:** Implement with the tables that exist now. Percentages are of COMPLETE + PARTIAL + FAILED, "—" when that is 0; first, stopped and interrupted runs have rows of their own, and comment results one row. Keep the sentence "Mỗi bài tính một lần mỗi ngày, theo thứ tự mới, có thay đổi, không đổi. Số của nhiều ngày là tổng các ngày." and add "Một bài có thể được nhiều session gặp, nên tổng các session có thể lớn hơn tổng chung." Refetch when the queue changes. Remove key `reports` and the unused samples.
- [ ] **Step 3:** Build, run `uv run --locked pytest tests/ui`, commit `feat: màn hình Báo cáo dùng số liệu thật`.

