"""Deterministic parser for eCFR-style XML (DIV1..DIV9 hierarchy, flat <P> paragraphs).

Handles both shapes seen from official sources: the eCFR versioner API
(``N="820.10"``) and the GovInfo bulk ECFR file (``N="§ 820.10"``). The annual
CFR edition on GovInfo uses a different schema and is NOT handled here.

The parser records, for every section, the byte span of its element in the raw
artifact, so a provision can always be traced back to exact raw bytes. It never
fills in dates: an XML file does not say when its text took effect.

Since 1.3.0: an image (the source holds formulas and figures as pictures) is
never dropped silently. Its place in the text is marked with
``[image not reproduced: <file name>]`` and the provision gets a warning; the
picture itself is not fetched or interpreted. Appendices are parsed as
provisions of their own kind, as unstructured text: their numbering follows no
common scheme, so no paragraph gets a designator or an ID. A line break
inside a table cell is a space, so the words on either side stay apart.
"""
from __future__ import annotations

import html
import re
import xml.parsers.expat

from .. import ids
from . import paragraphs as para

PARSER_NAME = "regkg.ecfr_xml"
PARSER_VERSION = "1.4.0"

DIV_TYPES = {"TITLE": "title", "SUBTITLE": "subtitle", "CHAPTER": "chapter", "SUBCHAP": "subchapter",
             "PART": "part", "SUBPART": "subpart", "SUBJGRP": "subject_group", "SECTION": "section",
             "APPENDIX": "appendix"}
ITALIC_TAGS = {"I"}
NOTE_TAGS = {"CITA": "citation_note", "AUTH": "authority", "SOURCE": "source_note", "EDNOTE": "editorial_note",
             "EFFDNOT": "effective_date_note", "NOTE": "note",
             # Editorial pointer the eCFR adds to a section or part while an amendment is pending
             # ("Link to an amendment published at 89 FR 82945, Oct. 15, 2024."). It is not legal
             # text: it comes and goes without the provision changing.
             "XREF": "amendment_link"}
PARA_TAGS = {"P", "FP", "PSPACE"}
IMAGE_TAGS = {"img", "IMG", "GPH", "GID"}
IMAGE_MARK = "[image not reproduced: {}]"
_IMAGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
# Raised and lowered text is written the way plain text usually writes it, so that "10<sup>3</sup>" does not read
# as 103 and a footnote mark does not join the word before it: 10^3, Cl_2, word^1. It is braced when it is more
# than one plain token, or when a letter or digit follows it directly, so that where it ends is never a guess:
# x^{n - 1}, H_{2}O.
SCRIPT_TAGS = {"sup": "^", "SUP": "^", "SU": "^", "sub": "_", "SUB": "_"}
_SCRIPT_TOKEN = re.compile(r"[A-Za-z0-9.+\-\u2212*]+")
_WS = re.compile(r"\s+")
_META_TITLE = re.compile(r'"citation"\s*:\s*"(\d+) CFR ')
_SECTION_N = re.compile(r"^(?:§+\s*)?([0-9]+[a-zA-Z]?\.[0-9A-Za-z]+(?:-[0-9A-Za-z]+)*)$")


class ParseError(ValueError):
    """The input is not usable; the caller should quarantine the artifact."""


class Node:
    __slots__ = ("tag", "attrs", "children", "start", "end", "parent")

    def __init__(self, tag, attrs, start, parent):
        self.tag, self.attrs, self.start, self.end, self.parent = tag, attrs, start, None, parent
        self.children = []  # str | Node, in document order

    def find_all(self, tag):
        return [c for c in self.children if isinstance(c, Node) and c.tag == tag]

    def first(self, tag):
        found = self.find_all(tag)
        return found[0] if found else None


def _note(node: "Node") -> dict:
    note = {"kind": NOTE_TAGS[node.tag], "text": _plain(node)}
    if node.tag == "XREF":
        note["ref"] = {k: str(v) for k, v in sorted(node.attrs.items())}
    return note


