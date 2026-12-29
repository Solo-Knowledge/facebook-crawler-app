"""Integration tests for the shared scoped fixture services wrapper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support.services import fixture_stack

pytestmark = [pytest.mark.storage, pytest.mark.usefixtures("docker_available")]


def test_fixture_services_lifecycle(tmp_path: Path) -> None:
    with fixture_stack(tmp_path, services=["minio"]) as stack:
        manifest_path = stack.manifest_path
        manifest = json.loads(manifest_path.read_text())
        assert manifest_path.exists()
        assert manifest["run_id"] == stack.run_id
        assert "endpoints" in manifest
        assert "minio" in manifest["endpoints"]
    assert not manifest_path.exists()
