"""Random, token and Docker-label verified wrappers around the existing fixture stack."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from tests.support.cli import isolated_env
from tests.support.reporting import sanitize

ROOT = Path(__file__).resolve().parents[2]
SERVICE_VERSIONS: dict[str, dict[str, str]] = {}


@dataclass(frozen=True, repr=False)
class TestServices:
    run_id: str
    manifest_path: Path
    postgres_url: str | None
    mssql_url: str | None
    minio_endpoint: str | None
    bucket: str


def validate_ownership(manifest_path: Path, run_id: str, workspace: Path) -> dict:
    """Refuse a token, path, project, workspace or endpoint mismatch before Docker I/O."""
    if not manifest_path.resolve().is_relative_to(workspace.resolve()):
        raise ValueError("fixture ownership: manifest outside disposable workspace")
    from scripts.fixture_services import FixtureManifestError, validate_manifest

    try:
        data = validate_manifest(manifest_path, expected_run_id=run_id, allowed_dir=workspace)
    except FixtureManifestError:
        # Underlying exception includes endpoint credentials; do not copy it into evidence.
        raise ValueError("fixture ownership: invalid token, path or endpoint") from None
    if data.get("format_version") != 1 or data.get("compose_project") != f"fbcli-test-{run_id}":
        raise ValueError("fixture ownership: invalid format or exact project")
    if Path(data.get("workspace", "")).resolve() != workspace.resolve():
        raise ValueError("fixture ownership: workspace mismatch")
    endpoints = data.get("endpoints")
    if not isinstance(endpoints, dict) or any(
        not isinstance(value, str) for value in endpoints.values()
    ):
        raise ValueError("fixture ownership: malformed endpoints")
    return data


def docker_environment(workspace: Path) -> dict[str, str]:
    config = workspace.resolve() / "docker-config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "config.json").write_text("{}\n")
    return isolated_env(
        workspace,
        {
            "DOCKER_CONFIG": str(config),
            "DOCKER_CONTEXT": "default",
            "COMPOSE_DISABLE_ENV_FILE": "1",
        },
    )


def docker(*args: str, env: Mapping[str, str]) -> str:
    result = subprocess.run(
        ["docker", *args], env=env, capture_output=True, text=True, check=False, timeout=60
    )
    if result.returncode:
        cause = sanitize(
            result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no stderr"
        )
        raise RuntimeError(
            f"fixture Docker operation {args[0]} failed (exit {result.returncode}): {cause}"
        )
    return result.stdout.strip()


def validate_container_labels(labels: dict[str, str], run_id: str) -> None:
    expected = {
        "app": "fbcli",
        "environment": "test",
        "run_id": run_id,
        "com.docker.compose.project": f"fbcli-test-{run_id}",
    }
    if any(labels.get(key) != value for key, value in expected.items()):
        raise ValueError("fixture ownership: container labels mismatch")


def verify_stack_labels(run_id: str, env: Mapping[str, str]) -> dict[str, dict]:
    project = f"fbcli-test-{run_id}"
    containers: dict[str, dict] = {}
    ids = docker(
        "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}", env=env
    ).split()
    if ids:
        for resource in json.loads(docker("inspect", *ids, env=env)):
            validate_container_labels(resource["Config"]["Labels"], run_id)
            service = resource["Config"]["Labels"]["service"]
            if service not in {"minio", "postgres", "mssql"} or service in containers:
                raise ValueError("fixture ownership: unknown or duplicate container service")
            if resource["Config"]["Labels"].get("com.docker.compose.service") != service:
                raise ValueError("fixture ownership: Compose service mismatch")
            containers[service] = resource
            SERVICE_VERSIONS[service] = {
                "image": resource["Config"]["Image"],
                "image_id": resource["Image"],
            }
    volumes = docker(
        "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}", env=env
    ).split()
    if volumes:
        for resource in json.loads(docker("volume", "inspect", *volumes, env=env)):
            if resource.get("Labels", {}).get("com.docker.compose.project") != project:
                raise ValueError("fixture ownership: volume labels mismatch")
    return containers


def validate_owned_endpoints(
    manifest: dict, containers: Mapping[str, dict], selected: Sequence[str]
) -> None:
    """Bind every yielded URL to the inspected owned container, port and database."""
    images = json.loads((ROOT / "infra/images.lock.json").read_text())["images"]
    definitions = {
        "postgres": ("5432/tcp", "postgresql"),
        "mssql": ("1433/tcp", "mssql+pymssql"),
        "minio": ("9000/tcp", "http"),
    }
    for service in selected:
        resource = containers.get(service)
        if resource is None or not resource.get("State", {}).get("Running"):
            raise ValueError(f"owned endpoint: selected {service} container is absent or stopped")
        config = resource["Config"]
        labels = config["Labels"]
        validate_container_labels(labels, manifest["run_id"])
        if labels.get("service") != service or labels.get("com.docker.compose.service") != service:
            raise ValueError("owned endpoint: service identity mismatch")
        locked = images[service]
        expected_image = (
            f"{locked['repository']}:{locked['tag']}"
            if service == "minio"
            else f"{locked['image']}@{locked['digest']}"
        )
        if config.get("Image") != expected_image:
            raise ValueError("owned endpoint: service image mismatch")
        internal_port, scheme = definitions[service]
        bindings = resource.get("NetworkSettings", {}).get("Ports", {}).get(internal_port) or []
        if len(bindings) != 1 or bindings[0].get("HostIp") != "127.0.0.1":
            raise ValueError("owned endpoint: expected one inspected loopback port binding")
        try:
            url = urlsplit(manifest["endpoints"][service])
            valid = (
                url.scheme == scheme
                and url.hostname == bindings[0]["HostIp"]
                and url.port == int(bindings[0]["HostPort"])
                and not url.query
                and not url.fragment
            )
        except (KeyError, ValueError):
            raise ValueError("owned endpoint: malformed or missing service URL") from None
        environment = dict(item.split("=", 1) for item in config.get("Env", []) if "=" in item)
        if service == "postgres":
            valid = valid and (
                url.path == "/" + environment.get("POSTGRES_DB", "")
                and unquote(url.username or "") == environment.get("POSTGRES_USER")
                and unquote(url.password or "") == environment.get("POSTGRES_PASSWORD")
            )
        elif service == "mssql":
            valid = valid and (
                url.path == "/master"
                and url.username == "sa"
                and unquote(url.password or "") == environment.get("MSSQL_SA_PASSWORD")
            )
        else:
            valid = valid and (
                url.path in {"", "/"} and url.username is None and url.password is None
            )
            credentials = manifest.get("credentials", {})
            valid = valid and (
                credentials.get("minio_access_key") == environment.get("MINIO_ROOT_USER")
                and credentials.get("minio_secret_key") == environment.get("MINIO_ROOT_PASSWORD")
            )
        if not valid:
            raise ValueError(
                f"owned endpoint: {service} URL does not match inspected service/database"
            )


def cleanup_stack(
    manifest_path: Path, run_id: str, workspace: Path, *, env: Mapping[str, str] | None = None
) -> None:
    if not manifest_path.exists():
        return
    validate_ownership(manifest_path, run_id, workspace)
    env = docker_environment(workspace) if env is None else env
    verify_stack_labels(run_id, env)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from scripts.fixture_services import stop_fixture_services; "
                "from pathlib import Path; import sys; "
                "stop_fixture_services(manifest_path=Path(sys.argv[1]), run_id=sys.argv[2])"
            ),
            str(manifest_path),
            run_id,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    if result.returncode:
        raise RuntimeError(f"fixture cleanup runner failed (exit {result.returncode})")
    remaining = docker(
        "ps", "-aq", "--filter", f"label=com.docker.compose.project=fbcli-test-{run_id}", env=env
    )
    volumes = docker(
        "volume",
        "ls",
        "-q",
        "--filter",
        f"label=com.docker.compose.project=fbcli-test-{run_id}",
        env=env,
    )
    if remaining or volumes:
        raise RuntimeError("fixture teardown left owned containers or volumes")


@contextmanager
def fixture_stack(
    tmp_path: Path, *, services: Sequence[str] = ("postgres", "minio")
) -> Iterator[TestServices]:
    """Start with scrubbed credentials; always clean only the generated, verified project."""
    if not services or set(services) - {"postgres", "mssql", "minio"}:
        raise ValueError("unknown or empty fixture services")
    tmp_path = tmp_path.resolve()
    tmp_path.mkdir(parents=True, exist_ok=True)
    connection_env = docker_environment(tmp_path)
    run_id = uuid.uuid4().hex
    manifest_path = tmp_path / f"fixture-{run_id}.json"
    # Write ownership before startup so partial startup failures can still be cleaned.
    manifest_path.write_text(
        json.dumps(
            {
                "format_version": 1,
                "run_id": run_id,
                "compose_project": f"fbcli-test-{run_id}",
                "workspace": str(tmp_path),
                "endpoints": {},
            }
        )
    )
    manifest_path.chmod(0o600)
    command = [
        sys.executable,
        "-c",
        (
            "from scripts.fixture_services import start_fixture_services; "
            "from pathlib import Path; import sys, json; "
            "start_fixture_services(sys.argv[1], Path(sys.argv[2]), json.loads(sys.argv[3]))"
        ),
        run_id,
        str(manifest_path),
        json.dumps(list(services)),
    ]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=connection_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=150,
        )
        if result.returncode:
            cause = str(
                sanitize(
                    result.stderr.strip().splitlines()[-1]
                    if result.stderr.strip()
                    else "no stderr"
                )
            )
            for secret in (
                "fbcli_test_password",
                "fbcli_test_secret_key",
                "Fbcli_Test_Password123!",
            ):
                cause = cause.replace(secret, "[REDACTED]")
            raise RuntimeError(
                f"fixture startup failed (exit {result.returncode}); services={','.join(services)}: {cause}"
            )
        data = validate_ownership(manifest_path, run_id, tmp_path)
        containers = verify_stack_labels(run_id, connection_env)
        validate_owned_endpoints(data, containers, services)
        endpoints = data["endpoints"]
        yield TestServices(
            run_id,
            manifest_path,
            endpoints.get("postgres") if "postgres" in services else None,
            endpoints.get("mssql") if "mssql" in services else None,
            endpoints.get("minio") if "minio" in services else None,
            f"fbcli-test-{run_id}",
        )
    finally:
        if not manifest_path.exists():
            # The legacy starter may remove its manifest after a failed readiness check.
            # Restore only our in-memory ownership identity and verify labels before cleanup.
            manifest_path.write_text(
                json.dumps(
                    {
                        "format_version": 1,
                        "run_id": run_id,
                        "compose_project": f"fbcli-test-{run_id}",
                        "workspace": str(tmp_path),
                        "endpoints": {},
                    }
                )
            )
            manifest_path.chmod(0o600)
        cleanup_stack(manifest_path, run_id, tmp_path, env=connection_env)
