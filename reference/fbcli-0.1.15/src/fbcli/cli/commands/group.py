"""Group CLI management commands."""

from __future__ import annotations

import asyncio
import re
import sys
from datetime import UTC, datetime
from urllib.parse import urlparse
from uuid import UUID

import typer
from rich.table import Table

from fbcli.adapters.database.engines import open_local, open_server
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.server.repositories import TargetRepository
from fbcli.application.groups import TargetService
from fbcli.cli.context import AppContext
from fbcli.cli.output import console, render_json
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import GroupInfo
from fbcli.domain.profiles import Profile as DomainProfile

app = typer.Typer(help="Manage crawl targets, group candidates, and local profile routing.")


def _get_services(ctx: typer.Context) -> tuple[TargetService, LocalRepository]:
    app_ctx: AppContext = ctx.obj
    from fbcli.adapters.database.migration import migrate_local

    migrate_local(app_ctx.paths)
    local_factory = open_local(app_ctx.paths)
    local_repo = LocalRepository(local_factory)

    target_repo: TargetRepository | None = None
    grant_repo: AccessGrantRepository | None = None
    account_repo: AccountRepository | None = None
    server_factory = None
    if app_ctx.settings.database_url:
        server_factory = open_server(app_ctx.settings.database_url)
        target_repo = TargetRepository(server_factory)
        from fbcli.adapters.database.server.stateless_repositories import (
            AccessGrantRepository,
            AccountRepository,
        )

        grant_repo = AccessGrantRepository(server_factory)
        account_repo = AccountRepository(server_factory)

    target_svc = TargetService(
        local=local_repo,
        target_repo=target_repo,
        grant_repo=grant_repo,
        account_repo=account_repo,
        session_factory=server_factory,
    )
    return target_svc, local_repo


def _resolve_profile(local_repo: LocalRepository, selector: str) -> DomainProfile:
    try:
        prof_uuid = UUID(selector)
        return asyncio.run(local_repo.get_profile(prof_uuid))
    except (ValueError, CommandError):
        profiles = asyncio.run(local_repo.list_profiles())
        for p in profiles:
            if p.name == selector:
                return p
        raise CommandError(code="PROFILE_NOT_FOUND", message=f"Profile '{selector}' not found")


def _parse_group_identifier(val: str) -> tuple[str, str]:
    """Extract external ID and canonical URL from URL or raw ID."""
    clean = val.strip()
    if clean.isdigit():
        return clean, f"https://www.facebook.com/groups/{clean}"

    if "facebook.com" in clean or "/" in clean:
        if not clean.startswith(("http://", "https://")):
            clean = f"https://{clean}"
        parsed = urlparse(clean)
        path = parsed.path.strip("/")
        match = re.search(r"groups/([^/?#]+)", path)
        if match:
            group_segment = match.group(1)
            return group_segment, f"https://www.facebook.com/groups/{group_segment}"

    # Fallback to trimmed value
    return clean, f"https://www.facebook.com/groups/{clean}"


