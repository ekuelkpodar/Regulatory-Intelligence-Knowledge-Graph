#!/usr/bin/env python3
"""Filter the curated seed mappings (potential applicability, not legal determinations)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

FILTERS = ["industry", "authority", "instrument", "kind", "reference", "risk", "review_status"]


def select(rows: list[dict], **filters: str) -> list[dict]:
    """Case-insensitive substring match on every supplied field."""
    out = []
    for row in rows:
        if all(value.lower() in row[field].lower() for field, value in filters.items() if value):
            out.append(row)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in FILTERS:
        parser.add_argument(f"--{field.replace('_', '-')}", default="")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    parser.add_argument("--seed", type=Path, default=build.ROOT / "data" / "seed.psv")
    args = parser.parse_args()
    rows = select(build.read_seed(args.seed), **{f: getattr(args, f) for f in FILTERS})
    if args.json:
        print(json.dumps(rows, indent=2))
        return
    for row in rows:
        print(f"{row['industry']} -> potentially subject to -> {row['reference']} "
              f"({row['instrument']}; {row['kind']}; {row['authority']})")
        print(f"  scope:      {row['applicability']}")
        print(f"  summary:    {row['obligation_summary']}  [seed summary, not a verified duty]")
        print(f"  risk:       {row['risk']}  [analyst inference]")
        print(f"  evidence:   {row['evidence']}  [analyst suggestion]")
        print(f"  status:     {row['review_status']}")
        print(f"  source:     {row['source_url']}")
    print(f"{len(rows)} matching industry-instrument mappings. Potential applicability only; not legal advice.")


if __name__ == "__main__":
    main()
