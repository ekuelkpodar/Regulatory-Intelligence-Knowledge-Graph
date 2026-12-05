"""Approved links and dates in as-of answers, change events named by a stable key, and a document's own ACTION line."""
import json

import pytest

from conftest import T0
from regkg import api, corpus, linkpacket, links, reconcile
from regkg.__main__ import main
from regkg.ingest import fr_text
from regkg.review import ReviewWorkflow
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore
from test_corpus_reconcile import CHANGE_1, FakeEcfr, built, client, log_rows  # noqa: F401  (built is a fixture)
from test_fr_text import DOC, PAGE, FakeGovInfo, http
from test_links import NUMBER, PART, S3, WHO, approve, count, ctx, date, link  # noqa: F401  (ctx is a fixture)

S1 = "/us/cfr/t99/s900.1"
NOTE = "Only approved claims are listed"


def answer(ctx, day, provision=S3):
    return links.as_of(ctx["store"], ctx["workflow"], provision, day)


# -- as-of answers -----------------------------------------------------------
def test_an_answer_lists_nothing_until_a_claim_is_approved(ctx):
    plain = ctx["store"].as_of(S3, "2026-03-10")
    empty = answer(ctx, "2026-03-10")
    assert empty["confirmed_amendments"]["links"] == [] and NOTE in empty["confirmed_amendments"]["note"]
    assert "not that no rule amended" in empty["confirmed_amendments"]["note"]
    assert {k: v for k, v in empty.items() if k != "confirmed_amendments"} == plain       # the observation is untouched
    aid = link(ctx)["assertion_id"]
    did = date(ctx)["assertion_id"]
    ctx["workflow"].transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    waiting = answer(ctx, "2026-03-10")
    assert waiting["confirmed_amendments"]["links"] == [] and waiting["caveats"] == plain["caveats"]
    assert aid not in json.dumps(waiting) and did not in json.dumps(waiting) and NUMBER not in json.dumps(waiting)


def test_an_approved_link_is_listed_with_the_approved_dates_that_cover_the_provision(ctx):
    workflow = ctx["workflow"]
    aid = link(ctx)["assertion_id"]
    whole = date(ctx)["assertion_id"]                                              # effective, whole document
    own = date(ctx, kind="compliance", date="2026-06-01", provision_ids=[S3], whole_document=False)["assertion_id"]
    other = date(ctx, kind="compliance", date="2026-09-01", provision_ids=[S1], whole_document=False)["assertion_id"]
    unapproved = date(ctx, kind="effective", date="2026-04-01", provision_ids=[S3], whole_document=False)["assertion_id"]
    for claim in (whole, own, other):
        approve(workflow, claim)
    assert answer(ctx, "2026-03-10")["confirmed_amendments"]["links"] == []        # dates alone tie nothing to § 900.3
    approve(workflow, aid)
    [listed] = answer(ctx, "2026-03-10")["confirmed_amendments"]["links"]
    assert listed["assertion_id"] == aid and listed["document_number"] == NUMBER and listed["amends"] == S3
    assert listed["resulting_version_id"] == ctx["version"] and listed["action_as_printed"] == "Final rule."
    assert listed["amendment_dates_in_source_log"] == [CHANGE_1] and listed["source_legal_status"] == "codified"
    assert listed["effective_dates"] == [{"date": "2026-03-01", "assertion_id": whole, "covers": "whole_document"}]
    assert listed["compliance_dates"] == [{"date": "2026-06-01", "assertion_id": own, "covers": [S3]}]
    text = json.dumps(answer(ctx, "2026-03-10"))
    assert other not in text and unapproved not in text and "2026-04-01" not in text
    # another section of the part sees only what covers it: no link to it has been approved
    assert answer(ctx, "2026-03-10", provision=S1)["confirmed_amendments"]["links"] == []
    # a dispute takes the claim out of the answer at once; nothing was copied anywhere
    workflow.unpublish(aid, actor="reviewer:a", role="reviewer", reason="wrong instruction quoted")
    assert answer(ctx, "2026-03-10")["confirmed_amendments"]["links"] == []
    assert count(ctx["store"], "dated_facts") == 0


def test_a_link_to_the_part_is_listed_for_its_sections(ctx):
    aid = link(ctx, provision_id=PART, resulting_version_id=None, change_events=[])["assertion_id"]
    approve(ctx["workflow"], aid)
    [listed] = answer(ctx, "2026-03-10", provision=S1)["confirmed_amendments"]["links"]
    assert listed["amends"] == PART and listed["resulting_version_id"] is None
    assert listed["source_legal_status"] == "final_rule_not_yet_codified"