def _build_tree(data: bytes) -> Node:
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("parse raw bytes so that byte offsets are meaningful")
    head = bytes(data[:4096]).lstrip().lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        raise ParseError("HTML received where XML was expected (block page or error page?)")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ParseError("DTD / entity declarations are not accepted")
    parser = xml.parsers.expat.ParserCreate()
    parser.buffer_text = True
    root = Node("#document", {}, 0, None)
    current = [root]

    def start(tag, attrs):
        node = Node(tag, attrs, parser.CurrentByteIndex, current[0])
        current[0].children.append(node)
        current[0] = node

    def end(tag):
        node = current[0]
        idx = parser.CurrentByteIndex
        # CurrentByteIndex is the start of the end tag, or of the whole tag when self-closing
        close = data.find(b">", idx)
        node.end = close + 1 if close != -1 else len(data)
        current[0] = node.parent

    def chars(text):
        current[0].children.append(text)

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, chars
    try:
        parser.Parse(bytes(data), True)
    except xml.parsers.expat.ExpatError as exc:
        raise ParseError(f"malformed XML: {exc}") from exc
    elements = [c for c in root.children if isinstance(c, Node)]
    if len(elements) != 1:
        raise ParseError("expected exactly one root element")
    return elements[0]


def _image_mark(node: Node) -> str:
    """The marker that stands where a picture was. Only the file name is kept, and only if it is a plain one."""
    source = node.attrs.get("src") or node.attrs.get("SRC") or "".join(c for c in node.children if isinstance(c, str))
    name = source.strip().rsplit("/", 1)[-1]
    return IMAGE_MARK.format(name if _IMAGE_NAME.fullmatch(name) else "unnamed")


def _script(mark: str, inner: str, followed_by: str) -> str:
    inner = _WS.sub(" ", para.strip_marks(inner).replace("\u00a0", " ")).strip()
    if not inner:
        return ""
    plain = _SCRIPT_TOKEN.fullmatch(inner) and not followed_by[:1].isalnum()
    return mark + (inner if plain else "{" + inner + "}")


def _count_images(node: Node) -> int:
    return sum((1 if c.tag in IMAGE_TAGS else _count_images(c)) for c in node.children if isinstance(c, Node))


def _marked_text(node: Node) -> str:
    """Flatten inline markup; italic runs are bracketed with control marks for designator detection."""
    if node.tag in IMAGE_TAGS:
        return _image_mark(node)
    out = []
    for index, child in enumerate(node.children):
        if isinstance(child, str):
            out.append(child)
        elif child.tag in IMAGE_TAGS:
            out.append(" " + _image_mark(child) + " ")
        elif child.tag in ("br", "BR"):
            out.append(" ")                    # a line break inside a cell or heading separates words
        elif child.tag in SCRIPT_TAGS:
            after = node.children[index + 1] if index + 1 < len(node.children) else ""
            out.append(_script(SCRIPT_TAGS[child.tag], _marked_text(child),
                               after if isinstance(after, str) else "x"))      # an element next: assume it adjoins
        elif child.tag in ITALIC_TAGS or (child.tag == "E" and child.attrs.get("T") == "03"):
            out.append(para.ITALIC_OPEN + _marked_text(child) + para.ITALIC_CLOSE)
        else:
            out.append(_marked_text(child))
    return "".join(out)


def _clean(text: str) -> str:
    return _WS.sub(" ", text.replace(" ", " ")).strip()


def _plain(node: Node) -> str:
    return _clean(para.strip_marks(_marked_text(node)))


def _div_kind(node: Node):
    if re.fullmatch(r"DIV[1-9]", node.tag):
        return DIV_TYPES.get(node.attrs.get("TYPE", "").upper(), "unknown_division")
    return None


def _table_text(node: Node) -> str:
    rows = []
    def walk(n):
        if n.tag == "TR":
            cells = [_plain(c) for c in n.children if isinstance(c, Node) and c.tag in ("TD", "TH")]
            rows.append(" | ".join(cells))
        else:
            for c in n.children:
                if isinstance(c, Node):
                    walk(c)
    walk(node)
    return "\n".join(r for r in rows if r)


