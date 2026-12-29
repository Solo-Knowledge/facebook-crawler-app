"""CLI context object holding resolved config and flags."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fbcli.config.paths import Paths
from fbcli.config.settings import Settings


@dataclass
class AppContext:
    """CLI execution context passed to subcommands."""

    settings: Settings
    paths: Paths
    json_mode: bool = False
    env_file: Path | None = None
