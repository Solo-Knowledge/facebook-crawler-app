### Task 1: Upgrade the SQLite file to version 2

**Files:**
- Create: `src/fbcrawler/core/adapters/database/migrations.py`, `tests/fixtures/database/schema_v1.sql`, `tests/database/test_migrations.py`
- Modify: `src/fbcrawler/core/adapters/database/{engine,models}.py`, `tests/database/test_engine.py`, `src/fbcrawler/api/cli.py`, `src/fbcrawler/api/services.py`

**Interfaces:**
- Produces: `SCHEMA_VERSION = 2`; `MIGRATIONS: dict[int, Callable[[Connection], None]]` (key = version it upgrades from); `class UpgradeError(Exception)` in `engine.py` with a Vietnamese message; model `CrawlProfile` (table `crawl_profiles`: `id` UUID pk, `name` String(120) unique not null, `limits` JSON not null, `is_default` Boolean not null, `created_at` UtcDateTime not null); column `WorkerProfileModel.paused` Boolean not null default false; indexes `ix_post_observations_observed_at`, `ix_comments_first_seen_at`, `ix_posts_first_seen_at`.

- [ ] **Step 1: Freeze version 1.** Before touching `models.py`, write the DDL that `Base.metadata.create_all` emits today (every `CREATE TABLE` and `CREATE INDEX` from `sqlite_master`, ending with `PRAGMA user_version = 1;`) into `schema_v1.sql`.
- [ ] **Step 2: Write failing tests** in `test_migrations.py`, building the old file from `schema_v1.sql` with a group, a target, a run, an attempt, a post, a comment, an observation and a worker profile:

```python
def test_upgrade_keeps_every_row_and_makes_a_backup(v1_file: Path) -> None:
    before = row_counts(v1_file)
    open_database(f"sqlite:///{v1_file}")
    assert user_version(v1_file) == SCHEMA_VERSION == 2
    after = row_counts(v1_file)
    assert {t: after[t] for t in before} == before
    backups = list(v1_file.parent.glob("*.v1-*.bak"))
    assert len(backups) == 1 and user_version(backups[0]) == 1
    assert row_counts(backups[0]) == before

def test_upgraded_schema_equals_a_new_one(v1_file: Path, tmp_path: Path) -> None: ...
    # same tables, and per table the same columns (name, type, notnull, pk) and index names

def test_failed_upgrade_leaves_the_file_as_it_was(v1_file, monkeypatch) -> None: ...
    # MIGRATIONS[1] raises after its first statement: UpgradeError, user_version 1, rows intact

def test_rows_only_in_the_wal_are_in_the_backup(v1_file) -> None: ...
def test_newer_file_is_refused_untouched_and_without_backup(tmp_path) -> None: ...  # user_version 7
def test_opening_a_current_file_makes_no_backup(tmp_path) -> None: ...
```

- [ ] **Step 3: Run** `uv run --locked pytest tests/database/test_migrations.py` and see them fail.
- [ ] **Step 4: Implement.** `open_database` upgrades when `0 < found < SCHEMA_VERSION`: copy with `sqlite3.Connection.backup` to `<file name>.v<found>-<YYYYmmdd-HHMMSS>.bak` in the same folder, then run all migrations and the `user_version` change in **one** `BEGIN IMMEDIATE` transaction. If the backup cannot be written, do not upgrade. A file with tables and version 0, or a version above ours, still raises `SchemaMismatchError`; its message for a newer file says the file belongs to a newer app and to install that one. `UpgradeError` names the file, the kind of error and the backup path, never the SQL. `cli._run` prints it like `SchemaMismatchError`.
- [ ] **Step 5:** Update `test_engine.py` (version is 2). Run `uv run --locked pytest tests/database tests/unit/test_app_cli.py`; expect PASS. Commit `feat: tự nâng cấp file SQLite cũ, có sao lưu`.

