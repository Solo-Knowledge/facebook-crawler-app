from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fbcli.application.pipeline import run_backfill_boundary, run_pipeline_fixture


def test_pipeline_facade_signatures() -> None:
    assert callable(run_pipeline_fixture)
    assert callable(run_backfill_boundary)


def test_run_pipeline_fixture_returns_expected_structure(tmp_path: Path) -> None:
    res = run_pipeline_fixture(tmp_path)
    assert "selected_group" in res
    assert "posts_count" in res
    assert res["exit_code"] == 0


def test_run_backfill_boundary_validates_range(tmp_path: Path) -> None:
    t1 = datetime(2026, 10, 24, 12, 0, 0, tzinfo=UTC)
    t0 = datetime(2026, 10, 24, 8, 0, 0, tzinfo=UTC)
    res = run_backfill_boundary(tmp_path, "grp-1", t0, t1)
    assert res["status"] == "COMPLETE"

    with pytest.raises(ValueError, match="from_time must be earlier than until_time"):
        run_backfill_boundary(tmp_path, "grp-1", t1, t0)
