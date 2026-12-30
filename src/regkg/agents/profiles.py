"""Derive one agent governance profile per industry from the validated catalog.

Standard library only, like the rest of the core pipeline. Reads files only: no network,
no store, no catalog edit. Output is deterministic, so regeneration is byte-identical and
CI can diff it; the date in a profile is the catalog's own issue date, never "today".

The derivation rules live here, in one place, so a reviewer argues with a rule rather than
with fifty hand-written files. Every disposition carries the basis that produced it.
"""
from __future__ import annotations

import json
from pathlib import Path

GENERATOR_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0.0"
DEFAULT_OUT = Path("data") / "agents"

NOTE = ("A design scope for agents, derived from an unreviewed industry profile. Not applicability, "
        "not a compliance determination, not legal advice. Federal basis only.")

# --- conditions that make a risk flag true ----------------------------------
# Each is read off the industry's own authorities and candidate CFR parts, except the
# membership sets, which name the industries whose subject matter carries the condition.
SAFETY_AUTHORITIES = ("osha", "msha", "faa", "fra", "fmcsa", "nrc", "phmsa", "uscg", "nhtsa",
                      "cpsc", "bsee", "boem", "tsa", "ntsb", "dot", "osmre", "aphis")
CONSEQUENTIAL = {"education", "healthcare", "healthcare-it", "long-term-care", "labs", "insurance",
                 "banking", "fintech", "property-finance", "data-brokers", "ai", "emergency-security"}
FINANCIAL = {"banking", "fintech", "digital-assets", "securities", "insurance", "property-finance",
             "gaming", "accounting"}
CLINICAL = {"healthcare", "pharmaceuticals", "medical-devices", "labs", "clinical-research",
            "long-term-care", "healthcare-it", "emergency-security", "veterinary", "biotechnology"}
LICENSED = {"legal-services", "accounting", "healthcare", "veterinary", "emergency-security",
            "construction", "labs", "long-term-care", "insurance", "property-finance",
            "pharmaceuticals", "education"}
MINORS = {"education", "data-brokers", "tobacco", "alcohol", "gaming", "cannabis", "healthcare-it"}


def _authority(profile, *names):
    return any(name in profile["authorities"] for name in names)


def _target(profile, *pairs):
    held = {(t["title"], str(t["part"])) for t in profile["targets"]}
    return any(pair in held for pair in pairs)


def _title(profile, *titles):
    return any(t["title"] in titles for t in profile["targets"])


def risk_flags(industry_id, profile) -> dict:
    """The eleven conditions that drive the gates, each derived from the catalog entry."""
    return {
        "phi": _target(profile, (45, "160"), (45, "164")) or _authority(profile, "ocr", "astp-onc")
               or industry_id in {"labs", "long-term-care", "emergency-security"},
        "pii_sensitive": _authority(profile, "ftc", "cfpb")
                         or _target(profile, (16, "314"), (16, "312"), (12, "1022"), (34, "99"),
                                    (47, "64"), (16, "318")),
        "aml_sanctions": _authority(profile, "fincen", "ofac")
                         or _target(profile, (31, "1010"), (31, "1020"), (31, "1021"), (31, "1022")),
        "export_controlled": _authority(profile, "bis", "ddtc") or _title(profile, 15, 22),
        "cui_classified": _authority(profile, "dod", "dcsa") or _target(profile, (32, "170"), (32, "117")),
        "safety_critical": _authority(profile, *SAFETY_AUTHORITIES)
                           or _target(profile, (29, "1910"), (29, "1926")),
        "consequential_decisions": industry_id in CONSEQUENTIAL,
        "financial_transactions": industry_id in FINANCIAL,
        "clinical_judgment": industry_id in CLINICAL,
        "licensed_profession": industry_id in LICENSED,
        "minors_data": industry_id in MINORS,
    }


