"""The daily log file: start, stop and prune."""

from __future__ import annotations

import logging
import logging.handlers
import re
from datetime import datetime
from pathlib import Path

from fbcrawler.core.config.redaction import RedactionFilter

LOG_FILE = "app.log"
WORKER_LOG = "worker.log"
# The numbered names (app.log.1) were left behind by the trial build.
_ROTATED = re.compile(r"^(?:app|worker)\.log\.(\d{4}-\d{2}-\d{2}|\d+)$")
_LOGGERS = ("fbcrawler", "uvicorn")


def prune_logs(folder: Path, days: int, now: datetime) -> int:
    """Delete rotated logs not written for more than `days` days; returns how many."""
    limit = now.timestamp() - days * 86400
    removed = 0
    try:
        files = list(folder.iterdir())
    except OSError:
        return 0
    for file in files:
        if not _ROTATED.match(file.name):
            continue
        try:
            if file.is_file() and not file.is_symlink() and file.stat().st_mtime < limit:
                file.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def start_logging(folder: Path, days: int, name: str = LOG_FILE) -> logging.Handler:
    folder.mkdir(parents=True, exist_ok=True)
    prune_logs(folder, days, datetime.now().astimezone())
    handler = logging.handlers.TimedRotatingFileHandler(
        folder / name, when="midnight", backupCount=days, encoding="utf-8"
    )
    handler.addFilter(RedactionFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for logger_name in _LOGGERS:
        logger = logging.getLogger(logger_name)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return handler


def stop_logging(handler: logging.Handler) -> None:
    for logger_name in _LOGGERS:
        logging.getLogger(logger_name).removeHandler(handler)
    handler.close()
