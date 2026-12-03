import json

import pytest

from conftest import FIXTURES
from regkg import applicability as ap

SPEC = json.loads((FIXTURES / "applicability" / "synthetic_cases.json").read_text())


@pytest.mark.parametrize("case", SPEC["cases"], ids=[c["name"] for c in SPEC["cases"]])
def test_fixture_cases(case):
    result = ap.assess(SPEC["rule"], case["facts"], case["as_of"])
    assert result["outcome"] == case["expect"], result["explanation"]
    assert result["requires_human_review"] is True
    assert sorted(result["missing_facts"]) == sorted(case.get("expect_missing", result["missing_facts"]))
    assert result["conflicting_facts"] == case.get("expect_conflict", [])


def test_missing_facts_never_yield_not_applicable():
    result = ap.assess(SPEC["rule"], {}, "2026-06-01")
    assert result["outcome"] == "unknown" and "missing facts" in " ".join(result["explanation"])


def test_unknown_effective_date_yields_unknown_even_with_all_facts():
    rule = {**SPEC["rule"], "valid_from": None}
    facts = SPEC["cases"][0]["facts"]
    result = ap.assess(rule, facts, "2026-06-01")
    assert result["outcome"] == "unknown" and result["in_force"] == "unknown"
    rule = {**SPEC["rule"], "valid_to_open": False}        # end of validity not known
    assert ap.assess(rule, facts, "2026-06-01")["outcome"] == "unknown"
    rule = {**SPEC["rule"], "valid_to": "2026-03-31"}
    assert ap.assess(rule, facts, "2026-06-01")["outcome"] == "not_applicable"


def test_unknown_exception_blocks_a_positive_conclusion():
    facts = {k: v for k, v in SPEC["cases"][0]["facts"].items() if k != "annual_finished_widgets"}
    result = ap.assess(SPEC["rule"], facts, "2026-06-01")
    assert result["conditions"] == "true" and result["excepted"] == "unknown" and result["outcome"] == "unknown"


def test_kleene_tables():
    T, F, U = ap.TRUE, ap.FALSE, ap.UNKNOWN
    assert ap.k_and([T, U]) == U and ap.k_and([F, U]) == F and ap.k_and([T, T]) == T
    assert ap.k_or([F, U]) == U and ap.k_or([T, U]) == T and ap.k_or([F, F]) == F
    assert ap.k_not(U) == U and ap.k_not(T) == F


def test_agreeing_sources_are_not_a_conflict_and_type_errors_are_unknown():
    trace = {"missing_facts": [], "conflicting_facts": []}
    node = {"fact": "role", "op": "eq", "value": "manufacturer"}
    assert ap.evaluate(node, {"role": [{"value": "manufacturer"}, {"value": "manufacturer"}]}, trace) == ap.TRUE
    assert trace["conflicting_facts"] == []
    assert ap.evaluate({"fact": "n", "op": "lt", "value": 100}, {"n": [{"value": "many"}]}, trace) == ap.UNKNOWN
    assert ap.evaluate({"not": {"fact": "x", "op": "exists"}}, {}, trace) == ap.UNKNOWN


def test_malformed_rules_are_rejected():
    for bad in ({}, {"all": [], "any": []}, {"fact": "x", "op": "matches", "value": 1}, "role == x"):
        with pytest.raises(ap.RuleError):
            ap.evaluate(bad, {"x": [{"value": 1}]}, {"missing_facts": [], "conflicting_facts": []})
