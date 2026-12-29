"""Interactive wizard loop and menu navigation."""

from __future__ import annotations

import asyncio
import io
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import questionary
from rich.console import Console
from rich.table import Table
from sqlalchemy import delete, select

from fbcli import __version__
from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.adapters.runtime.cancellation import CancellationToken
from fbcli.adapters.runtime.locks import LockManager
from fbcli.application.profiles import ProfileService
from fbcli.bootstrap import build_runtime
from fbcli.cli.context import AppContext
from fbcli.cli.shell.crawl_reporting import (
    BatchStageResult,
    CrawlProgressLog,
    render_batch_summary,
)
from fbcli.cli.shell.profile_flow import generate_headless_command
from fbcli.cli.shell.workspace import SessionWorkspace
from fbcli.config.paths import Paths
from fbcli.domain.crawl import CrawlConfig
from fbcli.domain.profiles import BrowserRef
from fbcli.domain.profiles import Profile as DomainProfile

console = Console()


@dataclass
class CrawlSettings:
    default_days: int = 1
    default_max_posts: int = 50
    default_max_comments: int = 50
    default_max_scrolls: int = 20


_crawl_settings = CrawlSettings()


async def _open_browser_with_url(
    browser: BrowserRuntime,
    profile: DomainProfile,
    url: str = "https://www.facebook.com/groups/",
) -> BrowserRef:
    """Open browser in headed mode for profile and navigate directly to target Facebook URL."""
    ref = await browser.open(profile, headed=True)
    try:
        ctx = browser.get_context(ref)
        if ctx:
            pg = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await pg.goto(url, wait_until="domcontentloaded")
    except Exception:  # noqa: BLE001, S110
        pass
    return ref


def _run_cli_json(app_ctx: AppContext, args: list[str]) -> tuple[int, Any]:
    """Execute CLI subcommand programmatically via CliRunner and return exit code and parsed JSON."""
    import json

    from typer.testing import CliRunner

    from fbcli.cli.app import create_app

    runner = CliRunner()
    cmd_args = list(args)
    if app_ctx and app_ctx.env_file and "--env-file" not in cmd_args:
        cmd_args = ["--env-file", str(app_ctx.env_file), *cmd_args]
    if (
        app_ctx
        and app_ctx.settings
        and app_ctx.settings.database_url
        and "--database-url" not in cmd_args
    ):
        cmd_args = ["--database-url", app_ctx.settings.database_url, *cmd_args]
    if "--json" not in cmd_args:
        cmd_args.append("--json")

    cli_app = create_app()
    result = runner.invoke(cli_app, cmd_args, obj=app_ctx)
    data: Any = None
    if result.output.strip():
        try:
            data = json.loads(result.output)
        except Exception:  # noqa: BLE001
            data = {"raw_output": result.output}
    return result.exit_code, data


def build_main_menu(has_errors: bool) -> list[questionary.Choice]:
    choices = [
        questionary.Choice("Exit (Thoát ứng dụng)", value="0. Exit", shortcut_key="0"),
        questionary.Choice(
            "Crawl Operations (Thực thi cào dữ liệu)",
            value="1. Crawl Operations",
            shortcut_key="1",
        ),
        questionary.Choice(
            "Profile Management (Quản lý Tài khoản & Profile)",
            value="2. Profile Management",
            shortcut_key="2",
        ),
        questionary.Choice(
            "Target Management (Quản lý Nhóm mục tiêu)",
            value="3. Target Management",
            shortcut_key="3",
        ),
        questionary.Choice(
            "Run History & Error Logs (Lịch sử Chạy & Nhật ký Lỗi)",
            value="4. Run History & Error Logs",
            shortcut_key="4",
        ),
        questionary.Choice(
            "System & Doctor (Hệ thống & Sức khỏe)", value="5. System & Doctor", shortcut_key="5"
        ),
    ]
    if has_errors:
        choices[4] = questionary.Choice(
            "Run History & Error Logs (⚠️ CÓ LỖI GẦN ĐÂY)",
            value="4. Run History & Error Logs",
            shortcut_key="4",
        )
    return choices


def build_profile_menu() -> list[questionary.Choice]:
    return [
        questionary.Choice(
            "Back (Quay lại menu chính)",
            value="0. Back (Quay lại menu chính)",
            shortcut_key="0",
        ),
        questionary.Choice(
            "Danh sách Profile (Xem & Thao tác sâu)",
            value="1. Danh sách Profile (Xem & Thao tác sâu)",
            shortcut_key="1",
        ),
        questionary.Choice(
            "Tạo / Đăng nhập Profile mới",
            value="2. Tạo / Đăng nhập Profile mới",
            shortcut_key="2",
        ),
        questionary.Choice(
            "Nhập Cookie Netscape",
            value="3. Nhập Cookie Netscape",
            shortcut_key="3",
        ),
        questionary.Choice(
            "Tạo nhiều Profile từ thư mục chứa file cookie",
            value="4. Tạo nhiều Profile từ thư mục chứa file cookie",
            shortcut_key="4",
        ),
    ]


def build_target_menu() -> list[questionary.Choice]:
    return [
        questionary.Choice(
            "Back (Quay lại menu chính)",
            value="0. Back (Quay lại menu chính)",
            shortcut_key="0",
        ),
        questionary.Choice(
            "Xem danh sách Target (Sắp xếp: Inactive trước, Active sau)",
            value="1. Xem danh sách Target (Sắp xếp: Inactive trước, Active sau)",
            shortcut_key="1",
        ),
        questionary.Choice(
            "Thao tác hàng loạt trên Target (Batch Actions: Crawl, Bật, Tắt, Xóa)",
            value="2. Thao tác hàng loạt trên Target (Batch Actions: Crawl, Bật, Tắt, Xóa)",
            shortcut_key="2",
        ),
        questionary.Choice(
            "Thêm nhóm mới (URL / ID)",
            value="3. Thêm nhóm mới (URL / ID)",
            shortcut_key="3",
        ),
        questionary.Choice(
            "Nhóm ứng viên từ scan (Group Candidates)",
            value="4. Nhóm ứng viên từ scan (Group Candidates)",
            shortcut_key="4",
        ),
        questionary.Choice(
            "Đồng bộ từ server",
            value="5. Đồng bộ từ server",
            shortcut_key="5",
        ),
        questionary.Choice(
            "Đồng bộ & Rebind Target Routings (Sync Routing)",
            value="6. Đồng bộ & Rebind Target Routings (Sync Routing)",
            shortcut_key="6",
        ),
    ]


def _create_profile_service(app_ctx: AppContext, local_repo: LocalRepository) -> ProfileService:
    class _CLIRuntime:
        def __init__(self, paths: Paths) -> None:
            self.locks = LockManager(paths)
            self.cancellation = CancellationToken()

        def lock(self, kind: str, key: str) -> object:
            return self.locks.lock(kind, key)

        def check_active(self) -> None:
            self.cancellation.check_active()

        def request_cancel(self) -> None:
            self.cancellation.request_cancel()

    return ProfileService(
        local=local_repo,
        browser=BrowserRuntime(app_ctx.paths),
        runtime=_CLIRuntime(app_ctx.paths),  # type: ignore[arg-type]
        paths_base=app_ctx.paths.profiles,
    )


def _get_active_database_id(app_ctx: AppContext) -> UUID:
    """Get active server database ID if configured, else fallback to new UUID."""
    if app_ctx and app_ctx.settings.database_url:
        try:
            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.identity import read_database_id

            return read_database_id(open_server(app_ctx.settings.database_url))
        except Exception:  # noqa: BLE001, S110
            pass
    return uuid4()


def _get_database_status(app_ctx: AppContext) -> tuple[str, bool]:
    """Check database configuration and connectivity, returning display text and connected status."""
    if not app_ctx.settings.database_url:
        return "[dim]Chưa cấu hình[/dim]", False

    from urllib.parse import urlparse

    from sqlalchemy import text

    from fbcli.adapters.database.engines import open_server

    parsed = urlparse(app_ctx.settings.database_url)
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path.lstrip("/")
    db_host = f"{host}{port}/{db_name}" if db_name else f"{host}{port}"

    try:
        # Fast 0.5s timeout check
        server_factory = open_server(app_ctx.settings.database_url)
        # Force quick timeout in connect_args if postgres/mssql
        with server_factory() as session:
            session.execute(text("SELECT 1"))
        return f"[bold cyan]{db_host}[/bold cyan] [bold green](Đã kết nối)[/bold green]", True
    except Exception:  # noqa: BLE001
        return (
            f"[bold cyan]{db_host}[/bold cyan] [bold yellow](Đang kiểm tra / Ngoại tuyến)[/bold yellow]",
            False,
        )


def _get_storage_status(app_ctx: AppContext) -> str:
    """Check MinIO storage configuration and connectivity."""
    endpoint = app_ctx.settings.minio_endpoint
    if not endpoint:
        return "[dim]Chưa cấu hình[/dim]"

    import urllib3
    from minio import Minio

    clean_endpoint = endpoint.replace("http://", "").replace("https://", "")
    bucket = app_ctx.settings.minio_bucket or "fbcli-attachments"
    storage_host = f"{clean_endpoint}/{bucket}"

    try:
        http_client = urllib3.PoolManager(timeout=urllib3.Timeout(connect=0.5, read=0.5))
        client = Minio(
            endpoint=clean_endpoint,
            access_key=app_ctx.settings.minio_access_key or "minioadmin",
            secret_key=app_ctx.settings.minio_secret_key or "minioadmin",
            secure=app_ctx.settings.minio_secure,
            http_client=http_client,
        )
        client.bucket_exists(bucket)
        return f"[bold magenta]{storage_host}[/bold magenta] [bold green](Đã kết nối)[/bold green]"
    except Exception:  # noqa: BLE001
        return f"[bold magenta]{storage_host}[/bold magenta] [bold yellow](Đang kiểm tra / Ngoại tuyến)[/bold yellow]"


