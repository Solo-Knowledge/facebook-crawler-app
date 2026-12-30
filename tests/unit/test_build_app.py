"""The checks of the app build, and where the packaged app finds its screen."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from fbcrawler.api import cli
from fbcrawler.desktop import app

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_app.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_app", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_app = _load()


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def _dist(folder: Path, program: str, node: str) -> Path:
    _touch(folder / program)
    _touch(folder / "_internal" / "web" / "dist" / "index.html")
    _touch(folder / "_internal" / "playwright" / "driver" / node)
    return folder


@pytest.mark.parametrize(
    ("windows", "program", "node"),
    [(True, "FacebookCrawler.exe", "node.exe"), (False, "FacebookCrawler", "node")],
)
def test_complete_dist_has_no_problem(
    tmp_path: Path, windows: bool, program: str, node: str
) -> None:
    assert build_app.check_dist(_dist(tmp_path, program, node), windows) == []


def test_missing_program_is_named(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "FacebookCrawler.exe", "node.exe")
    (dist / "FacebookCrawler.exe").unlink()
    (problem,) = build_app.check_dist(dist, True)
    assert "FacebookCrawler.exe" in problem


def test_missing_web_page_is_named(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "FacebookCrawler", "node")
    (dist / "_internal" / "web" / "dist" / "index.html").unlink()
    (problem,) = build_app.check_dist(dist, False)
    assert "index.html" in problem


def test_missing_driver_is_named(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "FacebookCrawler", "node")
    (dist / "_internal" / "playwright" / "driver" / "node").unlink()
    (problem,) = build_app.check_dist(dist, False)
    assert "driver" in problem


def test_bundled_browsers_are_named(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "FacebookCrawler", "node")
    browsers = dist / "_internal" / "playwright" / "driver" / "package" / ".local-browsers"
    _touch(browsers / "chromium-1" / "chrome")
    (problem,) = build_app.check_dist(dist, False)
    assert ".local-browsers" in problem


def test_bundled_web_is_none_outside_the_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert app.bundled_web() is None


def test_bundled_web_is_inside_the_package(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert app.bundled_web() == tmp_path / "web" / "dist"


def test_packaged_app_never_calls_npm(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    web = tmp_path / "pkg" / "web" / "dist"
    _touch(web / "index.html")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "pkg"), raising=False)

    def no_npm(repo: Path) -> Path:
        raise AssertionError("npm was called")

    monkeypatch.setattr(cli, "ensure_web_built", no_npm)
    _, found = app.open_packaged(app.Paths.create(tmp_path / "data"))
    assert found == web


def test_packaged_app_without_its_screen_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "pkg"), raising=False)
    with pytest.raises(cli.StartError):
        app.open_packaged(app.Paths.create(tmp_path / "data"))


def test_packaged_app_refuses_data_inside_its_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    program = tmp_path / "Thử app crawl"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(program / "FacebookCrawler.exe"))
    with pytest.raises(cli.StartError, match="thư mục của app"):
        app.check_data(program / "data")
    app.check_data(tmp_path / "Dữ liệu app")
