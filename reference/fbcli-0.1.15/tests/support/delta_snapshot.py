from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine, inspect, text


@dataclass(frozen=True)
class SnapshotState:
    groups_count: int
    targets_count: int
    posts_count: int
    comments_count: int
    files_count: int


@dataclass(frozen=True)
class SnapshotDiff:
    groups_delta: int
    targets_delta: int
    posts_delta: int
    comments_delta: int
    files_delta: int


class DatabaseSnapshot:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def capture(self) -> SnapshotState:
        inspector = inspect(self.engine)
        table_names = set(inspector.get_table_names())

        with self.engine.begin() as conn:
            groups = (
                conn.scalar(text("SELECT count(*) FROM groups")) if "groups" in table_names else 0
            )
            targets = (
                conn.scalar(text("SELECT count(*) FROM crawl_targets"))
                if "crawl_targets" in table_names
                else (
                    conn.scalar(text("SELECT count(*) FROM targets"))
                    if "targets" in table_names
                    else 0
                )
            )
            posts = (
                conn.scalar(text("SELECT count(*) FROM posts")) if "posts" in table_names else 0
            )
            comments = (
                conn.scalar(text("SELECT count(*) FROM comments"))
                if "comments" in table_names
                else 0
            )

        return SnapshotState(
            groups_count=int(groups or 0),
            targets_count=int(targets or 0),
            posts_count=int(posts or 0),
            comments_count=int(comments or 0),
            files_count=0,
        )

    def diff(self, before: SnapshotState, after: SnapshotState) -> SnapshotDiff:
        return SnapshotDiff(
            groups_delta=after.groups_count - before.groups_count,
            targets_delta=after.targets_count - before.targets_count,
            posts_delta=after.posts_count - before.posts_count,
            comments_delta=after.comments_count - before.comments_count,
            files_delta=after.files_count - before.files_count,
        )