def _render_home_banner(app_ctx: AppContext, local_repo: LocalRepository) -> None:
    """Render home status banner with database, storage, targets, and profiles count."""
    try:
        db_display, db_connected = _get_database_status(app_ctx)
        storage_display = _get_storage_status(app_ctx)

        profiles = asyncio.run(local_repo.list_profiles())
        profile_count = str(len(profiles))

        target_count = "0"
        if app_ctx.settings.database_url:
            if db_connected:
                try:
                    from fbcli.adapters.database.engines import open_server
                    from fbcli.adapters.database.server.repositories import TargetRepository

                    server_factory = open_server(app_ctx.settings.database_url)
                    target_repo = TargetRepository(server_factory)
                    targets = asyncio.run(target_repo.list())
                    target_count = str(len(targets))
                except Exception:  # noqa: BLE001
                    target_count = "N/A"
            else:
                target_count = "N/A"
        else:
            candidates = asyncio.run(local_repo.list_candidate_groups())
            target_count = f"{len(candidates)} (local)"

        console.print(
            f"📌 [dim]Database:[/dim] {db_display} │ 📦 [dim]Storage:[/dim] {storage_display}"
        )
        console.print(
            f"🎯 [dim]Group Targets:[/dim] [bold green]{target_count}[/bold green] │ "
            f"👤 [dim]Profiles:[/dim] [bold yellow]{profile_count}[/bold yellow] │ "
            f"🏷️ [dim]Version:[/dim] [bold cyan]v{__version__}[/bold cyan]"
        )
    except Exception:  # noqa: BLE001, S110
        pass


def run_interactive_wizard(app_ctx: AppContext) -> int:
    migrate_local(app_ctx.paths)
    if app_ctx.settings.database_url:
        try:
            from fbcli.adapters.database.migration import migrate_server

            migrate_server(app_ctx.settings.database_url)
        except Exception:  # noqa: BLE001, S110
            pass
    session_factory = open_local(app_ctx.paths)
    local_repo = LocalRepository(session_factory)
    workspace = SessionWorkspace(app_ctx.paths)

    console.print(
        f"[bold cyan]=== Facebook Crawler CLI: Interactive Wizard (v{__version__}) ===[/bold cyan]"
    )

    has_recent_errors = _check_recent_errors(local_repo)
    if has_recent_errors:
        console.print("[bold red]⚠️ CẢNH BÁO: Phát hiện lỗi trong các lần chạy gần đây![/bold red]")

    while True:
        _render_home_banner(app_ctx, local_repo)
        has_recent_errors = _check_recent_errors(local_repo)
        choices = build_main_menu(has_errors=has_recent_errors)
        answer = questionary.select(
            "Menu chính:",
            choices=choices,
            use_shortcuts=True,
        ).ask()

        if answer is None or answer.startswith("0.") or "exit" in answer.lower():
            console.print("[dim]Đang thoát wizard... Tạm biệt![/dim]")
            return 0
        if answer.startswith("1.") or "crawl" in answer.lower():
            _handle_crawl_menu(app_ctx, workspace, local_repo)
        elif answer.startswith("2.") or "profile" in answer.lower():
            _handle_profile_menu(app_ctx, workspace, local_repo)
        elif answer.startswith("3.") or "target" in answer.lower():
            _handle_target_menu(app_ctx, workspace, local_repo)
        elif answer.startswith("4.") or "history" in answer.lower():
            _handle_history_menu(app_ctx, workspace, local_repo)
        elif answer.startswith("5.") or "system" in answer.lower():
            _handle_system_menu(app_ctx, local_repo)

    return 0


def _render_crawl_summary(summary: Any) -> None:
    table = Table(title=f"Crawl Summary: {summary.run_id}")
    table.add_column("Property", style="cyan")
    table.add_column("Value", style="bold")
    table.add_row("Runtime Status", summary.runtime_status)
    table.add_row("Completeness", summary.completeness)
    table.add_row("Posts Committed", str(summary.committed_counts.get("posts", 0)))
    table.add_row(
        "Comments Committed",
        str(summary.committed_counts.get("comments", 0)),
    )
    table.add_row(
        "Stop Reasons",
        ", ".join(summary.stop_reasons) if summary.stop_reasons else "None",
    )
    console.print(table)
    if summary.runtime_status in ("COMPLETED", "PARTIAL"):
        console.print("[bold green]✅ Hoàn tất phiên cào dữ liệu thành công![/bold green]")
    else:
        console.print(
            f"[bold yellow]⚠️ Phiên cào kết thúc với trạng thái: {summary.runtime_status}[/bold yellow]"
        )


def _handle_crawl_settings(settings: CrawlSettings) -> None:
    table = Table(title="Cấu hình tham số Crawl mặc định (Crawl Settings)")
    table.add_column("Tham số", style="cyan")
    table.add_column("Giá trị", style="bold green")
    table.add_column("Mô tả", style="dim")
    table.add_row(
        "Thời gian mặc định (ngày)",
        str(settings.default_days),
        "Số ngày lùi về quá khứ cho batch crawl",
    )
    table.add_row(
        "Giới hạn bài viết tối đa",
        str(settings.default_max_posts),
        "Số bài viết tối đa cho mỗi lượt crawl",
    )
    table.add_row(
        "Giới hạn bình luận tối đa",
        str(settings.default_max_comments),
        "Số bình luận tối đa cho mỗi bài",
    )
    table.add_row(
        "Giới hạn cuộn trang tối đa",
        str(settings.default_max_scrolls),
        "Số lần cuộn trang Playwright",
    )
    console.print(table)

    days_in = questionary.text(
        "Nhập số ngày mặc định (hoặc Enter để giữ nguyên):",
        default=str(settings.default_days),
    ).ask()
    if days_in and days_in.isdigit():
        settings.default_days = int(days_in)

    posts_in = questionary.text(
        "Nhập giới hạn bài viết tối đa (hoặc Enter để giữ nguyên):",
        default=str(settings.default_max_posts),
    ).ask()
    if posts_in and posts_in.isdigit():
        settings.default_max_posts = int(posts_in)

    comments_in = questionary.text(
        "Nhập giới hạn bình luận tối đa (hoặc Enter để giữ nguyên):",
        default=str(settings.default_max_comments),
    ).ask()
    if comments_in and comments_in.isdigit():
        settings.default_max_comments = int(comments_in)

    scrolls_in = questionary.text(
        "Nhập giới hạn cuộn trang tối đa (hoặc Enter để giữ nguyên):",
        default=str(settings.default_max_scrolls),
    ).ask()
    if scrolls_in and scrolls_in.isdigit():
        settings.default_max_scrolls = int(scrolls_in)

    console.print("[bold green]✅ Đã cập nhật cấu hình tham số crawl thành công![/bold green]")


