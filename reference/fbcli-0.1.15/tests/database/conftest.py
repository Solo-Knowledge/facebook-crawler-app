"""Pytest fixtures for database dialect parity testing across PostgreSQL and SQL Server."""

from __future__ import annotations

import shutil
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from tests.support.services import fixture_stack

DOCKER_AVAILABLE = shutil.which("docker") is not None


@pytest.fixture(scope="session")
def docker_available() -> bool:
    if not DOCKER_AVAILABLE:
        pytest.fail("Docker executable is required for database service contracts", pytrace=False)
    return True


@pytest.fixture(scope="module", params=["postgres", "mssql"])
def server_backend(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[str, Engine, Exception | None]]:
    """Yield dialect name, engine, and optional migration exception for each supported backend."""
    dialect: str = request.param
    tmp_path = tmp_path_factory.mktemp(f"{dialect}-parity")

    from fbcli.adapters.database.migration import migrate_server

    with fixture_stack(tmp_path, services=[dialect]) as stack:
        if dialect == "postgres":
            assert stack.postgres_url is not None
            sa_url = stack.postgres_url.replace("postgresql://", "postgresql+psycopg://")
        elif dialect == "mssql":
            assert stack.mssql_url is not None
            sa_url = stack.mssql_url
        else:
            raise ValueError(f"Unsupported backend dialect: {dialect}")

        engine = create_engine(sa_url)
        engine._fbcli_sa_url = sa_url
        migration_error: Exception | None = None
        try:
            migrate_server(sa_url)
        except Exception as exc:  # noqa: BLE001
            migration_error = exc

        try:
            yield dialect, engine, migration_error
        finally:
            engine.dispose()
