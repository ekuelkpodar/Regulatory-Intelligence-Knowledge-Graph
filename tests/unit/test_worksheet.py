"""The review worksheet: a table a person fills in, and a strict import of what they decided."""
import csv
import io
import json

import pytest

from regkg.__main__ import main
from regkg.review import ReviewError, worksheet
from test_review import QUOTE, S3, propose

OTHER_QUOTE = "Quality records must be retained"


@pytest.fixture
def sheet(workflow):
    first = propose(workflow)
    second = propose(workflow, quote=OTHER_QUOTE, predicate="HAS_CONDITION")
    rows = worksheet.rows(workflow.store, workflow)
    return {"ids": [first, second], "rows": rows}


def fill(rows, **decisions):
    """What a person would do: write a decision and perhaps a reason into some rows."""
    out = [dict(r) for r in rows]
    for row in out:
        if row["assertion_id"] in decisions:
            decision = decisions[row["assertion_id"]]
            row["decision"], row["reason"] = decision if isinstance(decision, tuple) else (decision, "")
    return out


def test_a_worksheet_lists_the_queue_with_empty_decisions(workflow, sheet):
    rows = sheet["rows"]
    assert {r["assertion_id"] for r in rows} == set(sheet["ids"]) and tuple(rows[0]) == worksheet.COLUMNS
    assert all(r["decision"] == "" and r["reason"] == "" and r["status"] == "candidate" for r in rows)
    assert all(r["provision"] == S3 and r["quote_sha256"] == worksheet.quote_hash(r["quote"]) for r in rows)
    assert all(r["observed_from"] and r["on_current_text"] in ("yes", "no") for r in rows)
    text = worksheet.to_csv(rows)
    assert [r["assertion_id"] for r in csv.DictReader(io.StringIO(text))] == [r["assertion_id"] for r in rows]
    workflow.transition(sheet["ids"][0], "rejected", actor="reviewer:a", role="reviewer", reason="not a duty")
    assert [r["assertion_id"] for r in worksheet.rows(workflow.store, workflow)] == [sheet["ids"][1]]   # decided: gone
    assert worksheet.rows(workflow.store, workflow, part_id="/us/cfr/t99/pt901") == []
    assert worksheet._cell("=SUM(A1)") == " =SUM(A1)" and worksheet._cell("(a) Text") == "(a) Text"


def test_an_untouched_worksheet_records_nothing(workflow, sheet):
    report = worksheet.apply(workflow, sheet["rows"], actor="reviewer:a", role="reviewer", commit=True)
    assert report["committed"] is False and report["counts"] == {"to_record": 0, "not_decided": 2, "problems": 0, "by_outcome": {}}
    assert {workflow.status(a) for a in sheet["ids"]} == {"candidate"}


def test_checking_is_the_default_and_commit_records_under_the_persons_name(workflow, sheet):
    first, second = sheet["ids"]
    filled = fill(sheet["rows"], **{first: "accept", second: ("reject", "restates the definition")})
    check = worksheet.apply(workflow, filled, actor="reviewer:a", role="reviewer")
    assert check["committed"] is False and check["problems"] == []
    assert check["counts"]["by_outcome"] == {"rejected": 1, "reviewed": 1}
    assert {workflow.status(a) for a in sheet["ids"]} == {"candidate"}                  # a check writes nothing

    done = worksheet.apply(workflow, filled, actor="reviewer:a", role="reviewer", commit=True)
    assert done["committed"] is True
    assert (workflow.status(first), workflow.status(second)) == ("reviewed", "rejected")
    assert workflow.history(second)[-1]["reason"] == "restates the definition"
    assert {e["actor"] for a in sheet["ids"] for e in workflow.history(a) if e["to_status"] != "candidate"} == {"reviewer:a"}
    assert workflow.approved() == []                                                   # reviewed is not approved

    # the same file again: every row has moved on, so it is refused, not applied twice
    events = len(workflow.history(first)) + len(workflow.history(second))
    again = worksheet.apply(workflow, filled, actor="reviewer:a", role="reviewer", commit=True)
    assert again["committed"] is False and len(again["problems"]) == 2
    assert len(workflow.history(first)) + len(workflow.history(second)) == events


def test_approval_needs_an_approver_and_a_fresh_worksheet(workflow, sheet):
    first, _second = sheet["ids"]
    worksheet.apply(workflow, fill(sheet["rows"], **{first: "accept"}), actor="reviewer:a", role="reviewer", commit=True)
    fresh = worksheet.rows(workflow.store, workflow, statuses=("reviewed",))
    assert [r["assertion_id"] for r in fresh] == [first]
    refused = worksheet.apply(workflow, fill(fresh, **{first: "accept"}), actor="reviewer:a", role="reviewer", commit=True)
    assert not refused["committed"] and "cannot accept" in refused["problems"][0]["error"]
    done = worksheet.apply(workflow, fill(fresh, **{first: "accept"}), actor="approver:b", role="approver", commit=True)
    assert done["committed"] and workflow.status(first) == "approved"
    # an approver cannot skip the review step with a worksheet either
    candidates = worksheet.rows(workflow.store, workflow, statuses=("candidate",))
    skip = worksheet.apply(workflow, fill(candidates, **{candidates[0]["assertion_id"]: "accept"}),
                           actor="approver:b", role="approver", commit=True)
    assert not skip["committed"] and workflow.status(candidates[0]["assertion_id"]) == "candidate"


