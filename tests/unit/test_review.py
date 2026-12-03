import json
import sqlite3

import pytest

from conftest import ROOT, T0
from regkg.review import ReviewError, locate_quote

S3 = "/us/cfr/t99/s900.3"
QUOTE = "Quality records must be retained for 5 years from the date of manufacture."


def march(workflow, provision=S3):
    return workflow.store.as_of(provision, "2026-03-01")["version"]


def propose(workflow, quote=QUOTE, predicate="HAS_OBLIGATION", status="codified", created_by="extractor:x", **kw):
    version = march(workflow)
    span = locate_quote(version["text"], quote) if quote else None
    return workflow.propose(subject=S3, predicate=predicate, object="retain records 5 years", created_by=created_by,
                            method="manual_fixture", provision_version_id=version["id"] if quote else None,
                            span=span, quote=quote, source_legal_status=status, recorded_at=T0, **kw)


def approve(workflow, aid):
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    workflow.transition(aid, "approved", actor="approver:b", role="approver", at=T0)


def test_new_assertions_are_candidates_and_never_appear_as_approved(workflow):
    aid = propose(workflow)
    assert workflow.status(aid) == "candidate"
    assert workflow.approved() == []
    assert [a["id"] for a in workflow.queue()] == [aid]
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    assert workflow.approved() == []                       # reviewed is still not approved


def test_an_assertion_cannot_be_created_already_approved(workflow):
    for status in ("approved", "reviewed", "rejected"):
        with pytest.raises(ReviewError):
            propose(workflow, initial_status=status)


def test_full_path_to_approval_keeps_the_trail(workflow):
    aid = propose(workflow)
    approve(workflow, aid)
    assert [a["id"] for a in workflow.approved()] == [aid]
    assert [(e["from_status"], e["to_status"], e["actor"]) for e in workflow.history(aid)] == [
        (None, "candidate", "extractor:x"), ("candidate", "reviewed", "reviewer:a"), ("reviewed", "approved", "approver:b")]
    item = workflow.get(aid)
    assert item["source_artifact_sha256"] and item["quote"] == QUOTE
    assert item["valid_from"] is None and item["valid_to"] is None     # unknown stays unknown
    assert workflow.approved()[0]["validity_known"] is False


@pytest.mark.parametrize("path", [["approved"], ["reviewed", "candidate"], ["rejected", "candidate"]])
def test_illegal_transitions_are_refused(workflow, path):
    aid = propose(workflow)
    with pytest.raises(ReviewError):
        for step in path:
            workflow.transition(aid, step, actor="approver:b", role="approver", reason="r", at=T0)


def test_separation_of_duties_and_roles(workflow):
    aid = propose(workflow, created_by="analyst:sam")
    with pytest.raises(ReviewError, match="separation of duties"):
        workflow.transition(aid, "reviewed", actor="analyst:sam", role="reviewer")
    with pytest.raises(ReviewError, match="may not"):
        workflow.transition(aid, "reviewed", actor="someone", role="extractor")
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer")
    with pytest.raises(ReviewError, match="may not"):
        workflow.transition(aid, "approved", actor="reviewer:c", role="reviewer")
    with pytest.raises(ReviewError, match="separation of duties"):
        workflow.transition(aid, "approved", actor="analyst:sam", role="approver")


def test_quote_must_match_the_stored_text_exactly(workflow):
    version = march(workflow)
    start, end = locate_quote(version["text"], QUOTE)
    common = dict(subject=S3, predicate="HAS_OBLIGATION", object="o", created_by="x", method="llm_candidate:test",
                  provision_version_id=version["id"], source_legal_status="codified")
    with pytest.raises(ReviewError, match="does not match"):
        workflow.propose(span=(start, end), quote=QUOTE.replace("5 years", "50 years"), **common)   # fabricated quote
    with pytest.raises(ReviewError, match="does not match"):
        workflow.propose(span=(start + 1, end + 1), quote=QUOTE, **common)                          # wrong offsets
    with pytest.raises(ReviewError, match="unknown provision version"):
        workflow.propose(span=(start, end), quote=QUOTE, **{**common, "provision_version_id": S3 + "@sha256:" + "0" * 24})
    with pytest.raises(ReviewError, match="needs an exact source span"):
        workflow.propose(span=None, quote=None, **common)


def test_locate_quote_abstains_when_absent_or_repeated():
    with pytest.raises(ReviewError, match="not found"):
        locate_quote("abc", "x")
    with pytest.raises(ReviewError, match="more than once"):
        locate_quote("must must", "must")


