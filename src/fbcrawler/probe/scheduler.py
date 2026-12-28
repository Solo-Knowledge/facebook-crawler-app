"""schtasks command lines for the task that repeats `run` while nobody is signed in."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from fbcrawler.probe.report import InputError

TASK_NAME = "FacebookCrawlerProbe"
# schtasks refuses a longer /TR.
_MAX_ACTION_CHARS = 261


def current_user(environment: Mapping[str, str]) -> str:
    """Return DOMAIN\\name of the person running the program."""
    domain, name = environment.get("USERDOMAIN"), environment.get("USERNAME")
    if not domain or not name:
        raise InputError("Không xác định được tài khoản Windows (thiếu USERDOMAIN hoặc USERNAME).")
    return f"{domain}\\{name}"


def create_command(exe: Path, config_path: Path, minutes: int, user: str) -> list[str]:
    """Return the command that creates the task, to be run without a shell.

    `/RP *` makes Windows ask for the password, so this program never sees it.
    """
    if not 1 <= minutes <= 1439:
        raise InputError("Số phút giữa hai lượt phải từ 1 đến 1439.")
    action = f'"{exe}" run --config "{config_path}"'
    if len(action) > _MAX_ACTION_CHARS:
        raise InputError(
            f"Lệnh của tác vụ dài {len(action)} ký tự, Windows chỉ nhận {_MAX_ACTION_CHARS}. "
            "Hãy đặt chương trình và thư mục dữ liệu (--data) ở đường dẫn ngắn hơn."
        )
    return [
        "schtasks", "/Create",
        "/SC", "MINUTE",
        "/MO", str(minutes),
        "/TN", TASK_NAME,
        "/TR", action,
        "/RU", user,
        "/RP", "*",
        "/F",
    ]  # fmt: skip


def delete_command() -> list[str]:
    """Return the command that removes the task."""
    return ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