@pytest.mark.parametrize("effective, day, expected", [
    ("2026-04-01", "2026-03-10", "before the stated effective date"),     # the snapshot already shows the result
    ("2026-02-01", "2026-02-28", "source conflict"),                      # the date has passed; the text is not there
    ("2026-03-01", "2026-03-10", None),                                   # date and snapshot agree
    ("2026-03-01", "2026-06-01", None),                                   # replaced later: that is not a conflict
    ("2026-03-01", "2026-02-28", None),                                   # before the date, old text: as expected
])
def test_a_disagreement_between_an_approved_date_and_the_snapshots_is_named_not_resolved(ctx, effective, day, expected):
    approve(ctx["workflow"], link(ctx)["assertion_id"])
    approve(ctx["workflow"], date(ctx, date=effective)["assertion_id"])
    plain, result = ctx["store"].as_of(S3, day), answer(ctx, day)
    added = [c for c in result["caveats"] if c not in plain["caveats"]]
    assert (result["state"], result["version"]) == (plain["state"], plain["version"])
    if expected is None:
        assert added == []
    else:
        assert len(added) == 1 and expected in added[0] and NUMBER in added[0] and effective in added[0]


def test_the_api_and_the_command_give_the_same_answer(ctx, capsys):
    workdir = ctx["raw"].root.parent
    approve(ctx["workflow"], link(ctx)["assertion_id"])
    waiting = date(ctx)["assertion_id"]
    served = api.handle(workdir, "/v1/provision", {"id": [S3], "as_of": ["2026-03-10"]})
    assert [l["document_number"] for l in served["confirmed_amendments"]["links"]] == [NUMBER]
    assert served["confirmed_amendments"]["links"][0]["effective_dates"] == [] and waiting not in json.dumps(served)
    assert main(["--workdir", str(workdir), "as-of", S3, "2026-03-10"]) == 0
    assert json.loads(capsys.readouterr().out) == served


# -- change events have a name that survives a rebuild ---------------------------
def test_an_event_key_is_the_same_in_every_store_and_a_row_number_is_not(ctx, tmp_path):
    events = reconcile.change_events(ctx["store"], PART)
    assert len({e["key"] for e in events}) == len(events) == 10 and all(e["key"].startswith("chg_") for e in events)
    other = CanonicalStore(tmp_path / "other.sqlite")
    corpus.build(client(FakeEcfr(list(reversed(log_rows())))), RawStore(tmp_path / "raw-other"), other, 99, "900")
    again = reconcile.change_events(other, PART)
    assert {e["key"] for e in again} == {e["key"] for e in events}
    number_of = lambda rows: {e["key"]: e["id"] for e in rows}
    assert number_of(again) != number_of(events)                       # the same events, numbered differently
    mine = reconcile.find_event(ctx["store"], ctx["key"])
    assert mine["id"] == ctx["event"] and reconcile.find_event(ctx["store"], str(ctx["event"]))["key"] == ctx["key"]
    assert reconcile.find_event(other, ctx["key"])["provision_id"] == S3
    changed = {**mine, "issue_date": "2026-03-02"}
    assert reconcile.event_key(changed) != ctx["key"]
    for missing in ("chg_" + "0" * 20, "999999", "first", ""):
        with pytest.raises(KeyError):
            reconcile.find_event(ctx["store"], missing)
    other.close()


def test_a_link_keeps_the_key_whichever_way_the_event_was_named(ctx):
    by_number = link(ctx, commit=False, change_events=[ctx["event"]])
    by_key = link(ctx, commit=False, change_events=[ctx["key"], str(ctx["event"])])        # named twice: one event
    assert by_number["assertion_id"] == by_key["assertion_id"]
    assert by_key["claim"]["scope"]["change_event_keys"] == [ctx["key"]]
    assert "change_event_ids" not in by_key["claim"]["scope"]
    with pytest.raises(links.LinkError, match="unknown change event chg_"):
        link(ctx, change_events=["chg_" + "0" * 20])
    approve(ctx["workflow"], link(ctx)["assertion_id"])
    change = next(c for c in links.status(ctx["store"], ctx["workflow"], PART)["changes"] if c["amendment_date"] == CHANGE_1)
    assert change["events_with_an_approved_link"] == 1


# -- what the document says it is ------------------------------------------------
def held(raw, action):
    page = PAGE.replace(b"ACTION: Final rule.", action)
    assert page != PAGE
    record = fr_text.fetch(http(FakeGovInfo({fr_text.document_url("2026-02-20", NUMBER): page})), raw, DOC, refetch=True)
    assert record["status"] == "fetched"
    return record


def spans(record):
    """Where the § 900.3 instruction and the DATES statement are in this page; they move with the ACTION line."""
    instruction = next(i for i in record["located"]["instructions"] if i["sections_named"] == ["900.3"])
    dates = record["located"]["dates_statement"]
    return (instruction["start"], instruction["end"]), (dates["start"], dates["end"])


