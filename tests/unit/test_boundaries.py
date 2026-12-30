"""Architecture boundaries that keep the domain layer pure."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

DOMAIN = Path(__file__).resolve().parents[2] / "src" / "fbcrawler" / "core" / "domain"


def imported_modules(path: Path) -> set[str]:
    """Return every module imported anywhere in a Python file."""
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add("." * node.level + (node.module or ""))
    return modules


def test_domain_imports_only_stdlib_and_itself() -> None:
    files = list(DOMAIN.glob("*.py"))
    assert files
    for path in files:
        for module in imported_modules(path):
            is_stdlib = module.split(".")[0] in sys.stdlib_module_names
            assert is_stdlib or module.startswith("fbcrawler.core.domain"), (
                f"{path.name}: {module}"
            )


def test_imported_modules_sees_nested_imports(tmp_path: Path) -> None:
    source = tmp_path / "m.py"
    source.write_text("def f():\n    import playwright.async_api\n", encoding="utf-8")
    assert imported_modules(source) == {"playwright.async_api"}


def test_core_never_imports_the_api() -> None:
    core = DOMAIN.parent
    files = list(core.rglob("*.py"))
    assert files
    for path in files:
        for module in imported_modules(path):
            assert not module.startswith("fbcrawler.api"), f"{path.name}: {module}"
            assert not module.startswith("fbcrawler.desktop"), f"{path.name}: {module}"
            assert not module.startswith("fbcrawler.worker"), f"{path.name}: {module}"
            assert module.split(".")[0] != "webview", f"{path.name}: {module}"
            assert module.split(".")[0] not in ("fastapi", "uvicorn", "starlette"), (
                f"{path.name}: {module}"
            )
