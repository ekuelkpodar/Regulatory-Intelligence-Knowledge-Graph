import pytest

from conftest import fixture_bytes
from regkg import ids
from regkg.normalize import ecfr_xml, paragraphs


@pytest.fixture(scope="module")
def jan():
    data = fixture_bytes("title-99_2026-01-15.xml")
    return data, ecfr_xml.parse(data)


def section(parsed, number):
    return next(s for s in parsed["sections"] if s["section"] == number)


def test_hierarchy_and_citations(jan):
    _data, parsed = jan
    assert [s["citation"] for s in parsed["sections"]] == [f"99 CFR 900.{n}" for n in range(1, 6)]
    s = section(parsed, "900.3")
    assert s["id"] == "/us/cfr/t99/s900.3" and s["parent_id"] == "/us/cfr/t99/pt900"
    assert s["hierarchy"] == {"title": "99", "chapter": "I", "subchapter": "A", "part": "900", "subpart": "A",
                              "subject_group": None}
    part = parsed["parts"][0]
    assert part["citation"] == "99 CFR part 900"
    assert {n["kind"] for n in part["notes"]} == {"authority", "source_note"}
    assert parsed["warnings"] == []


def test_six_level_paragraph_nesting_including_italic_levels(jan):
    _data, parsed = jan
    paths = ["/".join(p["path"]) for p in section(parsed, "900.3")["paragraphs"]]
    assert paths == ["a", "b", "b/1", "b/2", "b/2/i", "b/2/ii", "b/2/ii/A", "b/2/ii/B", "b/2/ii/B/1",
                     "b/2/ii/B/2", "b/2/ii/B/2/i", "b/2/ii/B/2/ii", "c"]
    assert section(parsed, "900.3")["hierarchy_reliable"]


def test_multiple_designators_continuations_and_tables(jan):
    _data, parsed = jan
    s = section(parsed, "900.4")
    kinds = [("/".join(p["path"]), p["continuation"]) for p in s["paragraphs"]]
    assert kinds == [("a/1", False), ("a/2", False), ("a/2", True), ("b", False), ("b", True)]
    assert s["paragraphs"][2]["id"] is None            # continuation text has no ID of its own
    assert "Manufacturer | 30 calendar days" in s["text"]
    assert s["non_paragraph_content"] == ["table"]


def test_unlabelled_definitions_are_kept_as_text_without_invented_designators(jan):
    _data, parsed = jan
    s = section(parsed, "900.2")
    assert all(p["path"] == [] and p["id"] is None for p in s["paragraphs"])
    assert s["text"].startswith("As used in this part:")


def test_offsets_trace_text_back_to_raw_bytes(jan):
    data, parsed = jan
    for s in parsed["sections"]:
        raw = data[s["raw_start"]:s["raw_end"]]
        assert raw.startswith(b"<DIV8 ") and raw.endswith(b"</DIV8>")
        assert ids.sha256_hex(raw) == s["raw_sha256"]
        for p in s["paragraphs"]:
            assert s["text"][p["char_start"]:p["char_end"]]
            assert data[p["raw_start"]:p["raw_end"]].startswith((b"<P>", b"<TABLE>"))
    s = section(parsed, "900.3")
    last = s["paragraphs"][-1]
    assert s["text"][last["char_start"]:last["char_end"]] == \
        "(c) Quality records must be retained for 2 years from the date of manufacture."


def test_notes_are_kept_but_do_not_enter_the_text_hash(jan):
    _data, parsed = jan
    s = section(parsed, "900.3")
    assert s["notes"] == [{"kind": "citation_note", "text": "[0 FR 0, Jan. 1, 2000]"}]
    assert "FR" not in s["text"]
    assert s["text_sha256"] == ids.text_digest(s["heading"], s["text"])


def test_parser_never_emits_dates(jan):
    _data, parsed = jan
    for s in parsed["sections"]:
        assert not [k for k in s if "date" in k or "effective" in k]


def test_parsing_is_deterministic(jan):
    data, parsed = jan
    assert ecfr_xml.parse(data) == parsed


def test_api_and_bulk_shapes_yield_the_same_ids_and_text(jan):
    _data, parsed = jan
    bulk = ecfr_xml.parse(fixture_bytes("bulk_shape.xml"))
    assert [(s["id"], s["text_sha256"]) for s in bulk["sections"]] == [(s["id"], s["text_sha256"]) for s in parsed["sections"]]


