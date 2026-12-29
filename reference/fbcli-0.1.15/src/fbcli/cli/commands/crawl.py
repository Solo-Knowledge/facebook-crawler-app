"""Typer CLI commands for managing crawl runs and operations."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import typer
from rich.console import Console

from fbcli.bootstrap import build_runtime
from fbcli.cli.context import AppContext
from fbcli.cli.output import render_json
from fbcli.cli.shell.crawl_reporting import CrawlProgressLog
from fbcli.domain.crawl import CrawlConfig
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Execute crawl runs and inspect status.")


@app.command("discover")
def crawl_discover(
    ctx: typer.Context,
    group_ids: list[str] = typer.Option(
        [], "--group", "-g", help="Group external IDs or target IDs."
    ),
    all_targets: bool = typer.Option(False, "--all", help="Crawl all registered enabled targets."),
    profile_id: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to crawl with."
    ),
    max_posts: int = typer.Option(20, "--max-posts", help="Maximum posts to scan."),
    max_scrolls: int = typer.Option(20, "--max-scrolls", help="Maximum scroll attempts."),
    headed: bool = typer.Option(
        False, "--headed", help="Open browser in headed mode with visual preview pacing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON summary."),
) -> None:
    """Discover new posts in group feed."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    config = CrawlConfig(
        mode="discover",
        group_ids=tuple(group_ids),
        all_targets=all_targets,
        profile_id=profile_id,
        max_posts=max_posts,
        max_scrolls=max_scrolls,
        headed=headed,
    )
    _execute_crawl(app_ctx, config, is_json)


@app.command("activity")
def crawl_activity(
    ctx: typer.Context,
    group_ids: list[str] = typer.Option(
        [], "--group", "-g", help="Group external IDs or target IDs."
    ),
    all_targets: bool = typer.Option(False, "--all", help="Crawl all registered enabled targets."),
    profile_id: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to crawl with."
    ),
    max_posts: int = typer.Option(20, "--max-posts", help="Maximum posts to scan."),
    headed: bool = typer.Option(
        False, "--headed", help="Open browser in headed mode with visual preview pacing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON summary."),
) -> None:
    """Scan recent group activity."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    config = CrawlConfig(
        mode="activity",
        group_ids=tuple(group_ids),
        all_targets=all_targets,
        profile_id=profile_id,
        max_posts=max_posts,
        headed=headed,
    )
    _execute_crawl(app_ctx, config, is_json)


@app.command("comments")
def crawl_comments(
    ctx: typer.Context,
    group_ids: list[str] = typer.Option(
        [], "--group", "-g", help="Group external IDs or target IDs."
    ),
    all_targets: bool = typer.Option(False, "--all", help="Crawl all registered enabled targets."),
    profile_id: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to crawl with."
    ),
    max_comments_per_post: int = typer.Option(
        100, "--max-comments-per-post", help="Max comments/replies per post (>0 required)."
    ),
    headed: bool = typer.Option(
        False, "--headed", help="Open browser in headed mode with visual preview pacing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON summary."),
) -> None:
    """Refresh comments on due posts."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    if max_comments_per_post <= 0:
        raise typer.BadParameter("--max-comments-per-post must be greater than 0")

    config = CrawlConfig(
        mode="comments",
        group_ids=tuple(group_ids),
        all_targets=all_targets,
        profile_id=profile_id,
        max_comments_per_post=max_comments_per_post,
        headed=headed,
    )
    _execute_crawl(app_ctx, config, is_json)


