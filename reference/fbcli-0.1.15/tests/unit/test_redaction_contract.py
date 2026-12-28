"""TC-UNIT-08: a URI match must not terminate redaction of other secrets."""

import pytest

from fbcli.config.redaction import redact

pytestmark = pytest.mark.contract


def test_redaction_masks_all_secrets_in_one_message() -> None:
    message = (
        "DATABASE_URL=postgresql://fixture_user:DB_SENTINEL_62@127.0.0.1/disposable "
        "FBCLI_MINIO_SECRET_KEY=MINIO_SENTINEL_73 "
        "Cookie: c_user=COOKIE_USER_SENTINEL_84; xs=COOKIE_SESSION_SENTINEL_95 "
        "source=https://cdn.example.invalid/file?token=SIGNED_SENTINEL_16&expires=2000000000"
    )
    rendered = redact(message)
    leaked = [
        sentinel
        for sentinel in (
            "DB_SENTINEL_62",
            "MINIO_SENTINEL_73",
            "COOKIE_USER_SENTINEL_84",
            "COOKIE_SESSION_SENTINEL_95",
            "SIGNED_SENTINEL_16",
        )
        if sentinel in rendered
    ]
    assert not leaked, f"TC-UNIT-08 (B01): unmasked secret categories: {len(leaked)}"
    assert isinstance(rendered, str)
    assert rendered
