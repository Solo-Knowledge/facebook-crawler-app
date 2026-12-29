"""Write the API description to web/openapi.json; needs no services and no data folder."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import cast

from fbcrawler.api.app import create_app
from fbcrawler.api.services import Services

DEFAULT = Path(__file__).resolve().parents[1] / "web" / "openapi.json"


def render() -> str:
    # The description is built from the routes alone, so no service is made.
    app = create_app(cast("Services", None), token="unused", web_dir=None)
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    target = Path(argv[0]) if argv else DEFAULT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(), encoding="utf-8", newline="\n")
    print(f"Đã ghi {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
