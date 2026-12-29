from pathlib import Path
from uuid import uuid4

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.cli.shell.workspace import SessionWorkspace
from fbcli.config.paths import Paths


def test_session_workspace_defaults(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    workspace = SessionWorkspace(paths)

    assert workspace.paths is paths
    assert workspace.active_profile_id is None
    assert workspace.active_group_id is None
    assert workspace.last_run_id is None
    assert workspace._browser is None


def test_session_workspace_browser_is_lazy_and_cached(tmp_path: Path) -> None:
    workspace = SessionWorkspace(Paths.create(tmp_path))
    other = SessionWorkspace(Paths.create(tmp_path / "other"))

    assert workspace._browser is None
    browser = workspace.browser

    assert isinstance(browser, BrowserRuntime)
    assert workspace.browser is browser
    assert browser._paths is workspace.paths
    assert other._browser is None
    assert other.browser is not browser


def test_session_workspace_reset(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    workspace = SessionWorkspace(paths)
    _ = workspace.browser
    workspace.active_profile_id = uuid4()
    workspace.active_group_id = "group-123"
    workspace.last_run_id = "run-123"

    workspace.reset()

    assert workspace.active_profile_id is None
    assert workspace.active_group_id is None
    assert workspace.last_run_id is None
    assert workspace._browser is None
    assert workspace.paths is paths
