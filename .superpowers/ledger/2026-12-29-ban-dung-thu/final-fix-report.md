
# Final fix wave (fix: sửa lỗi review cuối nhánh)
- try_browser now tests headed (if display) then headless, returns a Vietnamese note, names the failed mode; headed skipped on Linux without DISPLAY and said so. Route uses the note.
- docs/dung-thu.md: privacy list (profiles, staging, db, settings), no report button yet, mask screenshots, step 4 wording, "Mở thử" note.
- Group ids lowercased in collector; TargetRepository.add returns count of really added; API "added" uses it (schema unchanged, openapi not regenerated).
- AGENTS.md layout, ci.yml .nvmrc in both lists + van-hanh.md, Runs/RunDetail show "Không rõ session" (no UI test added).
- RED seen first for 4 new tests; then 431 passed, 1 skipped; ruff, mypy, npm check/build clean.