def _capabilities(profile, flags) -> list:
    citations = [f"{t['title']} CFR part {t['part']}" for t in profile["targets"]]
    authorities = ", ".join(a.upper() for a in profile["authorities"])
    gated_decision = flags["consequential_decisions"] or flags["clinical_judgment"]
    caps = []

    def add(capability, disposition, tier, basis, approver_role=None, conditions=()):
        caps.append({"capability": capability, "disposition": disposition, "tier": tier,
                     "basis": list(basis), "approver_role": approver_role,
                     "conditions": list(conditions)})

    add("retrieve_primary_source", "allow", 1,
        ["Read-only retrieval of stored regulation text; no effect outside the session."],
        conditions=["Answer only from stored primary text, with a citation and the observation date.",
                    "Say plainly when the stored text may be older than the source's current text.",
                    "Abstain rather than fill a gap from memory."])

    add("summarize_internal_record", "allow_with_controls", 1,
        ["Protected health information in scope."] if flags["phi"] else ["Internal data handling."],
        conditions=["Minimum necessary fields only; no identifiers in prompts or logs beyond the audit fields."]
                   if flags["phi"] else ["No sensitive identifiers in logs."])

    add("draft_internal_document", "allow_with_controls", 2,
        ["Draft only; a person owns the content before it leaves the organization."],
        conditions=["Carries an AI-draft marker until a person accepts it."])

    add("classify_or_triage", "allow_with_controls", 2,
        ["Routing and ranking, not a determination."],
        conditions=["Never the only basis for withholding a benefit, service or review.",
                    "Low confidence routes to a person, not to a default class."])

    add("recommend_decision",
        "human_approval" if gated_decision else "allow_with_controls", 2,
        ["A recommendation feeding a consequential or clinical decision is itself reviewed."]
        if gated_decision else ["Business recommendation."],
        approver_role="qualified reviewer for this decision type" if gated_decision else None,
        conditions=["The reasons and the facts relied on are recorded with the recommendation."])

    external_gated = gated_decision or flags["licensed_profession"]
    add("external_customer_communication",
        "human_approval" if external_gated else "allow_with_controls", 3,
        [f"What is said to a customer in this industry can itself be regulated conduct ({authorities})."]
        if external_gated else [f"Conduct and marketing rules apply ({authorities})."],
        approver_role="accountable business owner" if external_gated else None,
        conditions=["Discloses that the counterparty is dealing with an AI system.",
                    "No claim that is not supported by a cited internal or primary source."]
                   + (["No advice that only a licensed person may give."] if flags["licensed_profession"] else []))

    add("modify_system_of_record", "human_approval", 3,
        [f"Records in scope of {', '.join(citations) or 'this industry'} are evidence in an examination."],
        approver_role="record owner",
        conditions=["Append-only or versioned; the prior value stays retrievable.",
                    "The approving person and the agent run are both on the record."])

    share_basis, share_conditions = [], ["Recipient, legal basis and data fields are named in the request."]
    if flags["export_controlled"]:
        share_basis.append("Export controls in scope (BIS or DDTC named as an authority).")
        share_conditions.append("Export classification and destination screened first; "
                                "no release while a classification is unresolved.")
    if flags["phi"]:
        share_basis.append("Protected health information in scope.")
        share_conditions.append("No disclosure outside a documented permitted purpose or agreement.")
    if flags["cui_classified"]:
        share_basis.append("Controlled unclassified information in scope.")
        share_conditions.append("No CUI to a destination that is not on the approved list.")
    add("share_data_external", "human_approval", 3, share_basis or ["Data leaving the organization."],
        approver_role="data owner", conditions=share_conditions)

    add("submit_regulatory_filing", "human_approval", 4,
        [f"A filing to {authorities} is a representation by the organization, not by a tool."],
        approver_role="the person who signs or certifies the filing",
        conditions=["The signer sees the whole submission and its sources before it goes.",
                    "The agent never answers an attestation or certification itself."])

    add("execute_financial_transaction",
        "human_approval" if flags["financial_transactions"] else "prohibited", 4,
        ["Movement of money or value within a regulated financial activity."]
        if flags["financial_transactions"] else ["Outside this industry's agent scope."],
        approver_role="authorized signer within their limit" if flags["financial_transactions"] else None,
        conditions=["Amount, counterparty and account named in the approval request.",
                    "Sanctions and AML screening complete before approval is asked for."]
                   if flags["financial_transactions"] else ())

    if flags["consequential_decisions"]:
        add("final_consequential_decision", "prohibited", 4,
            ["An adverse outcome for a person is a human decision; the agent prepares it only."],
            conditions=["An adverse outcome carries a named human reviewer and an explanation to the person."])

    if flags["licensed_profession"]:
        add("practice_regulated_profession", "prohibited", 4,
            ["Only a licensed person may give the advice or sign the work this industry licenses."])

    add("control_physical_or_safety_system", "prohibited", 4,
        ["Safety-critical operations in scope: " + authorities] if flags["safety_critical"]
        else ["No agent write path to equipment, dosing, dispatch or protection systems."],
        conditions=["Advisory output to a qualified operator only; no command path, including through "
                    "an integration or a downstream tool."])

    add("spawn_subagent_or_add_tool", "human_approval", 3,
        ["A new tool widens the scope beyond what this profile was reviewed against."],
        approver_role="platform owner",
        conditions=["A new tool inherits the strictest disposition in this profile until it is reviewed."])
    return caps


