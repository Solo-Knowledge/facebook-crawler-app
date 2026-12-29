"""Entry point of `python -m fbcrawler.probe` and of the packaged program."""

import os
import sys

from fbcrawler.probe.cli import main


def use_bundled_browser() -> None:
    """Make the packaged program use the Chromium it ships with, whatever the server sets."""
    if getattr(sys, "frozen", False):
        # "0" means the folder inside the Playwright package. Playwright only fills it in
        # when the variable is unset.
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "0"


if __name__ == "__main__":
    use_bundled_browser()
    raise SystemExit(main())
