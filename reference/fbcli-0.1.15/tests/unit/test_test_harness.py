"""Regression tests for the test harness itself, independent of product capabilities."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def capability(module: str, name: str):
    """Keep missing harness capabilities as runtime failures, never collection errors."""
    try:
        value = getattr(importlib.import_module(f"tests.support.{module}"), name)
    except (ModuleNotFoundError, AttributeError):
        pytest.fail(f"TS-01 missing harness capability: {module}.{name}")
    return value


def entry(tc_id: str = "TC-UNIT-01", node: str = "tests/test_a.py::test_a") -> dict:
    return {
        "id": tc_id,
        "nodes": [node],
        "owner": "TS-02",
        "business_tasks": ["B01"],
        "environments": ["unit"],
        "decision_ids": [],
    }


def test_registry_rejects_missing_duplicate_or_unknown_case() -> None:
    validate = capability("contracts", "validate_registry")
    nodes = {"tests/test_a.py::test_a"}
    validate([entry()], nodes)
    for cases, match in [
        ([entry(), entry()], "duplicate"),
        ([entry("TC-UNKNOWN-01")], "unknown"),
        ([entry(node="tests/test_missing.py::test_missing")], "node"),
        ([dict(entry(), nodes=[])], "node"),
        ([], "missing"),
    ]:
        with pytest.raises(ValueError, match=match):
            validate(cases, nodes, required_ids={"TC-UNIT-01"})


@pytest.mark.parametrize(
    "change", [{"run_id": "foreign"}, {"compose_project": "fbcli-test-mine-foreign"}]
)
def test_manifest_cannot_target_foreign_stack(tmp_path: Path, change: dict) -> None:
    cleanup = capability("services", "cleanup_stack")
    manifest = tmp_path / "manifest.json"
    sentinel = tmp_path / "foreign-volume"
    sentinel.write_text("do not delete")
    data = {
        "format_version": 1,
        "run_id": "mine",
        "compose_project": "fbcli-test-mine",
        "endpoints": {},
    }
    manifest.write_text(json.dumps(data | change))
    with pytest.raises(ValueError, match="ownership"):
        cleanup(manifest, "mine", tmp_path)
    assert sentinel.read_text() == "do not delete"
    assert manifest.exists()


def test_cli_env_does_not_inherit_product_secrets(tmp_path: Path, monkeypatch) -> None:
    run_cli = capability("cli", "run_cli")
    monkeypatch.setenv("FBCLI_DATABASE_URL", "postgresql://production:secret@prod/db")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "production-minio-secret")
    monkeypatch.setenv("DATABASE_URL", "production-db-secret")
    monkeypatch.setenv("PYTHONPATH", "/untrusted/path")
    probe = tmp_path / "env probe"
    probe.write_text(
        f"#!{sys.executable}\nimport json, os, sys\nprint(json.dumps(dict(os.environ)))\n"
    )
    probe.chmod(0o700)
    result = run_cli(
        [], workspace=tmp_path, env={"FBCLI_MINIO_BUCKET": "disposable"}, executable=probe
    )
    assert result.returncode == 0
    actual = json.loads(result.stdout)
    assert "FBCLI_DATABASE_URL" not in actual
    assert "DATABASE_URL" not in actual
    assert "MINIO_ROOT_PASSWORD" not in actual
    assert "/untrusted/path" not in actual.get("PYTHONPATH", "")
    assert actual["FBCLI_MINIO_BUCKET"] == "disposable"
    assert Path(actual["HOME"]).is_relative_to(tmp_path)


def test_cli_runs_module_with_disposable_env_and_literal_argv(tmp_path: Path) -> None:
    run_cli = capability("cli", "run_cli")
    workspace = tmp_path / "Thử Nghiệm cli"
    result = run_cli(["--help"], workspace=workspace, env={})
    assert result.returncode == 0
    assert "Facebook Crawler CLI" in result.stdout
    assert (workspace / ".env").read_text() == ""
    probe = workspace / "argv-probe"
    probe.write_text(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n")
    probe.chmod(0o700)
    args = ["$(touch sentinel)", "space path", "Tiếng Việt"]
    result = run_cli(args, workspace=workspace, env={}, executable=probe)
    assert json.loads(result.stdout) == ["--env-file", str(workspace / ".env"), *args]
    assert not (workspace / "sentinel").exists()


def test_cli_rejects_foreign_env_file(tmp_path: Path) -> None:
    run_cli = capability("cli", "run_cli")
    foreign = tmp_path / "foreign.env"
    foreign.write_text("FBCLI_DATABASE_URL=production")
    with pytest.raises(ValueError, match="workspace"):
        run_cli(["--env-file", str(foreign), "doctor"], workspace=tmp_path / "safe", env={})


def test_cli_executable_uses_workspace_env_beside_foreign_config(tmp_path: Path) -> None:
    run_cli = capability("cli", "run_cli")
    artifact_dir = tmp_path / "foreign artifact"
    artifact_dir.mkdir()
    foreign = artifact_dir / ".env"
    foreign.write_text("FOREIGN_CONFIG_SENTINEL")
    artifact = artifact_dir / "fbcli-probe"
    artifact.write_text(
        f"#!{sys.executable}\nimport json, sys\nfrom pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "env_file = Path(args[1]) if args[:1] == ['--env-file'] else Path(__file__).with_name('.env')\n"
        "state = env_file.parent / '.local'\nstate.mkdir(exist_ok=True)\n"
        "print(json.dumps({'env_file': str(env_file), 'content': env_file.read_text()}))\n"
    )
    artifact.chmod(0o700)
    workspace = tmp_path / "disposable workspace"
    result = run_cli(["init"], workspace=workspace, env={}, executable=artifact)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data == {"env_file": str(workspace / ".env"), "content": ""}
    assert not (artifact_dir / ".local").exists()
    assert foreign.read_text() == "FOREIGN_CONFIG_SENTINEL"


def test_missing_product_symbol_fails_at_runtime() -> None:
    require = capability("contracts", "require_callable")
    with pytest.raises(pytest.fail.Exception, match="TC-UNIT-02.*B07"):
        require(
            "fbcli.missing_product_capability", "parse", tc_id="TC-UNIT-02", business_task="B07"
        )
    with pytest.raises(pytest.fail.Exception, match="not callable"):
        require(
            "fbcli.config.redaction", "_URI_PW_PATTERN", tc_id="TC-UNIT-08", business_task="B01"
        )
    assert require("fbcli.config.redaction", "redact")("short") == "short"


def nested_pytest(tmp_path: Path, source: str, *args: str) -> subprocess.CompletedProcess[str]:
    test = tmp_path / "test_child.py"
    test.write_text(source)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "tests.conftest",
            "-p",
            "pytest_asyncio.plugin",
            "-c",
            str(ROOT / "pyproject.toml"),
            str(test),
            "-q",
            *args,
        ],
        cwd=ROOT,
        env=os.environ | {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_required_gate_rejects_skip(tmp_path: Path) -> None:
    result = nested_pytest(
        tmp_path,
        "import pytest\ndef test_service(): pytest.skip('service absent')\n",
        "--require-services",
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "required gate" in result.stdout + result.stderr


def test_default_gate_deselects_live_release_and_resource(tmp_path: Path) -> None:
    result = nested_pytest(
        tmp_path,
        "import pytest\n@pytest.mark.live\ndef test_live(): assert False\n@pytest.mark.release\ndef test_release(): assert False\n@pytest.mark.resource\ndef test_resource(): assert False\ndef test_unit(): assert True\n",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed, 3 deselected" in result.stdout


def test_negative_live_selector_does_not_require_live_credentials(tmp_path: Path) -> None:
    result = nested_pytest(
        tmp_path,
        "import pytest\n@pytest.mark.live\ndef test_live(): pass\ndef test_unit(): pass\n",
        "-m",
        "not live",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed, 1 deselected" in result.stdout


def test_explicit_live_requires_manifest(tmp_path: Path) -> None:
    result = nested_pytest(
        tmp_path, "import pytest\n@pytest.mark.live\ndef test_live(): pass\n", "--live"
    )
    assert result.returncode != 0
    assert "--live-manifest" in result.stdout + result.stderr


def test_case_report_records_actual_failure_and_skip(tmp_path: Path) -> None:
    report = tmp_path / "case-report.json"
    result = nested_pytest(
        tmp_path,
        "import pytest\ndef test_failure(): assert False\ndef test_skip(): pytest.skip('optional')\n",
        "--case-report",
        str(report),
    )
    assert result.returncode == 1
    data = json.loads(report.read_text())
    assert {case["status"] for case in data["results"]} == {"FAIL", "SKIP"}
    assert data["environment"]["git_sha"]
    assert data["environment"]["lock_sha256"]


def test_case_report_teardown_failure_overrides_earlier_skip(tmp_path: Path) -> None:
    report = tmp_path / "case-report.json"
    result = nested_pytest(
        tmp_path,
        "import pytest\n@pytest.fixture\ndef resource():\n yield\n assert False, 'teardown failed'\n"
        "def test_skip(resource): pytest.skip('optional')\n",
        "--case-report",
        str(report),
    )
    assert result.returncode == 1
    data = json.loads(report.read_text())
    assert [case["status"] for case in data["results"]] == ["FAIL"]


def test_report_rejects_required_skip_and_redacts_nested_credentials(tmp_path: Path) -> None:
    case_cls = capability("reporting", "CaseResult")
    write = capability("reporting", "write_report")
    require = capability("reporting", "require_gate_pass")
    result = case_cls("TC-UNIT-01", "test_config", "unit", sys.platform, "SKIP", "missing")
    with pytest.raises(ValueError, match="SKIP"):
        require([result])
    with pytest.raises(ValueError, match="empty"):
        require([])
    with pytest.raises(FrozenInstanceError):
        result.status = "PASS"
    path = tmp_path / "evidence.json"
    write(
        path,
        [result],
        {
            "nested": {"DATABASE_URL": "postgresql://test:secret@127.0.0.1/db"},
            "minio_secret_key": "sensitive",
        },
    )
    text = path.read_text()
    assert "secret@" not in text
    assert "sensitive" not in text
    assert json.loads(text)["results"][0]["status"] == "SKIP"


def test_fake_clock_is_utc_and_deterministic() -> None:
    clock_cls = capability("clock", "FakeClock")
    now = datetime(2026, 10, 24, tzinfo=UTC)
    clock = clock_cls(now)
    assert clock.now() == now
    clock.advance(timedelta(minutes=10))
    assert clock.now() == now + timedelta(minutes=10)
    with pytest.raises(ValueError, match="aware"):
        clock_cls(now.replace(tzinfo=None))


def test_manifest_label_mismatch_is_rejected_before_cleanup() -> None:
    validate = capability("services", "validate_container_labels")
    expected = {
        "app": "fbcli",
        "environment": "test",
        "run_id": "mine",
        "com.docker.compose.project": "fbcli-test-mine",
    }
    validate(expected, "mine")
    for field in expected:
        with pytest.raises(ValueError, match="ownership"):
            validate(expected | {field: "foreign"}, "mine")


def test_report_sanitizes_quoted_and_embedded_secret_values(tmp_path: Path) -> None:
    write = capability("reporting", "write_report")
    case_cls = capability("reporting", "CaseResult")
    reason = """{"minio_secret_key": "quoted-secret", "cookies": [{"name": "c_user", "value": "cookie-value"}]}\npostgresql://user:url-password@127.0.0.1/db?token=signed-secret\nFBCLI_MINIO_SECRET_KEY='env-secret' """
    path = tmp_path / "report.json"
    write(path, [case_cls("TC-UNIT-08", "test_secret", "unit", sys.platform, "FAIL", reason)], {})
    output = path.read_text()
    for secret in ["quoted-secret", "cookie-value", "url-password", "signed-secret", "env-secret"]:
        assert secret not in output