@pytest.mark.parametrize("status", ["proposed", "guidance", "final_rule_not_yet_codified", "voluntary_standard", "unknown"])
def test_proposed_rules_and_guidance_never_become_approved_obligations(workflow, status):
    aid = propose(workflow, status=status)
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer")
    with pytest.raises(ReviewError, match="only codified text"):
        workflow.transition(aid, "approved", actor="approver:b", role="approver")
    assert workflow.status(aid) == "reviewed" and workflow.approved() == []


def test_advisory_suggestion_can_be_approved_but_stays_advisory(workflow):
    aid = propose(workflow, quote=None, predicate="SUGGESTED_EVIDENCE", status="analyst")
    assert workflow.queue()[0]["advisory"] is True
    approve(workflow, aid)
    item = workflow.approved()[0]
    assert item["predicate"] == "SUGGESTED_EVIDENCE" and item["source_legal_status"] == "analyst"
    assert item["stale_grounding"] is None


def test_reasons_are_required_and_rejection_is_terminal_but_kept(workflow):
    aid = propose(workflow)
    with pytest.raises(ReviewError, match="reason is required"):
        workflow.transition(aid, "rejected", actor="reviewer:a", role="reviewer")
    workflow.transition(aid, "rejected", actor="reviewer:a", role="reviewer", reason="wrong modality")
    with pytest.raises(ReviewError):
        workflow.transition(aid, "candidate", actor="reviewer:a", role="reviewer")
    assert workflow.get(aid)["status"] == "rejected" and workflow.history(aid)[-1]["reason"] == "wrong modality"


def test_emergency_unpublish_removes_from_approved_immediately(workflow):
    aid = propose(workflow)
    approve(workflow, aid)
    workflow.unpublish(aid, actor="anyone:reporter", role="user", reason="reported as erroneous")
    assert workflow.approved() == [] and workflow.status(aid) == "disputed"
    assert aid in [a["id"] for a in workflow.queue()]


def test_correction_is_a_new_assertion_that_supersedes_the_old(workflow):
    old = propose(workflow)
    approve(workflow, old)
    version = march(workflow)
    new = workflow.propose(subject=S3, predicate="HAS_OBLIGATION", object="retain quality records for 5 years",
                           created_by="extractor:x", method="manual_fixture", provision_version_id=version["id"],
                           span=locate_quote(version["text"], QUOTE), quote=QUOTE, source_legal_status="codified",
                           supersedes=old)
    assert new != old
    with pytest.raises(ReviewError, match="must be approved"):
        workflow.supersede(old, new, actor="approver:b", role="approver", reason="corrected wording")
    approve(workflow, new)
    workflow.supersede(old, new, actor="approver:b", role="approver", reason="corrected wording")
    assert [a["id"] for a in workflow.approved()] == [new]
    assert workflow.get(old)["object"] == "retain records 5 years"       # the old claim is still readable


def test_proposing_the_same_claim_twice_is_idempotent(workflow):
    assert propose(workflow) == propose(workflow)
    assert workflow.con.execute("SELECT COUNT(*) FROM assertions").fetchone()[0] == 1
    assert len(workflow.history(propose(workflow))) == 1


def test_assertions_and_events_are_append_only_in_the_database(workflow):
    aid = propose(workflow)
    for statement in ("UPDATE assertions SET object='x'", "DELETE FROM assertions",
                      "UPDATE review_events SET to_status='approved'", "DELETE FROM review_events"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            workflow.con.execute(statement)
    with pytest.raises(sqlite3.IntegrityError):
        workflow.con.execute("INSERT INTO review_events (assertion_id, to_status, actor, actor_role, at) "
                             "VALUES (?, 'verified', 'x', 'y', 'z')", (aid,))


def test_approved_assertion_is_flagged_stale_when_its_text_changes(workflow):
    aid = propose(workflow)
    approve(workflow, aid)
    assert workflow.approved(as_of="2026-03-15")[0]["stale_grounding"] is False
    assert workflow.approved(as_of="2026-06-01")[0]["stale_grounding"] is True    # June text says 2 years again
    assert workflow.approved()[0]["stale_grounding"] is True


def test_validity_window_filters_only_on_known_dates(workflow):
    aid = propose(workflow, valid_from="2026-03-01", valid_to="2026-05-31")
    approve(workflow, aid)
    assert workflow.approved(as_of="2026-02-01") == []
    assert len(workflow.approved(as_of="2026-04-01")) == 1
    assert workflow.approved(as_of="2026-07-01") == []
    assert workflow.approved(as_of="2026-04-01")[0]["validity_known"] is True


def test_assertions_match_the_json_schema(workflow):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "src/regkg/schemas/assertion.schema.json").read_text())
    aid = propose(workflow)
    item = workflow.get(aid)
    jsonschema.validate(item, schema)
    for bad in ({**item, "status": "verified"}, {**item, "source_legal_status": "law"},
                {**item, "span_start": None}, {**item, "confidence": 1.5}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)
