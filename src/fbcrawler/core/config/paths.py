"""Paths resolution logic."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """Resolved workspace and runtime paths."""

    base: Path
    profiles: Path
    staging: Path
    logs: Path
    artifacts: Path

    @classmethod
    def create(cls, base: Path) -> Paths:
        """Create Paths rooted at base directory."""
        return cls(
            base=base,
            profiles=base / "profiles",
            staging=base / "staging",
            logs=base / "logs",
            artifacts=base / "artifacts",
        )
