"""Main Typer CLI application assembly."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

import typer

from fbcli import __version__
from fbcli.application.system import SystemService
from fbcli.cli.commands import crawl, db, doctor, file, group, profile, run, wizard
from fbcli.cli.context import AppContext
from fbcli.cli.errors import handle_error
from fbcli.cli.output import render_json
from fbcli.cli.shell.wizard import run_interactive_wizard
from fbcli.config.resolver import load_settings

app = typer.Typer(
    help="Facebook Crawler CLI: manage profiles, crawl groups, and sync attachments.",
    no_args_is_help=False,
    add_completion=False,
)

app.add_typer(doctor.app, name="doctor")
app.add_typer(db.app, name="db")
app.add_typer(profile.app, name="profile")
app.add_typer(group.app, name="group")
app.add_typer(crawl.app, name="crawl")
app.add_typer(run.app, name="run")
app.add_typer(file.app, name="file")
app.add_typer(wizard.app, name="wizard")


@app.command("init")
def init_cmd(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Initialize local workspace and run local database migrations."""
    app_ctx: AppContext = ctx.obj
    system = SystemService(app_ctx.paths)
    status = system.init_workspace()
    is_json = json_mode or (app_ctx is not None and app_ctx.json_mode)

    data = {
        "status": "INITIALIZED",
        "base_path": str(app_ctx.paths.base),
        "state_db": str(app_ctx.paths.state_db),
        "current_revision": status.current,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(
            f"Initialized local workspace at {app_ctx.paths.base} (revision {status.current})"
        )


def version_callback(value: bool) -> None:
    if value:
        typer.echo(f"fbcli {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main_callback(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-v",
        callback=version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
    env_file: Path | None = typer.Option(
        None, "--env-file", envvar="FBCLI_ENV_FILE", help="Path to .env file."
    ),
    database_url: str | None = typer.Option(
        None, "--database-url", envvar="FBCLI_DATABASE_URL", help="Database connection URL."
    ),
    minio_endpoint: str | None = typer.Option(
        None, "--minio-endpoint", envvar="FBCLI_MINIO_ENDPOINT", help="MinIO endpoint."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Root options resolver. Executes without creating state files."""
    executable = Path(os.path.abspath(sys.executable))
    source_root = Path(__file__).resolve().parent.parent.parent.parent

    if env_file is None:
        candidates = [
            executable.parent / ".env",
            Path.cwd() / ".env",
            source_root / ".env",
        ]
        for c in candidates:
            if c.is_file():
                env_file = c
                break

    overrides = {
        "database_url": database_url,
        "minio_endpoint": minio_endpoint,
    }

    if isinstance(ctx.obj, AppContext):
        existing_ctx = ctx.obj
        if env_file is None and existing_ctx.env_file is not None:
            env_file = existing_ctx.env_file
        if database_url is None and existing_ctx.settings and existing_ctx.settings.database_url:
            overrides["database_url"] = existing_ctx.settings.database_url
        if (
            minio_endpoint is None
            and existing_ctx.settings
            and existing_ctx.settings.minio_endpoint
        ):
            overrides["minio_endpoint"] = existing_ctx.settings.minio_endpoint

    settings, paths = load_settings(
        env_file=env_file,
        environ=os.environ,
        executable=executable,
        source_root=source_root,
        overrides=overrides,
    )

    if isinstance(ctx.obj, AppContext) and ctx.obj.paths is not None:
        paths = ctx.obj.paths

    app_ctx = AppContext(
        settings=settings,
        paths=paths,
        json_mode=json_mode,
        env_file=env_file,
    )
    ctx.obj = app_ctx

    if ctx.invoked_subcommand is None:
        if sys.stdin.isatty():
            run_interactive_wizard(app_ctx)
        else:
            typer.echo(ctx.get_help())
            raise typer.Exit()


def create_app() -> typer.Typer:
    """Return the configured Typer app instance."""
    return app


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for python -m fbcli and console script."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        if argv is not None:
            old_argv = list(sys.argv)
            sys.argv = ["fbcli", *argv]
            try:
                app()
            finally:
                sys.argv = old_argv
        else:
            app()
        return 0
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    except KeyboardInterrupt:
        return 130
    except Exception as err:  # noqa: BLE001
        ctx_obj = getattr(app, "obj", None)
        json_flag = getattr(ctx_obj, "json_mode", False)
        return handle_error(err, json_mode=json_flag)
