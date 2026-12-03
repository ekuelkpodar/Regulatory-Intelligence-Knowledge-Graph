"""Lexical search over provision text: a projection rebuilt from the canonical store.

The index is a separate SQLite file using FTS5. It holds nothing that is not in
the canonical store and can be deleted and rebuilt at any time. A hit is a
section version, labelled with when it was observed and whether it is what the
latest ingested snapshot shows; search results are text matches, not statements
about what applies to anyone.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path


class SearchError(RuntimeError):
    pass


def build(store, index_path) -> dict:
    """Rebuild the index from scratch. Deterministic for a given store."""
    index_path = Path(index_path)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_suffix(index_path.suffix + ".building")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(str(tmp))
    try:
        try:
            con.execute("CREATE VIRTUAL TABLE passages USING fts5("
                        "heading, text, version_id UNINDEXED, provision_id UNINDEXED, part_id UNINDEXED, "
                        "citation UNINDEXED, first_observed UNINDEXED, last_observed UNINDEXED, "
                        "is_latest UNINDEXED, tokenize='unicode61')")
        except sqlite3.OperationalError as exc:
            raise SearchError(f"this SQLite build has no FTS5: {exc}") from exc
        latest = {}
        for part_id, day in store.con.execute("SELECT part_id, MAX(snapshot_date) FROM snapshot_coverage GROUP BY part_id"):
            latest[part_id] = day
        rows = store.con.execute(
            "SELECT v.id, v.provision_id, v.heading, v.text, p.parent_id, p.citation, "
            "MIN(o.snapshot_date), MAX(o.snapshot_date) FROM provision_versions v "
            "JOIN provisions p ON p.id = v.provision_id JOIN observations o ON o.version_id = v.id "
            "GROUP BY v.id ORDER BY v.id").fetchall()
        for vid, pid, heading, text, part_id, citation, first, last in rows:
            con.execute("INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)",
                        (heading, text, vid, pid, part_id, citation, first, last, int(last == latest.get(part_id))))
        con.execute("CREATE VIRTUAL TABLE paragraphs USING fts5("
                    "text, paragraph_id UNINDEXED, version_id UNINDEXED, provision_id UNINDEXED, part_id UNINDEXED, "
                    "citation UNINDEXED, char_start UNINDEXED, char_end UNINDEXED, first_observed UNINDEXED, "
                    "last_observed UNINDEXED, is_latest UNINDEXED, tokenize='unicode61')")
        paragraphs = 0
        for vid, pid, _heading, text, part_id, citation, first, last in rows:
            for para in json.loads(store.con.execute(
                    "SELECT paragraphs FROM provision_versions WHERE id=?", (vid,)).fetchone()[0]):
                body = text[para["char_start"]:para["char_end"]]
                if not body.strip():
                    continue
                cite = citation + "".join(f"({p})" for p in para["path"]) if para["id"] else citation
                con.execute("INSERT INTO paragraphs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (body, para["id"], vid, pid, part_id, cite, para["char_start"], para["char_end"],
                             first, last, int(last == latest.get(part_id))))
                paragraphs += 1
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('versions', ?)", (str(len(rows)),))
        con.commit()
    finally:
        con.close()
    tmp.replace(index_path)
    return {"index": str(index_path), "versions_indexed": len(rows), "paragraphs_indexed": paragraphs,
            "parts": len(latest)}


def _match_expression(query: str) -> str:
    """Turn free text into an FTS5 query of quoted terms (AND). No operators are passed through."""
    terms = re.findall(r"[^\W_]+(?:[.\-'][^\W_]+)*", query or "", re.UNICODE)
    if not terms:
        raise SearchError("the query has no searchable terms")
    return " ".join('"' + t.replace('"', "") + '"' for t in terms)


def search(index_path, query: str, *, part_id: str = None, all_versions: bool = False, limit: int = 10) -> dict:
    """Search section text. By default only versions shown by the latest snapshot of their part."""
    if not Path(index_path).exists():
        raise SearchError("no search index; build it first")
    if not 1 <= limit <= 100:
        raise SearchError("limit must be between 1 and 100")
    sql = ("SELECT version_id, provision_id, citation, heading, first_observed, last_observed, is_latest, "
           "snippet(passages, 1, '[', ']', ' … ', 24), bm25(passages) FROM passages WHERE passages MATCH ?")
    params = [_match_expression(query)]
    if not all_versions:
        sql += " AND is_latest = 1"
    if part_id:
        sql += " AND part_id = ?"
        params.append(part_id)
    sql += " ORDER BY bm25(passages), version_id LIMIT ?"
    con = sqlite3.connect(str(index_path))
    try:
        rows = con.execute(sql, params + [limit]).fetchall()
    finally:
        con.close()
    return {"query": query, "part_id": part_id, "all_versions": all_versions,
            "note": ("Text matches in ingested snapshots. Observation dates are not effective dates, and a match "
                     "says nothing about whether a provision applies to anyone."),
            "hits": [{"version_id": r[0], "provision_id": r[1], "citation": r[2], "heading": r[3],
                      "first_observed": r[4], "last_observed": r[5], "shown_by_latest_snapshot": bool(r[6]),
                      "snippet": r[7], "rank": round(r[8], 6)} for r in rows]}
