"""Build the web screen with npm when it is missing or older than its sources."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import portalocker

from fbcrawler.core.adapters.console import no_window

LOCK_WAIT_SECONDS = 900
_SOURCE_FILES = ("index.html", "package.json", "package-lock.json", "vite.config.ts")


class WebBuildError(Exception):
    """The screen cannot be built; the message says what to do."""


def _mtime(path: Path) -> float:
    return path.stat().st_mtime


def _newest_source(web: Path) -> float:
    files = [web / name for name in _SOURCE_FILES] + list(web.glob("tsconfig*.json"))
    files += [p for p in (web / "src").rglob("*") if p.is_file()]
    return max((_mtime(p) for p in files if p.exists()), default=0.0)


def _needs_install(web: Path) -> bool:
    modules = web / "node_modules"
    return not modules.is_dir() or _mtime(web / "package-lock.json") > _mtime(modules)


def _needs_build(web: Path) -> bool:
    built = web / "dist" / "index.html"
    return not built.is_file() or _newest_source(web) > _mtime(built)


def _run(npm: str, args: list[str], web: Path) -> None:
    result = subprocess.run([npm, *args], cwd=web, check=False, creationflags=no_window())
    if result.returncode != 0:
        raise WebBuildError(
            f"Lệnh `npm {' '.join(args)}` thất bại (mã {result.returncode}); "
            "xem thông báo ở trên rồi chạy lại"
        )


def ensure_web_built(repo: Path) -> Path:
    """Install and build the screen when needed and return `web/dist`.

    A file lock keeps two processes from building at once; the second one waits and then
    finds the result ready.
    """
    web = repo / "web"
    if not (web / "package.json").is_file():
        raise WebBuildError(f"Không thấy thư mục giao diện {web}; hãy chạy app từ mã nguồn đầy đủ")
    if not (web / "package-lock.json").is_file():
        raise WebBuildError(f"Thiếu file {web / 'package-lock.json'}; hãy lấy lại mã nguồn đầy đủ")
    try:
        with portalocker.Lock(web / ".build.lock", timeout=LOCK_WAIT_SECONDS):
            install = _needs_install(web)
            if install or _needs_build(web):
                npm = shutil.which("npm")
                if npm is None:
                    raise WebBuildError(
                        "Máy chưa có Node.js (lệnh npm) nên chưa dựng được giao diện. "
                        "Hãy cài Node.js từ https://nodejs.org rồi chạy lại"
                    )
                if install:
                    _run(npm, ["ci"], web)
                _run(npm, ["run", "build"], web)
    except portalocker.LockException:
        raise WebBuildError(
            "Một tiến trình khác đang dựng giao diện quá lâu; hãy đợi nó xong rồi chạy lại"
        ) from None
    except OSError as error:
        raise WebBuildError(
            f"Không dựng được giao diện ({type(error).__name__}); kiểm tra quyền ghi thư mục "
            f"{web} và việc cài Node.js"
        ) from None
    return web / "dist"
