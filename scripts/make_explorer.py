#!/usr/bin/env python3
"""Rebuild explorer.html (offline, read-only) from data/seed.psv."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path(__file__).resolve().parent / "explorer_template.html"


def render(rows: list[dict]) -> str:
    release = date.fromisoformat(build.RELEASE_DATE)
    values = {
        # "</" must not appear inside the inline <script>; the seed has none, so
        # the escape is a no-op there and the output stays byte-identical.
        "__ROWS__": json.dumps(rows).replace("</", "<\\/"),
        "__INDUSTRIES__": str(len({r["industry"] for r in rows})),
        "__AUTHORITIES__": str(len({r["authority"] for r in rows})),
        "__INSTRUMENTS__": str(len({r["instrument"] for r in rows})),
        "__MAPPINGS__": str(len(rows)),
        "__RELEASE_DATE__": release.strftime("%d %B %Y"),
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    for placeholder, value in values.items():
        if html.count(placeholder) != 1:
            raise ValueError(f"template must contain {placeholder} exactly once")
        html = html.replace(placeholder, value)
    return html


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, default=ROOT / "data" / "seed.psv")
    parser.add_argument("--out", type=Path, default=ROOT / "explorer.html")
    args = parser.parse_args()
    html = render(build.read_seed(args.seed))
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        handle.write(html)
    print(f"wrote {args.out} ({len(html)} characters)")


if __name__ == "__main__":
    main()
