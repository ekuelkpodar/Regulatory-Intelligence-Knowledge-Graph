"""Federal Register document text from GovInfo: fetched as is, checked, and located, never interpreted."""
import json

import pytest

from conftest import FIXTURES
from regkg import corpus, linkpacket
from regkg.__main__ import main
from regkg.ingest import fr_text
from regkg.ingest.http import HttpClient
from test_corpus_reconcile import FakeEcfr, client, log_rows
from test_onboard import fr_docs

PAGE = (FIXTURES / "govinfo" / "2026-00010.htm").read_bytes()
DOC = {"document_number": "2026-00010", "publication_date": "2026-02-20", "document_class": "final_rule"}


class FakeGovInfo:
    """Serves the synthetic page for one URL. Never touches the network."""

    def __init__(self, pages=None, status=200):
        self.pages = pages if pages is not None else {fr_text.document_url("2026-02-20", "2026-00010"): PAGE}
        self.status, self.calls = status, []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        assert "text/html" in headers["Accept"]
        if url not in self.pages:
            return 404, {}, b"not found"
        return self.status, {"Content-Type": "text/html"}, self.pages[url]


def http(api):
    return HttpClient(api, min_interval=0, sleep=lambda s: None, max_attempts=1)


def test_the_url_is_built_from_the_date_and_number_and_nothing_else():
    assert fr_text.document_url("2024-02-02", "2024-01709") == \
        "https://www.govinfo.gov/content/pkg/FR-2024-02-02/html/2024-01709.htm"
    for date, number in (("2024-2-2", "2024-01709"), (None, "2024-01709"), ("2024-02-02", "../../etc"),
                         ("2024-02-02", "a b"), ("2024-02-02", "x?y=1"), ("2024-02-02", "")):
        with pytest.raises(fr_text.FrTextError):
            fr_text.document_url(date, number)


def test_text_is_the_pre_block_with_markup_removed_and_entities_decoded():
    text = fr_text.extract_text(PAGE)
    assert "SYNTHETIC TEST DOCUMENT" in text and "<a href" not in text and "[www.gpo.gov]" in text
    assert "Retention & Reporting" in text and "&amp;" not in text
    for bad in (b"<html><body>blocked</body></html>", b"<pre>a</pre><pre>b</pre>"):
        with pytest.raises(fr_text.FrTextError, match="one <pre> block"):
            fr_text.extract_text(bad)


def test_passages_are_located_by_offset_and_not_interpreted():
    facts = fr_text.describe(PAGE, document_number="2026-00010")
    text, located = fr_text.extract_text(PAGE), facts["located"]
    assert facts["header"] == {"document_number": "2026-00010", "document_number_in_filing_line": "2026-00010",
                               "volume": 0, "issue_date_as_printed": "Friday, February 20, 2026",
                               "first_page": 100, "last_page": 103, "action_as_printed": "Final rule."}
    span = located["dates_statement"]
    assert text[span["start"]:span["end"]] == ("DATES: This rule is effective March 1, 2026. Compliance with Sec.  \n"
                                              "900.3(c) is required by June 1, 2026.")
    assert span["ends_at_next_label"] is True
    # no date is extracted from it: the record holds offsets, not a reading
    assert "2026-03-01" not in json.dumps(facts) and "effective" not in json.dumps(facts)
    assert [(p["part"], p["instructions"], p["sections_printed"]) for p in located["parts"]] == [
        ("900", 3, ["900.3", "900.4"]), ("901", 1, ["901.1"])]
    quoted = [(i["number"], i["part"], i["sections_named"], i["parts_named"], text[i["start"]:i["end"]])
              for i in located["instructions"]]
    assert quoted[1] == (2, "900", ["900.3"], [], "2. In Sec.  900.3, revise paragraph (c) to read as follows:")
    assert quoted[2][:4] == (3, "900", ["900.4"], []) and quoted[2][4].endswith("The revision reads as follows:")
    assert "b. Remove paragraph (b)." in quoted[2][4] and "Sec.  900.4  Reports." not in quoted[2][4]
    assert quoted[3] == (4, "901", [], ["901"], "4. Revise part 901 to read as follows:")
    # "In Sec. 900.9 nothing changes" is preamble, before the amendment starts: it is not an instruction
    assert all("900.9" not in i["sections_named"] for i in located["instructions"])
    assert text[located["amendment_starts_at"]:].startswith("are amended as follows:")
    assert located["amendment_kind"] == "amendment"


