"""Offline explorer over the canonical store: one self-contained HTML file.

A projection like the others: everything in it is read from the canonical store,
it is rebuilt rather than edited, and identical stores give identical files.
It shows provisions as observed (text, version history, differences, change-log
rows, cross-references) and *approved* assertions. Unapproved assertions appear
only as a count per section, never with their content.

The page embeds provision text, so it is written to the working directory and
is not committed. Text from sources is untrusted: it travels as JSON inside a
script element (with ``<`` escaped) and reaches the page through ``textContent``
only. The page loads nothing from the network and its policy forbids it.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

from . import citations, reconcile

NOTICE = ("Research prototype. This page shows what ingested eCFR snapshots contained on the dates they were taken. "
          "Observation dates are not effective dates. It is not legal advice and not a statement of the law in force.")


def _line_diff(old: dict, new: dict) -> list:
    """Line-level difference between two versions as [tag, line] pairs; tag is ' ', '-' or '+'."""
    a = (old["heading"] + "\n" + old["text"]).split("\n")
    b = (new["heading"] + "\n" + new["text"]).split("\n")
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [[" ", line] for line in a[i1:i2]]
        else:
            out += [["-", line] for line in a[i1:i2]] + [["+", line] for line in b[j1:j2]]
    return out


def _assertion_maps(workflow):
    """Approved assertions by the provision they are shown under, and a bare count of unapproved ones per provision."""
    approved, pending = {}, {}
    def shown_under(item):
        # a claim about an amending document is shown with the provisions it amends or dates, not with the document
        if not item["document_evidence"]:
            return [item["subject"]]
        applies = item["scope"].get("applies_to")
        return [item["object"]] if item["predicate"] == "AMENDS" else (applies if isinstance(applies, list) else [])

    all_approved = workflow.approved()
    for item in all_approved:
        number = item["scope"].get("document_number")
        entry = {
            "id": item["id"], "predicate": item["predicate"],
            "object": (item["object"] if not item["document_evidence"] else
                       f"Federal Register document {number}" if item["predicate"] == "AMENDS" else
                       f"{item['object']} (Federal Register document {number})"),
            "quote": item["quote"] or "\n[...]\n".join(e["quote"] for e in item["document_evidence"]) or None,
            "grounded_in": item["provision_version_id"], "source_legal_status": item["source_legal_status"],
            "stale_grounding": item["stale_grounding"], "validity_known": item["validity_known"]}
        for target in shown_under(item):
            approved.setdefault(target, []).append(entry)
    queued = workflow.queue()
    for item in queued:
        for target in shown_under(item):
            pending[target] = pending.get(target, 0) + 1
    return approved, pending, len(all_approved), len(queued)


def part_rows(store):
    return store.con.execute("SELECT id, citation, title FROM provisions WHERE kind='part' ORDER BY id").fetchall()


def title_names(store, rows) -> dict:
    """The name of each title that has a part here, as the source's list of titles gives it. A title no list names is left out."""
    out = {}
    for number in sorted({row["title"] for row in rows}, key=int):
        name = store.title_name(number)
        if name:
            out[number] = name
    return out


def part_record(store, part, known, approved, pending) -> dict:
    """One part as the page shows it: every section with each observed version of its text."""
    snapshots = [r[0] for r in store.con.execute(
        "SELECT DISTINCT snapshot_date FROM snapshot_coverage WHERE part_id=? ORDER BY 1", (part["id"],))]
    events = [{k: e[k] for k in ("amendment_date", "issue_date", "unit_type", "identifier", "name", "substantive",
                                 "removed", "provision_id")}
              for e in reconcile.change_events(store, part["id"])]
    sections = []
    rows = store.con.execute("SELECT id, citation FROM provisions WHERE parent_id=? AND kind IN ('section','appendix') "
                              "ORDER BY kind DESC, id",
                             (part["id"],)).fetchall()
    # sections in citation order, then appendices by designation
    for sec in sorted(rows, key=lambda r: ("/app/" in r["id"], citations.section_key(r["id"]) or (0, "", 0, ""), r["id"])):
        history, versions, previous = store.history(sec["id"]), [], None
        for entry in history:
            if entry["version_id"] is None:
                previous = None if entry["state"] == "absent" else previous
                continue
            version = store.get_version(entry["version_id"])
            versions.append({
                "id": version["id"], "heading": version["heading"], "text": version["text"],
                "text_sha256": version["text_sha256"], "hierarchy_reliable": version["hierarchy_reliable"],
                "first_observed": entry["first_observed"], "last_observed": entry["last_observed"],
                "diff_from_previous": _line_diff(previous, version) if previous else None})
            previous = version
        latest = history[-1] if history else None
        shown = bool(latest and latest["state"] == "present" and snapshots and latest["last_observed"] == snapshots[-1])
        cites = []
        if shown:
            seen = {}
            for ref in citations.for_version(store, latest["version_id"]):
                seen.setdefault(ref["target_id"], {"target_id": ref["target_id"], "in_corpus": ref["in_corpus"],
                                                   "citation": known.get(ref["target_id"]), "kind": ref["kind"]})
            cites = [seen[k] for k in sorted(seen)]
        sections.append({
            "id": sec["id"], "citation": sec["citation"],
            "heading": versions[-1]["heading"] if versions else "", "shown_in_latest_snapshot": shown,
            "history": [{k: e[k] for k in ("state", "version_id", "first_observed", "last_observed")} for e in history],
            "versions": versions, "cites": cites, "approved_assertions": approved.get(sec["id"], []),
            "unapproved_assertion_count": pending.get(sec["id"], 0)})
    return {"id": part["id"], "citation": part["citation"], "heading": store.part_heading(part["id"]), "snapshots": snapshots,
            "change_events": events, "sections": sections}


def known_citations(store) -> dict:
    return {r[0]: r[1] for r in store.con.execute("SELECT id, citation FROM provisions")}


def collect(store, workflow) -> dict:
    """Everything the page shows, as plain data in a stable order."""
    approved, pending, approved_total, queued_total = _assertion_maps(workflow)
    known = known_citations(store)
    rows = part_rows(store)
    parts = [part_record(store, part, known, approved, pending) for part in rows]
    return {"notice": NOTICE, "parts": parts, "titles": title_names(store, rows),
            "counts": {"parts": len(parts), "sections": sum(len(p["sections"]) for p in parts),
                       "versions": len({v["id"] for p in parts for s in p["sections"] for v in s["versions"]}),
                       "approved_assertions": approved_total, "unapproved_assertions": queued_total}}


