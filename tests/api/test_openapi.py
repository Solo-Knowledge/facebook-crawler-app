"""The exported API description: made without services and kept in step with the routes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "export_openapi.py"


def test_export_needs_no_data_folder(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    subprocess.run([sys.executable, str(SCRIPT), str(target)], check=True, capture_output=True)
    paths = json.loads(target.read_text(encoding="utf-8"))["paths"]
    assert "/api/groups" in paths
    assert "/api/operations/{operation_id}/cancel" in paths
    assert "/open" not in paths


def test_committed_description_is_current() -> None:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import export_openapi
    finally:
        sys.path.remove(str(SCRIPT.parent))
    committed = (ROOT / "web" / "openapi.json").read_text(encoding="utf-8")
    assert committed == export_openapi.render(), "chạy: uv run python scripts/export_openapi.py"