def test_heading_rename_keeps_the_provision_id_but_changes_the_version():
    old = section(ecfr_xml.parse(fixture_bytes("title-99_2026-01-15.xml")), "900.1")
    new = section(ecfr_xml.parse(fixture_bytes("title-99_2026-03-01.xml")), "900.1")
    assert old["id"] == new["id"] and old["text"] == new["text"]
    assert old["heading"] != new["heading"] and old["text_sha256"] != new["text_sha256"]


def test_ambiguous_designator_is_flagged_not_guessed():
    parsed = ecfr_xml.parse(fixture_bytes("ambiguous.xml"))
    s = parsed["sections"][0]
    assert not s["hierarchy_reliable"]
    assert s["paragraphs"][-1]["ambiguous"] and s["paragraphs"][-1]["id"] is None
    assert any("ambiguous designator (i)" in w for w in parsed["warnings"])
    assert "(i) Either the ninth paragraph" in s["text"]        # the text itself is never lost


@pytest.mark.parametrize("after,expected_path", [
    ("<P>(ii) Second roman.</P>", ["h", "1", "i"]),     # look-ahead proves roman
    ("<P>(j) Tenth.</P>", ["i"]),                       # look-ahead proves alphabetic
])
def test_lookahead_resolves_the_i_ambiguity(after, expected_path):
    data = fixture_bytes("ambiguous.xml").replace(b"</P>\n</DIV8>", b"</P>\n" + after.encode() + b"\n</DIV8>")
    s = ecfr_xml.parse(data)["sections"][0]
    assert s["hierarchy_reliable"]
    assert s["paragraphs"][-2]["path"] == expected_path


def test_out_of_sequence_designator_becomes_unstructured_text():
    items, warnings = paragraphs.resolve([([("a", False)], "x"), ([("c", False)], "skipped b"), ([("b", False)], "y")])
    assert [i["path"] for i in items] == [["a"], ["a"], ["b"]]
    assert items[1]["ambiguous"] and items[1]["text"] == "skipped b" and warnings


def test_inline_citation_is_not_mistaken_for_a_designator():
    assert paragraphs.split_designators("See paragraph (b) of this section.") == []
    assert paragraphs.split_designators("(a) Text citing paragraph (b)(1) of this section.") == [("a", False)]


def test_designator_after_an_italic_paragraph_heading():
    """The common CFR pattern "(a) <I>General.</I> (1) Each ..." opens two levels in one paragraph."""
    marked = "(a) \x01General.\x02 (1) Each manufacturer must act."
    assert paragraphs.split_designators(marked) == [("a", False), ("1", False)]
    # an italic defined term is not a heading followed by a designator
    assert paragraphs.split_designators("(e) \x01Design history file\x02 (\x01DHF\x02) means a record.") == [("e", False)]
    assert paragraphs.split_designators("(a) \x01Widget\x02 means a thing described in (1) above.") == [("a", False)]
    data = fixture_bytes("title-99_2026-01-15.xml").replace(
        b"<P>(a) <I>Applicability.</I> This part applies", b"<P>(a) <I>Applicability.</I> (1) This part applies").replace(
        b"<P>(b) <I>Exemption.</I>", b"<P>(2) Second item.</P>\n<P>(b) <I>Exemption.</I>")
    s = ecfr_xml.parse(data)["sections"][0]
    assert [p["path"] for p in s["paragraphs"]] == [["a", "1"], ["a", "2"], ["b"], ["c"]]
    assert s["text"].startswith("(a) Applicability. (1) This part applies")      # source wording is untouched


@pytest.mark.parametrize("name,message", [
    ("malformed.xml", "malformed XML"),
    ("duplicate_conflict.xml", "conflicting duplicate section"),
    ("block_page.html", "HTML received"),
])
def test_bad_input_raises(name, message):
    with pytest.raises(ecfr_xml.ParseError, match=message):
        ecfr_xml.parse(fixture_bytes(name))


