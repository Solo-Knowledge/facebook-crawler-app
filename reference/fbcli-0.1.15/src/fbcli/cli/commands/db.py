"""Database status and migration commands."""

from __future__ import annotations

from typing import Literal

import typer
from rich.table import Table

from fbcli.adapters.database.engines import open_server
from fbcli.application.migration_import import import_legacy_sqlite
from fbcli.application.system import SystemService
from fbcli.cli.context import AppContext
from fbcli.cli.output import console, render_json
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Manage local and server database schemas.")


@app.command("status")
def status_cmd(
    ctx: typer.Context,
    local: bool = typer.Option(True, "--local", help="Check local SQLite schema status."),
    server: bool = typer.Option(False, "--server", help="Check server database schema status."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Show database schema status."""
    app_ctx: AppContext = ctx.obj
    system = SystemService(app_ctx.paths, app_ctx.settings)
    is_json = json_mode or (app_ctx is not None and app_ctx.json_mode)
    target: Literal["local", "server"] = "server" if server else "local"

    status = system.status(target)
    data = {
        "database": target,
        "initialized": status.initialized,
        "current_revision": status.current,
        "head_revision": status.head,
        "compatible": status.compatible,
    }

    if is_json:
        render_json(data)
    else:
        table = Table(title=f"Database Schema Status ({target.capitalize()})")
        table.add_column("Property", style="cyan")
        table.add_column("Value", style="bold")
        table.add_row("Initialized", str(status.initialized))
        table.add_row("Current Revision", str(status.current or "none"))
        table.add_row("Head Revision", str(status.head))
        table.add_row("Compatible", str(status.compatible))
        console.print(table)


@app.command("migrate")
def migrate_cmd(
    ctx: typer.Context,
    local: bool = typer.Option(True, "--local", help="Migrate local SQLite schema."),
    server: bool = typer.Option(False, "--server", help="Migrate server database schema."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Run database migrations."""
    app_ctx: AppContext = ctx.obj
    system = SystemService(app_ctx.paths, app_ctx.settings)
    is_json = json_mode or (app_ctx is not None and app_ctx.json_mode)
    target: Literal["local", "server"] = "server" if server else "local"

    status = system.migrate(target)
    data = {
        "database": target,
        "status": "UP_TO_DATE",
        "current_revision": status.current,
    }

    if is_json:
        render_json(data)
    else:
        console.print(
            f"[bold green]{target.capitalize()} database migrated to revision {status.current}[/bold green]"
        )


@app.command("import-legacy-local")
def import_legacy_local_cmd(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Import legacy SQLite data into server database."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or (app_ctx is not None and app_ctx.json_mode)
    if not app_ctx.settings or not app_ctx.settings.database_url:
        err = CommandError(
            code="MISSING_DATABASE_CONFIG",
            message="Server database_url is not configured.",
            exit_code=1,
        )
        if is_json:
            render_json({"error": err.code, "message": err.message})
        else:
            console.print(f"[red][{err.code}] {err.message}[/red]")
        raise typer.Exit(err.exit_code)

    session_factory = open_server(app_ctx.settings.database_url)
    res = import_legacy_sqlite(app_ctx.paths.base, session_factory)
    if not res.migrated:
        if is_json:
            render_json(
                {
                    "status": "SKIPPED",
                    "message": "No legacy state.sqlite found to migrate.",
                }
            )
        else:
            console.print("[yellow]No legacy SQLite database found to migrate.[/yellow]")
        return

    data = {
        "status": "MIGRATED",
        "profiles_imported": res.profiles_imported,
        "groups_imported": res.groups_imported,
        "targets_imported": res.targets_imported,
        "grants_imported": res.grants_imported,
    }
    if is_json:
        render_json(data)
    else:
        console.print(
            "[bold green]Legacy SQLite database successfully migrated to server database.[/bold green]"
        )
        console.print(
            f"Profiles: {res.profiles_imported}, Groups: {res.groups_imported}, "
            f"Targets: {res.targets_imported}, Grants: {res.grants_imported}"
        )
