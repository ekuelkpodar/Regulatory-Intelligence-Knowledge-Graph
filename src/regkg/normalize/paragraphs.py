"""Resolve the flat paragraph list of a CFR section into a designator hierarchy.

The CFR nests paragraphs as (a)(1)(i)(A)(1)(i), where levels 5 and 6 are set in
italics. In the XML every paragraph is a flat <P>, so depth has to be inferred
from the sequence of designators. Some designators are genuinely ambiguous
without context ("(i)" after "(h)(1)" is either the next lettered paragraph or
the first roman numeral). This resolver uses sequence validity plus one
designator of look-ahead, and when that still does not decide, it does not
guess silently: the paragraph is flagged ``ambiguous`` and the caller marks the
section's hierarchy as unreliable.
"""
from __future__ import annotations

import re

ITALIC_OPEN, ITALIC_CLOSE = "\x01", "\x02"
_DESIGNATOR = re.compile(r"\(\x01?([A-Za-z]{1,6}|[0-9]{1,3})\x02?\)")
_ROMAN = re.compile(r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")

LEVEL_KINDS = {1: "alpha_lower", 2: "digit", 3: "roman_lower", 4: "alpha_upper", 5: "digit_italic", 6: "roman_italic"}


def _roman_value(token: str):
    token = token.lower()
    if not token or not _ROMAN.match(token):
        return None
    values = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    for ch, nxt in zip(token, token[1:] + " "):
        total += -values[ch] if nxt != " " and values[ch] < values[nxt] else values[ch]
    return total


def _alpha_value(token: str):
    """a..z = 1..26, aa..zz = 27..52 (doubled letters continue the sequence)."""
    low = token.lower()
    if not low.isalpha() or len(set(low)) != 1:
        return None
    return ord(low[0]) - 96 + 26 * (len(low) - 1)


def ordinal(level: int, token: str):
    """Position of ``token`` in the sequence used at ``level``; None if it cannot occur there."""
    kind = LEVEL_KINDS[level]
    if kind in ("digit", "digit_italic"):
        return int(token) if token.isdigit() and int(token) > 0 else None
    if kind == "alpha_lower":
        return _alpha_value(token) if token.islower() else None
    if kind == "alpha_upper":
        return _alpha_value(token) if token.isupper() else None
    return _roman_value(token) if token.islower() else None


# an italic paragraph heading ends with a period: "(a) <I>General.</I> (1) ..."; an italic defined
# term followed by a parenthetical abbreviation, "(e) <I>Design history file</I> (<I>DHF</I>)", does not.
# A heading that runs into the next level is closed by an em dash instead, "(a) <I>Changes in
# investigational plan</I>—(1) <I>Changes requiring prior approval.</I>", or ends with a colon,
# "(k) <I>Examples:</I> (1) A declaration ...". Whatever follows must still be a valid next
# designator for the resolver, so a heading matched here cannot invent a paragraph.
_HEADING = re.compile(r" ?\x01[^\x01\x02]{1,300}(?:[.:]\x02 ?|\x02 ?\u2014 ?)")


def _consume(marked: str, pos: int):
    tokens = []
    while True:
        match = _DESIGNATOR.match(marked, pos)
        if not match:
            break
        tokens.append((match.group(1), marked[match.start() + 1] == ITALIC_OPEN))
        pos = match.end()
        # designators may be separated by a single space: "(a) (1) Text"
        if marked[pos:pos + 1] == " " and _DESIGNATOR.match(marked, pos + 1):
            pos += 1
    return tokens, pos


def split_designators(marked: str) -> list:
    """Leading designators of a paragraph, as [(token, italic)].

    ``marked`` carries italic runs between \\x01 and \\x02 so that "(<I>1</I>)" can be
    told apart from "(1)". Only designators at the very start count, plus those
    that follow an italic paragraph heading, as in "(a) <I>General.</I> (1) Each ..."
    or "(a) <I>Changes in plan</I>—(1) <I>Changes requiring approval.</I> Except ...".
    A designator inside running text ("see paragraph (b)") is never picked up.
    """
    tokens, pos = _consume(marked, 0)
    if tokens:
        heading = _HEADING.match(marked, pos)
        if heading:
            more, _pos = _consume(marked, heading.end())
            tokens += more
    return tokens


def strip_marks(marked: str) -> str:
    return marked.replace(ITALIC_OPEN, "").replace(ITALIC_CLOSE, "")


def _candidates(token: str, italic: bool, stack: list) -> list:
    """Levels at which ``token`` is a valid next designator given the open ``stack``."""
    depth = len(stack)
    found = []
    for level in ((5, 6) if italic else (1, 2, 3, 4)):
        value = ordinal(level, token)
        if value is None:
            continue
        if level == depth + 1 and value == 1:
            found.append(level)                     # opens a new, deeper level
        elif level <= depth and value == ordinal(level, stack[level - 1]) + 1:
            found.append(level)                     # next sibling at an open level
    return found


def resolve(paragraphs: list) -> tuple:
    """Assign a designator path to each paragraph.

    ``paragraphs`` is a list of (tokens, text) where tokens come from
    :func:`split_designators` and text is the paragraph exactly as it reads in the
    source (designators included; it is passed through untouched). Returns
    (items, warnings). Each item has ``path`` (list of designators, [] for
    unlabelled lead-in or continuation text), ``text`` and ``ambiguous``.
    """
    flat = []  # (para_index, token, italic)
    for index, (tokens, _text) in enumerate(paragraphs):
        for token, italic in tokens:
            flat.append((index, token, italic))

    stack: list = []
    warnings: list = []
    assigned: dict = {}      # para index -> (path, ambiguous)
    for pos, (index, token, italic) in enumerate(flat):
        options = _candidates(token, italic, stack)
        ambiguous = False
        if len(options) > 1:
            decided = None
            if pos + 1 < len(flat):
                _i, nxt, nxt_italic = flat[pos + 1]
                viable = [lvl for lvl in options if _candidates(nxt, nxt_italic, stack[:lvl - 1] + [token])]
                # look-ahead decides only if it leaves exactly one consistent reading
                if len(viable) == 1:
                    decided = viable[0]
            if decided is None:
                ambiguous = True
                decided = max(options)
                warnings.append(f"ambiguous designator ({token}) after {'/'.join(stack) or 'section start'}: "
                                f"could be level {' or '.join(map(str, options))}")
            options = [decided]
        if not options:
            warnings.append(f"designator ({token}) does not continue the sequence after "
                            f"{'/'.join(stack) or 'section start'}; kept as unstructured text")
            prev_path, prev_amb = assigned.get(index, (None, False))
            assigned[index] = (prev_path, True) if prev_path is not None else ("UNSTRUCTURED", True)
            continue
        level = options[0]
        stack = stack[:level - 1] + [token]
        prev = assigned.get(index)
        assigned[index] = (list(stack), ambiguous or bool(prev and prev[1]))

    items, current = [], []
    for index, (_tokens, text) in enumerate(paragraphs):
        path, ambiguous = assigned.get(index, (None, False))
        if path == "UNSTRUCTURED" or path is None:
            # no (usable) designator: lead-in text or a continuation of the current paragraph
            items.append({"path": list(current), "text": text, "ambiguous": ambiguous, "continuation": True})
        else:
            current = path
            items.append({"path": list(path), "text": text, "ambiguous": ambiguous, "continuation": False})
    return items, warnings
