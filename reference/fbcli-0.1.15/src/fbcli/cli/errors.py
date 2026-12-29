"""CLI error mapping and exit handling."""

from __future__ import annotations

from fbcli.cli.output import print_error, render_json
from fbcli.domain.errors import CommandError


def handle_error(err: Exception, json_mode: bool = False) -> int:
    """Map domain and system exceptions to CLI exit codes."""
    if isinstance(err, CommandError):
        if json_mode:
            render_json({"error": err.code, "message": err.message})
        else:
            print_error(f"[{err.code}] {err.message}")
        return err.exit_code

    if json_mode:
        render_json({"error": "UNEXPECTED_ERROR", "message": str(err)})
    else:
        print_error(str(err))
    return 1
