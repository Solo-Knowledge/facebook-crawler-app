"""TC-UNIT-07: native identity and rendition survive signed download URL rotation."""

import pytest

from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract


def test_signed_query_rotation_preserves_identity() -> None:
    attachment_identity = require_callable(
        "fbcli.domain.identities", "attachment_identity", tc_id="TC-UNIT-07", business_task="B10"
    )
    first = attachment_identity(
        "9001", "https://cdn.example.invalid/photo?token=synthetic-old&expires=100", "original"
    )
    rotated = attachment_identity(
        "9001", "https://cdn.example.invalid/photo?expires=200&token=synthetic-new", "original"
    )
    assert first.source_identity_key
    assert rotated.source_identity_key == first.source_identity_key
    assert first.variant_key == rotated.variant_key == "original"
    assert "synthetic-old" not in first.source_identity_key
    assert "synthetic-new" not in rotated.source_identity_key
    different = attachment_identity(
        "9002", "https://cdn.example.invalid/photo?token=synthetic-new", "original"
    )
    assert different.source_identity_key != first.source_identity_key


@pytest.mark.parametrize("variant", ["original", "thumbnail", "hd"])
def test_variant_is_separate_from_source_identity(variant: str) -> None:
    attachment_identity = require_callable(
        "fbcli.domain.identities", "attachment_identity", tc_id="TC-UNIT-07", business_task="B10"
    )
    original = attachment_identity("9001", "https://cdn.example.invalid/original", "original")
    rendition = attachment_identity("9001", f"https://cdn.example.invalid/{variant}", variant)
    assert rendition.source_identity_key == original.source_identity_key
    assert rendition.variant_key == variant
