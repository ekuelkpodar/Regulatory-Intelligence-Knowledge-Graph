# Agent governance profiles (generated)

One file per industry in `config/industries/`, written by
`PYTHONPATH=src python -m regkg agent-profiles --write`. The derivation rules live in
`src/regkg/agents/profiles.py`; the schema is
`src/regkg/schemas/agent_governance_profile.schema.json`.

Do not hand-edit these files. Regenerate them: the output is deterministic (it carries the
catalog's issue date, not a generation timestamp) and CI diffs it, so an edit here shows up
as drift. To change what a profile says, change a rule in `profiles.py`, or change the
industry's entry in `config/industries/`, and regenerate.

A profile is a **design scope for agents**: which capabilities to open, gate or close when
building an agent for that industry, given the authorities and candidate CFR parts the
catalog names. It is not applicability, not a compliance determination and not legal
advice. `verified_by_person` is false in all of them; `decide.py` keeps tier 4 closed while
it is.