def test_entity_declarations_and_foreign_documents_are_refused():
    with pytest.raises(ecfr_xml.ParseError, match="DTD"):
        ecfr_xml.parse(b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><DIV1 N="99" TYPE="TITLE"/>')
    with pytest.raises(ecfr_xml.ParseError, match="no CFR parts or sections"):
        ecfr_xml.parse(b"<rss><channel/></rss>")
    with pytest.raises(TypeError):
        ecfr_xml.parse("<DIV1/>")


def test_identical_duplicate_is_dropped_with_a_warning_and_ranges_are_skipped():
    data = fixture_bytes("title-99_2026-01-15.xml")
    start = data.index(b'<DIV8 N="900.5"')
    end = data.index(b"</DIV8>", start) + len(b"</DIV8>")
    dup = data[:end] + b"\n" + data[start:end] + b'\n<DIV8 N="900.7-900.9" TYPE="SECTION"><HEAD>[Reserved]</HEAD></DIV8>' + data[end:]
    parsed = ecfr_xml.parse(dup)
    assert len(parsed["sections"]) == 5
    assert any("duplicate section 99 CFR 900.5" in w for w in parsed["warnings"])
    assert any("900.7-900.9" in w and "skipped" in w for w in parsed["warnings"])


def test_part_level_api_shape_takes_the_title_from_its_own_metadata(jan):
    _data, parsed = jan
    part = ecfr_xml.parse(fixture_bytes("part_only_api_shape.xml"))
    assert part["title_basis"] == "hierarchy_metadata" and parsed["title_basis"] == "title_element"
    assert [(s["id"], s["text_sha256"]) for s in part["sections"]] == [(s["id"], s["text_sha256"]) for s in parsed["sections"]]
    assert ecfr_xml.parse(fixture_bytes("part_only_api_shape.xml"), title=99)["sections"][0]["citation"] == "99 CFR 900.1"


def test_title_is_never_guessed():
    bare = fixture_bytes("part_only_no_metadata.xml")
    with pytest.raises(ecfr_xml.ParseError, match="not inside a TITLE division"):
        ecfr_xml.parse(bare)
    supplied = ecfr_xml.parse(bare, title=99)
    assert supplied["title_basis"] == "caller_supplied" and supplied["sections"][0]["id"] == "/us/cfr/t99/s900.1"
    with pytest.raises(ecfr_xml.ParseError, match="title 21 was requested"):
        ecfr_xml.parse(fixture_bytes("part_only_api_shape.xml"), title=21)
    with pytest.raises(ecfr_xml.ParseError, match="title 21 was requested"):
        ecfr_xml.parse(fixture_bytes("title-99_2026-01-15.xml"), title=21)


def test_a_heading_that_runs_into_the_next_level_opens_both_paragraphs():
    """"(a) Heading—(1) Heading. Text": the CFR closes the first heading with an em dash."""
    O, C = paragraphs.ITALIC_OPEN, paragraphs.ITALIC_CLOSE
    dash = f"(a) {O}Changes in plan{C}\u2014(1) {O}Changes requiring approval.{C} Except as described"
    assert paragraphs.split_designators(dash) == [("a", False), ("1", False)]
    colon = f"(k) {O}Examples:{C} (1) A declaration of weight"
    assert paragraphs.split_designators(colon) == [("k", False), ("1", False)]
    # an em dash or colon in running text, or after a term that is not a heading, opens nothing
    assert paragraphs.split_designators(f"(a) {O}Widget{C} means a thing\u2014(1) is not a paragraph") == [("a", False)]
    assert paragraphs.split_designators("(a) The following apply: (1) is not a paragraph") == [("a", False)]
    assert paragraphs.split_designators(f"(a) {O}Scope{C}\u2014see paragraph (b)") == [("a", False)]

    items, warnings = paragraphs.resolve([
        (paragraphs.split_designators(dash), "x"), ([("2", False)], "y"), ([("i", False)], "z"), ([("b", False)], "w")])
    assert warnings == []
    assert [i["path"] for i in items] == [["a", "1"], ["a", "2"], ["a", "2", "i"], ["b"]]
    assert not any(i["ambiguous"] for i in items)
    # what follows the heading must still be a valid next designator
    bad = f"(a) {O}Changes in plan{C}\u2014(3) {O}Third.{C} Text"
    _items, warnings = paragraphs.resolve([(paragraphs.split_designators(bad), "x")])
    assert warnings and "does not continue the sequence" in warnings[0]



# -- parser 1.3.0: images are marked, appendices are provisions ----------------------------------
SYNTHETIC_13 = b"""<DIV1 N="99" TYPE="TITLE"><DIV5 N="900" TYPE="PART"><HEAD>PART 900-SYNTHETIC WIDGETS</HEAD>
<DIV6 N="B" TYPE="SUBPART"><HEAD>Subpart B-Synthetic</HEAD>
<DIV8 N="900.40" TYPE="SECTION"><HEAD>&#xA7; 900.40 Synthetic formula.</HEAD>
<P>(a) The synthetic ratio must be computed by Equation 1:</P>
<MATH DEEP="30"> <img src="/graphics/syn99.001.gif"/></MATH>
<P>(b) The ratio <img src="/graphics/syn99.002.gif"/> must not exceed one.</P>
<img src="https://elsewhere.invalid/x y?z=1"/>
<P>(c) Records must be kept.</P>
</DIV8>
<DIV8 N="900.41" TYPE="SECTION"><HEAD>&#xA7; 900.41 No picture.</HEAD><P>(a) Plain synthetic text.</P></DIV8>
<DIV9 N="Appendix A to Subpart B of Part 900" TYPE="APPENDIX">
<HEAD>Appendix A to Subpart B of Part 900-Synthetic Methods</HEAD>
<HD1>1. Scope</HD1>
<P>(a) This synthetic appendix must be followed.</P>
<EXTRACT><HD2>1.1 Figure</HD2><P>Figure 1 shows the synthetic layout.</P></EXTRACT>
<img src="/graphics/syn99.003.gif"/>
<DIV width="100%"><DIV class="gpotbl_div"><TABLE><CAPTION><P>Synthetic Table 1</P></CAPTION>
<THEAD><TR><TH>Method</TH><TH>Limit</TH></TR></THEAD><TBODY><TR><TD>S-1</TD><TD>5</TD></TR></TBODY></TABLE></DIV></DIV>
<CITA>[Synthetic citation note]</CITA>
</DIV9>
</DIV6>
<DIV9 N="Appendix B to Part 900" TYPE="APPENDIX"><HEAD>Appendix B to Part 900 [Reserved]</HEAD></DIV9>
</DIV5></DIV1>"""


def test_an_image_is_marked_in_the_text_and_never_dropped_silently():
    parsed = ecfr_xml.parse(SYNTHETIC_13)
    by = {s["citation"]: s for s in parsed["sections"]}
    text = by["99 CFR 900.40"]["text"]
    assert text.split("\n") == [
        "(a) The synthetic ratio must be computed by Equation 1:",
        "[image not reproduced: syn99.001.gif]",
        "(b) The ratio [image not reproduced: syn99.002.gif] must not exceed one.",
        "[image not reproduced: unnamed]",                    # a name that is not a plain file name is not copied
        "(c) Records must be kept."]
    assert "elsewhere" not in text and "image" in by["99 CFR 900.40"]["non_paragraph_content"]
    assert "§ 900.40: 3 image(s) not reproduced; each is marked in the text" in parsed["warnings"]
    assert [p["path"] for p in by["99 CFR 900.40"]["paragraphs"] if p["id"]] == [["a"], ["b"], ["c"]]   # structure is unaffected
    assert "image" not in by["99 CFR 900.41"]["non_paragraph_content"]
    assert not [w for w in parsed["warnings"] if "900.41" in w]
    assert parsed["parser"]["version"] == ecfr_xml.PARSER_VERSION and ecfr_xml.PARSER_VERSION >= "1.3.0"


def test_an_appendix_is_a_provision_of_its_own_kind_with_unstructured_text():
    parsed = ecfr_xml.parse(SYNTHETIC_13)
    appendices = [s for s in parsed["sections"] if s["kind"] == "appendix"]
    a, b = appendices
    assert a["id"] == "/us/cfr/t99/pt900/app/appendix-a-to-subpart-b-of-part-900"
    assert a["citation"] == "99 CFR Appendix A to Subpart B of Part 900" and a["section"] is None
    assert a["parent_id"] == "/us/cfr/t99/pt900" and a["hierarchy"]["subpart"] == "B"
    assert a["heading"] == "Appendix A to Subpart B of Part 900-Synthetic Methods"
    assert a["text"].split("\n") == [
        "1. Scope", "(a) This synthetic appendix must be followed.", "1.1 Figure", "Figure 1 shows the synthetic layout.",
        "[image not reproduced: syn99.003.gif]", "Synthetic Table 1", "Method | Limit", "S-1 | 5"]
    assert a["hierarchy_reliable"] is False and all(p["id"] is None and p["path"] == [] for p in a["paragraphs"])
    for paragraph in a["paragraphs"]:                                    # every block is traceable to its bytes
        assert SYNTHETIC_13[paragraph["raw_start"]:paragraph["raw_end"]].startswith(b"<")
    assert [n["kind"] for n in a["notes"]] == ["citation_note"] and "Synthetic citation note" not in a["text"]
    assert sorted(a["non_paragraph_content"]) == ["HD1", "HD2", "image", "table"]
    assert "Appendix A to Subpart B of Part 900: 1 image(s) not reproduced; each is marked in the text" in parsed["warnings"]
    assert b["reserved"] and b["text"] == "" and b["hierarchy"].get("subpart") is None
    assert not [w for w in parsed["warnings"] if "not parsed" in w]
    assert [s["kind"] for s in parsed["sections"]].count("section") == 2


def test_an_appendix_outside_a_part_or_with_an_unusable_name_is_reported_and_skipped():
    orphan = b"""<DIV1 N="99" TYPE="TITLE"><DIV9 N="Appendix A to Title 99" TYPE="APPENDIX"><HEAD>x</HEAD><P>y</P></DIV9>
<DIV5 N="900" TYPE="PART"><HEAD>P</HEAD><DIV8 N="900.1" TYPE="SECTION"><HEAD>h</HEAD><P>(a) t</P></DIV8>
<DIV9 N="Table 1" TYPE="APPENDIX"><HEAD>x</HEAD><P>y</P></DIV9></DIV5></DIV1>"""
    parsed = ecfr_xml.parse(orphan)
    assert [s["kind"] for s in parsed["sections"]] == ["section"]
    assert "appendix 'Appendix A to Title 99' is not inside a part; skipped" in parsed["warnings"]
    assert "appendix designation 'Table 1' is not usable as an identifier; skipped" in parsed["warnings"]


def test_appendix_identifiers():
    from regkg import ids
    assert ids.cfr_appendix_id(40, "141", "Appendix A  to Subpart C of Part 141") == \
        "/us/cfr/t40/pt141/app/appendix-a-to-subpart-c-of-part-141"
    for bad in ("", "Table 1", "appendix" + "x" * 300):
        with pytest.raises(ids.IdentifierError):
            ids.cfr_appendix_id(40, "141", bad)


SYNTHETIC_14 = b"""<DIV1 N="99" TYPE="TITLE"><DIV5 N="900" TYPE="PART"><HEAD>PART 900-SYNTHETIC</HEAD>
<DIV8 N="900.50" TYPE="SECTION"><HEAD>&#xA7; 900.50 Synthetic units.</HEAD>
<P>(a) The synthetic limit is 10<sup>3</sup> units of Sy<sub>2</sub>O and CT<sub>99.9</sub>.<sup>1</sup></P>
<P>(b) Compute x<sup>n - 1</sup> with the Electrode<SU>3</SU> method<sup> </sup>, or y<sub>a</sub><sup>2</sup>.</P>
<P><sup>1</sup> A synthetic footnote.</P></DIV8>
<DIV8 N="900.51" TYPE="SECTION"><HEAD>&#xA7; 900.51 Plain.</HEAD><P>(a) No raised text here.</P></DIV8></DIV5></DIV1>"""


def test_raised_and_lowered_text_is_kept_apart_from_the_text_beside_it():
    by = {s["citation"]: s for s in ecfr_xml.parse(SYNTHETIC_14)["sections"]}
    assert by["99 CFR 900.50"]["text"].split("\n") == [
        "(a) The synthetic limit is 10^3 units of Sy_{2}O and CT_99.9.^1",     # not 103, not Sy2O
        "(b) Compute x^{n - 1} with the Electrode^3 method, or y_{a}^2.",       # an empty one leaves nothing behind
        "^1 A synthetic footnote."]
    assert [p["path"] for p in by["99 CFR 900.50"]["paragraphs"] if p["id"]] == [["a"], ["b"]]
    assert by["99 CFR 900.51"]["text"] == "(a) No raised text here."
    assert ecfr_xml.PARSER_VERSION >= "1.4.0"


def test_a_term_typed_without_the_mark_finds_text_stored_with_it(tmp_path):
    from regkg import search
    from regkg.ingest import ecfr
    from regkg.storage.raw import RawStore
    from regkg.store import CanonicalStore
    raw = RawStore(tmp_path / "raw")
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        ecfr.normalize(SYNTHETIC_14, raw=raw, store=store, snapshot_date="2026-06-01", snapshot_basis="fixture_declared",
                       source_url="fixture://ecfr/synthetic-14.xml", retrieved_at="2026-06-01T00:00:00Z",
                       recorded_at="2026-06-01T00:00:00Z")
        search.build(store, tmp_path / "search.sqlite")
        stored = store.con.execute("SELECT text FROM provision_versions WHERE text LIKE '%Sy_{2}O%'").fetchall()
    assert len(stored) == 1                                                  # the stored text keeps its marks
    find = lambda q: search.search(tmp_path / "search.sqlite", q)
    for typed, split in (("Sy2O", "Sy 2 O"), ("CT99.9", "CT 99.9")):
        result = find(typed)
        assert [h["citation"] for h in result["hits"]] == ["99 CFR 900.50"] and result["also_searched_as"] == {typed: split}
    assert find("synthetic limit")["also_searched_as"] == {}
    assert find("103")["hits"] == []            # a whole number is not split: nothing says where a mark would fall
    assert find("Sy2O plain")["hits"] == []     # terms are still all required
    assert search._match_expression('x" OR y2') == '"x" AND "OR" AND ("y2" OR "y 2")'   # no operator passes through
