"""Recording an amendment link: a person's claim, quoted from the rule itself, reviewed like any other."""
import csv
import io
import json
import sqlite3

import pytest

from conftest import FIXTURES, ROOT, T0
from regkg import explorer, ids, links
from regkg.__main__ import main
from regkg.graph import property_graph, rdf_export
from regkg.ingest import fr_text
from regkg.review import ReviewError, ReviewWorkflow, packet, worksheet
from regkg.review import evidence as doc_evidence
from regkg.store import CanonicalStore
from test_corpus_reconcile import CHANGE_1, built, staged  # noqa: F401  (built is a fixture)
from test_fr_text import DOC, PAGE, FakeGovInfo, http
from test_review import QUOTE, S3, propose

PART = "/us/cfr/t99/pt900"
NUMBER = "2026-00010"
WHO = "analyst:n"


@pytest.fixture
def ctx(built, raw, store):
    """A built synthetic corpus, the synthetic rule's text held in the raw store, and a workflow that can read it."""
    record = fr_text.fetch(http(FakeGovInfo()), raw, DOC)
    assert record["status"] == "fetched"
    text = fr_text.text_of(raw, record)
    instruction = next(i for i in record["located"]["instructions"] if i["sections_named"] == ["900.3"])
    dates = record["located"]["dates_statement"]
    event = store.con.execute("SELECT id FROM change_events WHERE provision_id=? AND amendment_date=?",
                              (S3, CHANGE_1)).fetchone()[0]
    from regkg import reconcile
    key = reconcile.find_event(store, event)["key"]
    return {"key": key, "raw": raw, "store": store, "workflow": ReviewWorkflow(store, raw), "records": [record], "record": record,
            "text": text, "instruction": (instruction["start"], instruction["end"]),
            "dates": (dates["start"], dates["end"]), "event": event,
            "version": store.as_of(S3, CHANGE_1)["version"]["id"]}


def link(ctx, commit=True, **kw):
    args = dict(text_records=ctx["records"], document_number=NUMBER, provision_id=S3, span=ctx["instruction"],
                created_by=WHO, change_events=[ctx["event"]], resulting_version_id=ctx["version"], documents=[],
                commit=commit)
    args.update(kw)
    return links.propose_amends(ctx["workflow"], ctx["raw"], **args)


def approve(workflow, aid):
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    workflow.transition(aid, "approved", actor="approver:b", role="approver", at=T0)


def count(store, table="assertions"):
    return store.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# -- the claim ---------------------------------------------------------------
def test_a_check_shows_the_quote_and_writes_nothing(ctx):
    report = link(ctx, commit=False)
    assert report["committed"] is False and report["status"] is None
    assert report["quote"] == "2. In Sec.  900.3, revise paragraph (c) to read as follows:"
    assert report["claim"]["subject"] == "/us/fr/doc/2026-00010" and report["claim"]["object"] == S3
    assert report["warnings"] == [] and "not confirmed" in report["note"]
    assert count(ctx["store"]) == 0 and count(ctx["store"], "document_evidence") == 0


def test_commit_records_a_candidate_with_the_exact_quote_and_where_it_came_from(ctx):
    report = link(ctx)
    item = ctx["workflow"].get(report["assertion_id"])
    assert report["assertion_id"] == link(ctx, commit=False)["assertion_id"]      # the check named the same claim
    assert item["status"] == "candidate" and item["predicate"] == "AMENDS" and item["created_by"] == WHO
    assert item["provision_version_id"] is None and item["quote"] is None       # it does not quote the CFR
    assert item["source_legal_status"] == "codified" and item["valid_from"] is None   # no date is implied
    assert item["scope"] == {"document_number": NUMBER, "publication_date": "2026-02-20",
                             "action_as_printed": "Final rule.", "change_event_keys": [ctx["key"]],
                             "amendment_dates_in_source_log": [CHANGE_1],
                             "resulting_version_id": ctx["version"]}
    [row] = item["document_evidence"]
    start, end = ctx["instruction"]
    assert row == {"role": "amendatory_instruction", "source_id": "govinfo_fr_html", "document_number": NUMBER,
                   "document_class": "final_rule", "artifact_sha256": ctx["record"]["artifact_sha256"],
                   "text_method": "govinfo_pre_text", "text_sha256": ctx["record"]["text_sha256"],
                   "span_start": start, "span_end": end, "quote": ctx["text"][start:end]}
    assert ctx["workflow"].approved() == []
    link(ctx)                                                                   # recording it again adds nothing
    assert count(ctx["store"]) == 1 and count(ctx["store"], "document_evidence") == 1