def _section_record(node: Node, context: dict, data: bytes, warnings: list) -> dict:
    raw_n = _clean(node.attrs.get("N", ""))
    match = _SECTION_N.match(raw_n)
    head = node.first("HEAD")
    heading = _plain(head) if head else ""
    if not match:
        # e.g. reserved ranges ("§§ 820.2-820.9") or unnumbered sections: reported, never guessed at
        warnings.append(f"section designation {raw_n!r} is not a single section number; skipped")
        return None
    number = match.group(1)
    title = context.get("title")
    if title is None:
        raise ParseError(f"section {number} is not inside a TITLE division; cannot build a citation")
    part = context.get("part")
    if part and number.split(".")[0] != part:
        warnings.append(f"section {number} sits under part {part}")

    raw_paras, notes, extra = [], [], []
    for child in node.children:
        if not isinstance(child, Node) or child.tag == "HEAD":
            continue
        if child.tag in PARA_TAGS:
            marked = _WS.sub(" ", _marked_text(child).replace(" ", " ")).strip()
            if marked:
                # flush paragraphs (FP, PSPACE) never open a new designator
                tokens = para.split_designators(marked) if child.tag == "P" else []
                raw_paras.append((tokens, _clean(para.strip_marks(marked)), child))
        elif child.tag in NOTE_TAGS:
            notes.append(_note(child))
        elif child.tag in ("TABLE", "GPOTABLE") or child.find_all("TABLE"):
            text = _table_text(child)
            if text:
                raw_paras.append(([], text, child))
                extra.append("table")
        elif _div_kind(child):
            warnings.append(f"nested division inside section {number} ignored")
        else:
            text = _plain(child)
            if text:
                raw_paras.append(([], text, child))
                extra.append("image" if child.tag in IMAGE_TAGS else child.tag)
    images = _count_images(node)
    if images:
        extra.append("image")
        warnings.append(f"§ {number}: {images} image(s) not reproduced; each is marked in the text")

    items, para_warnings = para.resolve([(tokens, text) for tokens, text, _n in raw_paras])
    warnings.extend(f"§ {number}: {w}" for w in para_warnings)

    section_id = ids.cfr_section_id(title, number)
    lines, out_paras, offset, seen = [], [], 0, set()
    reliable = not any(i["ambiguous"] for i in items)
    for item, (_t, _x, pnode) in zip(items, raw_paras):
        text = item["text"]
        entry = {"path": item["path"], "char_start": offset, "char_end": offset + len(text),
                 "raw_start": pnode.start, "raw_end": pnode.end,
                 "continuation": item["continuation"], "ambiguous": item["ambiguous"], "id": None}
        if item["path"] and not item["continuation"]:
            key = tuple(item["path"])
            if key in seen:
                warnings.append(f"§ {number}: duplicate paragraph path {'/'.join(key)}")
                reliable = False
            else:
                seen.add(key)
                if not item["ambiguous"]:
                    entry["id"] = ids.paragraph_id(section_id, item["path"])
        out_paras.append(entry)
        lines.append(text)
        offset += len(text) + 1
    text = "\n".join(lines)
    reserved = "[reserved]" in heading.lower() and not text

    return {
        "id": section_id, "kind": "section", "jurisdiction": "us", "corpus": "cfr",
        "citation": f"{int(title)} CFR {number}",
        "title": str(int(title)), "part": number.split(".")[0], "section": number,
        "parent_id": ids.cfr_part_id(title, number.split(".")[0]),
        "hierarchy": {k: context.get(k) for k in ("title", "chapter", "subchapter", "part", "subpart", "subject_group")},
        "heading": heading, "text": text, "text_sha256": ids.text_digest(heading, text),
        "paragraphs": out_paras, "notes": notes, "reserved": reserved,
        "hierarchy_reliable": reliable, "non_paragraph_content": sorted(set(extra)),
        "raw_start": node.start, "raw_end": node.end,
        "raw_sha256": ids.sha256_hex(bytes(data[node.start:node.end])),
    }


APPENDIX_CONTAINERS = {"DIV", "EXTRACT", "MATH", "BOXHD", "NOTE", "APPRO", "SECAUTH"}


