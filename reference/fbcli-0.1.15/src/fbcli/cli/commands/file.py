"""Typer CLI commands for managing attachment files and version transfers."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import typer
from rich.table import Table

from fbcli.bootstrap import build_runtime
from fbcli.cli.context import AppContext
from fbcli.cli.output import console, render_json
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Manage attachment files and version transfers.")


def _ensure_db(app_ctx: AppContext) -> None:
    if not app_ctx.settings.database_url:
        raise CommandError(code="CONFIG_ERROR", message="Database URL not configured")


@app.command("list")
def file_list(
    ctx: typer.Context,
    limit: int = typer.Option(50, "--limit", help="Maximum versions to show."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """List attachment versions and their transfer status."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"server_db", "storage"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import resolve_storage

            factory = open_server(app_ctx.settings.database_url or "")
            storage = resolve_storage(factory, app_ctx.settings)
            svc = runtime.get_file_service(storage.id, storage.bucket)
            return await svc.list(limit=limit)

    try:
        versions = asyncio.run(_action())
    except CommandError as err:
        if is_json:
            render_json({"error": err.code, "message": err.message})
        else:
            typer.echo(f"[{err.code}] {err.message}")
        raise typer.Exit(err.exit_code)

    data = {
        "versions": [
            {
                "version_id": str(v.id),
                "attachment_id": str(v.attachment_id),
                "file_id": str(v.file_id) if v.file_id else None,
                "transfer_status": v.transfer_status,
                "retry_count": v.retry_count,
                "last_error_code": v.last_error_code,
            }
            for v in versions
        ]
    }

    if is_json:
        render_json(data)
    else:
        table = Table(title="Attachment Versions")
        table.add_column("Version ID", style="cyan")
        table.add_column("Status", style="bold")
        table.add_column("File ID", style="dim")
        table.add_column("Retries", style="magenta")
        table.add_column("Error", style="red")
        for v in versions:
            table.add_row(
                str(v.id),
                v.transfer_status,
                str(v.file_id) if v.file_id else "none",
                str(v.retry_count),
                v.last_error_code or "none",
            )
        console.print(table)


