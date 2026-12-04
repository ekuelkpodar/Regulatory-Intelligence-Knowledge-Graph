# ADR 0020 — Dry-run plans, job identities and a coverage model with a denominator

Status: accepted for the eighteenth session (2026-12-04).

## Context

Fifty profiles name 195 part-level targets; 27 of those references repeat a part another industry also names. 45 CFR 164 is named by five. Ingesting per industry would fetch and store the same law several times, and reporting per industry without a stated denominator would make "covered" mean whatever looked good.

The brief also says not to start national-scale ingestion before limits, resumability, integrity, storage and review capacity are known. None of them is known today.

## Decision

**A plan is a report.** `industry-plan --dry-run` reads the catalog and the committed corpus files and prints jobs. It opens no socket, no store and no working directory; a test replaces the socket constructor to prove it. Without `--dry-run` the command refuses, because executing a plan is not built. The existing `add-part --live` stays the only way to ingest, one part at a time.

**A job is a law source, not an industry.** Its key is a hash of the source ID, the canonical target ID, the scope and the adapter version (`job_` + 20 hex digits). Two industries that name the same part get the same key, so the part is planned, fetched and stored once; `requested_by` lists who asked. The key changes when the adapter version or scope changes, which is when earlier work may need redoing. The same request gives byte-identical output: industries in rank order whatever order they were named in, jobs by source, title and part.

**State comes from evidence on disk.** `planned` when no manifest is committed, `partial` when a manifest exists and one of the links, candidates, retrieval-baseline or Federal Register text records is missing, `succeeded` when all are present. The other states the brief lists (`running`, `retryable_failed`, `blocked`, `quarantined`, `verified`) are named and unused: no runner exists to produce them.

**Estimates are null, not guessed.** Requests and storage for a part that has never been read are unknown, and the plan says so. Review items are the committed candidate count where one exists.

**Coverage has a narrow, stated denominator.** For an industry: the part-level targets its profile names. Complete, partial and not attempted are counted; blocked and stale are `null` because nothing measures them yet. A profile with no part-level target has no fraction. Unresolved targets and every non-federal layer are reported beside the fraction and are outside it. The note on every report says the number is not the share of an industry's law that is held.

**Maturity is per target and stops at L3.** L0 identified, L1 mapped, L2 ingested, L3 extracted (candidates and link proposals exist, none reviewed). The brief's higher levels need review, evaluation and users. Software does not award them.

**Review counts come from the store only.** Without a store, approved assertions are `null`. With one, the report counts assertions by status per part. The explorer receives two numbers per target, approved and not approved, in keeping with the rule that unapproved assertions leave the store as a bare count.

## Not built

A job table, a runner, checkpoints across jobs, budgets, backpressure and quarantine. `onboard.add_part` is already resumable for one part; nothing schedules several. The bounded cross-title pilot in the session report is the next step and is a proposal.

## Consequences

The plan and coverage reports cannot overstate: on the committed corpus they show 8 of 168 selected parts held, 2 of 50 industries with anything held, and no approved assertion. That is the true position.
