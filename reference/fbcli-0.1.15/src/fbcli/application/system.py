"""System application service for migrations and workspace initialization."""

from __future__ import annotations

from typing import Literal

from fbcli.adapters.database.migration import (
    local_status,
    migrate_local,
    migrate_server,
    server_status,
)
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings
from fbcli.domain.errors import CommandError
from fbcli.domain.identities import SchemaStatus


class SystemService:
    """Service orchestrating initialization and migration status."""

    def __init__(self, paths: Paths, settings: Settings | None = None) -> None:
        self._paths = paths
        self._settings = settings

    def status(self, kind: Literal["local", "server"] = "local") -> SchemaStatus:
        if kind == "local":
            return local_status(self._paths)
        if not self._settings or not self._settings.database_url:
            raise CommandError(
                code="MISSING_DATABASE_CONFIG",
                message="database_url is not configured.",
                exit_code=1,
            )
        return server_status(self._settings.database_url)

    def migrate(self, kind: Literal["local", "server"] = "local") -> SchemaStatus:
        if kind == "local":
            migrate_local(self._paths)
            return local_status(self._paths)
        if not self._settings or not self._settings.database_url:
            raise CommandError(
                code="MISSING_DATABASE_CONFIG",
                message="database_url is not configured.",
                exit_code=1,
            )
        migrate_server(self._settings.database_url)
        return server_status(self._settings.database_url)

    def init_workspace(self) -> SchemaStatus:
        """Create local workspace directories and run local migrations idempotently."""
        self._paths.base.mkdir(parents=True, exist_ok=True)
        self._paths.profiles.mkdir(parents=True, exist_ok=True)
        self._paths.staging.mkdir(parents=True, exist_ok=True)
        self._paths.logs.mkdir(parents=True, exist_ok=True)
        self._paths.artifacts.mkdir(parents=True, exist_ok=True)

        return self.migrate("local")
