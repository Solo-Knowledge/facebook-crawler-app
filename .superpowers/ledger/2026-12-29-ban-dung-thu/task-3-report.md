# Task 3 report: SQLite và lưu bài

Status: DONE. Commit: `feat: lưu bài và bình luận vào SQLite`.

## RED
Before any implementation, `uv run --locked pytest tests/database` failed at collection:
`ModuleNotFoundError: No module named 'fbcrawler.core.adapters.database.engine'` (tests/database/conftest.py:12).

## GREEN
`uv run --locked pytest tests/database -n0`: 20 passed. Then ruff check, ruff format --check, mypy (strict): clean.
`pytest tests/database tests/unit`: 187 passed (includes the domain-boundary test).

## Files
- src/fbcrawler/core/adapters/database/{__init__,engine,models,content}.py
- core/domain/observations.py: `PersistResult.change` (default "UNCHANGED").
- pyproject.toml, uv.lock: sqlalchemy>=2,<3 (resolved 2.1.10).
- tests/database/{__init__,conftest,test_engine,test_content}.py

## Decisions (ambiguities)
- Version check opens the file read-only with sqlite3 before any engine exists, so a mismatched file is never touched (WAL pragma would change the header). Only files that have tables are checked; empty/new files get created, `PRAGMA user_version=1` and one `app_metadata` row.
- Only `sqlite` / `sqlite+pysqlite` URLs accepted; error text uses only the backend name, never the URL.
- Writes use `BEGIN IMMEDIATE` (execution option `write_lock`, set per ingest session) to avoid SQLITE_BUSY on read-to-write upgrade; reads use plain BEGIN.
- SQLAlchemy wraps the ValueError from naive datetimes in StatementError (message contains parameters, i.e. content); `_write` unwraps it to a plain ValueError and rolls back.
- `result.change` is computed per call; `post_observations.content_change` keeps the first class within an attempt.
- Content rules: empty/None content keeps stored; full vs truncated stored: truncated read never replaces full; full read replaces truncated and counts UNCHANGED if it extends the stored text (prefix minus trailing ellipsis), else CHANGED; first content for a row with none is UNCHANGED.
- Comments step: creates the post only if missing (then change NEW), never touches an existing post; does not overwrite `content_outcome`; evidence dicts are merged. Nested `CommentDraft.replies` are flattened (parent = enclosing comment).
- `evidence["truncated_comments"] > 0`: a shorter incoming text never replaces a longer stored one.
- media_count = photo + video attachments of the post; no attachment table or source_url is stored.
- Not ported on purpose: checkpoint/metrics updates of the CLI ingest (not in the brief), file/attachment/lease/coverage tables. Refresh columns on `posts` kept.
- `PostRow.change` falls back to "UNCHANGED" when the observation has none; `posts_of_run` sorts by published_at desc, nulls last.

## Concerns
- Metrics/checkpoint on attempts are not updated by ingest; the worker task will need to do it.
- Task 3 has no race test for two concurrent writers.

## Review fixes (commit `fix: sửa lỗi review Task 3`)
- engine: `create_engine(..., hide_parameters=True)`, so IntegrityError etc. carry no `[parameters: ...]`. Test `test_statement_errors_carry_no_content` (NOT NULL permalink; checks str, repr and caplog DEBUG).
- `_post_row`: change class is order-independent (NEW > CHANGED > UNCHANGED over the observations of the run; detail uses the latest run that saw the post); media_count = max. Test `test_post_row_change_does_not_depend_on_read_order`.
- Post created by the comments step is stored as `content_truncated=True`; later full feed read is UNCHANGED and clears it.
- Same text re-read in full clears `content_truncated`.
- `_post_detail` loads only comment authors; test_engine uses `pytest.raises(StatementError)` and `.orig`, no type-ignore.
- RED (src stashed, tests kept): `pytest tests/database -n0` -> 3 failed, 22 passed (untrusted-text, clear-flag and one more of the new tests).
- GREEN: `uv run --locked pytest tests/database tests/unit` -> 192 passed; ruff check, ruff format --check, mypy all clean.
