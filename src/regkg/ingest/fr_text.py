"""Full text of Federal Register documents, from GovInfo, for a reviewer to read.

Confirming that a final rule caused a change in the CFR means reading the rule:
its DATES statement and its amendatory instructions ("Revise § 820.1 to read as
follows"). The Federal Register API gives metadata only, and its full-text
links refuse automated requests. GovInfo, the Government Publishing Office's
own site, serves each document of the daily issue as a small HTML page holding
one ``<pre>`` block of plain text, at a URL built from the publication date and
the document number.

This module does three things and stops:

* fetches that page and keeps the bytes in the raw store, unchanged;
* turns it into text and checks that the page is the document that was asked
  for (the document number printed in its header and in its filing line);
* *locates* passages a reviewer will want, each with exact character offsets:
  the DATES statement, the headings of the CFR parts being amended, and the
  numbered amendatory instructions with the sections each one names.

Locating is not interpreting. Nothing here decides what a rule amends, when it
takes effect, or how the CFR text should read afterwards; the codified text
comes from the eCFR snapshots, never from an instruction read by software. A
passage that is not found is reported as not found, and the document stays
``staged`` and ``treat_as_effective_law: false`` like every staged record.
"""
from __future__ import annotations

import hashlib
import html
import re

from .http import FetchError

SOURCE_ID = "govinfo_fr_html"
BASE = "https://www.govinfo.gov/content/pkg"
LOCATOR_VERSION = "1.3.0"
SOURCE_NOTE = ("GovInfo's HTML rendition of a Federal Register document. It is not the official edition (the PDF is) "
               "and its text is as served: e-mail addresses, for one, are replaced by a placeholder. Reuse of U.S. "
               "Government works is assumed to be unrestricted; that assumption is unconfirmed.")

_PRE = re.compile(r"<pre[^>]*>(.*?)</pre>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_DOC_NO = re.compile(r"\[FR Doc No: ([^\]\s]+)\]")
_FILED = re.compile(r"\[FR Doc\. ([^\s\]]+) Filed ")
_PAGES = re.compile(r"\[Pages? (\d+)(?:-(\d+))?\]")
_VOLUME = re.compile(r"\[Federal Register Volume (\d+), Number (\d+) \(([^)]+)\)\]")
# the labelled paragraphs of a preamble; DATES ends where the next one starts
_LABEL = re.compile(r"\n\n(?=(?:ADDRESSES|FOR FURTHER INFORMATION CONTACT|SUPPLEMENTARY INFORMATION|SUMMARY|ACTION|AGENCY):)")
_DATES = re.compile(r"(?:^|\n)DATES: ")
_ACTION = re.compile(r"(?:^|\n)ACTION: ([^\n]+(?:\n[^\n]+)*)")
_PART_HEADING = re.compile(r"\nPART (\d+[A-Za-z]?)--([^\n]+)")
# GovInfo prints the Federal Register's instruction mark as a line holding "0"
_INSTRUCTION = re.compile(r"\n0\n ?(\d+)\.(?: |(?=[A-Z]))")       # "1. In", and as printed now and then, " 1. In" and "13.Amend"
_SUB_INSTRUCTION = re.compile(r"\n0\n[a-z]{1,3}\. ")
_SECTION = re.compile(r"Sec(?:s)?\.\s+(\d+[A-Za-z]?\.\d+[A-Za-z]?)")
_PART_NAMED = re.compile(r"\bparts? (\d+[A-Za-z]?)\b")
_SECTION_HEADING = re.compile(r"\nSec\.\s+(\d+[A-Za-z]?\.\d+[A-Za-z]?)\s{2}")
# where the regulatory text starts: "... are amended as follows:" (the words can break across lines and the
# sentence can end in a period), or, in a correction, "the following correction is made:"
_AMENDED = re.compile(r"(?:is|are)\s+(?:proposed\s+to\s+be\s+)?amended\s+as\s+follows[:.]")
_CORRECTED = re.compile(r"the\s+following\s+corrections?\s+(?:is|are)\s+made:")
# Most agencies word the opening sentence differently ("EPA amends 40 CFR part 141 as follows:", "... as set forth
# below:", "adopts the interim final rule ... with the following changes"), so it cannot be the only way in. The
# printed form is steadier: a part heading, or a heading ending "[Corrected]" or "[Amended]", directly followed by
# a numbered instruction mark. A numbered mark anywhere else (a list in the preamble) is still not an instruction.
_HEADED_MARK = re.compile(r"\n(?:PART \d+[A-Za-z]?--[^\n]+(?:\n[^\n]+)*|[^\n]*\[(?:Corrected|Amended|CORRECTED|AMENDED)\])\n+0\n ?\d+\.")


# A correction can print its one instruction with a mark and no number, under a heading that reads "Correction"
# (or "IV. Correction of Errors"). Only the marked paragraph directly under such a heading is taken; an unnumbered
# mark anywhere else is not an instruction.
_CORRECTION_MARK = re.compile(r"\n(?:[IVX]+\. )?Corrections?(?: of Errors)?\n+(0\n)(?! ?\d+\.)(?=\S)")


