"""The review ledger: what people recorded can be backed up and put back, and nothing in the file is taken on trust."""
import hashlib
import json

import pytest

from conftest import T0, ingest
from regkg import ledger
from regkg.__main__ import main
from regkg.review import ReviewWorkflow, locate_quote
from regkg.store import CanonicalStore
from test_links import approve as approve_link
from test_links import ctx, date, link  # noqa: F401  (ctx is a fixture)
from test_corpus_reconcile import built  # noqa: F401  (a fixture ctx needs)
from test_review import QUOTE, S3, approve, march, propose

SNAPSHOTS = ("2026-01-15", "2026-03-01", "2026-06-01")


@pytest.fixture
def other(tmp_path, raw):
    """A second store holding the same synthetic text and no human record."""
    with CanonicalStore(tmp_path / "other.sqlite") as second:
        for snapshot in SNAPSHOTS:
            ingest(raw, second, snapshot)
        yield second


def tables(store):
    """Everything a restore is meant to reproduce, without row numbers."""
    con = store.con
    return {"assertions": sorted((tuple(r) for r in con.execute("SELECT * FROM assertions")), key=repr),
            "events": sorted((tuple(r)[1:] for r in con.execute("SELECT * FROM review_events")), key=repr),
            "evidence": sorted((tuple(r) for r in con.execute(
                "SELECT assertion_id, " + ", ".join(ledger.EVIDENCE_FIELDS) + " FROM document_evidence")), key=repr),
            "status": sorted(tuple(r) for r in con.execute("SELECT assertion_id, status FROM assertion_status"))}


def count(store, table="assertions"):
    return store.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def rewrite(text, change):
    """A ledger altered by ``change(entries)`` and given a matching digest: what a careful forger would write."""
    lines = [json.loads(line) for line in text.splitlines()]
    entries = lines[1:-1]
    change(entries)
    for entry in entries:
        entry["id"] = ledger._claim_id(entry)
    body = ledger._line(lines[0]) + "".join(ledger._line(e) for e in entries)
    end = {"record": "end", "assertions": len(entries),
           "review_events": sum(len(e["review_events"]) for e in entries),
           "document_evidence": sum(len(e["document_evidence"]) for e in entries),
           "sha256_of_the_lines_above": hashlib.sha256(body.encode("utf-8")).hexdigest()}
    return body + ledger._line(end)


def history(workflow):
    """A candidate, a rejected claim, an approved claim and its approved correction."""
    plain = propose(workflow, scope={"case": "plain"})
    rejected = propose(workflow, scope={"case": "six years"})
    workflow.transition(rejected, "rejected", actor="reviewer:a", role="reviewer", reason="the text says 5", at=T0)
    old = propose(workflow)
    approve(workflow, old)
    version = march(workflow)
    new = workflow.propose(subject=S3, predicate="HAS_OBLIGATION", object="retain quality records for 5 years",
                           created_by="extractor:x", method="manual_fixture", provision_version_id=version["id"],
                           span=locate_quote(version["text"], QUOTE), quote=QUOTE, source_legal_status="codified",
                           supersedes=old, recorded_at="2026-12-01T00:00:00Z")     # recorded "before" the one it replaces
    approve(workflow, new)
    workflow.supersede(old, new, actor="approver:b", role="approver", reason="corrected wording")
    return {"plain": plain, "rejected": rejected, "old": old, "new": new}


# -- export ------------------------------------------------------------------
def test_the_ledger_holds_every_assertion_with_its_history_and_is_the_same_each_time(workflow):
    made = history(workflow)
    text = ledger.export(workflow.store)
    assert text == ledger.export(workflow.store)
    parsed = ledger.read(text)
    assert parsed["counts"] == {"assertions": 4, "review_events": count(workflow.store, "review_events"),
                                "document_evidence": 0}
    by_id = {e["id"]: e for e in parsed["entries"]}
    assert set(by_id) == set(made.values())
    assert [e["to_status"] for e in by_id[made["old"]]["review_events"]] == ["candidate", "reviewed", "approved", "superseded"]
    assert by_id[made["rejected"]]["review_events"][-1]["reason"] == "the text says 5"
    order = [e["id"] for e in parsed["entries"]]
    assert order.index(made["old"]) < order.index(made["new"])        # a successor never comes before what it replaces
    header = json.loads(text.splitlines()[0])
    assert header["format"] == "regkg-review-ledger" and "Not a source of law" in header["note"]