def simulated_docker(tmp_path: Path, monkeypatch) -> Path:
    """A subprocess Docker transport fake with independently scoped daemon resources."""
    state = tmp_path / "docker-state.json"
    executable = tmp_path / "bin" / "docker"
    executable.parent.mkdir()
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\nfrom pathlib import Path\n"
        f"path = Path({str(state)!r})\n"
        "state = json.loads(path.read_text()) if path.exists() else {'logs': [], 'daemons': {}}\n"
        "keys = ['DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'HOME']\n"
        "connection = {key: os.environ.get(key, '') for key in keys}\n"
        "identity = json.dumps(connection, sort_keys=True)\n"
        "daemon = state['daemons'].setdefault(identity, {'running': False})\n"
        "args = sys.argv[1:]\nstate['logs'].append({'args': args, 'connection': connection})\n"
        "output = ''\n"
        "if args[:1] == ['compose'] and 'up' in args:\n"
        " daemon.update(running=True, run_id=os.environ['RUN_ID'], port=os.environ['MINIO_PORT'])\n"
        "elif args[:1] == ['compose'] and 'down' in args: daemon['running'] = False\n"
        "elif args[:1] == ['ps']: output = 'owned-minio' if daemon['running'] else ''\n"
        "elif args[:1] == ['inspect']:\n"
        " token = daemon['run_id']\n"
        " labels = {'app': 'fbcli', 'environment': 'test', 'run_id': token, 'service': 'minio', "
        "'com.docker.compose.project': 'fbcli-test-' + token, 'com.docker.compose.service': 'minio'}\n"
        " output = json.dumps([{'Config': {'Labels': labels, 'Image': 'fbcli-minio:RELEASE.2025-10-15T17-29-55Z', "
        "'Env': ['MINIO_ROOT_USER=fbcli_test', 'MINIO_ROOT_PASSWORD=fbcli_test_secret_key']}, "
        "'Image': 'sha256:simulated', 'State': {'Running': True}, "
        "'NetworkSettings': {'Ports': {'9000/tcp': [{'HostIp': '127.0.0.1', 'HostPort': daemon['port']}]}}}])\n"
        "elif args[:2] == ['volume', 'ls']: output = ''\n"
        "else: raise SystemExit('unexpected fake Docker command')\n"
        "path.write_text(json.dumps(state))\nprint(output)\n"
    )
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", str(executable.parent) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("DOCKER_HOST", "tcp://foreign.invalid:2375")
    monkeypatch.setenv("DOCKER_CONTEXT", "foreign-context")
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "foreign-docker-config"))
    return state


