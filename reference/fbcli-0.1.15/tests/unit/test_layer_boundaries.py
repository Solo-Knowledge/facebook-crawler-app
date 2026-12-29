"""Architectural boundary tests to ensure clean layering."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN_DOMAIN_IMPORTS = {"typer", "rich", "sqlalchemy", "playwright", "minio"}


def test_domain_layer_does_not_import_frameworks() -> None:
    domain_dir = Path("src/fbcli/domain")
    if not domain_dir.exists():
        # Directory does not exist yet; will be checked once files are created
        return

    for py_file in domain_dir.glob("**/*.py"):
        tree = ast.parse(py_file.read_text(), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    root_pkg = name.name.split(".")[0]
                    assert root_pkg not in FORBIDDEN_DOMAIN_IMPORTS, (
                        f"Domain file {py_file} illegally imports {root_pkg}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_pkg = node.module.split(".")[0]
                assert root_pkg not in FORBIDDEN_DOMAIN_IMPORTS, (
                    f"Domain file {py_file} illegally imports {root_pkg}"
                )