def test_an_empty_store_gives_a_ledger_that_restores_nothing(loaded, raw, other):
    text = ledger.export(loaded)
    assert ledger.read(text)["counts"] == {"assertions": 0, "review_events": 0, "document_evidence": 0}
    report = ledger.restore(other, raw, text, commit=True)
    assert report["committed"] is False and report["problems"] == []


# -- the file is checked before anything else ----------------------------------
def test_a_changed_cut_or_foreign_file_is_refused(workflow):
    history(workflow)
    text = ledger.export(workflow.store)
    with pytest.raises(ledger.LedgerError, match="digest"):
        ledger.read(text.replace("the text says 5", "the text says 6"))
    lines = text.splitlines(keepends=True)
    with pytest.raises(ledger.LedgerError, match="digest"):
        ledger.read("".join(lines[:2] + lines[3:]))                    # a record dropped
    with pytest.raises(ledger.LedgerError, match="cut short"):
        ledger.read("".join(lines[:-1]))
    with pytest.raises(ledger.LedgerError, match="not a review ledger"):
        ledger.read('{"a": 1}\n{"b": 2}\n')
    with pytest.raises(ledger.LedgerError, match="not a review ledger"):
        ledger.read("decision,reason\naccept,\n")
    with pytest.raises(ledger.LedgerError, match="not a review ledger"):
        ledger.read("")
    with pytest.raises(ledger.LedgerError, match="not understood"):
        ledger.read(text.replace('"format_version":1', '"format_version":2'))