@pytest.mark.parametrize("damage, message", [
    (lambda r, ids: r[0].update(decision="yes"), "is not one of"),
    (lambda r, ids: r[0].update(decision="reject", reason=""), "a reason is required"),
    (lambda r, ids: r[0].update(decision="", reason="looks fine"), "a reason without a decision"),
    (lambda r, ids: r[0].update(decision="accept", quote_sha256="0" * 64), "not the assertion's quote"),
    (lambda r, ids: r[0].update(decision="accept", assertion_id="asrt_nope"), "unknown assertion"),
    (lambda r, ids: r[0].update(decision="accept", status="reviewed"), "is now candidate"),
    (lambda r, ids: r.append(dict(r[0], decision="accept")) or r[0].update(decision="accept"), "more than once"),
    # a decision moved to another row: the hash belongs to the quote the person read
    (lambda r, ids: r[0].update(decision="accept", assertion_id=r[1]["assertion_id"]), "not the assertion's quote"),
])
def test_one_bad_row_refuses_the_whole_worksheet(workflow, sheet, damage, message):
    rows = fill(sheet["rows"], **{sheet["ids"][1]: "accept"} if "more than once" not in message else {})
    rows.sort(key=lambda r: r["assertion_id"] != sheet["ids"][0])
    damage(rows, sheet["ids"])
    report = worksheet.apply(workflow, rows, actor="reviewer:a", role="reviewer", commit=True)
    assert report["committed"] is False and any(message in p["error"] for p in report["problems"]), report["problems"]
    assert {workflow.status(a) for a in sheet["ids"]} == {"candidate"}                  # the good row was not recorded either


def test_the_generator_cannot_apply_a_worksheet_and_a_name_is_required(workflow, sheet):
    filled = fill(sheet["rows"], **{a: "accept" for a in sheet["ids"]})
    own = worksheet.apply(workflow, filled, actor="extractor:x", role="reviewer", commit=True)
    assert not own["committed"] and all("separation of duties" in p["error"] for p in own["problems"])
    nameless = worksheet.apply(workflow, filled, actor="  ", role="reviewer", commit=True)
    assert not nameless["committed"] and nameless["problems"][0]["row"] is None
    assert {workflow.status(a) for a in sheet["ids"]} == {"candidate"}


def test_several_decisions_are_recorded_together_or_not_at_all(workflow, sheet):
    first, second = sheet["ids"]
    with pytest.raises(ReviewError):
        workflow.transition_many([(first, "reviewed", None), (second, "rejected", None)], actor="reviewer:a", role="reviewer")
    assert workflow.history(first)[-1]["to_status"] == "candidate"
    with pytest.raises(ReviewError, match="more than once"):
        workflow.transition_many([(first, "reviewed", None), (first, "reviewed", None)], actor="reviewer:a", role="reviewer")
    assert workflow.transition_many([(first, "reviewed", None), (second, "disputed", "unclear")],
                                    actor="reviewer:a", role="reviewer") == 2


def test_the_commands_write_inside_the_workdir_and_check_before_committing(tmp_path, capsys):
    workdir = tmp_path / "work"
    assert main(["--workdir", str(workdir), "pilot-fixture"]) == 0
    capsys.readouterr()
    assert main(["--workdir", str(workdir), "review-worksheet", "--out", str(tmp_path / "outside.csv")]) == 1
    assert "inside the working directory" in capsys.readouterr().out and not (tmp_path / "outside.csv").exists()
    path = workdir / "review" / "sheet.csv"
    assert main(["--workdir", str(workdir), "review-worksheet", "--out", str(path)]) == 0
    listed = json.loads(capsys.readouterr().out)
    rows = worksheet.read(path)
    assert listed["rows"] == len(rows)
    if not rows:
        pytest.skip("the fixture pilot leaves nothing in the queue")
    rows[0]["decision"], rows[0]["reason"] = "dispute", "needs a second reader"
    path.write_text(worksheet.to_csv(rows), encoding="utf-8")
    assert main(["--workdir", str(workdir), "apply-decisions", str(path), "--actor", "reviewer:a", "--role", "reviewer"]) == 0
    check = json.loads(capsys.readouterr().out)
    assert check["committed"] is False and "decisions" not in check and "--commit" in check["note"]
    assert main(["--workdir", str(workdir), "apply-decisions", str(path), "--actor", "reviewer:a", "--role", "reviewer",
                 "--commit"]) == 0
    assert json.loads(capsys.readouterr().out)["committed"] is True
    bad = workdir / "review" / "bad.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    assert main(["--workdir", str(workdir), "apply-decisions", str(bad), "--actor", "reviewer:a", "--role", "reviewer"]) == 1
    assert "not a review worksheet" in capsys.readouterr().out