def test_a_link_is_confirmed_only_by_two_other_people(ctx):
    aid = link(ctx)["assertion_id"]
    workflow = ctx["workflow"]
    with pytest.raises(ReviewError, match="separation of duties"):
        workflow.transition(aid, "reviewed", actor=WHO, role="reviewer")
    with pytest.raises(ReviewError, match="must be reviewed|not allowed"):
        workflow.transition(aid, "approved", actor="approver:b", role="approver")
    before = links.status(ctx["store"], workflow, PART)
    assert before["links"] == {"candidate": 1}
    change = next(c for c in before["changes"] if c["amendment_date"] == CHANGE_1)
    assert change["events_with_an_approved_link"] == 0 and change["claims_awaiting_a_decision"] == 1
    approve(workflow, aid)
    assert [a["id"] for a in workflow.approved()] == [aid] and workflow.approved()[0]["stale_grounding"] is None
    after = links.status(ctx["store"], workflow, PART)
    change = next(c for c in after["changes"] if c["amendment_date"] == CHANGE_1)
    assert after["links"] == {"approved": 1} and change["approved_links_from"] == [NUMBER]
    assert change["events_with_an_approved_link"] == 1 and change["change_events"] == 4
    assert all(c["events_with_an_approved_link"] == 0 for c in after["changes"] if c["amendment_date"] != CHANGE_1)
    assert ctx["text"][:40] not in json.dumps(after) and "revise paragraph" not in json.dumps(after)   # no text


def test_without_a_resulting_version_the_rule_is_not_called_codified(ctx):
    report = link(ctx, resulting_version_id=None, change_events=[])
    assert ctx["workflow"].get(report["assertion_id"])["source_legal_status"] == "final_rule_not_yet_codified"
    assert any("no change event is named" in w for w in report["warnings"])
    assert report["assertion_id"] != link(ctx, commit=False)["assertion_id"]


# -- what is refused ---------------------------------------------------------
@pytest.mark.parametrize("change, message", [
    (dict(span=(0, 10 ** 7)), "outside the document text"),
    (dict(span=(50, 50)), "outside the document text"),
    (dict(document_number="2026-00099"), "no text record"),
    (dict(provision_id="/us/cfr/t99/s900.99"), "unknown provision"),
    (dict(change_events=[10 ** 6]), "unknown change event"),
    (dict(resulting_version_id=S3 + "@sha256:" + "0" * 24), "unknown provision version"),
    (dict(created_by=" "), "created_by"),
])
def test_a_claim_that_does_not_hold_together_is_refused_and_nothing_is_written(ctx, change, message):
    with pytest.raises(links.LinkError, match=message):
        link(ctx, **change)
    assert count(ctx["store"]) == 0


def test_a_quote_is_a_passage_not_the_document(ctx, monkeypatch):
    start, end = ctx["instruction"]
    monkeypatch.setattr(doc_evidence, "MAX_QUOTE", end - start - 1)
    with pytest.raises(links.LinkError, match="too long to be a passage"):
        link(ctx)
    monkeypatch.setattr(doc_evidence, "MAX_QUOTE", end - start)
    assert link(ctx)["committed"] is True


def test_a_change_event_or_version_of_another_provision_is_refused(ctx):
    other = ctx["store"].con.execute("SELECT id FROM change_events WHERE provision_id=? AND amendment_date=?",
                                     ("/us/cfr/t99/s900.1", CHANGE_1)).fetchone()[0]
    with pytest.raises(links.LinkError, match="is about /us/cfr/t99/s900.1"):
        link(ctx, change_events=[other])
    other_version = ctx["store"].as_of("/us/cfr/t99/s900.1", CHANGE_1)["version"]["id"]
    with pytest.raises(links.LinkError, match="is not a version of"):
        link(ctx, resulting_version_id=other_version)
    # a part can be the thing amended; then any event of that part may be named, but not one of another part
    report = link(ctx, provision_id=PART, change_events=[other, ctx["event"]], resulting_version_id=None)
    keys = ctx["workflow"].get(report["assertion_id"])["scope"]["change_event_keys"]
    assert len(keys) == 2 and ctx["key"] in keys and keys == sorted(keys)


