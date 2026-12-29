### Task 2: Quét nhóm đã tham gia có bằng chứng

Hàm hiện tại coi trang đăng nhập hoặc trang tải chậm là "đã quét xong, 0 nhóm".

**Files:**
- Modify: `core/adapters/browser/facebook/groups.py`, `core/adapters/browser/runtime.py`
- Test: `tests/browser/test_joined_groups.py`

**Interfaces:**
- Consumes: `detect_page_state`, `ticks` (`page_helpers.py`), `serve` (`tests/support/facebook.py`).
- Produces: `scan_joined_groups(context, max_scrolls: int, on_batch, url: str | None = None, end_wait_ms: int = 5000) -> ScanEvidence`; `BrowserRuntime.scan_joined_groups(ref, on_batch, max_scrolls: int = 100, end_wait_ms: int = 5000) -> ScanEvidence`.

- [ ] **Step 1: Viết test**

```python
async def test_login_page_is_a_failure(...):       # (outcome, stop_reason) == ("FAILED", "LOGIN_REQUIRED")
async def test_checkpoint_is_a_failure(...):       # ("FAILED", "CHALLENGED")
async def test_no_groups_is_not_complete(...):     # ("UNVERIFIED", "NO_GROUPS_FOUND")
async def test_waits_for_a_slow_batch(...):        # second batch 1.5 s after scrolling, end_wait_ms=3000: both groups, COMPLETE
async def test_scroll_budget_is_partial(...):      # ("PARTIAL", "SCROLL_BUDGET")
async def test_name_comes_from_the_link_with_text(...):
    # image link without text first, then "Nhóm giả\nLần hoạt động gần nhất: 2 giờ trước"
    assert found == [GroupInfo("123", "Nhóm giả", "https://www.facebook.com/groups/123/")]
async def test_post_links_do_not_name_a_group(...) # /groups/123/posts/9/ alone yields nothing
```

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_joined_groups.py` → FAIL.
- [ ] **Step 3: Sửa hàm.** Mỗi nhóm chỉ giao một lần, khi đã có tên hoặc khi kết thúc quét. Kiểm tra trạng thái trang sau khi mở và trước khi kết luận hết. Lỗi mở trang chỉ ghi `NAVIGATION_FAILED`, không kèm thông điệp.
- [ ] **Step 4:** Chạy lại → PASS.
- [ ] **Step 5:** Commit `fix: quét nhóm đã tham gia không báo đủ khi thiếu bằng chứng`.

