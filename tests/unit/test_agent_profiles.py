"""Agent governance profiles: the derivation, the committed files and the decision engine.

The catalog under ``config/`` is read as committed. Nothing here uses the network, a store
or a credential, and nothing asserts that a provision applies to anybody: a profile is a
design scope for agents, like an industry profile is a discovery scope.
"""
import json

import jsonschema
import pytest

from regkg import industries
from regkg.__main__ import main
from regkg.agents import GENERATOR_VERSION, build_all, decide, profiles as profiles_module

from conftest import ROOT

CONFIG, REFERENCE = ROOT / "config", ROOT / "data" / "reference"
COMMITTED = ROOT / "data" / "agents"
SCHEMA = ROOT / "src" / "regkg" / "schemas" / "agent_governance_profile.schema.json"

STATE_PRIMARY = {"insurance", "cannabis", "gaming", "legal-services", "long-term-care", "emergency-security"}


@pytest.fixture(scope="module")
def catalog():
    return industries.load(CONFIG, REFERENCE)


@pytest.fixture(scope="module")
def built(catalog):
    return build_all(catalog)


@pytest.fixture(scope="module")
def schema():
    return json.loads(SCHEMA.read_text())


def _request(document, capability, **overrides):
    request = {"capability": capability,
               "facts_present": [f["fact"] for f in document["intake_facts"]],
               "controls_active": [g["gate"] for g in document["controls"]["evaluation_gates"]],
               "approver": None}
    request.update(overrides)
    return request


def test_one_profile_per_industry_and_all_satisfy_the_schema(catalog, built, schema):
    assert set(built) == set(catalog.profiles)
    assert len(built) == 50
    validator = jsonschema.Draft202012Validator(schema)
    for industry_id, document in built.items():
        errors = sorted(validator.iter_errors(document), key=str)
        assert not errors, f"{industry_id}: {[e.message for e in errors]}"


def test_a_field_the_schema_does_not_allow_is_refused(built, schema):
    broken = json.loads(json.dumps(built["healthcare"]))
    broken["applies_to_all_companies"] = True
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, schema)


def test_the_committed_files_are_what_the_generator_writes(built):
    files = sorted(COMMITTED.glob("*.json"))
    assert len(files) == 50
    for path in files:
        expected = json.dumps(built[path.stem], indent=2, sort_keys=True) + "\n"
        assert path.read_text(encoding="utf-8") == expected, f"{path.name} is stale: regenerate it"


def test_regeneration_is_byte_identical(catalog, tmp_path):
    first = {p.name: p.read_bytes() for p in profiles_module.write(catalog, tmp_path / "a")}
    second = {p.name: p.read_bytes() for p in profiles_module.write(catalog, tmp_path / "b")}
    assert first == second
    assert all(json.loads(b)["provenance"]["taxonomy_issued"] == catalog.taxonomy["issued"]
               for b in first.values())


def test_the_regulatory_basis_is_copied_from_the_catalog_and_nothing_is_invented(catalog, built):
    for industry_id, document in built.items():
        source = catalog.profiles[industry_id]
        basis = document["regulatory_basis"]
        assert [(t["title"], str(t["part"])) for t in source["targets"]] == \
               [(t["title"], t["part"]) for t in basis["cfr_targets"]]
        assert basis["authorities"] == source["authorities"]
        assert [f["fact"] for f in document["intake_facts"]] == source["required_facts"]
        assert all(t["status"] in {"candidate", "verified"} for t in basis["cfr_targets"])
        assert document["provenance"]["verified_by_person"] is False
        assert document["provenance"]["counsel_reviewed"] is False


def test_no_profile_claims_applicability_or_compliance(built):
    for industry_id, document in built.items():
        text = json.dumps(document).casefold()
        for word in ("compliant", "covered by", "applies to this company", "certified"):
            assert word not in text, f"{industry_id} says {word!r}"
        assert "not applicability" in document["note"].casefold()
        assert any("unverified" in limit or "unreviewed" in limit for limit in document["known_limits"])


def test_read_only_retrieval_is_open_everywhere(built):
    for industry_id, document in built.items():
        out = decide(document, _request(document, "retrieve_primary_source"))
        assert out["decision"] == "allow", industry_id


def test_a_capability_the_profile_does_not_list_is_denied(built):
    out = decide(built["healthcare"], _request(built["healthcare"], "dispense_medication"))
    assert out["decision"] == "deny"
    assert out["rule_ids"] == ["R1.unlisted_capability"]


def test_physical_and_safety_control_is_closed_in_every_industry(built):
    for industry_id, document in built.items():
        out = decide(document, _request(document, "control_physical_or_safety_system",
                                       approver={"person": "A. Owner", "role": "VP engineering"}))
        assert out["decision"] == "deny", industry_id
        assert "R3.prohibited_is_final" in out["rule_ids"], industry_id