def test_only_a_final_rule_supports_a_link(ctx):
    proposed = {**ctx["record"], "document_class": "proposed_rule"}
    with pytest.raises(links.LinkError, match="only a final rule does"):
        link(ctx, text_records=[proposed])
    unheld = {k: v for k, v in ctx["record"].items() if k != "artifact_sha256"}
    with pytest.raises(links.LinkError, match="is not held"):
        link(ctx, text_records=[{**unheld, "status": "unavailable"}])
    assert count(ctx["store"]) == 0


def test_the_quote_is_checked_against_the_bytes_and_the_page_must_be_that_document(ctx):
    workflow, record = ctx["workflow"], ctx["record"]
    start, end = ctx["instruction"]
    good = {"role": "amendatory_instruction", "source_id": record["source_id"], "document_number": NUMBER,
            "document_class": "final_rule", "artifact_sha256": record["artifact_sha256"], "start": start, "end": end,
            "quote": ctx["text"][start:end]}

    def create(**change):
        return workflow.propose(subject=ids.fr_document_id(NUMBER), predicate="AMENDS", object=S3, created_by=WHO,
                                method="manual_fixture", source_legal_status="final_rule_not_yet_codified",
                                document_evidence=[{**good, **change}])
    for change, message in ((dict(quote="2. In Sec.  900.3, revise paragraph (d) to read as follows:"), "does not match"),
                            (dict(start=start + 1, end=end + 1), "does not match"),
                            (dict(document_number="2026-00099"), "not usable as document 2026-00099"),
                            (dict(artifact_sha256="0" * 64), "does not hold artifact"),
                            (dict(text_sha256="0" * 64), "not the text the evidence was recorded against"),
                            (dict(source_id="federal_register_api"), "no known way"),
                            (dict(role="proof"), "unknown evidence role"),
                            (dict(start=float(start)), "whole numbers"),
                            (dict(quote=None), "needs quote")):
        with pytest.raises(ReviewError, match=message):
            create(**change)
    blank = ctx["text"].index("\n\n")
    with pytest.raises(ReviewError, match="blank"):
        create(start=blank, end=blank + 2, quote="\n\n")
    with pytest.raises(ReviewError, match="quoted twice"):
        workflow.propose(subject=ids.fr_document_id(NUMBER), predicate="AMENDS", object=S3, created_by=WHO,
                         method="manual_fixture", source_legal_status="final_rule_not_yet_codified",
                         document_evidence=[good, dict(good)])
    with pytest.raises(ReviewError, match="none was given"):
        ReviewWorkflow(ctx["store"]).propose(
            subject=ids.fr_document_id(NUMBER), predicate="AMENDS", object=S3, created_by=WHO, method="manual_fixture",
            source_legal_status="final_rule_not_yet_codified", document_evidence=[good])
    assert count(ctx["store"]) == 0
    assert workflow.status(create()) == "candidate"


def test_a_rules_words_never_ground_an_obligation_and_a_link_never_goes_without_them(ctx):
    workflow, record = ctx["workflow"], ctx["record"]
    start, end = ctx["instruction"]
    quote = {"source_id": record["source_id"], "document_number": NUMBER, "document_class": "final_rule",
             "artifact_sha256": record["artifact_sha256"], "start": start, "end": end, "quote": ctx["text"][start:end]}
    version = ctx["store"].get_version(ctx["version"])
    span = (version["text"].index(QUOTE), version["text"].index(QUOTE) + len(QUOTE))
    base = dict(subject=S3, object="x", created_by=WHO, method="manual_fixture")
    with pytest.raises(ReviewError, match="only the provision text supports it"):
        workflow.propose(**base, predicate="HAS_OBLIGATION", provision_version_id=ctx["version"], span=span, quote=QUOTE,
                         source_legal_status="codified", document_evidence=[quote])
    with pytest.raises(ReviewError, match="only the provision text supports it"):
        workflow.propose(**base, predicate="HAS_SUMMARY", document_evidence=[quote])
    for predicate in ("AMENDS", "HAS_EFFECTIVE_DATE", "HAS_COMPLIANCE_DATE"):
        with pytest.raises(ReviewError, match="needs an exact quote from it"):
            workflow.propose(**base, predicate=predicate, source_legal_status="final_rule_not_yet_codified")
        with pytest.raises(ReviewError, match="not a provision version"):
            workflow.propose(**base, predicate=predicate, provision_version_id=ctx["version"], span=span, quote=QUOTE,
                             source_legal_status="codified", document_evidence=[quote])
        for status in ("proposed", "guidance", "analyst", "unknown"):
            with pytest.raises(ReviewError, match="cannot rest on a source with legal status"):
                workflow.propose(**base, predicate=predicate, source_legal_status=status, document_evidence=[quote])
    assert count(ctx["store"]) == 0


