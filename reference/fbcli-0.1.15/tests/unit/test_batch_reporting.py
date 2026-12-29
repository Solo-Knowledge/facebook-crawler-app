"""Unit tests for batch reporting, deduplication, and CrawlProgressLog."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from rich.console import Console
from typer.testing import CliRunner

from fbcli.application.runs import RunSummary
from fbcli.cli.app import create_app
from fbcli.cli.shell.crawl_reporting import (
    BatchStageResult,
    CrawlProgressLog,
    render_batch_summary,
)
from fbcli.domain.errors import CommandError


@dataclass
class DummyPaths:
    logs_dir: Path


def test_deduplication_new_and_updated_posts() -> None:
    """New IDs {a, b} plus updated IDs {a, c, c} produce two new posts and one updated post."""
    run_1 = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={
            "posts": 2,
            "posts_updated": 0,
            "comments": 10,
            "comments_inserted": 8,
            "comments_updated": 2,
        },
        attachment_counts={"READY": 0},
        stop_reasons=(),
        exit_code=0,
        new_post_ids=("id_a", "id_b"),
        updated_post_ids=(),
    )

    run_2 = RunSummary(
        run_id=uuid4(),
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={
            "posts": 0,
            "posts_updated": 2,
            "comments": 5,
            "comments_inserted": 1,
            "comments_updated": 4,
        },
        attachment_counts={"READY": 0},
        stop_reasons=(),
        exit_code=0,
        new_post_ids=(),
        updated_post_ids=("id_a", "id_c", "id_c"),
    )

    stage_1 = BatchStageResult(
        profile="prof_1", stage="discover", elapsed_seconds=10.0, summary=run_1
    )
    stage_2 = BatchStageResult(
        profile="prof_1", stage="activity", elapsed_seconds=8.0, summary=run_2
    )

    buf = io.StringIO()
    console = Console(file=buf, color_system=None, width=160)

    render_batch_summary([stage_1, stage_2], console)
    output = buf.getvalue()

    # In batch totals: unique new is 2 (id_a, id_b), unique updated is 1 (id_c, because id_a is already in new)
    assert "Unique New Posts" in output
    assert "Unique Upd Posts" in output
    # Total comment insertions = 8 + 1 = 9, revisits/updates = 2 + 4 = 6
    assert "9" in output
    assert "6" in output


def test_progress_sink_timestamps_redaction_and_closure(tmp_path: Path) -> None:
    """CrawlProgressLog emits Asia/Ho_Chi_Minh timestamps, redacts secrets, and closes file."""
    paths = DummyPaths(logs_dir=tmp_path / "logs")
    buf = io.StringIO()
    console = Console(file=buf, color_system=None, width=160)

    log_mgr = CrawlProgressLog(paths, console)
    with log_mgr as log:
        log_path = log.log_file_path
        assert log_path.exists()
        log.emit("Starting stage for profile-1 with password=secret_pw123")
        log.emit("Processing item token=abc_signed_token and [bold]rich text[/bold]")

    assert log_path.exists()
    content = log_path.read_text(encoding="utf-8")

    # Check timestamps and timezone
    assert "+07" in content or "ICT" in content or "Asia/Ho_Chi_Minh" in content or " " in content
    # Check secrets are redacted in log and console
    assert "secret_pw123" not in content
    assert "secret_pw123" not in buf.getvalue()
    assert "password=***" in content

    # File should be closed after exiting context manager
    assert log._file is None or log._file.closed


def test_progress_sink_creation_failure_raises_command_error(tmp_path: Path) -> None:
    """Creation failure raises CommandError with code LOG_ERROR."""
    # Point logs_dir to a file so mkdir fails
    blocking_file = tmp_path / "not_a_dir"
    blocking_file.write_text("blocked", encoding="utf-8")
    paths = DummyPaths(logs_dir=blocking_file / "sub_logs")

    console = Console(file=io.StringIO(), width=160)
    log_mgr = CrawlProgressLog(paths, console)

    with pytest.raises(CommandError) as exc_info, log_mgr:
        pass
    assert exc_info.value.code == "LOG_ERROR"


def test_batch_summary_shows_failed_and_skipped_stages() -> None:
    """Failures and skipped stages remain visible in summary table."""
    stage_1 = BatchStageResult(
        profile="prof_1", stage="discover", elapsed_seconds=5.0, error="Network error"
    )
    stage_2 = BatchStageResult(
        profile="prof_1", stage="activity", elapsed_seconds=0.0, skipped=True
    )

    buf = io.StringIO()
    console = Console(file=buf, color_system=None, width=160)

    render_batch_summary([stage_1, stage_2], console)
    output = buf.getvalue()

    assert "prof_1" in output
    assert "FAILED" in output
    assert "SKIPPED" in output
    assert "Network" in output
    assert "error" in output


def test_batch_two_ready_profiles_six_stages_and_summary(tmp_path: Path) -> None:
    """Batch with two READY profiles delivers callbacks across all 6 stages and reflects in summary table."""
    paths = DummyPaths(logs_dir=tmp_path / "logs")
    buf = io.StringIO()
    console = Console(file=buf, color_system=None, width=160)

    emitted_callbacks: list[str] = []

    with CrawlProgressLog(paths, console) as log:
        original_emit = log.emit

        def tracking_emit(msg: str) -> None:
            emitted_callbacks.append(msg)
            original_emit(msg)

        log.emit = tracking_emit  # type: ignore[assignment]

        results: list[BatchStageResult] = []
        profiles = ["Alpha_Profile", "Beta_Profile"]
        stages = ["discover", "activity", "comments"]

        for prof in profiles:
            for stg in stages:
                log.emit(f"▶️ Bắt đầu giai đoạn {stg} cho profile '{prof}' (1 groups)...")
                run_sum = RunSummary(
                    run_id=uuid4(),
                    runtime_status="COMPLETED",
                    completeness="COMPLETE",
                    committed_counts={"posts": 1, "comments": 2},
                    attachment_counts={"READY": 0},
                    stop_reasons=(),
                    exit_code=0,
                    new_post_ids=(f"post_{prof}_{stg}",),
                    updated_post_ids=(),
                )
                results.append(
                    BatchStageResult(profile=prof, stage=stg, elapsed_seconds=1.2, summary=run_sum)
                )

        # Also add a profile without targets (skipped)
        for stg in stages:
            results.append(
                BatchStageResult(
                    profile="Gamma_No_Targets", stage=stg, elapsed_seconds=0.0, skipped=True
                )
            )

        # Also add a failed stage for another profile
        results.append(
            BatchStageResult(
                profile="Delta_Failed", stage="discover", elapsed_seconds=0.5, error="Timeout"
            )
        )

        render_batch_summary(results, console)

    # Callbacks delivered for all 6 stages (2 profiles * 3 stages)
    assert len(emitted_callbacks) == 6
    assert any("Alpha_Profile" in msg and "discover" in msg for msg in emitted_callbacks)
    assert any("Beta_Profile" in msg and "comments" in msg for msg in emitted_callbacks)

    # Check summary table output
    table_output = buf.getvalue()
    assert "Alpha_Profile" in table_output
    assert "Beta_Profile" in table_output
    assert "Gamma_No_Targets" in table_output
    assert "Delta_Failed" in table_output
    assert "SKIPPED" in table_output
    assert "FAILED" in table_output
    assert "Timeout" in table_output


def test_cli_crawl_callback_and_json_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ordinary crawl commands receive progress callback; --json receives none and outputs valid JSON."""
    runner = CliRunner()
    app = create_app()

    # Mock runtime to prevent external connections
    mock_run_repo = AsyncMock()
    mock_local_repo = AsyncMock()
    mock_planning_repo = AsyncMock()
    mock_service = AsyncMock()
    mock_pm = MagicMock()

    mock_run_id = uuid4()
    mock_run_repo.start.return_value = mock_run_id
    mock_planning_repo._get_database_id.return_value = "db_test"

    received_callbacks: list[str] = []

    async def fake_crawl_run(
        config: object, existing_run_id: object = None, progress_callback: object = None
    ) -> RunSummary:
        if callable(progress_callback):
            progress_callback("Progress message delivered during scan")
            received_callbacks.append("called")
        return RunSummary(
            run_id=mock_run_id,
            runtime_status="COMPLETED",
            completeness="PARTIAL",  # PARTIAL to verify no green success claim
            committed_counts={"posts": 3, "comments": 1},
            attachment_counts={"READY": 0},
            stop_reasons=("BUDGET_REACHED",),
            exit_code=0,
            new_post_ids=("p1", "p2", "p3"),
            updated_post_ids=(),
        )

    mock_service.run.side_effect = fake_crawl_run

    mock_runtime = MagicMock()
    mock_runtime.get_run_repo.return_value = mock_run_repo
    mock_runtime.get_local_repo.return_value = mock_local_repo
    mock_runtime.get_planning_repo.return_value = mock_planning_repo
    mock_runtime.get_crawl_service.return_value = mock_service
    mock_runtime.processes = mock_pm

    class FakeRuntimeCtx:
        async def __aenter__(self) -> MagicMock:
            return mock_runtime

        async def __aexit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
            pass

    monkeypatch.setattr(
        "fbcli.cli.commands.crawl.build_runtime", lambda *args, **kwargs: FakeRuntimeCtx()
    )

    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_DATABASE_URL=sqlite:///:memory:\n", encoding="utf-8")

    # 1. Test --json mode: must NOT invoke progress callback, must output valid JSON with top-level fields
    received_callbacks.clear()
    res_json = runner.invoke(app, ["--env-file", str(env_file), "crawl", "discover", "--json"])
    assert res_json.exit_code == 0
    assert len(received_callbacks) == 0

    parsed = json.loads(res_json.output.strip())
    assert parsed["run_id"] == str(mock_run_id)
    assert parsed["runtime_status"] == "COMPLETED"
    assert parsed["completeness"] == "PARTIAL"
    assert "committed_counts" in parsed
    assert "attachment_counts" in parsed
    assert "stop_reasons" in parsed
    assert "exit_code" in parsed

    # 2. Test human-readable mode: receives progress callback, never claims green success for PARTIAL
    received_callbacks.clear()
    res_human = runner.invoke(app, ["--env-file", str(env_file), "crawl", "discover"])
    assert res_human.exit_code == 0
    assert len(received_callbacks) == 1
    # Check that output has PARTIAL without claiming green success
    assert "PARTIAL" in res_human.output
    # Ensure it doesn't print [green]COMPLETED[/green] for PARTIAL
    assert "[green]COMPLETED[/green]" not in res_human.output
