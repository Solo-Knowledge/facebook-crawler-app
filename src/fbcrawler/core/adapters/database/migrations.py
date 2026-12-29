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


MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {1: _v1_to_v2}
