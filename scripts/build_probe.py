"""Build the packaged probe, with its own Chromium, into dist/fbcrawler-probe."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import playwright

ROOT = Path(__file__).resolve().parents[1]
NAME = "fbcrawler-probe"
DIST = ROOT / "dist" / NAME
WORK = ROOT / "build"
# Where Playwright keeps browsers inside its own package when the path is "0".
_BROWSERS = Path("driver", "package", ".local-browsers")
_HEADLESS_SHELL = "chromium_headless_shell"
# Tools that `playwright install chromium` adds next to the browser.
_HELPERS = ("ffmpeg-", "winldd-", ".links")


def playwright_folder() -> Path:
    """Return the folder of the installed Playwright package."""
    return Path(playwright.__file__).parent


def chromium_revision(package: Path) -> str:
    """Return the Chromium revision this Playwright version drives."""
    text = (package / "driver" / "package" / "browsers.json").read_text(encoding="utf-8")
    return next(
        str(b["revision"]) for b in json.loads(text)["browsers"] if b["name"] == "chromium"
    )


def check_browsers(folder: Path, revision: str, windows: bool) -> list[str]:
    """Return what is wrong with a folder of browsers that is to be shipped."""
    wanted = f"chromium-{revision}"
    executable = "chrome.exe" if windows else "chrome"
    names = sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []
    problems = [
        f"Thừa {name} trong {folder}"
        for name in names
        if name != wanted and not name.startswith(_HELPERS)
    ]
    if not any(path.is_file() for path in folder.glob(f"{wanted}/*/{executable}")):
        problems.append(f"Không có {executable} trong {folder / wanted}")
    return problems


def check_dist(dist: Path, revision: str, windows: bool) -> list[str]:
    """Return what is wrong with the packaged folder."""
    program = f"{NAME}.exe" if windows else NAME
    package = dist / "_internal" / "playwright"
    problems = [] if (dist / program).is_file() else [f"Không có {program} trong {dist}"]
    problems += check_browsers(package / _BROWSERS, revision, windows)
    problems += [f"Không được có {path}" for path in dist.rglob(f"{_HEADLESS_SHELL}*")]
    return problems


def _run(*arguments: str) -> None:
    """Run a module of this Python and stop the build if it fails."""
    # -P: the folder `packaging/` of the repo must not shadow the library of that name.
    command = [sys.executable, "-P", "-m", *arguments]
    code = subprocess.run(
        command, cwd=ROOT, env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": "0"}, check=False
    ).returncode
    if code:
        raise SystemExit(f"Build thất bại: {' '.join(arguments[:2])} trả về mã {code}.")


def _stop_on(problems: list[str], advice: str) -> None:
    if problems:
        raise SystemExit("\n".join(["Build thất bại:", *problems, advice]))


def main() -> None:
    """Install Chromium into the Playwright package, run PyInstaller and check the result."""
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")
    windows = sys.platform == "win32"
    package = playwright_folder()
    revision = chromium_revision(package)
    for folder in (WORK, DIST):
        if folder.exists():
            shutil.rmtree(folder)
    _run("playwright", "install", "--no-shell", "chromium")
    _stop_on(
        check_browsers(package / _BROWSERS, revision, windows),
        f"Hãy xóa thư mục {package / _BROWSERS} rồi build lại.",
    )
    _run(
        "PyInstaller",
        "--noconfirm",
        "--distpath", str(DIST.parent),
        "--workpath", str(WORK),
        str(ROOT / "packaging" / "probe.spec"),
    )  # fmt: skip
    _stop_on(check_dist(DIST, revision, windows), "Không dùng bản build này.")
    print(f"Đã build: {DIST}", flush=True)


if __name__ == "__main__":
    main()