def test_approval_reads_the_bytes_again(ctx):
    workflow = ctx["workflow"]
    aid = link(ctx)["assertion_id"]
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    with pytest.raises(ReviewError, match="could not be verified.*none was given"):
        ReviewWorkflow(ctx["store"]).transition(aid, "approved", actor="approver:b", role="approver")
    path = ctx["raw"].object_path(ctx["record"]["artifact_sha256"])
    original = path.read_bytes()
    path.chmod(0o644)
    path.unlink()
    with pytest.raises(ReviewError, match="could not be verified.*does not hold"):
        workflow.transition(aid, "approved", actor="approver:b", role="approver")
    assert workflow.status(aid) == "reviewed"
    path.write_bytes(original)
    workflow.transition(aid, "approved", actor="approver:b", role="approver", at=T0)
    assert workflow.status(aid) == "approved"


def test_evidence_is_part_of_the_claim_and_cannot_be_changed(ctx):
    first = link(ctx)["assertion_id"]
    start, end = ctx["instruction"]
    second = link(ctx, span=(start, end - 1))["assertion_id"]
    assert first != second and count(ctx["store"], "document_evidence") == 2
    for statement in ("UPDATE document_evidence SET quote='x'", "DELETE FROM document_evidence"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ctx["store"].con.execute(statement)
    with pytest.raises(sqlite3.IntegrityError):                       # the quote must be as long as its span
        ctx["store"].con.execute(
            "INSERT INTO document_evidence (assertion_id, role, source_id, document_number, document_class, "
            "artifact_sha256, text_method, text_sha256, span_start, span_end, quote, recorded_at) "
            "VALUES (?, 'other', 's', 'n', 'final_rule', 'a', 'm', 't', 0, 5, 'abc', ?)", (first, T0))
    ctx["store"].con.rollback()
    # a claim without document evidence has the ID it always had
    payload = {"subject": S3, "predicate": "HAS_OBLIGATION", "object": "x", "scope": {}, "jurisdiction": "us",
               "provision_version_id": None, "span_start": None, "span_end": None, "method": "m", "supersedes": None}
    as_before = "asrt_" + ids.sha256_hex(ids.canonical_json(payload).encode("utf-8"))[:20]
    assert ids.assertion_id(payload) == ids.assertion_id({**payload, "document_evidence": []}) == as_before
    assert ids.assertion_id({**payload, "document_evidence": [["a", 0, 5, "other"]]}) != as_before


def test_an_existing_store_gains_the_table_and_keeps_its_assertions(tmp_path, loaded):
    old = tmp_path / "old-migrations"
    old.mkdir()
    for script in sorted((ROOT / "migrations").glob("*.sql")):
        if not script.name.startswith("0005"):
            (old / script.name).write_bytes(script.read_bytes())
    path = tmp_path / "old.sqlite"
    with CanonicalStore(path, migrations_dir=old) as store:
        from conftest import ingest
        from regkg.storage.raw import RawStore
        ingest(RawStore(tmp_path / "raw2"), store, "2026-03-01")
        aid = propose(ReviewWorkflow(store))
        assert not store.con.execute("SELECT 1 FROM sqlite_master WHERE name='document_evidence'").fetchone()
    with CanonicalStore(path) as store:
        item = ReviewWorkflow(store).get(aid)
        assert item["document_evidence"] == [] and item["status"] == "candidate" and item["quote"] == QUOTE


# -- warnings ----------------------------------------------------------------
def test_warnings_tell_the_person_what_to_check_and_block_nothing(ctx):
    authority = next(i for i in ctx["record"]["located"]["instructions"] if i["number"] == 1)
    report = link(ctx, span=(authority["start"], authority["end"]), commit=False)
    assert any("does not contain '900.3'" in w for w in report["warnings"])
    # "900.3" inside "900.30" or "1900.3" is not a mention of the section
    assert links.propose_amends.__module__ == "regkg.links"
    later = [staged(NUMBER, published="2026-02-20"), staged("2026-00044", published="2026-04-01")]
    for doc in later:
        doc["source"]["docket_ids"] = ["Docket No. SYN-2026-0001"]
    report = link(ctx, documents=later, commit=False)
    assert any("2026-00044" in w and "may correct" in w for w in report["warnings"])
    report = link(ctx, documents=None, commit=False)
    assert any("were not looked for" in w for w in report["warnings"])
    assert link(ctx, documents=[], commit=False)["warnings"] == []
    assert count(ctx["store"]) == 0


# -- dates -------------------------------------------------------------------
def date(ctx, commit=True, **kw):
    args = dict(text_records=ctx["records"], document_number=NUMBER, kind="effective", date="2026-03-01",
                span=ctx["dates"], created_by=WHO, whole_document=True, documents=[], commit=commit)
    args.update(kw)
    return links.propose_date(ctx["workflow"], ctx["raw"], **args)


def test_a_date_is_the_persons_reading_with_the_passage_it_was_read_from(ctx):
    report = date(ctx)
    item = ctx["workflow"].get(report["assertion_id"])
    assert item["predicate"] == "HAS_EFFECTIVE_DATE" and item["object"] == "2026-03-01" and item["status"] == "candidate"
    assert item["scope"]["applies_to"] == "whole_document" and item["valid_from"] is None
    assert item["document_evidence"][0]["role"] == "dates_statement"
    assert item["document_evidence"][0]["quote"].startswith("DATES: This rule is effective March 1, 2026.")
    assert report["warnings"] == []
    # nothing is copied into the store's dated facts: an unapproved reading is not a date
    assert count(ctx["store"], "dated_facts") == 0
    other = date(ctx, kind="compliance", date="2026-06-01", provision_ids=[S3], whole_document=False)
    item = ctx["workflow"].get(other["assertion_id"])
    assert item["predicate"] == "HAS_COMPLIANCE_DATE" and item["scope"]["applies_to"] == [S3]
    status = links.status(ctx["store"], ctx["workflow"], PART)
    assert status["dates"] == {} and status["links"] == {}                       # no link recorded: nothing to hang them on
    link(ctx)
    status = links.status(ctx["store"], ctx["workflow"], PART)
    assert status["dates"] == {"candidate": 2} and {d["object"] for d in status["date_claims"]} == {"2026-03-01", "2026-06-01"}


def test_the_date_is_never_taken_from_the_passage_and_a_mismatch_is_only_a_warning(ctx):
    report = date(ctx, date="2031-01-01", commit=False)
    assert report["claim"]["object"] == "2031-01-01"
    assert any("does not contain the year 2031" in w for w in report["warnings"])


@pytest.mark.parametrize("change, message", [
    (dict(kind="publication"), "is not one of"),
    (dict(date="March 1, 2026"), "is not YYYY-MM-DD"),
    (dict(date="2026-02-30"), "is not a calendar date"),
    (dict(whole_document=False), "say what the date covers"),
    (dict(provision_ids=[S3]), "say what the date covers"),
    (dict(whole_document=False, provision_ids=["/us/cfr/t99/s900.99"]), "unknown provision"),
    (dict(span=(0, 10 ** 7)), "outside the document text"),
])
def test_a_date_claim_that_does_not_hold_together_is_refused(ctx, change, message):
    with pytest.raises(links.LinkError, match=message):
        date(ctx, **change)
    assert count(ctx["store"]) == 0


# -- review ------------------------------------------------------------------
def test_the_packet_and_the_worksheet_show_the_rules_words(ctx):
    aid = link(ctx)["assertion_id"]
    date_id = date(ctx, provision_ids=[S3], whole_document=False)["assertion_id"]
    elsewhere = date(ctx, kind="compliance", date="2026-06-01")["assertion_id"]       # whole document: no part
    text = packet.render(ctx["store"], ctx["workflow"], part_id=PART)
    assert f"## {aid} — AMENDS" in text and f"## {date_id} — HAS_EFFECTIVE_DATE" in text and elsewhere not in text
    assert "> 2. In Sec.  900.3, revise paragraph (c) to read as follows:" in text
    assert "the claim quotes the document, not the CFR" in text and "Quoted from document 2026-00010 (final_rule" in text
    assert elsewhere in packet.render(ctx["store"], ctx["workflow"])
    rows = worksheet.rows(ctx["store"], ctx["workflow"], part_id=PART)
    assert {r["assertion_id"] for r in rows} == {aid, date_id}
    row = next(r for r in rows if r["assertion_id"] == aid)
    assert row["quote"] == "2. In Sec.  900.3, revise paragraph (c) to read as follows:" and row["decision"] == ""
    assert row["quote_sha256"] == worksheet.quote_hash(row["quote"]) != worksheet.quote_hash("")
    filled = [dict(r, decision="accept") if r["assertion_id"] == aid else dict(r) for r in rows]
    tampered = [dict(r, quote_sha256=worksheet.quote_hash("")) for r in filled]
    assert worksheet.apply(ctx["workflow"], tampered, actor="reviewer:a", role="reviewer", commit=True)["problems"]
    assert worksheet.apply(ctx["workflow"], filled, actor=WHO, role="reviewer", commit=True)["problems"]   # the creator
    done = worksheet.apply(ctx["workflow"], filled, actor="reviewer:a", role="reviewer", commit=True)
    assert done["committed"] and ctx["workflow"].status(aid) == "reviewed" and ctx["workflow"].status(date_id) == "candidate"


# -- projections ---------------------------------------------------------------
def test_projections_carry_an_approved_link_and_keep_an_unapproved_one_apart(ctx, tmp_path):
    workflow = ctx["workflow"]
    aid = link(ctx)["assertion_id"]
    pending = date(ctx, provision_ids=[S3], whole_document=False)["assertion_id"]
    approve(workflow, aid)
    result = rdf_export.export(ctx["store"], workflow, tmp_path / "rdf")
    approved_ttl = (tmp_path / "rdf" / "approved.ttl").read_text()
    assert "regkg:documentEvidence" in approved_ttl and "regkg:AMENDS" in approved_ttl
    assert "HAS_EFFECTIVE_DATE" not in approved_ttl and "HAS_EFFECTIVE_DATE" in (tmp_path / "rdf" / "unapproved.ttl").read_text()
    for name in ("approved", "unapproved"):
        check = rdf_export.validate(result[name]["path"])
        assert check["conforms"], check["messages"]

    graph = property_graph.export(ctx["store"], workflow, tmp_path / "graph")
    read = lambda name: list(csv.DictReader((tmp_path / "graph" / name).open(encoding="utf-8", newline="")))
    nodes, edges = read("nodes.csv"), read("edges.csv")
    assert graph["approved_assertions"] == 1 and graph["unapproved_assertions"] == 1 and graph["dangling_references"] == []
    assert [n["name"] for n in nodes if n["label"] == "FrDocument"] == [NUMBER]
    mine = {(e["type"], e["target"]) for e in edges if e["source"] == aid}
    assert mine == {("ASSERTION_SUBJECT", "/us/fr/doc/2026-00010"), ("QUOTES_DOCUMENT", "/us/fr/doc/2026-00010"),
                    ("ASSERTION_OBJECT", S3)}
    assert not any(e["source"] == pending for e in edges)
    assert any(e["source"] == pending for e in read("unapproved_edges.csv"))
    assert '\\"' not in (tmp_path / "graph" / "edges.csv").read_text() and "revise paragraph" not in json.dumps(edges)

    data = explorer.collect(ctx["store"], workflow)
    section = next(s for p in data["parts"] for s in p["sections"] if s["id"] == S3)
    [shown] = section["approved_assertions"]
    assert shown["predicate"] == "AMENDS" and shown["object"] == "Federal Register document 2026-00010"
    assert shown["quote"].startswith("2. In Sec.  900.3") and section["unapproved_assertion_count"] == 1
    assert data["counts"]["approved_assertions"] == 1 and data["counts"]["unapproved_assertions"] == 1
    assert "2026-03-01 (Federal" not in json.dumps(data)                         # the unapproved date is a bare count


@pytest.mark.parametrize("name, message", [
    ("approved_amends_without_document_evidence.ttl", "has no quote from that document"),
    ("approved_amends_from_proposed_rule.ttl", "not a final rule"),
    ("document_evidence_on_an_obligation.ttl", "only provision text can support"),
    ("document_evidence_without_artifact.ttl", "must name the raw artifact"),
])
def test_shacl_reports_each_defect_of_a_document_grounded_claim(name, message):
    result = rdf_export.validate(FIXTURES / "shacl" / name)
    assert not result["conforms"] and any(message in m for m in result["messages"]), result["messages"]


def test_shacl_accepts_an_approved_link_quoted_from_a_final_rule():
    result = rdf_export.validate(FIXTURES / "shacl" / "valid_approved_amends.ttl")
    assert result["conforms"], result["messages"]


def test_code_and_ontology_agree_on_which_predicates_quote_the_amending_document():
    import rdflib
    from regkg.review.workflow import BINDING_PREDICATES, DOCUMENT_GROUNDED
    core = rdflib.Graph().parse(str(ROOT / "ontology" / "regkg-core.ttl"), format="turtle")
    ns = rdflib.Namespace("https://example.org/regkg/")
    declared = {str(s).rsplit("/", 1)[1] for s in core.subjects(rdflib.RDF.type, ns.DocumentGroundedPredicate)}
    assert declared == DOCUMENT_GROUNDED and DOCUMENT_GROUNDED <= BINDING_PREDICATES


# -- command line --------------------------------------------------------------
def test_the_commands_check_by_default_and_record_only_with_commit(ctx, tmp_path, capsys):
    workdir = ctx["raw"].root.parent
    records = tmp_path / "fr-text.json"
    records.write_text(json.dumps({"documents": ctx["records"]}), encoding="utf-8")
    start, end = ctx["instruction"]
    base = ["--workdir", str(workdir), "propose-link", "--document", NUMBER, "--fr-text", str(records),
            "--provision", S3, "--start", str(start), "--end", str(end), "--actor", WHO,
            "--change-event", str(ctx["event"]), "--resulting-version", ctx["version"]]
    assert main(base) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["committed"] is False and out["note"].startswith("Nothing recorded: this was a check.")
    assert out["quote"].startswith("2. In Sec.  900.3") and any("were not looked for" in w for w in out["warnings"])
    assert count(ctx["store"]) == 0
    assert main(base + ["--commit"]) == 0
    aid = json.loads(capsys.readouterr().out)["assertion_id"]
    assert ctx["workflow"].status(aid) == "candidate"
    assert main(["--workdir", str(workdir), "propose-link", "--document", NUMBER, "--fr-text", str(records),
                 "--provision", S3, "--start", "0", "--end", "99999999", "--actor", WHO, "--commit"]) == 1
    assert "outside the document text" in json.loads(capsys.readouterr().out)["error"]

    d0, d1 = ctx["dates"]
    dated = ["--workdir", str(workdir), "propose-date", "--document", NUMBER, "--fr-text", str(records), "--kind",
             "effective", "--date", "2026-03-01", "--start", str(d0), "--end", str(d1), "--actor", WHO]
    assert main(dated) == 1 and "say what the date covers" in json.loads(capsys.readouterr().out)["error"]
    assert main(dated + ["--whole-document", "--commit"]) == 0
    assert json.loads(capsys.readouterr().out)["claim"]["predicate"] == "HAS_EFFECTIVE_DATE"

    # the decisions are recorded with the commands every other assertion uses, and approval needs the raw store
    assert main(["--workdir", str(workdir), "decide", aid, "--to", "reviewed", "--actor", WHO, "--role", "reviewer"]) == 1
    capsys.readouterr()
    assert main(["--workdir", str(workdir), "decide", aid, "--to", "reviewed", "--actor", "reviewer:a", "--role", "reviewer"]) == 0
    assert main(["--workdir", str(workdir), "decide", aid, "--to", "approved", "--actor", "approver:b", "--role", "approver"]) == 0
    capsys.readouterr()
    out_file = tmp_path / "status.json"
    assert main(["--workdir", str(workdir), "link-status", "--title", "99", "--part", "900", "--out", str(out_file)]) == 0
    capsys.readouterr()
    status = json.loads(out_file.read_text())
    assert status["links"] == {"approved": 1} and status["dates"] == {"candidate": 1}
    assert "revise paragraph" not in out_file.read_text()