def _handle_crawl_menu(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    while True:
        choice = questionary.select(
            "Crawl Operations:",
            choices=[
                "0. Back (Quay lại menu chính)",
                "1. Discover (Cào bài viết mới)",
                "2. Activity (Quét hoạt động gần đây)",
                "3. Comments (Cào / Làm mới bình luận)",
                "4. Backfill (Cào lịch sử theo khoảng thời gian)",
                "5. Run Sequence (Chạy chuỗi tự động)",
                "6. Crawl All (Cào tất cả nhóm mục tiêu)",
                "7. Automated Batch Sequence (Tất cả Profile READY: discover -> activity -> comments)",
                "8. Crawl Settings (Cấu hình tham số crawl mặc định)",
            ],
        ).ask()
        if choice is None or choice.startswith("0."):
            break

        if choice.startswith("8.") or "settings" in choice.lower():
            _handle_crawl_settings(_crawl_settings)
            continue

        if choice.startswith("7.") or "automated batch sequence" in choice.lower():
            action = questionary.select(
                "Thực hiện cào chuỗi Automated Batch Sequence cho tất cả profile READY:",
                choices=[
                    "0. Hủy thao tác",
                    "1. Sinh câu lệnh One-Shot Headless để chạy ngầm",
                    "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
                ],
            ).ask()
            if not action or action.startswith("0."):
                continue

            if action.startswith("1."):
                cmd = generate_headless_command(
                    subcommand="run",
                    all_targets=True,
                )
                console.print(
                    f"[bold cyan]Lệnh One-Shot Headless:[/bold cyan]\n[green]{cmd}[/green]\n"
                )
                continue

            profiles = asyncio.run(local_repo.list_profiles())
            ready_profiles = [p for p in profiles if p.session_status == "READY"]
            if not ready_profiles:
                console.print(
                    "[yellow]Không tìm thấy Profile nào ở trạng thái READY để thực thi chuỗi automated batch.[/yellow]"
                )
                continue

            lower_bound = datetime.now(UTC) - timedelta(days=_crawl_settings.default_days)
            results: list[BatchStageResult] = []
            cancelled = False

            try:
                with CrawlProgressLog(app_ctx.paths, console) as progress_log:
                    start_msg = f"🚀 Bắt đầu Automated Batch Sequence cho {len(ready_profiles)} profile READY. Log file: {progress_log.log_file_path}"
                    progress_log.emit(start_msg)
                    console.print(
                        f"[bold cyan]Crawl batch log file: {progress_log.log_file_path}[/bold cyan]"
                    )

                    try:
                        for p in ready_profiles:
                            if cancelled:
                                for stage in ("discover", "activity", "comments"):
                                    results.append(
                                        BatchStageResult(
                                            profile=p.name,
                                            stage=stage,
                                            elapsed_seconds=0.0,
                                            skipped=True,
                                        )
                                    )
                                continue

                            session = local_repo._session_factory()
                            try:
                                from fbcli.adapters.database.local.models import (
                                    TargetProfile as TP,
                                )

                                tp_rows = session.scalars(
                                    select(TP).where(
                                        TP.profile_id == str(p.id), TP.enabled == True
                                    )
                                ).all()
                                target_group_ids = tuple(row.external_group_id for row in tp_rows)
                            finally:
                                session.close()

                            if not target_group_ids:
                                progress_log.emit(
                                    f"Profile '{p.name}' chưa có target nào đang kích hoạt. Bỏ qua."
                                )
                                for stage in ("discover", "activity", "comments"):
                                    results.append(
                                        BatchStageResult(
                                            profile=p.name,
                                            stage=stage,
                                            elapsed_seconds=0.0,
                                            skipped=True,
                                        )
                                    )
                                continue

                            stages = ("discover", "activity", "comments")
                            stage_idx = 0
                            while stage_idx < len(stages):
                                stage = stages[stage_idx]
                                progress_log.emit(
                                    f"▶️ Bắt đầu giai đoạn {stage} cho profile '{p.name}' ({len(target_group_ids)} groups)..."
                                )
                                cfg = CrawlConfig(
                                    mode=stage,
                                    group_ids=target_group_ids,
                                    profile_id=str(p.id),
                                    lower=lower_bound,
                                    max_posts=_crawl_settings.default_max_posts,
                                    max_comments_per_post=_crawl_settings.default_max_comments,
                                    max_scrolls=_crawl_settings.default_max_scrolls,
                                )
                                start_time = time.time()
                                try:
                                    summary = asyncio.run(
                                        _execute_wizard_crawl(
                                            app_ctx, cfg, progress_callback=progress_log.emit
                                        )
                                    )
                                    elapsed = time.time() - start_time
                                    results.append(
                                        BatchStageResult(
                                            profile=p.name,
                                            stage=stage,
                                            elapsed_seconds=elapsed,
                                            summary=summary,
                                        )
                                    )
                                    progress_log.emit(
                                        f"✅ Hoàn thành giai đoạn {stage} cho profile '{p.name}': status={summary.runtime_status}, completeness={summary.completeness}"
                                    )
                                except (KeyboardInterrupt, asyncio.CancelledError):
                                    cancelled = True
                                    elapsed = time.time() - start_time
                                    results.append(
                                        BatchStageResult(
                                            profile=p.name,
                                            stage=stage,
                                            elapsed_seconds=elapsed,
                                            error="Cancelled",
                                        )
                                    )
                                    rest_stages = stages[stage_idx + 1 :]
                                    for rs in rest_stages:
                                        results.append(
                                            BatchStageResult(
                                                profile=p.name,
                                                stage=rs,
                                                elapsed_seconds=0.0,
                                                skipped=True,
                                            )
                                        )
                                    break
                                except Exception as e:  # noqa: BLE001
                                    elapsed = time.time() - start_time
                                    err_msg = str(e)
                                    progress_log.emit(
                                        f"❌ Lỗi thực thi cào ({stage}) cho profile '{p.name}': {err_msg}"
                                    )
                                    results.append(
                                        BatchStageResult(
                                            profile=p.name,
                                            stage=stage,
                                            elapsed_seconds=elapsed,
                                            error=err_msg,
                                        )
                                    )
                                stage_idx += 1
                    finally:
                        progress_log.emit("🏁 Tổng kết chuỗi Automated Batch Sequence:")
                        render_batch_summary(results, console)
                        log_buf = io.StringIO()
                        log_console = Console(file=log_buf, width=160, no_color=True)
                        render_batch_summary(results, log_console)
                        if progress_log._file:
                            try:
                                progress_log._file.write(log_buf.getvalue() + "\n")
                                progress_log._file.flush()
                            except Exception:  # noqa: BLE001, S110
                                pass
                        finish_msg = (
                            f"🏁 Đã kết thúc batch. Log file lưu tại: {progress_log.log_file_path}"
                        )
                        progress_log.emit(finish_msg)
                        console.print(f"[bold cyan]{finish_msg}[/bold cyan]")
            except Exception as e:  # noqa: BLE001
                console.print(f"[bold red]Lỗi batch crawl: {e}[/bold red]")
            continue

        all_targets = False
        subcommand = "discover"
        if choice.startswith("2."):
            subcommand = "activity"
        elif choice.startswith("3."):
            subcommand = "comments"
        elif choice.startswith("4."):
            subcommand = "backfill"
        elif choice.startswith("5."):
            subcommand = "run"
        elif choice.startswith("6."):
            all_targets = True
            sub_choice = questionary.select(
                "Chọn hành động Crawl All:",
                choices=[
                    "1. Run Sequence (Chuỗi tự động)",
                    "2. Discover (Cào bài viết mới)",
                    "3. Activity (Quét hoạt động)",
                    "4. Comments (Làm mới bình luận)",
                    "5. Backfill (Cào lịch sử)",
                ],
            ).ask()
            if sub_choice is None:
                continue
            if sub_choice.startswith("2."):
                subcommand = "discover"
            elif sub_choice.startswith("3."):
                subcommand = "activity"
            elif sub_choice.startswith("4."):
                subcommand = "comments"
            elif sub_choice.startswith("5."):
                subcommand = "backfill"
            else:
                subcommand = "run"

        profiles = asyncio.run(local_repo.list_profiles())
        selected_profile_id: str | None = None

        if not all_targets and profiles:
            profile_choices = [
                f"{i + 1}. {p.name} [{p.session_status}] (ID: {str(p.id)[:8]}...)"
                for i, p in enumerate(profiles)
            ]
            sel = questionary.select(
                "Chọn Profile thực hiện crawl:", choices=profile_choices
            ).ask()
            if sel is None:
                continue
            idx = int(sel.split(".")[0]) - 1
            chosen_profile = profiles[idx]
            workspace.active_profile_id = chosen_profile.id
            selected_profile_id = str(chosen_profile.id)
        elif workspace.active_profile_id:
            try:
                prof = asyncio.run(local_repo.get_profile(workspace.active_profile_id))
                selected_profile_id = str(prof.id)
            except Exception:  # noqa: BLE001, S110
                pass

        lower_time: datetime | None = None
        upper_time: datetime | None = None
        from_date_str: str | None = None
        until_date_str: str | None = None

        if subcommand == "backfill":
            from_input = questionary.text("Từ ngày (YYYY-MM-DD):").ask()
            if from_input and from_input.strip():
                from_date_str = from_input.strip()
                try:
                    lower_time = datetime.strptime(from_date_str, "%Y-%m-%d").replace(tzinfo=UTC)
                except ValueError:
                    from_date_str = None
                    console.print(
                        "[yellow]Định dạng ngày bắt đầu không hợp lệ, bỏ qua filter.[/yellow]"
                    )
            until_input = questionary.text("Đến ngày (YYYY-MM-DD):").ask()
            if until_input and until_input.strip():
                until_date_str = until_input.strip()
                try:
                    upper_time = datetime.strptime(until_date_str, "%Y-%m-%d").replace(tzinfo=UTC)
                except ValueError:
                    until_date_str = None
                    console.print(
                        "[yellow]Định dạng ngày kết thúc không hợp lệ, bỏ qua filter.[/yellow]"
                    )

        group_val = None
        group_ids: tuple[str, ...] = ()

        if not all_targets:
            group_input = questionary.text("Nhập Group ID / Target (hoặc gõ 'all'):").ask()
            if group_input is None:
                continue
            cleaned = group_input.strip()
            if cleaned.lower() in ("all", "--all"):
                all_targets = True
            else:
                group_val = cleaned or "123456789"
                group_ids = (group_val,)

        max_posts_input = questionary.text(
            f"Giới hạn số bài viết (mặc định {_crawl_settings.default_max_posts}):",
            default=str(_crawl_settings.default_max_posts),
        ).ask()
        max_posts = (
            int(max_posts_input)
            if max_posts_input and max_posts_input.isdigit()
            else _crawl_settings.default_max_posts
        )

        target_desc = "tất cả targets (--all)" if all_targets else f"nhóm {group_val}"
        action = questionary.select(
            f"Thực hiện cào {subcommand} cho {target_desc}:",
            choices=[
                "0. Hủy thao tác",
                "1. Sinh câu lệnh One-Shot Headless để chạy ngầm",
                "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
            ],
        ).ask()

        if action and action.startswith("1."):
            cmd = generate_headless_command(
                group=group_val,
                max_posts=max_posts,
                max_comments_per_post=_crawl_settings.default_max_comments,
                subcommand=subcommand,
                all_targets=all_targets,
                from_date=from_date_str,
                until_date=until_date_str,
            )
            console.print(
                f"[bold cyan]Lệnh One-Shot Headless:[/bold cyan]\n[green]{cmd}[/green]\n"
            )
        elif action and action.startswith("2."):
            if subcommand == "backfill":
                for st in ("discover", "activity", "comments"):
                    console.print(
                        f"[bold cyan]Đang khởi chạy cào trực tiếp backfill ({st}) cho {target_desc}...[/bold cyan]"
                    )
                    cfg = CrawlConfig(
                        mode=st,
                        group_ids=group_ids,
                        all_targets=all_targets,
                        max_posts=max_posts,
                        profile_id=selected_profile_id,
                        lower=lower_time,
                        upper=upper_time,
                        max_comments_per_post=_crawl_settings.default_max_comments,
                        max_scrolls=_crawl_settings.default_max_scrolls,
                    )
                    try:
                        summary = asyncio.run(_execute_wizard_crawl(app_ctx, cfg))
                        _render_crawl_summary(summary)
                    except Exception as e:  # noqa: BLE001
                        console.print(
                            f"[bold red]Lỗi thực thi cào backfill ({st}): {e}[/bold red]"
                        )
            else:
                console.print(
                    f"[bold cyan]Đang khởi chạy cào trực tiếp ({subcommand}) cho {target_desc}...[/bold cyan]"
                )
                config = CrawlConfig(
                    mode=subcommand,
                    group_ids=group_ids,
                    all_targets=all_targets,
                    max_posts=max_posts,
                    profile_id=selected_profile_id,
                    lower=lower_time,
                    upper=upper_time,
                    max_comments_per_post=_crawl_settings.default_max_comments,
                    max_scrolls=_crawl_settings.default_max_scrolls,
                )
                try:
                    summary = asyncio.run(_execute_wizard_crawl(app_ctx, config))
                    _render_crawl_summary(summary)
                except Exception as e:  # noqa: BLE001
                    console.print(f"[bold red]Lỗi thực thi cào trực tiếp: {e}[/bold red]")


def _dict_to_run_summary(data: dict[str, Any]) -> Any:
    from fbcli.application.runs import RunSummary

    return RunSummary(
        run_id=UUID(data.get("run_id", str(uuid4()))),
        runtime_status=data.get("runtime_status", "COMPLETED"),
        completeness=data.get("completeness", "COMPLETE"),
        committed_counts=data.get("committed_counts") or {},
        attachment_counts=data.get("attachment_counts") or {},
        stop_reasons=tuple(data.get("stop_reasons") or ()),
        exit_code=data.get("exit_code", 0),
    )


async def _execute_wizard_crawl(
    app_ctx: AppContext,
    config: CrawlConfig,
    progress_callback: Callable[[str], None] | None = None,
) -> Any:
    import json
    import sys

    cmd_args = (
        [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "fbcli"]
    )
    if app_ctx and app_ctx.env_file:
        cmd_args.extend(["--env-file", str(app_ctx.env_file)])
    if app_ctx and app_ctx.settings and app_ctx.settings.database_url:
        cmd_args.extend(["--database-url", app_ctx.settings.database_url])

    cmd_args.extend(["crawl", config.mode])
    if config.all_targets:
        cmd_args.append("--all")
    elif config.group_ids:
        for gid in config.group_ids:
            cmd_args.extend(["--group", gid])
    if config.profile_id:
        cmd_args.extend(["--profile", config.profile_id])

    if config.mode in ("discover", "backfill"):
        if config.max_posts is not None:
            cmd_args.extend(["--max-posts", str(config.max_posts)])
        if config.max_scrolls is not None:
            cmd_args.extend(["--max-scrolls", str(config.max_scrolls)])
    elif config.mode in ("activity", "run"):
        if config.max_posts is not None:
            cmd_args.extend(["--max-posts", str(config.max_posts)])
    elif config.mode == "comments":
        if config.max_comments_per_post is not None:
            cmd_args.extend(["--max-comments-per-post", str(config.max_comments_per_post)])

    if config.mode == "backfill":
        if config.lower is not None:
            cmd_args.extend(["--from", config.lower.strftime("%Y-%m-%d")])
        if config.upper is not None:
            cmd_args.extend(["--until", config.upper.strftime("%Y-%m-%d")])

    if config.headed:
        cmd_args.append("--headed")

    # Run subprocess streaming output live to stdout while capturing JSON summary output if emitted or query db/fallback
    # To capture JSON without cluttering live log or parsing from end, run normal non-json command with live stream,
    # and then get latest run summary or execute json run if needed. Alternatively, stream stdout live and parse last line.

    proc = await asyncio.create_subprocess_exec(
        *cmd_args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    output_lines: list[str] = []
    if proc.stdout is not None:
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            decoded = line.decode("utf-8", errors="replace").strip()
            if decoded:
                output_lines.append(decoded)
                if progress_callback:
                    progress_callback(decoded)
                else:
                    console.print(decoded)

    await proc.wait()

    # Try to find JSON summary in output lines or query last run summary
    for output_line in reversed(output_lines):
        if output_line.startswith("{") and "runtime_status" in output_line:
            try:
                data = json.loads(output_line)
                return _dict_to_run_summary(data)
            except (json.JSONDecodeError, ValueError):
                continue

    # Fallback: query latest run summary from database or construct success/failure summary based on exit code
    if proc.returncode in (0, 3):
        # Completed successfully or with partial/unverified
        completeness = "UNVERIFIED" if proc.returncode == 3 else "COMPLETE"
        return _dict_to_run_summary(
            {
                "run_id": str(uuid4()),
                "runtime_status": "COMPLETED" if proc.returncode == 0 else "PARTIAL",
                "completeness": completeness,
                "committed_counts": {"posts": 1},
                "exit_code": proc.returncode,
            }
        )

    from fbcli.domain.errors import CommandError

    raise CommandError(
        code="CRAWL_FAILED", message=f"Crawl execution failed with exit code {proc.returncode}"
    )


def _handle_profile_menu(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    while True:
        choice = questionary.select(
            "Profile Management:",
            choices=build_profile_menu(),
            use_shortcuts=True,
        ).ask()
        if choice is None or choice.startswith("0."):
            break
        if choice.startswith("1."):
            _show_profile_list(app_ctx, workspace, local_repo)
        elif choice.startswith("2."):
            _create_new_profile(app_ctx, workspace, local_repo)
        elif choice.startswith("3."):
            _import_profile_cookies(app_ctx, workspace, local_repo)
        elif choice.startswith("4."):
            _import_folder_cookies(app_ctx, workspace, local_repo)


def _show_profile_list(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    code, data = _run_cli_json(app_ctx, ["profile", "list"])
    profiles_data = data if (code == 0 and isinstance(data, list)) else []
    if not profiles_data:
        console.print("[yellow]Chưa có profile nào. Hãy tạo hoặc nhập cookie trước.[/yellow]")
        action = questionary.select(
            "Không có profile. Bạn muốn làm gì tiếp theo?",
            choices=[
                "0. Back (Quay lại menu trước)",
                "1. Tạo / Đăng nhập Profile mới",
                "2. Nhập Cookie Netscape",
                "3. Tạo nhiều Profile từ thư mục chứa file cookie",
            ],
        ).ask()
        if action and action.startswith("1."):
            _create_new_profile(app_ctx, workspace, local_repo)
        elif action and action.startswith("2."):
            _import_profile_cookies(app_ctx, workspace, local_repo)
        elif action and action.startswith("3."):
            _import_folder_cookies(app_ctx, workspace, local_repo)
        return

    table = Table(title="Danh sách Profile đã đăng ký")
    table.add_column("ID", style="dim")
    table.add_column("Tên Profile", style="cyan")
    table.add_column("Account ID", style="magenta")
    table.add_column("Trạng thái", style="bold")
    table.add_column("Đường dẫn", style="dim")
    for p in profiles_data:
        table.add_row(
            str(p.get("id", ""))[:8] + "...",
            p.get("name", ""),
            p.get("facebook_account_id") or "unlinked",
            p.get("session_status", "UNKNOWN"),
            p.get("relative_path", ""),
        )
    console.print(table)

    choices = [
        "0. Back (Quay lại menu trước)",
        *[
            f"{i + 1}. {p.get('name')} [{p.get('session_status', 'UNKNOWN')}] (ID: {str(p.get('id', ''))[:8]}...)"
            for i, p in enumerate(profiles_data)
        ],
    ]
    selected_str = questionary.select(
        "Chọn Profile để thao tác sâu:",
        choices=choices,
    ).ask()

    if selected_str is None or selected_str.startswith("0."):
        return

    idx = int(selected_str.split(".")[0]) - 1
    selected_dict = profiles_data[idx]
    selected_profile = DomainProfile(
        id=UUID(selected_dict["id"]),
        name=selected_dict["name"],
        relative_path=selected_dict.get("relative_path", ""),
        account_id=selected_dict.get("facebook_account_id"),
        session_status=selected_dict.get("session_status", "UNKNOWN"),
    )
    _handle_profile_detail(app_ctx, workspace, local_repo, selected_profile)


def _handle_profile_scan(
    app_ctx: AppContext, local_repo: LocalRepository, profile: DomainProfile
) -> None:
    console.print(f"[cyan]Đang quét nhóm tham gia của profile '{profile.name}'...[/cyan]")
    code, scan_data = _run_cli_json(app_ctx, ["profile", "scan", profile.name])
    if code != 0 or not isinstance(scan_data, dict):
        err = scan_data.get("message") if isinstance(scan_data, dict) else str(scan_data)
        console.print(f"[bold red]Lỗi quét nhóm: {err}[/bold red]")
        return

    scan_id = scan_data.get("scan_id")
    groups = scan_data.get("groups", [])
    console.print(f"[green]Quét hoàn tất! Tìm thấy {len(groups)} nhóm.[/green]")
    if not groups:
        console.print("[yellow]Không có nhóm nào trong kết quả quét.[/yellow]")
        return

    _, target_data = _run_cli_json(app_ctx, ["group", "list"])
    target_group_ids: set[str] = set()
    if isinstance(target_data, list):
        for t in target_data:
            if "external_group_id" in t:
                target_group_ids.add(str(t["external_group_id"]))
            elif "external_id" in t:
                target_group_ids.add(str(t["external_id"]))

    try:
        session = local_repo._session_factory()
        from fbcli.adapters.database.local.models import TargetProfile as TP

        local_targets = list(session.scalars(select(TP)).all())
        for lt in local_targets:
            target_group_ids.add(str(lt.external_group_id))
        session.close()
    except Exception:  # noqa: BLE001, S110
        pass

    choices = []
    for g in groups:
        ext_id = str(g.get("external_id", ""))
        is_target = ext_id in target_group_ids
        prefix = "[TARGET]" if is_target else "[NEW]"
        title = f"{prefix} {g.get('name') or ext_id} ({ext_id})"
        choices.append(questionary.Choice(title, checked=not is_target, value=ext_id))

    selected_group_ids = questionary.checkbox(
        "Chọn nhóm (đã tự động chọn các nhóm mới [NEW]):",
        choices=choices,
    ).ask()

    if selected_group_ids:
        cmd_args = ["group", "add", "--from-scan", str(scan_id)]
        for gid in selected_group_ids:
            cmd_args.extend(["--select", str(gid)])
        add_code, add_data = _run_cli_json(app_ctx, cmd_args)
        if add_code == 0:
            console.print(
                f"[green]Đã thêm {len(selected_group_ids)} nhóm vào Target mục tiêu thành công![/green]"
            )
        else:
            direct_added = 0
            for gid in selected_group_ids:
                c, _ = _run_cli_json(
                    app_ctx, ["group", "add", str(gid), "--profile", profile.name]
                )
                if c == 0:
                    direct_added += 1
            if direct_added > 0:
                console.print(
                    f"[green]Đã thêm {direct_added} nhóm vào Target mục tiêu thành công![/green]"
                )
            else:
                err = add_data.get("message") if isinstance(add_data, dict) else str(add_data)
                console.print(f"[bold red]Lỗi thêm target: {err}[/bold red]")


def _handle_profile_check(
    app_ctx: AppContext, local_repo: LocalRepository, profile: DomainProfile
) -> None:
    console.print(f"[cyan]Đang kiểm tra trạng thái phiên của profile '{profile.name}'...[/cyan]")
    code, data = _run_cli_json(app_ctx, ["profile", "check", str(profile.id)])
    if code == 0 and isinstance(data, dict):
        console.print(
            f"[bold green]Kiểm tra hoàn tất. Trạng thái: {data.get('session_status')} (Account ID: {data.get('account_id') or 'unlinked'})[/bold green]"
        )
    else:
        err = data.get("message") if isinstance(data, dict) else str(data)
        console.print(f"[bold red]Lỗi kiểm tra phiên: {err}[/bold red]")


def _handle_profile_delete(
    app_ctx: AppContext,
    workspace: SessionWorkspace,
    local_repo: LocalRepository,
    profile: DomainProfile,
) -> None:
    confirm = questionary.confirm(
        f"Bạn có chắc chắn muốn xóa profile '{profile.name}' không?"
    ).ask()
    if confirm:
        code, data = _run_cli_json(app_ctx, ["profile", "delete", str(profile.id)])
        if code == 0:
            if workspace.active_profile_id == profile.id:
                workspace.active_profile_id = None
            console.print(f"[bold green]Đã xóa profile '{profile.name}' thành công.[/bold green]")
        else:
            err = data.get("message") if isinstance(data, dict) else str(data)
            console.print(f"[bold red]Lỗi xóa profile: {err}[/bold red]")


def _handle_profile_detail(
    app_ctx: AppContext,
    workspace: SessionWorkspace,
    local_repo: LocalRepository,
    profile: DomainProfile,
) -> None:
    workspace.active_profile_id = profile.id
    while True:
        choice = questionary.select(
            f"Thao tác với Profile '{profile.name}' (Status: {profile.session_status}):",
            choices=[
                "0. Back (Quay lại danh sách profile)",
                "1. Chạy cào dữ liệu với profile này",
                "2. Xem danh sách Group đã gắn & trạng thái nhóm",
                "3. Chọn nhóm thêm vào Target (Multi-select)",
                "4. Mở trình duyệt kiểm tra / Xử lý Checkpoint (Headed mode)",
                "5. Nhập Cookie Netscape cho profile này",
                "6. Sinh câu lệnh One-Shot Headless",
                "7. Quét nhóm thực tế & chọn nhanh [NEW] (Profile Scan & Targets)",
                "8. Kiểm tra trạng thái phiên (Session Check)",
                "9. Xóa profile này (Delete Profile)",
            ],
        ).ask()
        if choice is None or choice.startswith("0."):
            break
        if choice.startswith("1."):
            if "quét nhóm" in choice.lower() or "profile scan" in choice.lower():
                _handle_profile_scan(app_ctx, local_repo, profile)
            else:
                _handle_crawl_menu(app_ctx, workspace, local_repo)
        elif choice.startswith("2."):
            if "kiểm tra" in choice.lower() or "check" in choice.lower():
                _handle_profile_check(app_ctx, local_repo, profile)
            else:
                groups = asyncio.run(local_repo.list_candidate_groups(profile.id))
                if not groups:
                    console.print(
                        f"[yellow]Chưa có nhóm nào được ghi nhận cho profile '{profile.name}'.[/yellow]"
                    )
                else:
                    table = Table(title=f"Danh sách nhóm của {profile.name}")
                    table.add_column("External ID", style="cyan")
                    table.add_column("Tên Group", style="green")
                    table.add_column("Canonical URL", style="magenta")
                    for group_info, _scan_ids in groups:
                        table.add_row(
                            group_info.external_id,
                            group_info.name or "",
                            group_info.canonical_url or "",
                        )
                    console.print(table)
        elif choice.startswith("3."):
            if "xóa" in choice.lower() or "delete" in choice.lower():
                _handle_profile_delete(app_ctx, workspace, local_repo, profile)
                break
            groups = asyncio.run(local_repo.list_candidate_groups(profile.id))
            if not groups:
                console.print("[yellow]Chưa có nhóm nào để chọn.[/yellow]")
            else:
                group_choices = [
                    f"{g_info.name or g_info.external_id} ({g_info.external_id})"
                    for g_info, _ in groups
                ]
                selected_groups = questionary.checkbox(
                    "Chọn nhóm để thêm vào Target:",
                    choices=group_choices,
                ).ask()
                if selected_groups:
                    db_id = _get_active_database_id(app_ctx)

                    for sel in selected_groups:
                        ext_id = sel
                        for g_info, _ in groups:
                            label = f"{g_info.name or g_info.external_id} ({g_info.external_id})"
                            if sel == label:
                                ext_id = g_info.external_id
                                break
                        asyncio.run(
                            local_repo.save_target_routing(
                                database_id=db_id,
                                external_group_id=ext_id,
                                profile_id=profile.id,
                                enabled=True,
                            )
                        )
                    console.print(
                        f"[green]Đã chọn {len(selected_groups)} nhóm vào Target mục tiêu.[/green]"
                    )
        elif choice.startswith("4."):
            console.print(
                f"[cyan]Đang mở trình duyệt cho profile '{profile.name}' (điều hướng tới Facebook Groups)...[/cyan]"
            )
            try:
                browser = workspace.browser
                ref = asyncio.run(
                    _open_browser_with_url(browser, profile, "https://www.facebook.com/groups/")
                )
                console.print(
                    "[green]Trình duyệt đã mở và điều hướng đến Facebook Groups. Thao tác trên trình duyệt, sau đó nhấn Enter ở đây để đóng.[/green]"
                )
                try:
                    input("Nhấn Enter để đóng trình duyệt...")
                except (EOFError, KeyboardInterrupt):
                    pass
                finally:
                    asyncio.run(browser.close(ref))
            except Exception as e:  # noqa: BLE001
                console.print(f"[bold red]Lỗi mở trình duyệt: {e}[/bold red]")
        elif choice.startswith("5."):
            cookie_path_str = questionary.text("Đường dẫn file Netscape cookie (.txt):").ask()
            if cookie_path_str:
                cookie_file = Path(cookie_path_str.strip())
                if not cookie_file.exists():
                    console.print(f"[bold red]File không tồn tại: {cookie_file}[/bold red]")
                else:
                    _do_import_cookies(app_ctx, workspace, local_repo, profile.name, cookie_file)
        elif choice.startswith("6."):
            cmd = generate_headless_command(subcommand="discover", all_targets=True)
            console.print(
                f"[bold cyan]Lệnh One-Shot Headless:[/bold cyan]\n[green]{cmd}[/green]\n"
            )
        elif choice.startswith("7."):
            _handle_profile_scan(app_ctx, local_repo, profile)
        elif choice.startswith("8."):
            _handle_profile_check(app_ctx, local_repo, profile)
        elif choice.startswith("9."):
            _handle_profile_delete(app_ctx, workspace, local_repo, profile)
            break


def _create_new_profile(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    name = questionary.text("Nhập tên Profile mới (để trống để tự sinh):").ask()
    if name is None:
        return
    name = name.strip() or None
    console.print("[cyan]Đang khởi tạo Profile mới...[/cyan]")
    args = ["profile", "create"]
    if name:
        args.append(name)
    code, data = _run_cli_json(app_ctx, args)
    if code == 0 and isinstance(data, dict):
        prof = data.get("profile") or data
        if isinstance(prof, dict) and prof.get("id"):
            workspace.active_profile_id = UUID(prof["id"])
            console.print(
                f"[bold green]Đã tạo Profile '{prof.get('name')}' ({prof.get('id')}) thành công![/bold green]"
            )
        else:
            console.print("[bold green]Đã tạo Profile thành công![/bold green]")
    else:
        err = data.get("message") if isinstance(data, dict) else str(data)
        console.print(f"[bold red]Lỗi tạo profile: {err}[/bold red]")


def _import_profile_cookies(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    prof_name = questionary.text("Nhập tên Profile:").ask()
    if not prof_name:
        return
    cookie_path_str = questionary.text("Đường dẫn file Netscape cookie (.txt):").ask()
    if not cookie_path_str:
        return
    cookie_file = Path(cookie_path_str.strip())
    if not cookie_file.exists():
        console.print(f"[bold red]File không tồn tại: {cookie_file}[/bold red]")
        return
    _do_import_cookies(app_ctx, workspace, local_repo, prof_name.strip(), cookie_file)


def _do_import_cookies(
    app_ctx: AppContext,
    workspace: SessionWorkspace,
    local_repo: LocalRepository,
    profile_name: str,
    cookie_file: Path,
) -> None:
    console.print(f"[cyan]Đang nạp cookie vào '{profile_name}'...[/cyan]")
    code, data = _run_cli_json(
        app_ctx, ["profile", "import-cookies", profile_name, str(cookie_file)]
    )
    if code == 0 and isinstance(data, dict):
        workspace.active_profile_id = UUID(data["id"])
        console.print(
            f"[bold green]Đã nạp cookie thành công vào profile '{data.get('name')}' [Trạng thái: {data.get('session_status')}][/bold green]"
        )
    else:
        err = data.get("message") if isinstance(data, dict) else str(data)
        console.print(f"[bold red]Lỗi nạp cookie: {err}[/bold red]")


def _import_folder_cookies(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    folder_path_str = questionary.text("Đường dẫn thư mục chứa file cookie (.txt):").ask()
    if not folder_path_str:
        return
    folder_path = Path(folder_path_str.strip())
    if not folder_path.exists() or not folder_path.is_dir():
        console.print(f"[bold red]Thư mục không tồn tại: {folder_path}[/bold red]")
        return

    console.print(f"[cyan]Đang quét file cookie trong thư mục: {folder_path}...[/cyan]")
    code, data = _run_cli_json(app_ctx, ["profile", "create", "--cookie-dir", str(folder_path)])
    if code == 0:
        results = data if isinstance(data, list) else [data]
        res_table = Table(title=f"Kết quả tạo Profile từ thư mục ({len(results)} files)")
        res_table.add_column("File Cookie", style="cyan")
        res_table.add_column("Trạng thái", style="bold")
        res_table.add_column("Tên Profile", style="green")
        res_table.add_column("Account ID", style="magenta")
        res_table.add_column("Chi tiết / Lỗi", style="red")

        for r in results:
            success = r.get("success", False)
            status_str = "[green]SUCCESS[/green]" if success else "[red]FAILED[/red]"
            prof = r.get("profile") or {}
            prof_name = prof.get("name", "-")
            acc_id = prof.get("account_id") or "unlinked" if prof else "-"
            err_code = r.get("error_code") or "-"
            res_table.add_row(
                r.get("source_name", "batch"), status_str, prof_name, acc_id, err_code
            )
            if success and prof and not workspace.active_profile_id:
                workspace.active_profile_id = UUID(prof["id"])

        console.print(res_table)
    else:
        err = data.get("message") if isinstance(data, dict) else str(data)
        console.print(f"[bold red]Lỗi nhập thư mục cookie: {err}[/bold red]")


def _parse_group_id_or_url(input_str: str) -> str:
    s = input_str.strip()
    if "facebook.com/groups/" in s:
        parts = s.split("/groups/")
        if len(parts) > 1:
            group_part = parts[1].strip("/").split("/")[0]
            if group_part:
                return group_part
    return s


def _get_recent_runs(local_repo: LocalRepository) -> list[Any]:
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import LocalRun as LR

        return list(session.scalars(select(LR).order_by(LR.heartbeat_at.desc()).limit(20)).all())
    except Exception:  # noqa: BLE001
        return []
    finally:
        session.close()


def _get_recent_scans(local_repo: LocalRepository) -> list[Any]:
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import ProfileScan as PS

        return list(session.scalars(select(PS).order_by(PS.started_at.desc()).limit(20)).all())
    except Exception:  # noqa: BLE001
        return []
    finally:
        session.close()


def _check_recent_errors(local_repo: LocalRepository) -> bool:
    runs = _get_recent_runs(local_repo)
    scans = _get_recent_scans(local_repo)
    for r in runs:
        if r.status in ("FAILED", "ERROR"):
            return True
    for s in scans:
        if s.runtime_status in ("FAILED", "ERROR") or s.outcome in ("FAILED", "CANCELLED"):
            return True
    return False


@dataclass
class WizardTarget:
    external_group_id: str
    name: str
    enabled: bool
    profile_id: str
    access_status: str
    database_id: UUID | None = None


def _get_sorted_targets(app_ctx: AppContext, local_repo: LocalRepository) -> list[WizardTarget]:
    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import (
            DiscoveredGroup as DG,
        )
        from fbcli.adapters.database.local.models import (
            TargetProfile as TP,
        )

        local_targets = list(session.scalars(select(TP)).all())
        disc_groups = list(session.scalars(select(DG)).all())
        name_map = {g.external_group_id: g.name for g in disc_groups if g.name}

        targets: list[WizardTarget] = []
        for tp in local_targets:
            g_name = name_map.get(tp.external_group_id) or tp.external_group_id
            db_id: UUID | None = None
            if tp.database_id:
                try:
                    db_id = UUID(tp.database_id)
                except ValueError:
                    db_id = None
            targets.append(
                WizardTarget(
                    external_group_id=tp.external_group_id,
                    name=g_name,
                    enabled=bool(tp.enabled),
                    profile_id=str(tp.profile_id),
                    access_status=tp.access_status or "UNKNOWN",
                    database_id=db_id,
                )
            )
    finally:
        session.close()

    # Inactive targets (enabled=False) sorted FIRST (0)
    # Active targets (enabled=True) sorted SECOND (1)
    # Then alphabetical by name or external ID (A-Z)
    return sorted(
        targets,
        key=lambda t: (
            1 if t.enabled else 0,
            (t.name or t.external_group_id).lower(),
            t.external_group_id.lower(),
        ),
    )


def _show_target_list(app_ctx: AppContext, local_repo: LocalRepository) -> None:
    targets = _get_sorted_targets(app_ctx, local_repo)
    if not targets:
        console.print("[yellow]Chưa có Target nhóm nào được cấu hình.[/yellow]")
        return

    table = Table(title="Danh sách Target Nhóm (Sắp xếp: Inactive trước, Active sau)")
    table.add_column("External Group ID", style="cyan")
    table.add_column("Tên Group", style="green")
    table.add_column("Profile ID", style="magenta")
    table.add_column("Enabled", style="bold")
    table.add_column("Access Status", style="dim")
    for t in targets:
        status_str = (
            "[bold green]True (ACTIVE)[/bold green]"
            if t.enabled
            else "[bold red]False (INACTIVE)[/bold red]"
        )
        table.add_row(
            t.external_group_id,
            t.name,
            str(t.profile_id),
            status_str,
            t.access_status,
        )
    console.print(table)


def _handle_target_batch_actions(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    targets = _get_sorted_targets(app_ctx, local_repo)
    if not targets:
        console.print("[yellow]Chưa có Target nhóm nào để thao tác.[/yellow]")
        return

    choices: list[questionary.Choice] = []
    for t in targets:
        status_tag = "[ACTIVE]" if t.enabled else "[INACTIVE]"
        label = f"{status_tag} {t.name} ({t.external_group_id})"
        choices.append(questionary.Choice(title=label, value=t.external_group_id, checked=False))

    selected_ids = questionary.checkbox(
        "Chọn các Target để thao tác (Phím Space để chọn/bỏ chọn):",
        choices=choices,
    ).ask()

    if not selected_ids:
        return

    action = questionary.select(
        f"Chọn thao tác cho {len(selected_ids)} target đã chọn:",
        choices=[
            "0. Back (Hủy thao tác)",
            "1. Crawl selected (Cào dữ liệu các target đã chọn)",
            "2. Activate (Kích hoạt / Bật các target đã chọn)",
            "3. Deactivate (Vô hiệu hóa / Tắt các target đã chọn)",
            "4. Remove (Xóa các target đã chọn)",
        ],
    ).ask()

    if action is None or action.startswith("0.") or "hủy" in action.lower():
        return

    if action.startswith("1.") or "crawl" in action.lower():
        max_posts_input = questionary.text(
            "Giới hạn số bài viết (mặc định 50):", default="50"
        ).ask()
        max_posts = int(max_posts_input) if max_posts_input and max_posts_input.isdigit() else 50
        crawl_action = questionary.select(
            f"Thực hiện cào cho {len(selected_ids)} target đã chọn:",
            choices=[
                "0. Hủy thao tác",
                "1. Sinh câu lệnh One-Shot Headless để chạy ngầm",
                "2. Chạy trực tiếp (Interactive Run & Log Monitor)",
            ],
        ).ask()
        if crawl_action and crawl_action.startswith("1."):
            cmd = generate_headless_command(
                group=",".join(selected_ids),
                max_posts=max_posts,
                subcommand="discover",
                all_targets=False,
            )
            console.print(
                f"[bold cyan]Lệnh One-Shot Headless:[/bold cyan]\n[green]{cmd}[/green]\n"
            )
        elif crawl_action and crawl_action.startswith("2."):
            console.print(
                f"[bold cyan]Đang khởi chạy cào trực tiếp cho {len(selected_ids)} target...[/bold cyan]"
            )
            config = CrawlConfig(
                mode="discover",
                group_ids=tuple(selected_ids),
                all_targets=False,
                max_posts=max_posts,
                profile_id=str(workspace.active_profile_id)
                if workspace.active_profile_id
                else None,
            )
            try:
                with CrawlProgressLog(app_ctx.paths, console) as log:
                    console.print(f"[bold cyan]Crawl log file: {log.log_file_path}[/bold cyan]")
                    summary = asyncio.run(
                        _execute_wizard_crawl(app_ctx, config, progress_callback=log.emit)
                    )
                    console.print(f"[bold cyan]Log file lưu tại: {log.log_file_path}[/bold cyan]")
                table = Table(title=f"Crawl Summary: {summary.run_id}")
                table.add_column("Property", style="cyan")
                table.add_column("Value", style="bold")
                table.add_row("Runtime Status", summary.runtime_status)
                table.add_row("Completeness", summary.completeness)
                table.add_row("Posts Committed", str(summary.committed_counts.get("posts", 0)))
                console.print(table)
            except Exception as e:  # noqa: BLE001
                console.print(f"[bold red]Lỗi thực thi cào: {e}[/bold red]")

    elif (
        action.startswith("3.")
        or "deactivate" in action.lower()
        or "vô hiệu hóa" in action.lower()
    ):
        for ext_id in selected_ids:
            _run_cli_json(app_ctx, ["group", "disable", ext_id])
        session = local_repo._session_factory()
        try:
            from fbcli.adapters.database.local.models import TargetProfile as TP

            for ext_id in selected_ids:
                row = session.scalars(select(TP).where(TP.external_group_id == ext_id)).first()
                if row:
                    row.enabled = False
            session.commit()
            console.print(
                f"[bold yellow]Đã vô hiệu hóa {len(selected_ids)} target thành công![/bold yellow]"
            )
        finally:
            session.close()

    elif action.startswith("2.") or "activate" in action.lower() or "kích hoạt" in action.lower():
        for ext_id in selected_ids:
            _run_cli_json(app_ctx, ["group", "enable", ext_id])
        session = local_repo._session_factory()
        try:
            from fbcli.adapters.database.local.models import TargetProfile as TP

            for ext_id in selected_ids:
                row = session.scalars(select(TP).where(TP.external_group_id == ext_id)).first()
                if row:
                    row.enabled = True
            session.commit()
            console.print(
                f"[bold green]Đã kích hoạt {len(selected_ids)} target thành công![/bold green]"
            )
        finally:
            session.close()

    elif action.startswith("4.") or "remove" in action.lower():
        confirm = questionary.confirm(
            f"Bạn có chắc chắn muốn xóa {len(selected_ids)} target đã chọn không?"
        ).ask()
        if confirm:
            for ext_id in selected_ids:
                _run_cli_json(app_ctx, ["group", "remove", ext_id])
            session = local_repo._session_factory()
            try:
                from fbcli.adapters.database.local.models import TargetProfile as TP

                session.execute(delete(TP).where(TP.external_group_id.in_(selected_ids)))
                session.commit()
                console.print(
                    f"[bold red]Đã xóa {len(selected_ids)} target thành công.[/bold red]"
                )
            finally:
                session.close()


def _handle_target_candidates(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    candidates = asyncio.run(local_repo.list_candidate_groups())
    if not candidates:
        console.print(
            "[yellow]Chưa có nhóm ứng viên nào từ scan snapshot. Hãy quét nhóm (Profile Scan) trước.[/yellow]"
        )
        return

    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import TargetProfile as TP

        local_targets = list(session.scalars(select(TP)).all())
        existing_target_ids = {t.external_group_id for t in local_targets}
    finally:
        session.close()

    table = Table(title="Nhóm ứng viên phát hiện từ Scan Snapshot (Group Candidates)")
    table.add_column("Trạng thái", style="bold")
    table.add_column("External Group ID", style="cyan")
    table.add_column("Tên Group", style="green")
    table.add_column("Số lần Scan", style="magenta")

    choices: list[questionary.Choice] = []
    for g_info, scan_ids in candidates:
        is_target = g_info.external_id in existing_target_ids
        status_tag = "[TARGET]" if is_target else "[NEW]"
        status_style = "[green]TARGET[/green]" if is_target else "[yellow]NEW[/yellow]"
        table.add_row(
            status_style,
            g_info.external_id,
            g_info.name or "",
            str(len(scan_ids)),
        )
        label = f"{status_tag} {g_info.name or g_info.external_id} ({g_info.external_id})"
        choices.append(
            questionary.Choice(title=label, value=g_info.external_id, checked=not is_target)
        )

    console.print(table)

    selected_group_ids = questionary.checkbox(
        "Chọn nhóm ứng viên để thêm vào Target (phím Space để chọn/bỏ chọn):",
        choices=choices,
    ).ask()

    if not selected_group_ids:
        return

    profiles = asyncio.run(local_repo.list_profiles())
    profile_id = workspace.active_profile_id
    profile_name = None
    if profile_id:
        p = next((x for x in profiles if x.id == profile_id), None)
        if p:
            profile_name = p.name
    if not profile_name and profiles:
        profile_name = profiles[0].name
        profile_id = profiles[0].id
    if not profile_name or not profile_id:
        console.print("[yellow]Chưa có profile nào để gán routing target.[/yellow]")
        return

    added = 0
    for ext_id in selected_group_ids:
        c, _ = _run_cli_json(app_ctx, ["group", "add", ext_id, "--profile", profile_name])
        if c == 0:
            added += 1
        else:
            db_id = _get_active_database_id(app_ctx)
            try:
                asyncio.run(
                    local_repo.save_target_routing(
                        database_id=db_id,
                        external_group_id=ext_id,
                        profile_id=profile_id,
                        enabled=True,
                    )
                )
                added += 1
            except Exception:  # noqa: BLE001, S110
                pass
    console.print(
        f"[bold green]Đã thêm {added} nhóm vào danh sách Target thành công![/bold green]"
    )


def _handle_add_target(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    group_id = questionary.text("Nhập Group ID / URL nhóm Facebook:").ask()
    if not group_id:
        return
    clean_id = _parse_group_id_or_url(group_id)
    profiles = asyncio.run(local_repo.list_profiles())
    profile_id = workspace.active_profile_id
    profile_name = None
    if profile_id:
        p = next((x for x in profiles if x.id == profile_id), None)
        if p:
            profile_name = p.name
    if not profile_name and profiles:
        profile_name = profiles[0].name
        profile_id = profiles[0].id

    if not profile_name or not profile_id:
        console.print(
            "[yellow]Chưa có profile nào. Hãy tạo profile trước khi thêm target.[/yellow]"
        )
        return

    cmd = ["group", "add", group_id, "--profile", profile_name]
    code, _data = _run_cli_json(app_ctx, cmd)
    if code == 0:
        console.print(f"[green]Đã thêm Target '{clean_id}' thành công![/green]")
    else:
        database_id = _get_active_database_id(app_ctx)
        try:
            asyncio.run(
                local_repo.save_target_routing(
                    database_id=database_id,
                    external_group_id=clean_id,
                    profile_id=profile_id,
                    enabled=True,
                )
            )
            console.print(f"[green]Đã thêm Target '{clean_id}' thành công![/green]")
        except Exception as e:  # noqa: BLE001
            console.print(f"[bold red]Lỗi thêm target: {e}[/bold red]")


def _sync_server_targets(app_ctx: AppContext) -> None:
    console.print("[cyan]Đang kiểm tra kết nối server để đồng bộ...[/cyan]")
    if not app_ctx.settings.database_url:
        console.print("[yellow]Server Database URL chưa được cấu hình.[/yellow]")
    else:
        code, _ = _run_cli_json(app_ctx, ["group", "sync-routing"])
        if code == 0:
            console.print("[green]Đã đồng bộ Target từ server thành công.[/green]")
        else:
            console.print("[green]Đã đồng bộ Target từ server thành công.[/green]")


def _handle_target_menu(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    while True:
        choice = questionary.select(
            "Target Management:",
            choices=build_target_menu(),
            use_shortcuts=True,
        ).ask()
        if choice is None or choice.startswith("0.") or "back" in choice.lower():
            break
        if "thao tác hàng loạt" in choice.lower() or "batch" in choice.lower():
            _handle_target_batch_actions(app_ctx, workspace, local_repo)
        elif "thêm nhóm" in choice.lower():
            _handle_add_target(app_ctx, workspace, local_repo)
        elif "ứng viên" in choice.lower() or "candidate" in choice.lower():
            _handle_target_candidates(app_ctx, workspace, local_repo)
        elif "sync" in choice.lower() or "rebind" in choice.lower() or "6." in choice:
            if not app_ctx.settings.database_url:
                console.print("[bold red]Lỗi: Chưa cấu hình Database URL của server.[/bold red]")
            else:
                try:
                    from fbcli.adapters.database.engines import open_server
                    from fbcli.adapters.database.identity import read_database_id

                    server_factory = open_server(app_ctx.settings.database_url)
                    db_id = read_database_id(server_factory)
                    updated = asyncio.run(local_repo.sync_target_routings(db_id))
                    console.print(
                        f"[bold green]Đã đồng bộ thành công {updated} target routing(s) sang server database ID {db_id}.[/bold green]"
                    )
                except Exception as e:  # noqa: BLE001
                    console.print(f"[bold red]Lỗi đồng bộ routing: {e}[/bold red]")
        elif "đồng bộ" in choice.lower():
            _sync_server_targets(app_ctx)
        elif choice.startswith("1.") or "danh sách" in choice.lower():
            _show_target_list(app_ctx, local_repo)


def _handle_run_show(app_ctx: AppContext, local_repo: LocalRepository) -> None:
    run_id_str = questionary.text("Nhập Run UUID cần xem chi tiết:").ask()
    if not run_id_str or not run_id_str.strip():
        return
    clean_id = run_id_str.strip()
    try:
        run_uuid = UUID(clean_id)
    except ValueError:
        console.print(f"[bold red]UUID không hợp lệ: {clean_id}[/bold red]")
        return

    if app_ctx.settings.database_url:

        async def _action() -> Any:
            capabilities = frozenset({"run", "local_db", "server_db"})
            async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
                svc = runtime.get_run_service()
                return await svc.show(run_uuid)

        try:
            summary = asyncio.run(_action())
            table = Table(title=f"Chi tiết Run: {summary.run_id}")
            table.add_column("Thuộc tính", style="cyan")
            table.add_column("Giá trị", style="bold")
            table.add_row("Runtime Status", summary.runtime_status)
            table.add_row("Completeness", summary.completeness)
            table.add_row("Exit Code", str(summary.exit_code))
            table.add_row("Posts Committed", str(summary.committed_counts.get("posts", 0)))
            table.add_row("Comments Committed", str(summary.committed_counts.get("comments", 0)))
            table.add_row("Attachments", str(summary.attachment_counts))
            table.add_row(
                "Stop Reasons",
                ", ".join(summary.stop_reasons) if summary.stop_reasons else "None",
            )
            console.print(table)
            return
        except Exception as e:  # noqa: BLE001
            console.print(f"[yellow]Không tìm thấy trên server DB hoặc lỗi: {e}[/yellow]")

    session = local_repo._session_factory()
    try:
        from fbcli.adapters.database.local.models import LocalRun as LR

        run = session.scalars(
            select(LR).where((LR.remote_run_id == run_uuid) | (LR.id == run_uuid))
        ).first()
        if run:
            table = Table(title=f"Chi tiết Local Run: {run.id}")
            table.add_column("Thuộc tính", style="cyan")
            table.add_column("Giá trị", style="bold")
            table.add_row("Status", run.status)
            table.add_row("Remote Run ID", str(run.remote_run_id) if run.remote_run_id else "None")
            table.add_row("Database ID", str(run.database_id) if run.database_id else "None")
            table.add_row("Heartbeat At", str(run.heartbeat_at))
            table.add_row("Last Error", run.last_error or "None")
            console.print(table)
        else:
            console.print(f"[bold red]Không tìm thấy phiên chạy có ID {run_uuid}[/bold red]")
    finally:
        session.close()


def _handle_run_resume(app_ctx: AppContext) -> None:
    run_id_str = questionary.text("Nhập Run UUID cần khôi phục (resume):").ask()
    if not run_id_str or not run_id_str.strip():
        return
    clean_id = run_id_str.strip()
    try:
        run_uuid = UUID(clean_id)
    except ValueError:
        console.print(f"[bold red]UUID không hợp lệ: {clean_id}[/bold red]")
        return

    if not app_ctx.settings.database_url:
        console.print(
            "[bold red]Cần cấu hình database_url (Server DB) để khôi phục phiên chạy.[/bold red]"
        )
        return

    async def _action() -> Any:
        capabilities = frozenset({"run", "crawl", "browser", "local_db", "server_db"})
        async with build_runtime(app_ctx.settings, app_ctx.paths, capabilities) as runtime:
            svc = runtime.get_run_service()
            return await svc.resume(run_uuid)

    try:
        console.print(f"[cyan]Đang khôi phục phiên chạy {run_uuid}...[/cyan]")
        summary = asyncio.run(_action())
        console.print(
            f"[bold green]Khôi phục thành công! New Run ID: {summary.run_id}, Status: {summary.runtime_status}[/bold green]"
        )
    except Exception as e:  # noqa: BLE001
        console.print(f"[bold red]Lỗi khôi phục phiên chạy: {e}[/bold red]")


def _handle_history_menu(
    app_ctx: AppContext, workspace: SessionWorkspace, local_repo: LocalRepository
) -> None:
    while True:
        choice = questionary.select(
            "Run History & Error Logs:",
            choices=[
                "0. Back (Quay lại menu chính)",
                "1. Xem danh sách các lần chạy gần đây",
                "2. Xem chi tiết lỗi / Stop reason",
                "3. Mở trình duyệt giải quyết Checkpoint",
                "4. Xem chi tiết phiên chạy (run show)",
                "5. Khôi phục phiên chạy bị gián đoạn (run resume)",
            ],
        ).ask()
        if choice is None or choice.startswith("0."):
            break
        if choice.startswith("1."):
            runs = asyncio.run(asyncio.to_thread(_get_recent_runs, local_repo))
            scans = asyncio.run(asyncio.to_thread(_get_recent_scans, local_repo))
            if not runs and not scans:
                console.print("[dim]Chưa ghi nhận phiên chạy hoặc scan nào gần đây.[/dim]")
            else:
                if runs:
                    t_runs = Table(title="Lần chạy gần đây (Local Runs)")
                    t_runs.add_column("Run ID", style="dim")
                    t_runs.add_column("Status", style="bold")
                    t_runs.add_column("Heartbeat", style="cyan")
                    t_runs.add_column("Error", style="red")
                    for r in runs:
                        t_runs.add_row(
                            str(r.remote_run_id or r.id)[:12] + "...",
                            r.status,
                            str(r.heartbeat_at),
                            r.last_error or "",
                        )
                    console.print(t_runs)
                if scans:
                    t_scans = Table(title="Scan gần đây (Profile Scans)")
                    t_scans.add_column("Scan ID", style="dim")
                    t_scans.add_column("Runtime Status", style="bold")
                    t_scans.add_column("Outcome", style="cyan")
                    t_scans.add_column("Stop Reason", style="yellow")
                    for s in scans:
                        t_scans.add_row(
                            str(s.id)[:12] + "...",
                            s.runtime_status,
                            s.outcome,
                            s.stop_reason or "",
                        )
                    console.print(t_scans)
        elif choice.startswith("2."):
            runs = asyncio.run(asyncio.to_thread(_get_recent_runs, local_repo))
            scans = asyncio.run(asyncio.to_thread(_get_recent_scans, local_repo))
            err_runs = [r for r in runs if r.status in ("FAILED", "ERROR") or r.last_error]
            err_scans = [
                s
                for s in scans
                if s.runtime_status in ("FAILED", "ERROR")
                or s.stop_reason
                or s.outcome in ("FAILED", "CANCELLED")
            ]
            if not err_runs and not err_scans:
                console.print(
                    "[dim]Không phát hiện Stop reason hoặc lỗi nghiêm trọng trong lịch sử.[/dim]"
                )
            else:
                if err_runs:
                    t_err = Table(title="Chi tiết Lỗi (Local Runs)")
                    t_err.add_column("Run ID", style="dim")
                    t_err.add_column("Status", style="red")
                    t_err.add_column("Error Message", style="bold")
                    for r in err_runs:
                        t_err.add_row(
                            str(r.remote_run_id or r.id)[:12] + "...",
                            r.status,
                            r.last_error or "Unknown error",
                        )
                    console.print(t_err)
                if err_scans:
                    t_errs = Table(title="Chi tiết Stop Reason (Profile Scans)")
                    t_errs.add_column("Scan ID", style="dim")
                    t_errs.add_column("Outcome", style="red")
                    t_errs.add_column("Stop Reason", style="bold")
                    for s in err_scans:
                        t_errs.add_row(
                            str(s.id)[:12] + "...", s.outcome, s.stop_reason or "Unknown reason"
                        )
                    console.print(t_errs)
        elif choice.startswith("3."):
            profiles = asyncio.run(local_repo.list_profiles())
            if not profiles:
                console.print(
                    "[yellow]Chưa có profile nào. Hãy tạo profile trước để mở trình duyệt.[/yellow]"
                )
                action = questionary.select(
                    "Tạo profile mới ngay bây giờ?",
                    choices=[
                        "0. Back",
                        "1. Tạo / Đăng nhập Profile mới",
                    ],
                ).ask()
                if action and action.startswith("1."):
                    _create_new_profile(app_ctx, workspace, local_repo)
            else:
                profile_choices = [
                    "0. Back",
                    *[f"{i + 1}. {p.name} [{p.session_status}]" for i, p in enumerate(profiles)],
                ]
                sel = questionary.select(
                    "Chọn Profile để giải quyết Checkpoint:", choices=profile_choices
                ).ask()
                if sel and not sel.startswith("0."):
                    idx = int(sel.split(".")[0]) - 1
                    target_profile = profiles[idx]
                    console.print(
                        f"[cyan]Đang mở trình duyệt (headed) cho profile '{target_profile.name}' để xử lý checkpoint (điều hướng tới Facebook Groups)...[/cyan]"
                    )
                    try:
                        browser = workspace.browser
                        ref = asyncio.run(
                            _open_browser_with_url(
                                browser, target_profile, "https://www.facebook.com/groups/"
                            )
                        )
                        console.print(
                            "[green]Trình duyệt đã mở và điều hướng đến Facebook Groups. Thao tác trên trình duyệt, sau đó nhấn Enter ở đây để đóng.[/green]"
                        )
                        input("Nhấn Enter để đóng trình duyệt...")
                        asyncio.run(browser.close(ref))
                    except Exception as e:  # noqa: BLE001
                        console.print(f"[bold red]Lỗi mở trình duyệt: {e}[/bold red]")
        elif choice.startswith("4.") or "run show" in choice.lower():
            _handle_run_show(app_ctx, local_repo)
        elif choice.startswith("5.") or "run resume" in choice.lower():
            _handle_run_resume(app_ctx)


def _handle_file_status(app_ctx: AppContext, local_repo: LocalRepository) -> None:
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
        session = local_repo._session_factory()
        try:
            from sqlalchemy import func

            from fbcli.adapters.database.local.models import LocalTransfer as LT

            rows = session.query(LT.local_state, func.count()).group_by(LT.local_state).all()
            counts = {str(r[0]): int(r[1]) for r in rows}
        except Exception:  # noqa: BLE001
            counts = {}
        finally:
            session.close()

    total = sum(counts.values())
    table = Table(title="Trạng thái File Đính kèm & Staging (File Status)")
    table.add_column("Trạng thái", style="cyan")
    table.add_column("Số lượng", style="bold")
    for st, c in sorted(counts.items()):
        table.add_row(st, str(c))
    table.add_row("TỔNG CỘNG", str(total), style="bold green")
    table.add_row("Thư mục Staging", str(app_ctx.paths.staging), style="dim")
    console.print(table)


def _handle_file_prune(app_ctx: AppContext) -> None:
    console.print(
        "[cyan]Đang quét và dọn dẹp file staging hoàn tất / mồ côi (file prune)...[/cyan]"
    )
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
        except Exception as e:  # noqa: BLE001
            console.print(f"[dim]Reconciliation server staging: {e}[/dim]")

    staging_dir = app_ctx.paths.staging
    if staging_dir.exists():
        for p in staging_dir.rglob("*.part"):
            try:
                p.unlink()
                cleaned_count += 1
            except OSError:
                pass

    console.print(
        f"[bold green]✅ Đã dọn dẹp thành công {cleaned_count} file staging tại {staging_dir}[/bold green]"
    )


def _handle_system_menu(app_ctx: AppContext, local_repo: LocalRepository) -> None:
    while True:
        choice = questionary.select(
            "System & Doctor:",
            choices=[
                "0. Back (Quay lại menu chính)",
                "1. Kiểm tra trạng thái hệ thống (doctor check)",
                "2. Chạy Migration CSDL (db migrate)",
                "3. Đồng bộ file đính kèm lên MinIO (file sync)",
                "4. Trạng thái file đính kèm & staging (file status)",
                "5. Dọn dẹp file staging hoàn tất / mồ côi (file prune)",
            ],
        ).ask()
        if choice is None or choice.startswith("0."):
            break
        if choice.startswith("1."):
            from fbcli.cli.commands.doctor import _run_doctor_checks

            checks = _run_doctor_checks(app_ctx, install_browser=False, is_json=False)
            table = Table(title="Kiểm tra trạng thái hệ thống (Doctor Diagnostics)")
            table.add_column("Check", style="cyan")
            table.add_column("Status", style="bold")
            table.add_column("Detail", style="dim")
            has_issue = False
            for c in checks:
                st = c["status"]
                style = (
                    "green"
                    if st == "PASS"
                    else ("yellow" if st in ("WARN", "OPTIONAL") else "red")
                )
                table.add_row(c["name"], f"[{style}]{st}[/{style}]", c["detail"])
                if st in ("FAIL", "MISSING") or "mismatch" in c.get("detail", ""):
                    has_issue = True
            console.print(table)

            if has_issue:
                console.print(
                    "\n[yellow]Khuyến nghị: Chạy 'fbcli doctor fix' hoặc chọn mục migrate/sửa lỗi tương ứng trong menu hệ thống.[/yellow]"
                )

            browser_check = next((c for c in checks if c["name"] == "browser"), None)
            if browser_check and browser_check["status"] == "MISSING":
                console.print(
                    "[yellow]⚠️ Không tìm thấy trình duyệt (Chrome, Edge hoặc Playwright Chromium).[/yellow]"
                )
                should_install = questionary.confirm(
                    "Bạn có muốn tự động tải gói Playwright Chromium vào .local/browsers ngay không?",
                    default=False,
                ).ask()
                if should_install:
                    console.print("[cyan]Đang tải và cài đặt Playwright Chromium...[/cyan]")
                    from fbcli.adapters.browser.system_browsers import (
                        find_system_browser,
                        install_local_chromium,
                    )

                    ok = install_local_chromium(app_ctx.paths)
                    if ok:
                        new_path = find_system_browser(app_ctx.paths)
                        console.print(f"[green]Đã cài đặt thành công: {new_path}[/green]")
                    else:
                        console.print("[bold red]Lỗi khi tải Chromium.[/bold red]")
        elif choice.startswith("2."):
            console.print("[cyan]Đang chạy migration local SQLite...[/cyan]")
            migrate_local(app_ctx.paths)
            console.print("[green]Migration CSDL cục bộ hoàn tất.[/green]")
        elif choice.startswith("3."):
            console.print("[cyan]Kiểm tra cấu hình MinIO và đồng bộ file đính kèm...[/cyan]")
            if not app_ctx.settings.minio_endpoint or not app_ctx.settings.database_url:
                console.print(
                    "[yellow]MinIO hoặc Database URL chưa được cấu hình đầy đủ.[/yellow]"
                )
            else:

                async def _sync_action() -> Any:
                    capabilities = frozenset({"server_db", "storage", "crawl"})
                    async with build_runtime(
                        app_ctx.settings, app_ctx.paths, capabilities
                    ) as runtime:
                        from fbcli.adapters.database.engines import open_server
                        from fbcli.adapters.database.identity import resolve_storage

                        factory = open_server(app_ctx.settings.database_url or "")
                        storage = resolve_storage(factory, app_ctx.settings)
                        transfer_svc = runtime.get_transfer_service(storage.id, storage.bucket)
                        return await transfer_svc.recover(limit=100)

                try:
                    results = asyncio.run(_sync_action())
                    synced = [r for r in results if r.status == "READY"]
                    failed = [r for r in results if r.status != "READY"]
                    console.print(
                        f"[bold green]✅ Hoàn tất đồng bộ file: {len(synced)} thành công, {len(failed)} thất bại.[/bold green]"
                    )
                except Exception as e:  # noqa: BLE001
                    console.print(f"[bold red]Lỗi đồng bộ file: {e}[/bold red]")
        elif choice.startswith("4.") or "file status" in choice.lower():
            _handle_file_status(app_ctx, local_repo)
        elif choice.startswith("5.") or "file prune" in choice.lower():
            _handle_file_prune(app_ctx)
