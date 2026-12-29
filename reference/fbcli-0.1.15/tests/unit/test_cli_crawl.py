"""Unit tests for crawl CLI command options and validation."""

from __future__ import annotations

import re

from typer.testing import CliRunner

from fbcli.cli.app import app

runner = CliRunner()


def _clean(text: str) -> str:
    """Strip ANSI escape sequences from console output."""
    return re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", text)


def test_crawl_discover_headed_option() -> None:
    result = runner.invoke(app, ["crawl", "discover", "--help"])
    assert result.exit_code == 0
    assert "--headed" in _clean(result.output)


def test_crawl_activity_headed_option() -> None:
    result = runner.invoke(app, ["crawl", "activity", "--help"])
    assert result.exit_code == 0
    assert "--headed" in _clean(result.output)


def test_crawl_comments_headed_option() -> None:
    result = runner.invoke(app, ["crawl", "comments", "--help"])
    assert result.exit_code == 0
    assert "--headed" in _clean(result.output)


def test_crawl_backfill_headed_option() -> None:
    result = runner.invoke(app, ["crawl", "backfill", "--help"])
    assert result.exit_code == 0
    assert "--headed" in _clean(result.output)


def test_crawl_run_headed_option() -> None:
    result = runner.invoke(app, ["crawl", "run", "--help"])
    assert result.exit_code == 0
    assert "--headed" in _clean(result.output)


def test_crawl_headed_with_json_mode() -> None:
    import json

    result = runner.invoke(app, ["crawl", "discover", "--group", "123", "--headed", "--json"])
    assert result.exit_code in (0, 3)
    data = json.loads(result.output)
    if result.exit_code == 0:
        assert "run_id" in data
        assert "runtime_status" in data
    else:
        assert data.get("error") == "CONFIG_ERROR"
