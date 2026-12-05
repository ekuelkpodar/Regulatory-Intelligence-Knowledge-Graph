"""The explorer as a folder of pages: a home page and one page per part.

One page stops being practical once the store holds many parts, because the page carries every observed version
of every section. Here each part gets its own self-contained page (the same template as the one-page explorer,
holding that part alone) and the home page holds no provision text: counts, the list of parts, a citation and
heading index, and the Industries view. Pages reach each other through plain relative links; none loads anything.

Like every projection this holds nothing the store does not, shows approved assertions only, and gives unapproved
ones as bare counts. The folder contains provision text, so it belongs under ``var/``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import explorer

HOME = "index.html"
PART_DIR = "part"
_STEM = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def page_stem(part_id: str) -> str:
    """'/us/cfr/t21/pt820' -> 'us-cfr-t21-pt820'. Refuses anything that would not be a plain file name."""
    stem = part_id.strip("/").replace("/", "-")
    if not _STEM.match(stem):
        raise ValueError(f"part ID {part_id!r} does not give a plain page name")
    return stem


def _write(path: Path, data: dict) -> int:
    html = explorer.TEMPLATE.replace("__DATA__", explorer.embed(data), 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(html)
    return len(html.encode("utf-8"))


def build(store, workflow, out_dir, industries: dict = None) -> dict:
    """Write the home page and a page per part into ``out_dir``. Returns what was written, without any text."""
    out_dir = Path(out_dir)
    approved, pending, approved_total, queued_total = explorer._assertion_maps(workflow)
    known = explorer.known_citations(store)
    rows = explorer.part_rows(store)
    stems = {row["id"]: page_stem(row["id"]) for row in rows}
    if len(set(stems.values())) != len(stems):
        raise ValueError("two parts would share a page name")
    part_of = {r[0]: r[1] for r in store.con.execute(
        "SELECT id, parent_id FROM provisions WHERE kind IN ('section','appendix')")}
    view = explorer.industry_view(industries) if industries else None
    selected_by = {}
    for profile in (view or {}).get("industries", []):
        for item in profile["slices"]:
            selected_by.setdefault(item["target_id"], []).append({"industry_id": profile["industry_id"], "name": profile["name"]})

    # first pass: every part's record is built once, its page data kept until the summaries of all parts are known
    summaries, index, pages, versions = [], [], [], 0
    for position, row in enumerate(rows):
        record = explorer.part_record(store, row, known, approved, pending)
        for section in record["sections"]:
            for cite in section["cites"]:
                home = part_of.get(cite["target_id"])
                if home in stems and home != row["id"]:
                    cite["page"] = stems[home] + ".html"            # a sibling page, relative to this one
            index.append([section["id"], section["citation"], section["heading"], position])
        shown = sum(1 for s in record["sections"] if s["shown_in_latest_snapshot"])
        part_versions = len({v["id"] for s in record["sections"] for v in s["versions"]})
        versions += part_versions
        summaries.append({
            "id": row["id"], "citation": row["citation"], "stem": stems[row["id"]], "sections": len(record["sections"]),
            "shown": shown, "several_versions": sum(1 for s in record["sections"] if len(s["versions"]) > 1),
            "snapshots": len(record["snapshots"]),
            "first_snapshot": record["snapshots"][0] if record["snapshots"] else None,
            "last_snapshot": record["snapshots"][-1] if record["snapshots"] else None})
        counts = {"parts": 1, "sections": len(record["sections"]), "versions": part_versions,
                  "approved_assertions": sum(len(s["approved_assertions"]) for s in record["sections"]),
                  "unapproved_assertions": sum(s["unapproved_assertion_count"] for s in record["sections"])}
        # written straight away with a placeholder for the list of parts, so that only one part's text is in memory
        pages.append((row["id"], out_dir / PART_DIR / (stems[row["id"]] + ".html.partial"), counts))
        data = {"notice": explorer.NOTICE, "parts": [record], "counts": counts, "industries": None, "site": "__SITE__"}
        pages[-1][1].parent.mkdir(parents=True, exist_ok=True)
        pages[-1][1].write_text(explorer.embed(data), encoding="utf-8", newline="")

    def listing(prefix):
        return [dict({k: v for k, v in s.items() if k != "stem"}, page=prefix + s["stem"] + ".html") for s in summaries]

    written = []
    for part_id, partial, counts in pages:
        site = {"here": part_id, "home": "../" + HOME, "has_industries": bool(view), "parts": listing(""),
                "selected_by": selected_by.get(part_id, [])}
        body = partial.read_text(encoding="utf-8").replace('"site": "__SITE__"', '"site": ' + explorer.embed(site), 1)
        final = partial.with_suffix("")                              # drops ".partial"
        html = explorer.TEMPLATE.replace("__DATA__", body, 1)
        final.write_text(html, encoding="utf-8", newline="")
        partial.unlink()
        written.append({"part_id": part_id, "path": f"{PART_DIR}/{final.name}", "bytes": len(html.encode("utf-8")),
                        "sections": counts["sections"]})

    home_counts = {"parts": len(rows), "sections": len(index), "versions": versions,
                   "approved_assertions": approved_total, "unapproved_assertions": queued_total,
                   "industries": len(industries["industries"]) if industries else None}
    home = {"notice": explorer.NOTICE, "parts": [], "counts": home_counts, "industries": view,
            "site": {"here": None, "home": HOME, "has_industries": bool(view), "parts": listing(PART_DIR + "/"),
                     "index": index}}
    home_bytes = _write(out_dir / HOME, home)
    report = dict(home_counts, out=str(out_dir), pages=1 + len(written), home_bytes=home_bytes,
                  largest_page=max(written, key=lambda w: w["bytes"]) if written else None,
                  total_bytes=home_bytes + sum(w["bytes"] for w in written), contains_provision_text=True,
                  part_pages=written)
    (out_dir / "site.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return report
