// The explorer page's script, as React components. `npm run build` bundles this file with React into
// src/regkg/explorer_app.js, which the page builder puts inline: the page stays one file and loads nothing.
// Every string from the store is given to React as a text child. Nothing is ever parsed as markup.
import { useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";

const DATA = JSON.parse(document.getElementById("data").textContent);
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
function PageLink({ cls, page, hash, children }) { const href = pageHref(page, hash); return href ? <a className={cls} href={href}>{children}</a> : <span className={cls}>{children}</span>; }
function leave(page, hash) { const href = pageHref(page, hash); if (href) location.assign(href); }
const START = { partPage: null, part: HERE ? 0 : -1, q: "", gone: false, id: null, version: null, tab: "text", changedOnly: false, industry: null, eco: null, heldOnly: false, open: false };

// -- theme -----------------------------------------------------------------
function storedTheme() {
  let saved = null;
  try { saved = localStorage.getItem("regkg-theme"); } catch (e) { saved = null; }
  return saved === "dark" || saved === "light" ? saved : (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}
function applyTheme(name) {
  document.documentElement.setAttribute("data-theme", name);
  try { localStorage.setItem("regkg-theme", name); } catch (e) { /* storage may be unavailable for a local file */ }
}
applyTheme(storedTheme());

// -- address: the selected section, version and tab live in the fragment, so back and forward work ------------
function readAddress() {
  const params = new URLSearchParams(location.hash.slice(1));
  const s = params.get("s"), industry = params.get("i");
  const id = s && byId.has(s) ? s : null;
  const part = params.get("p");
  const partPage = !id && part && partIndex.has(part) ? part : null;
  return { id, partPage,
    industry: !id && !partPage && IND && industry ? (indById.has(industry) ? industry : "all") : null,
    version: /^[0-9]+$/.test(params.get("v") || "") ? Number(params.get("v")) : null,   // position: an ID can recur when text returns
    tab: TABS.includes(params.get("t")) ? params.get("t") : "text" };
}
// What is drawn follows the address; the part chosen in the list follows the section or part that is open.
function settle(before) {
  const state = { ...before, ...readAddress() };
  const found = state.id ? byId.get(state.id) : null;
  if (found && state.part !== -1 && DATA.parts[state.part] !== found[0]) state.part = DATA.parts.indexOf(found[0]);
  const part = state.partPage ? DATA.parts[partIndex.get(state.partPage)] : (!found && HERE) || null;
  if (part && DATA.parts[state.part] !== part) state.part = partIndex.get(part.id);
  return state;
}
function go(id, version, tab) {
  const params = new URLSearchParams();
  if (id) params.set("s", id);
  if (id && version) params.set("v", String(version));
  if (id && tab && tab !== "text") params.set("t", tab);
  const next = "#" + params.toString();
  if (next !== (location.hash || "#")) location.hash = next;
}
function goPart(id) { const next = "#p=" + encodeURIComponent(id); if (next !== location.hash) location.hash = next; }
function goIndustry(id) { const next = "#i=" + encodeURIComponent(id || "all"); if (next !== location.hash) location.hash = next; }
const toTop = () => { const d = document.getElementById("detail"); if (d) d.scrollTop = 0; };

// -- industries: discovery scopes and what is held for them. Never a statement that a provision applies -------------
const STATE_LABEL = { complete: "held", partial: "partly held", not_attempted: "not loaded" };
const NOT_LOADED = "not loaded";
// "partly" = text loaded, some committed record missing (the table names the state per part)
const heldLine = t => t.complete + " of " + plural(t.expected, "selected part") + " held" + (t.partial ? ", " + t.partial + " partly" : "");
const words = s => String(s).replace(/[-_]/g, " ");
function Meter({ t }) {
  const share = t.expected ? t.complete / t.expected : 0;
  return <div className="meter" role="img" aria-label={t.complete + " of " + t.expected + " selected parts held"}><i style={{ width: Math.round(share * 100) + "%" }} /></div>;
}
function Stat({ n, label, sub }) { return <div className="card stat"><div className="n">{n.toLocaleString("en-US")}</div><div className="l">{label}</div>{sub && <div className="s">{sub}</div>}</div>; }
function Table({ headers, rows, mono }) {
  return <div className="card" style={{ overflow: "auto" }}><table><thead><tr>{headers.map((h, i) => <th scope="col" key={i}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r, n) => <tr key={n}>{r.map((c, i) => <td key={i} className={mono && mono.includes(i) ? "mono" : null}>{c === null || c === undefined ? "not stated" : c}</td>)}</tr>)}</tbody></table></div>;
}
function IndustryIndex({ state, set }) {
  const t = IND.totals;
  const ecosystems = [...new Set(IND.industries.flatMap(i => i.ecosystems))].sort();
  const press = (label, on, act) => <button type="button" className="ghost" aria-pressed={on ? "true" : "false"} onClick={act} key={label}>{label}</button>;
  const shown = IND.industries.filter(i => (!state.eco || i.ecosystems.includes(state.eco)) && (!state.heldOnly || i.targets.attempted > 0)
    && (!state.q || (i.name + " " + i.legacy_aliases.join(" ") + " " + i.authorities.join(" ")).toLowerCase().includes(state.q)));
  return <>
    <div className="eyebrow">{"Industries · taxonomy " + IND.taxonomy_version}</div><h1>Where to look, by industry</h1>
    <p className="lead">{IND.notice}</p>
    <div className="stats">
      <Stat n={t.industries} label="Industry profiles" /><Stat n={t.unique_targets} label="Selected parts" sub="each counted once" />
      <Stat n={t.unique_targets_complete} label="Parts held" sub="ingested, not reviewed" />
      <Stat n={t.unique_targets - t.unique_targets_complete - t.unique_targets_partial} label="Parts not loaded" />
      <Stat n={t.unresolved_targets} label="Unresolved targets" sub="named only in words" /></div>
    <div className="filters">
      {press("All", !state.eco && !state.heldOnly, () => set({ eco: null, heldOnly: false }))}
      {press("With a held part", state.heldOnly, () => set({ heldOnly: !state.heldOnly }))}
      {ecosystems.map(e => press(words(e), state.eco === e, () => set({ eco: state.eco === e ? null : e })))}</div>
    {!shown.length && <div className="empty">No industry profile matches.</div>}
    <div className="parts">{shown.map(i => <button type="button" className="card part ind" onClick={() => goIndustry(i.industry_id)} key={i.industry_id}>
      <div><div className="t"><span>{i.name}</span><span className="rank">{"#" + i.rank}</span></div>
        <div className="d">{i.authorities.slice(0, 4).join(", ") + (i.authorities.length > 4 ? ", +" + (i.authorities.length - 4) : "")}</div></div>
      {i.targets.expected ? <Meter t={i.targets} /> : null}
      <div className="d">{i.targets.expected ? heldLine(i.targets) : "No part-level target selected yet"}</div>
      <div className="chips" style={{ margin: 0 }}>
        {i.state_primary ? <span className="pill warn">mostly state law, not covered</span> : null}
        {i.unresolved_targets.length > 0 && <span className="pill">{i.unresolved_targets.length + " unresolved"}</span>}
        <span className="pill">unreviewed profile</span></div></button>)}</div>
    <p className="muted small">The grouping into ecosystems and every list on these pages is a proposal that no legal reviewer has checked. The share shown is of the parts a profile names, not of the law that governs the industry.</p>
  </>;
}
function ListCard({ title, items, mono }) {
  return <div className="card"><h3>{title}</h3>{items.length ? <ul className={mono ? "mono small" : null}>{items.map((x, n) => <li key={n}>{x}</li>)}</ul> : <span className="muted">none listed</span>}</div>;
}
function IndustryPage({ i }) {
  const t = i.targets;
  const name = id => nameOf(id) ? <span className="nmcell">{nameOf(id)}</span> : null;
  return <>
    <button type="button" className="linkish" onClick={() => goIndustry("all")}>← All industries</button>
    <div className="eyebrow" style={{ marginTop: "14px" }}>{"Industry profile #" + i.rank + " · " + i.ecosystems.map(words).join(", ")}</div><h1>{i.name}</h1>
    <p className="lead">{IND.notice}</p>
    <div className="chips">
      <span className="pill">unreviewed profile</span>
      <span className="pill accent">{t.expected ? heldLine(t) : "no part-level target selected"}</span>
      <span className="pill">{"stage " + i.maturity.lowest_slice + (i.maturity.highest_slice !== i.maturity.lowest_slice ? " to " + i.maturity.highest_slice : "")}</span>
      {i.state_primary ? <span className="pill warn">mostly state law, not covered</span> : null}</div>
    <p className="muted small mono">{i.canonical_id}</p>
    <h2>Selected federal parts</h2>
    {i.slices.length ? <>
      <Table headers={["Part", "Held", "Stage", "Sections", "Approved assertions", "Not approved", "Also selected by"]} rows={i.slices.map(s => {
        const inPage = partIndex.has(s.target_id);                                // on a site, a held part is another page
        return [inPage ? <><button type="button" className="linkish" title="Open this part" onClick={() => goPart(s.target_id)}>{s.citation}</button>{name(s.target_id)}</>
            : sitePart.has(s.target_id) ? <><PageLink cls="linkish" page={sitePart.get(s.target_id).page} hash="">{s.citation}</PageLink>{name(s.target_id)}</> : s.citation,
          <span className={"pill" + (s.state === "complete" ? " accent" : s.state === "partial" ? " warn" : "")}>{STATE_LABEL[s.state] || s.state}</span>,
          s.level, s.sections === null ? NOT_LOADED : s.sections, s.approved_assertions === null ? NOT_LOADED : s.approved_assertions,
          s.unapproved_assertions === null ? NOT_LOADED : s.unapproved_assertions + ", not shown",
          s.shared_with.length ? s.shared_with.map(o => indById.has(o) ? indById.get(o).name : o).join(", ") : "—"];
      })} />
      <p className="muted small">{"Every target is a candidate nobody has checked against the industry. \"Held\" means the part's text was loaded and its records committed; it has not been reviewed. A held or partly held part opens when you select its name. \"Partly held\" means the text was loaded but one of the part's committed records is missing. \"Not loaded\" means this page has no text for the part: it says nothing about what the part contains. A part selected by several industries is stored once. Stages: " +
        Object.entries(IND.levels).map(([k, v]) => k + " " + v).join("; ") + "."}</p></>
      : <div className="empty">This profile names no single CFR part yet, so nothing can be planned or counted for it.</div>}
    {i.unresolved_targets.length > 0 && <>
      <h2>Named but not resolved to a part</h2>
      <Table headers={["As written in the brief", "Kind"]} rows={i.unresolved_targets.map(u => [u.text, words(u.kind)])} />
      <p className="muted small">Ranges, chapters, statutes and non-federal sources are outside the count above until a person resolves them.</p></>}
    <h2>Profile</h2>
    <div className="cols">
      <ListCard title="Authorities named" items={i.authorities} />
      <ListCard title="Themes" items={i.regulatory_themes} />
      <ListCard title="Facts an assessment would need" items={i.required_facts.map(words)} />
      <ListCard title="NAICS candidates, fit unreviewed" items={i.naics_candidates.map(n => n.code + " (NAICS " + n.vintage + ")")} mono />
      <ListCard title="Jurisdiction layers" items={Object.entries(i.jurisdiction).map(([k, v]) => k + ": " + v)} />
      <ListCard title="Seed labels that resolve here" items={i.legacy_aliases} /></div>
    <p className="muted small">A NAICS code describes an establishment at most. No code, label or profile on this page establishes that a provision applies.</p>
  </>;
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
    out.push(<mark key={out.length}>{text.slice(hit[0], hit[1])}</mark>);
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
function matches(state) {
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
function IndexList({ q }) {
  const rows = useMemo(() => SITE.index.filter(r => !q || hitAt((r[1] + " " + r[2]).toLowerCase(), q, 0) !== null), [q]);
  const out = [];
  let group = null;
  for (const [id, citation, heading, at] of rows.slice(0, LIMIT)) {
    const part = SITE.parts[at];
    if (at !== group) { group = at; out.push(<div className="group" key={"g" + at}>{part.citation}</div>); }
    out.push(<PageLink cls="sec" page={part.page} hash={"#s=" + encodeURIComponent(id)} key={id}>
      <span className="cite">{marked(citation, q)}</span><span className="head">{marked(heading || "(no heading)", q)}</span></PageLink>);
  }
  return <>
    <div className="listmeta" id="listmeta" aria-live="polite">{plural(rows.length, "section") + (q ? " with “" + q + "” in the citation or heading" : "") +
      (rows.length > LIMIT ? ". Showing the first " + LIMIT + "; narrow the search to see the rest." : "") + (q ? ". Text is searched on each part's page." : "")}</div>
    <ListBox>{out}{!rows.length && <div className="empty" style={{ margin: "12px 6px" }}>{q ? "No citation or heading matches. The text of a part is searched on that part's page." : "No sections to list."}</div>}</ListBox>
  </>;
}
// Arrow keys move through the list; above the first entry is the search box.
function ListBox({ children }) {
  const onKeyDown = e => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = [...e.currentTarget.querySelectorAll(".sec")], at = items.indexOf(document.activeElement);
    if (at === -1) return;
    e.preventDefault();
    const next = items[at + (e.key === "ArrowDown" ? 1 : -1)];
    if (next) next.focus(); else if (e.key === "ArrowUp") document.getElementById("q").focus();
  };
  return <div id="list" onKeyDown={onKeyDown}>{children}</div>;
}
function SectionList({ state }) {
  const found = useMemo(() => matches(state), [state.part, state.q, state.gone, state.id]);
  const box = useRef(null);
  useEffect(() => {
    const on = document.querySelector("#list .sec.on");
    if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
  });
  const out = [];
  let group = null;
  for (const { part, s, snip } of found.slice(0, LIMIT)) {
    if (part !== group && state.part === -1 && DATA.parts.length > 1) { group = part; out.push(<div className="group" key={"g" + part.id}>{part.citation}</div>); }
    out.push(<button type="button" className={"sec" + (s.shown_in_latest_snapshot ? "" : " gone") + (state.id === s.id ? " on" : "")}
        aria-current={state.id === s.id ? "true" : null} data-id={s.id} onClick={() => go(s.id)} key={s.id}>
      <span className="cite">{marked(s.citation, state.q)}</span>
      <span className="badges">
        {s.versions.length > 1 && <span className="pill accent" title="Observed versions">{s.versions.length + " versions"}</span>}
        {s.approved_assertions.length > 0 && <span className="pill ok" title="Approved assertions">{s.approved_assertions.length + " approved"}</span>}
        {!s.shown_in_latest_snapshot && <span className="pill bad">not shown</span>}</span>
      <span className="head">{marked(s.heading || "(no heading)", state.q)}</span>
      {snip && <span className="snip">{marked(snip, state.q)}</span>}</button>);
  }
  return <>
    <div className="listmeta" id="listmeta" aria-live="polite" ref={box}>{plural(found.length, "section") + (state.q ? " matching “" + state.q + "”" : "") +
      (found.length > LIMIT ? ". Showing the first " + LIMIT + "; narrow the search to see the rest." : "")}</div>
    <ListBox>{out}{!found.length && <div className="empty" style={{ margin: "12px 6px" }}>{state.q ? "No section matches this search." : "No sections to list."}</div>}</ListBox>
  </>;
}

// -- one part ------------------------------------------------------------------
function PartPage({ p }) {
  const shown = p.sections.filter(s => s.shown_in_latest_snapshot).length, changed = p.sections.filter(s => s.versions.length > 1).length;
  const approved = p.sections.reduce((n, s) => n + s.approved_assertions.length, 0), pending = p.sections.reduce((n, s) => n + s.unapproved_assertion_count, 0);
  const by = IND ? IND.industries.filter(i => i.slices.some(s => s.target_id === p.id)) : HERE ? SITE.selected_by : [];
  const title = p.citation.split(" ")[0];
  return <>
    {HERE ? <PageLink cls="linkish" page={SITE.home} hash="">← All parts</PageLink> : <button type="button" className="linkish" onClick={() => go(null)}>← All parts</button>}
    <div className="eyebrow" style={{ marginTop: "14px" }}>{"Part" + (TITLES[title] ? " \u00b7 Title " + title + ", " + TITLES[title] : "")}</div><h1>{p.citation}</h1>
    {partName(p.heading) && <p className="sub">{partName(p.heading)}</p>}
    <p className="lead">Every section of this part as it was observed. Dates on this page say when a snapshot was taken, not when a rule took effect. Nothing here has been reviewed unless an approved assertion says so.</p>
    <p className="muted small">{p.snapshots.length ? plural(p.snapshots.length, "snapshot") + ", " + p.snapshots[0] + " to " + p.snapshots[p.snapshots.length - 1] : "no snapshot"}</p>
    <div className="stats"><Stat n={shown} label="Sections shown" /><Stat n={changed} label="With several versions" /><Stat n={p.sections.length - shown} label="No longer shown" />
      <Stat n={approved} label="Approved assertions" sub="approved by people" /><Stat n={pending} label="Unreviewed candidates" sub="counted, never shown" /></div>
    {by.length > 0 && <>
      <h2>Selected by</h2>
      <div className="chips">{by.map(i => IND ? <button type="button" className="ref" onClick={() => goIndustry(i.industry_id)} key={i.industry_id}>{i.name}</button>
        : <PageLink cls="ref" page={SITE.home} hash={"#i=" + encodeURIComponent(i.industry_id)} key={i.industry_id}>{i.name}</PageLink>)}</div>
      <p className="muted small">An industry profile lists places to look. Being selected by a profile does not mean this part applies to a company in that industry.</p></>}
    <h2>Sections</h2>
    {!p.sections.length ? <div className="empty">No section is recorded for this part.</div>
      : <Table headers={["Section", "Heading", "Observed versions", "First observed", "In the latest snapshot"]} rows={p.sections.map(s => [
        <button type="button" className="linkish" onClick={() => go(s.id)}>{s.citation}</button>, s.heading || "(no heading)", s.versions.length,
        s.history.length ? s.history[0].first_observed : "not stated",
        <span className={"pill " + (s.shown_in_latest_snapshot ? "ok" : "bad")}>{s.shown_in_latest_snapshot ? "yes" : "no"}</span>])} />}
  </>;
}

// -- overview -------------------------------------------------------------------
// Names are shown as the source writes them. A part's heading repeats its number ("PART 820—…"): only that prefix is left off.
const TITLES = DATA.titles || {};
const partName = h => { const m = /^PART [0-9A-Za-z]+\s*[\u2014\u2013-]+\s*(.+)$/.exec(h || ""); return m ? m[1] : (h || ""); };
const nameOf = id => { const p = partIndex.has(id) ? DATA.parts[partIndex.get(id)] : sitePart.get(id); return p ? partName(p.heading) : ""; };
const titleOf = c => { const m = /^([0-9]+) CFR/.exec(c || ""); return m ? Number(m[1]) : 0; };
const partNo = c => { const m = /part ([0-9]+)/.exec(c || ""); return m ? Number(m[1]) : 0; };
// Parts in citation order, under their CFR title when there are several titles. A filter that names a part narrows them.
function PartGroups({ items, card, q }) {
  const hit = q ? items.filter(p => (p.citation + " " + (p.heading || "")).toLowerCase().includes(q)) : items, shown = hit.length ? hit : items;
  const sorted = shown.slice().sort((a, b) => (titleOf(a.citation) - titleOf(b.citation)) || (partNo(a.citation) - partNo(b.citation)) || a.id.localeCompare(b.id));
  const groups = new Map();
  for (const p of sorted) { const k = titleOf(p.citation); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(p); }
  if (groups.size < 2) return <div className="parts">{sorted.map(card)}</div>;
  const jump = k => { const to = document.getElementById("title-" + k); if (to) to.scrollIntoView({ block: "start" }); };
  return <>
    <div className="filters" role="group" aria-label="Jump to a title">{[...groups].map(([k, list]) =>
      <button type="button" className="ghost" title={TITLES[k] || null} onClick={() => jump(k)} key={k}>{"Title " + k + " "}<span className="muted">{list.length}</span></button>)}</div>
    {[...groups].map(([k, list]) => [
      <h3 className="tgroup" id={"title-" + k} key={"h" + k}>{"Title " + k + (TITLES[k] ? " \u00b7 " + TITLES[k] : " CFR")}<span>{plural(list.length, "part")}</span></h3>,
      <div className="parts" key={"p" + k}>{list.map(card)}</div>])}
  </>;
}
function Footer() {
  const col = (head, text) => <div><b>{head}</b><p>{text}</p></div>;
  return <footer className="about">
    {col("What this is", "A research prototype that keeps each version of regulatory text with the dates on which it was observed.")}
    {col("Source", "The text comes from eCFR snapshots. The eCFR is an editorial compilation, not an official edition of the Code of Federal Regulations.")}
    {col("What it is not", "Not legal advice and not a statement of the law in force. Observation dates are not effective dates, and nothing is reviewed unless an approved assertion says so.")}</footer>;
}
function Overview({ q }) {
  const c = DATA.counts;
  const span = SITE ? SITE.parts.map(p => [p.citation, p.first_snapshot, p.last_snapshot]) : DATA.parts.map(p => [p.citation, p.snapshots[0], p.snapshots[p.snapshots.length - 1]]);
  const titles = new Set(span.map(r => titleOf(r[0]))).size, firsts = span.map(r => r[1]).filter(Boolean).sort(), lasts = span.map(r => r[2]).filter(Boolean).sort();
  const how = (n, head, text) => <div className="card"><span className="num" aria-hidden="true">{n}</span><b>{head}</b><p>{text}</p></div>;
  const kv = (a, b, d) => <div className="kv">
    <div><b>{a}</b><span>sections shown</span></div><div><b>{b}</b><span>with several versions</span></div><div><b>{d}</b><span>no longer shown</span></div></div>;
  const top = <>
    <div className="card hero"><div className="eyebrow">Overview</div><h1>Federal regulatory text, version by version</h1>
      <p className="lead">Browse each section as it was observed, compare its observed versions, and see which assertions a reviewer has approved. Dates on this page say when a snapshot was taken, not when a rule took effect.</p>
      <div className="facts">
        <span className="pill accent">{plural(c.parts, "part") + " in " + plural(titles, "CFR title")}</span>
        {lasts.length > 0 && <span className="pill">{"Snapshots observed " + firsts[0] + " to " + lasts[lasts.length - 1]}</span>}
        <span className={"pill" + (c.approved_assertions ? " ok" : " warn")}>{c.approved_assertions ? plural(c.approved_assertions, "approved assertion") : "Nothing reviewed yet"}</span></div></div>
    <h2>What the ingested snapshots contain</h2>
    <div className="stats">
      <Stat n={c.parts} label="Parts" /><Stat n={c.sections} label="Sections" /><Stat n={c.versions} label="Observed versions" />
      <Stat n={c.approved_assertions} label="Approved assertions" sub="approved by people" />
      <Stat n={c.unapproved_assertions} label="Unreviewed candidates" sub="counted, never shown" /></div>
    <h2>How to read it</h2>
    <div className="how">
      {how(1, "Observed, not enacted", "Each section is kept as every snapshot showed it. A date says when the text was observed, never when a rule took effect.")}
      {how(2, "Changes, line by line", "Where the observed text changed, the versions are compared line by line and set out on a timeline.")}
      {how(3, "Reviewed claims only", "Only assertions a reviewer approved are shown. Unreviewed candidates are counted and never shown.")}</div>
    <h2>Parts</h2>
  </>;
  if (SITE) return <>
    {top}
    {!SITE.parts.length && <div className="empty">The store holds no part yet.</div>}
    <PartGroups items={SITE.parts} q={q} card={p => <PageLink cls="card part" page={p.page} hash="" key={p.id}>
      <div><div className="t">{p.citation}</div>{partName(p.heading) && <div className="nm">{partName(p.heading)}</div>}
        <div className="d">{p.snapshots ? plural(p.snapshots, "snapshot") + ", " + p.first_snapshot + " to " + p.last_snapshot : "no snapshot"}</div></div>
      {kv(p.shown, p.several_versions, p.sections - p.shown)}</PageLink>} />
    <p className="muted small" style={{ marginTop: "18px" }}>Each part has its own page with the text of its sections. Search on this page looks at citations and headings; the text of a part is searched on its page.</p>
  </>;

  const changedSections = [];
  DATA.parts.forEach(p => p.sections.forEach(s => { if (s.versions.length > 1) changedSections.push(s); }));
  changedSections.sort((a, b) => b.versions[b.versions.length - 1].first_observed.localeCompare(a.versions[a.versions.length - 1].first_observed) || a.id.localeCompare(b.id));
  const events = [];
  DATA.parts.forEach(p => p.change_events.forEach(e => events.push([p, e])));
  events.sort((a, b) => String(b[1].amendment_date).localeCompare(String(a[1].amendment_date)));
  return <>
    {top}
    {!DATA.parts.length && <div className="empty">The store holds no part yet.</div>}
    <PartGroups items={DATA.parts} q={q} card={p => {
      const shown = p.sections.filter(s => s.shown_in_latest_snapshot).length, changed = p.sections.filter(s => s.versions.length > 1).length;
      return <button type="button" className="card part" onClick={() => goPart(p.id)} key={p.id}>
        <div><div className="t">{p.citation}</div>{partName(p.heading) && <div className="nm">{partName(p.heading)}</div>}
          <div className="d">{p.snapshots.length ? plural(p.snapshots.length, "snapshot") + ", " + p.snapshots[0] + " to " + p.snapshots[p.snapshots.length - 1] : "no snapshot"}</div></div>
        {kv(shown, changed, p.sections.length - shown)}</button>;
    }} />
    <h2>Sections whose observed text changed</h2>
    {changedSections.length ? <>
      <div className="card rows">{changedSections.slice(0, 12).map(s => {
        const last = s.versions[s.versions.length - 1];
        return <button type="button" className="rowbtn" onClick={() => go(s.id, s.versions.length, "changes")} key={s.id}>
          <span className="when">{last.first_observed}</span>
          <span className="what"><b>{s.citation}</b>{" "}<span>{s.heading}</span></span>
          <span className="pill accent">{s.versions.length + " versions"}</span></button>;
      })}</div>
      <p className="muted small">{"The date is the first snapshot in which the newest observed text appears. " +
        (changedSections.length > 12 ? "Showing 12 of " + changedSections.length + "." : "")}</p></>
      : <div className="empty">No section has more than one observed version.</div>}
    <h2>Latest rows in the source's change log</h2>
    {events.length ? <>
      <div className="card rows">{events.slice(0, 10).map(([p, e], n) => {
        const known = e.provision_id && byId.has(e.provision_id);
        return <button type="button" className="rowbtn" disabled={!known} onClick={() => known && go(e.provision_id, null, "log")} key={n}>
          <span className="when">{e.amendment_date || "not stated"}</span>
          <span className="what"><b>{(e.unit_type || "unit") + " " + (e.identifier || "")}</b>{" "}<span>{e.name || ""}</span></span>
          {e.removed ? <span className="pill bad">removed</span> : e.substantive ? <span className="pill warn">substantive</span> : <span className="pill">not substantive</span>}</button>;
      })}</div>
      <p className="muted small">As the eCFR reports them. An amendment date in this log is the source's own label and has not been checked against the Federal Register.</p></>
      : <div className="empty">No change-log row is recorded.</div>}
  </>;
}

// -- one section ------------------------------------------------------------------
function LegalText({ text, q }) {
  return <div className="card legal">{(text || "(no text)").split("\n").map((line, n) => {
    const found = /^((?:\([A-Za-z0-9]+\))+)/.exec(line);          // a leading designator is set apart; the characters are unchanged
    return <p key={n}>{found ? <><span className="dg">{found[1]}</span>{marked(line.slice(found[1].length), q)}</> : marked(line, q)}</p>;
  })}</div>;
}
function DiffView({ rows, changedOnly }) {
  const out = [];
  let skipped = 0;
  const flush = () => { if (skipped) out.push(<div className="gap" key={"g" + out.length}>{plural(skipped, "unchanged line") + " hidden"}</div>); skipped = 0; };
  for (const [tag, line] of rows) {
    if (tag === " " && changedOnly) { skipped++; continue; }
    flush();
    out.push(<div className={"ln " + (tag === "+" ? "a" : tag === "-" ? "d" : "same")} key={"l" + out.length}><i>{tag === " " ? "" : tag}</i><span>{line || " "}</span></div>);
  }
  flush();
  return <div className="card diff">{out}</div>;
}
function CopyButton({ text }) {
  const [label, setLabel] = useState("Copy");
  const done = ok => { setLabel(ok ? "Copied" : "Select and copy"); setTimeout(() => setLabel("Copy"), 1600); };
  return <button type="button" className="mini" onClick={() => {
    try { navigator.clipboard.writeText(text).then(() => done(true), () => done(false)); } catch (e) { done(false); }
  }}>{label}</button>;
}
function ObjectView({ value }) {
  // an object recorded as structured data is laid out as fields; anything else is shown as written
  let parsed = null;
  try { parsed = JSON.parse(value); } catch (e) { parsed = null; }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return <div className="o">{value}</div>;
  return <dl className="fields">{Object.keys(parsed).sort().map(k =>
    <div key={k}><dt>{k}</dt><dd>{typeof parsed[k] === "string" ? parsed[k] : JSON.stringify(parsed[k])}</dd></div>)}</dl>;
}
function Section({ part, s, state, set }) {
  const index = state.version && state.version <= s.versions.length ? state.version - 1 : s.versions.length - 1;
  const version = index >= 0 ? s.versions[index] : null;
  const latest = part.snapshots[part.snapshots.length - 1] || "none";
  const events = part.change_events.filter(e => e.provision_id === s.id);
  const stale = s.approved_assertions.filter(a => a.stale_grounding).length;
  const sep = <span className="sep" aria-hidden="true">/</span>;
  const counts = { text: null, changes: Math.max(0, s.versions.length - 1), timeline: s.history.length, references: s.cites.length, assertions: s.approved_assertions.length, log: events.length };
  const labels = { text: "Text", changes: "Changes", timeline: "Timeline", references: "References", assertions: "Assertions", log: "Change log" };
  const picker = s.versions.length > 1 && <div className="versions" role="group" aria-label="Observed versions">{s.versions.map((v, i) =>
    <button type="button" className={"ver" + (i === index ? " on" : "")} aria-pressed={String(i === index)} onClick={() => go(s.id, i + 1, state.tab)} key={i}>
      <b>{"Version " + (i + 1) + (i === s.versions.length - 1 ? " · newest" : "")}</b><span>{v.first_observed + " → " + v.last_observed}</span></button>)}</div>;
  let pane;
  if (state.tab === "text") {
    pane = !version ? <div className="empty">No text was observed for this section.</div> : <>
      {picker}
      <div className="callout">{"First seen in the snapshot of " + version.first_observed + ", last seen in " + version.last_observed + ". These are observation dates, not effective dates."}</div>
      {!version.hierarchy_reliable && <div className="callout warn">The paragraph structure of this version could not be parsed reliably. The text is shown as received.</div>}
      <LegalText text={version.text} q={state.q} /><div className="under">Version <code>{version.id}</code></div></>;
  } else if (state.tab === "changes") {
    pane = s.versions.length < 2 ? <div className="empty">Only one version of this section has been observed, so there is nothing to compare.</div> : <>
      {picker}
      {!version.diff_from_previous ? <div className="empty">This is the first observed version. Choose a later one to see what changed from the version before it.</div> : <>
        <div className="toolbar">
          <div className="small muted">{"Version " + (index + 1) + " compared with the version observed before it. Green lines were added, red lines removed."}</div>
          <label className="check"><input type="checkbox" checked={state.changedOnly} onChange={e => set({ changedOnly: e.target.checked })} />Changed lines only</label></div>
        <DiffView rows={version.diff_from_previous} changedOnly={state.changedOnly} /></>}</>;
  } else if (state.tab === "timeline") {
    let seen = 0;                                  // history entries with text are the versions, in the same order
    pane = <>
      <div className="callout">What each snapshot showed, in order. No effective date is recorded for any entry: none has been sourced.</div>
      <ol className="timeline">{s.history.map((h, k) => {
        const n = h.version_id ? seen++ : -1;
        return <li className={h.state === "present" ? "" : "absent"} key={k}>
          <div className="tt">{h.state === "present" ? "Present" + (n !== -1 ? ", version " + (n + 1) : "") : h.state === "absent" ? "Absent from the snapshots" : h.state}</div>
          <div className="td">{"Observed " + h.first_observed + " to " + h.last_observed + " · Effective date: unknown (not sourced)"}</div>
          {n !== -1 && <button type="button" className="mini" style={{ marginTop: "6px" }} onClick={() => go(s.id, n + 1, "text")}>Read this version</button>}</li>;
      })}</ol></>;
  } else if (state.tab === "references") {
    pane = s.cites.length ? <>
      <p className="muted small">Provisions named in the newest observed text, in the standard written forms only.</p>
      <div className="refs">{s.cites.map((c, n) => c.in_corpus && byId.has(c.target_id)
        ? <button type="button" className="ref" onClick={() => go(c.target_id)} key={n}>{c.citation || c.target_id}</button>
        : c.in_corpus && c.page && pageHref(c.page) ? <PageLink cls="ref" page={c.page} hash={"#s=" + encodeURIComponent(c.target_id)} key={n}>{c.citation || c.target_id}</PageLink>
        : <span className="ref" key={n}>{c.target_id + (c.in_corpus ? "" : " (not in the ingested corpus)")}</span>)}</div></>
      : <div className="empty">{s.shown_in_latest_snapshot ? "No reference was found in the standard written forms." : "References are not computed for text the latest snapshot does not show."}</div>;
  } else if (state.tab === "assertions") {
    pane = <>
      {!s.approved_assertions.length && <div className="empty">None. Nothing has been reviewed and approved for this section.</div>}
      {s.approved_assertions.map((a, n) => <div className="card asrt" key={n}>
        <div className="chips" style={{ margin: 0 }}><span className="pill accent">{a.predicate}</span><span className="pill ok dot">Approved</span>
          <span className="pill">{"Source: " + a.source_legal_status}</span>
          {a.stale_grounding === null ? <span className="pill">Re-review: unknown</span> : a.stale_grounding ? <span className="pill warn">Needs re-review</span> : null}</div>
        <ObjectView value={a.object} />
        {a.quote ? <blockquote>{a.quote}</blockquote> : <p className="muted small">No quoted text.</p>}
        {a.stale_grounding ? <div className="callout warn" style={{ margin: "12px 0 0" }}>The quoted text is no longer what the latest snapshot shows.</div> : null}
        <div className="under">Assertion <code>{a.id}</code></div></div>)}
      <p className="muted small">{plural(s.unapproved_assertion_count, "unreviewed candidate") + " for this section. Unreviewed candidates are not shown on this page."}</p></>;
  } else {
    pane = events.length ? <>
      <Table headers={["Amendment date", "Issue date", "Substantive", "Removed"]} rows={events.map(e => [e.amendment_date, e.issue_date, flag(e.substantive), flag(e.removed)])} mono={[0, 1]} />
      <p className="muted small">As the eCFR reports them. These dates are the source's labels, not confirmed effective dates.</p></>
      : <div className="empty">No change-log row is recorded for this section.</div>;
  }
  const order = part.sections.filter(x => x.shown_in_latest_snapshot || x.id === s.id), at = order.indexOf(s);
  const step = (x, cls, label) => x && <button type="button" className={"card " + cls} onClick={() => go(x.id)}><small>{label}</small><b>{x.citation}</b><span>{x.heading || "(no heading)"}</span></button>;
  return <>
    <nav className="crumbs" aria-label="Where this section is">
      {HERE ? <PageLink cls="linkish" page={SITE.home} hash="">All parts</PageLink> : <button type="button" className="linkish" onClick={() => go(null)}>All parts</button>}{sep}
      <button type="button" className="linkish" onClick={() => goPart(part.id)}>{part.citation}</button>{sep}<span>{s.citation}</span></nav>
    <h1>{s.citation + (s.heading ? " — " + s.heading : "")}</h1>
    <div className="chips">
      {s.shown_in_latest_snapshot ? <span className="pill ok dot">{"Shown in the latest snapshot, " + latest}</span> : <span className="pill bad dot">{"Not shown in the latest snapshot, " + latest}</span>}
      <span className="pill">{plural(s.versions.length, "observed version")}</span>
      <span className={"pill" + (s.approved_assertions.length ? " ok" : "")}>{plural(s.approved_assertions.length, "approved assertion")}</span>
      {stale > 0 && <span className="pill warn">{stale + " need re-review"}</span>}
      <span className="pill" title="Unreviewed candidates are counted and never shown on this page">{plural(s.unapproved_assertion_count, "unreviewed candidate") + ", not shown"}</span></div>
    <div className="idline small">Provision<code>{s.id}</code><CopyButton text={s.id} key={s.id} /></div>
    <div className="tabs" role="tablist" aria-label="Section views">{TABS.map(t =>
      <button type="button" className="tab" role="tab" aria-selected={String(state.tab === t)} onClick={() => go(s.id, index + 1, t)} key={t}>
        {labels[t]}{counts[t] !== null && <span className="c">{counts[t]}</span>}</button>)}</div>
    <div role="tabpanel">{pane}</div>
    {order.length > 1 && <nav className="pager" aria-label="Neighbouring sections">{step(order[at - 1], "prev", "Previous section")}{step(order[at + 1], "next", "Next section")}</nav>}
  </>;
}

// -- the page --------------------------------------------------------------------
function App() {
  const [state, setState] = useState(() => settle(START));
  const [theme, setTheme] = useState(() => document.documentElement.getAttribute("data-theme"));
  const set = patch => setState(before => settle({ ...before, ...patch }));
  const timer = useRef(null);
  // on a narrow screen the list of sections is folded away until it is asked for or a search is typed
  const fold = open => set({ open });
  const found = state.id ? byId.get(state.id) : null;
  const industry = state.industry && state.industry !== "all" ? indById.get(state.industry) : null;
  const part = state.partPage ? DATA.parts[partIndex.get(state.partPage)] : (!found && HERE) || null;

  useEffect(() => {
    const onHash = () => {
      const narrow = window.matchMedia && matchMedia("(max-width: 860px)").matches;
      flushSync(() => setState(before => { const next = settle(before); return next.id && narrow ? { ...next, open: false } : next; }));
      toTop();
      if (readAddress().id && narrow) document.getElementById("detail").scrollIntoView();   // one column: bring the section into view
    };
    const onKey = e => {
      const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);
      if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) { e.preventDefault(); const q = document.getElementById("q"); q.focus(); q.select(); }
    };
    window.addEventListener("hashchange", onHash);
    document.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("hashchange", onHash); document.removeEventListener("keydown", onKey); };
  }, []);
  useEffect(() => {
    document.title = (found ? found[1].citation + " · " : part ? part.citation + " · " : industry ? industry.name + " · " : state.industry ? "Industries · " : "") + "RegKG canonical explorer";
  });

  const switchTheme = () => { const next = theme === "dark" ? "light" : "dark"; applyTheme(next); setTheme(next); };
  const onPart = e => {
    const value = e.target.value;
    if (SITE && (value.startsWith("page") || (HERE && value === "-1"))) return leave(value === "-1" ? SITE.home : SITE.parts[Number(value.slice(4))].page, "");   // another page of the site
    const chosen = Number(value);
    set({ part: chosen });
    if (chosen !== -1) goPart(DATA.parts[chosen].id); else if (state.partPage) go(null);
  };
  const onType = e => {
    const value = e.target.value;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { const q = value.trim().toLowerCase(); flushSync(() => set(q ? { q, open: true } : { q })); }, 120);
  };
  const onSearchKey = e => {
    if (e.key === "Enter" || e.key === "ArrowDown") { const first = document.querySelector("#list .sec"); if (first) { e.preventDefault(); if (e.key === "Enter") first.click(); else first.focus(); } }
    if (e.key === "Escape") { e.target.value = ""; clearTimeout(timer.current); set({ q: "" }); }
  };
  const industriesShown = Boolean(IND || (HERE && SITE.has_industries));
  const index = Boolean(SITE && SITE.index);

  return <>
    <a className="skip" href="#detail">Skip to content</a>
    <header className="top">
      <button className="brand" id="home" type="button" title="Overview" onClick={() => { if (HERE) return leave(SITE.home, ""); go(null); toTop(); }}>
        <i className="logo" aria-hidden="true" /><div><b>RegKG</b><span>Regulatory text, as observed</span></div></button>
      <nav className="nav" aria-label="Views">
        <button id="nav-sections" type="button" aria-current={state.industry ? null : "page"} onClick={() => { go(null); toTop(); }}>Sections</button>
        <button id="nav-industries" type="button" hidden={!industriesShown} aria-current={state.industry ? "page" : null}
          onClick={() => { if (IND) { goIndustry("all"); toTop(); } else if (HERE && SITE.has_industries) leave(SITE.home, "#i=all"); }}>Industries</button></nav>
      <div className="search"><input id="q" type="search" autoComplete="off" spellCheck={false} placeholder={index ? "Search citations and headings" : "Search citations, headings and text"}
        aria-label="Search sections" onInput={onType} onKeyDown={onSearchKey} /><kbd aria-hidden="true">/</kbd></div>
      <button className="ghost" id="theme" type="button" aria-label="Switch between light and dark" onClick={switchTheme}>{theme === "dark" ? "Light mode" : "Dark mode"}</button>
    </header>
    <div className="notice" role="note"><span id="notice">{DATA.notice}</span></div>
    <div className="shell">
      <aside aria-label="Sections" id="side" className={state.open ? "open" : null}>
        <button className="listtoggle" id="listtoggle" type="button" aria-expanded={String(state.open)} onClick={() => fold(!state.open)}>Browse sections</button>
        <div className="controls">
          <label className="field">Part<select id="part" value={String(state.part)} onChange={onPart}>
            {SITE ? <>
              <option value="-1">{HERE ? "All parts (home page)" : "All parts (" + DATA.counts.sections + " sections)"}</option>
              {SITE.parts.map((p, i) => <option value={partIndex.has(p.id) ? String(partIndex.get(p.id)) : "page" + i} key={i}>{p.citation + " (" + p.sections + ")"}</option>)}</>
              : <>
              <option value="-1">{"All parts (" + DATA.counts.sections + " sections)"}</option>
              {DATA.parts.map((p, i) => <option value={String(i)} key={i}>{p.citation + " (" + p.sections.length + ")"}</option>)}</>}
          </select></label>
          <label className="check" hidden={index}><input id="gone" type="checkbox" checked={state.gone} onChange={e => set({ gone: e.target.checked })} />Include sections the latest snapshot no longer shows</label>
        </div>
        {index ? <IndexList q={state.q} /> : <SectionList state={state} />}
        <div className="foot">Self-contained page. It loads nothing from the network.</div>
      </aside>
      <main id="detail" tabIndex={-1}>
        <div className="wrap">
          {found ? <Section part={found[0]} s={found[1]} state={state} set={set} /> : part ? <PartPage p={part} /> : industry ? <IndustryPage i={industry} />
            : state.industry ? <IndustryIndex state={state} set={set} /> : <Overview q={state.q} />}
          <Footer />
        </div>
      </main>
    </div>
  </>;
}

createRoot(document.getElementById("root")).render(<App />);
