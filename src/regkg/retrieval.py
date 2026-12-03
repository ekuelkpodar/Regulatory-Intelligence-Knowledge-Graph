"""Source-cited retrieval: evidence passages with citations, or an explicit abstention.

This is the retrieval half of a retrieval-augmented answer and nothing more.
It returns paragraphs verbatim, each with its citation, version ID, offsets and
observation dates, plus the provisions those paragraphs cross-reference (one
hop in the citation graph). It writes no answer text and draws no conclusion.

It abstains when the best passage covers too few of the question's content
words. Coverage is a crude, explainable test, not a calibrated confidence.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from . import citations
from .search import SearchError

STOPWORDS = frozenset("""a an and any are as at be by can do does for from has have how i if in into is it its may me my
no not of on or our shall should so than that the their them then there these this those to under us was we what when
where which who whom why will with would you your am must""".split())
MIN_COVERAGE = 0.5
_TERM = re.compile(r"[^\W_]+(?:[.\-'][^\W_]+)*", re.UNICODE)

NOTE = ("Passages are quoted from ingested snapshots. Observation dates are not effective dates. Retrieval does not "
        "decide whether a provision applies to anyone; a person must read the evidence.")


def content_terms(question: str) -> list:
    seen, out = set(), []
    for term in _TERM.findall((question or "").lower()):
        if term not in STOPWORDS and len(term) > 1 and term not in seen:
            seen.add(term)
            out.append(term)
    return out


def _coverage(terms: list, text: str) -> float:
    words = set(_TERM.findall(text.lower()))
    return sum(t in words for t in terms) / len(terms)


def retrieve(index_path, store, question: str, *, part_id: str = None, k: int = 5, expand: bool = True,
             min_coverage: float = MIN_COVERAGE) -> dict:
    """Return up to ``k`` evidence paragraphs for a question, or abstain.

    Only text shown by the latest ingested snapshot of each part is searched.
    """
    if not Path(index_path).exists():
        raise SearchError("no search index; build it first")
    if not 1 <= k <= 50:
        raise SearchError("k must be between 1 and 50")
    terms = content_terms(question)
    result = {"question": question, "part_id": part_id, "terms": terms, "abstained": True, "reason": None,
              "evidence": [], "related": [], "answer": None, "note": NOTE}
    if not terms:
        result["reason"] = "the question has no content words to search for"
        return result
    sql = ("SELECT text, paragraph_id, version_id, provision_id, citation, char_start, char_end, first_observed, "
           "last_observed, bm25(paragraphs) FROM paragraphs WHERE paragraphs MATCH ? AND is_latest = 1")
    params = [" OR ".join('"' + t.replace('"', "") + '"' for t in terms)]
    if part_id:
        sql += " AND part_id = ?"
        params.append(part_id)
    con = sqlite3.connect(str(index_path))
    try:
        rows = con.execute(sql + " ORDER BY bm25(paragraphs), version_id, char_start LIMIT ?", params + [k]).fetchall()
    finally:
        con.close()
    if not rows:
        result["reason"] = "no ingested passage contains any of the question's content words"
        return result
    evidence = [{"citation": r[4], "paragraph_id": r[1], "provision_id": r[3], "version_id": r[2],
                 "char_start": r[5], "char_end": r[6], "first_observed": r[7], "last_observed": r[8],
                 "quote": r[0], "coverage": round(_coverage(terms, r[0]), 3), "rank": i + 1}
                for i, r in enumerate(rows)]
    best = max(e["coverage"] for e in evidence)
    if best < min_coverage:
        result["reason"] = (f"the best passage covers {best:.0%} of the question's content words, "
                            f"below the {min_coverage:.0%} needed; evidence is insufficient")
        result["weak_evidence"] = [{k2: e[k2] for k2 in ("citation", "paragraph_id", "coverage")} for e in evidence]
        return result
    result.update(abstained=False, evidence=evidence)
    if expand:
        direct = {e["provision_id"] for e in evidence}
        related = {}
        for e in evidence:
            for ref in citations.extract(e["quote"], _title_of(e["provision_id"])):
                if ref["target_id"] in direct:
                    continue
                entry = related.setdefault(ref["target_id"], {"provision_id": ref["target_id"], "kind": ref["kind"],
                                                              "cited_by": [], "in_corpus": None})
                if e["citation"] not in entry["cited_by"]:
                    entry["cited_by"].append(e["citation"])
        known = {r[0] for r in store.con.execute("SELECT id FROM provisions")}
        for entry in related.values():
            entry["in_corpus"] = entry["provision_id"] in known
        result["related"] = [related[key] for key in sorted(related)]
    return result


def _title_of(provision_id: str) -> str:
    return re.search(r"/t(\d+)/", provision_id).group(1)


def ranked_sections(result: dict, *, with_related: bool) -> list:
    """Distinct sections in rank order; cited sections appended when ``with_related``."""
    out = []
    for e in result["evidence"]:
        if e["provision_id"] not in out:
            out.append(e["provision_id"])
    if with_related:
        for entry in result["related"]:
            if entry["kind"] == "section" and entry["provision_id"] not in out:
                out.append(entry["provision_id"])
    return out


def evaluate(index_path, store, cases: list, *, part_id: str = None, k: int = 5) -> dict:
    """Score retrieval on ``[{"query": ..., "expected": [provision ids]}]``. Reports what it measures, no more."""
    per_case, abstained = [], 0
    for case in cases:
        result = retrieve(index_path, store, case["query"], part_id=part_id, k=max(k, 10), min_coverage=0.0)
        abstained += retrieve(index_path, store, case["query"], part_id=part_id, k=max(k, 10))["abstained"]
        expected = set(case["expected"])
        ranks = {}
        for name, with_related in (("lexical", False), ("lexical_plus_citations", True)):
            sections = ranked_sections(result, with_related=with_related)
            hit = [i + 1 for i, s in enumerate(sections) if s in expected]
            ranks[name] = hit[0] if hit else None
        per_case.append({"expected": sorted(expected), "rank": ranks})

    def metrics(name):
        got = [c["rank"][name] for c in per_case]
        n = len(got) or 1
        return {"recall_at_1": round(sum(r == 1 for r in got if r) / n, 3),
                "recall_at_3": round(sum(r <= 3 for r in got if r) / n, 3),
                f"recall_at_{k}": round(sum(r <= k for r in got if r) / n, 3),
                "mrr": round(sum(1 / r for r in got if r) / n, 3),
                "not_found": sum(r is None for r in got)}
    return {"cases": len(per_case), "k": k, "abstained_at_default_threshold": abstained,
            "lexical": metrics("lexical"), "lexical_plus_citations": metrics("lexical_plus_citations"),
            "per_case": per_case}


def heading_cases(store, part_id: str) -> list:
    """Self-supervised cases: each section's heading is the query, the section is the expected answer.

    The index searched by :func:`retrieve` holds paragraph text only, not headings,
    so this measures whether a section's own text can be found from its heading.
    It is not a relevance judgement by a person and says nothing about legal questions.
    """
    latest = store.con.execute("SELECT MAX(snapshot_date) FROM snapshot_coverage WHERE part_id=?", (part_id,)).fetchone()[0]
    cases = []
    for row in store.con.execute(
            "SELECT o.provision_id, v.heading FROM observations o JOIN provision_versions v ON v.id = o.version_id "
            "JOIN provisions p ON p.id = o.provision_id WHERE p.parent_id=? AND o.snapshot_date=? "
            "GROUP BY o.provision_id ORDER BY o.provision_id", (part_id, latest)):
        query = re.sub(r"^§+\s*[0-9A-Za-z.\-]+\s*", "", row[1]).strip()
        if content_terms(query):
            cases.append({"query": query, "expected": [row[0]]})
    return cases
