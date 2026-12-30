"""Build the packaged app into dist/FacebookCrawler (web files, PyInstaller, checks)."""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "FacebookCrawler"
DIST = ROOT / "dist" / NAME
WORK = ROOT / "build"
_DRIVER = Path("playwright", "driver")


def check_dist(dist: Path, windows: bool) -> list[str]:
    """Return what is wrong with the packaged folder."""
    program = f"{NAME}.exe" if windows else NAME
    internal = dist / "_internal"
    node = "node.exe" if windows else "node"
    problems = [] if (dist / program).is_file() else [f"Không có {program} trong {dist}"]
    if not (internal / "web" / "dist" / "index.html").is_file():
        problems.append(f"Không có giao diện {internal / 'web' / 'dist' / 'index.html'}")
    if not (internal / _DRIVER / node).is_file():
        problems.append(f"Không có driver Playwright {internal / _DRIVER / node}")
    problems += [f"Không được có {path}" for path in dist.rglob(".local-browsers")]
    return problems


def _build_web() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from fbcrawler.api.web_build import WebBuildError, ensure_web_built

    try:
        ensure_web_built(ROOT)
    except WebBuildError as error:
        raise SystemExit(f"Build thất bại: {error}") from None


def main() -> None:
    """Build the web files, run PyInstaller and check the result."""
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")
    windows = sys.platform == "win32"
    for folder in (WORK, DIST):
        if folder.exists():
            shutil.rmtree(folder)
    _build_web()
    # -P: the folder `packaging/` of the repo must not shadow the library of that name.
    command = [
        sys.executable, "-P", "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(DIST.parent),
        "--workpath", str(WORK),
        str(ROOT / "packaging" / "app.spec"),
    ]  # fmt: skip
    code = subprocess.run(command, cwd=ROOT, check=False).returncode
    if code:
        raise SystemExit(f"Build thất bại: PyInstaller trả về mã {code}.")
    problems = check_dist(DIST, windows)
    if problems:
        raise SystemExit("\n".join(["Build thất bại:", *problems, "Không dùng bản build này."]))
    print(f"Đã build: {DIST}", flush=True)


if __name__ == "__main__":
    main()
