"""TC-UNIT-03: proposed B10 pure URL normalization contract; no network lookup."""

import pytest

from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract


@pytest.mark.parametrize(
    ("url", "group_id", "post_id", "comment_id"),
    [
        ("https://www.facebook.com/groups/123/permalink/456/", "123", "456", None),
        ("https://www.facebook.com/groups/123/posts/456/?ref=share", "123", "456", None),
        ("https://m.facebook.com/groups/123?fbid=456", "123", "456", None),
        ("https://www.facebook.com/photo/?fbid=456", None, "456", None),
        ("https://www.facebook.com/groups/123/posts/456/?comment_id=789", "123", "456", "789"),
        ("https://www.facebook.com/groups/123/", "123", None, None),
    ],
    ids=["permalink", "posts", "mobile-fbid", "query-fbid", "comment", "group"],
)
def test_numeric_url_variants_preserve_native_ids(
    url: str, group_id: str | None, post_id: str | None, comment_id: str | None
) -> None:
    normalize_identity = require_callable(
        "fbcli.domain.identities", "normalize_identity", tc_id="TC-UNIT-03", business_task="B10"
    )
    result = normalize_identity(url)
    assert (result.group_id, result.post_id, result.comment_id) == (group_id, post_id, comment_id)
    assert result.status == "RESOLVED"
    assert not result.warnings


def test_vanity_without_lookup_remains_unresolved_with_warning() -> None:
    normalize_identity = require_callable(
        "fbcli.domain.identities", "normalize_identity", tc_id="TC-UNIT-03", business_task="B10"
    )
    result = normalize_identity("https://www.facebook.com/groups/synthetic-vanity/")
    assert result.group_id is None
    assert result.post_id is None
    assert result.comment_id is None
    assert result.status == "UNRESOLVED"
    assert result.warnings
