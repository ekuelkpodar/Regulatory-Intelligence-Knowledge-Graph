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

