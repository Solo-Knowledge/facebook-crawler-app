"""One way to read a group address, for the probe and the app."""

from __future__ import annotations

import pytest

from fbcrawler.core.domain.groups import parse_group_url


@pytest.mark.parametrize(
    "text",
    [
        "https://www.facebook.com/groups/YeuCayCanh/",
        "m.facebook.com/groups/yeucaycanh",
        "https://facebook.com/groups/yeucaycanh/posts/12/?ref=share",
        " https://web.facebook.com/groups/yeucaycanh ",
    ],
)
def test_same_group_from_any_url(text: str) -> None:
    info = parse_group_url(text)
    assert info.external_id == "yeucaycanh"
    assert info.canonical_url == "https://www.facebook.com/groups/yeucaycanh/"
    assert info.name is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "https://evil.com/groups/1",
        "https://www.facebook.com/groups/feed",
        "https://facebook.com.evil.example/groups/1",
        "https://www.facebook.com/groups/",
    ],
)
def test_other_addresses_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_group_url(text)