@pytest.mark.parametrize("sentence, kind", [
    ("99 CFR part 900 is amended as follows.", "amendment"),                    # a period, as some documents print it
    ("99 CFR parts 900 and 901 are \namended as follows:", "amendment"),        # broken across lines
    ("99 CFR part 900 is proposed to be amended as follows:", "amendment"),
    ("the following correction is made:", "correction"),
    ("the following corrections are made:", "correction"),
])
def test_the_start_of_the_regulatory_text_is_found_in_the_forms_documents_use(sentence, kind):
    text = f"\nDATES: Effective someday.\n\nSUMMARY: x.\n\n    Therefore, {sentence}\n\nPART 900--WIDGETS\n\n0\n1. In Sec.  900.3, revise paragraph (c).\n"
    located = fr_text.locate(text)
    assert located["amendment_kind"] == kind and [i["sections_named"] for i in located["instructions"]] == [["900.3"]]
    # without the sentence the printed form still shows where the regulatory text starts: a part heading and a mark
    other = text.replace(sentence, "nothing is changed.")
    bare = fr_text.locate(other)
    assert bare["amendment_kind"] == "instruction_marks" and [i["sections_named"] for i in bare["instructions"]] == [["900.3"]]
    assert other[bare["amendment_starts_at"]:].startswith("PART 900--WIDGETS")
    unheaded = other.replace("PART 900--WIDGETS\n\n", "")
    assert fr_text.locate(unheaded)["instructions"] == [] and fr_text.locate(unheaded)["amendment_kind"] is None


@pytest.mark.parametrize("opening", [
    "the Synthetic Agency amends 99 CFR part 900 as follows:",
    "the Synthetic Agency amends 99 CFR chapter IX as set forth below:",
    "the Agency adopts the interim final rule as final with the following changes to 99 CFR part 900:",
    "Accordingly, the Agency amends 99 CFR parts 900 and 901.",
])
def test_an_opening_sentence_in_other_words_does_not_hide_the_instructions(opening):
    text = (f"\nSUMMARY: x.\n\n    For the reasons stated, {opening}\n\nPART 900--SYNTHETIC \nWIDGETS\n\n0\n1. The authority "
            "citation for part 900 continues to read as follows:\n\n    Authority: synthetic.\n\n0\n2. In Sec.  900.3, revise "
            "paragraph (c).\n\nPART 901--SYNTHETIC GADGETS\n\n0\n 3. Revise Sec.  901.1.\n\n0\n4.Amend Sec.  901.2.\n")
    located = fr_text.locate(text)
    assert located["amendment_kind"] == "instruction_marks"
    assert [(i["number"], i["part"]) for i in located["instructions"]] == [(1, "900"), (2, "900"), (3, "901"), (4, "901")]
    assert [(p["part"], p["instructions"]) for p in located["parts"]] == [("900", 2), ("901", 2)]
    assert located["instructions"][1]["sections_named"] == ["900.3"]


def test_the_usual_words_inside_an_instruction_do_not_move_the_start():
    text = ("\nSUMMARY: x.\n\n    The Agency amends 99 CFR part 900 as follows:\n\nPART 900--WIDGETS\n\n0\n1. Revise Sec.  900.1.\n\n"
            "0\n2. Section 900.3 is amended as follows:\n\n0\na. Revise paragraph (a).\n\n0\n3. Remove Sec.  900.4.\n")
    assert [i["number"] for i in fr_text.locate(text)["instructions"]] == [1, 2, 3]


