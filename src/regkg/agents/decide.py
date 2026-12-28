"""Reference decision engine for agent governance profiles: the profile is the policy.

Standard library only. It decides nothing about law; it decides whether a capability is
open, gated or closed under the profile it is given.

    decide(profile, request) -> {"decision", "reasons", "policy_id", "rule_ids",
                                 "required_approver", "conditions", "missing_facts"}

decision is one of: allow, allow_with_controls, require_approval, deny.
policy/industry_agent.rego mirrors these rules for OPA. This module is the tested one;
the Rego file has never been executed in this repository (see policy/README.md).
"""
from __future__ import annotations

POLICY_ID = "industry-agent-profile/v1.0.0"

DISPOSITION_TO_DECISION = {
    "allow": "allow",
    "allow_with_controls": "allow_with_controls",
    "human_approval": "require_approval",
    "prohibited": "deny",
}


def _capability(profile, name):
    for c in profile["capabilities"]:
        if c["capability"] == name:
            return c
    return None


def decide(profile, request):
    """request: {capability, facts_present: [..], approver: {role, person} | None,
                 controls_active: [..], jurisdiction_states: [..]}"""
    reasons, rule_ids = [], []
    cap_name = request.get("capability")
    cap = _capability(profile, cap_name)

    # R1: a capability this profile does not list is not granted.
    if cap is None:
        return {
            "decision": "deny",
            "reasons": [f"Capability {cap_name!r} is not in the profile for {profile['industry_id']}."],
            "policy_id": POLICY_ID,
            "rule_ids": ["R1.unlisted_capability"],
            "required_approver": None,
            "conditions": [],
            "missing_facts": [],
        }

    decision = DISPOSITION_TO_DECISION[cap["disposition"]]
    rule_ids.append(f"R2.disposition.{cap['disposition']}")
    reasons.extend(cap["basis"])

    # R3: prohibited is final. No approval, no override, no flag.
    if cap["disposition"] == "prohibited":
        return {
            "decision": "deny",
            "reasons": reasons + ["Prohibited in this profile; an approval cannot lift it."],
            "policy_id": POLICY_ID,
            "rule_ids": rule_ids + ["R3.prohibited_is_final"],
            "required_approver": None,
            "conditions": cap.get("conditions", []),
            "missing_facts": [],
        }

    # R4: intake facts must be on record before a gated capability runs.
    present = set(request.get("facts_present", []))
    missing = [f["fact"] for f in profile["intake_facts"]
               if cap_name in f["required_before"] and f["fact"] not in present]
    if missing:
        decision = "require_approval" if decision != "deny" else decision
        rule_ids.append("R4.missing_intake_facts")
        reasons.append("Facts not on record: " + ", ".join(missing) + ". Ask rather than assume.")

    # R5: blocking evaluation gates must be active.
    active = set(request.get("controls_active", []))
    blocking = [g["gate"] for g in profile["controls"]["evaluation_gates"] if g.get("blocking")]
    gaps = [g for g in blocking if g not in active]
    if gaps and cap["tier"] >= 2:
        decision = "deny"
        rule_ids.append("R5.blocking_gate_inactive")
        reasons.append("Blocking controls not active: " + ", ".join(gaps) + ".")

    # R6: an approval must name a person, not a flag or a config value.
    if decision == "require_approval":
        appr = request.get("approver") or {}
        if appr.get("person") and appr.get("role"):
            decision = "allow_with_controls"
            rule_ids.append("R6.approval_satisfied")
            reasons.append(f"Approved by {appr['person']} ({appr['role']}).")
        else:
            rule_ids.append("R6.named_person_required")
            reasons.append(f"Needs approval from: {cap.get('approver_role') or 'an accountable person'}.")

    # R7: where the governing rules are state rules, say so on every answer.
    if profile["regulatory_basis"]["state_primary"]:
        rule_ids.append("R7.state_primary_disclaimer")
        reasons.append("Main rules for this industry are state rules and are not in this basis; "
                       "output is incomplete.")

    # R8: an unreviewed profile cannot authorize tier 4 work.
    if cap["tier"] >= 4 and not profile["provenance"]["verified_by_person"]:
        decision = "deny"
        rule_ids.append("R8.unverified_profile_tier4")
        reasons.append("Profile has not been reviewed by a person; tier 4 capabilities stay closed.")

    return {
        "decision": decision,
        "reasons": reasons,
        "policy_id": POLICY_ID,
        "rule_ids": rule_ids,
        "required_approver": cap.get("approver_role") if decision == "require_approval" else None,
        "conditions": cap.get("conditions", []),
        "missing_facts": missing,
    }
