"""The schtasks command lines."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from fbcrawler.probe.scheduler import create_command, current_user, delete_command

EXE = Path(r"C:\Thử nghiệm crawl\fbcrawler-probe.exe")
CONFIG = Path(r"C:\Dữ liệu crawl\probe.json")
USER = r"MAY\Người chạy"


def value_of(command: list[str], option: str) -> str:
    return command[command.index(option) + 1]


def test_task_command_never_contains_a_password() -> None:
    command = create_command(EXE, CONFIG, 120, USER)
    assert value_of(command, "/RP") == "*"
    assert command.count("/RP") == 1
    assert value_of(command, "/RU") == USER


def test_task_command_has_the_expected_shape() -> None:
    command = create_command(EXE, CONFIG, 120, USER)
    assert command[:2] == ["schtasks", "/Create"]
    assert value_of(command, "/SC") == "MINUTE"
    assert value_of(command, "/MO") == "120"
    assert value_of(command, "/TN") == "FacebookCrawlerProbe"
    assert "/F" in command


def test_task_command_handles_spaces_and_vietnamese() -> None:
    action = value_of(create_command(EXE, CONFIG, 120, USER), "/TR")
    assert action == (
        r'"C:\Thử nghiệm crawl\fbcrawler-probe.exe" run --config "C:\Dữ liệu crawl\probe.json"'
    )
    assert len(action) <= 261


def test_quotes_survive_the_windows_command_line() -> None:
    # What subprocess hands to CreateProcess: schtasks unescapes \" back into the quotes.
    line = subprocess.list2cmdline(create_command(EXE, CONFIG, 120, USER))
    assert (
        r'/TR "\"C:\Thử nghiệm crawl\fbcrawler-probe.exe\" run --config '
        r'\"C:\Dữ liệu crawl\probe.json\""'
    ) in line
    assert r'/RU "MAY\Người chạy" /RP * /F' in line


def test_task_action_of_261_characters_is_the_limit() -> None:
    fixed = len(f'"{EXE}" run --config ""')
    fits = Path("C:\\" + "a" * (261 - fixed - 3))
    create_command(EXE, fits, 120, USER)
    with pytest.raises(ValueError, match="ngắn hơn"):
        create_command(EXE, Path(f"{fits}a"), 120, USER)


@pytest.mark.parametrize("minutes", [0, -5, 1440])
def test_minutes_out_of_range(minutes: int) -> None:
    with pytest.raises(ValueError, match="1439"):
        create_command(EXE, CONFIG, minutes, USER)


def test_delete_command() -> None:
    assert delete_command() == ["schtasks", "/Delete", "/TN", "FacebookCrawlerProbe", "/F"]


def test_current_user_comes_from_the_environment() -> None:
    assert current_user({"USERDOMAIN": "MAY", "USERNAME": "crawl"}) == r"MAY\crawl"
    with pytest.raises(ValueError):
        current_user({"USERNAME": "crawl"})
