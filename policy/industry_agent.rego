# Mirror of src/regkg/agents/decide.py for OPA. Rule ids match one to one (R1-R8).
# Input: {"profile": <agent profile>, "request": {...}}
# NOTE: never executed in this repository and not covered by CI. See policy/README.md.
package industry.agent

import rego.v1

policy_id := "industry-agent-profile/v1.0.0"

capability := c if {
	some c in input.profile.capabilities
	c.capability == input.request.capability
}

default listed := false
listed if capability

decision_of := {
	"allow": "allow",
	"allow_with_controls": "allow_with_controls",
	"human_approval": "require_approval",
	"prohibited": "deny",
}

missing_facts contains f.fact if {
	some f in input.profile.intake_facts
	input.request.capability in f.required_before
	not f.fact in {x | some x in input.request.facts_present}
}

blocking_gaps contains g.gate if {
	some g in input.profile.controls.evaluation_gates
	g.blocking
	not g.gate in {x | some x in input.request.controls_active}
}

approval_named if {
	input.request.approver.person
	input.request.approver.role
}

# R1 unlisted, R3 prohibited, R5 gates, R8 unverified tier 4 -> deny
deny_rules contains "R1.unlisted_capability" if not listed
deny_rules contains "R3.prohibited_is_final" if capability.disposition == "prohibited"
deny_rules contains "R5.blocking_gate_inactive" if {
	count(blocking_gaps) > 0
	capability.tier >= 2
}
deny_rules contains "R8.unverified_profile_tier4" if {
	capability.tier >= 4
	not input.profile.provenance.verified_by_person
}

needs_approval if decision_of[capability.disposition] == "require_approval"
needs_approval if count(missing_facts) > 0

default decision := "deny"

decision := "deny" if count(deny_rules) > 0

decision := d if {
	count(deny_rules) == 0
	not needs_approval
	d := decision_of[capability.disposition]
}

decision := "allow_with_controls" if {
	count(deny_rules) == 0
	needs_approval
	approval_named
}

decision := "require_approval" if {
	count(deny_rules) == 0
	needs_approval
	not approval_named
}

result := {
	"decision": decision,
	"policy_id": policy_id,
	"rule_ids": deny_rules,
	"missing_facts": missing_facts,
	"required_approver": capability.approver_role,
}