def test_a_correction_is_entered_by_its_bracketed_heading():
    text = "\nSUMMARY: x.\n\nSec.  900.3  [Corrected]\n\n0\n1. On page 5, in Sec.  900.3, correct paragraph (c).\n"
    located = fr_text.locate(text)
    assert located["amendment_kind"] == "instruction_marks" and [i["sections_named"] for i in located["instructions"]] == [["900.3"]]


def test_a_correction_printed_with_a_mark_and_no_number_is_located_under_its_heading():
    text = ("\nSUMMARY: x.\n\nI. Background\n\n0\nA marked paragraph elsewhere is not an instruction.\n\n"
            "Correction\n\n0\nIn FR Doc. 2026-00001, on page 5, in Sec.  900.3, the entry is corrected \nto read as follows:\n\n"
            "Sec.  900.3  [Corrected]\n\n* * * * *\n")
    located = fr_text.locate(text)
    (only,) = located["instructions"]
    assert only["number"] is None and only["sections_named"] == ["900.3"]
    assert text[only["start"]:only["end"]].startswith("In FR Doc. 2026-00001") and text[only["start"]:only["end"]].endswith("as follows:")
    assert text[located["amendment_starts_at"]:].startswith("Correction\n")
    # the same marked paragraph with no such heading above it is left alone
    assert fr_text.locate(text.replace("Correction\n\n0", "Other matters\n\n0"))["instructions"] == []
    # a numbered mark is not taken by this rule: it still needs a part or bracketed heading
    assert fr_text.locate("\nCorrection\n\n0\n1. In Sec.  900.3, correct paragraph (c).\n")["instructions"] == []


def test_held_only_reads_the_store_and_never_asks_the_source(raw):
    document = {"document_number": "2026-00010", "publication_date": "2026-02-20", "document_class": "final_rule"}
    missing = {"document_number": "2026-00011", "publication_date": "2026-02-21", "document_class": "final_rule"}
    first = fr_text.fetch_all(http(FakeGovInfo()), raw, [document])
    lines = len(raw.manifest())
    again = fr_text.fetch_all(None, raw, [document, missing], held_only=True)          # no client at all
    assert [r["status"] for r in again["documents"]] == ["already_held", "not_held"] and not again["complete"]
    assert again["counts"]["not_held"] == 1 and len(raw.manifest()) == lines              # nothing recorded against the source
    assert again["documents"][0]["located"] == first["documents"][0]["located"]
    assert "located" not in again["documents"][1]


def test_a_document_that_amends_nothing_or_has_no_dates_is_reported_as_such():
    text = "\n[FR Doc No: 2026-00011]\n\nACTION: Final rule; correction.\n\nSUMMARY: A synthetic correction.\n"
    located = fr_text.locate(text)
    assert located["dates_statement"] is None and located["instructions"] == [] and located["amendment_starts_at"] is None
    unlabelled = "\nDATES: Effective someday." + " x" * 3000
    span = fr_text.locate(unlabelled)["dates_statement"]
    assert span["ends_at_next_label"] is False and span["end"] - span["start"] == 4000


def test_a_page_for_another_document_is_quarantined_and_never_used(raw):
    other = {**DOC, "document_number": "2026-00099"}
    api = FakeGovInfo({fr_text.document_url("2026-02-20", "2026-00099"): PAGE})
    record = fr_text.fetch(http(api), raw, other)
    assert record["status"] == "rejected" and "the page says 2026-00010" in record["error"]
    assert "artifact_sha256" not in record and not any(r.get("artifact_sha256") for r in raw.manifest())
    assert list((raw.root / "quarantine").glob("*.json"))
    blocked = fr_text.fetch(http(FakeGovInfo({fr_text.document_url("2026-02-20", "2026-00010"): b"<html>Access denied</html>"})), raw, DOC)
    assert blocked["status"] == "rejected" and "one <pre> block" in blocked["error"]


