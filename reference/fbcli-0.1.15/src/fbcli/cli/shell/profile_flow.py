"""Profile drill-down management, pagination, and multi-select group targeting."""

from __future__ import annotations

from collections.abc import Callable


def paginate_items[T](items: list[T], page: int, page_size: int = 10) -> list[T]:
    """Return slice of items for given 1-indexed page."""
    start = (page - 1) * page_size
    end = start + page_size
    return items[start:end]


def filter_items[T](items: list[T], query: str, key: Callable[[T], str] | None = None) -> list[T]:
    """Filter items containing query string (case-insensitive)."""
    q = query.strip().lower()
    if not q:
        return items

    result: list[T] = []
    for item in items:
        target_str = key(item).lower() if key is not None else str(item).lower()
        if q in target_str:
            result.append(item)
    return result


def toggle_selection(selected: set[str], item_id: str) -> None:
    """Toggle membership of item_id in selected set."""
    if item_id in selected:
        selected.remove(item_id)
    else:
        selected.add(item_id)


def generate_headless_command(
    profile: str | None = None,
    group: str | None = None,
    max_posts: int | None = None,
    max_comments_per_post: int | None = None,
    subcommand: str = "discover",
    all_targets: bool = False,
    from_date: str | None = None,
    until_date: str | None = None,
) -> str:
    """Generate one-shot CLI command string for headless background execution."""
    cmd_parts = ["fbcli", "crawl", subcommand]
    if all_targets:
        cmd_parts.append("--all")
    elif group is not None:
        for g in [x.strip() for x in group.split(",") if x.strip()]:
            cmd_parts.extend(["--group", g])
    if subcommand in ("discover", "activity", "backfill") and max_posts is not None:
        cmd_parts.extend(["--max-posts", str(max_posts)])
    elif subcommand == "comments" and max_comments_per_post is not None:
        cmd_parts.extend(["--max-comments-per-post", str(max_comments_per_post)])
    if from_date is not None:
        cmd_parts.extend(["--from", from_date])
    if until_date is not None:
        cmd_parts.extend(["--until", until_date])
    return " ".join(cmd_parts)
