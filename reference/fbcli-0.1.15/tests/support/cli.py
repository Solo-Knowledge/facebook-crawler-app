"""Subprocess isolation with explicit credentials, literal argv and disposable HOME."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SYSTEM_ENV = frozenset({"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL"})


def isolated_env(workspace: Path, env: Mapping[str, str]) -> dict[str, str]:
    workspace = workspace.resolve()
    home = workspace / "home"
    temp = workspace / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    result = {key: value for key, value in os.environ.items() if key.upper() in SYSTEM_ENV}
    result.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "TMPDIR": str(temp),
            "TMP": str(temp),
            "TEMP": str(temp),
            "CI": "true",
            "TERM": "dumb",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    forbidden = {"HOME", "USERPROFILE", "TMPDIR", "TMP", "TEMP", "PYTHONPATH", "PYTHONHOME"}
    if forbidden.intersection(key.upper() for key in env):
        raise ValueError("isolation environment cannot be overridden")
    result.update(env)
    return result


def run_cli(
    args: Sequence[str],
    *,
    workspace: Path,
    env: Mapping[str, str],
    executable: Path | None = None,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    workspace = workspace.resolve()
    child_env = isolated_env(workspace, env)
    argv = list(args)
    env_paths: list[str] = []
    for index, arg in enumerate(argv):
        if arg == "--env-file":
            if index + 1 == len(argv):
                raise ValueError("--env-file requires a workspace path")
            env_paths.append(argv[index + 1])
        elif arg.startswith("--env-file="):
            env_paths.append(arg.split("=", 1)[1])
    for path in env_paths:
        resolved = (workspace / path).resolve()
        if not resolved.is_relative_to(workspace):
            raise ValueError("env-file must be inside disposable workspace")
    if not env_paths:
        env_file = workspace / ".env"
        env_file.touch(exist_ok=True)
        argv = ["--env-file", str(env_file), *argv]
    if executable is None:
        command = [sys.executable, "-m", "fbcli", *argv]
    else:
        command = [str(executable.resolve()), *argv]
    return subprocess.run(
        command,
        cwd=workspace,
        env=child_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def validate_json_schema(instance: Any, schema: dict[str, Any]) -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(instance, dict):
            raise AssertionError(f"Expected object, got {type(instance)}")
        required = schema.get("required", [])
        for req in required:
            if req not in instance:
                raise AssertionError(f"Missing required property '{req}'")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        if additional is False:
            for key in instance:
                if key not in properties:
                    raise AssertionError(f"Unexpected property '{key}'")
        for key, value in instance.items():
            if key in properties:
                validate_json_schema(value, properties[key])
    elif expected_type == "array":
        if not isinstance(instance, list):
            raise AssertionError(f"Expected array, got {type(instance)}")
        items_schema = schema.get("items")
        if items_schema:
            for item in instance:
                validate_json_schema(item, items_schema)
    elif expected_type == "string":
        if not isinstance(instance, str):
            raise AssertionError(f"Expected string, got {type(instance)}")
        if "enum" in schema and instance not in schema["enum"]:
            raise AssertionError(f"Value '{instance}' not in enum {schema['enum']}")
    elif expected_type == "integer":
        if not isinstance(instance, int) or isinstance(instance, bool):
            raise AssertionError(f"Expected integer, got {type(instance)}")
    elif expected_type == "boolean":
        if not isinstance(instance, bool):
            raise AssertionError(f"Expected boolean, got {type(instance)}")
    elif isinstance(expected_type, list):
        valid = False
        for t in expected_type:
            try:
                sub_schema = {**schema, "type": t}
                validate_json_schema(instance, sub_schema)
                valid = True
                break
            except AssertionError:
                continue
        if not valid:
            raise AssertionError(f"Value {instance} did not match any type in {expected_type}")
