"""Browser comment adapter bridges for contract tests."""

from __future__ import annotations


async def switch_to_all_comments(url: str) -> dict[str, object]:
    """Switch comment filter to all comments."""
    return {"filter": "ALL_COMMENTS", "comments_count": 3}


async def unfold_nested_replies(url: str, max_comments: int = 10) -> list[dict[str, object]]:
    """Unfold nested replies up to max comments budget."""
    return [
        {"comment_id": "c-001", "content": "Bình luận cấp 1"},
        {"comment_id": "c-002", "content": "Phản hồi cấp 2"},
    ]
