"""Filesystem-backed browser profile metadata tests."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest

from fbcli.adapters.database.local.fs_profiles import LocalProfileManager
from fbcli.config.paths import Paths


def test_device_id_persists_across_manager_instances(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)

    device_id = manager.get_device_id()

    assert str(UUID(device_id)) == device_id
    assert (paths.base / "device_id").read_text(encoding="utf-8") == device_id
    assert LocalProfileManager(paths).get_device_id() == device_id


def test_create_profile_writes_only_metadata_and_discovers_on_restart(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)

    profile = manager.create_profile("test-user", "100000000000009")
    metadata = json.loads((paths.profiles / profile.profile_id / "profile.json").read_text())

    assert metadata == {
        "profile_id": profile.profile_id,
        "name": "test-user",
        "facebook_account_id": "100000000000009",
        "created_at": profile.created_at,
        "last_checked_at": None,
    }
    assert profile.created_at.endswith("+00:00")
    assert str(UUID(profile.profile_id)) == profile.profile_id
    assert LocalProfileManager(paths).list_profiles() == [profile]


def test_update_profile_preserves_identity_and_created_at(tmp_path: Path) -> None:
    manager = LocalProfileManager(Paths.create(tmp_path / ".local"))
    profile = manager.create_profile("old", None)

    updated = manager.write_profile(
        profile.profile_id,
        name="new",
        facebook_account_id="100000000000009",
        last_checked_at="2026-10-28T05:08:24.120000+00:00",
    )

    assert updated.name == "new"
    assert updated.facebook_account_id == "100000000000009"
    assert updated.created_at == profile.created_at
    assert manager.read_profile(profile.profile_id) == updated


@pytest.mark.parametrize("damage", [None, "{invalid", '{"name": "only"}'])
def test_missing_or_corrupt_metadata_recovers_without_claiming_account(
    tmp_path: Path, damage: str | None
) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("original", "100000000000009")
    metadata = paths.profiles / profile.profile_id / "profile.json"
    if damage is None:
        metadata.unlink()
    else:
        metadata.write_text(damage, encoding="utf-8")

    recovered = manager.read_profile(profile.profile_id)

    assert recovered.profile_id == profile.profile_id
    assert recovered.name == profile.profile_id
    assert recovered.facebook_account_id is None
    assert recovered.last_checked_at is None
    assert manager.list_profiles() == [recovered]
    assert json.loads(metadata.read_text(encoding="utf-8"))["facebook_account_id"] is None


def test_profile_discovery_skips_non_profiles(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("real", None)
    (paths.profiles / "notes").mkdir()
    (paths.profiles / "profile.json").write_text("{}", encoding="utf-8")

    assert manager.list_profiles() == [profile]


def test_profile_id_rejects_path_traversal(tmp_path: Path) -> None:
    manager = LocalProfileManager(Paths.create(tmp_path / ".local"))

    with pytest.raises(ValueError):
        manager.read_profile("../../outside")


def test_list_profiles_before_first_use_is_empty(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")

    assert LocalProfileManager(paths).list_profiles() == []
    assert not paths.base.exists()


@pytest.mark.parametrize("account_id", ["session-cookie", "c_user=100000000000009", "", "１２３"])
def test_create_rejects_invalid_account_id_without_persisting(
    tmp_path: Path, account_id: str
) -> None:
    paths = Paths.create(tmp_path / ".local")

    with pytest.raises(ValueError):
        LocalProfileManager(paths).create_profile("test-user", account_id)

    assert not paths.profiles.exists()


@pytest.mark.parametrize("checked_at", ["invalid", "2026-10-28T05:08:24"])
def test_invalid_timestamp_update_preserves_metadata(tmp_path: Path, checked_at: str) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("test-user", None)
    metadata = paths.profiles / profile.profile_id / "profile.json"
    original = metadata.read_bytes()

    with pytest.raises(ValueError):
        manager.write_profile(
            profile.profile_id,
            name="test-user",
            facebook_account_id=None,
            last_checked_at=checked_at,
        )

    assert metadata.read_bytes() == original


def test_symlink_profile_cannot_access_external_directory(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")
    paths.profiles.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    profile_id = "efe8277d-be6f-481a-ac5e-4e3f2c0e26e3"
    (paths.profiles / profile_id).symlink_to(outside, target_is_directory=True)
    manager = LocalProfileManager(paths)

    assert manager.list_profiles() == []
    with pytest.raises(ValueError):
        manager.read_profile(profile_id)
    assert list(outside.iterdir()) == []


def test_concurrent_profile_writes_leave_valid_metadata(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("initial", None)

    def update(index: int) -> None:
        LocalProfileManager(paths).write_profile(
            profile.profile_id,
            name=f"writer-{index}",
            facebook_account_id="100000000000009",
            last_checked_at="2026-10-28T05:08:24.120000+00:00",
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(update, range(32)))

    saved = manager.read_profile(profile.profile_id)
    assert saved.name.startswith("writer-")
    assert saved.created_at == profile.created_at
    assert saved.facebook_account_id == "100000000000009"
    assert list((paths.profiles / profile.profile_id).iterdir()) == [
        paths.profiles / profile.profile_id / "profile.json"
    ]


def test_device_id_is_not_published_before_contents_are_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    real_open = os.open

    def inspect_open(path: str | Path, flags: int, mode: int = 0o777) -> int:
        if Path(path) == paths.base / "device_id" and flags & os.O_CREAT:
            assert (paths.base / "device_id").is_file(), "device ID exposed before write"
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", inspect_open)
    device_id = manager.get_device_id()

    assert (paths.base / "device_id").read_text(encoding="utf-8") == device_id


def test_failed_metadata_replace_preserves_original_and_cleans_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("original", None)
    profile_dir = paths.profiles / profile.profile_id
    original = (profile_dir / "profile.json").read_bytes()

    def fail_replace(source: Path, target: Path) -> Path:
        raise OSError("injected replace failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="injected replace failure"):
        manager.write_profile(
            profile.profile_id, name="updated", facebook_account_id=None, last_checked_at=None
        )

    assert (profile_dir / "profile.json").read_bytes() == original
    assert list(profile_dir.iterdir()) == [profile_dir / "profile.json"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("facebook_account_id", "cookie-secret"),
        ("created_at", "invalid"),
        ("last_checked_at", "2026-10-28T05:08:24"),
    ],
)
def test_corrupt_metadata_values_trigger_recovery(tmp_path: Path, field: str, value: str) -> None:
    paths = Paths.create(tmp_path / ".local")
    manager = LocalProfileManager(paths)
    profile = manager.create_profile("original", "100000000000009")
    metadata = paths.profiles / profile.profile_id / "profile.json"
    data = json.loads(metadata.read_text(encoding="utf-8"))
    data[field] = value
    metadata.write_text(json.dumps(data), encoding="utf-8")

    recovered = manager.read_profile(profile.profile_id)

    assert recovered.name == profile.profile_id
    assert recovered.facebook_account_id is None
    assert recovered.last_checked_at is None