def test_fetching_keeps_the_bytes_and_a_second_run_fetches_nothing(raw):
    api = FakeGovInfo()
    first = fr_text.fetch(http(api), raw, DOC)
    assert first["status"] == "fetched" and raw.get(first["artifact_sha256"]) == PAGE
    assert first["review_status"] == "staged" and first["treat_as_effective_law"] is False
    stored = [r for r in raw.manifest() if r.get("artifact_sha256") == first["artifact_sha256"]][0]
    assert stored["source_id"] == "govinfo_fr_html" and stored["source_version"] == "2026-02-20"
    again = fr_text.fetch(http(api), raw, DOC)
    assert again["status"] == "already_held" and len(api.calls) == 1
    assert {k: v for k, v in again.items() if k != "status"} == {k: v for k, v in first.items() if k != "status"}
    body = json.dumps(first)
    assert "SYNTHETIC" not in body and "retained for 5 years" not in body        # the record carries no text


def test_one_unavailable_document_is_reported_and_does_not_stop_the_others(raw):
    documents = [DOC, {**DOC, "document_number": "2026-00012"}, {**DOC, "document_number": "2026-00013", "document_class": "proposed_rule"}]
    result = fr_text.fetch_all(http(FakeGovInfo()), raw, documents)
    assert result["documents_considered"] == 2 and result["complete"] is False       # the proposed rule was not asked for
    assert result["counts"] == {"fetched": 1, "already_held": 0, "unavailable": 1, "rejected": 0, "not_held": 0}
    assert [r["status"] for r in result["documents"]] == ["fetched", "unavailable"]
    assert any(r.get("error") and r["source_url"].endswith("2026-00012.htm") for r in raw.manifest())
    assert result["without_a_dates_statement"] == [] and result["without_amendatory_instructions"] == []


def test_the_link_packet_quotes_the_rule_and_selects_nothing(tmp_path, raw, store):
    corpus.build(client(FakeEcfr(log_rows())), raw, store, 99, "900")
    documents = [{"document_number": d["document_number"], "document_class": "final_rule" if d["type"] == "Rule" else "proposed_rule",
                  "is_proposed": d["type"] != "Rule", "publication_date": d["publication_date"],
                  "effective_on_as_published": d.get("effective_on"), "treat_as_effective_law": False, "source": d}
                 for d in fr_docs()]
    page = PAGE                                                       # the synthetic page is document 2026-00010
    api = FakeGovInfo({fr_text.document_url("2026-01-20", "2026-00010"): page})
    result = fr_text.fetch_all(http(api), raw, documents)
    assert [(r["document_number"], r["status"]) for r in result["documents"]] == [
        ("2026-00010", "fetched"), ("2026-00020", "unavailable")]
    counts = lambda: [store.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("assertions", "dated_facts", "review_events")]
    before = counts()
    packet = linkpacket.render(store, raw, documents, result["documents"], title=99, part="900")
    assert "Every line here is unreviewed" in packet and "it is not a finding" in packet
    section = packet.split("## Change observed at 2026-03-01")[1].split("## Change observed at")[0]
    assert "### 2026-00010" in section and "Listed because: effective_on." in section
    assert "**Later documents on the same docket or RIN: 2026-00020.**" in section
    assert "> DATES: This rule is effective March 1, 2026. Compliance with Sec.  " in section
    assert "> 2. In Sec.  900.3, revise paragraph (c) to read as follows:" in section
    assert "Section headings printed under part 900 in this document: § 900.3, § 900.4." in section
    assert "Revise part 901" not in packet and "901.1" not in packet     # another part's instruction is left out
    assert "No staged final rule matches this date." in packet.split("## Change observed at 2026-06-01")[1]
    assert counts() == before                                          # reading the packet records nothing

    # without the text, the packet says so instead of leaving the gap unmarked
    bare = linkpacket.render(store, raw, documents, [r for r in result["documents"] if r["status"] == "unavailable"],
                             title=99, part="900")
    assert "The text of this document is not held. Fetch it before deciding." in bare and "> DATES" not in bare


