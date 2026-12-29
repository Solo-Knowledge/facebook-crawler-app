### Task 3: SQLite và lưu bài

**Files:**
- Create: `core/adapters/database/__init__.py`, `engine.py`, `models.py`, `content.py`
- Modify: `pyproject.toml` (thêm `sqlalchemy>=2,<3`), `core/domain/observations.py`
- Test: `tests/database/__init__.py`, `tests/database/conftest.py`, `tests/database/test_engine.py`, `tests/database/test_content.py`

**Interfaces:**
- Produces:
  - `open_database(url: str) -> SessionFactory`; `SCHEMA_VERSION = 1`; `UnsupportedDatabaseError`, `SchemaMismatchError` (có `path`).
  - `ContentRepository(factory).ingest_post(attempt_id: UUID, group_id: UUID, draft: PostDraft, observation: Observation) -> PersistResult` (async) cho bước đọc feed.
  - `ContentRepository.ingest_comments(attempt_id, group_id, draft, observation) -> PersistResult` (async) cho bước đọc bình luận.
  - `ContentRepository.posts_of_run(run_id: UUID) -> list[PostRow]`, `post_detail(post_id: UUID) -> PostDetail | None` (async, dataclass).
    - `PostRow(id, permalink, author, content, published_at, published_at_raw, change, comment_count, media_count, truncated)`
    - `PostDetail(post: PostRow, comments: tuple[CommentRow, ...])`, `CommentRow(id, parent_id, author, content, published_at, published_at_raw)`
  - `PersistResult` thêm `change: str` (`NEW`, `CHANGED`, `UNCHANGED`).
  - Fixture `database` (SessionFactory trên file SQLite tạm) và `attempt` (nhóm và lượt có sẵn).

- [ ] **Step 1: Viết test cho engine:** mở hai lần file cũ vẫn dùng được; `PRAGMA user_version` khác 1 trên file có bảng → `SchemaMismatchError` và file không đổi từng byte; `mssql+pymssql://…` và `postgresql+psycopg://…` → `UnsupportedDatabaseError` và thông báo không chứa mật khẩu; datetime đọc ra có `tzinfo` UTC; ghi datetime không có múi giờ → `ValueError`.
- [ ] **Step 2: Viết test cho lưu bài**

```python
async def test_change_classes(...):
    assert (await ingest(content="A")).change == "NEW"
    assert (await ingest(content="A")).change == "UNCHANGED"
    assert (await ingest(content="B")).change == "CHANGED"
    assert count(Post) == 1

async def test_truncated_read_keeps_the_full_text(...):
    await ingest(content="Nội dung đầy đủ")
    result = await ingest(content="Nội dung…", truncated=True)
    assert result.change == "UNCHANGED"
    assert stored().content == "Nội dung đầy đủ"

async def test_full_read_replaces_a_truncated_one_without_counting_as_a_change(...)
async def test_missing_content_keeps_the_stored_text(...)
async def test_comments_step_does_not_touch_the_post(...):
    await ingest(content="A", author="Người A")
    await ingest_comments(content="A khác", author=None)
    assert (stored().content, stored_author()) == ("A", "Người A")
    assert (await ingest(content="A")).change == "UNCHANGED"

async def test_comments_are_not_duplicated_and_replies_find_their_parent(...)
async def test_truncated_comments_keep_the_longer_stored_text(...)
async def test_same_post_id_in_two_groups_is_two_posts(...)
async def test_media_are_counted_but_not_stored(...):   # media_count == 2 and no source_url anywhere in the file
async def test_failure_inside_one_post_saves_nothing_of_it(...)
```

- [ ] **Step 3:** `uv run --locked pytest tests/database` → FAIL.
- [ ] **Step 4: Viết mã.** Chuyển từ `CLI/adapters/database/server/`: các bảng `app_metadata`, `groups`, `crawl_targets`, `worker_nodes`, `profile_accounts`, `worker_profiles`, `group_access_grants`, `actors`, `posts`, `comments`, `crawl_runs`, `crawl_attempts`, `post_observations`; giữ tên bảng, cột và ràng buộc. Không tạo bảng file, đính kèm, lease và coverage. Thêm cột:
  - `posts.content_truncated` (bool, mặc định false)
  - `post_observations.content_change` (String 16, null được), `post_observations.media_count` (int, null được)

  Cột thời gian dùng một `TypeDecorator` gắn UTC. Mỗi kết nối bật `foreign_keys=ON`, `journal_mode=WAL`, chờ khóa 5 giây. Bài bị cắt chữ khi `evidence["is_truncated"]` là true. Với bình luận, `evidence["truncated_comments"] > 0` thì không thay nội dung đã lưu bằng nội dung ngắn hơn. `ingest_comments` chỉ tạo bài nếu bài chưa có; `media_count` tính ảnh và video của bài. Một bài được đọc lại trong cùng một lượt giữ phân loại đầu tiên.
- [ ] **Step 5:** Chạy lại → PASS. Commit `feat: lưu bài và bình luận vào SQLite`.

