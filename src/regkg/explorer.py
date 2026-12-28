"""Offline explorer over the canonical store: one self-contained HTML file.

A projection like the others: everything in it is read from the canonical store,
it is rebuilt rather than edited, and identical stores give identical files.
It shows provisions as observed (text, version history, differences, change-log
rows, cross-references) and *approved* assertions. Unapproved assertions appear
only as a count per section, never with their content.

The page embeds provision text, so it is written to the working directory and
is not committed. Text from sources is untrusted: it travels as JSON inside a
script element (with ``<`` escaped) and reaches the page as text nodes only. The
page loads nothing from the network and its policy forbids it.

The page's script is React components (``ui/src/app.jsx``) bundled with React
into ``explorer_app.js`` beside this file (ADR 0026). The bundle is committed, so
building a page needs Python only.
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
    html = page_template().replace("__DATA__", embed(data), 1)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(html)
    return dict(data["counts"], path=str(out_path), characters=len(html), contains_provision_text=True)


APP = Path(__file__).with_name("explorer_app.js")
_INLINE_UNSAFE = ("</script", "<!--", "__DATA__", "__APP__")


def app_script() -> str:
    """The page's script: ``ui/src/app.jsx`` bundled with React by ``ui/build.mjs`` and committed beside this file.

    It goes inside a script element, so it may not close that element or open a comment; the bundler checks the
    same and this refuses a file that was edited by hand into something else."""
    text = APP.read_text(encoding="utf-8").strip()
    lowered = text.lower()
    for bad in _INLINE_UNSAFE:
        if bad.lower() in lowered:
            raise ValueError(f"{APP.name} contains {bad!r} and cannot be put inline")
    return text


def page_template(shell: str = None) -> str:
    """The shell with the script in place. The data marker is left for the caller and still occurs once."""
    shell = TEMPLATE if shell is None else shell
    if shell.count("__APP__") != 1 or shell.count("__DATA__") != 1:
        raise ValueError("the shell must hold the script marker and the data marker once each")
    return shell.replace("__APP__", app_script(), 1)


def without_app(page: str) -> str:
    """A built page without the bundled script: what this project wrote into it, for checks on our own text."""
    return page.replace(app_script(), "", 1)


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
#root { display:contents; }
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
<div id="root"></div>
<noscript><div class="notice" role="note">This page needs JavaScript to show the text it holds.</div></noscript>
<script id="data" type="application/json">__DATA__</script>
<script>__APP__</script>
</body>
</html>
"""
