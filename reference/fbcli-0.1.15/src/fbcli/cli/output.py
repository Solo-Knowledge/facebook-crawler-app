"""Output rendering and formatting."""

from __future__ import annotations

import json
import sys
from typing import Any

from rich.console import Console

console = Console()
err_console = Console(stderr=True)


def render_json(data: Any) -> None:
    """Print clean JSON document to stdout."""
    sys.stdout.write(json.dumps(data, indent=2, default=str) + "\n")


def print_error(msg: str) -> None:
    """Print error message to stderr."""
    err_console.print(f"[bold red]Error:[/bold red] {msg}")
