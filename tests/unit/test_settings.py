"""Settings file: defaults, round trip, damage and limits."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, CrawlLimits, SettingsError, SettingsStore


def test_missing_file_gives_defaults_with_database_under_base(tmp_path: Path) -> None:
    settings = SettingsStore(Paths.create(tmp_path)).load()
    assert settings.database_url == f"sqlite:///{tmp_path / 'fbcrawler.db'}"
    assert settings.browser_path is None
    assert settings.headed_crawl is False
    assert settings.limits == CrawlLimits(50, 50, 100, 20, 900)


def test_save_then_load_is_the_same(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    settings = AppSettings(
        database_url="sqlite:///x.db",
        browser_path="/opt/browser",
        headed_crawl=True,
        limits=CrawlLimits(1, 2, 3, 0, 5),
    )
    store.save(settings)
    assert store.load() == settings


def test_damaged_file_raises_and_is_left_alone(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    store = SettingsStore(paths)
    store.save(AppSettings(database_url="sqlite:///x.db"))
    file = next(tmp_path.glob("*.json"))
    file.write_text("{not json", encoding="utf-8")
    with pytest.raises(SettingsError):
        store.load()
    assert file.read_text(encoding="utf-8") == "{not json"


def test_wrong_types_are_damage(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    store.save(AppSettings(database_url="sqlite:///x.db"))
    file = next(tmp_path.glob("*.json"))
    file.write_text('{"database_url": 3}', encoding="utf-8")
    with pytest.raises(SettingsError):
        store.load()


@pytest.mark.parametrize(
    "field", ["max_posts", "max_scrolls", "max_comments_per_post", "step_seconds"]
)
def test_limit_of_zero_is_rejected(field: str) -> None:
    with pytest.raises(ValueError):
        CrawlLimits(**{field: 0})


def test_comment_posts_may_be_zero_but_not_negative() -> None:
    assert CrawlLimits(comment_posts=0).comment_posts == 0
    with pytest.raises(ValueError):
        CrawlLimits(comment_posts=-1)


def test_saving_invalid_file_content_keeps_no_temp_files(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    store.save(AppSettings(database_url="sqlite:///x.db"))
    assert [p.suffix for p in tmp_path.iterdir()] == [".json"]


def test_tested_browser_is_saved_and_older_files_load_as_none(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    store.save(AppSettings(database_url="sqlite:///x.db", tested_browser="/opt/browser"))
    assert store.load().tested_browser == "/opt/browser"
    file = next(tmp_path.glob("*.json"))
    file.write_text('{"database_url": "sqlite:///x.db"}', encoding="utf-8")
    assert store.load().tested_browser is None
    file.write_text('{"database_url": "sqlite:///x.db", "tested_browser": 3}', encoding="utf-8")
    with pytest.raises(SettingsError):
        store.load()


def test_settings_without_max_browsers_mean_two(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text('{"database_url": "sqlite:///x.db"}', encoding="utf-8")
    assert SettingsStore(Paths.create(tmp_path)).load().max_browsers == 2


@pytest.mark.parametrize("value", [0, 11])
def test_max_browsers_out_of_range_is_refused(tmp_path: Path, value: int) -> None:
    with pytest.raises(ValueError, match="max_browsers phải từ 1 đến 10"):
        AppSettings(database_url="sqlite:///x.db", max_browsers=value)
    (tmp_path / "settings.json").write_text(f'{{"max_browsers": {value}}}', encoding="utf-8")
    with pytest.raises(SettingsError):
        SettingsStore(Paths.create(tmp_path)).load()


def test_save_waits_for_a_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = os.replace
    failures = [PermissionError(), PermissionError()]

    def flaky(src: Any, dst: Any) -> None:
        if failures:
            raise failures.pop()
        real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    store = SettingsStore(Paths.create(tmp_path))
    store.save(AppSettings(database_url="sqlite:///x.db", max_browsers=4))
    assert store.load().max_browsers == 4
    assert not failures
