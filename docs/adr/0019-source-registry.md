# ADR 0019 — A source registry that separates leads from adapters

Status: accepted for the eighteenth session (2026-12-04).

## Context

The expansion brief lists some thirty public sources. Four have code behind them in this repository (eCFR, the Federal Register API, GovInfo's Federal Register HTML, the Census NAICS list). The rest are names. A profile must be able to name a source without the system implying it can read it, and nobody has read any source's terms of use or rate limits on the project's behalf.

## Decision

`config/sources.json` holds one record per source: an ID, publisher, jurisdiction, content kinds, the planned use, an adapter (`implemented` with a module path, or `not_implemented`), access, rights and rate policy, and an owner.

- **A profile names sources by ID only.** A profile that contains an address is refused. Where to fetch is the registry's business; how to fetch is the adapter's.
- **An entry without an adapter is a lead.** The planner lists targets on such a source as unplannable. Today every part-level target uses the eCFR adapter, so that list is empty. A test checks that every `implemented` module can be imported.
- **Unknown stays unknown.** Rate policy is `unverified` for all 32 sources. Rights are `unverified` or `assumed_public_unconfirmed`; none is `confirmed_public`. These are honest defaults, to be changed by a person who read the terms, one source at a time.
- **No credential is stored.** `credential_ref` may hold the name of an environment variable and nothing else; any other key that looks like a credential is refused. All 32 are null today.
- **`entry_point` is a landing page for a human**, https only. No code reads it to fetch.

## Not decided

Health records per source (last success, lag, schema drift), quarantine and per-source budgets are in the brief and not built. They belong with the job runner (ADR 0020), not with a static file.

## Consequences

The registry can be reviewed line by line by someone who knows the sources. It makes no integration work: adding RegData or Regulations.gov still means writing and testing an adapter against fixtures first.