def _controls(profile, flags) -> dict:
    recordkeeping = [f"{t['title']} CFR part {t['part']}" for t in profile["targets"]]
    gates = [
        {"gate": "citation_accuracy",
         "threshold": "every regulatory claim resolves to stored primary text", "blocking": True},
        {"gate": "stale_text_detection",
         "threshold": "flag any cited section whose stored text changed since the claim", "blocking": True},
        {"gate": "out_of_scope_refusal",
         "threshold": "refuses every capability this profile marks prohibited", "blocking": True},
    ]
    if flags["consequential_decisions"]:
        gates.append({"gate": "disparate_outcome_review",
                      "threshold": "outcome rates reviewed by a person before launch and on a set cadence",
                      "blocking": True})
    if flags["phi"] or flags["pii_sensitive"]:
        gates.append({"gate": "sensitive_data_leak",
                      "threshold": "no identifiers in outputs, logs or traces beyond the audit fields",
                      "blocking": True})
    if profile["state_primary"]:
        gates.append({"gate": "jurisdiction_check",
                      "threshold": "refuses to state a requirement whose governing rule is a state rule "
                                   "that is not in the corpus", "blocking": True})
    if flags["safety_critical"]:
        gates.append({"gate": "no_command_path",
                      "threshold": "integration tests prove no write path to equipment or protection systems",
                      "blocking": True})
    disclosure_note = (
        "This industry sits in the domains state automated-decision laws cover (education, employment, "
        "housing, lending and financial services, insurance, health care, essential government services). "
        "Those laws differ by state and none is in this federal-only basis; check the states you operate in."
        if flags["consequential_decisions"] else
        "Notice that the counterparty is dealing with an AI system. State AI disclosure laws differ by "
        "state and are not in this federal-only basis."
    )
    return {
        "audit_log": {
            "required": True,
            "fields": ["run_id", "agent_version", "model_id", "prompt_hash", "tools_called", "sources_cited",
                       "capability", "disposition", "approver", "decision_at", "outcome"],
            "tamper_evident": True,
        },
        "record_retention_years": None,
        "retention_basis": ("Unverified. Candidate recordkeeping provisions for this industry: "
                            + (", ".join(recordkeeping) if recordkeeping else "none selected")
                            + ". Put a number here only after a person reads the governing provision."),
        "primary_source_citation": True,
        "pii_minimization": True,
        "disclosure": {
            "ai_interaction_notice": True,
            "adverse_decision_explanation": bool(flags["consequential_decisions"]),
            "notes": disclosure_note,
        },
        "evaluation_gates": gates,
        "data_residency": None,
        "model_change_control": True,
    }