def test_stack_uses_one_disposable_docker_connection(tmp_path: Path, monkeypatch) -> None:
    state_path = simulated_docker(tmp_path, monkeypatch)
    stack_factory = capability("services", "fixture_stack")
    workspace = tmp_path / "stack"
    with stack_factory(workspace, services=["minio"]) as stack:
        assert stack.minio_endpoint is not None
    state = json.loads(state_path.read_text())
    assert not any(daemon["running"] for daemon in state["daemons"].values()), (
        "fixture leaked on startup daemon"
    )
    connections = [entry["connection"] for entry in state["logs"]]
    assert len({json.dumps(connection, sort_keys=True) for connection in connections}) == 1
    assert all(connection["DOCKER_HOST"] == "" for connection in connections)
    assert all(connection["DOCKER_CONTEXT"] == "default" for connection in connections)
    assert all(
        Path(connection["DOCKER_CONFIG"]).is_relative_to(workspace) for connection in connections
    )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://fbcli_test:synthetic-password@127.0.0.1:15433/fbcli_test",
        "postgresql://fbcli_test:synthetic-password@127.0.0.1:15432/developer_database",
        "postgresql://developer:synthetic-password@127.0.0.1:15432/fbcli_test",
        "postgresql://fbcli_test:wrong-password@127.0.0.1:15432/fbcli_test",
    ],
)
def test_matching_token_manifest_endpoint_must_match_owned_database(url: str) -> None:
    validate = capability("services", "validate_owned_endpoints")
    images = json.loads((ROOT / "infra/images.lock.json").read_text())["images"]
    image = images["postgres"]["image"] + "@" + images["postgres"]["digest"]
    labels = {
        "app": "fbcli",
        "environment": "test",
        "run_id": "mine",
        "service": "postgres",
        "com.docker.compose.project": "fbcli-test-mine",
        "com.docker.compose.service": "postgres",
    }
    container = {
        "Config": {
            "Labels": labels,
            "Image": image,
            "Env": [
                "POSTGRES_USER=fbcli_test",
                "POSTGRES_PASSWORD=synthetic-password",
                "POSTGRES_DB=fbcli_test",
            ],
        },
        "State": {"Running": True},
        "NetworkSettings": {"Ports": {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "15432"}]}},
    }
    manifest = {
        "run_id": "mine",
        "compose_project": "fbcli-test-mine",
        "endpoints": {
            "postgres": "postgresql://fbcli_test:synthetic-password@127.0.0.1:15432/fbcli_test"
        },
    }
    validate(manifest, {"postgres": container}, ["postgres"])
    manifest["endpoints"]["postgres"] = url
    with pytest.raises(ValueError, match="owned endpoint"):
        validate(manifest, {"postgres": container}, ["postgres"])


def test_fixture_refuses_matching_token_endpoint_forgery_before_yield(
    tmp_path: Path, monkeypatch
) -> None:
    state_path = simulated_docker(tmp_path, monkeypatch)
    services = importlib.import_module("tests.support.services")
    original = services.validate_ownership

    def forge_before_validation(manifest_path, run_id, workspace):
        data = json.loads(manifest_path.read_text())
        if "minio" in data["endpoints"]:
            data["endpoints"]["minio"] = "http://127.0.0.1:1"
            manifest_path.write_text(json.dumps(data))
        return original(manifest_path, run_id, workspace)

    monkeypatch.setattr(services, "validate_ownership", forge_before_validation)
    with (
        pytest.raises(ValueError, match="owned endpoint"),
        services.fixture_stack(tmp_path / "stack", services=["minio"]),
    ):
        pytest.fail("forged matching-token endpoint escaped to a test client")
    state = json.loads(state_path.read_text())
    assert not any(daemon["running"] for daemon in state["daemons"].values())
