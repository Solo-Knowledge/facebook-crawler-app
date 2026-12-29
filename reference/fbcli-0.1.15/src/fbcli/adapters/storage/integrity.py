"""Integrity checks, stream hashing, and object key normalization."""

from __future__ import annotations

import hashlib
from typing import BinaryIO


def build_object_key(prefix: str, digest: str) -> str:
    """Build normalized object key [prefix/]sha256/<first2>/<digest>."""
    clean_prefix = prefix.strip("/")
    normalized_digest = digest.lower()
    first2 = normalized_digest[:2]
    if clean_prefix:
        return f"{clean_prefix}/sha256/{first2}/{normalized_digest}"
    return f"sha256/{first2}/{normalized_digest}"


def verify_stream_sha256(
    stream: BinaryIO,
    expected_sha256: str,
    expected_size: int,
    chunk_size: int = 65536,
) -> tuple[bool, str, int]:
    """Read stream to calculate SHA-256 and total size, returning validity tuple."""
    hasher = hashlib.sha256()
    total_bytes = 0
    expected_lower = expected_sha256.lower()

    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        hasher.update(chunk)
        total_bytes += len(chunk)

    computed_sha256 = hasher.hexdigest().lower()
    is_valid = computed_sha256 == expected_lower and total_bytes == expected_size
    return is_valid, computed_sha256, total_bytes
