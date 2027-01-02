"""The Windows task: its definition, and how its state is read from what `schtasks` prints."""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from fbcrawler.core.adapters import windows_task
from fbcrawler.core.adapters.windows_task import (
    TaskError,
    TaskState,
    WindowsTask,
    definition,
    program_hash,
)
from fbcrawler.core.config.paths import Paths

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
PROGRAM = r"C:\Program Files\Tiện ích & Co\Facebook Crawler\FacebookCrawler.exe"
FOLDER = r"C:\Dữ liệu & thử\data"
COMMAND = [PROGRAM, "--worker", "--data", FOLDER, "--scheduled"]
USER = r"CÔNG-TY\Lan & Nam"


def text(root: ET.Element, path: str) -> str | None:
    found = root.find(path, NS)
    assert found is not None, path
    return found.text


def test_definition_holds_every_value() -> None:
    root = ET.fromstring(definition(COMMAND, USER))
    assert text(root, "t:RegistrationInfo/t:Description") == "fbcrawler:" + program_hash(PROGRAM)
    assert text(root, "t:Triggers/t:TimeTrigger/t:StartBoundary") == "2026-01-01T00:00:00"
    assert text(root, "t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == "PT5M"
    assert root.find("t:Triggers/t:TimeTrigger/t:Repetition/t:Duration", NS) is None
    assert text(root, "t:Triggers/t:LogonTrigger/t:UserId") == USER
    assert text(root, "t:Principals/t:Principal/t:UserId") == USER
    assert text(root, "t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
    assert text(root, "t:Principals/t:Principal/t:RunLevel") == "LeastPrivilege"
    settings = {
        "MultipleInstancesPolicy": "IgnoreNew",
        "DisallowStartIfOnBatteries": "false",
        "StopIfGoingOnBatteries": "false",
        "StartWhenAvailable": "true",
        "WakeToRun": "false",
        "ExecutionTimeLimit": "PT0S",
        "Enabled": "true",
        "Priority": "5",
    }
    for name, value in settings.items():
        assert text(root, f"t:Settings/t:{name}") == value, name
    assert len(root.findall("t:Actions/t:Exec", NS)) == 1
    assert text(root, "t:Actions/t:Exec/t:Command") == PROGRAM
    assert text(root, "t:Actions/t:Exec/t:Arguments") == subprocess.list2cmdline(COMMAND[1:])
    assert text(root, "t:Actions/t:Exec/t:WorkingDirectory") == FOLDER


def paths(tmp_path: Path) -> Paths:
    return Paths.create(tmp_path / "data")


class Windows:
    """Fake `schtasks` that records what it was asked and answers with canned output."""

    def __init__(self, code: int = 0, output: bytes = b"") -> None:
        self.code = code
        self.output = output
        self.calls: list[list[str]] = []
        self.files: list[bytes] = []

    def __call__(self, arguments: list[str]) -> tuple[int, bytes]:
        self.calls.append(arguments)
        if "/XML" in arguments and "/Create" in arguments:
            file = Path(arguments[arguments.index("/XML") + 1])
            self.files.append(file.read_bytes())
        return self.code, self.output


def task_for(tmp_path: Path, windows: Windows, platform: str = "win32") -> WindowsTask:
    return WindowsTask(paths(tmp_path), windows, platform)


def query_xml(program: str, enabled: bool = True) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n<Task xmlns="x">\n'
        f"<RegistrationInfo><Description>fbcrawler:{program_hash(program)}</Description>"
        "</RegistrationInfo>\n<Triggers><TimeTrigger><Enabled>true</Enabled></TimeTrigger>"
        f"</Triggers>\n<Settings><Enabled>{str(enabled).lower()}</Enabled></Settings>\n"
        "<Actions><Exec><Command>C:\\Tiện ích\\app.exe</Command></Exec></Actions></Task>"
    )


def test_name_follows_the_data_folder(tmp_path: Path) -> None:
    one = task_for(tmp_path / "a", Windows())
    two = task_for(tmp_path / "b", Windows())
    assert one.name != two.name
    assert one.name == task_for(tmp_path / "a", Windows()).name
    assert one.name.startswith("FacebookCrawler-") and len(one.name) == len("FacebookCrawler-") + 8


def test_install_writes_utf16_with_a_bom_and_deletes_the_file(tmp_path: Path) -> None:
    windows = Windows()
    task = task_for(tmp_path, windows)
    task.install()
    create = windows.calls[0]
    assert create[:3] == ["/Create", "/TN", task.name] and "/F" in create
    assert windows.files[0][:2] in (b"\xff\xfe", b"\xfe\xff")
    root = ET.fromstring(windows.files[0].decode("utf-16"))
    assert text(root, "t:Actions/t:Exec/t:WorkingDirectory") == str(task._paths.base)
    assert not Path(create[create.index("/XML") + 1]).exists()


def test_definition_file_is_deleted_even_when_windows_refuses(tmp_path: Path) -> None:
    windows = Windows(code=-2147024891)  # 0x80070005, access denied
    task = task_for(tmp_path, windows)
    with pytest.raises(TaskError) as refused:
        task.install()
    assert str(refused.value) == (
        "Windows không cho tạo tác vụ (mã 0x80070005). "
        "Máy do công ty quản lý có thể chặn việc này."
    )
    assert not Path(windows.calls[0][windows.calls[0].index("/XML") + 1]).exists()


def test_install_is_refused_off_windows(tmp_path: Path) -> None:
    windows = Windows()
    with pytest.raises(TaskError):
        task_for(tmp_path, windows, "linux").install()
    assert windows.calls == []


def test_remove_accepts_a_missing_task(tmp_path: Path) -> None:
    task_for(tmp_path, Windows(code=0x80070002)).remove()
    task_for(tmp_path, Windows(code=-2147024894)).remove()
    with pytest.raises(TaskError):
        task_for(tmp_path, Windows(code=1)).remove()


@pytest.mark.parametrize("code", [0x80070002, -2147024894])
def test_not_installed_in_both_signs(tmp_path: Path, code: int) -> None:
    assert task_for(tmp_path, Windows(code=code)).state() is TaskState.NOT_INSTALLED


def test_states(tmp_path: Path) -> None:
    current = windows_task.WindowsTask(paths(tmp_path), Windows(), "win32")._command()[0]
    xml = query_xml
    cases = [
        (Windows(0, xml(current).encode("utf-16")), TaskState.ACTIVE),
        (Windows(0, xml(current, enabled=False).encode("utf-16-le")), TaskState.DISABLED),
        (Windows(0, xml(r"C:\old\app.exe").encode("utf-16")), TaskState.WRONG_PROGRAM),
        (Windows(0, b"nothing we know"), TaskState.UNKNOWN),
        (Windows(1, b""), TaskState.UNKNOWN),
        (Windows(-1, b""), TaskState.UNKNOWN),
    ]
    for windows, expected in cases:
        assert task_for(tmp_path, windows).state() is expected
    assert task_for(tmp_path, Windows(), "linux").state() is TaskState.UNSUPPORTED
    asked = cases[0][0].calls[0]
    assert asked == ["/Query", "/TN", task_for(tmp_path, Windows()).name, "/XML", "/HRESULT"]


def test_state_reads_garbled_output(tmp_path: Path) -> None:
    current = WindowsTask(paths(tmp_path))._command()[0]
    page = query_xml(current)
    # UTF-16 as Windows prints it, with a byte order mark.
    assert task_for(tmp_path, Windows(0, page.encode("utf-16"))).state() is TaskState.ACTIVE
    # An OEM code page: Vietnamese letters become bytes of no meaning, the hash stays.
    oem = page.replace("Tiện ích", "Ti\x1b\u00f4n \u00f6ch").encode("cp437", errors="replace")
    oem = oem.replace(b"?", b"\xe1\xbb")  # bytes that are not ASCII, as a broken path would be
    assert task_for(tmp_path, Windows(0, oem)).state() is TaskState.ACTIVE


def test_password_is_never_part_of_a_command(tmp_path: Path) -> None:
    windows = Windows()
    task = task_for(tmp_path / "x", windows)  # the test name is not part of the path
    task.install()
    task.state()
    task.remove()
    flat = " ".join(" ".join(call) for call in windows.calls).lower()
    for word in ("/rp", "/ru", "/rl", "password", "matkhau"):
        assert word not in flat
    xml = windows.files[0].decode("utf-16").lower()
    assert "password" not in xml.replace(str(tmp_path).lower(), "")
    assert "<logontype>interactivetoken</logontype>" in xml


def test_run_schtasks_gives_up_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> object:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", refuse)
    assert windows_task.run_schtasks(["/Query"]) == (-1, b"")


def test_the_user_is_never_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("USERDOMAIN", raising=False)
    monkeypatch.delenv("USERNAME", raising=False)
    # Without USERNAME the real getuser() needs the pwd module, which Windows does not have.
    monkeypatch.setattr(windows_task.getpass, "getuser", lambda: "someone")
    windows = Windows()
    task_for(tmp_path, windows).install()
    root = ET.fromstring(windows.files[0].decode("utf-16"))
    assert text(root, "t:Principals/t:Principal/t:UserId") == "someone"
