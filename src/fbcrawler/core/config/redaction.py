"""Secret redaction utilities."""

from __future__ import annotations

import re

# Redact password in URI schemes like postgresql://user:password@host/db
_URI_PW_PATTERN = re.compile(r"://([^:]+):([^@]+)@")


def redact(value: str) -> str:
    """Mask credentials, passwords, and sensitive keys."""
    if not value:
        return ""

    result = value
    # Redact password in URI schemes like postgresql://user:password@host/db
    result = _URI_PW_PATTERN.sub(r"://\1:***@", result)

    # Redact secret / key assignments
    result = re.sub(
        r"(?i)\b([a-z0-9_]*(?:secret|password|passwd|token)[a-z0-9_]*|[a-z0-9_]*_key)\s*=\s*([^\s\)\],]+)",
        r"\1=***",
        result,
    )

    # Redact secret assignments with colon (e.g. password: xyz)
    result = re.sub(
        r'(?i)\b([a-z0-9_]*(?:secret|password|passwd|token)[a-z0-9_]*)\s*:\s*([^\s;,"\']+)',
        r"\1: ***",
        result,
    )

    # Redact JSON key-value secrets
    result = re.sub(
        r'(?i)"([a-z0-9_]*(?:secret|password|passwd|token)[a-z0-9_]*)"\s*:\s*"([^"]+)"',
        r'"\1": "***"',
        result,
    )

    # Redact cookie values
    result = re.sub(r"\b(c_user|xs|fr|sb|datr)=([^;\s]+)", r"\1=***", result)

    # Redact signed URL query parameters
    result = re.sub(r"([?&](?:token|sig|signature|access_token)=)([^&\s]+)", r"\g<1>***", result)

    # Redact Bearer tokens
    result = re.sub(r"(?i)\b(bearer\s+)([^\s;,]+)", r"\1***", result)

    # If it looks like a lone token or key
    if (
        result == value
        and len(value) >= 8
        and not any(c.isspace() for c in value)
        and not value.startswith(("/", "http:", "https:"))
    ):
        return "***"

    return result
