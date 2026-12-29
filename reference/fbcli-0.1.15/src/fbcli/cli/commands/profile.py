"""Profile CLI management commands."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import typer
from rich.table import Table

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.application.groups import GroupService
from fbcli.application.profiles import ProfileService
from fbcli.cli.context import AppContext
from fbcli.cli.output import console, render_json
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Manage authenticated browser profiles and cookie import.")


def _get_service(ctx: typer.Context) -> ProfileService:
    app_ctx: AppContext = ctx.obj
    from fbcli.adapters.database.migration import migrate_local

    migrate_local(app_ctx.paths)
    session_factory = open_local(app_ctx.paths)
    local_repo = LocalRepository(session_factory)
    browser = BrowserRuntime(app_ctx.paths)
    # Use a dummy runtime port or app_ctx runtime if available
    from contextlib import AbstractAsyncContextManager

    from fbcli.adapters.runtime.cancellation import CancellationToken
    from fbcli.adapters.runtime.locks import LockManager
    from fbcli.config.paths import Paths

    class _CLIRuntime:
        def __init__(self, paths: Paths) -> None:
            self.locks = LockManager(paths)
            self.cancellation = CancellationToken()

        def lock(self, kind: str, key: str) -> AbstractAsyncContextManager[None]:
            return self.locks.lock(kind, key)

        def check_active(self) -> None:
            self.cancellation.check_active()

        def request_cancel(self) -> None:
            self.cancellation.request_cancel()

    account_repo = None
    worker_profile_repo = None
    worker_repo = None
    worker_id = None
    if app_ctx.settings.database_url:
        from fbcli.adapters.database.engines import open_server
        from fbcli.adapters.database.local.fs_profiles import LocalProfileManager
        from fbcli.adapters.database.server.stateless_repositories import (
            AccountRepository,
            WorkerProfileRepository,
            WorkerRepository,
        )

        server_factory = open_server(app_ctx.settings.database_url)
        account_repo = AccountRepository(server_factory)
        worker_profile_repo = WorkerProfileRepository(server_factory)
        worker_repo = WorkerRepository(server_factory)
        try:
            fs_mgr = LocalProfileManager(app_ctx.paths)
            worker_id = UUID(fs_mgr.get_device_id())
        except Exception:  # noqa: BLE001
            worker_id = None

    return ProfileService(
        local=local_repo,
        browser=browser,
        runtime=_CLIRuntime(app_ctx.paths),
        paths_base=app_ctx.paths.profiles,
        account_repo=account_repo,
        worker_profile_repo=worker_profile_repo,
        worker_repo=worker_repo,
        worker_id=worker_id,
    )


@app.command("list")
def list_cmd(ctx: typer.Context, json_mode: bool = typer.Option(False, "--json")) -> None:
    """List all registered browser profiles."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    profiles = asyncio.run(svc.list())
    data = [
        {
            "id": str(p.id),
            "name": p.name,
            "relative_path": p.relative_path,
            "facebook_account_id": p.account_id,
            "session_status": p.session_status,
            "last_checked_at": None,
            "created_at": datetime.now(UTC).isoformat(),
            "deleted_at": None,
        }
        for p in profiles
    ]

    if is_json:
        render_json(data)
    else:
        table = Table(title="Browser Profiles")
        table.add_column("ID", style="dim")
        table.add_column("Name", style="cyan")
        table.add_column("Account ID", style="magenta")
        table.add_column("Status", style="bold")
        table.add_column("Path", style="dim")
        for p in profiles:
            table.add_row(
                str(p.id),
                p.name,
                p.account_id or "unlinked",
                p.session_status,
                p.relative_path,
            )
        console.print(table)