def test_the_action_line_is_copied_as_printed_and_never_classified():
    text = fr_text.extract_text(PAGE)
    assert fr_text.header(text)["action_as_printed"] == "Final rule."
    wrapped = text.replace("ACTION: Final rule.", "ACTION: Final rule; further delay of effective date; request for \ncomments.")
    assert fr_text.header(wrapped)["action_as_printed"] == "Final rule; further delay of effective date; request for comments."
    assert fr_text.header(text.replace("ACTION: Final rule.", "Final rule."))["action_as_printed"] is None
    assert fr_text.LOCATOR_VERSION == "1.3.0"


@pytest.mark.parametrize("action, warned", [
    (b"ACTION: Availability of guidance.", "reads 'Availability of guidance.', not a final rule by its own description"),
    (b"ACTION: Notification; order granting \nalternative.", "reads 'Notification; order granting alternative.'"),
    (b"ACTION: Final rule; correction.", None),
    (b"ACTION: Direct FINAL RULE.", None),
    (b"Final rule.", "no ACTION line was found"),
])
def test_a_document_that_does_not_call_itself_a_final_rule_is_pointed_out_and_not_refused(ctx, action, warned):
    record = held(ctx["raw"], action)
    instruction, dates = spans(record)
    report = link(ctx, text_records=[record], span=instruction, commit=False)
    stated = links.propose_date(ctx["workflow"], ctx["raw"], text_records=[record], document_number=NUMBER,
                                kind="effective", date="2026-03-01", span=dates, created_by=WHO,
                                whole_document=True, documents=[])
    expected = None if action == b"Final rule." else " ".join(action.decode().split())[len("ACTION: "):]
    assert report["claim"]["scope"]["action_as_printed"] == stated["claim"]["scope"]["action_as_printed"] == expected
    for result in (report, stated):
        assert ([w for w in result["warnings"] if warned in w] if warned else not result["warnings"])
    # the line is part of the claim: the same quote under another description is another claim
    assert report["assertion_id"] != link(ctx, commit=False)["assertion_id"]
    assert count(ctx["store"]) == 0


def test_the_link_packet_prints_the_action_line_and_the_event_keys(ctx):
    documents = [{"document_number": NUMBER, "document_class": "final_rule", "is_proposed": False,
                  "publication_date": "2026-02-20", "effective_on_as_published": CHANGE_1, "treat_as_effective_law": False,
                  "source": {"cfr_references": [{"title": 99, "part": 900}], "docket_ids": [], "regulation_id_numbers": []}}]
    packet = linkpacket.render(ctx["store"], ctx["raw"], documents, ctx["records"], title=99, part="900")
    section = packet.split(f"## Change observed at {CHANGE_1}")[1].split("## Change observed at")[0]
    assert "- The document's own ACTION line: Final rule." in section and "Not a final rule" not in section
    assert f"`{ctx['key']}` § 900.3" in section and "(removed)" in section
    assert "--change-event <chg_...>" in packet
    guidance = held(ctx["raw"], b"ACTION: Availability of guidance.")
    packet = linkpacket.render(ctx["store"], ctx["raw"], documents, [guidance], title=99, part="900")
    assert "ACTION line: Availability of guidance. **Not a final rule by its own description**" in packet


def test_a_date_from_another_document_is_not_attached_to_a_link(ctx):
    approve(ctx["workflow"], link(ctx)["assertion_id"])
    other_number = "2026-00020"
    page = PAGE.replace(NUMBER.encode(), other_number.encode())
    other = fr_text.fetch(http(FakeGovInfo({fr_text.document_url("2026-02-20", other_number): page})), ctx["raw"],
                          {**DOC, "document_number": other_number})
    assert other["status"] == "fetched"
    stray = date(ctx, text_records=[other], document_number=other_number, date="2026-05-05")["assertion_id"]
    approve(ctx["workflow"], stray)
    [listed] = answer(ctx, "2026-03-10")["confirmed_amendments"]["links"]
    assert listed["effective_dates"] == [] and stray not in json.dumps(answer(ctx, "2026-03-10"))


def test_a_link_that_names_no_resulting_text_cannot_disagree_with_a_snapshot(ctx):
    approve(ctx["workflow"], link(ctx, provision_id=PART, resulting_version_id=None, change_events=[])["assertion_id"])
    approve(ctx["workflow"], date(ctx, date="2026-02-01")["assertion_id"])
    for provision in (S3, S1):
        for day in ("2026-01-20", "2026-03-10"):
            assert answer(ctx, day, provision=provision)["caveats"] == ctx["store"].as_of(provision, day)["caveats"]
            [listed] = answer(ctx, day, provision=provision)["confirmed_amendments"]["links"]
            assert [d["date"] for d in listed["effective_dates"]] == ["2026-02-01"]