def _appendix_blocks(node: Node, notes: list, kinds: set, warnings: list, label: str):
    """Blocks of an appendix in document order: (text, node). Containers are opened; nothing is designated."""
    for child in node.children:
        if not isinstance(child, Node) or child.tag == "HEAD":
            continue
        if child.tag in NOTE_TAGS and child.tag != "NOTE":
            notes.append(_note(child))
        elif child.tag in ("TABLE", "GPOTABLE"):
            caption = child.first("CAPTION")
            text = "\n".join(t for t in (_plain(caption) if caption else "", _table_text(child)) if t)
            if text:
                kinds.add("table")
                yield text, child
        elif _div_kind(child):
            warnings.append(f"nested division inside {label} ignored")
        elif child.tag in APPENDIX_CONTAINERS and any(isinstance(c, Node) and (
                c.tag in PARA_TAGS or c.tag in APPENDIX_CONTAINERS or c.tag in IMAGE_TAGS or c.tag in ("TABLE", "GPOTABLE")
                or re.fullmatch(r"HD[0-9]|HED", c.tag)) for c in child.children):
            yield from _appendix_blocks(child, notes, kinds, warnings, label)
        else:
            text = _plain(child)
            if text:
                if child.tag not in PARA_TAGS:
                    kinds.add("image" if child.tag in IMAGE_TAGS else child.tag)
                yield text, child


def _appendix_record(node: Node, context: dict, data: bytes, warnings: list):
    label = _clean(node.attrs.get("N", ""))
    title, part = context.get("title"), context.get("part")
    if title is None or not part:
        warnings.append(f"appendix {label!r} is not inside a part; skipped")
        return None
    try:
        appendix_id = ids.cfr_appendix_id(title, part, label)
    except ids.IdentifierError:
        warnings.append(f"appendix designation {label!r} is not usable as an identifier; skipped")
        return None
    head = node.first("HEAD")
    heading = _plain(head) if head else ""
    notes, kinds, lines, out_paras, offset = [], set(), [], [], 0
    for text, pnode in _appendix_blocks(node, notes, kinds, warnings, label):
        out_paras.append({"path": [], "char_start": offset, "char_end": offset + len(text), "raw_start": pnode.start,
                          "raw_end": pnode.end, "continuation": False, "ambiguous": False, "id": None})
        lines.append(text)
        offset += len(text) + 1
    images = _count_images(node)
    if images:
        kinds.add("image")
        warnings.append(f"{label}: {images} image(s) not reproduced; each is marked in the text")
    text = "\n".join(lines)
    return {
        "id": appendix_id, "kind": "appendix", "jurisdiction": "us", "corpus": "cfr",
        "citation": f"{int(title)} CFR {label}", "title": str(int(title)), "part": part, "section": None,
        "appendix": label, "parent_id": ids.cfr_part_id(title, part),
        "hierarchy": {k: context.get(k) for k in ("title", "chapter", "subchapter", "part", "subpart", "subject_group")},
        "heading": heading, "text": text, "text_sha256": ids.text_digest(heading, text),
        "paragraphs": out_paras, "notes": notes, "reserved": "[reserved]" in heading.lower() and not text,
        # no designator is resolved in an appendix, so nothing may address a paragraph of one
        "hierarchy_reliable": False, "non_paragraph_content": sorted(kinds),
        "raw_start": node.start, "raw_end": node.end,
        "raw_sha256": ids.sha256_hex(bytes(data[node.start:node.end])),
    }


def _metadata_title(node: Node):
    """Title number from an element's ``hierarchy_metadata`` citation, if it has one.

    The attribute is JSON that arrives escaped once or twice depending on the
    element, so it is unescaped until stable before matching.
    """
    value = node.attrs.get("hierarchy_metadata", "")
    for _ in range(3):
        unescaped = html.unescape(value)
        if unescaped == value:
            break
        value = unescaped
    match = _META_TITLE.search(value)
    return match.group(1) if match else None


