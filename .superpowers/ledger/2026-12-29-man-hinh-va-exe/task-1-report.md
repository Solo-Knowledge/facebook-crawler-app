# Task 1 report
Status: DONE. Commit: see `git log -1` (feat: tự nâng cấp file SQLite cũ, có sao lưu).
- RED: test_migrations.py failed at import (no migrations module) before implementation.
- GREEN: tests/database + tests/unit = 307 passed; ruff check, ruff format --check, mypy clean. Full pytest run exceeded the 2 min tool timeout (not completed); tests/database and tests/unit pass.
- schema_v1.sql generated from create_all before models changed.
- Backup via sqlite3 backup API (WAL rows included); migrations + user_version in one BEGIN IMMEDIATE; UpgradeError message has only exception class name.
- Changed tests/unit/test_app_cli.py assertion ("file mới" -> "cài bản app mới hơn") because newer-file message changed per brief.
- Used a noqa BLE001 on the broad except in _upgrade.

## Fix round
- Failed-upgrade test now asserts file, error kind, backup path in message, backup exists/v1/rows intact, and closes its connection.
- New test: backup that cannot be written -> UpgradeError, no .bak, version 1.
- Backup is written to `<name>.part` then renamed; a same-second name collision gets a `-N` suffix, so an earlier backup is never deleted or overwritten.
- tests/database + tests/unit: 308 passed; ruff, format, mypy clean.