def test_the_link_packet_names_an_instruction_printed_without_a_number(tmp_path, store):
    from regkg.storage.raw import RawStore
    corpus.build(client(FakeEcfr(log_rows())), RawStore(tmp_path / "ecfr-raw"), store, 99, "900")
    heading = b"\nPART 900--WIDGET QUALITY\n"
    assert PAGE.count(heading) == 1
    page = PAGE.replace(heading, b"\nCorrection\n\n0\nIn Sec.  900.3, the synthetic entry is corrected to read as follows:\n" + heading)
    raw = RawStore(tmp_path / "raw-correction")
    documents = [dict(DOC, publication_date="2026-01-20", is_proposed=False, effective_on_as_published="2026-03-01",
                      treat_as_effective_law=False, source=fr_docs()[0])]
    result = fr_text.fetch_all(http(FakeGovInfo({fr_text.document_url("2026-01-20", "2026-00010"): page})), raw, documents)
    numbers = [i["number"] for i in result["documents"][0]["located"]["instructions"]]
    assert numbers[0] is None and numbers[1:3] == [1, 2]
    packet = linkpacket.render(store, raw, documents, result["documents"], title=99, part="900")
    assert "Instruction printed without a number, characters " in packet and "Instruction None" not in packet
    assert "> In Sec.  900.3, the synthetic entry is corrected to read as follows:" in packet
    assert "Instruction 2, characters " in packet


def test_the_commands_need_live_and_keep_the_packet_in_the_workdir(tmp_path, capsys):
    docs = tmp_path / "documents.jsonl"
    docs.write_text(json.dumps(DOC) + "\n", encoding="utf-8")
    assert main(["--workdir", str(tmp_path / "w"), "fetch-fr-text", "--documents", str(docs)]) == 2
    assert "without --live" in capsys.readouterr().err
    records = tmp_path / "records.json"
    records.write_text(json.dumps({"documents": []}), encoding="utf-8")
    assert main(["--workdir", str(tmp_path / "w"), "link-packet", "--title", "99", "--part", "900", "--documents", str(docs),
                 "--fr-text", str(records), "--out", str(tmp_path / "outside.md")]) == 1
    assert "inside the working directory" in capsys.readouterr().out and not (tmp_path / "outside.md").exists()


COMMITTED = sorted((FIXTURES.parents[1] / "data" / "corpus").glob("*.fr-text.json"))


@pytest.mark.parametrize("path", COMMITTED, ids=lambda p: p.name)
def test_committed_text_records_hold_no_text_and_claim_nothing(path):
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body["review_status"] == "staged" and body["source_id"] == "govinfo_fr_html" and "unconfirmed" in body["note"]
    assert body["held"] + sum(d["status"] != "held" for d in body["documents"]) == body["documents_considered"]
    allowed = {"artifact_sha256", "byte_length", "characters", "document_class", "document_number", "header", "http_status",
               "located", "publication_date", "retrieved_at", "review_status", "source_id", "source_url", "status",
               "text_sha256", "treat_as_effective_law", "error"}
    for document in body["documents"]:
        assert set(document) <= allowed and document["treat_as_effective_law"] is False
        assert document["review_status"] == "staged"
        assert document["source_url"] == fr_text.document_url(document["publication_date"], document["document_number"])
        if document["status"] == "held":
            assert document["header"]["document_number"] == document["document_number"]
            located = document["located"]
            assert set(located) == {"locator_version", "dates_statement", "amendment_starts_at", "amendment_kind", "parts", "instructions"}
            for instruction in located["instructions"]:                 # offsets and identifiers only
                assert set(instruction) == {"number", "start", "end", "part", "sections_named", "parts_named"}



def test_a_numbered_item_in_the_preamble_is_not_an_instruction():
    text = ("\nSUMMARY: x.\n\n0\n1. In Sec.  900.9, a comment asked for a change.\n\n    Therefore, 99 CFR part 900 is amended as follows:\n\n"
            "PART 900--WIDGETS\n\n0\n1. In Sec.  900.3, revise paragraph (c).\n")
    assert [i["sections_named"] for i in fr_text.locate(text)["instructions"]] == [["900.3"]]
