"""Canonical identifiers (see docs/adr/0002-canonical-identifiers.md).

Three kinds of identifier are used, each for what it is good at:

* citation-derived path IDs for legal provisions (``/us/cfr/t21/s820.30``) -
  stable under heading renames because the heading is not part of the ID;
* content-addressed IDs for provision versions (expressions) and raw artifacts -
  identical input always yields the identical ID, regardless of ingestion order;
* registry-minted opaque IDs for entities with no authoritative citation
  (industries, authorities, non-CFR instruments), resolved through aliases so a
  rename never changes the ID (see regkg.registry).
"""
from __future__ import annotations

import hashlib
import json
import re

_SECTION_RE = re.compile(r"^[0-9]+[a-zA-Z]?(?:\.[0-9A-Za-z]+(?:-[0-9A-Za-z]+)*)?$")
_PART_RE = re.compile(r"^[0-9]+[a-zA-Z]?$")
_PARA_RE = re.compile(r"^[0-9A-Za-z]+$")
_CFR_CITATION_RE = re.compile(
    r"^\s*(?P<title>\d+)\s+C\.?F\.?R\.?\s+(?:(?:part|pt\.?)\s+)?(?:§+\s*)?(?P<num>\d+[a-zA-Z]?(?:\.[0-9A-Za-z-]+)?)"
    r"(?P<paras>(?:\([0-9A-Za-z]+\))*)\s*$",
    re.IGNORECASE,
)


class IdentifierError(ValueError):
    pass


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value) -> str:
    """Deterministic JSON used wherever a record is hashed."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cfr_part_id(title, part, jurisdiction: str = "us") -> str:
    title, part = str(title).strip(), str(part).strip()
    if not title.isdigit() or not _PART_RE.match(part):
        raise IdentifierError(f"invalid CFR title/part: {title!r}/{part!r}")
    return f"/{jurisdiction}/cfr/t{int(title)}/pt{part}"


def cfr_section_id(title, section, jurisdiction: str = "us") -> str:
    title, section = str(title).strip(), str(section).strip()
    if not title.isdigit() or not _SECTION_RE.match(section) or "." not in section:
        raise IdentifierError(f"invalid CFR title/section: {title!r}/{section!r}")
    return f"/{jurisdiction}/cfr/t{int(title)}/s{section}"


def cfr_appendix_id(title, part, label: str, jurisdiction: str = "us") -> str:
    """ID of an appendix, from the designation the source gives it ("Appendix A to Subpart C of Part 141").

    An appendix has no number of its own, so the designation is slugged. It sits
    under its part: ``/us/cfr/t40/pt141/app/appendix-a-to-subpart-c-of-part-141``.
    """
    label = re.sub(r"\s+", " ", str(label or "")).strip()
    if not label.lower().startswith("appendix") or len(label) > 200:
        raise IdentifierError(f"not an appendix designation: {label!r}")
    return f"{cfr_part_id(title, part, jurisdiction)}/app/{slugify(label)}"


def paragraph_id(section_id: str, path) -> str:
    path = list(path)
    if not path or not all(_PARA_RE.match(p) for p in path):
        raise IdentifierError(f"invalid paragraph path: {path!r}")
    return section_id + "".join(f"/{p}" for p in path)


def parse_cfr_citation(citation: str, jurisdiction: str = "us") -> dict:
    """Resolve a plain CFR citation deterministically; raise (abstain) when it does not parse.

    ``21 CFR 820.30(a)(1)`` -> section + paragraph path; ``21 CFR 820`` / ``21 CFR part 820`` -> part.
    Ranges, lists ("820.30 and 820.40"), "et seq." and non-CFR references are rejected.
    """
    match = _CFR_CITATION_RE.match(citation or "")
    if not match:
        raise IdentifierError(f"not an unambiguous CFR citation: {citation!r}")
    title, num = match.group("title"), match.group("num")
    paras = re.findall(r"\(([0-9A-Za-z]+)\)", match.group("paras") or "")
    if "." in num:
        section_id = cfr_section_id(title, num, jurisdiction)
        return {"kind": "paragraph" if paras else "section", "title": int(title), "part": num.split(".")[0],
                "section": num, "paragraph_path": paras, "section_id": section_id,
                "id": paragraph_id(section_id, paras) if paras else section_id}
    if paras:
        raise IdentifierError(f"paragraph designators on a part-level citation: {citation!r}")
    return {"kind": "part", "title": int(title), "part": num, "section": None, "paragraph_path": [],
            "section_id": None, "id": cfr_part_id(title, num, jurisdiction)}


def text_digest(heading: str, text: str) -> str:
    """Digest of a provision expression. The heading is part of the expression, not of the ID."""
    return sha256_hex((heading + "\n" + text).encode("utf-8"))


def version_id(provision_id: str, digest: str) -> str:
    """Content-addressed expression ID: same provision + same text => same version, always."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise IdentifierError("digest must be a full SHA-256 hex string")
    return f"{provision_id}@sha256:{digest[:24]}"


def assertion_id(payload: dict) -> str:
    """Deterministic ID over the claim itself (not over review state or timestamps)."""
    keys = ("subject", "predicate", "object", "scope", "jurisdiction", "provision_version_id",
            "span_start", "span_end", "method", "supersedes")
    claim = {k: payload.get(k) for k in keys}
    if payload.get("document_evidence"):
        # quotes from another document are part of the claim; absent, the ID is what it always was
        claim["document_evidence"] = payload["document_evidence"]
    return "asrt_" + sha256_hex(canonical_json(claim).encode("utf-8"))[:20]


def fr_document_id(document_number: str, jurisdiction: str = "us") -> str:
    """ID of a Federal Register document, from the number the Office of the Federal Register gave it."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{3,20}", document_number or ""):
        raise IdentifierError(f"not a Federal Register document number: {document_number!r}")
    return f"/{jurisdiction}/fr/doc/{document_number}"


def slugify(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    if not slug:
        raise IdentifierError(f"cannot derive a slug from {label!r}")
    return slug
