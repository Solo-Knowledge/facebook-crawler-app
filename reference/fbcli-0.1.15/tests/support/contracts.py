"""Resolve capabilities at runtime and validate incremental contract coverage."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, cast

import pytest

CASE_COUNTS = {
    "UNIT": 8,
    "CLI": 9,
    "PARSE": 8,
    "BROWSER": 7,
    "DB": 8,
    "MIG": 6,
    "STORE": 7,
    "FAULT": 6,
    "CONCUR": 6,
    "E2E": 3,
    "LIVE": 5,
    "REL": 5,
}
KNOWN_CASES = frozenset(
    f"TC-{family}-{number:02d}"
    for family, count in CASE_COUNTS.items()
    for number in range(1, count + 1)
)


def require_callable(
    module: str, name: str, *, tc_id: str = "UNASSIGNED", business_task: str = "UNASSIGNED"
) -> Callable[..., object]:
    """Fail with ownership evidence only for missing module/symbol/non-callable."""
    context = f"{tc_id} ({business_task}) {module}.{name}"
    try:
        imported = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name and (module == exc.name or module.startswith(exc.name + ".")):
            pytest.fail(f"{context}: missing product module", pytrace=False)
        raise  # An internal dependency/import bug is not a missing product capability.
    try:
        value = getattr(imported, name)
    except AttributeError:
        pytest.fail(f"{context}: missing product symbol", pytrace=False)
    if not callable(value):
        pytest.fail(f"{context}: product symbol is not callable", pytrace=False)
    return cast(Callable[..., object], value)


def validate_registry(
    cases: Sequence[Mapping[str, Any]],
    collected_nodes: Collection[str],
    *,
    required_ids: Collection[str] = (),
) -> None:
    """Validate mapped nodes now; require all 78 IDs only at the R-all gate."""
    seen: set[str] = set()
    for case in cases:
        tc_id = case.get("id")
        if tc_id not in KNOWN_CASES:
            raise ValueError(f"unknown contract ID: {tc_id}")
        if tc_id in seen:
            raise ValueError(f"duplicate contract ID: {tc_id}")
        seen.add(tc_id)
        nodes = case.get("nodes")
        if not isinstance(nodes, list) or not nodes or len(nodes) != len(set(nodes)):
            raise ValueError(f"{tc_id}: nodes must be nonempty and unique")
        for node in nodes:
            if not any(
                actual == node or actual.startswith(node + "[") for actual in collected_nodes
            ):
                raise ValueError(f"{tc_id}: unknown pytest node: {node}")
        if case.get("owner") not in {f"TS-{n:02d}" for n in range(1, 15)}:
            raise ValueError(f"{tc_id}: invalid TS owner")
        owners = case.get("business_tasks")
        if (
            not isinstance(owners, list)
            or not owners
            or any(owner not in {f"B{n:02d}" for n in range(1, 18)} for owner in owners)
        ):
            raise ValueError(f"{tc_id}: invalid business owner")
        if not case.get("environments") or not isinstance(case["environments"], list):
            raise ValueError(f"{tc_id}: missing environments")
        if not isinstance(case.get("decision_ids"), list) or any(
            decision not in {f"D{n:02d}" for n in range(1, 8)} for decision in case["decision_ids"]
        ):
            raise ValueError(f"{tc_id}: invalid decision IDs")
    missing = set(required_ids) - seen
    if missing:
        raise ValueError(f"missing required contracts: {', '.join(sorted(missing))}")
