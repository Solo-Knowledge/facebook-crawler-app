from unittest.mock import patch

from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import build_main_menu, run_interactive_wizard
from fbcli.config.paths import Paths
from fbcli.config.settings import Settings


def test_wizard_menu_choices():
    choices = build_main_menu(has_errors=False)
    assert len(choices) == 6


def test_wizard_exit_choice(tmp_path):
    paths = Paths.create(tmp_path)
    app_ctx = AppContext(
        settings=Settings(),
        paths=paths,
        json_mode=False,
        env_file=None,
    )
    with patch("questionary.select") as mock_select:
        mock_select.return_value.ask.return_value = "0. Exit (Thoát ứng dụng)"
        exit_code = run_interactive_wizard(app_ctx)
        assert exit_code == 0
