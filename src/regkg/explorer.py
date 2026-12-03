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


def collect(store, workflow) -> dict:
    """Everything the page shows, as plain data in a stable order."""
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
    known = {r[0]: r[1] for r in store.con.execute("SELECT id, citation FROM provisions")}
    parts = []
    for part in store.con.execute("SELECT id, citation FROM provisions WHERE kind='part' ORDER BY id").fetchall():
        snapshots = [r[0] for r in store.con.execute(
            "SELECT DISTINCT snapshot_date FROM snapshot_coverage WHERE part_id=? ORDER BY 1", (part["id"],))]
        events = [{k: e[k] for k in ("amendment_date", "issue_date", "unit_type", "identifier", "name", "substantive",
                                     "removed", "provision_id")}
                  for e in reconcile.change_events(store, part["id"])]
        sections = []
        rows = store.con.execute("SELECT id, citation FROM provisions WHERE parent_id=? AND kind='section' ORDER BY id",
                                 (part["id"],)).fetchall()
        for sec in sorted(rows, key=lambda r: (citations.section_key(r["id"]) or (0, "", 0, ""), r["id"])):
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
        parts.append({"id": part["id"], "citation": part["citation"], "snapshots": snapshots,
                      "change_events": events, "sections": sections})
    return {"notice": NOTICE, "parts": parts,
            "counts": {"parts": len(parts), "sections": sum(len(p["sections"]) for p in parts),
                       "versions": len({v["id"] for p in parts for s in p["sections"] for v in s["versions"]}),
                       "approved_assertions": len(all_approved), "unapproved_assertions": len(queued)}}