@app.command("show")
def file_show(
    ctx: typer.Context,
    version_id: str = typer.Argument(..., help="Attachment version UUID."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Show details of an attachment version."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"server_db", "storage"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import resolve_storage

            factory = open_server(app_ctx.settings.database_url or "")
            storage = resolve_storage(factory, app_ctx.settings)
            svc = runtime.get_file_service(storage.id, storage.bucket)
            return await svc.show(UUID(version_id))

    try:
        v = asyncio.run(_action())
    except CommandError as err:
        if is_json:
            render_json({"error": err.code, "message": err.message})
        else:
            typer.echo(f"[{err.code}] {err.message}")
        raise typer.Exit(err.exit_code)

    data = {
        "version_id": str(v.id),
        "attachment_id": str(v.attachment_id),
        "file_id": str(v.file_id) if v.file_id else None,
        "transfer_status": v.transfer_status,
        "source_url": v.source_url,
        "source_page_url": v.source_page_url,
        "expected_sha256": v.expected_sha256,
        "expected_byte_size": v.expected_byte_size,
        "planned_object_key": v.planned_object_key,
        "retry_count": v.retry_count,
        "last_error_code": v.last_error_code,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(f"Version {v.id}: status={v.transfer_status}, file_id={v.file_id or 'none'}")


@app.command("retry")
def file_retry(
    ctx: typer.Context,
    version_id: str = typer.Argument(..., help="Attachment version UUID to retry."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Retry transfer for an attachment version."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"server_db", "storage", "crawl"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import resolve_storage

            factory = open_server(app_ctx.settings.database_url or "")
            storage = resolve_storage(factory, app_ctx.settings)
            svc = runtime.get_file_service(storage.id, storage.bucket)
            return await svc.retry(UUID(version_id))

    try:
        res = asyncio.run(_action())
    except CommandError as err:
        if is_json:
            render_json({"error": err.code, "message": err.message})
        else:
            typer.echo(f"[{err.code}] {err.message}")
        raise typer.Exit(err.exit_code)

    data = {
        "version_id": str(res.version_id),
        "status": res.status,
        "file_id": str(res.file_id) if res.file_id else None,
        "error_code": res.error_code,
    }

    exit_code = 0 if res.status == "READY" else 3
    if is_json:
        render_json(data)
    else:
        typer.echo(f"Transfer retry for {res.version_id}: status={res.status}")
    raise typer.Exit(exit_code)


@app.command("url")
def file_url(
    ctx: typer.Context,
    file_id: str = typer.Argument(..., help="Verified file UUID."),
    expires_seconds: int = typer.Option(3600, "--expires", help="Expiration time in seconds."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Generate presigned download URL for a verified file."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"server_db", "storage"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import resolve_storage

            factory = open_server(app_ctx.settings.database_url or "")
            storage = resolve_storage(factory, app_ctx.settings)
            svc = runtime.get_file_service(storage.id, storage.bucket)
            return await svc.url(UUID(file_id), expires_seconds=expires_seconds)

    try:
        url_str = asyncio.run(_action())
    except CommandError as err:
        if is_json:
            render_json({"error": err.code, "message": err.message})
        else:
            typer.echo(f"[{err.code}] {err.message}")
        raise typer.Exit(err.exit_code)

    data = {
        "file_id": file_id,
        "url": url_str,
        "expires_seconds": expires_seconds,
    }

    if is_json:
        render_json(data)
    else:
        typer.echo(url_str)


@app.command("status")
def file_status(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Show attachment versions and staging transfer status breakdown."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    counts: dict[str, int] = {}
    if app_ctx.settings.database_url:

        async def _action() -> dict[str, int]:
            capabilities = frozenset({"server_db"})
            async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
                catalog = runtime.get_file_catalog()
                versions = await catalog.list_versions(limit=1000)
                res: dict[str, int] = {}
                for v in versions:
                    res[v.transfer_status] = res.get(v.transfer_status, 0) + 1
                return res

        try:
            counts = asyncio.run(_action())
        except Exception:  # noqa: BLE001
            counts = {}
    else:
        if not app_ctx.paths.state_db.exists():
            counts = {}
        else:
            from sqlalchemy import func

            from fbcli.adapters.database.engines import open_local
            from fbcli.adapters.database.local.models import LocalTransfer as LT

            session = open_local(app_ctx.paths)()
            try:
                rows = session.query(LT.local_state, func.count()).group_by(LT.local_state).all()
                counts = {str(r[0]): int(r[1]) for r in rows}
            except Exception:  # noqa: BLE001
                counts = {}
            finally:
                session.close()

    total = sum(counts.values())
    data = {
        "total": total,
        "counts": counts,
        "staging_path": str(app_ctx.paths.staging),
    }

    if is_json:
        render_json(data)
    else:
        table = Table(title="File Attachment Transfer Status")
        table.add_column("Status", style="cyan")
        table.add_column("Count", style="bold")
        for st, c in sorted(counts.items()):
            table.add_row(st, str(c))
        table.add_row("TOTAL", str(total), style="bold green")
        console.print(table)


@app.command("sync")
def file_sync(
    ctx: typer.Context,
    limit: int = typer.Option(100, "--limit", help="Max files to sync."),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Trigger worker to push staged attachments to MinIO storage."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    _ensure_db(app_ctx)

    async def _action() -> Any:
        capabilities = frozenset({"server_db", "storage", "crawl"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import resolve_storage

            factory = open_server(app_ctx.settings.database_url or "")
            storage = resolve_storage(factory, app_ctx.settings)
            transfer_svc = runtime.get_transfer_service(storage.id, storage.bucket)
            cb = (lambda msg: console.print(msg)) if not is_json else None
            return await transfer_svc.recover(limit=limit, progress_callback=cb)

    results = asyncio.run(_action())
    synced = [r for r in results if r.status == "READY"]
    failed = [r for r in results if r.status != "READY"]
    data = {
        "synced_count": len(synced),
        "failed_count": len(failed),
        "total_attempted": len(results),
    }
    if is_json:
        render_json(data)
    else:
        typer.echo(f"File sync complete: {len(synced)} synced, {len(failed)} failed")


@app.command("prune")
def file_prune(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output JSON format."),
) -> None:
    """Clean up staging files that are already completed or orphaned."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    cleaned_count = 0
    if app_ctx.settings.database_url:

        async def _action() -> int:
            capabilities = frozenset({"server_db", "storage"})
            async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
                from fbcli.adapters.database.engines import open_server
                from fbcli.adapters.database.identity import resolve_storage

                factory = open_server(app_ctx.settings.database_url or "")
                storage = resolve_storage(factory, app_ctx.settings)
                recon = runtime.get_reconciliation_service(storage.id, storage.bucket)
                return await recon.reconcile_staging()

        try:
            cleaned_count = asyncio.run(_action())
        except Exception:  # noqa: BLE001
            cleaned_count = 0

    staging_dir = app_ctx.paths.staging
    if staging_dir.exists():
        for p in staging_dir.rglob("*.part"):
            try:
                p.unlink()
                cleaned_count += 1
            except OSError:
                pass

    data = {
        "cleaned_files": cleaned_count,
        "staging_path": str(staging_dir),
    }
    if is_json:
        render_json(data)
    else:
        typer.echo(f"Pruned {cleaned_count} staging files/directories from {staging_dir}")
