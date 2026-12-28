"""Module entrypoint for python -m fbcli."""

from __future__ import annotations

import sys

from fbcli.cli.app import main

if __name__ == "__main__":
    sys.exit(main())
