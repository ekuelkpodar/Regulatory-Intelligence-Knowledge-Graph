#!/usr/bin/env python3
"""Stage Federal Register publication metadata (resumable; metadata only, all unreviewed).

    python scripts/fetch_federal_register.py --start 2026-11-01 --end 2026-11-30 --max-pages 30

Re-running the same command resumes from the checkpoint. The exit code is 0 only
when the range is completely staged; an incomplete run exits 2 and says why.
This does not ingest legal text, infer industry mappings or modify the curated graph.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from regkg.ingest.federal_register import FederalRegisterStager, TYPE_CODES, WINDOW_DAYS  # noqa: E402


def main(argv=None, client=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="first publication date, YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="last publication date, YYYY-MM-DD")
    parser.add_argument("--max-pages", type=int, default=30, help="page budget for this run")
    parser.add_argument("--per-page", type=int, default=200)
    parser.add_argument("--types", nargs="+", default=["RULE", "PRORULE"], choices=TYPE_CODES)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "staged")
    parser.add_argument("--cfr-title", type=int, help="with --cfr-part: only documents listed under this CFR part")
    parser.add_argument("--cfr-part")
    parser.add_argument("--window-days", type=int, default=WINDOW_DAYS, help="days per query window")
    args = parser.parse_args(argv)
    if (args.cfr_title is None) != (args.cfr_part is None):
        parser.error("--cfr-title and --cfr-part go together")
    cfr = (args.cfr_title, args.cfr_part) if args.cfr_part else None
    stager = FederalRegisterStager(args.out, client=client)
    report = stager.stage(args.start, args.end, types=args.types, per_page=args.per_page, max_pages=args.max_pages,
                          cfr=cfr, window_days=args.window_days)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["completeness"] == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