@app.command("candidates")
def candidates_cmd(
    ctx: typer.Context,
    profile_selector: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to filter candidates."
    ),
    scan_id_str: str | None = typer.Option(
        None, "--scan", help="Scan snapshot ID to filter candidates."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """List discovered candidate groups and match against server target status."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, local_repo = _get_services(ctx)

    prof_id: UUID | None = None
    if profile_selector:
        prof = _resolve_profile(local_repo, profile_selector)
        prof_id = prof.id

    scan_uuid: UUID | None = None
    if scan_id_str:
        try:
            scan_uuid = UUID(scan_id_str)
        except ValueError as exc:
            raise CommandError(
                code="INVALID_SCAN_ID",
                message=f"Invalid scan ID '{scan_id_str}'",
            ) from exc

    candidates = asyncio.run(target_svc.candidates(profile_id=prof_id, scan_id=scan_uuid))

    if is_json:
        data = [
            {
                "external_id": c.group.external_id,
                "name": c.group.name,
                "canonical_url": c.group.canonical_url,
                "scan_ids": [str(sid) for sid in c.scan_ids],
                "target_status": c.target_status,
            }
            for c in candidates
        ]
        render_json(data)
    else:
        table = Table(title="Discovered Group Candidates")
        table.add_column("External ID", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Status", style="magenta")
        table.add_column("Observed Scans", style="dim")
        for c in candidates:
            status_style = (
                "[green]ENABLED[/green]"
                if c.target_status == "ENABLED"
                else (
                    "[yellow]DISABLED[/yellow]"
                    if c.target_status == "DISABLED"
                    else (
                        "[red]REMOVED[/red]"
                        if c.target_status == "REMOVED"
                        else f"[dim]{c.target_status}[/dim]"
                    )
                )
            )
            table.add_row(
                c.group.external_id,
                c.group.name or "unnamed",
                status_style,
                str(len(c.scan_ids)),
            )
        console.print(table)


@app.command("add")
def add_cmd(
    ctx: typer.Context,
    url_or_id: str | None = typer.Argument(
        None, help="Facebook group URL or numeric ID to add directly."
    ),
    from_scan: str | None = typer.Option(
        None, "--from-scan", help="Snapshot scan ID to add groups from."
    ),
    select: list[str] | None = typer.Option(
        None, "--select", help="Group IDs to select from scan snapshot."
    ),
    all_groups: bool = typer.Option(False, "--all", help="Add all groups from scan snapshot."),
    profile_selector: str | None = typer.Option(
        None, "--profile", help="Profile ID or name for local routing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Select and add groups as crawl targets with local profile routing."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, local_repo = _get_services(ctx)

    if from_scan is not None:
        try:
            scan_uuid = UUID(from_scan)
        except ValueError as exc:
            raise CommandError(
                code="INVALID_SCAN_ID",
                message=f"Invalid scan ID '{from_scan}'",
            ) from exc

        # Check non-interactive no selection
        if not select and not all_groups:
            if is_json or not sys.stdin.isatty():
                raise CommandError(
                    code="NO_SELECTION",
                    message="No groups selected and non-interactive environment",
                )
            raise CommandError(
                code="NO_SELECTION",
                message="No groups selected. Specify --select <group-id> or --all",
            )

        scan = asyncio.run(local_repo.read_scan(scan_uuid))
        scan_group_map = {g.external_id: g for g in scan.groups}

        # Resolve routing profile ID
        routing_prof_id = scan.profile_id
        if profile_selector:
            prof = _resolve_profile(local_repo, profile_selector)
            routing_prof_id = prof.id

        if select:
            # Snapshot selection IDs must belong to scan
            groups_to_add: list[GroupInfo] = []
            for gid in select:
                if gid not in scan_group_map:
                    raise CommandError(
                        code="INVALID_SELECTION",
                        message=f"Group ID '{gid}' is not in scan {from_scan}",
                    )
                groups_to_add.append(scan_group_map[gid])
        elif all_groups:
            groups_to_add = list(scan.groups)
            if not groups_to_add:
                raise CommandError(
                    code="NO_GROUPS",
                    message=f"Scan {from_scan} contains no discovered groups",
                )
        else:
            groups_to_add = []
    elif url_or_id is not None:
        routing_prof_id = None
        if profile_selector:
            prof = _resolve_profile(local_repo, profile_selector)
            routing_prof_id = prof.id

        ext_id, canon_url = _parse_group_identifier(url_or_id)
        groups_to_add = [GroupInfo(external_id=ext_id, canonical_url=canon_url)]
    else:
        raise CommandError(
            code="MISSING_TARGET",
            message="Specify --from-scan <scan-id> or provide a group URL/ID",
        )

    results = asyncio.run(target_svc.add(groups_to_add, profile_id=routing_prof_id))

    if is_json:
        data = [
            {
                "external_id": g.external_id,
                "target_id": str(r.target.id) if r.target else None,
                "status": "ADDED" if r.target else "REJECTED",
                "routing_saved": r.routing_saved,
                "error_code": r.error_code,
            }
            for g, r in zip(groups_to_add, results, strict=False)
        ]
        render_json(data)
    else:
        for g, r in zip(groups_to_add, results, strict=False):
            if r.error_code == "VANITY_UNRESOLVED":
                console.print(
                    f"[bold red]Group '{g.external_id}' has an unresolved vanity URL/name. "
                    "Numeric Facebook group ID is required; verification needed.[/bold red]"
                )
            elif r.target:
                status_str = "added" if r.target.enabled else "kept existing (disabled/removed)"
                route_str = "with routing" if r.routing_saved else "without routing"
                console.print(
                    f"[green]Target '{g.external_id}' {status_str} {route_str} "
                    f"(target_id={r.target.id})[/green]"
                )
            else:
                console.print(f"[red]Failed to add '{g.external_id}': {r.error_code}[/red]")


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """List all registered crawl targets on the current server database."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, _ = _get_services(ctx)

    targets = asyncio.run(target_svc.list())

    if is_json:
        data = [
            {
                "group_id": str(t.group_id),
                "external_group_id": t.external_group_id,
                "name": t.name or t.external_group_id,
                "url": t.canonical_url,
                "privacy": "UNKNOWN",
                "status": "ENABLED" if t.enabled else "DISABLED",
                "enabled": t.enabled,
                "removed_at": t.removed_at.isoformat() if t.removed_at else None,
                "created_at": datetime.now(UTC).isoformat(),
            }
            for t in targets
        ]
        render_json(data)
    else:
        table = Table(title="Crawl Targets")
        table.add_column("Target ID", style="dim")
        table.add_column("External Group ID", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Enabled", style="magenta")
        table.add_column("Priority", style="dim")
        table.add_column("Routed Profiles", style="green")

        for t in targets:
            status_text = (
                "[red]REMOVED[/red]"
                if t.removed_at is not None
                else ("[green]YES[/green]" if t.enabled else "[yellow]NO[/yellow]")
            )
            prof_count = str(len(t.routings))
            table.add_row(
                str(t.id),
                t.external_group_id,
                t.name or "unnamed",
                status_text,
                str(t.priority),
                f"{prof_count} profile(s)",
            )
        console.print(table)


@app.command("enable")
def enable_cmd(
    ctx: typer.Context,
    group_selector: str = typer.Argument(..., help="Target ID or external group ID."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Enable a crawl target, restoring it if previously removed."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, _ = _get_services(ctx)

    target = asyncio.run(target_svc.get_by_selector(group_selector))
    updated = asyncio.run(target_svc.set_enabled(target.id, enabled=True))

    if is_json:
        render_json(
            {
                "target_id": str(updated.id),
                "external_group_id": updated.external_group_id,
                "enabled": updated.enabled,
                "removed_at": None,
            }
        )
    else:
        console.print(
            f"[bold green]Target '{updated.external_group_id}' enabled successfully.[/bold green]"
        )


@app.command("disable")
def disable_cmd(
    ctx: typer.Context,
    group_selector: str = typer.Argument(..., help="Target ID or external group ID."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Disable a crawl target."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, _ = _get_services(ctx)

    target = asyncio.run(target_svc.get_by_selector(group_selector))
    updated = asyncio.run(target_svc.set_enabled(target.id, enabled=False))

    if is_json:
        render_json(
            {
                "target_id": str(updated.id),
                "external_group_id": updated.external_group_id,
                "enabled": updated.enabled,
                "removed_at": updated.removed_at.isoformat() if updated.removed_at else None,
            }
        )
    else:
        console.print(f"[bold yellow]Target '{updated.external_group_id}' disabled.[/bold yellow]")


@app.command("remove")
def remove_cmd(
    ctx: typer.Context,
    group_selector: str = typer.Argument(..., help="Target ID or external group ID."),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Soft-remove a crawl target. Posts, files, and discovery snapshots remain unchanged."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    target_svc, _ = _get_services(ctx)

    target = asyncio.run(target_svc.get_by_selector(group_selector))
    updated = asyncio.run(target_svc.remove(target.id))

    if is_json:
        render_json(
            {
                "target_id": str(updated.id),
                "external_group_id": updated.external_group_id,
                "enabled": updated.enabled,
                "removed_at": updated.removed_at.isoformat() if updated.removed_at else None,
            }
        )
    else:
        console.print(
            f"[bold red]Target '{updated.external_group_id}' removed. "
            "Content, posts, and snapshots remain unchanged.[/bold red]"
        )


@app.command("sync-routing")
def sync_routing_cmd(
    ctx: typer.Context,
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Sync and rebind all local target routings to the active server database ID."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode
    if not app_ctx.settings.database_url:
        raise CommandError(
            code="NO_SERVER_DB", message="Server database connection is not configured"
        )

    _, local_repo = _get_services(ctx)
    from fbcli.adapters.database.engines import open_server
    from fbcli.adapters.database.identity import read_database_id

    server_factory = open_server(app_ctx.settings.database_url)
    db_id = read_database_id(server_factory)

    updated_count = asyncio.run(local_repo.sync_target_routings(db_id))

    if is_json:
        render_json(
            {
                "database_id": str(db_id),
                "updated_count": updated_count,
            }
        )
    else:
        console.print(
            f"[bold green]Successfully synced {updated_count} target routing(s) to server database ID {db_id}.[/bold green]"
        )