def embed(data: dict) -> str:
    """JSON that is safe inside a script element whatever the text contains."""
    return (json.dumps(data, sort_keys=True, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def build(store, workflow, out_path) -> dict:
    data = collect(store, workflow)
    html = TEMPLATE.replace("__DATA__", embed(data), 1)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(html)
    return dict(data["counts"], path=str(out_path), characters=len(html), contains_provision_text=True)


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RegKG canonical explorer</title>
<style>
:root { --ink:#1b1f24; --muted:#5b6672; --line:#d9dee4; --bg:#f6f7f9; --card:#fff; --accent:#1f5fa8; --add:#e6f4ea; --del:#fdecea; --warn:#fff4d6; }
* { box-sizing: border-box; }
body { margin:0; font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color:var(--ink); background:var(--bg); }
header { padding:14px 20px; background:var(--card); border-bottom:1px solid var(--line); }
header h1 { margin:0 0 4px; font-size:18px; }
.notice { background:var(--warn); border:1px solid #ecd58a; padding:8px 12px; border-radius:6px; margin:10px 0 0; font-size:13px; }
.counts { color:var(--muted); font-size:13px; }
main { display:grid; grid-template-columns:330px 1fr; gap:0; height:calc(100vh - 128px); }
nav { border-right:1px solid var(--line); background:var(--card); overflow:auto; padding:12px; }
nav input, nav select { width:100%; padding:7px 8px; margin-bottom:8px; border:1px solid var(--line); border-radius:6px; font:inherit; }
nav label { display:block; font-size:13px; color:var(--muted); margin-bottom:8px; }
nav label input { width:auto; margin:0 6px 0 0; }
nav button.sec { display:block; width:100%; text-align:left; background:none; border:0; border-bottom:1px solid var(--line); padding:7px 4px; font:inherit; cursor:pointer; color:var(--ink); }
nav button.sec:hover, nav button.sec.on { background:#eaf1f9; }
nav button.sec.gone { color:var(--muted); }
nav button.sec small { display:block; color:var(--muted); }
section#detail { overflow:auto; padding:18px 24px; }
h2 { font-size:18px; margin:0 0 2px; }
h3 { font-size:14px; margin:22px 0 6px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
.tag { display:inline-block; font-size:12px; padding:1px 8px; border-radius:10px; border:1px solid var(--line); margin-right:6px; background:var(--card); }
.tag.gone { background:var(--del); } .tag.ok { background:var(--add); }
pre.text { white-space:pre-wrap; background:var(--card); border:1px solid var(--line); border-radius:6px; padding:12px; font:14px/1.55 Georgia, serif; margin:0; }
table { border-collapse:collapse; width:100%; background:var(--card); font-size:13px; }
th, td { border:1px solid var(--line); padding:5px 8px; text-align:left; vertical-align:top; }
th { background:#eef1f4; }
.diff { background:var(--card); border:1px solid var(--line); border-radius:6px; font:13px/1.5 ui-monospace, Menlo, monospace; }
.diff div { padding:1px 10px; white-space:pre-wrap; }
.diff .a { background:var(--add); } .diff .d { background:var(--del); }
.vbtn { margin:0 6px 6px 0; padding:4px 10px; border:1px solid var(--line); border-radius:6px; background:var(--card); cursor:pointer; font:inherit; }
.vbtn.on { border-color:var(--accent); color:var(--accent); font-weight:600; }
a.ref { color:var(--accent); cursor:pointer; text-decoration:underline; }
.muted { color:var(--muted); } code { font-size:12px; word-break:break-all; }
@media (max-width: 800px) { main { grid-template-columns:1fr; height:auto; } nav { max-height:40vh; } }
</style>
</head>
<body>
<header>
  <h1>RegKG canonical explorer</h1>
  <div class="counts" id="counts"></div>
  <div class="notice" id="notice"></div>
</header>
<main>
  <nav>
    <select id="part" aria-label="Part"></select>
    <input id="filter" type="search" placeholder="Filter by citation, heading or text" aria-label="Filter sections">
    <label><input id="gone" type="checkbox">Include sections the latest snapshot no longer shows</label>
    <div id="list"></div>
  </nav>
  <section id="detail"></section>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
// Every string from the store goes through textContent. Nothing is ever parsed as markup.
function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") node.className = v; else if (k === "onclick") node.addEventListener("click", v); else node.setAttribute(k, v);
  }
  for (const kid of kids) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return node;
}
const byId = new Map();
DATA.parts.forEach(p => p.sections.forEach(s => byId.set(s.id, [p, s])));
let current = null, shownVersion = null;

function table(headers, rows) {
  return el("table", {}, el("thead", {}, el("tr", {}, ...headers.map(h => el("th", {}, h)))),
            el("tbody", {}, ...rows.map(r => el("tr", {}, ...r.map(c => el("td", {}, c == null ? "not stated" : c))))));
}
function flag(v) { return v === null || v === undefined ? "not stated" : (v ? "yes" : "no"); }

function renderList() {
  const part = DATA.parts[$("part").selectedIndex] || { sections: [] };
  const q = $("filter").value.trim().toLowerCase(), gone = $("gone").checked;
  const list = $("list"); list.replaceChildren();
  let n = 0;
  for (const s of part.sections) {
    if (!gone && !s.shown_in_latest_snapshot) continue;
    const last = s.versions[s.versions.length - 1];
    if (q && !(s.citation + " " + s.heading + " " + (last ? last.text : "")).toLowerCase().includes(q)) continue;
    n++;
    list.append(el("button", { class: "sec" + (s.shown_in_latest_snapshot ? "" : " gone") + (current === s.id ? " on" : ""),
      onclick: () => show(s.id) }, s.citation, el("small", {}, s.heading || "(no heading)")));
  }
  if (!n) list.append(el("p", { class: "muted" }, "No section matches."));
}

function show(id, versionId) {
  const found = byId.get(id); if (!found) return;
  const [part, s] = found; current = id;
  $("part").selectedIndex = DATA.parts.indexOf(part);
  if (!s.shown_in_latest_snapshot) $("gone").checked = true;
  const version = s.versions.find(v => v.id === versionId) || s.versions[s.versions.length - 1];
  shownVersion = version ? version.id : null;
  const d = $("detail"); d.replaceChildren();
  d.append(el("h2", {}, s.citation + (s.heading ? " — " + s.heading : "")), el("p", {}, el("code", {}, s.id)));
  const latest = part.snapshots[part.snapshots.length - 1];
  d.append(el("p", {},
    s.shown_in_latest_snapshot ? el("span", { class: "tag ok" }, "shown in the latest snapshot (" + latest + ")")
                               : el("span", { class: "tag gone" }, "not shown in the latest snapshot (" + latest + ")"),
    el("span", { class: "tag" }, s.versions.length + " observed version" + (s.versions.length === 1 ? "" : "s")),
    el("span", { class: "tag" }, s.approved_assertions.length + " approved assertion" + (s.approved_assertions.length === 1 ? "" : "s")),
    el("span", { class: "tag" }, s.unapproved_assertion_count + " unreviewed candidate" + (s.unapproved_assertion_count === 1 ? "" : "s") + " (not shown)")));

  d.append(el("h3", {}, "Text as observed"));
  if (version) {
    if (s.versions.length > 1) d.append(el("div", {}, ...s.versions.map(v =>
      el("button", { class: "vbtn" + (v.id === version.id ? " on" : ""), onclick: () => show(id, v.id) },
         v.first_observed + " to " + v.last_observed))));
    d.append(el("p", { class: "muted" }, "First seen in the snapshot of " + version.first_observed + ", last seen in " + version.last_observed +
      ". These are observation dates, not effective dates." + (version.hierarchy_reliable ? "" : " The paragraph structure of this version could not be parsed reliably.")));
    d.append(el("pre", { class: "text" }, version.text || "(no text)"), el("p", { class: "muted" }, "Version ", el("code", {}, version.id)));
    if (version.diff_from_previous) {
      d.append(el("h3", {}, "Difference from the previous observed version"));
      d.append(el("div", { class: "diff" }, ...version.diff_from_previous.map(([tag, line]) =>
        el("div", { class: tag === "+" ? "a" : tag === "-" ? "d" : "" }, tag + " " + line))));
    }
  } else d.append(el("p", { class: "muted" }, "No text was observed."));

  d.append(el("h3", {}, "Observed timeline"));
  d.append(table(["State", "First observed", "Last observed", "Effective date"],
    s.history.map(h => [h.state, h.first_observed, h.last_observed, "unknown (not sourced)"])));

  d.append(el("h3", {}, "Provisions this text refers to"));
  if (s.cites.length) d.append(el("ul", {}, ...s.cites.map(c => el("li", {},
      c.in_corpus && byId.has(c.target_id) ? el("a", { class: "ref", onclick: () => show(c.target_id) }, c.citation || c.target_id)
                                           : el("span", {}, c.target_id + (c.in_corpus ? "" : " (not in the ingested corpus)"))))));
  else d.append(el("p", { class: "muted" }, s.shown_in_latest_snapshot ? "None found in the standard written forms." : "Not computed for text the latest snapshot does not show."));

  d.append(el("h3", {}, "Approved assertions"));
  if (s.approved_assertions.length) d.append(table(["Predicate", "Object", "Quoted text", "Source status", "Needs re-review"],
      s.approved_assertions.map(a => [a.predicate, a.object, a.quote || "(none)", a.source_legal_status,
        a.stale_grounding === null ? "unknown" : (a.stale_grounding ? "yes: the quoted text is no longer what the snapshot shows" : "no")])));
  else d.append(el("p", { class: "muted" }, "None. Nothing has been reviewed and approved for this section."));

  const events = part.change_events.filter(e => e.provision_id === s.id);
  d.append(el("h3", {}, "eCFR change-log rows for this section"));
  if (events.length) d.append(table(["Amendment date", "Issue date", "Substantive", "Removed"],
      events.map(e => [e.amendment_date, e.issue_date, flag(e.substantive), flag(e.removed)])));
  else d.append(el("p", { class: "muted" }, "None recorded."));
  renderList();
}

$("notice").textContent = DATA.notice;
$("counts").textContent = DATA.counts.parts + " parts, " + DATA.counts.sections + " sections, " + DATA.counts.versions +
  " observed versions, " + DATA.counts.approved_assertions + " approved assertions, " + DATA.counts.unapproved_assertions + " unreviewed candidates (not shown).";
DATA.parts.forEach(p => $("part").append(el("option", {}, p.citation + " — snapshots " + (p.snapshots[0] || "none") + " to " + (p.snapshots[p.snapshots.length - 1] || "none"))));
$("part").addEventListener("change", () => { current = null; $("detail").replaceChildren(el("p", { class: "muted" }, "Choose a section.")); renderList(); });
$("filter").addEventListener("input", renderList);
$("gone").addEventListener("change", renderList);
$("detail").append(el("p", { class: "muted" }, "Choose a section."));
renderList();
</script>
</body>
</html>
"""