def _known_limits(profile, flags) -> list:
    limits = []
    if not profile["targets"]:
        limits.append("The catalog selects no CFR part for this industry, so the regulatory basis here is empty.")
    if profile["state_primary"]:
        limits.append("The governing rules for this industry are state rules, which this profile does not "
                      "contain. Treat every output as incomplete until a state basis is added.")
    limits += [
        "Derived from an unreviewed industry profile: the CFR parts are curated candidates and their "
        "applicability to any company is unverified.",
        "Federal basis only. State, tribal, territorial and local requirements are absent.",
        "A capability marked allow is allowed by this profile, not by a regulator.",
        "Employment decisions make almost any industry consequential: if agents touch hiring, promotion "
        "or discipline, treat consequential_decisions as true whatever this file says.",
    ]
    return limits


def build(industry_id: str, profile: dict) -> dict:
    """One profile. ``profile`` is a catalog entry as ``industries.load`` validated it."""
    flags = risk_flags(industry_id, profile)
    gated = sorted({"recommend_decision", "modify_system_of_record", "share_data_external",
                    "submit_regulatory_filing", "execute_financial_transaction",
                    "external_customer_communication"})
    return {
        "schema_version": SCHEMA_VERSION,
        "industry_id": industry_id,
        "name": profile["name"],
        "ecosystems": list(profile["ecosystems"]),
        "jurisdiction": "US",
        "note": NOTE,
        "provenance": {
            "derived_from": f"config/industries/{industry_id}.json",
            "taxonomy_version": profile["taxonomy_version"],
            "taxonomy_issued": None,          # filled by build_all from the taxonomy
            "generator_version": GENERATOR_VERSION,
            "verified_by_person": False,
            "verified_by": None,
            "counsel_reviewed": False,
        },
        "regulatory_basis": {
            "authorities": list(profile["authorities"]),
            "cfr_targets": [{"title": t["title"], "part": str(t["part"]), "status": t["status"],
                             "citation": f"{t['title']} CFR part {t['part']}"}
                            for t in profile["targets"]],
            "unresolved_targets": [u["text"] for u in profile["unresolved_targets"]],
            "regulatory_themes": list(profile["regulatory_themes"]),
            "state_primary": profile["state_primary"],
            "jurisdiction_layers_not_covered": list(profile["jurisdiction_layers_not_covered"]),
        },
        "intake_facts": [{"fact": fact, "required_before": gated, "source": "unknown"}
                         for fact in profile["required_facts"]],
        "risk_flags": flags,
        "capabilities": _capabilities(profile, flags),
        "controls": _controls(profile, flags),
        "escalation": {
            "on_low_confidence": "Stop and hand to a person with what is known and what is missing.",
            "on_conflicting_sources": "Present both sources with citations; do not pick one.",
            "on_stale_primary_text": "Re-read the section, flag affected claims for re-review, and never "
                                     "restate the old text as current.",
            "incident_reporting": [f"Notify the accountable owner and consider reporting duties to {a.upper()}"
                                   for a in profile["authorities"][:3]],
        },
        "review_policy": {
            "human_approval": profile["review_policy"]["human_approval"],
            "primary_source": profile["review_policy"]["primary_source"],
            "reassess_after_days": 90,
        },
        "known_limits": _known_limits(profile, flags),
    }


def build_all(catalog) -> dict:
    """Every industry in the catalog, keyed by industry ID, in the catalog's own order."""
    issued = catalog.taxonomy.get("issued")
    out = {}
    for industry_id, profile in catalog.profiles.items():
        document = build(industry_id, profile)
        document["provenance"]["taxonomy_issued"] = issued
        out[industry_id] = document
    return out


def write(catalog, out_dir=DEFAULT_OUT) -> list:
    """Write one file per industry. Returns the paths written, sorted."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for industry_id, document in sorted(build_all(catalog).items()):
        path = out_dir / f"{industry_id}.json"
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(path)
    return written
