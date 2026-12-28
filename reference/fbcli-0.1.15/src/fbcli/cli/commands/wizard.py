"""Typer command for interactive wizard."""

from __future__ import annotations

import typer

from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import run_interactive_wizard

app = typer.Typer(help="Interactive wizard console.")


@app.callback(invoke_without_command=True)
def wizard_main(ctx: typer.Context) -> None:
    """Launch interactive wizard console."""
    app_ctx: AppContext = ctx.obj
    run_interactive_wizard(app_ctx)
