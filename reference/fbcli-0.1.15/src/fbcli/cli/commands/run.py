"""Typer CLI commands for inspecting and controlling crawl runs."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import typer

from fbcli.bootstrap import build_runtime
from fbcli.cli.context import AppContext
from fbcli.cli.output import render_json
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Manage and monitor crawl runs.")


def _ensure_db(app_ctx: AppContext) -> None:
    if not app_ctx.settings.database_url:
        raise CommandError(code="CONFIG_ERROR", message="Database URL not configured")


@app.command("list")
def run_list(
    ctx: typer.Context,
    limit: int = typer.Option(50, "--limit", help="Maximum runs to show."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON list."),
) -> None:
    """List historical crawl runs."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"run", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.list(limit=limit)

    runs = asyncio.run(_action())
    data = {
        "runs": [
            {
                "run_id": str(r.run_id),
                "runtime_status": r.runtime_status,
                "completeness": r.completeness,
                "exit_code": r.exit_code,
            }
            for r in runs
        ]
    }

    if is_json:
        render_json(data)
    else:
        for r in runs:
            typer.echo(f"{r.run_id} | {r.runtime_status} | exit={r.exit_code}")


@app.command("show")
def run_show(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Run UUID to show."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Show details of a crawl run."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"run", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.show(UUID(run_id))

    summary = asyncio.run(_action())
    data = {
        "run_id": str(summary.run_id),
        "runtime_status": summary.runtime_status,
        "completeness": summary.completeness,
        "committed_counts": summary.committed_counts,
        "attachment_counts": summary.attachment_counts,
        "stop_reasons": list(summary.stop_reasons),
        "exit_code": summary.exit_code,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(
            f"Run {summary.run_id}: status={summary.runtime_status}, posts={summary.committed_counts.get('posts', 0)}"
        )


@app.command("cancel")
def run_cancel(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Run UUID to cancel."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Cancel an active crawl run."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"run", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.cancel(UUID(run_id))

    success = asyncio.run(_action())
    if is_json:
        render_json({"run_id": run_id, "cancelled": success})
    else:
        typer.echo(f"Run {run_id} cancel request: {'success' if success else 'failed/denied'}")


@app.command("resume")
def run_resume(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Run UUID to resume."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Resume an interrupted crawl run."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"run", "crawl", "browser", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.resume(UUID(run_id))

    summary = asyncio.run(_action())
    data = {
        "run_id": str(summary.run_id),
        "runtime_status": summary.runtime_status,
        "completeness": summary.completeness,
        "exit_code": summary.exit_code,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(f"Resumed run {run_id} into {summary.run_id}: status={summary.runtime_status}")


@app.command("retry")
def run_retry(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Run UUID to retry."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Retry a failed crawl run."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"run", "crawl", "browser", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.retry(UUID(run_id))

    summary = asyncio.run(_action())
    data = {
        "run_id": str(summary.run_id),
        "runtime_status": summary.runtime_status,
        "completeness": summary.completeness,
        "exit_code": summary.exit_code,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(f"Retried run {run_id} into {summary.run_id}: status={summary.runtime_status}")
