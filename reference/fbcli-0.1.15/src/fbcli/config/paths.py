"""Paths resolution logic."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """Resolved workspace and runtime paths."""

    base: Path
    state_db: Path
    profiles: Path
    staging: Path
    logs: Path
    artifacts: Path

    @classmethod
    def create(cls, base: Path) -> Paths:
        """Create Paths rooted at base directory."""
        return cls(
            base=base,
            state_db=base / "state.sqlite",
            profiles=base / "profiles",
            staging=base / "staging",
            logs=base / "logs",
            artifacts=base / "artifacts",
        )


def resolve_paths(
    env_file: Path | None,
    executable: Path,
    source_root: Path | None,
) -> Paths:
    """Resolve paths relative to env file or source root, never CWD."""
    if env_file is not None:
        base_dir = env_file.parent / ".local"
    elif source_root is not None:
        base_dir = source_root / ".local"
    else:
        base_dir = executable.parent.parent / ".local"

    return Paths(
        base=base_dir,
        state_db=base_dir / "state.sqlite",
        profiles=base_dir / "profiles",
        staging=base_dir / "staging",
        logs=base_dir / "logs",
        artifacts=base_dir / "artifacts",
    )
