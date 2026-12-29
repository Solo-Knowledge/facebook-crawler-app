"""Doctor command for checking environment and config."""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path
from typing import Any

import typer
from rich.table import Table

from fbcli.cli.context import AppContext
from fbcli.cli.output import console, render_json
from fbcli.config.redaction import redact
from fbcli.domain.errors import CommandError

app = typer.Typer(help="Inspect environment, dependencies, and configuration.")


def _run_doctor_checks(
    app_ctx: AppContext, install_browser: bool, is_json: bool
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    # Check 1: Python version
    checks.append(
        {
            "name": "python_version",
            "status": "PASS",
            "detail": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        }
    )

    # Check 2: Configuration resolved
    db_detail = redact(app_ctx.settings.database_url or "not configured")
    checks.append(
        {
            "name": "database_url",
            "status": "CONFIGURED" if app_ctx.settings.database_url else "OPTIONAL",
            "detail": db_detail,
        }
    )

    minio_detail = app_ctx.settings.minio_endpoint or "not configured"
    checks.append(
        {
            "name": "minio_endpoint",
            "status": "CONFIGURED" if app_ctx.settings.minio_endpoint else "OPTIONAL",
            "detail": minio_detail,
        }
    )

    # Check 3: State directory
    checks.append(
        {
            "name": "state_dir",
            "status": "EXISTS" if app_ctx.paths.base.exists() else "NOT_INITIALIZED",
            "detail": str(app_ctx.paths.base),
        }
    )

    # Check 4: Local write permission probe (only when base exists)
    write_status = "SKIPPED"
    write_detail = "state directory not initialized"
    if app_ctx.paths.base.exists():
        try:
            with tempfile.NamedTemporaryFile(
                dir=app_ctx.paths.base, prefix=".doctor_probe_"
            ) as tf:
                tf.write(b"ok")
                tf.flush()
            write_status = "PASS"
            write_detail = "writable"
        except OSError as exc:
            write_status = "FAIL"
            write_detail = str(exc)

    checks.append(
        {
            "name": "local_write",
            "status": write_status,
            "detail": write_detail,
        }
    )

    # Check 4a: Local database schema and tables
    if not app_ctx.paths.state_db.exists():
        checks.append(
            {
                "name": "local_db_status",
                "status": "NOT_INITIALIZED",
                "detail": f"{app_ctx.paths.state_db.name} not found",
            }
        )
    else:
        try:
            from sqlalchemy import create_engine, inspect

            from fbcli.adapters.database.local.models import Base as LocalBase
            from fbcli.adapters.database.migration import local_status

            l_status = local_status(app_ctx.paths)
            engine = create_engine(f"sqlite:///{app_ctx.paths.state_db}")
            with engine.connect() as conn:
                inspector = inspect(conn)
                existing_tables = set(inspector.get_table_names())
                expected_tables = set(LocalBase.metadata.tables.keys())
                missing_tables = sorted(expected_tables - existing_tables)

            if not l_status.initialized or missing_tables:
                checks.append(
                    {
                        "name": "local_db_status",
                        "status": "FAIL",
                        "detail": f"missing tables: {', '.join(missing_tables)}"
                        if missing_tables
                        else "migration not initialized",
                    }
                )
            elif not l_status.compatible:
                checks.append(
                    {
                        "name": "local_db_status",
                        "status": "WARN",
                        "detail": f"revision mismatch (current={l_status.current}, head={l_status.head})",
                    }
                )
            else:
                checks.append(
                    {
                        "name": "local_db_status",
                        "status": "PASS",
                        "detail": f"{len(existing_tables)} tables, revision {l_status.current}",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                {
                    "name": "local_db_status",
                    "status": "FAIL",
                    "detail": str(exc),
                }
            )

    # Check 4b: Server database connection and schema
    if not app_ctx.settings.database_url:
        checks.append(
            {
                "name": "server_db_connection",
                "status": "OPTIONAL",
                "detail": "database_url not configured",
            }
        )
        checks.append(
            {
                "name": "server_db_schema",
                "status": "OPTIONAL",
                "detail": "database_url not configured",
            }
        )
    else:
        db_conn_ok = False
        try:
            from sqlalchemy import create_engine, inspect, text

            from fbcli.adapters.database.migration import server_status
            from fbcli.adapters.database.server.models import ServerBase

            server_engine = create_engine(app_ctx.settings.database_url)
            with server_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_conn_ok = True
            checks.append(
                {
                    "name": "server_db_connection",
                    "status": "PASS",
                    "detail": "connected successfully",
                }
            )

            s_status = server_status(app_ctx.settings.database_url)
            with server_engine.connect() as conn:
                inspector = inspect(conn)
                server_tables = set(inspector.get_table_names())
                expected_server_tables = set(ServerBase.metadata.tables.keys())
                missing_server_tables = sorted(expected_server_tables - server_tables)

            if not s_status.initialized or missing_server_tables:
                checks.append(
                    {
                        "name": "server_db_schema",
                        "status": "FAIL",
                        "detail": f"missing tables: {', '.join(missing_server_tables)}"
                        if missing_server_tables
                        else "migration not initialized",
                    }
                )
            elif not s_status.compatible:
                checks.append(
                    {
                        "name": "server_db_schema",
                        "status": "WARN",
                        "detail": f"revision mismatch (current={s_status.current}, head={s_status.head})",
                    }
                )
            else:
                checks.append(
                    {
                        "name": "server_db_schema",
                        "status": "PASS",
                        "detail": f"{len(expected_server_tables)}/{len(expected_server_tables)} tables, revision {s_status.current}",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            if not db_conn_ok:
                checks.append(
                    {
                        "name": "server_db_connection",
                        "status": "FAIL",
                        "detail": f"connection failed: {exc}",
                    }
                )
            checks.append(
                {
                    "name": "server_db_schema",
                    "status": "FAIL",
                    "detail": f"inspection failed: {exc}",
                }
            )

    # Check 4b-2: Worker node registration
    if not app_ctx.settings.database_url:
        checks.append(
            {
                "name": "worker_registration",
                "status": "OPTIONAL",
                "detail": "database_url not configured",
            }
        )
    elif not db_conn_ok:
        checks.append(
            {
                "name": "worker_registration",
                "status": "FAIL",
                "detail": "server database not connected",
            }
        )
    else:
        try:
            import asyncio
            import socket
            from uuid import UUID

            from fbcli.adapters.database.engines import open_server
            from fbcli.adapters.database.local.fs_profiles import LocalProfileManager
            from fbcli.adapters.database.server.stateless_repositories import WorkerRepository

            fs_mgr = LocalProfileManager(app_ctx.paths)
            worker_id = UUID(fs_mgr.get_device_id())
            server_factory = open_server(app_ctx.settings.database_url)
            worker_repo = WorkerRepository(server_factory)
            hostname = socket.gethostname()
            worker_node = asyncio.run(worker_repo.register_or_heartbeat(worker_id, hostname))
            checks.append(
                {
                    "name": "worker_registration",
                    "status": "PASS",
                    "detail": f"registered worker_id={worker_id}, hostname={worker_node.hostname}",
                }
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                {
                    "name": "worker_registration",
                    "status": "FAIL",
                    "detail": f"registration failed: {exc}",
                }
            )

    # Check 4c: MinIO connection, bucket, and R/W probe
    if not app_ctx.settings.minio_endpoint:
        checks.append(
            {
                "name": "minio_connection",
                "status": "OPTIONAL",
                "detail": "minio_endpoint not configured",
            }
        )
        checks.append(
            {
                "name": "minio_bucket",
                "status": "OPTIONAL",
                "detail": "minio_endpoint not configured",
            }
        )
    else:
        try:
            from minio import Minio

            clean_endpoint = app_ctx.settings.minio_endpoint.replace("http://", "").replace(
                "https://", ""
            )
            minio_client = Minio(
                endpoint=clean_endpoint,
                access_key=app_ctx.settings.minio_access_key or "fbcli",
                secret_key=app_ctx.settings.minio_secret_key or "fbcli_secret",
                secure=app_ctx.settings.minio_secure,
            )
            # Probe connection via list_buckets
            minio_client.list_buckets()
            checks.append(
                {
                    "name": "minio_connection",
                    "status": "PASS",
                    "detail": f"connected to {clean_endpoint}",
                }
            )

            bucket_name = app_ctx.settings.minio_bucket or "fbcli-attachments"
            if not minio_client.bucket_exists(bucket_name):
                checks.append(
                    {
                        "name": "minio_bucket",
                        "status": "MISSING",
                        "detail": f"bucket '{bucket_name}' does not exist",
                    }
                )
            else:
                prefix = app_ctx.settings.minio_prefix or "attachments"
                probe_key = f"{prefix}/.doctor_probe.tmp"
                probe_data = b"probe_ok"
                try:
                    minio_client.put_object(
                        bucket_name=bucket_name,
                        object_name=probe_key,
                        data=io.BytesIO(probe_data),
                        length=len(probe_data),
                    )
                    minio_client.remove_object(bucket_name, probe_key)
                    checks.append(
                        {
                            "name": "minio_bucket",
                            "status": "PASS",
                            "detail": f"bucket '{bucket_name}' verified (read/write pass)",
                        }
                    )
                except Exception as probe_exc:  # noqa: BLE001
                    checks.append(
                        {
                            "name": "minio_bucket",
                            "status": "WARN",
                            "detail": f"bucket '{bucket_name}' exists but probe failed: {probe_exc}",
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                {
                    "name": "minio_connection",
                    "status": "FAIL",
                    "detail": f"connection failed: {exc}",
                }
            )
            checks.append(
                {
                    "name": "minio_bucket",
                    "status": "FAIL",
                    "detail": "cannot verify bucket",
                }
            )

    # Check 4d: Browser availability and auto-install option
    from fbcli.adapters.browser.system_browsers import (
        find_system_browser,
        install_local_chromium,
    )

    browser_path = find_system_browser(app_ctx.paths)
    browser_status = "PASS" if browser_path else "MISSING"
    browser_detail = browser_path or "no system or local chromium found"
    if not browser_path and install_browser:
        if not is_json:
            console.print(
                "[cyan]Đang tải và cài đặt Playwright Chromium vào .local/browsers...[/cyan]"
            )
        success = install_local_chromium(app_ctx.paths)
        if success:
            browser_path = find_system_browser(app_ctx.paths)
            browser_status = "PASS"
            browser_detail = browser_path or "installed successfully"
        else:
            browser_status = "FAIL"
            browser_detail = "failed to download chromium"

    checks.append(
        {
            "name": "browser",
            "status": browser_status,
            "detail": browser_detail,
        }
    )

    # Check 5: Database routing alignment
    if app_ctx.settings.database_url and app_ctx.paths.base.exists():
        try:
            from sqlalchemy import select

            from fbcli.adapters.database.engines import open_local, open_server
            from fbcli.adapters.database.identity import read_database_id
            from fbcli.adapters.database.local.models import TargetProfile

            server_factory = open_server(app_ctx.settings.database_url)
            server_db_id = str(read_database_id(server_factory))
            local_factory = open_local(app_ctx.paths)
            with local_factory() as local_session:
                routings = list(local_session.scalars(select(TargetProfile)).all())
                if routings:
                    matching = [r for r in routings if r.database_id == server_db_id]
                    if matching:
                        routing_status = "PASS"
                        routing_detail = f"{len(matching)} target(s) routed to active database"
                    else:
                        routing_status = "WARN"
                        routing_detail = f"0/{len(routings)} target(s) match server database_id ({server_db_id[:8]}...)"
                else:
                    routing_status = "OPTIONAL"
                    routing_detail = "no local target routings configured"
            checks.append(
                {
                    "name": "target_routing",
                    "status": routing_status,
                    "detail": routing_detail,
                }
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                {
                    "name": "target_routing",
                    "status": "WARN",
                    "detail": f"cannot inspect routing: {exc}",
                }
            )

    return checks


@app.callback(invoke_without_command=True)
def doctor_cmd(
    ctx: typer.Context,
    self_test: bool = typer.Option(False, "--self-test", help="Run synthetic isolated self-test."),
    test_manifest: Path | None = typer.Option(
        None, "--test-manifest", help="Path to verified test manifest."
    ),
    install_browser: bool = typer.Option(
        False,
        "--install-browser",
        help="Automatically install Chromium into .local/browsers if missing.",
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Run diagnostic checks without modifying workspace state."""
    if ctx.invoked_subcommand is not None:
        return
    app_ctx: AppContext = ctx.obj
    is_json = json_mode or (app_ctx is not None and app_ctx.json_mode)
    checks = _run_doctor_checks(app_ctx, install_browser, is_json)

    if self_test:
        import asyncio

        from selftest.runner import run_selftest

        try:
            st_result = asyncio.run(run_selftest(app_ctx.paths, test_manifest=test_manifest))
            checks.append(
                {
                    "name": "browser_selftest",
                    "status": st_result["status"],
                    "detail": f"chromium: {st_result['marker']}, js: {st_result['js_loaded']}",
                }
            )
            if st_result.get("db_readiness") != "SKIPPED":
                checks.append(
                    {
                        "name": "manifest_services",
                        "status": st_result["db_readiness"],
                        "detail": "loopback database check",
                    }
                )
        except CommandError as err:
            checks.append(
                {
                    "name": "browser_selftest",
                    "status": "FAIL",
                    "detail": f"[{err.code}] {err.message}",
                }
            )
            if is_json:
                render_json({"checks": checks, "error": err.code, "message": err.message})
            else:
                table = Table(title="Doctor Diagnostics")
                table.add_column("Check", style="cyan")
                table.add_column("Status", style="bold")
                table.add_column("Detail", style="dim")
                for c in checks:
                    table.add_row(c["name"], c["status"], c["detail"])
                console.print(table)
            raise typer.Exit(err.exit_code)

    has_issue = any(
        c["status"] in ("FAIL", "MISSING") or "mismatch" in c.get("detail", "") for c in checks
    )
    recommendation = (
        "Khuyến nghị: Chạy 'fbcli doctor fix' để tự động áp dụng migration và khởi tạo bucket."
        if has_issue
        else None
    )

    if is_json:
        data: dict[str, Any] = {"checks": checks}
        if recommendation:
            data["recommendation"] = recommendation
        render_json(data)
    else:
        table = Table(title="Doctor Diagnostics")
        table.add_column("Check", style="cyan")
        table.add_column("Status", style="bold")
        table.add_column("Detail", style="dim")
        for c in checks:
            st = c["status"]
            style = (
                "green" if st == "PASS" else ("yellow" if st in ("WARN", "OPTIONAL") else "red")
            )
            table.add_row(c["name"], f"[{style}]{st}[/{style}]", c["detail"])
        console.print(table)
        if recommendation:
            console.print(f"\n[yellow]{recommendation}[/yellow]")


@app.command(name="fix")
def doctor_fix_cmd(
    ctx: typer.Context,
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Automatically apply all fixes without prompting.",
    ),
    json_mode: bool = typer.Option(False, "--json", help="Output machine-readable JSON."),
) -> None:
    """Automatically apply pending migrations and create missing MinIO buckets."""
    app_ctx: AppContext = ctx.obj
    if app_ctx is None:
        raise typer.BadParameter("AppContext not initialized.")

    is_json = json_mode or app_ctx.json_mode
    checks = _run_doctor_checks(app_ctx, install_browser=False, is_json=is_json)

    needs_local_migrate = any(
        c["name"] == "local_db_status" and c["status"] != "PASS" for c in checks
    )
    server_conn_ok = any(
        c["name"] == "server_db_connection" and c["status"] == "PASS" for c in checks
    )
    server_schema_bad = any(
        c["name"] == "server_db_schema" and c["status"] in ("FAIL", "WARN") for c in checks
    )
    needs_server_migrate = (
        server_conn_ok and server_schema_bad and bool(app_ctx.settings.database_url)
    )

    minio_conn_ok = any(c["name"] == "minio_connection" and c["status"] == "PASS" for c in checks)
    minio_bucket_missing = any(
        c["name"] == "minio_bucket" and c["status"] == "MISSING" for c in checks
    )
    needs_minio_bucket = (
        minio_conn_ok and minio_bucket_missing and bool(app_ctx.settings.minio_endpoint)
    )

    actions: list[tuple[str, str]] = []
    if needs_local_migrate:
        actions.append(("migrate_local", "Khởi tạo workspace local và chạy migrate_local"))
    if needs_server_migrate:
        actions.append(("migrate_server", "Chạy migrate_server cho cơ sở dữ liệu server"))
    if needs_minio_bucket:
        bucket_name = app_ctx.settings.minio_bucket or "fbcli-attachments"
        actions.append(("create_minio_bucket", f"Tạo MinIO bucket '{bucket_name}'"))

    if not actions:
        if is_json:
            render_json(
                {
                    "status": "ok",
                    "message": "Mọi cấu hình database và storage đều đã chuẩn hóa, không cần sửa chữa.",
                    "fixed": [],
                    "checks": checks,
                }
            )
        else:
            console.print(
                "[green]Mọi cấu hình database và storage đều đã chuẩn hóa, không cần sửa chữa.[/green]"
            )
        raise typer.Exit(0)

    if not yes:
        if is_json:
            render_json(
                {
                    "status": "prompt_required",
                    "message": "Cần xác nhận để thực hiện sửa chữa. Sử dụng cờ --yes để tự động xác nhận.",
                    "actions_pending": [a[0] for a in actions],
                }
            )
            raise typer.Exit(1)

        console.print("[yellow]Các hạng mục cần sửa chữa:[/yellow]")
        for _, desc in actions:
            console.print(f" - {desc}")
        confirmed = typer.confirm("Bạn có muốn tự động sửa các mục trên không?", default=False)
        if not confirmed:
            console.print("[yellow]Đã hủy thao tác sửa chữa.[/yellow]")
            raise typer.Exit(0)

    performed: list[str] = []
    errors: list[str] = []

    for action_id, _ in actions:
        if action_id == "migrate_local":
            try:
                if not is_json:
                    console.print("[cyan]Đang áp dụng migration cho CSDL local...[/cyan]")
                from fbcli.adapters.database.migration import migrate_local

                migrate_local(app_ctx.paths)
                performed.append("migrate_local")
                if not is_json:
                    console.print("[green]✓ Đã hoàn tất migration CSDL local.[/green]")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"migrate_local: {exc}")
                if not is_json:
                    console.print(f"[red]✗ Lỗi khi migration CSDL local: {exc}[/red]")

        elif action_id == "migrate_server":
            try:
                if not is_json:
                    console.print("[cyan]Đang áp dụng migration cho CSDL server...[/cyan]")
                from fbcli.adapters.database.migration import migrate_server

                if app_ctx.settings.database_url:
                    migrate_server(app_ctx.settings.database_url)
                    performed.append("migrate_server")
                    if not is_json:
                        console.print("[green]✓ Đã hoàn tất migration CSDL server.[/green]")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"migrate_server: {exc}")
                if not is_json:
                    console.print(f"[red]✗ Lỗi khi migration CSDL server: {exc}[/red]")

        elif action_id == "create_minio_bucket":
            try:
                bucket_name = app_ctx.settings.minio_bucket or "fbcli-attachments"
                if not is_json:
                    console.print(f"[cyan]Đang tạo MinIO bucket '{bucket_name}'...[/cyan]")
                from minio import Minio

                clean_endpoint = (
                    app_ctx.settings.minio_endpoint.replace("http://", "").replace("https://", "")
                    if app_ctx.settings.minio_endpoint
                    else ""
                )
                minio_client = Minio(
                    endpoint=clean_endpoint,
                    access_key=app_ctx.settings.minio_access_key or "fbcli",
                    secret_key=app_ctx.settings.minio_secret_key or "fbcli_secret",
                    secure=app_ctx.settings.minio_secure,
                )
                if not minio_client.bucket_exists(bucket_name):
                    minio_client.make_bucket(bucket_name)
                performed.append("create_minio_bucket")
                if not is_json:
                    console.print(f"[green]✓ Đã tạo MinIO bucket '{bucket_name}'.[/green]")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"create_minio_bucket: {exc}")
                if not is_json:
                    console.print(f"[red]✗ Lỗi khi tạo MinIO bucket: {exc}[/red]")

    rechecks = _run_doctor_checks(app_ctx, install_browser=False, is_json=is_json)

    if is_json:
        render_json(
            {
                "status": "ok" if not errors else "partial",
                "fixed": performed,
                "errors": errors,
                "checks": rechecks,
            }
        )
    else:
        if errors:
            console.print("\n[bold yellow]Một số mục chưa sửa chữa thành công:[/bold yellow]")
            for err in errors:
                console.print(f" - {err}")
        else:
            console.print(
                "\n[bold green]Tất cả các mục đã được sửa chữa và chuẩn hóa thành công![/bold green]"
            )

        table = Table(title="Doctor Diagnostics (Sau khi sửa chữa)")
        table.add_column("Check", style="cyan")
        table.add_column("Status", style="bold")
        table.add_column("Detail", style="dim")
        for c in rechecks:
            st = c["status"]
            style = (
                "green" if st == "PASS" else ("yellow" if st in ("WARN", "OPTIONAL") else "red")
            )
            table.add_row(c["name"], f"[{style}]{st}[/{style}]", c["detail"])
        console.print(table)

    if errors:
        raise typer.Exit(1)
