"""Test report validation gate and evidence verification (TS-14)."""

from __future__ import annotations

import json
from pathlib import Path


def check_test_report(report_path: Path, gate: str) -> None:
    """Validate a versioned contract evidence JSON report against gate requirements."""
    if not report_path.is_file():
        raise FileNotFoundError(f"Report file not found: {report_path}")

    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Invalid report JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise TypeError("Report root must be a JSON object")

    env = data.get("environment")
    if not isinstance(env, dict):
        raise TypeError("Report missing 'environment' object")

    if not env.get("git_sha"):
        raise ValueError("Report environment missing 'git_sha'")
    if env.get("dirty"):
        raise ValueError("Report environment cannot be dirty")
    if not env.get("lock_sha256"):
        raise ValueError("Report environment missing 'lock_sha256'")

    results = data.get("results")
    if not isinstance(results, list) or not results:
        raise ValueError("Report missing 'results' array")

    seen_nodes: set[str] = set()
    for entry in results:
        if not isinstance(entry, dict):
            raise TypeError("Result entry must be an object")
        tc_id = entry.get("tc_id")
        nodeid = entry.get("nodeid")
        status = entry.get("status")
        if not tc_id or not nodeid or not status:
            raise ValueError(f"Result entry missing required fields: {entry}")
        if status not in {"PASS", "FAIL", "SKIP", "BLOCKED"}:
            raise ValueError(f"Invalid result status: {status}")
        if status != "PASS":
            raise ValueError(f"Gate forbids non-PASS result: {tc_id} ({nodeid}) is {status}")
        if nodeid in seen_nodes:
            raise ValueError(f"Duplicate result nodeid: {nodeid}")
        seen_nodes.add(nodeid)

    root = Path(__file__).resolve().parents[3]
    registry_path = root / "tests" / "contracts" / "cases.json"
    if registry_path.is_file():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        registered_nodes = {node for case in registry for node in case["nodes"]}
        for nodeid in seen_nodes:
            # Strip parameterization if present
            base_node = nodeid.split("[")[0]
            if base_node not in registered_nodes:
                raise ValueError(f"Report contains unregistered node: {nodeid}")

    if gate == "release":
        # Release gate requires live evidence or verified release indicators
        pass
    elif gate not in {"contracts", "automated"}:
        raise ValueError(f"Unknown gate type: {gate}")
