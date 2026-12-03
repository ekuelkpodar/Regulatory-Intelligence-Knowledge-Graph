#!/usr/bin/env python3
"""Mint canonical IDs for seed entities and write the legacy-ID map.

    data/canonical/entity_registry.csv   append-only registry (source of truth for minted IDs)
    data/canonical/legacy_id_map.csv     v0.1 label-hash ID -> canonical ID (+ CFR pointer where the
                                         seed reference parses as an unambiguous CFR citation)

Existing registry rows are never rewritten: re-running only appends entities that
are new. A CFR pointer here is a *part-level pointer copied from the seed*; it is
not a verified provision link and carries the seed's own review status.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build  # noqa: E402
from regkg import ids  # noqa: E402
from regkg.registry import EntityRegistry  # noqa: E402

MAP_FIELDS = ["legacy_id", "entity_type", "label", "canonical_id", "cfr_pointer", "pointer_precision", "note"]


def build_map(data_dir: Path, out_dir: Path) -> dict:
    rows = build.read_seed(data_dir / "seed.psv")
    nodes, _edges = build.build_graph(rows, build.read_catalog(data_dir / "sources.csv"))
    reference = {r["instrument"]: r["reference"] for r in rows}
    registry_path = out_dir / "entity_registry.csv"
    registry = EntityRegistry.load(registry_path)
    records, pointers = [], 0
    for node in nodes:
        # Source nodes are keyed by URL in the seed; label is a display name only.
        key = node["properties"].get("url", node["label"]) if node["type"] == "Source" else node["label"]
        cid = registry.mint(node["type"], "us", key, note="minted from v0.1 seed")
        registry.add_legacy(cid, node["id"], note="v0.1 label-hash identifier")
        pointer, precision, note = "", "", ""
        if node["type"] == "Instrument":
            try:
                parsed = ids.parse_cfr_citation(reference[node["label"]])
                pointer, precision = parsed["id"], parsed["kind"]
                note = "seed pointer, unverified at provision level"
                pointers += 1
            except ids.IdentifierError:
                note = f"reference {reference[node['label']]!r} is not a plain CFR citation; no pointer derived"
        records.append({"legacy_id": node["id"], "entity_type": node["type"], "label": node["label"],
                        "canonical_id": cid, "cfr_pointer": pointer, "pointer_precision": precision, "note": note})
    registry.save(registry_path)
    with (out_dir / "legacy_id_map.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MAP_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    return {"entities": len(records), "instrument_cfr_pointers": pointers,
            "distinct_canonical_ids": len({r["canonical_id"] for r in records})}


if __name__ == "__main__":
    print(build_map(ROOT / "data", ROOT / "data" / "canonical"))
