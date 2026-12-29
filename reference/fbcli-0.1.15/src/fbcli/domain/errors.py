"""Domain error types."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CommandError(Exception):
    """Application-level error with structured exit code."""

    code: str
    message: str
    exit_code: int = 1

    def __post_init__(self) -> None:
        super().__init__(f"[{self.code}] {self.message}")
