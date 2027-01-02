"""The settings file: where the data lives, which browser to use and the crawl limits."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from fbcrawler.core.config.paths import Paths

SETTINGS_FILE = "settings.json"


class SettingsError(Exception):
    """The settings file cannot be read; it is left as it is."""


@dataclass(frozen=True)
class CrawlLimits:
    max_posts: int = 50
    max_scrolls: int = 50
    max_comments_per_post: int = 100
    comment_posts: int = 20
    step_seconds: int = 900

    def __post_init__(self) -> None:
        for name in ("max_posts", "max_scrolls", "max_comments_per_post", "step_seconds"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} phải từ 1 trở lên")
        if self.comment_posts < 0:
            raise ValueError("comment_posts không được âm")


@dataclass(frozen=True)
class AppSettings:
    database_url: str
    browser_path: str | None = None
    headed_crawl: bool = False
    limits: CrawlLimits = field(default_factory=CrawlLimits)
    log_days: int = 90
    tested_browser: str | None = None  # the path that last opened in the browser test
    next_database: str | None = None  # the file to move the data to at the next start
    next_database_exists: bool = False  # use the file already there instead of copying
    max_browsers: int = 2  # browsers open at once

    def __post_init__(self) -> None:
        if not 1 <= self.log_days <= 3650:
            raise ValueError("log_days phải từ 1 đến 3650")
        if not 1 <= self.max_browsers <= 10:
            raise ValueError("max_browsers phải từ 1 đến 10")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _retrying[T](action: Callable[[], T]) -> T:
    """Run `action`, trying a `PermissionError` 10 times, 50 ms apart.

    On Windows a file another process is reading cannot be replaced.
    """
    for _ in range(9):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


class SettingsStore:
    """Reads and writes the settings file under the base folder."""

    def __init__(self, paths: Paths) -> None:
        self._paths = paths
        self._file = paths.base / SETTINGS_FILE

    def default(self) -> AppSettings:
        return AppSettings(database_url=f"sqlite:///{self._paths.base / 'fbcrawler.db'}")

    def load(self) -> AppSettings:
        if not self._file.exists():
            return self.default()
        damaged = SettingsError(f"File cấu hình {self._file} bị hỏng; hãy sửa hoặc xóa file này.")
        try:
            raw = json.loads(_retrying(lambda: self._file.read_text(encoding="utf-8")))
            if not isinstance(raw, dict):
                raise damaged
            default = self.default()
            url = raw.get("database_url", default.database_url)
            browser = raw.get("browser_path")
            headed = raw.get("headed_crawl", False)
            limits = raw.get("limits", {})
            log_days = raw.get("log_days", 90)
            tested = raw.get("tested_browser")
            following = raw.get("next_database")
            exists = raw.get("next_database_exists", False)
            browsers = raw.get("max_browsers", 2)
            if (
                not isinstance(url, str)
                or not (browser is None or isinstance(browser, str))
                or not (tested is None or isinstance(tested, str))
                or not (following is None or isinstance(following, str))
                or not isinstance(exists, bool)
                or not isinstance(headed, bool)
                or not isinstance(limits, dict)
                or not _is_int(log_days)
                or not _is_int(browsers)
                or not all(_is_int(v) for v in limits.values())
            ):
                raise damaged
            return AppSettings(
                url,
                browser,
                headed,
                CrawlLimits(**limits),
                log_days,
                tested,
                following,
                exists,
                browsers,
            )
        except SettingsError:
            raise
        except (OSError, ValueError, TypeError):
            # Never carry the content in the message: it may hold a connection string.
            raise damaged from None

    def save(self, settings: AppSettings) -> None:
        data = json.dumps(asdict(settings), ensure_ascii=False, indent=2)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        temp = self._file.with_suffix(".tmp")
        try:
            temp.write_text(data, encoding="utf-8")
            _retrying(lambda: os.replace(temp, self._file))
        finally:
            temp.unlink(missing_ok=True)