def test_an_assertion_id_must_be_the_id_of_the_claim_recorded_with_it(workflow):
    history(workflow)
    text = ledger.export(workflow.store)

    def change_object_only(entries):
        entries[0]["object"] = "retain records 50 years"
    forged = rewrite(text, change_object_only)
    lines = [json.loads(line) for line in forged.splitlines()]
    original = json.loads(text.splitlines()[1])["id"]
    lines[1]["id"] = original                                           # keep the old ID on the changed claim
    body = "".join(ledger._line(r) for r in lines[:-1])
    lines[-1]["sha256_of_the_lines_above"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    with pytest.raises(ledger.LedgerError, match="not the ID of the claim"):
        ledger.read(body + ledger._line(lines[-1]))


def test_the_same_assertion_twice_or_wrong_counts_are_refused(workflow):
    propose(workflow)
    text = ledger.export(workflow.store)
    lines = text.splitlines(keepends=True)
    body = lines[0] + lines[1] + lines[1]
    end = json.loads(lines[-1])
    end["sha256_of_the_lines_above"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    with pytest.raises(ledger.LedgerError, match="more than once"):
        ledger.read(body + ledger._line(end))
    body = lines[0] + lines[1]
    end.update(assertions=7, sha256_of_the_lines_above=hashlib.sha256(body.encode("utf-8")).hexdigest())
    with pytest.raises(ledger.LedgerError, match="counts"):
        ledger.read(body + ledger._line(end))


# -- restore -------------------------------------------------------------------
def test_a_restore_is_a_check_until_commit_and_then_reproduces_every_record(workflow, raw, other):
    history(workflow)
    text = ledger.export(workflow.store)
    report = ledger.restore(other, raw, text)
    assert report["committed"] is False and report["problems"] == []
    assert report["counts"] == {"assertions_to_add": 4, "review_events_to_add": count(workflow.store, "review_events"),
                                "already_held": 0, "store_is_ahead": 0, "problems": 0}
    assert count(other) == 0 and count(other, "review_events") == 0
    assert ledger.restore(other, raw, text, commit=True)["committed"] is True
    assert tables(other) == tables(workflow.store)
    assert ledger.export(other) == text                                  # timestamps and people are the ledger's
    restored = ReviewWorkflow(other, raw)
    assert [a["id"] for a in restored.approved()] == [a["id"] for a in workflow.approved()]


def test_restoring_twice_adds_nothing(workflow, raw, other):
    history(workflow)
    text = ledger.export(workflow.store)
    ledger.restore(other, raw, text, commit=True)
    before = tables(other)
    report = ledger.restore(other, raw, text, commit=True)
    assert report["committed"] is False and report["counts"]["already_held"] == 4
    assert report["counts"]["assertions_to_add"] == 0 and tables(other) == before
    assert ledger.restore(workflow.store, raw, text, commit=True)["counts"]["already_held"] == 4   # and into itself


def test_a_later_ledger_adds_only_the_decisions_the_store_lacks(workflow, raw, other):
    aid = propose(workflow)
    ledger.restore(other, raw, ledger.export(workflow.store), commit=True)
    approve(workflow, aid)
    report = ledger.restore(other, raw, ledger.export(workflow.store), commit=True)
    assert report["counts"] == {"assertions_to_add": 0, "review_events_to_add": 2, "already_held": 0, "store_is_ahead": 0, "problems": 0}
    assert tables(other) == tables(workflow.store)


def test_a_store_that_knows_more_than_the_ledger_is_never_overwritten(workflow, raw, other):
    aid = propose(workflow)
    early = ledger.export(workflow.store)
    ledger.restore(other, raw, early, commit=True)
    ReviewWorkflow(other, raw).transition(aid, "rejected", actor="reviewer:z", role="reviewer", reason="no", at=T0)
    approve(workflow, aid)                                               # the two stores now disagree
    before = tables(other)
    report = ledger.restore(other, raw, ledger.export(workflow.store), commit=True)
    assert report["committed"] is False and "nothing is overwritten" in report["problems"][0]["error"]
    assert tables(other) == before
    # an older ledger is not a problem for a store that has moved on: there is nothing in it to add
    report = ledger.restore(other, raw, early, commit=True)
    assert report["problems"] == [] and report["counts"]["store_is_ahead"] == 1 and report["committed"] is False
    assert tables(other) == before


def test_one_refused_record_refuses_the_whole_ledger(workflow, raw, tmp_path):
    history(workflow)
    text = ledger.export(workflow.store)
    with CanonicalStore(tmp_path / "partial.sqlite") as partial:         # holds no text at all
        report = ledger.restore(partial, raw, text, commit=True)
        assert report["committed"] is False and len(report["problems"]) == 4
        assert all("unknown provision version" in p["error"] or "in neither the ledger nor the store" in p["error"]
                   for p in report["problems"])
        assert count(partial) == 0 and count(partial, "review_events") == 0


def test_a_quote_is_compared_again_with_the_text_in_the_target_store(workflow, raw, other):
    propose(workflow)

    def move_the_span(entries):
        entries[0]["span_start"] += 1
        entries[0]["span_end"] += 1
    report = ledger.restore(other, raw, rewrite(ledger.export(workflow.store), move_the_span), commit=True)
    assert report["committed"] is False and "quote does not match" in report["problems"][0]["error"]
    assert count(other) == 0


@pytest.mark.parametrize("change, message", [
    (lambda e: e["review_events"].__setitem__(slice(1, 2), []), "gap"),                      # approved without review
    (lambda e: e["review_events"][1].update(actor="extractor:x"), "separation of duties"),
    (lambda e: e["review_events"][2].update(actor_role="reviewer"), "may not move"),
    (lambda e: e["review_events"][0].update(to_status="approved"), "cannot be created as"),
    (lambda e: e["review_events"][0].update(actor="someone:else"), "not created by"),
    (lambda e: e["review_events"][2].update(at=None), "has no time"),
    (lambda e: e["review_events"][1].update(actor=" "), "names nobody"),
    (lambda e: e["review_events"].clear(), "no review history"),
    (lambda e: e["review_events"].append({"from_status": "approved", "to_status": "rejected", "actor": "reviewer:a",
                                          "actor_role": "reviewer", "reason": "x", "at": T0}), "not allowed"),
    (lambda e: e["review_events"].append({"from_status": "approved", "to_status": "disputed", "actor": "reviewer:a",
                                          "actor_role": "reviewer", "reason": "", "at": T0}), "reason is required"),
    (lambda e: e["review_events"].append({"from_status": "approved", "to_status": "superseded", "actor": "approver:b",
                                          "actor_role": "approver", "reason": "x", "at": T0}), "no approved assertion names it"),
])
def test_a_history_the_workflow_could_not_have_produced_is_refused(workflow, raw, other, change, message):
    approve(workflow, propose(workflow))
    forged = rewrite(ledger.export(workflow.store), lambda entries: change(entries[0]))
    report = ledger.restore(other, raw, forged, commit=True)
    assert report["committed"] is False and message in report["problems"][0]["error"]
    assert count(other) == 0 and count(other, "review_events") == 0


@pytest.mark.parametrize("status", ["proposed", "guidance"])
def test_an_approval_the_workflow_would_refuse_is_refused_on_restore(workflow, raw, other, status):
    approve(workflow, propose(workflow))
    forged = rewrite(ledger.export(workflow.store), lambda entries: entries[0].update(source_legal_status=status))
    report = ledger.restore(other, raw, forged, commit=True)
    assert report["committed"] is False and "only codified text supports it" in report["problems"][0]["error"]


def test_a_binding_claim_without_a_quote_is_refused(workflow, raw, other):
    propose(workflow)

    def drop_the_quote(entries):
        entries[0].update(span_start=None, span_end=None, quote=None)
    report = ledger.restore(other, raw, rewrite(ledger.export(workflow.store), drop_the_quote), commit=True)
    assert "needs an exact source span" in report["problems"][0]["error"]


def test_a_successor_needs_what_it_replaces(workflow, raw, other):
    made = history(workflow)
    text = ledger.export(workflow.store)
    lines = [json.loads(line) for line in text.splitlines()]
    kept = [r for r in lines[1:-1] if r["id"] != made["old"]]
    body = ledger._line(lines[0]) + "".join(ledger._line(r) for r in kept)
    end = {"record": "end", "assertions": 3, "review_events": sum(len(r["review_events"]) for r in kept),
           "document_evidence": 0, "sha256_of_the_lines_above": hashlib.sha256(body.encode("utf-8")).hexdigest()}
    report = ledger.restore(other, raw, body + ledger._line(end), commit=True)
    assert report["committed"] is False
    assert [p["assertion_id"] for p in report["problems"]] == [made["new"]]
    assert "in neither the ledger nor the store" in report["problems"][0]["error"]


# -- claims that quote a Federal Register document ----------------------------------
def test_links_and_dates_come_back_with_their_evidence_and_are_read_from_the_bytes_again(ctx, tmp_path):
    workflow, raw = ctx["workflow"], ctx["raw"]
    amends = link(ctx)["assertion_id"]
    approve_link(workflow, amends)
    dated = date(ctx)["assertion_id"]
    text = ledger.export(ctx["store"])
    assert ledger.read(text)["counts"]["document_evidence"] == 2
    with CanonicalStore(tmp_path / "second.sqlite") as second:
        report = ledger.restore(second, raw, text, commit=True)
        assert report["committed"] is True, report
        assert tables(second) == tables(ctx["store"])
        restored = ReviewWorkflow(second, raw)
        assert restored.status(amends) == "approved" and restored.status(dated) == "candidate"
        assert restored.get(amends)["document_evidence"] == workflow.get(amends)["document_evidence"]
        assert ledger.export(second) == text


def test_document_evidence_is_refused_when_the_bytes_are_not_held_or_do_not_say_it(ctx, tmp_path):
    from regkg.storage.raw import RawStore
    link(ctx)
    text = ledger.export(ctx["store"])
    with CanonicalStore(tmp_path / "second.sqlite") as second:
        report = ledger.restore(second, RawStore(tmp_path / "empty-raw"), text, commit=True)
        assert report["committed"] is False and "does not hold artifact" in report["problems"][0]["error"]
        report = ledger.restore(second, None, text, commit=True)
        assert report["committed"] is False and "raw store" in report["problems"][0]["error"]

        def other_words(entries):
            entries[0]["document_evidence"][0]["quote"] = "2. In Sec.  900.3, remove paragraph (c) altogether now:"
        report = ledger.restore(second, ctx["raw"], rewrite(text, other_words), commit=True)
        assert "quote does not match the document text" in report["problems"][0]["error"]

        def other_class(entries):
            entries[0]["document_evidence"][0]["document_class"] = "proposed_rule"
        report = ledger.restore(second, ctx["raw"], rewrite(text, other_class), commit=True)
        assert "only a final rule does" in report["problems"][0]["error"]

        def other_method(entries):
            entries[0]["document_evidence"][0]["text_method"] = "typed_in_by_hand"
        report = ledger.restore(second, ctx["raw"], rewrite(text, other_method), commit=True)
        assert "not what the raw store gives" in report["problems"][0]["error"]
        assert count(second) == 0 and count(second, "document_evidence") == 0


def test_evidence_cannot_be_added_to_or_taken_from_a_claim(ctx, tmp_path):
    link(ctx)
    text = ledger.export(ctx["store"])
    lines = [json.loads(line) for line in text.splitlines()]
    lines[1]["document_evidence"] = []                                   # the claim, without what it rests on
    body = "".join(ledger._line(r) for r in lines[:-1])
    lines[-1].update(document_evidence=0, sha256_of_the_lines_above=hashlib.sha256(body.encode("utf-8")).hexdigest())
    with pytest.raises(ledger.LedgerError, match="not the ID of the claim"):
        ledger.read(body + ledger._line(lines[-1]))


# -- command line ----------------------------------------------------------------
def test_command_line_round_trip(tmp_path, capsys):
    source, target = tmp_path / "a", tmp_path / "b"
    assert main(["--workdir", str(source), "pilot-fixture", "--no-validate"]) == 0
    assert main(["--workdir", str(target), "pilot-fixture", "--no-validate"]) == 0
    capsys.readouterr()
    assert main(["--workdir", str(source), "export-ledger", "--out", str(tmp_path / "outside.jsonl")]) == 1
    assert "inside the working directory" in capsys.readouterr().out and not (tmp_path / "outside.jsonl").exists()
    out = source / "backup" / "ledger.jsonl"
    assert main(["--workdir", str(source), "export-ledger", "--out", str(out)]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert exported["assertions"] > 0 and "not a signature" in exported["note"]
    assert main(["--workdir", str(source), "verify-ledger", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"

    with CanonicalStore(target / "canonical.sqlite") as store:
        held = count(store)
    assert main(["--workdir", str(target), "restore-ledger", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["committed"] is False
    assert report["counts"]["assertions_to_add"] + report["counts"]["already_held"] == exported["assertions"]
    assert main(["--workdir", str(target), "restore-ledger", str(out), "--commit"]) == 0
    capsys.readouterr()
    with CanonicalStore(target / "canonical.sqlite") as store:
        assert count(store) >= held and count(store) >= exported["assertions"]
    assert main(["--workdir", str(target), "restore-ledger", str(out), "--commit"]) == 0
    assert "already holds everything" in json.loads(capsys.readouterr().out)["note"]

    broken = source / "backup" / "broken.jsonl"
    broken.write_text(out.read_text(encoding="utf-8").replace("candidate", "approved", 1), encoding="utf-8")
    assert main(["--workdir", str(target), "verify-ledger", str(broken)]) == 1
    assert "digest" in capsys.readouterr().out
    assert main(["--workdir", str(target), "restore-ledger", str(broken), "--commit"]) == 1
    assert main(["--workdir", str(target), "restore-ledger", str(source / "missing.jsonl")]) == 1


def test_the_same_claim_recorded_differently_is_refused(workflow, raw, other):
    propose(workflow)
    text = ledger.export(workflow.store)
    ledger.restore(other, raw, text, commit=True)
    before = tables(other)

    def another_author(entries):
        entries[0]["created_by"] = "extractor:y"
        entries[0]["review_events"][0]["actor"] = "extractor:y"
    report = ledger.restore(other, raw, rewrite(text, another_author), commit=True)
    assert report["committed"] is False and "different content" in report["problems"][0]["error"]
    assert tables(other) == before