class FrTextError(ValueError):
    pass


def document_url(publication_date: str, document_number: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", publication_date or ""):
        raise FrTextError(f"publication date {publication_date!r} is not YYYY-MM-DD")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{3,20}", document_number or ""):
        raise FrTextError(f"document number {document_number!r} is not usable in a URL")
    return f"{BASE}/FR-{publication_date}/html/{document_number}.htm"


def extract_text(data: bytes) -> str:
    """The text of the page's one ``<pre>`` block, tags removed and entities decoded. Nothing else is changed."""
    page = bytes(data).decode("utf-8", errors="strict")
    blocks = _PRE.findall(page)
    if len(blocks) != 1:
        raise FrTextError(f"expected one <pre> block in a GovInfo document page, found {len(blocks)}")
    return html.unescape(_TAG.sub("", blocks[0]))


def header(text: str) -> dict:
    """What the page says about itself. Missing items are None, never guessed."""
    number, filed, pages, volume = _DOC_NO.search(text), _FILED.search(text), _PAGES.search(text), _VOLUME.search(text)
    action = _ACTION.search(text)
    return {"document_number": number.group(1) if number else None,
            # the document's own description of what it is, as printed; line breaks become single spaces
            "action_as_printed": " ".join(action.group(1).split()) if action else None,
            "document_number_in_filing_line": filed.group(1) if filed else None,
            "volume": int(volume.group(1)) if volume else None,
            "issue_date_as_printed": volume.group(3) if volume else None,
            "first_page": int(pages.group(1)) if pages else None,
            "last_page": int(pages.group(2) or pages.group(1)) if pages else None}


def locate(text: str) -> dict:
    """Passages a reviewer needs, by character offset into ``text``. Finds; does not interpret."""
    out = {"locator_version": LOCATOR_VERSION, "dates_statement": None, "amendment_starts_at": None,
           "amendment_kind": None, "parts": [], "instructions": []}
    dates = _DATES.search(text)
    if dates:
        start = dates.end() - len("DATES: ")
        nxt = _LABEL.search(text, dates.end())
        out["dates_statement"] = {"start": start, "end": nxt.start() if nxt else min(len(text), start + 4000),
                                  "ends_at_next_label": bool(nxt)}
    amended, kind = _AMENDED.search(text), "amendment"
    if not amended:
        amended, kind = _CORRECTED.search(text), "correction"
    headed, unnumbered = _HEADED_MARK.search(text), _CORRECTION_MARK.search(text)
    if unnumbered and (not headed or unnumbered.start() < headed.start()):
        headed = unnumbered
    if not amended and not headed:
        return out                                     # a delay or a notification amends nothing; that is not an error
    if headed and (not amended or headed.start() < amended.start()):
        # no opening sentence in the usual words, or the words first occur inside an instruction ("Section 9.9 is
        # amended as follows:") after the regulatory text has begun
        kind, scan_from = "instruction_marks", headed.start()
        out.update(amendment_starts_at=headed.start() + 1, amendment_kind=kind)
    else:
        scan_from = amended.end()
        out.update(amendment_starts_at=amended.start(), amendment_kind=kind)
    headings = [m for m in _PART_HEADING.finditer(text, scan_from)]
    bounds = [m.start() + 1 for m in headings] + [len(text)]
    marks = [(m.start() + 3, int(m.group(1))) for m in _INSTRUCTION.finditer(text, scan_from)]   # past "\n0\n"
    if unnumbered and unnumbered.end() >= scan_from:
        marks = sorted(marks + [(unnumbered.end(), None)])     # printed with a mark and no number
    for index, (start, number) in enumerate(marks):
        end = marks[index + 1][0] - 3 if index + 1 < len(marks) else len(text)
        # an instruction is its opening paragraph and any lettered sub-items; the regulatory text it introduces
        # begins after the first blank line that is not followed by a sub-item mark
        cursor = start
        while True:
            blank = text.find("\n\n", cursor, end)
            if blank == -1:
                stop = end
                break
            after = blank
            while text.startswith("\n", after):
                after += 1
            follows = text[after - 1:after + 8] if after > 0 else ""
            if _SUB_INSTRUCTION.match("\n" + text[after:after + 8]) or _SUB_INSTRUCTION.match(follows):
                cursor = after + 2
                continue
            stop = blank
            break
        part = None
        for position, heading in enumerate(headings):
            if bounds[position] <= start < bounds[position + 1]:
                part = heading.group(1)
        out["instructions"].append({"number": number, "start": start, "end": stop, "part": part,
                                    "sections_named": sorted(set(_SECTION.findall(text[start:stop]))),
                                    "parts_named": sorted(set(_PART_NAMED.findall(text[start:stop])))})
    for position, heading in enumerate(headings):
        own = [i for i in out["instructions"] if i["part"] == heading.group(1) and bounds[position] <= i["start"] < bounds[position + 1]]
        out["parts"].append({"part": heading.group(1), "heading_start": bounds[position],
                             "heading_end": bounds[position] + len(heading.group(0)) - 1,
                             "block_end": bounds[position + 1], "instructions": len(own),
                             # section headings printed in the block: text the rule sets out, not what it changes
                             "sections_printed": sorted(set(_SECTION_HEADING.findall(
                                 text[bounds[position]:bounds[position + 1]])))})
    return out


def describe(data: bytes, *, document_number: str) -> dict:
    """Text facts about one fetched page. Raises :class:`FrTextError` when the page is not that document."""
    text = extract_text(data)
    head = header(text)
    printed = {head["document_number"], head["document_number_in_filing_line"]} - {None}
    if not printed:
        raise FrTextError("the page does not state a Federal Register document number")
    if printed != {document_number}:
        raise FrTextError(f"asked for document {document_number}, the page says {', '.join(sorted(printed))}")
    return {"header": head, "characters": len(text),
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "located": locate(text)}


def fetch(client, raw, document: dict, *, refetch: bool = False, held_only: bool = False) -> dict:
    """Fetch one staged document's text into the raw store, or reuse what is there. Returns a text record.

    The record holds hashes, offsets and counts and no text. ``status`` is
    'fetched', 'already_held', 'unavailable' (the source refused or failed; the
    failure is in the raw manifest) or 'rejected' (the page was not the
    document; the bytes are quarantined and never used). With ``held_only``
    nothing is requested: a document that is not in the raw store is
    'not_held', which is a fact about this store and is recorded nowhere.
    """
    number, published = document["document_number"], document.get("publication_date")
    url = document_url(published, number)
    record = {"document_number": number, "document_class": document.get("document_class"),
              "publication_date": published, "source_id": SOURCE_ID, "source_url": url,
              "review_status": "staged", "treat_as_effective_law": False}
    held = [r for r in raw.manifest() if r.get("source_url") == url and r.get("artifact_sha256")]
    if held and not refetch:
        latest = held[-1]
        data, status = raw.get(latest["artifact_sha256"]), "already_held"
        meta = latest
    elif held_only:
        return {**record, "status": "not_held"}
    else:
        try:
            http_status, headers, data = client.get(url, accept="text/html, */*;q=0.1")
        except FetchError as exc:
            raw.record_failure(source_id=SOURCE_ID, source_url=url, error=str(exc), http_status=exc.status)
            return {**record, "status": "unavailable", "error": str(exc), "http_status": exc.status}
        try:
            describe(data, document_number=number)
        except (FrTextError, UnicodeDecodeError) as exc:
            raw.quarantine(data, reason=str(exc), source_id=SOURCE_ID, source_url=url)
            return {**record, "status": "rejected", "error": str(exc), "http_status": http_status}
        content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
        meta = raw.put(data, source_id=SOURCE_ID, source_url=url, http_status=http_status, content_type=content_type,
                       retrieval_method="http_get", source_version=published,
                       source_version_basis="federal_register_publication_date")
        status = "fetched"
    facts = describe(data, document_number=number)
    return {**record, "status": status, "artifact_sha256": meta["artifact_sha256"], "byte_length": meta["byte_length"],
            "retrieved_at": meta["retrieved_at"], "http_status": meta.get("http_status"), **facts}


def text_of(raw, record: dict) -> str:
    """The text of a held document. Only for a reader in the working directory; never for a committed file."""
    return extract_text(raw.get(record["artifact_sha256"]))


def fetch_all(client, raw, documents, *, classes=("final_rule",), refetch: bool = False, held_only: bool = False) -> dict:
    """Fetch the text of every staged document of the given classes. One failure does not stop the rest.

    ``held_only`` reads what the raw store already has and locates again; it never uses ``client``.
    """
    wanted = [d for d in documents if d.get("document_class") in classes]
    records = [fetch(client, raw, d, refetch=refetch and not held_only, held_only=held_only)
               for d in sorted(wanted, key=lambda d: d["document_number"])]
    counts = {s: sum(r["status"] == s for r in records)
              for s in ("fetched", "already_held", "unavailable", "rejected", "not_held")}
    held = [r for r in records if r["status"] in ("fetched", "already_held")]
    return {"source_id": SOURCE_ID, "note": SOURCE_NOTE, "review_status": "staged", "classes": list(classes),
            "documents_considered": len(wanted), "counts": counts,
            "complete": counts["unavailable"] == 0 and counts["rejected"] == 0 and counts["not_held"] == 0,
            "without_a_dates_statement": sorted(r["document_number"] for r in held if not r["located"]["dates_statement"]),
            "without_amendatory_instructions": sorted(r["document_number"] for r in held if not r["located"]["instructions"]),
            "documents": records}
