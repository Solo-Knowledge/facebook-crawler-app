"""Tests for test report verification gate (TS-14)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fbcli.application.reporting_gate import check_test_report


def test_check_test_report_valid(tmp_path: Path) -> None:
    report_path = tmp_path / "valid_report.json"
    payload = {
        "format_version": 1,
        "environment": {
            "git_sha": "a3a092415d86d6447814421b2d3e4f6a7b8c9d0e",
            "dirty": False,
            "lock_sha256": "abc123sha256",
            "os": "Linux",
        },
        "results": [
            {
                "tc_id": "TC-UNIT-01",
                "nodeid": "tests/unit/test_config.py::test_config_resolution_precedence",
                "backend": "sqlite",
                "platform": "Linux",
                "status": "PASS",
                "reason": "",
            }
        ],
    }
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    check_test_report(report_path, "contracts")


def test_check_test_report_rejects_dirty(tmp_path: Path) -> None:
    report_path = tmp_path / "dirty_report.json"
    payload = {
        "format_version": 1,
        "environment": {
            "git_sha": "abc123sha256",
            "dirty": True,
            "lock_sha256": "abc123sha256",
            "os": "Linux",
        },
        "results": [
            {
                "tc_id": "TC-UNIT-01",
                "nodeid": "tests/unit/test_config.py::test_config_resolution_precedence",
                "backend": "sqlite",
                "platform": "Linux",
                "status": "PASS",
                "reason": "",
            }
        ],
    }
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="dirty"):
        check_test_report(report_path, "contracts")


def test_check_test_report_rejects_non_pass(tmp_path: Path) -> None:
    report_path = tmp_path / "fail_report.json"
    payload = {
        "format_version": 1,
        "environment": {
            "git_sha": "abc123sha256",
            "dirty": False,
            "lock_sha256": "abc123sha256",
            "os": "Linux",
        },
        "results": [
            {
                "tc_id": "TC-UNIT-01",
                "nodeid": "tests/unit/test_config.py::test_settings_is_immutable",
                "backend": "sqlite",
                "platform": "Linux",
                "status": "FAIL",
                "reason": "assertion error",
            }
        ],
    }
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="non-PASS"):
        check_test_report(report_path, "contracts")


def test_check_test_report_rejects_missing_fields(tmp_path: Path) -> None:
    report_path = tmp_path / "missing_fields.json"
    payload = {
        "format_version": 1,
        "environment": {
            "git_sha": "abc123sha256",
            "dirty": False,
            "lock_sha256": "abc123sha256",
        },
        "results": [
            {
                "tc_id": "TC-UNIT-01",
                "status": "PASS",
            }
        ],
    }
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        check_test_report(report_path, "contracts")


def test_check_test_report_rejects_unregistered_node(tmp_path: Path) -> None:
    report_path = tmp_path / "unregistered.json"
    payload = {
        "format_version": 1,
        "environment": {
            "git_sha": "abc123sha256",
            "dirty": False,
            "lock_sha256": "abc123sha256",
        },
        "results": [
            {
                "tc_id": "TC-UNIT-01",
                "nodeid": "tests/unit/test_nonexistent.py::test_fake",
                "backend": "sqlite",
                "platform": "Linux",
                "status": "PASS",
                "reason": "",
            }
        ],
    }
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="unregistered"):
        check_test_report(report_path, "contracts")
