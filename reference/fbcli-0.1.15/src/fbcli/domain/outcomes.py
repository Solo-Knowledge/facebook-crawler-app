"""Domain outcome types and runtime execution status enums."""

from __future__ import annotations

from enum import Enum


class RuntimeStatus(str, Enum):
    """Runtime status for crawl runs, attempts, and process execution."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"
    UNKNOWN = "UNKNOWN"
