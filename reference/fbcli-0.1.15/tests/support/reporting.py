"""Versioned case evidence; RED is a milestone, never a successful status."""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class CaseResult:
    tc_id: str
    nodeid: str
    backend: str
    platform: str
    status: Literal["PASS", "FAIL", "SKIP", "BLOCKED"]
    reason: str

    def __post_init__(self) -> None:
        if self.status not in {"PASS", "FAIL", "SKIP", "BLOCKED"}:
            raise ValueError("invalid case status")


def require_gate_pass(results: Sequence[CaseResult]) -> None:
    if not results:
        raise ValueError("required gate is empty")
    failures = [
        f"{case.tc_id}/{case.nodeid}: {case.status}" for case in results if case.status != "PASS"
    ]
    if failures:
        raise ValueError("required gate: " + "; ".join(failures))


def sanitize(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): "[REDACTED]"
            if re.search(
                r"password|secret|cookie|token|credential|database_url|access_key|authorization",
                str(key),
                re.IGNORECASE,
            )
            else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, (dict, list)):
            return json.dumps(sanitize(parsed), ensure_ascii=False)
        # Evidence does not need endpoint URLs; remove entire URL including query/userinfo.
        value = re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'\"<>]+", "[REDACTED_URL]", value)
        return "\n".join(
            "[REDACTED sensitive details]"
            if re.search(
                r"(?i)(?:password|secret(?:_key)?|cookies?|token|credential|authorization|access_key)"
                r"[\w]*['\"]?\s*[=:]",
                line,
            )
            else line
            for line in value.split("\n")
        )
    return value


def collect_environment() -> dict[str, object]:
    from tests.support.services import SERVICE_VERSIONS

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()

    browser_revision: object = None
    import playwright

    browsers = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
    if browsers.exists():
        browser_revision = [
            {key: browser.get(key) for key in ("name", "revision", "browserVersion")}
            for browser in json.loads(browsers.read_text())["browsers"]
            if browser["name"].startswith("chromium")
        ]
    return {
        "git_sha": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "os": platform.system(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "lock_sha256": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
        "browser_revision": browser_revision,
        "service_versions": dict(SERVICE_VERSIONS),
    }


def write_report(
    path: Path, results: Sequence[CaseResult], environment: Mapping[str, object]
) -> None:
    payload = {
        "format_version": 1,
        "environment": dict(environment),
        "results": [asdict(result) for result in results],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(sanitize(payload), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
