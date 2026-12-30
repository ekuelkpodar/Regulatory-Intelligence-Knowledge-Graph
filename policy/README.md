# Policy mirror for OPA

`industry_agent.rego` mirrors the decision rules in `src/regkg/agents/decide.py` for an
Open Policy Agent deployment. Rule IDs match one to one (R1 to R8).

**It has never been executed in this repository.** No OPA binary was available when it was
written, there is no `opa` in CI, and no test covers it. `decide.py` is the tested
implementation: 3.9-compatible, standard library only, covered by
`tests/unit/test_agent_profiles.py`. Before relying on the Rego file, run `opa test` against
it yourself and compare its decisions with `decide.py` on the same inputs.

The file is kept here because the agent platform that consumes these profiles runs OPA, not
Python. Treat it as a draft to verify, not as a working integration.
