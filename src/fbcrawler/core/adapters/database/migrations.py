"""Schema upgrades. Each entry upgrades a file from the version that is its key.

SQLite-only syntax is allowed here and in ``engine.py`` only. A migration runs inside
the transaction opened by the caller and must not commit.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable


def _v1_to_v2(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE worker_profiles ADD COLUMN paused BOOLEAN NOT NULL DEFAULT 0")
    connection.execute(
        "CREATE TABLE crawl_profiles ("
        "id CHAR(32) NOT NULL, "
        "name VARCHAR(120) NOT NULL, "
        "limits JSON NOT NULL, "
        "is_default BOOLEAN NOT NULL, "
        "created_at DATETIME NOT NULL, "
        "PRIMARY KEY (id), "
        "UNIQUE (name))"
    )
    connection.execute(
        "CREATE INDEX ix_post_observations_observed_at ON post_observations (observed_at)"
    )
    connection.execute("CREATE INDEX ix_comments_first_seen_at ON comments (first_seen_at)")
    connection.execute("CREATE INDEX ix_posts_first_seen_at ON posts (first_seen_at)")


def _v2_to_v3(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE target_work ("
        "target_id CHAR(32) NOT NULL, "
        "requested_at DATETIME, "
        "stop_requested BOOLEAN DEFAULT 0 NOT NULL, "
        "holder CHAR(32), "
        "hold_until DATETIME, "
        "started_at DATETIME, "
        "run_id CHAR(32), "
        "progress JSON, "
        "interrupted_count INTEGER DEFAULT 0 NOT NULL, "
        "skipped BOOLEAN DEFAULT 0 NOT NULL, "
        "PRIMARY KEY (target_id), "
        "FOREIGN KEY(target_id) REFERENCES crawl_targets (id) ON DELETE CASCADE)"
    )
    connection.execute(
        "CREATE TABLE worker_state ("
        "id INTEGER NOT NULL, "
        "paused BOOLEAN DEFAULT 0 NOT NULL, "
        "last_seen_at DATETIME, "
        "last_task_wake_at DATETIME, "
        "problem_code VARCHAR(50), "
        "problem_text VARCHAR(500), "
        "PRIMARY KEY (id))"
    )


MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {1: _v1_to_v2, 2: _v2_to_v3}