def parse(data: bytes, title=None) -> dict:
    """Parse one XML document. Returns ``{"sections", "parts", "warnings", "parser", "title_basis"}``.

    ``sections`` holds every provision with text: sections and, with ``kind``
    ``"appendix"``, appendices.

    Part-level responses from the eCFR API have no enclosing TITLE element. The
    title number is then taken from the document's own ``hierarchy_metadata``
    citation, or from ``title`` (the title the caller requested). If both are
    available they must agree; if neither is, the document is rejected rather
    than given a guessed citation.

    Raises :class:`ParseError` for malformed input and for *conflicting* duplicate
    sections. Byte-identical duplicates are dropped with a warning.
    """
    root = _build_tree(data)
    warnings, sections, parts = [], {}, {}
    start_context, title_basis = {}, "title_element"
    if _div_kind(root) != "title":
        declared = _metadata_title(root)
        if title is not None and declared is not None and int(title) != int(declared):
            raise ParseError(f"document says title {declared} but title {title} was requested")
        if declared is not None:
            start_context, title_basis = {"title": declared}, "hierarchy_metadata"
        elif title is not None:
            start_context, title_basis = {"title": str(int(title))}, "caller_supplied"
    elif title is not None and _clean(root.attrs.get("N", "")).isdigit() and int(root.attrs["N"]) != int(title):
        raise ParseError(f"document is title {root.attrs['N']} but title {title} was requested")

    def walk(node: Node, context: dict):
        kind = _div_kind(node)
        if kind == "section":
            record = _section_record(node, context, data, warnings)
            if record is None:
                return
            previous = sections.get(record["id"])
            if previous is None:
                sections[record["id"]] = record
            elif previous["text_sha256"] == record["text_sha256"]:
                warnings.append(f"duplicate section {record['citation']} (identical text) dropped")
            else:
                raise ParseError(f"conflicting duplicate section {record['citation']} in one document")
            return
        if kind in ("title", "subtitle", "chapter", "subchapter", "part", "subpart", "subject_group"):
            context = dict(context)
            number = _clean(node.attrs.get("N", ""))
            if kind == "subject_group":
                head = node.first("HEAD")
                number = _plain(head) if head else number
            context[kind] = number
            for lower in ("subtitle", "chapter", "subchapter", "part", "subpart", "subject_group"):
                # entering a division resets everything beneath it
                order = ["title", "subtitle", "chapter", "subchapter", "part", "subpart", "subject_group"]
                if order.index(lower) > order.index(kind):
                    context.pop(lower, None)
            if kind == "title" and not number.isdigit():
                raise ParseError(f"TITLE division has no numeric N attribute: {number!r}")
            if kind == "part":
                title = context.get("title")
                if title is None:
                    raise ParseError(f"part {number} is not inside a TITLE division")
                head = node.first("HEAD")
                pid = ids.cfr_part_id(title, number)
                if pid in parts:
                    raise ParseError(f"duplicate part {number} in one document")
                parts[pid] = {
                    "id": pid, "kind": "part", "jurisdiction": "us", "corpus": "cfr",
                    "citation": f"{int(title)} CFR part {number}", "title": str(int(title)), "part": number,
                    "heading": _plain(head) if head else "",
                    "notes": [_note(c) for c in node.children if isinstance(c, Node) and c.tag in NOTE_TAGS],
                    "raw_start": node.start, "raw_end": node.end,
                }
        elif kind == "appendix":
            record = _appendix_record(node, context, data, warnings)
            if record is None:
                return
            previous = sections.get(record["id"])
            if previous is None:
                sections[record["id"]] = record
            elif previous["text_sha256"] == record["text_sha256"]:
                warnings.append(f"duplicate appendix {record['citation']} (identical text) dropped")
            else:
                raise ParseError(f"conflicting duplicate appendix {record['citation']} in one document")
            return
        elif kind == "unknown_division":
            warnings.append(f"unknown division type {node.attrs.get('TYPE')!r} traversed")
        for child in node.children:
            if isinstance(child, Node):
                walk(child, context)

    walk(root, start_context)
    if not sections and not parts:
        raise ParseError("no CFR parts or sections found; unexpected document shape")
    return {
        "title_basis": title_basis,
        "sections": [sections[k] for k in sorted(sections)],
        "parts": [parts[k] for k in sorted(parts)],
        "warnings": warnings,
        "parser": {"name": PARSER_NAME, "version": PARSER_VERSION},
    }
