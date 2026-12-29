"""In-memory session workspace state container."""

from __future__ import annotations

from uuid import UUID

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.config.paths import Paths


class SessionWorkspace:
    """Holds active operator runtime context across wizard interactions."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.active_profile_id: UUID | None = None
        self.active_group_id: str | None = None
        self.last_run_id: str | None = None
        self._browser: BrowserRuntime | None = None

    @property
    def browser(self) -> BrowserRuntime:
        if self._browser is None:
            self._browser = BrowserRuntime(self.paths)
        return self._browser

    def reset(self) -> None:
        self.active_profile_id = None
        self.active_group_id = None
        self.last_run_id = None
        self._browser = None
