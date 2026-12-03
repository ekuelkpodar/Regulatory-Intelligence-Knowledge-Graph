"""Deterministic candidate generator: paragraphs that use mandatory or exempting language.

This is a pattern match, not an interpretation. For each numbered paragraph of
the latest observed version of a section it proposes

* ``HAS_OBLIGATION`` when the paragraph uses "must", "shall" or "required to"
  (kind ``prohibition`` when the phrase is negated: "must not", "may not", ...);
* ``HAS_EXCEPTION`` when it uses "exempt", "does not apply", "not required to",
  "unless" or "except".

Every proposal quotes the whole paragraph at exact offsets and is created as a
``candidate``. Nothing is approved here, no actor or deadline is decided, and a
paragraph that states a duty without one of these phrases (for example an item
in a list under "you must ... as follows:") is not found. Recall and precision
are unmeasured until a reviewed gold set exists. A reviewer accepts, rejects or
replaces each candidate through the review workflow.
"""
from __future__ import annotations

import json
import re

METHOD = "deterministic_modal_v1"
CREATED_BY = "extractor:modal_v1"

_PROHIBITION = re.compile(r"\b(?:must not|shall not|may not|is prohibited|are prohibited)\b", re.IGNORECASE)
_OBLIGATION = re.compile(r"\b(?:must|shall|(?:is|are) required to)\b(?! not\b)", re.IGNORECASE)
_EXCEPTION = re.compile(r"\b(?:exempt(?:ed|ion|ions)?|(?:does|do|shall|will) not apply|not required to|unless|except)\b",
                        re.IGNORECASE)
_ACTOR = re.compile(r"\bIf you are an? ([^,.;:]{3,80}),", re.IGNORECASE)


def classify(text: str) -> list:
    """Return the (predicate, kind, trigger) proposals for one paragraph's text."""
    found = []
    prohibition, obligation = _PROHIBITION.search(text), _OBLIGATION.search(text)
    if prohibition:
        found.append(("HAS_OBLIGATION", "prohibition", prohibition.group(0).lower()))
    if obligation:
        found.append(("HAS_OBLIGATION", "obligation", obligation.group(0).lower()))
    exception = _EXCEPTION.search(text)
    if exception:
        found.append(("HAS_EXCEPTION", "exception", exception.group(0).lower()))
    return found


def propose_for_part(store, workflow, part_id: str, *, as_of: str, recorded_at: str = None) -> dict:
    """Create candidates for every section of a part as the sources showed it on ``as_of``.

    Abstains (and counts why) on sections that are not present, sections whose
    paragraph hierarchy the parser could not place, and paragraphs without a
    stable ID.
    """
    report = {"part_id": part_id, "as_of": as_of, "method": METHOD, "sections": 0, "paragraphs": 0,
              "candidates": [], "skipped": {"section_not_present": [], "hierarchy_unreliable": [],
                                            "paragraph_without_id": 0, "paragraph_ambiguous": 0}}
    sections = [r[0] for r in store.con.execute(
        "SELECT id FROM provisions WHERE kind='section' AND parent_id=? ORDER BY id", (part_id,))]
    for section_id in sections:
        state = store.as_of(section_id, as_of)
        if state["state"] != "present":
            report["skipped"]["section_not_present"].append(section_id)
            continue
        version = state["version"]
        if not version["hierarchy_reliable"]:
            report["skipped"]["hierarchy_unreliable"].append(section_id)
            continue
        report["sections"] += 1
        for para in version["paragraphs"]:
            report["paragraphs"] += 1
            if para["ambiguous"]:
                report["skipped"]["paragraph_ambiguous"] += 1
                continue
            if not para["id"]:
                report["skipped"]["paragraph_without_id"] += 1
                continue
            span = (para["char_start"], para["char_end"])
            quote = version["text"][span[0]:span[1]]
            actors = sorted({m.group(1) for m in _ACTOR.finditer(quote)})
            for predicate, kind, trigger in classify(quote):
                obj = {"kind": kind, "paragraph": para["id"], "trigger": trigger}
                if actors:
                    # verbatim "If you are a ..." phrases found anywhere in the paragraph; not a resolved actor,
                    # and not tied to the matched phrase when the paragraph names several
                    obj["actor_texts"] = actors
                aid = workflow.propose(
                    subject=section_id, predicate=predicate, object=json.dumps(obj, sort_keys=True),
                    created_by=CREATED_BY, method=METHOD, scope={"paragraph": para["id"]},
                    provision_version_id=version["id"], span=span, quote=quote, source_legal_status="codified",
                    recorded_at=recorded_at)
                report["candidates"].append({
                    "assertion_id": aid, "provision_id": section_id, "paragraph": para["id"], "predicate": predicate,
                    "kind": kind, "trigger": trigger, "provision_version_id": version["id"],
                    "span": list(span), "status": workflow.status(aid)})
    by = {}
    for cand in report["candidates"]:
        by[cand["kind"]] = by.get(cand["kind"], 0) + 1
    report["counts"] = {"candidates": len(report["candidates"]), "by_kind": dict(sorted(by.items())),
                        "paragraphs_with_a_candidate": len({c["paragraph"] for c in report["candidates"]})}
    report["note"] = ("Pattern matches awaiting review. Not verified duties: no actor, deadline or applicability has "
                      "been decided, and duties stated without the matched phrases are not listed.")
    return report