@app.command("backfill")
def crawl_backfill(
    ctx: typer.Context,
    group_ids: list[str] = typer.Option(
        [], "--group", "-g", help="Group external IDs or target IDs."
    ),
    all_targets: bool = typer.Option(False, "--all", help="Crawl all registered enabled targets."),
    profile_id: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to crawl with."
    ),
    from_date: str | None = typer.Option(None, "--from", help="Start date (YYYY-MM-DD)."),
    until_date: str | None = typer.Option(None, "--until", help="End date (YYYY-MM-DD)."),
    max_posts: int = typer.Option(1000, "--max-posts", help="Maximum posts to backfill."),
    max_scrolls: int = typer.Option(1000, "--max-scrolls", help="Maximum scroll attempts."),
    headed: bool = typer.Option(
        False, "--headed", help="Open browser in headed mode with visual preview pacing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON summary."),
) -> None:
    """Backfill historical posts within time boundary."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    lower = datetime.fromisoformat(from_date).replace(tzinfo=UTC) if from_date else None
    upper = datetime.fromisoformat(until_date).replace(tzinfo=UTC) if until_date else None

    if lower and upper and lower >= upper:
        raise typer.BadParameter("Time range [from, until) requires lower < upper")

    config = CrawlConfig(
        mode="backfill",
        group_ids=tuple(group_ids),
        all_targets=all_targets,
        profile_id=profile_id,
        max_posts=max_posts,
        max_scrolls=max_scrolls,
        lower=lower,
        upper=upper,
        headed=headed,
    )
    _execute_crawl(app_ctx, config, is_json)


@app.command("run")
def crawl_run(
    ctx: typer.Context,
    group_ids: list[str] = typer.Option(
        [], "--group", "-g", help="Group external IDs or target IDs."
    ),
    all_targets: bool = typer.Option(False, "--all", help="Crawl all registered enabled targets."),
    profile_id: str | None = typer.Option(
        None, "--profile", help="Profile ID or name to crawl with."
    ),
    headed: bool = typer.Option(
        False, "--headed", help="Open browser in headed mode with visual preview pacing."
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output JSON summary."),
) -> None:
    """Execute finite crawl run sequence (discover -> activity -> refresh)."""
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or app_ctx.json_mode

    config = CrawlConfig(
        mode="run",
        group_ids=tuple(group_ids),
        all_targets=all_targets,
        profile_id=profile_id,
        headed=headed,
    )
    _execute_crawl(app_ctx, config, is_json)


def _execute_crawl(app_ctx: AppContext, config: CrawlConfig, json_mode: bool) -> None:
    if not app_ctx.settings.database_url:
        err = CommandError(
            code="CONFIG_ERROR",
            message="Database URL not configured in environment or .env",
            exit_code=3,
        )
        if json_mode:
            render_json({"error": err.code, "message": err.message})
        else:
            typer.echo(f"[{err.code}] {err.message}")
        raise typer.Exit(err.exit_code)

    console = Console()
    progress_log = CrawlProgressLog(app_ctx.paths, console) if not json_mode else None

    async def _run() -> Any:
        async with build_runtime(
            app_ctx.settings,
            app_ctx.paths,
            frozenset(["crawl", "local_db", "browser", "storage", "server_db"]),
        ) as runtime:
            run_repo = runtime.get_run_repo()
            local_repo = runtime.get_local_repo()
            planning_repo = runtime.get_planning_repo()
            service = runtime.get_crawl_service()
            pm = runtime.processes

            cfg_dict = config.to_dict()
            run_id = await run_repo.start(
                command=config.mode,
                config=cfg_dict,
                installation_id="fbcli_install",
            )

            identity = pm.get_current_identity("fbcli_install", uuid4().hex)
            database_id = await planning_repo._get_database_id()
            await local_repo.create_local_run(
                remote_run_id=run_id,
                process_identity={
                    "pid": identity.pid,
                    "created_at": identity.created_at.isoformat(),
                    "installation_id": identity.installation_id,
                    "run_token": identity.run_token,
                },
                database_id=database_id,
                status="RUNNING",
            )

            try:
                with progress_log if progress_log else nullcontext() as log:
                    if log:
                        console.print(
                            f"[bold cyan]Crawl log file: {log.log_file_path}[/bold cyan]"
                        )
                        log.emit(f"Starting crawl run {run_id} [mode={config.mode}]")
                    summary = await service.run(
                        config,
                        existing_run_id=run_id,
                        progress_callback=(log.emit if log else None),
                    )
                    if log:
                        log.emit(
                            f"Crawl run {run_id} finished: status={summary.runtime_status}, completeness={summary.completeness}"
                        )
                await local_repo.update_local_run_status(run_id, summary.runtime_status)
                return summary
            except Exception:
                await local_repo.update_local_run_status(run_id, "FAILED")
                raise

    summary = asyncio.run(_run())

    data = {
        "run_id": str(summary.run_id),
        "runtime_status": summary.runtime_status,
        "completeness": summary.completeness,
        "committed_counts": summary.committed_counts,
        "attachment_counts": summary.attachment_counts,
        "stop_reasons": list(summary.stop_reasons),
        "exit_code": summary.exit_code,
    }

    if json_mode:
        render_json(data)
    else:
        status_color = (
            "green"
            if summary.completeness == "COMPLETE"
            else ("yellow" if summary.completeness in ("PARTIAL", "UNVERIFIED") else "red")
        )
        console.print(
            f"Crawl run {summary.run_id} completed: status=[{status_color}]{summary.runtime_status}[/{status_color}], completeness=[{status_color}]{summary.completeness}[/{status_color}], posts={summary.committed_counts.get('posts', 0)}"
        )
    raise typer.Exit(summary.exit_code)