@app.command("create")
def create_cmd(
    ctx: typer.Context,
    profile_name: str | None = typer.Argument(None, help="Profile name."),
    name: str | None = typer.Option(None, "--name", help="Profile name."),
    cookies: list[Path] | None = typer.Option(None, "--cookies", help="Netscape cookies file(s)."),
    cookie_dir: Path | None = typer.Option(
        None, "--cookie-dir", help="Directory containing Netscape cookie files."
    ),
    headed: bool = typer.Option(False, "--headed", help="Open browser in headed mode."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Create a profile via browser login or cookie batch import."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    if cookies and cookie_dir:
        raise CommandError(
            code="MUTUAL_EXCLUSIVE_OPTIONS",
            message="Cannot specify both --cookies and --cookie-dir simultaneously",
        )

    resolved_name = profile_name or name
    cookie_files = cookies or []
    results = asyncio.run(
        svc.create(
            name=resolved_name,
            cookie_files=cookie_files,
            cookie_dir=cookie_dir,
            headed=headed,
        )
    )

    output_data = []
    for r in results:
        entry = {
            "source_name": r.source_name,
            "success": r.profile is not None,
            "error_code": r.error_code,
            "profile_id": str(r.profile.id) if r.profile else None,
            "profile": {
                "id": str(r.profile.id),
                "name": r.profile.name,
                "account_id": r.profile.account_id,
                "session_status": r.profile.session_status,
            }
            if r.profile
            else None,
        }
        output_data.append(entry)

    if is_json:
        if len(output_data) == 1:
            render_json(output_data[0])
        else:
            render_json(output_data)
    else:
        if len(results) > 1:
            table = Table(title="Profile Creation Batch Summary")
            table.add_column("Source", style="cyan")
            table.add_column("Status", style="bold")
            table.add_column("Profile Name", style="green")
            table.add_column("Account ID", style="magenta")
            table.add_column("Error / Code", style="red")
            for r in results:
                status_str = "[green]SUCCESS[/green]" if r.profile else "[red]FAILED[/red]"
                prof_name = r.profile.name if r.profile else "-"
                acc_id = (r.profile.account_id or "unlinked") if r.profile else "-"
                err_code = r.error_code or "-"
                table.add_row(r.source_name, status_str, prof_name, acc_id, err_code)
            console.print(table)
        else:
            for r in results:
                if r.profile:
                    console.print(
                        f"[bold green]Created profile '{r.profile.name}' ({r.profile.id}): status {r.profile.session_status}[/bold green]"
                    )
                else:
                    console.print(
                        f"[bold red]Failed profile creation for {r.source_name}: {r.error_code}[/bold red]"
                    )


@app.command("import-cookies")
def import_cookies_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    cookie_file: Path = typer.Argument(..., help="Netscape cookie file."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Import Netscape cookies into a profile."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    profiles = asyncio.run(svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        results = asyncio.run(svc.create(name=profile_selector, cookie_files=[cookie_file]))
        if not results or not results[0].profile:
            err_code = results[0].error_code if results else "IMPORT_FAILED"
            raise CommandError(
                code="IMPORT_FAILED", message=f"Failed to import cookies: {err_code}"
            )
        updated = results[0].profile
    else:
        updated = asyncio.run(svc.import_cookies(target.id, cookie_file))

    data = {
        "id": str(updated.id),
        "name": updated.name,
        "account_id": updated.account_id,
        "session_status": updated.session_status,
    }

    if is_json:
        render_json(data)
    else:
        console.print(
            f"[bold green]Imported cookies into '{updated.name}': status {updated.session_status}[/bold green]"
        )


@app.command("open")
def open_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    headed: bool = typer.Option(
        True, "--headed/--headless", help="Open browser headed or headless."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Open existing profile to login or handle challenge."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    profiles = asyncio.run(svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    updated = asyncio.run(svc.open(target.id, headed=headed))
    data = {
        "id": str(updated.id),
        "name": updated.name,
        "account_id": updated.account_id,
        "session_status": updated.session_status,
    }

    if is_json:
        render_json(data)
    else:
        console.print(
            f"[bold green]Profile '{updated.name}' session check completed: status {updated.session_status}[/bold green]"
        )


@app.command("check")
def check_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Check session status of a profile."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    profiles = asyncio.run(svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    updated = asyncio.run(svc.check(target.id))
    data = {
        "id": str(updated.id),
        "name": updated.name,
        "account_id": updated.account_id,
        "session_status": updated.session_status,
    }

    if is_json:
        render_json(data)
    else:
        console.print(
            f"[bold green]Profile '{updated.name}' status: {updated.session_status}[/bold green]"
        )


@app.command("delete")
def delete_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Soft-delete a profile and remove local directory."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_service(ctx)

    profiles = asyncio.run(svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    asyncio.run(svc.delete(target.id))
    data = {"deleted_id": str(target.id), "name": target.name}

    if is_json:
        render_json(data)
    else:
        console.print(f"[bold green]Profile '{target.name}' deleted successfully.[/bold green]")


def _get_group_service(ctx: typer.Context) -> GroupService:
    app_ctx: AppContext = ctx.obj
    session_factory = open_local(app_ctx.paths)
    local_repo = LocalRepository(session_factory)
    browser = BrowserRuntime(app_ctx.paths)
    from contextlib import AbstractAsyncContextManager

    from fbcli.adapters.runtime.cancellation import CancellationToken
    from fbcli.adapters.runtime.locks import LockManager
    from fbcli.config.paths import Paths

    class _CLIRuntime:
        def __init__(self, paths: Paths) -> None:
            self.locks = LockManager(paths)
            self.cancellation = CancellationToken()

        def lock(self, kind: str, key: str) -> AbstractAsyncContextManager[None]:
            return self.locks.lock(kind, key)

        def check_active(self) -> None:
            self.cancellation.check_active()

        def request_cancel(self) -> None:
            self.cancellation.request_cancel()

    grant_repo = None
    account_repo = None
    server_factory = None
    if app_ctx.settings.database_url:
        from fbcli.adapters.database.engines import open_server
        from fbcli.adapters.database.server.stateless_repositories import (
            AccessGrantRepository,
            AccountRepository,
        )

        server_factory = open_server(app_ctx.settings.database_url)
        grant_repo = AccessGrantRepository(server_factory)
        account_repo = AccountRepository(server_factory)

    return GroupService(
        local=local_repo,
        browser=browser,
        runtime=_CLIRuntime(app_ctx.paths),
        session_factory=server_factory,
        grant_repo=grant_repo,
        account_repo=account_repo,
    )


@app.command("scan")
def scan_cmd(
    ctx: typer.Context,
    profile_selector: str | None = typer.Argument(None, help="Profile ID or name."),
    all_profiles: bool = typer.Option(
        False, "--all", help="Scan all active profiles under browser concurrency cap."
    ),
    max_scrolls: int = typer.Option(200, "--max-scrolls", help="Maximum scroll attempts."),
    headed: bool = typer.Option(False, "--headed", help="Open browser in headed mode."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Scan joined groups for a profile and retain immutable snapshot."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_group_service(ctx)
    prof_svc = _get_service(ctx)

    if not all_profiles and not profile_selector:
        raise CommandError(
            code="MISSING_TARGET",
            message="Specify a profile name/ID or use --all to scan all profiles",
        )

    profiles = asyncio.run(prof_svc.list())

    if all_profiles:
        if not profiles:
            raise CommandError(code="NO_PROFILES", message="No active profiles found to scan")

        from fbcli.domain.groups import GroupScan
        from fbcli.domain.profiles import Profile

        async def _scan_all() -> list[tuple[str, GroupScan]]:
            sem = asyncio.Semaphore(2)

            async def _scan_one(p: Profile) -> tuple[str, GroupScan]:
                async with sem:
                    s = await svc.scan(p.id, max_scrolls=max_scrolls, headed=headed)
                    return p.name, s

            return list(await asyncio.gather(*[_scan_one(p) for p in profiles]))

        results = asyncio.run(_scan_all())
        all_data = []
        for name, scan_obj in results:
            all_data.append(
                {
                    "profile_name": name,
                    "scan_id": str(scan_obj.id),
                    "outcome": scan_obj.outcome,
                    "group_count": len(scan_obj.groups),
                    "observed_at": scan_obj.observed_at.isoformat(),
                }
            )

        if is_json:
            render_json(all_data)
        else:
            table = Table(title="Batch Group Scans (--all)")
            table.add_column("Profile", style="cyan")
            table.add_column("Scan ID", style="dim")
            table.add_column("Outcome", style="bold")
            table.add_column("Groups", style="magenta")
            table.add_column("Observed At", style="dim")
            for item in all_data:
                table.add_row(
                    str(item["profile_name"]),
                    str(item["scan_id"]),
                    str(item["outcome"]),
                    str(item["group_count"]),
                    str(item["observed_at"]),
                )
            console.print(table)
        return

    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    scan = asyncio.run(svc.scan(target.id, max_scrolls=max_scrolls, headed=headed))
    data = {
        "scan_id": str(scan.id),
        "profile_id": str(scan.profile_id),
        "outcome": scan.outcome,
        "stop_reason": scan.stop_reason,
        "group_count": len(scan.groups),
        "observed_at": scan.observed_at.isoformat(),
        "groups": [
            {
                "external_id": g.external_id,
                "name": g.name,
                "canonical_url": g.canonical_url,
            }
            for g in scan.groups
        ],
    }

    if is_json:
        render_json(data)
    else:
        console.print(
            f"[bold green]Scan completed for profile '{target.name}': outcome {scan.outcome}, found {len(scan.groups)} groups (observed at {scan.observed_at})[/bold green]"
        )


@app.command("scans")
def scans_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """List historical group scans for a profile."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_group_service(ctx)
    prof_svc = _get_service(ctx)

    profiles = asyncio.run(prof_svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    scans = asyncio.run(svc.list_scans(target.id))
    data = [
        {
            "scan_id": str(s.id),
            "outcome": s.outcome,
            "stop_reason": s.stop_reason,
            "group_count": len(s.groups),
            "observed_at": s.observed_at.isoformat(),
        }
        for s in scans
    ]

    if is_json:
        render_json(data)
    else:
        table = Table(title=f"Scans for Profile '{target.name}'")
        table.add_column("Scan ID", style="dim")
        table.add_column("Outcome", style="bold cyan")
        table.add_column("Stop Reason", style="yellow")
        table.add_column("Groups", style="magenta")
        table.add_column("Observed At", style="dim")
        for s in scans:
            table.add_row(
                str(s.id),
                s.outcome,
                s.stop_reason or "-",
                str(len(s.groups)),
                s.observed_at.isoformat(),
            )
        console.print(table)


@app.command("groups")
def groups_cmd(
    ctx: typer.Context,
    profile_selector: str = typer.Argument(..., help="Profile ID or name."),
    scan_id: str | None = typer.Option(None, "--scan", help="Specific scan ID (default latest)."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """List groups from a profile scan snapshot (latest by default)."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    svc = _get_group_service(ctx)
    prof_svc = _get_service(ctx)

    profiles = asyncio.run(prof_svc.list())
    target = None
    for p in profiles:
        if str(p.id) == profile_selector or p.name == profile_selector:
            target = p
            break

    if target is None:
        raise CommandError(
            code="PROFILE_NOT_FOUND", message=f"Profile '{profile_selector}' not found"
        )

    from uuid import UUID

    scan_uuid = UUID(scan_id) if scan_id else None
    scan = asyncio.run(svc.get_groups(target.id, scan_id=scan_uuid))
    data = {
        "scan_id": str(scan.id),
        "outcome": scan.outcome,
        "stop_reason": scan.stop_reason,
        "observed_at": scan.observed_at.isoformat(),
        "groups": [
            {
                "external_id": g.external_id,
                "name": g.name,
                "canonical_url": g.canonical_url,
            }
            for g in scan.groups
        ],
    }

    if is_json:
        render_json(data)
    else:
        table = Table(
            title=f"Groups for Profile '{target.name}' (Scan {scan.id} - {scan.outcome})"
        )
        table.add_column("External ID", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Canonical URL", style="dim")
        for g in scan.groups:
            table.add_row(g.external_id, g.name or "-", g.canonical_url)
        console.print(table)
