"""Three-valued applicability reasoning over sourced entity facts.

Outcomes are 'applicable', 'not_applicable' or 'unknown'. A missing fact always
yields 'unknown', never 'not_applicable'. Conflicting evidence for a fact also
yields 'unknown' and is flagged. Every assessment is advisory and is marked as
requiring human review: this module never produces a legal determination.

A rule is plain data (normally built from *approved* HAS_CONDITION /
HAS_EXCEPTION assertions)::

    {"id": ..., "provision": ..., "valid_from": "2026-01-01" | None, "valid_to": None, "valid_to_open": True,
     "conditions": {"all": [{"fact": "role", "op": "eq", "value": "manufacturer"}, ...]},
     "exceptions": [{"id": ..., "when": {"fact": "annual_units", "op": "lt", "value": 100}}]}

Facts are ``{name: [{"value": ..., "source": ...}, ...]}``; several entries for
one name are allowed and are how conflicting evidence is represented.
"""
from __future__ import annotations

TRUE, FALSE, UNKNOWN = "true", "false", "unknown"
APPLICABLE, NOT_APPLICABLE = "applicable", "not_applicable"

_OPS = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "in": lambda a, b: a in b,
    "lt": lambda a, b: a < b,
    "lte": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "gte": lambda a, b: a >= b,
}


class RuleError(ValueError):
    pass


def k_and(values) -> str:
    values = list(values)
    if FALSE in values:
        return FALSE
    return UNKNOWN if UNKNOWN in values else TRUE


def k_or(values) -> str:
    values = list(values)
    if TRUE in values:
        return TRUE
    return UNKNOWN if UNKNOWN in values else FALSE


def k_not(value: str) -> str:
    return {TRUE: FALSE, FALSE: TRUE}.get(value, UNKNOWN)


def evaluate(node: dict, facts: dict, trace: dict) -> str:
    """Kleene evaluation of a condition tree. ``trace`` collects missing and conflicting facts."""
    if not isinstance(node, dict) or len([k for k in ("all", "any", "not", "fact") if k in node]) != 1:
        raise RuleError(f"malformed condition: {node!r}")
    if "all" in node:
        return k_and([evaluate(child, facts, trace) for child in node["all"]]) if node["all"] else TRUE
    if "any" in node:
        return k_or([evaluate(child, facts, trace) for child in node["any"]]) if node["any"] else FALSE
    if "not" in node:
        return k_not(evaluate(node["not"], facts, trace))
    name, op = node["fact"], node.get("op", "eq")
    if op not in _OPS and op != "exists":
        raise RuleError(f"unknown operator {op!r}")
    entries = facts.get(name) or []
    if not entries:
        if name not in trace["missing_facts"]:
            trace["missing_facts"].append(name)
        return UNKNOWN
    if op == "exists":
        return TRUE
    outcomes = set()
    for entry in entries:
        try:
            outcomes.add(TRUE if _OPS[op](entry["value"], node["value"]) else FALSE)
        except TypeError:
            outcomes.add(UNKNOWN)
    if len(outcomes) > 1:
        if name not in trace["conflicting_facts"]:
            trace["conflicting_facts"].append(name)
        return UNKNOWN
    return outcomes.pop()


def assess(rule: dict, facts: dict, as_of: str) -> dict:
    """Assess one rule for one entity's facts on ``as_of`` (ISO date)."""
    trace = {"missing_facts": [], "conflicting_facts": []}
    explanation = []

    valid_from, valid_to = rule.get("valid_from"), rule.get("valid_to")
    if valid_from is None:
        in_force = UNKNOWN
        explanation.append("the rule's effective date is unknown")
    elif as_of < valid_from:
        in_force = FALSE
        explanation.append(f"not in effect on {as_of} (effective {valid_from})")
    elif valid_to is not None and as_of > valid_to:
        in_force = FALSE
        explanation.append(f"no longer in effect on {as_of} (ended {valid_to})")
    elif valid_to is None and not rule.get("valid_to_open"):
        in_force = UNKNOWN
        explanation.append("it is unknown whether the rule was still in effect on that date")
    else:
        in_force = TRUE

    conditions = evaluate(rule["conditions"], facts, trace)
    explanation.append(f"scope conditions evaluate to {conditions}")
    exception_values = []
    for exc in rule.get("exceptions", []):
        value = evaluate(exc["when"], facts, trace)
        exception_values.append(value)
        if value != FALSE:
            explanation.append(f"exception {exc.get('id', '?')} evaluates to {value}")
    excepted = k_or(exception_values) if exception_values else FALSE

    overall = k_and([in_force, conditions, k_not(excepted)])
    outcome = {TRUE: APPLICABLE, FALSE: NOT_APPLICABLE, UNKNOWN: UNKNOWN}[overall]
    if outcome == UNKNOWN:
        if trace["missing_facts"]:
            explanation.append("missing facts: " + ", ".join(trace["missing_facts"]))
        if trace["conflicting_facts"]:
            explanation.append("conflicting evidence for: " + ", ".join(trace["conflicting_facts"]))
    return {
        "rule_id": rule.get("id"), "provision": rule.get("provision"), "as_of": as_of, "outcome": outcome,
        "in_force": in_force, "conditions": conditions, "excepted": excepted,
        "missing_facts": trace["missing_facts"], "conflicting_facts": trace["conflicting_facts"],
        "explanation": explanation,
        "requires_human_review": True,
        "disclaimer": "Advisory research output. Not a legal determination.",
    }
