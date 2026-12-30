# ADR 0027: Agent governance profiles are derived from the catalog, not written by hand

Status: accepted, twenty-eighth session (2026-12-28).

## Context

The owner asked for "a schema or template for AI agents to work in those industries but be compliant and follow
regulation", for each of the 50 industries in `config/`. A companion repository holds a per-sector policy pack for the
16 critical infrastructure sectors; this is the same idea at the catalog's own granularity.

The obvious shape, fifty hand-written policy files, is the wrong one here. Fifty files drift from the catalog the
moment a target is added, nobody can see which rule produced a given restriction, and each file is an invitation to
state that a provision applies to a company, which this repository does not do.

The request also uses "compliant", which this repository cannot deliver and must not appear to. Nothing in the catalog
is reviewed: the CFR parts are curated candidates, no assertion is approved, and a profile is a discovery scope rather
than a statement of applicability (ADR 0018). A file that told an engineer their agent is compliant in an industry
would contradict every rule in `CLAUDE.md` about unreviewed material.

## Decision

1. **Derived, never hand-written.** `src/regkg/agents/profiles.py` reads the catalog through `industries.load`, which
   validates it and refuses it whole on any problem, and derives one profile per industry. The derivation rules live
   in that one module, so a reviewer argues with a rule rather than with fifty files. `data/agents/*.json` is
   generated output: hand-editing it is drift, and CI diffs it.
2. **Deterministic output.** A profile carries the catalog's own `issued` date and a `generator_version`, never a
   generation timestamp, so regeneration is byte-identical and the diff in CI means something. A rule change bumps
   `generator_version`, in the way a parser change bumps `PARSER_VERSION`.
3. **A design scope, not applicability.** A profile says how conservative an agent for that industry should be, given
   the authorities and candidate parts the catalog names. It asserts nothing about any company, creates no assertion,
   and never reaches the applicability engine. Every file carries the note and its own `known_limits`, and a test
   fails if the word "compliant" or "certified" appears in any of them. The name is "governance profile", not
   "compliance profile", for that reason.
4. **Eleven risk flags, read off the catalog entry.** PHI, sensitive PII, AML and sanctions, export control, CUI,
   safety-critical, consequential decisions, financial transactions, clinical judgment, licensed profession, minors'
   data. Eight are derived from the industry's own authorities and CFR parts; four name the industries whose subject
   matter carries the condition, as sets in the module. A true flag sets a gate; it is not a claim that a rule applies.
5. **Capabilities, not permissions.** Each profile lists 12 to 14 agent capabilities with `allow`,
   `allow_with_controls`, `human_approval` or `prohibited`, a tier of 1 to 4, and the basis for that disposition.
   Agent control of a physical or safety system is prohibited in all fifty, and only the eight industries flagged for
   financial transactions can move value at all.
6. **Eight decision rules, in one tested module.** `src/regkg/agents/decide.py` turns a profile plus a request into
   allow, allow_with_controls, require_approval or deny, with the rule IDs that produced it. Three rules carry the
   weight: a prohibition cannot be lifted by an approval (R3), an approval must name a person and a role rather than a
   flag or a config value (R6), and an unreviewed profile cannot authorize a tier 4 capability (R8). Since
   `verified_by_person` is false in all fifty, tier 4 is closed everywhere until a person reviews a profile.
7. **No invented retention periods.** `record_retention_years` is null in all fifty. The basis names the candidate
   recordkeeping parts instead and says a number goes in only after a person reads the governing provision. A
   plausible-looking number here would be exactly the kind of unreviewed claim this repository refuses elsewhere.
8. **The Rego mirror is a draft.** `policy/industry_agent.rego` mirrors `decide.py` for the OPA deployment that will
   consume these profiles. It has never been executed here: no OPA binary was available, CI has none, and no test
   covers it. `policy/README.md` says so, and the file's own header says so.

## Consequences

- `python -m regkg agent-profiles` validates the catalog and reports the derivation; `--write` regenerates
  `data/agents/`. Files only: no network, no store, no catalog edit.
- A new industry, a new target or a changed authority changes the profiles on the next regeneration, and CI fails
  until they are regenerated. That is the point: the profiles cannot quietly describe an older catalog.
- The flags encode a judgement about which industries carry which conditions. Those judgements are reviewable in one
  place, and a reviewer who disagrees changes a set in `profiles.py`, not fifty files.
- Nothing here is reviewed by counsel, and a profile does not make an agent lawful. It records what to close, what to
  gate and what to log, so that the questions a person must answer are visible rather than implied.
