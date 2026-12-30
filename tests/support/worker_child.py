"""A worker process on the fake Facebook: `python -m tests.support.worker_child --data DIR`.

With FBC_CHILD_HANG=1 it hangs after it has saved its first post, so a test can kill it there.
"""

from __future__ import annotations

import asyncio
import os
import platform
import sys
from typing import Any

import pytest

from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.worker.main import run
from tests.support.site import default_site, give_site_to_browsers


def hang_after_first_post(monkeypatch: pytest.MonkeyPatch) -> None:
    real = ContentRepository.ingest_post
    saved = 0

    async def ingest(self: ContentRepository, *args: Any, **kwargs: Any) -> Any:
        nonlocal saved
        result = await real(self, *args, **kwargs)
        saved += 1
        if saved == 1:
            await asyncio.sleep(3600)
        return result

    monkeypatch.setattr(ContentRepository, "ingest_post", ingest)


def main() -> int:
    monkeypatch = pytest.MonkeyPatch()
    give_site_to_browsers(default_site(), monkeypatch)
    # The sessions of the test were made on this device name (see `tests.browser.test_session_service`).
    monkeypatch.setattr(platform, "node", lambda: "device-1")
    if os.environ.get("FBC_CHILD_HANG") == "1":
        hang_after_first_post(monkeypatch)
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