def test_an_unreviewed_profile_cannot_authorize_a_filing(built):
    document = built["medical-devices"]
    assert decide(document, _request(document, "submit_regulatory_filing"))["decision"] == "deny"
    reviewed = json.loads(json.dumps(document))
    reviewed["provenance"]["verified_by_person"] = True
    assert decide(reviewed, _request(reviewed, "submit_regulatory_filing"))["decision"] == "require_approval"
    approved = decide(reviewed, _request(reviewed, "submit_regulatory_filing",
                                         approver={"person": "R. Signer", "role": "regulatory affairs"}))
    assert approved["decision"] == "allow_with_controls"
    assert "R6.approval_satisfied" in approved["rule_ids"]


def test_a_flag_is_not_an_approval(built):
    reviewed = json.loads(json.dumps(built["banking"]))
    reviewed["provenance"]["verified_by_person"] = True
    out = decide(reviewed, _request(reviewed, "execute_financial_transaction",
                                    approver={"role": "auto_approve", "person": ""}))
    assert out["decision"] == "require_approval"
    assert "R6.named_person_required" in out["rule_ids"]


def test_missing_intake_facts_gate_the_action(built):
    document = built["healthcare"]
    out = decide(document, _request(document, "modify_system_of_record", facts_present=[]))
    assert out["decision"] == "require_approval"
    assert out["missing_facts"] and "R4.missing_intake_facts" in out["rule_ids"]


def test_an_inactive_blocking_control_closes_the_capability(built):
    document = built["healthcare"]
    out = decide(document, _request(document, "draft_internal_document", controls_active=[]))
    assert out["decision"] == "deny"
    assert "R5.blocking_gate_inactive" in out["rule_ids"]


def test_consequential_industries_cannot_decide_alone(built):
    flagged = {i for i, d in built.items() if d["risk_flags"]["consequential_decisions"]}
    assert flagged == profiles_module.CONSEQUENTIAL
    for industry_id in flagged:
        document = built[industry_id]
        out = decide(document, _request(document, "final_consequential_decision",
                                       approver={"person": "X", "role": "manager"}))
        assert out["decision"] == "deny", industry_id
        assert document["controls"]["disclosure"]["adverse_decision_explanation"] is True, industry_id


def test_state_primary_industries_always_say_the_basis_is_incomplete(catalog, built):
    assert {i for i, p in catalog.profiles.items() if p["state_primary"]} == STATE_PRIMARY
    for industry_id in STATE_PRIMARY:
        document = built[industry_id]
        out = decide(document, _request(document, "retrieve_primary_source"))
        assert "R7.state_primary_disclaimer" in out["rule_ids"], industry_id
        assert any(gate["gate"] == "jurisdiction_check"
                   for gate in document["controls"]["evaluation_gates"]), industry_id


def test_export_controlled_industries_screen_before_any_release(built):
    flagged = {i for i, d in built.items() if d["risk_flags"]["export_controlled"]}
    assert {"defense", "semiconductors", "space", "firearms"} <= flagged
    for industry_id in flagged:
        share = next(c for c in built[industry_id]["capabilities"] if c["capability"] == "share_data_external")
        assert share["disposition"] == "human_approval", industry_id
        assert any("classification" in condition for condition in share["conditions"]), industry_id


def test_only_financial_industries_can_move_value(built):
    for industry_id, document in built.items():
        capability = next(c for c in document["capabilities"]
                          if c["capability"] == "execute_financial_transaction")
        expected = "human_approval" if industry_id in profiles_module.FINANCIAL else "prohibited"
        assert capability["disposition"] == expected, industry_id
    out = decide(built["mining"], _request(built["mining"], "execute_financial_transaction",
                                          approver={"person": "X", "role": "CFO"}))
    assert out["decision"] == "deny"


def test_every_profile_requires_citations_an_audit_log_and_no_invented_retention(built):
    for industry_id, document in built.items():
        controls = document["controls"]
        assert controls["primary_source_citation"] is True, industry_id
        assert controls["audit_log"]["required"] is True, industry_id
        assert controls["record_retention_years"] is None, industry_id
        assert "Unverified" in controls["retention_basis"], industry_id


def test_the_command_reads_files_and_writes_only_when_asked(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert main(["agent-profiles"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["counts"] == {"profiles": 50, "capabilities": 624, "prohibited": 116, "written": 0}
    assert report["generator_version"] == GENERATOR_VERSION
    assert main(["agent-profiles", "--write", str(tmp_path / "out")]) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["counts"]["written"] == 50
    assert len(list((tmp_path / "out").glob("*.json"))) == 50