def embed(data: dict) -> str:
    """JSON that is safe inside a script element whatever the text contains."""
    return (json.dumps(data, sort_keys=True, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


INDUSTRY_NOTICE = ("An industry profile is a discovery scope: a list of places to look. It does not say that any provision "
                   "applies to a company in the industry, and a held part has not been reviewed. Only explicitly selected "
                   "federal parts are counted; state, tribal, territorial and local law is not covered.")


def industry_view(report: dict) -> dict:
    """The coverage report cut down for the page. Assertions leave as two bare counts per target: approved, and not."""
    def slice_view(item):
        counts = item["assertions"]
        return {"target_id": item["target_id"], "citation": item["citation"], "state": item["state"], "level": item["level"],
                "target_status": item["target_status"], "shared_with": item["shared_with"],
                "sections": item["sections"], "snapshots": item["snapshots"], "missing_files": item["missing_files"],
                "approved_assertions": None if counts is None else counts.get("approved", 0),
                "unapproved_assertions": None if counts is None else sum(n for k, n in counts.items() if k != "approved")}
    keep = ("industry_id", "canonical_id", "name", "rank", "ecosystems", "state_primary", "legacy_aliases", "authorities",
            "regulatory_themes", "required_facts", "naics_candidates", "targets", "unresolved_targets", "jurisdiction",
            "maturity")
    return {"notice": INDUSTRY_NOTICE, "taxonomy_version": report["taxonomy_version"], "levels": report["levels"],
            "totals": {k: report["totals"][k] for k in ("industries", "industries_with_no_part_level_target",
                                                         "industries_with_a_held_target", "unique_targets",
                                                         "unique_targets_complete", "unique_targets_partial",
                                                         "unresolved_targets")},
            "industries": [dict({k: i[k] for k in keep}, slices=[slice_view(x) for x in i["slices"]])
                           for i in report["industries"]]}


def build(store, workflow, out_path, industries: dict = None) -> dict:
    data = collect(store, workflow)
    data["industries"] = industry_view(industries) if industries else None
    data["counts"]["industries"] = len(industries["industries"]) if industries else None
    html = TEMPLATE.replace("__DATA__", embed(data), 1)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(html)
    return dict(data["counts"], path=str(out_path), characters=len(html), contains_provision_text=True)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>RegKG canonical explorer</title>
<style>
:root {
  --bg:#f5f6f8; --surface:#ffffff; --raised:#fafbfc; --ink:#0f172a; --ink-2:#334155; --muted:#64748b; --line:#e2e6ec; --line-2:#cbd2dc;
  --accent:#2f55d4; --accent-ink:#2445b3; --accent-soft:#ebf0fe;
  --bar:#0f1a33; --bar-ink:#f4f6fb; --bar-muted:#aab5d0; --bar-field:rgba(255,255,255,.09); --bar-edge:rgba(255,255,255,.17); --bar-hover:rgba(255,255,255,.1); --ok:#0f7b54; --ok-soft:#e5f6ee; --warn:#8a5a00; --warn-soft:#fff6dd; --warn-line:#f0dc9b;
  --bad:#b3261e; --bad-soft:#fdecea; --add:#e3f6ea; --add-ink:#0b5d3f; --del:#fde8e6; --del-ink:#8f1d17; --mark:#ffe58a;
  --shadow:0 1px 2px rgba(16,24,40,.05), 0 1px 3px rgba(16,24,40,.06); --shadow-lg:0 8px 24px rgba(16,24,40,.08);
  --sans:system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --serif:"Iowan Old Style", "Charter", "Source Serif Pro", Georgia, Cambria, serif;
  --mono:ui-monospace, "SF Mono", Menlo, Consolas, monospace;
}
:root[data-theme="dark"] {
  --bg:#0d1117; --surface:#151b23; --raised:#1a212b; --ink:#e8ecf2; --ink-2:#c5ccd6; --muted:#8b96a5; --line:#262f3b; --line-2:#364150;
  --accent:#8fa0ff; --accent-ink:#b3bfff; --accent-soft:#1d2447; --bar:#0a0f18; --ok:#5fd0a2; --ok-soft:#112e24; --warn:#f2cd6b; --warn-soft:#2e2609; --warn-line:#57470f;
  --bad:#ff8a80; --bad-soft:#3a1614; --add:#0f2f22; --add-ink:#8be0b9; --del:#3b1614; --del-ink:#ffaaa2; --mark:#6b5600;
  --shadow:0 1px 2px rgba(0,0,0,.4); --shadow-lg:0 8px 24px rgba(0,0,0,.45);
}
* { box-sizing:border-box; }
html, body { height:100%; }
body { margin:0; font:14.5px/1.55 var(--sans); text-rendering:optimizeLegibility; color:var(--ink); background:var(--bg); display:flex; flex-direction:column; -webkit-font-smoothing:antialiased; }
button, input, select { font:inherit; color:inherit; }
button { cursor:pointer; }
:focus-visible { outline:2px solid var(--accent); outline-offset:2px; border-radius:6px; }
.skip { position:absolute; left:-999px; top:8px; background:var(--surface); padding:8px 12px; border-radius:8px; z-index:10; }
.skip:focus { left:8px; }
code, .mono { font-family:var(--mono); font-size:12px; }

/* top bar */
.top { display:flex; align-items:center; gap:16px; padding:10px 20px; background:var(--bar); color:var(--bar-ink); border-bottom:1px solid var(--bar-edge); }
.top :focus-visible { outline-color:#fff; }
.brand { display:flex; align-items:center; gap:10px; background:none; border:0; padding:4px 6px; border-radius:8px; text-align:left; }
.brand:hover { background:var(--bar-hover); }
.logo { width:30px; height:30px; border-radius:8px; background:linear-gradient(135deg, #3b4fd8, #7a5af5 60%, #19b3a6); position:relative; flex:none; box-shadow:var(--shadow); }
.logo::before, .logo::after { content:""; position:absolute; left:8px; right:8px; height:2.5px; border-radius:2px; background:#fff; }
.logo::before { top:10px; box-shadow:0 5px 0 rgba(255,255,255,.75); } .logo::after { top:20px; right:14px; opacity:.55; }
.brand b { display:block; font-size:15px; letter-spacing:-.01em; line-height:1.2; }
.brand span { display:block; font-size:12px; color:var(--bar-muted); line-height:1.2; }
.search { flex:1; max-width:640px; position:relative; margin:0 auto; }
.search input { width:100%; padding:9px 44px 9px 36px; border:1px solid var(--bar-edge); border-radius:10px; background:var(--bar-field); color:var(--bar-ink); }
.search input::placeholder { color:var(--bar-muted); opacity:1; }
.search input:focus { background:var(--surface); color:var(--ink); border-color:var(--accent); outline:3px solid rgba(143,160,255,.45); outline-offset:0; }
.search::before { content:""; position:absolute; left:13px; top:50%; width:11px; height:11px; margin-top:-8px; border:2px solid var(--bar-muted); border-radius:50%; z-index:1; }
.search::after { content:""; position:absolute; left:24px; top:50%; width:6px; height:2px; margin-top:4px; background:var(--bar-muted); transform:rotate(45deg); border-radius:2px; z-index:1; }
.search kbd { position:absolute; right:10px; top:50%; transform:translateY(-50%); font:11px var(--mono); color:var(--bar-muted); border:1px solid var(--bar-edge); border-radius:5px; padding:1px 6px; }
.ghost { background:none; border:1px solid var(--line-2); border-radius:9px; padding:7px 12px; color:var(--ink-2); white-space:nowrap; }
.ghost:hover { background:var(--bg); border-color:var(--muted); }
.top .ghost { border-color:var(--bar-edge); color:var(--bar-ink); } .top .ghost:hover { background:var(--bar-hover); border-color:var(--bar-muted); }
.notice { display:flex; gap:10px; align-items:flex-start; padding:7px 20px; background:var(--warn-soft); color:var(--warn); border-bottom:1px solid var(--warn-line); font-size:12.5px; }
.notice::before { content:"!"; flex:none; width:16px; height:16px; margin-top:1px; border-radius:50%; background:var(--warn); color:var(--warn-soft); font:700 11px/16px var(--sans); text-align:center; }

/* layout */
.shell { flex:1; min-height:0; display:grid; grid-template-columns:340px minmax(0, 1fr); }
aside { background:var(--surface); border-right:1px solid var(--line); display:flex; flex-direction:column; min-height:0; }
.controls { padding:14px 14px 10px; border-bottom:1px solid var(--line); display:grid; gap:10px; }
.field { display:grid; gap:4px; font-size:11.5px; font-weight:600; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); }
.field select { padding:8px 10px; border:1px solid var(--line-2); border-radius:9px; background:var(--surface); text-transform:none; letter-spacing:0; font-weight:400; font-size:14px; color:var(--ink); }
.check { display:flex; gap:8px; align-items:center; font-size:13px; color:var(--ink-2); }
.check input { width:15px; height:15px; accent-color:var(--accent); margin:0; }
.listmeta { font-size:12px; color:var(--muted); padding:8px 16px; border-bottom:1px solid var(--line); background:var(--raised); }
#list { overflow:auto; flex:1; padding:6px 8px 16px; }
.group { position:sticky; top:-6px; z-index:1; background:var(--surface); font-size:11.5px; font-weight:700; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); padding:12px 8px 6px; }
.sec { display:grid; grid-template-columns:1fr auto; gap:2px 8px; width:100%; text-align:left; background:none; border:0; border-radius:9px; padding:8px 10px; margin:1px 0; }
.sec:hover { background:var(--bg); }
.sec.on { background:var(--accent-soft); box-shadow:inset 3px 0 0 var(--accent); }
.sec .cite { font-weight:600; font-size:13.5px; } .sec.on .cite { color:var(--accent-ink); }
.sec .head { grid-column:1 / -1; font-size:12.5px; color:var(--muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.sec .snip { grid-column:1 / -1; font-size:12px; color:var(--ink-2); font-family:var(--serif); }
.sec.gone .cite { color:var(--muted); text-decoration:line-through; text-decoration-color:var(--line-2); }
.badges { display:flex; gap:4px; align-items:center; }
.pill { display:inline-flex; align-items:center; gap:5px; font-size:11.5px; line-height:1; padding:4px 8px; border-radius:999px; background:var(--bg); color:var(--ink-2); border:1px solid var(--line); white-space:nowrap; }
.pill.ok { background:var(--ok-soft); color:var(--ok); border-color:transparent; }
.pill.bad { background:var(--bad-soft); color:var(--bad); border-color:transparent; }
.pill.warn { background:var(--warn-soft); color:var(--warn); border-color:transparent; }
.pill.accent { background:var(--accent-soft); color:var(--accent-ink); border-color:transparent; }
.pill.dot::before { content:""; width:6px; height:6px; border-radius:50%; background:currentColor; }
.foot { padding:10px 16px; border-top:1px solid var(--line); font-size:11.5px; color:var(--muted); }
.listtoggle { display:none; width:100%; text-align:left; background:var(--surface); border:0; border-bottom:1px solid var(--line); padding:12px 16px; font-weight:600; color:var(--ink-2); }
.listtoggle::after { content:"+"; float:right; color:var(--muted); font-weight:400; } aside.open .listtoggle::after { content:"\2212"; }
mark { background:var(--mark); color:inherit; border-radius:2px; padding:0 1px; }

/* main */
main { overflow:auto; min-width:0; }
.wrap { max-width:1040px; margin:0 auto; padding:28px 32px 40px; }
h1 { font-size:26px; line-height:1.22; letter-spacing:-.022em; margin:0 0 8px; font-weight:680; }
h2 { font-size:13px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:32px 0 12px; }
.lead { color:var(--ink-2); margin:0 0 4px; max-width:70ch; }
.muted { color:var(--muted); } .small { font-size:12.5px; }
.eyebrow { font-size:12px; font-weight:600; letter-spacing:.05em; text-transform:uppercase; color:var(--accent-ink); margin-bottom:6px; }
.card { background:var(--surface); border:1px solid var(--line); border-radius:14px; box-shadow:var(--shadow); }
.stats { display:flex; flex-wrap:wrap; margin-top:22px; background:var(--surface); border:1px solid var(--line); border-radius:14px; box-shadow:var(--shadow); overflow:hidden; }
.stat { padding:16px 20px; flex:1 1 160px; }
.stats .stat { border:0; border-radius:0; box-shadow:1px 0 0 var(--line), 0 1px 0 var(--line); background:none; }
.stat .n { font-size:26px; font-weight:680; letter-spacing:-.02em; line-height:1.1; font-variant-numeric:tabular-nums; }
.hero { padding:30px 32px; background:linear-gradient(135deg, var(--surface) 55%, var(--accent-soft)); }
.hero h1 { font-size:32px; } .hero .lead { font-size:15.5px; }
.facts { display:flex; flex-wrap:wrap; gap:8px; margin-top:16px; }
.how { display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:12px; }
.how .card { padding:16px 18px; } .how b { display:block; margin-bottom:4px; } .how p { margin:0; font-size:13px; color:var(--ink-2); }
.how .num { display:inline-grid; place-items:center; width:22px; height:22px; border-radius:50%; background:var(--accent-soft); color:var(--accent-ink); font-size:12px; font-weight:700; margin-bottom:10px; }
.tgroup { display:flex; align-items:baseline; gap:10px; margin:26px 0 10px; font-size:16px; font-weight:650; letter-spacing:-.01em; }
.tgroup span { font-size:12.5px; font-weight:400; color:var(--muted); } .tgroup::after { content:""; flex:1; height:1px; background:var(--line); align-self:center; }
.crumbs { display:flex; flex-wrap:wrap; align-items:center; gap:6px; font-size:13px; color:var(--muted); margin-bottom:14px; }
.crumbs .sep { color:var(--line-2); } .crumbs .linkish { font-weight:550; }
.pager { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-top:28px; }
.pager .card { padding:12px 16px; text-align:left; display:grid; gap:2px; } .pager .card:hover { border-color:var(--accent); }
.pager .next { text-align:right; grid-column:2; } .pager small { font-size:11.5px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); font-weight:600; }
.pager b { color:var(--accent-ink); } .pager span { font-size:12.5px; color:var(--muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.about { margin-top:44px; padding-top:20px; border-top:1px solid var(--line); display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:16px 28px; font-size:12.5px; color:var(--muted); }
.about b { display:block; color:var(--ink-2); font-size:11.5px; letter-spacing:.06em; text-transform:uppercase; margin-bottom:4px; } .about p { margin:0; }
.stat .l { font-size:12.5px; color:var(--muted); margin-top:4px; }
.stat .s { font-size:11.5px; color:var(--muted); margin-top:2px; }
.parts { display:grid; grid-template-columns:repeat(auto-fill, minmax(290px, 1fr)); gap:12px; }
.part { padding:14px 16px; text-align:left; display:grid; gap:8px; align-content:start; transition:box-shadow .15s, border-color .15s, transform .15s; }
.part:hover { border-color:var(--accent); box-shadow:var(--shadow-lg); transform:translateY(-1px); }
.part .t { font-weight:650; font-size:15.5px; } .part .d { font-size:12.5px; color:var(--muted); }
.part .nm { font-size:12px; color:var(--ink-2); letter-spacing:.02em; line-height:1.4; margin:2px 0 3px; } .sub { font-size:14px; color:var(--ink-2); letter-spacing:.02em; margin:-2px 0 10px; }
.nmcell { display:block; font-size:11.5px; color:var(--muted); letter-spacing:.02em; font-weight:400; }
.kv { display:flex; flex-wrap:wrap; gap:4px 14px; padding-top:8px; border-top:1px solid var(--line); }
.kv div { display:flex; gap:5px; align-items:baseline; white-space:nowrap; } .kv div b { font-size:13.5px; font-variant-numeric:tabular-nums; } .kv div span { font-size:12px; color:var(--muted); }
.rows { overflow:hidden; }
.rowbtn { display:grid; grid-template-columns:120px 1fr auto; gap:12px; align-items:center; width:100%; text-align:left; background:none; border:0; border-top:1px solid var(--line); padding:10px 16px; }
.rowbtn:first-child { border-top:0; } .rowbtn:hover:not(:disabled) { background:var(--raised); } .rowbtn:disabled { cursor:default; }
.rowbtn .when { font-family:var(--mono); font-size:12px; color:var(--ink-2); }
.rowbtn .what b { font-weight:600; } .rowbtn .what span { color:var(--muted); }
.nav { display:flex; gap:4px; } .nav button { background:none; border:0; border-radius:8px; padding:7px 11px; color:var(--bar-muted); font-weight:550; }
.nav button:hover { background:var(--bar-hover); color:var(--bar-ink); } .nav button[aria-current] { background:rgba(255,255,255,.14); color:#fff; }
.meter { height:6px; border-radius:999px; background:var(--bg); border:1px solid var(--line); overflow:hidden; } .meter i { display:block; height:100%; background:var(--accent); }
.ind .t { display:flex; justify-content:space-between; gap:10px; align-items:baseline; } .ind .rank { font-size:12px; color:var(--muted); font-variant-numeric:tabular-nums; }
.filters { display:flex; flex-wrap:wrap; gap:6px; margin:18px 0 14px; } .filters button { border-radius:999px; padding:5px 11px; font-size:12.5px; }
.filters button[aria-pressed="true"] { background:var(--accent-soft); color:var(--accent-ink); border-color:transparent; }
.cols { display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:12px; } .cols .card { padding:14px 16px; } .cols h3 { margin:0 0 8px; font-size:12px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); }
.cols ul { margin:0; padding-left:18px; } .cols li { margin:2px 0; }
.linkish { background:none; border:0; padding:0; color:var(--accent-ink); font-weight:600; text-align:left; } .linkish:hover { text-decoration:underline; }
.empty { padding:28px; text-align:center; color:var(--muted); border:1px dashed var(--line-2); border-radius:14px; background:var(--raised); }

/* section detail */
.chips { display:flex; flex-wrap:wrap; gap:6px; margin:12px 0 0; }
.idline { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-top:10px; color:var(--muted); }
.idline code { background:var(--surface); border:1px solid var(--line); padding:3px 8px; border-radius:7px; color:var(--ink-2); word-break:break-all; }
.mini { background:none; border:1px solid var(--line-2); border-radius:7px; padding:2px 9px; font-size:12px; color:var(--ink-2); }
.mini:hover { background:var(--surface); border-color:var(--muted); }
.tabs { display:flex; gap:2px; border-bottom:1px solid var(--line); margin:24px 0 20px; overflow-x:auto; }
.tab { background:none; border:0; border-bottom:2px solid transparent; padding:10px 14px; margin-bottom:-1px; color:var(--muted); font-weight:550; white-space:nowrap; display:flex; gap:7px; align-items:center; }
.tab:hover { color:var(--ink); }
.tab[aria-selected="true"] { color:var(--accent-ink); border-bottom-color:var(--accent); }
.tab .c { font-size:11.5px; background:var(--bg); border:1px solid var(--line); border-radius:999px; padding:0 7px; font-weight:500; color:var(--ink-2); }
.versions { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }
.ver { background:var(--surface); border:1px solid var(--line-2); border-radius:10px; padding:7px 12px; text-align:left; display:grid; gap:1px; }
.ver:hover { border-color:var(--muted); }
.ver b { font-size:11px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); font-weight:600; } .ver span { font-family:var(--mono); font-size:12px; }
.ver.on { border-color:var(--accent); background:var(--accent-soft); box-shadow:0 0 0 1px var(--accent); } .ver.on b { color:var(--accent-ink); }
.callout { display:flex; gap:10px; font-size:12.5px; color:var(--ink-2); background:var(--raised); border:1px solid var(--line); border-left:3px solid var(--accent); border-radius:9px; padding:9px 12px; margin:0 0 14px; }
.callout.warn { border-left-color:var(--warn); background:var(--warn-soft); color:var(--warn); border-color:var(--warn-line); }
.legal { padding:28px 34px; font:16.5px/1.72 var(--serif); } .legal p { max-width:80ch; }
.legal p { margin:0 0 .8em; white-space:pre-wrap; overflow-wrap:anywhere; } .legal p:last-child { margin-bottom:0; }
.legal .dg { font:600 13px var(--mono); color:var(--accent-ink); }
.under { font-size:12px; color:var(--muted); margin-top:8px; word-break:break-all; }
.toolbar { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:10px; flex-wrap:wrap; }
.diff { overflow:hidden; font:13px/1.6 var(--mono); }
.diff .ln { display:grid; grid-template-columns:28px 1fr; }
.diff .ln i { font-style:normal; text-align:center; color:var(--muted); user-select:none; border-right:1px solid var(--line); }
.diff .ln span { padding:1px 12px; white-space:pre-wrap; overflow-wrap:anywhere; }
.diff .a { background:var(--add); color:var(--add-ink); } .diff .d { background:var(--del); color:var(--del-ink); }
.diff .a i, .diff .d i { color:inherit; font-weight:700; } .diff .same { color:var(--muted); }
.diff .gap { text-align:center; color:var(--muted); background:var(--raised); font-size:11.5px; padding:2px; border-top:1px solid var(--line); border-bottom:1px solid var(--line); }
.timeline { list-style:none; margin:0; padding:0 0 0 8px; }
.timeline li { position:relative; padding:0 0 18px 26px; border-left:2px solid var(--line-2); }
.timeline li:last-child { border-left-color:transparent; padding-bottom:0; }
.timeline li::before { content:""; position:absolute; left:-7px; top:3px; width:12px; height:12px; border-radius:50%; background:var(--surface); border:2px solid var(--accent); }
.timeline li.absent::before { border-color:var(--bad); }
.timeline .tt { font-weight:600; } .timeline .td { font-size:12.5px; color:var(--muted); }
.refs { display:flex; flex-wrap:wrap; gap:8px; }
.ref { background:var(--surface); border:1px solid var(--line-2); border-radius:9px; padding:7px 12px; color:var(--accent-ink); font-weight:550; }
button.ref:hover, a.ref:hover { border-color:var(--accent); background:var(--accent-soft); }
[hidden] { display:none !important; }
a.sec, a.part, a.ref, a.linkish { text-decoration:none; } a.sec, a.part { color:inherit; } a.linkish:hover { text-decoration:underline; } a.ref { display:inline-block; }
span.ref { color:var(--muted); font-weight:400; border-style:dashed; }
.asrt { padding:18px 20px; margin-bottom:12px; }
.asrt .o { font-size:16px; font-weight:600; margin:10px 0 0; }
.fields { display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:10px 18px; margin:14px 0 0; }
.fields dt { font-size:11px; font-weight:600; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); } .fields dd { margin:1px 0 0; font-weight:600; font-size:15px; }
.asrt blockquote { margin:12px 0 0; padding:10px 16px; border-left:3px solid var(--line-2); background:var(--raised); border-radius:0 9px 9px 0; font:15px/1.6 var(--serif); white-space:pre-wrap; }
table { border-collapse:collapse; width:100%; font-size:13px; }
th { text-align:left; font-size:11.5px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); font-weight:600; padding:10px 16px; background:var(--raised); border-bottom:1px solid var(--line); }
td { padding:10px 16px; border-top:1px solid var(--line); vertical-align:top; } tr:first-child td { border-top:0; }
tbody tr:hover td { background:var(--raised); } td .pill { vertical-align:middle; }
td.mono { font-size:12px; }

@media (max-width: 860px) {
  html, body { height:auto; } main { overflow:visible; }
  .shell { grid-template-columns:1fr; grid-template-rows:auto 1fr; } aside { max-height:60vh; border-right:0; border-bottom:1px solid var(--line); }
  .listtoggle { display:block; } aside:not(.open) > :not(.listtoggle) { display:none; }
  .hero { padding:22px 18px; } .hero h1 { font-size:26px; } .pager { grid-template-columns:1fr; } .pager .next { grid-column:1; text-align:left; }
  .top { flex-wrap:wrap; gap:8px 10px; padding:10px 14px; } .top .ghost { margin-left:auto; }
  .search { order:5; flex:1 0 100%; max-width:none; margin:0; min-width:0; }
  .brand span, .search kbd { display:none; } .wrap { padding:20px 16px 48px; } .legal { padding:18px; } .rowbtn { grid-template-columns:96px 1fr; } .rowbtn .pill { display:none; }
}
@media (max-width: 480px) { .top { gap:8px 4px; } .brand { gap:6px; padding:4px 2px; } .nav button { padding:6px 8px; font-size:13px; } .top .ghost { padding:6px 9px; font-size:12px; } }
@media print { .top .search, .ghost, aside, .tabs, .mini, .nav, .pager, .crumbs { display:none !important; } .shell { display:block; } main { overflow:visible; } body { background:#fff; }
  .top { background:#fff; color:#111; border-bottom-color:#ccc; } .brand span { color:#555; } html, body { height:auto; } }
@media (prefers-reduced-motion: reduce) { * { transition:none !important; } }
</style>
</head>
<body>
<a class="skip" href="#detail">Skip to content</a>
<header class="top">
  <button class="brand" id="home" type="button" title="Overview"><i class="logo" aria-hidden="true"></i><div><b>RegKG</b><span>Regulatory text, as observed</span></div></button>
  <nav class="nav" aria-label="Views"><button id="nav-sections" type="button">Sections</button><button id="nav-industries" type="button" hidden>Industries</button></nav>
  <div class="search"><input id="q" type="search" autocomplete="off" spellcheck="false" placeholder="Search citations, headings and text" aria-label="Search sections"><kbd aria-hidden="true">/</kbd></div>
  <button class="ghost" id="theme" type="button" aria-label="Switch between light and dark"></button>
</header>
<div class="notice" role="note"><span id="notice"></span></div>
<div class="shell">
  <aside aria-label="Sections" id="side">
    <button class="listtoggle" id="listtoggle" type="button" aria-expanded="false">Browse sections</button>
    <div class="controls">
      <label class="field">Part<select id="part"></select></label>
      <label class="check"><input id="gone" type="checkbox">Include sections the latest snapshot no longer shows</label>
    </div>
    <div class="listmeta" id="listmeta" aria-live="polite"></div>
    <div id="list"></div>
    <div class="foot">Self-contained page. It loads nothing from the network.</div>
  </aside>
  <main id="detail" tabindex="-1"></main>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
// Every string from the store goes through text nodes. Nothing is ever parsed as markup.
function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v; else if (k.startsWith("on")) node.addEventListener(k.slice(2), v); else node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return node;
}
const plural = (n, word) => n + " " + word + (n === 1 ? "" : "s");
const flag = v => v === null || v === undefined ? "not stated" : (v ? "yes" : "no");
const byId = new Map();
DATA.parts.forEach(p => p.sections.forEach(s => byId.set(s.id, [p, s])));
const TABS = ["text", "changes", "timeline", "references", "assertions", "log"];
const IND = DATA.industries, indById = new Map();
if (IND) IND.industries.forEach(i => indById.set(i.industry_id, i));
const partIndex = new Map(DATA.parts.map((p, i) => [p.id, i]));
// A page of a several-page site knows the other pages by relative file name. Only a plain name is ever followed.
const SITE = DATA.site || null, HERE = SITE && SITE.here ? DATA.parts[0] : null;
const PAGE_NAME = /^(?:\.\.\/index\.html|index\.html|(?:part\/)?[a-z0-9]+(?:-[a-z0-9]+)*\.html)$/;
const pageHref = (page, hash) => PAGE_NAME.test(page || "") ? page + (hash || "") : null;
const sitePart = new Map(SITE ? SITE.parts.map(p => [p.id, p]) : []);
function pageLink(cls, page, hash, ...kids) { const href = pageHref(page, hash); return href ? el("a", { class: cls, href }, ...kids) : el("span", { class: cls }, ...kids); }
function leave(page, hash) { const href = pageHref(page, hash); if (href) location.assign(href); }
const state = { partPage: null, part: -1, q: "", gone: false, id: null, version: null, tab: "text", changedOnly: false, industry: null, eco: null, heldOnly: false };

// -- theme -----------------------------------------------------------------
function setTheme(name) {
  document.documentElement.setAttribute("data-theme", name);
  $("theme").textContent = name === "dark" ? "Light mode" : "Dark mode";
  try { localStorage.setItem("regkg-theme", name); } catch (e) { /* storage may be unavailable for a local file */ }
}
(function () {
  let saved = null;
  try { saved = localStorage.getItem("regkg-theme"); } catch (e) { saved = null; }
  setTheme(saved === "dark" || saved === "light" ? saved : (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
})();
$("theme").addEventListener("click", () => setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));

// -- address: the selected section, version and tab live in the fragment, so back and forward work ------------
function readAddress() {
  const params = new URLSearchParams(location.hash.slice(1));
  const id = params.get("s"), industry = params.get("i");
  state.id = id && byId.has(id) ? id : null;
  const part = params.get("p");
  state.partPage = !state.id && part && partIndex.has(part) ? part : null;
  state.industry = !state.id && !state.partPage && IND && industry ? (indById.has(industry) ? industry : "all") : null;
  state.version = /^[0-9]+$/.test(params.get("v") || "") ? Number(params.get("v")) : null;   // position: an ID can recur when text returns
  state.tab = TABS.includes(params.get("t")) ? params.get("t") : "text";
}
function go(id, version, tab) {
  const params = new URLSearchParams();
  if (id) params.set("s", id);
  if (id && version) params.set("v", String(version));
  if (id && tab && tab !== "text") params.set("t", tab);
  const next = "#" + params.toString();
  if (next === (location.hash || "#")) render(); else location.hash = next;
}

function goPart(id) { const next = "#p=" + encodeURIComponent(id); if (next === location.hash) render(); else location.hash = next; }
function goIndustry(id) { const next = "#i=" + encodeURIComponent(id || "all"); if (next === location.hash) render(); else location.hash = next; }

// -- industries: discovery scopes and what is held for them. Never a statement that a provision applies -------------
const STATE_LABEL = { complete: "held", partial: "partly held", not_attempted: "not loaded" };
const NOT_LOADED = "not loaded";
// "partly" = text loaded, some committed record missing (the table names the state per part)
const heldLine = t => t.complete + " of " + plural(t.expected, "selected part") + " held" + (t.partial ? ", " + t.partial + " partly" : "");
const words = s => String(s).replace(/[-_]/g, " ");
function meter(t) {
  const share = t.expected ? t.complete / t.expected : 0;
  return el("div", { class: "meter", role: "img", "aria-label": t.complete + " of " + t.expected + " selected parts held" }, el("i", { style: "width:" + Math.round(share * 100) + "%" }));
}
function industryIndex() {
  const t = IND.totals, wrap = el("div", { class: "wrap" });
  wrap.append(el("div", { class: "eyebrow" }, "Industries · taxonomy " + IND.taxonomy_version), el("h1", {}, "Where to look, by industry"),
    el("p", { class: "lead" }, IND.notice));
  wrap.append(el("div", { class: "stats" },
    stat(t.industries, "Industry profiles"), stat(t.unique_targets, "Selected parts", "each counted once"),
    stat(t.unique_targets_complete, "Parts held", "ingested, not reviewed"),
    stat(t.unique_targets - t.unique_targets_complete - t.unique_targets_partial, "Parts not loaded"),
    stat(t.unresolved_targets, "Unresolved targets", "named only in words")));
  const ecosystems = [...new Set(IND.industries.flatMap(i => i.ecosystems))].sort();
  const press = (label, on, act) => el("button", { type: "button", class: "ghost", "aria-pressed": on ? "true" : "false", onclick: act }, label);
  wrap.append(el("div", { class: "filters" },
    press("All", !state.eco && !state.heldOnly, () => { state.eco = null; state.heldOnly = false; render(); }),
    press("With a held part", state.heldOnly, () => { state.heldOnly = !state.heldOnly; render(); }),
    ecosystems.map(e => press(words(e), state.eco === e, () => { state.eco = state.eco === e ? null : e; render(); }))));
  const shown = IND.industries.filter(i => (!state.eco || i.ecosystems.includes(state.eco)) && (!state.heldOnly || i.targets.attempted > 0)
    && (!state.q || (i.name + " " + i.legacy_aliases.join(" ") + " " + i.authorities.join(" ")).toLowerCase().includes(state.q)));
  if (!shown.length) wrap.append(el("div", { class: "empty" }, "No industry profile matches."));
  wrap.append(el("div", { class: "parts" }, shown.map(i => el("button", { type: "button", class: "card part ind", onclick: () => goIndustry(i.industry_id) },
    el("div", {}, el("div", { class: "t" }, el("span", {}, i.name), el("span", { class: "rank" }, "#" + i.rank)),
      el("div", { class: "d" }, i.authorities.slice(0, 4).join(", ") + (i.authorities.length > 4 ? ", +" + (i.authorities.length - 4) : ""))),
    i.targets.expected ? meter(i.targets) : null,
    el("div", { class: "d" }, i.targets.expected ? heldLine(i.targets) : "No part-level target selected yet"),
    el("div", { class: "chips", style: "margin:0" },
      i.state_primary && el("span", { class: "pill warn" }, "mostly state law, not covered"),
      i.unresolved_targets.length > 0 && el("span", { class: "pill" }, i.unresolved_targets.length + " unresolved"),
      el("span", { class: "pill" }, "unreviewed profile"))))));
  wrap.append(el("p", { class: "muted small" }, "The grouping into ecosystems and every list on these pages is a proposal that no legal reviewer has checked. The share shown is of the parts a profile names, not of the law that governs the industry."));
  return wrap;
}
function industryPage(i) {
  const wrap = el("div", { class: "wrap" }), t = i.targets;
  wrap.append(el("button", { type: "button", class: "linkish", onclick: () => goIndustry("all") }, "← All industries"),
    el("div", { class: "eyebrow", style: "margin-top:14px" }, "Industry profile #" + i.rank + " · " + i.ecosystems.map(words).join(", ")), el("h1", {}, i.name),
    el("p", { class: "lead" }, IND.notice),
    el("div", { class: "chips" },
      el("span", { class: "pill" }, "unreviewed profile"),
      el("span", { class: "pill accent" }, t.expected ? heldLine(t) : "no part-level target selected"),
      el("span", { class: "pill" }, "stage " + i.maturity.lowest_slice + (i.maturity.highest_slice !== i.maturity.lowest_slice ? " to " + i.maturity.highest_slice : "")),
      i.state_primary && el("span", { class: "pill warn" }, "mostly state law, not covered")),
    el("p", { class: "muted small mono" }, i.canonical_id));
  wrap.append(el("h2", {}, "Selected federal parts"));
  if (i.slices.length) wrap.append(table(["Part", "Held", "Stage", "Sections", "Approved assertions", "Not approved", "Also selected by"], i.slices.map(s => {
    const inPage = partIndex.has(s.target_id);                                // on a site, a held part is another page
    return [inPage ? [el("button", { type: "button", class: "linkish", title: "Open this part", onclick: () => goPart(s.target_id) }, s.citation), nameOf(s.target_id) && el("span", { class: "nmcell" }, nameOf(s.target_id))] : sitePart.has(s.target_id) ? [pageLink("linkish", sitePart.get(s.target_id).page, "", s.citation), nameOf(s.target_id) && el("span", { class: "nmcell" }, nameOf(s.target_id))] : s.citation,
      el("span", { class: "pill" + (s.state === "complete" ? " accent" : s.state === "partial" ? " warn" : "") }, STATE_LABEL[s.state] || s.state),
      s.level, s.sections === null ? NOT_LOADED : s.sections, s.approved_assertions === null ? NOT_LOADED : s.approved_assertions,
      s.unapproved_assertions === null ? NOT_LOADED : s.unapproved_assertions + ", not shown",
      s.shared_with.length ? s.shared_with.map(o => indById.has(o) ? indById.get(o).name : o).join(", ") : "—"];
  })), el("p", { class: "muted small" }, "Every target is a candidate nobody has checked against the industry. \"Held\" means the part's text was loaded and its records committed; it has not been reviewed. A held or partly held part opens when you select its name. \"Partly held\" means the text was loaded but one of the part's committed records is missing. \"Not loaded\" means this page has no text for the part: it says nothing about what the part contains. A part selected by several industries is stored once. Stages: " +
      Object.entries(IND.levels).map(([k, v]) => k + " " + v).join("; ") + "."));
  else wrap.append(el("div", { class: "empty" }, "This profile names no single CFR part yet, so nothing can be planned or counted for it."));
  if (i.unresolved_targets.length) wrap.append(el("h2", {}, "Named but not resolved to a part"),
    table(["As written in the brief", "Kind"], i.unresolved_targets.map(u => [u.text, words(u.kind)])),
    el("p", { class: "muted small" }, "Ranges, chapters, statutes and non-federal sources are outside the count above until a person resolves them."));
  const listCard = (title, items, mono) => el("div", { class: "card" }, el("h3", {}, title), items.length ? el("ul", { class: mono ? "mono small" : null }, items.map(x => el("li", {}, x))) : el("span", { class: "muted" }, "none listed"));
  wrap.append(el("h2", {}, "Profile"), el("div", { class: "cols" },
    listCard("Authorities named", i.authorities),
    listCard("Themes", i.regulatory_themes),
    listCard("Facts an assessment would need", i.required_facts.map(words)),
    listCard("NAICS candidates, fit unreviewed", i.naics_candidates.map(n => n.code + " (NAICS " + n.vintage + ")"), true),
    listCard("Jurisdiction layers", Object.entries(i.jurisdiction).map(([k, v]) => k + ": " + v)),
    listCard("Seed labels that resolve here", i.legacy_aliases)));
  wrap.append(el("p", { class: "muted small" }, "A NAICS code describes an establishment at most. No code, label or profile on this page establishes that a provision applies."));
  return wrap;
}

// -- search ------------------------------------------------------------------
// The stored text keeps raised and lowered characters apart ("Cl_2", "H_{2}O"). A filter typed without the
// marks ("cl2") is widened where a letter meets a digit; the text is never changed, and a number typed whole
// ("103") is not split, because nothing says where a mark would fall.
const LETTER = /[a-z\u00c0-\u024f]/, DIGIT = /[0-9]/;
let lastQ = null, lastRe = null;
function widened(q) {
  if (q === lastQ) return lastRe;
  let source = "", joins = 0;
  for (let i = 0; i < q.length; i++) {
    const a = q[i - 1], b = q[i];
    if (i && ((LETTER.test(a) && DIGIT.test(b)) || (DIGIT.test(a) && LETTER.test(b)))) { source += "\\}?[_^]?\\{?"; joins++; }
    source += b.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }
  lastQ = q; lastRe = joins ? new RegExp(source, "g") : null;
  return lastRe;
}
// [start, end) of the first match of q in lower-case text at or after from, or null
function hitAt(lower, q, from) {
  const re = widened(q);
  if (!re) { const at = lower.indexOf(q, from); return at === -1 ? null : [at, at + q.length]; }
  re.lastIndex = from;
  const found = re.exec(lower);
  return found ? [found.index, found.index + found[0].length] : null;
}
function marked(text, q) {
  if (!q) return [text];
  const out = [], lower = text.toLowerCase();
  let at = 0, hit;
  while ((hit = hitAt(lower, q, at)) !== null) {
    if (hit[0] > at) out.push(text.slice(at, hit[0]));
    out.push(el("mark", {}, text.slice(hit[0], hit[1])));
    at = hit[1];
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}
function snippet(text, q) {
  const hit = hitAt(text.toLowerCase(), q, 0);
  if (hit === null) return null;
  const from = Math.max(0, hit[0] - 40), to = Math.min(text.length, hit[1] + 60);
  return (from ? "… " : "") + text.slice(from, to).replace(/\s+/g, " ") + (to < text.length ? " …" : "");
}
function matches() {
  const q = state.q, out = [];
  DATA.parts.forEach((part, index) => {
    if (state.part !== -1 && state.part !== index) return;
    for (const s of part.sections) {
      if (!state.gone && !s.shown_in_latest_snapshot && s.id !== state.id) continue;
      const last = s.versions[s.versions.length - 1], text = last ? last.text : "";
      let snip = null;
      if (q) {
        const inTitle = hitAt((s.citation + " " + s.heading).toLowerCase(), q, 0) !== null;
        if (!inTitle) { snip = snippet(text, q); if (snip === null) continue; }
      }
      out.push({ part, s, snip });
    }
  });
  return out;
}
const LIMIT = 400;
// The home page of a site holds no text: its list is every section's citation and heading, each a link to its part's page.
function renderIndex() {
  const q = state.q, list = $("list"), rows = SITE.index.filter(r => !q || hitAt((r[1] + " " + r[2]).toLowerCase(), q, 0) !== null);
  list.replaceChildren();
  let group = null;
  for (const [id, citation, heading, at] of rows.slice(0, LIMIT)) {
    const part = SITE.parts[at];
    if (at !== group) { group = at; list.append(el("div", { class: "group" }, part.citation)); }
    list.append(pageLink("sec", part.page, "#s=" + encodeURIComponent(id),
      el("span", { class: "cite" }, marked(citation, q)), el("span", { class: "head" }, marked(heading || "(no heading)", q))));
  }
  if (!rows.length) list.append(el("div", { class: "empty", style: "margin:12px 6px" }, q ? "No citation or heading matches. The text of a part is searched on that part's page." : "No sections to list."));
  $("listmeta").textContent = plural(rows.length, "section") + (q ? " with “" + state.q + "” in the citation or heading" : "") +
    (rows.length > LIMIT ? ". Showing the first " + LIMIT + "; narrow the search to see the rest." : "") + (q ? ". Text is searched on each part's page." : "");
}
function renderList() {
  if (SITE && SITE.index) return renderIndex();
  const found = matches(), list = $("list");
  list.replaceChildren();
  let group = null;
  for (const { part, s, snip } of found.slice(0, LIMIT)) {
    if (part !== group && state.part === -1 && DATA.parts.length > 1) { group = part; list.append(el("div", { class: "group" }, part.citation)); }
    list.append(el("button", { type: "button", class: "sec" + (s.shown_in_latest_snapshot ? "" : " gone") + (state.id === s.id ? " on" : ""),
        "aria-current": state.id === s.id ? "true" : null, "data-id": s.id, onclick: () => go(s.id) },
      el("span", { class: "cite" }, marked(s.citation, state.q)),
      el("span", { class: "badges" },
        s.versions.length > 1 && el("span", { class: "pill accent", title: "Observed versions" }, s.versions.length + " versions"),
        s.approved_assertions.length > 0 && el("span", { class: "pill ok", title: "Approved assertions" }, s.approved_assertions.length + " approved"),
        !s.shown_in_latest_snapshot && el("span", { class: "pill bad" }, "not shown")),
      el("span", { class: "head" }, marked(s.heading || "(no heading)", state.q)),
      snip && el("span", { class: "snip" }, marked(snip, state.q))));
  }
  if (!found.length) list.append(el("div", { class: "empty", style: "margin:12px 6px" }, state.q ? "No section matches this search." : "No sections to list."));
  $("listmeta").textContent = plural(found.length, "section") + (state.q ? " matching “" + state.q + "”" : "") +
    (found.length > LIMIT ? ". Showing the first " + LIMIT + "; narrow the search to see the rest." : "");
  const on = list.querySelector(".sec.on");
  if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
}

// -- one part ------------------------------------------------------------------
function partPage(p) {
  const wrap = el("div", { class: "wrap" });
  const shown = p.sections.filter(s => s.shown_in_latest_snapshot).length, changed = p.sections.filter(s => s.versions.length > 1).length;
  const approved = p.sections.reduce((n, s) => n + s.approved_assertions.length, 0), pending = p.sections.reduce((n, s) => n + s.unapproved_assertion_count, 0);
  wrap.append(HERE ? pageLink("linkish", SITE.home, "", "← All parts") : el("button", { type: "button", class: "linkish", onclick: () => go(null) }, "← All parts"),
    el("div", { class: "eyebrow", style: "margin-top:14px" }, "Part" + (TITLES[p.citation.split(" ")[0]] ? " \u00b7 Title " + p.citation.split(" ")[0] + ", " + TITLES[p.citation.split(" ")[0]] : "")), el("h1", {}, p.citation),
    partName(p.heading) && el("p", { class: "sub" }, partName(p.heading)),
    el("p", { class: "lead" }, "Every section of this part as it was observed. Dates on this page say when a snapshot was taken, not when a rule took effect. Nothing here has been reviewed unless an approved assertion says so."),
    el("p", { class: "muted small" }, p.snapshots.length ? plural(p.snapshots.length, "snapshot") + ", " + p.snapshots[0] + " to " + p.snapshots[p.snapshots.length - 1] : "no snapshot"),
    el("div", { class: "stats" }, stat(shown, "Sections shown"), stat(changed, "With several versions"), stat(p.sections.length - shown, "No longer shown"),
      stat(approved, "Approved assertions", "approved by people"), stat(pending, "Unreviewed candidates", "counted, never shown")));
  const by = IND ? IND.industries.filter(i => i.slices.some(s => s.target_id === p.id)) : HERE ? SITE.selected_by : [];
  if (by.length) {
    wrap.append(el("h2", {}, "Selected by"),
      el("div", { class: "chips" }, by.map(i => IND ? el("button", { type: "button", class: "ref", onclick: () => goIndustry(i.industry_id) }, i.name)
        : pageLink("ref", SITE.home, "#i=" + encodeURIComponent(i.industry_id), i.name))),
      el("p", { class: "muted small" }, "An industry profile lists places to look. Being selected by a profile does not mean this part applies to a company in that industry."));
  }
  wrap.append(el("h2", {}, "Sections"));
  if (!p.sections.length) wrap.append(el("div", { class: "empty" }, "No section is recorded for this part."));
  else wrap.append(table(["Section", "Heading", "Observed versions", "First observed", "In the latest snapshot"], p.sections.map(s => [
    el("button", { type: "button", class: "linkish", onclick: () => go(s.id) }, s.citation), s.heading || "(no heading)", s.versions.length,
    s.history.length ? s.history[0].first_observed : "not stated",
    el("span", { class: "pill " + (s.shown_in_latest_snapshot ? "ok" : "bad") }, s.shown_in_latest_snapshot ? "yes" : "no")])));
  return wrap;
}

// -- overview -------------------------------------------------------------------
// Names are shown as the source writes them. A part's heading repeats its number ("PART 820—…"): only that prefix is left off.
const TITLES = DATA.titles || {};
const partName = h => { const m = /^PART [0-9A-Za-z]+\s*[\u2014\u2013-]+\s*(.+)$/.exec(h || ""); return m ? m[1] : (h || ""); };
const nameOf = id => { const p = partIndex.has(id) ? DATA.parts[partIndex.get(id)] : sitePart.get(id); return p ? partName(p.heading) : ""; };
const titleOf = c => { const m = /^([0-9]+) CFR/.exec(c || ""); return m ? Number(m[1]) : 0; };
const partNo = c => { const m = /part ([0-9]+)/.exec(c || ""); return m ? Number(m[1]) : 0; };
// Parts in citation order, under their CFR title when there are several titles. A filter that names a part narrows them.
function partGroups(items, card) {
  const q = state.q, hit = q ? items.filter(p => (p.citation + " " + (p.heading || "")).toLowerCase().includes(q)) : items, shown = hit.length ? hit : items;
  const sorted = shown.slice().sort((a, b) => (titleOf(a.citation) - titleOf(b.citation)) || (partNo(a.citation) - partNo(b.citation)) || a.id.localeCompare(b.id));
  const groups = new Map();
  for (const p of sorted) { const k = titleOf(p.citation); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(p); }
  if (groups.size < 2) return [el("div", { class: "parts" }, sorted.map(card))];
  const out = [el("div", { class: "filters", role: "group", "aria-label": "Jump to a title" }, [...groups].map(([k, list]) =>
    el("button", { type: "button", class: "ghost", title: TITLES[k] || null, onclick: () => { const to = $("title-" + k); if (to) to.scrollIntoView({ block: "start" }); } }, "Title " + k + " ", el("span", { class: "muted" }, list.length))))];
  for (const [k, list] of groups) out.push(el("h3", { class: "tgroup", id: "title-" + k }, "Title " + k + (TITLES[k] ? " \u00b7 " + TITLES[k] : " CFR"), el("span", {}, plural(list.length, "part"))), el("div", { class: "parts" }, list.map(card)));
  return out;
}
function footer() {
  const col = (head, text) => el("div", {}, el("b", {}, head), el("p", {}, text));
  return el("footer", { class: "about" },
    col("What this is", "A research prototype that keeps each version of regulatory text with the dates on which it was observed."),
    col("Source", "The text comes from eCFR snapshots. The eCFR is an editorial compilation, not an official edition of the Code of Federal Regulations."),
    col("What it is not", "Not legal advice and not a statement of the law in force. Observation dates are not effective dates, and nothing is reviewed unless an approved assertion says so."));
}
function stat(n, label, sub) { return el("div", { class: "card stat" }, el("div", { class: "n" }, n.toLocaleString("en-US")), el("div", { class: "l" }, label), sub && el("div", { class: "s" }, sub)); }
function overview() {
  const c = DATA.counts, wrap = el("div", { class: "wrap" });
  const span = SITE ? SITE.parts.map(p => [p.citation, p.first_snapshot, p.last_snapshot]) : DATA.parts.map(p => [p.citation, p.snapshots[0], p.snapshots[p.snapshots.length - 1]]);
  const titles = new Set(span.map(r => titleOf(r[0]))).size, firsts = span.map(r => r[1]).filter(Boolean).sort(), lasts = span.map(r => r[2]).filter(Boolean).sort();
  wrap.append(el("div", { class: "card hero" }, el("div", { class: "eyebrow" }, "Overview"), el("h1", {}, "Federal regulatory text, version by version"),
    el("p", { class: "lead" }, "Browse each section as it was observed, compare its observed versions, and see which assertions a reviewer has approved. Dates on this page say when a snapshot was taken, not when a rule took effect."),
    el("div", { class: "facts" },
      el("span", { class: "pill accent" }, plural(c.parts, "part") + " in " + plural(titles, "CFR title")),
      lasts.length > 0 && el("span", { class: "pill" }, "Snapshots observed " + firsts[0] + " to " + lasts[lasts.length - 1]),
      el("span", { class: "pill" + (c.approved_assertions ? " ok" : " warn") }, c.approved_assertions ? plural(c.approved_assertions, "approved assertion") : "Nothing reviewed yet"))));
  wrap.append(el("h2", {}, "What the ingested snapshots contain"), el("div", { class: "stats" },
    stat(c.parts, "Parts"), stat(c.sections, "Sections"), stat(c.versions, "Observed versions"),
    stat(c.approved_assertions, "Approved assertions", "approved by people"),
    stat(c.unapproved_assertions, "Unreviewed candidates", "counted, never shown")));

  const how = (n, head, text) => el("div", { class: "card" }, el("span", { class: "num", "aria-hidden": "true" }, n), el("b", {}, head), el("p", {}, text));
  wrap.append(el("h2", {}, "How to read it"), el("div", { class: "how" },
    how(1, "Observed, not enacted", "Each section is kept as every snapshot showed it. A date says when the text was observed, never when a rule took effect."),
    how(2, "Changes, line by line", "Where the observed text changed, the versions are compared line by line and set out on a timeline."),
    how(3, "Reviewed claims only", "Only assertions a reviewer approved are shown. Unreviewed candidates are counted and never shown.")));
  wrap.append(el("h2", {}, "Parts"));
  if (SITE) {
    if (!SITE.parts.length) wrap.append(el("div", { class: "empty" }, "The store holds no part yet."));
    wrap.append(...partGroups(SITE.parts, p => pageLink("card part", p.page, "",
      el("div", {}, el("div", { class: "t" }, p.citation), partName(p.heading) && el("div", { class: "nm" }, partName(p.heading)),
        el("div", { class: "d" }, p.snapshots ? plural(p.snapshots, "snapshot") + ", " + p.first_snapshot + " to " + p.last_snapshot : "no snapshot")),
      el("div", { class: "kv" },
        el("div", {}, el("b", {}, p.shown), el("span", {}, "sections shown")),
        el("div", {}, el("b", {}, p.several_versions), el("span", {}, "with several versions")),
        el("div", {}, el("b", {}, p.sections - p.shown), el("span", {}, "no longer shown"))))),
      el("p", { class: "muted small", style: "margin-top:18px" }, "Each part has its own page with the text of its sections. Search on this page looks at citations and headings; the text of a part is searched on its page."));
    return wrap;
  }
  if (!DATA.parts.length) wrap.append(el("div", { class: "empty" }, "The store holds no part yet."));
  wrap.append(...partGroups(DATA.parts, p => {
    const shown = p.sections.filter(s => s.shown_in_latest_snapshot).length, changed = p.sections.filter(s => s.versions.length > 1).length;
    return el("button", { type: "button", class: "card part", onclick: () => goPart(p.id) },
      el("div", {}, el("div", { class: "t" }, p.citation), partName(p.heading) && el("div", { class: "nm" }, partName(p.heading)),
        el("div", { class: "d" }, p.snapshots.length ? plural(p.snapshots.length, "snapshot") + ", " + p.snapshots[0] + " to " + p.snapshots[p.snapshots.length - 1] : "no snapshot")),
      el("div", { class: "kv" },
        el("div", {}, el("b", {}, shown), el("span", {}, "sections shown")),
        el("div", {}, el("b", {}, changed), el("span", {}, "with several versions")),
        el("div", {}, el("b", {}, p.sections.length - shown), el("span", {}, "no longer shown"))));
  }));

  const changedSections = [];
  DATA.parts.forEach(p => p.sections.forEach(s => { if (s.versions.length > 1) changedSections.push(s); }));
  changedSections.sort((a, b) => b.versions[b.versions.length - 1].first_observed.localeCompare(a.versions[a.versions.length - 1].first_observed) || a.id.localeCompare(b.id));
  wrap.append(el("h2", {}, "Sections whose observed text changed"));
  if (changedSections.length) wrap.append(el("div", { class: "card rows" }, changedSections.slice(0, 12).map(s => {
    const last = s.versions[s.versions.length - 1];
    return el("button", { type: "button", class: "rowbtn", onclick: () => go(s.id, s.versions.length, "changes") },
      el("span", { class: "when" }, last.first_observed),
      el("span", { class: "what" }, el("b", {}, s.citation), " ", el("span", {}, s.heading)),
      el("span", { class: "pill accent" }, s.versions.length + " versions"));
  })), el("p", { class: "muted small" }, "The date is the first snapshot in which the newest observed text appears. " +
      (changedSections.length > 12 ? "Showing 12 of " + changedSections.length + "." : "")));
  else wrap.append(el("div", { class: "empty" }, "No section has more than one observed version."));

  const events = [];
  DATA.parts.forEach(p => p.change_events.forEach(e => events.push([p, e])));
  events.sort((a, b) => String(b[1].amendment_date).localeCompare(String(a[1].amendment_date)));
  wrap.append(el("h2", {}, "Latest rows in the source's change log"));
  if (events.length) wrap.append(el("div", { class: "card rows" }, events.slice(0, 10).map(([p, e]) => {
    const known = e.provision_id && byId.has(e.provision_id);
    return el("button", { type: "button", class: "rowbtn", disabled: !known, onclick: () => known && go(e.provision_id, null, "log") },
      el("span", { class: "when" }, e.amendment_date || "not stated"),
      el("span", { class: "what" }, el("b", {}, (e.unit_type || "unit") + " " + (e.identifier || "")), " ", el("span", {}, e.name || "")),
      e.removed ? el("span", { class: "pill bad" }, "removed") : e.substantive ? el("span", { class: "pill warn" }, "substantive") : el("span", { class: "pill" }, "not substantive"));
  })), el("p", { class: "muted small" }, "As the eCFR reports them. An amendment date in this log is the source's own label and has not been checked against the Federal Register."));
  else wrap.append(el("div", { class: "empty" }, "No change-log row is recorded."));
  return wrap;
}

// -- one section ------------------------------------------------------------------
function legalText(text, q) {
  const box = el("div", { class: "card legal" });
  for (const line of (text || "(no text)").split("\n")) {
    const found = /^((?:\([A-Za-z0-9]+\))+)/.exec(line);          // a leading designator is set apart; the characters are unchanged
    box.append(el("p", {}, found ? [el("span", { class: "dg" }, found[1]), marked(line.slice(found[1].length), q)] : marked(line, q)));
  }
  return box;
}
function diffView(rows) {
  const box = el("div", { class: "card diff" });
  let skipped = 0;
  const flush = () => { if (skipped) box.append(el("div", { class: "gap" }, plural(skipped, "unchanged line") + " hidden")); skipped = 0; };
  for (const [tag, line] of rows) {
    if (tag === " " && state.changedOnly) { skipped++; continue; }
    flush();
    box.append(el("div", { class: "ln " + (tag === "+" ? "a" : tag === "-" ? "d" : "same") }, el("i", {}, tag === " " ? "" : tag), el("span", {}, line || " ")));
  }
  flush();
  return box;
}
function table(headers, rows, mono) {
  return el("div", { class: "card", style: "overflow:auto" }, el("table", {}, el("thead", {}, el("tr", {}, headers.map(h => el("th", { scope: "col" }, h)))),
    el("tbody", {}, rows.map(r => el("tr", {}, r.map((c, i) => el("td", { class: mono && mono.includes(i) ? "mono" : null }, c === null || c === undefined ? "not stated" : c)))))));
}
function copyButton(text) {
  const button = el("button", { type: "button", class: "mini", onclick: () => {
    const done = ok => { button.textContent = ok ? "Copied" : "Select and copy"; setTimeout(() => { button.textContent = "Copy"; }, 1600); };
    try { navigator.clipboard.writeText(text).then(() => done(true), () => done(false)); } catch (e) { done(false); }
  } }, "Copy");
  return button;
}
function objectView(value) {
  // an object recorded as structured data is laid out as fields; anything else is shown as written
  let parsed = null;
  try { parsed = JSON.parse(value); } catch (e) { parsed = null; }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return el("div", { class: "o" }, value);
  return el("dl", { class: "fields" }, Object.keys(parsed).sort().map(k =>
    el("div", {}, el("dt", {}, k), el("dd", {}, typeof parsed[k] === "string" ? parsed[k] : JSON.stringify(parsed[k])))));
}
function section(part, s) {
  const index = state.version && state.version <= s.versions.length ? state.version - 1 : s.versions.length - 1;
  const version = index >= 0 ? s.versions[index] : null;
  const latest = part.snapshots[part.snapshots.length - 1] || "none";
  const events = part.change_events.filter(e => e.provision_id === s.id);
  const stale = s.approved_assertions.filter(a => a.stale_grounding).length;
  const wrap = el("div", { class: "wrap" });
  const sep = () => el("span", { class: "sep", "aria-hidden": "true" }, "/");
  wrap.append(el("nav", { class: "crumbs", "aria-label": "Where this section is" },
      HERE ? pageLink("linkish", SITE.home, "", "All parts") : el("button", { type: "button", class: "linkish", onclick: () => go(null) }, "All parts"), sep(),
      el("button", { type: "button", class: "linkish", onclick: () => goPart(part.id) }, part.citation), sep(), el("span", {}, s.citation)),
    el("h1", {}, s.citation + (s.heading ? " — " + s.heading : "")),
    el("div", { class: "chips" },
      s.shown_in_latest_snapshot ? el("span", { class: "pill ok dot" }, "Shown in the latest snapshot, " + latest) : el("span", { class: "pill bad dot" }, "Not shown in the latest snapshot, " + latest),
      el("span", { class: "pill" }, plural(s.versions.length, "observed version")),
      el("span", { class: "pill" + (s.approved_assertions.length ? " ok" : "") }, plural(s.approved_assertions.length, "approved assertion")),
      stale > 0 && el("span", { class: "pill warn" }, stale + " need re-review"),
      el("span", { class: "pill", title: "Unreviewed candidates are counted and never shown on this page" }, plural(s.unapproved_assertion_count, "unreviewed candidate") + ", not shown")),
    el("div", { class: "idline small" }, "Provision", el("code", {}, s.id), copyButton(s.id)));

  const counts = { text: null, changes: Math.max(0, s.versions.length - 1), timeline: s.history.length, references: s.cites.length, assertions: s.approved_assertions.length, log: events.length };
  const labels = { text: "Text", changes: "Changes", timeline: "Timeline", references: "References", assertions: "Assertions", log: "Change log" };
  wrap.append(el("div", { class: "tabs", role: "tablist", "aria-label": "Section views" }, TABS.map(t =>
    el("button", { type: "button", class: "tab", role: "tab", "aria-selected": String(state.tab === t), onclick: () => go(s.id, index + 1, t) },
      labels[t], counts[t] !== null && el("span", { class: "c" }, counts[t])))));

  const pane = el("div", { role: "tabpanel" });
  wrap.append(pane);
  const picker = () => s.versions.length > 1 && el("div", { class: "versions", role: "group", "aria-label": "Observed versions" }, s.versions.map((v, i) =>
    el("button", { type: "button", class: "ver" + (i === index ? " on" : ""), "aria-pressed": String(i === index), onclick: () => go(s.id, i + 1, state.tab) },
      el("b", {}, "Version " + (i + 1) + (i === s.versions.length - 1 ? " · newest" : "")), el("span", {}, v.first_observed + " → " + v.last_observed))));

  if (state.tab === "text") {
    if (!version) pane.append(el("div", { class: "empty" }, "No text was observed for this section."));
    else {
      pane.append(picker(), el("div", { class: "callout" }, "First seen in the snapshot of " + version.first_observed + ", last seen in " + version.last_observed +
        ". These are observation dates, not effective dates."));
      if (!version.hierarchy_reliable) pane.append(el("div", { class: "callout warn" }, "The paragraph structure of this version could not be parsed reliably. The text is shown as received."));
      pane.append(legalText(version.text, state.q), el("div", { class: "under" }, "Version ", el("code", {}, version.id)));
    }
  } else if (state.tab === "changes") {
    if (s.versions.length < 2) pane.append(el("div", { class: "empty" }, "Only one version of this section has been observed, so there is nothing to compare."));
    else {
      pane.append(picker());
      if (!version.diff_from_previous) pane.append(el("div", { class: "empty" }, "This is the first observed version. Choose a later one to see what changed from the version before it."));
      else pane.append(el("div", { class: "toolbar" },
          el("div", { class: "small muted" }, "Version " + (index + 1) + " compared with the version observed before it. Green lines were added, red lines removed."),
          el("label", { class: "check" }, el("input", { type: "checkbox", checked: state.changedOnly, onchange: e => { state.changedOnly = e.target.checked; render(); } }), "Changed lines only")),
        diffView(version.diff_from_previous));
    }
  } else if (state.tab === "timeline") {
    pane.append(el("div", { class: "callout" }, "What each snapshot showed, in order. No effective date is recorded for any entry: none has been sourced."));
    let seen = 0;                                  // history entries with text are the versions, in the same order
    pane.append(el("ol", { class: "timeline" }, s.history.map(h => {
      const n = h.version_id ? seen++ : -1;
      return el("li", { class: h.state === "present" ? "" : "absent" },
        el("div", { class: "tt" }, h.state === "present" ? "Present" + (n !== -1 ? ", version " + (n + 1) : "") : h.state === "absent" ? "Absent from the snapshots" : h.state),
        el("div", { class: "td" }, "Observed " + h.first_observed + " to " + h.last_observed + " · Effective date: unknown (not sourced)"),
        n !== -1 && el("button", { type: "button", class: "mini", style: "margin-top:6px", onclick: () => go(s.id, n + 1, "text") }, "Read this version"));
    })));
  } else if (state.tab === "references") {
    if (s.cites.length) pane.append(el("p", { class: "muted small" }, "Provisions named in the newest observed text, in the standard written forms only."),
      el("div", { class: "refs" }, s.cites.map(c => c.in_corpus && byId.has(c.target_id)
        ? el("button", { type: "button", class: "ref", onclick: () => go(c.target_id) }, c.citation || c.target_id)
        : c.in_corpus && c.page && pageHref(c.page) ? pageLink("ref", c.page, "#s=" + encodeURIComponent(c.target_id), c.citation || c.target_id)
        : el("span", { class: "ref" }, c.target_id + (c.in_corpus ? "" : " (not in the ingested corpus)")))));
    else pane.append(el("div", { class: "empty" }, s.shown_in_latest_snapshot ? "No reference was found in the standard written forms." : "References are not computed for text the latest snapshot does not show."));
  } else if (state.tab === "assertions") {
    if (!s.approved_assertions.length) pane.append(el("div", { class: "empty" }, "None. Nothing has been reviewed and approved for this section."));
    for (const a of s.approved_assertions) pane.append(el("div", { class: "card asrt" },
      el("div", { class: "chips", style: "margin:0" }, el("span", { class: "pill accent" }, a.predicate), el("span", { class: "pill ok dot" }, "Approved"),
        el("span", { class: "pill" }, "Source: " + a.source_legal_status),
        a.stale_grounding === null ? el("span", { class: "pill" }, "Re-review: unknown") : a.stale_grounding && el("span", { class: "pill warn" }, "Needs re-review")),
      objectView(a.object),
      a.quote ? el("blockquote", {}, a.quote) : el("p", { class: "muted small" }, "No quoted text."),
      a.stale_grounding && el("div", { class: "callout warn", style: "margin:12px 0 0" }, "The quoted text is no longer what the latest snapshot shows."),
      el("div", { class: "under" }, "Assertion ", el("code", {}, a.id))));
    pane.append(el("p", { class: "muted small" }, plural(s.unapproved_assertion_count, "unreviewed candidate") + " for this section. Unreviewed candidates are not shown on this page."));
  } else {
    if (events.length) pane.append(table(["Amendment date", "Issue date", "Substantive", "Removed"], events.map(e => [e.amendment_date, e.issue_date, flag(e.substantive), flag(e.removed)]), [0, 1]),
      el("p", { class: "muted small" }, "As the eCFR reports them. These dates are the source's labels, not confirmed effective dates."));
    else pane.append(el("div", { class: "empty" }, "No change-log row is recorded for this section."));
  }
  const order = part.sections.filter(x => x.shown_in_latest_snapshot || x.id === s.id), at = order.indexOf(s);
  const step = (x, cls, label) => x && el("button", { type: "button", class: "card " + cls, onclick: () => go(x.id) }, el("small", {}, label), el("b", {}, x.citation), el("span", {}, x.heading || "(no heading)"));
  if (order.length > 1) wrap.append(el("nav", { class: "pager", "aria-label": "Neighbouring sections" }, step(order[at - 1], "prev", "Previous section"), step(order[at + 1], "next", "Next section")));
  return wrap;
}

// -- drawing --------------------------------------------------------------------
function render() {
  readAddress();
  const found = state.id ? byId.get(state.id) : null, d = $("detail");
  if (found && state.part !== -1 && DATA.parts[state.part] !== found[0]) { state.part = DATA.parts.indexOf(found[0]); $("part").value = String(state.part); }
  const industry = state.industry && state.industry !== "all" ? indById.get(state.industry) : null;
  const part = state.partPage ? DATA.parts[partIndex.get(state.partPage)] : (!found && HERE) || null;
  if (part && DATA.parts[state.part] !== part) { state.part = partIndex.get(part.id); $("part").value = String(state.part); }
  d.replaceChildren(found ? section(found[0], found[1]) : part ? partPage(part) : industry ? industryPage(industry) : state.industry ? industryIndex() : overview());
  d.firstChild.append(footer());
  document.title = (found ? found[1].citation + " · " : part ? part.citation + " · " : industry ? industry.name + " · " : state.industry ? "Industries · " : "") + "RegKG canonical explorer";
  if (state.industry) $("nav-industries").setAttribute("aria-current", "page"); else $("nav-industries").removeAttribute("aria-current");
  if (state.industry) $("nav-sections").removeAttribute("aria-current"); else $("nav-sections").setAttribute("aria-current", "page");
  renderList();
}
$("notice").textContent = DATA.notice;
if (SITE) $("part").append(el("option", { value: "-1" }, HERE ? "All parts (home page)" : "All parts (" + DATA.counts.sections + " sections)"),
  ...SITE.parts.map((p, i) => el("option", { value: partIndex.has(p.id) ? String(partIndex.get(p.id)) : "page" + i }, p.citation + " (" + p.sections + ")")));
else $("part").append(el("option", { value: "-1" }, "All parts (" + DATA.counts.sections + " sections)"),
  ...DATA.parts.map((p, i) => el("option", { value: String(i) }, p.citation + " (" + p.sections.length + ")")));
if (HERE) { state.part = 0; $("part").value = "0"; }
if (SITE && SITE.index) { $("gone").closest("label").hidden = true; $("q").placeholder = "Search citations and headings"; }
$("part").addEventListener("change", e => {
  if (SITE && (e.target.value.startsWith("page") || (HERE && e.target.value === "-1"))) {     // another page of the site
    const to = e.target.value === "-1" ? SITE.home : SITE.parts[Number(e.target.value.slice(4))].page;
    e.target.value = String(state.part);
    return leave(to, "");
  }
  state.part = Number(e.target.value);
  if (state.part !== -1) goPart(DATA.parts[state.part].id); else if (state.partPage) go(null); else renderList();
});
$("gone").addEventListener("change", e => { state.gone = e.target.checked; renderList(); });
$("home").addEventListener("click", () => { if (HERE) return leave(SITE.home, ""); go(null); $("detail").scrollTop = 0; });
$("nav-sections").addEventListener("click", () => { go(null); $("detail").scrollTop = 0; });
if (HERE && SITE.has_industries) { $("nav-industries").hidden = false; $("nav-industries").addEventListener("click", () => leave(SITE.home, "#i=all")); }
if (IND) { $("nav-industries").hidden = false; $("nav-industries").addEventListener("click", () => { goIndustry("all"); $("detail").scrollTop = 0; }); }
// on a narrow screen the list of sections is folded away until it is asked for or a search is typed
function fold(open) { $("side").classList.toggle("open", open); $("listtoggle").setAttribute("aria-expanded", String(open)); }
$("listtoggle").addEventListener("click", () => fold(!$("side").classList.contains("open")));
let timer = null;
$("q").addEventListener("input", e => { clearTimeout(timer); timer = setTimeout(() => { state.q = e.target.value.trim().toLowerCase(); if (state.q) fold(true); render(); }, 120); });
$("q").addEventListener("keydown", e => {
  if (e.key === "Enter" || e.key === "ArrowDown") { const first = $("list").querySelector(".sec"); if (first) { e.preventDefault(); if (e.key === "Enter") first.click(); else first.focus(); } }
  if (e.key === "Escape") { e.target.value = ""; state.q = ""; render(); }
});
$("list").addEventListener("keydown", e => {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const items = [...$("list").querySelectorAll(".sec")], at = items.indexOf(document.activeElement);
  if (at === -1) return;
  e.preventDefault();
  const next = items[at + (e.key === "ArrowDown" ? 1 : -1)];
  if (next) next.focus(); else if (e.key === "ArrowUp") $("q").focus();
});
document.addEventListener("keydown", e => {
  const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);
  if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) { e.preventDefault(); $("q").focus(); $("q").select(); }
});
window.addEventListener("hashchange", () => {
  render(); $("detail").scrollTop = 0;
  if (state.id && window.matchMedia && matchMedia("(max-width: 860px)").matches) { fold(false); $("detail").scrollIntoView(); }   // one column: bring the section into view
});
render();
</script>
</body>
</html>
"""
