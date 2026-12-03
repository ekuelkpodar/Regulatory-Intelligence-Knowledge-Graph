"""Quotes from documents that are not provision versions, checked against the raw store.

"This final rule amends this section" is proved by the rule's words. A piece
of document evidence is one exact quote from the text of a held raw artifact.
:func:`verify` recomputes everything from the bytes: the artifact's hash (the
raw store does that on every read), that the page is the document it is said
to be, the text, the text's hash, and the quote at the offsets. Nothing in an
evidence record is taken on trust, and it is checked again before approval.

Only sources with a known, deterministic way from bytes to text can be quoted.
"""
from __future__ import annotations

import hashlib

from ..ingest import fr_text

ROLES = ("amendatory_instruction", "dates_statement", "other")
MAX_QUOTE = 6000          # a quote is a passage a reviewer reads, not the document
# source_id -> (name of the bytes-to-text method, function that checks the page and returns its text)
TEXT_METHODS = {fr_text.SOURCE_ID: ("govinfo_pre_text",
                                    lambda data, number: (fr_text.describe(data, document_number=number),
                                                          fr_text.extract_text(data))[1])}


class EvidenceError(ValueError):
    pass


def verify(raw, item: dict) -> dict:
    """Check one evidence item against the raw store and return the row to store. Raises :class:`EvidenceError`."""
    if raw is None:
        raise EvidenceError("document evidence can only be checked against the raw store, and none was given")
    for key in ("source_id", "document_number", "document_class", "artifact_sha256", "start", "end", "quote"):
        if item.get(key) in (None, ""):
            raise EvidenceError(f"document evidence needs {key}")
    role = item.get("role") or "other"
    if role not in ROLES:
        raise EvidenceError(f"unknown evidence role {role!r}")
    if item["source_id"] not in TEXT_METHODS:
        raise EvidenceError(f"no known way to turn a {item['source_id']!r} artifact into text; it cannot be quoted")
    method, to_text = TEXT_METHODS[item["source_id"]]
    try:
        data = raw.get(item["artifact_sha256"])
    except KeyError:
        raise EvidenceError(f"the raw store does not hold artifact {item['artifact_sha256']}") from None
    try:
        text = to_text(data, item["document_number"])
    except (fr_text.FrTextError, UnicodeDecodeError) as exc:
        raise EvidenceError(f"the artifact is not usable as document {item['document_number']}: {exc}") from None
    start, end, quote = item["start"], item["end"], item["quote"]
    if not (isinstance(start, int) and isinstance(end, int)) or isinstance(start, bool) or isinstance(end, bool):
        raise EvidenceError("evidence offsets must be whole numbers")
    if not 0 <= start < end <= len(text):
        raise EvidenceError(f"offsets {start}-{end} are outside the document text ({len(text)} characters)")
    if end - start > MAX_QUOTE:
        raise EvidenceError(f"a quote of {end - start} characters is too long to be a passage (limit {MAX_QUOTE})")
    if text[start:end] != quote:
        raise EvidenceError("quote does not match the document text at the given offsets")
    if not quote.strip():
        raise EvidenceError("the quoted passage is blank")
    text_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if item.get("text_sha256") and item["text_sha256"] != text_sha256:
        raise EvidenceError("the document text is not the text the evidence was recorded against")
    return {"role": role, "source_id": item["source_id"], "document_number": item["document_number"],
            "document_class": item["document_class"], "artifact_sha256": item["artifact_sha256"],
            "text_method": method, "text_sha256": text_sha256, "span_start": start, "span_end": end, "quote": quote}


def from_row(row: dict) -> dict:
    """A stored row in the shape :func:`verify` takes, for checking it again."""
    return {**row, "start": row["span_start"], "end": row["span_end"]}
