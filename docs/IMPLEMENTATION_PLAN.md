# Implementation plan

How the handoff specification is being implemented, phase by phase. The research behind the choices is in `reports/RegKG implementation research.md`; the decisions are in `docs/adr/`.

## Approach

Build the source spine first, then put meaning on top of it.

1. **Text before claims.** Nothing can be said about a provision until its exact text, its version and the artifact it came from are stored. So raw storage, parsing and versioning come before any obligation extraction.
2. **Claims before products.** An obligation, condition or exception is a reviewed assertion tied to a quote. The review workflow exists before the first real assertion does.
3. **Projections last.** Graph database, search and API read from the canonical store. They are built when there is reviewed content worth serving.
4. **One vertical.** Medical devices, starting with 21 CFR part 803 and then part 820. Research points to part 803 as the better first target: clear actors, deadlines and exemptions, and no dependence on copyrighted standard text.
5. **Measure before promising.** No accuracy, latency or coverage target is set until a baseline has been measured on a reviewed gold set.

## Phases

| Phase | Gate | State |
|---|---|---|
| 0. Baseline | checksums, tests, audit, documented gaps | **Done**, with one caveat: the original archive was not supplied, so the baseline is a reconstruction (`BASELINE_AUDIT.md`) |
| 1. Source foundation | pilot corpus, immutable raw artifacts, parser, provenance, version comparison | **Mechanics done** on synthetic fixtures; parser run once on live 21 CFR parts 803 and 820. **Pilot corpus not built**: no committed manifest, no chosen snapshot dates |
| 2. Semantic foundation | canonical IDs, provision ontology, SHACL, candidate/approved workflow | **Done** for the mechanics. No real assertions yet |
| 3. Sector enrichment | NAICS crosswalk, reviewed pilot obligations, applicability fixtures | Applicability engine and synthetic fixtures done. Crosswalk and reviewed obligations **not started**; they need a qualified reviewer |
| 4. Graph and search | Neo4j integration, lexical retrieval, API, reproducible imports | Not started |
| 5. Intelligence | GraphRAG benchmark, temporal changes, reviewed impact assessments | Temporal diff done. Rest not started |
| 6. Product pilot | explorer, change digest, security review, customer feedback | Not started |
| 7. Expansion | company and enforcement data, more industries and jurisdictions | Not started |

## First sprint against the handoff's six steps

| Step | Delivered | Not delivered |
|---|---|---|
| 1. Audit | `docs/BASELINE_AUDIT.md`, input checksums, fixture-pinned count tests | Checksum of the original archive (never supplied) |
| 2. Canonical model and IDs | ADRs 0001–0006, `ids.py`, `registry.py`, legacy map for all 358 seed nodes, JSON Schemas for three record types | JSON Schemas for provisions and versions |
| 3. Legal-text adapter | `storage/raw.py`, `normalize/ecfr_xml.py`, `store.py` (versions, as-of, history, diff), `ingest/ecfr.py` | Appendix parsing; annual CFR schema |
| 4. Federal Register staging | `ingest/federal_register.py`: windows, independent completeness count, checkpoint and resume, retries, quarantine; `RECONCILIATION_DESIGN.md` | Reconciliation itself; any live staging run |
| 5. Ontology, SHACL, review queue | `regkg-core.ttl`, `shapes.ttl`, `review/workflow.py`, queue export, twelve SHACL fixture files | Authenticated roles |
| 6. Documentation and tests | README, CLAUDE.md, session report, 164 tests | — |

## Acceptance gates

| Gate | Evidence |
|---|---|
| Baseline remains reproducible | `test_committed_exports_regenerate_byte_identically`, `test_explorer_matches_the_supplied_v01_file` |
| No dangling IDs | `test_no_dangling_ids_and_inferred_edges_are_labelled`, SQLite foreign keys |
| Deterministic outputs for identical inputs | `test_build_is_deterministic`, `test_parsing_is_deterministic`, `test_pilot_is_deterministic`, `test_ingestion_order_does_not_change_ids_or_answers` |
| Duplicates and malformed input handled | `test_bad_input_raises`, `test_identical_duplicate_is_dropped…`, `test_quarantined_input_never_reaches_the_store`, `test_unexpected_bodies_are_quarantined` |
| Raw file hash and provision citation traceable | `test_every_version_traces_to_a_raw_artifact_and_citation`, `test_offsets_trace_text_back_to_raw_bytes` |
| Changed text creates a new version without erasing history | `test_changed_text_creates_a_new_version_and_keeps_the_old_one`, `test_history_cannot_be_rewritten` |
| Date filters behave as expected | `test_date_filters`, `test_before_the_first_snapshot_is_unknown_not_absent`, `test_validity_window_filters_only_on_known_dates` |
| Missing facts yield unknown | `tests/unit/test_applicability.py` |
| Unreviewed assertions never appear as approved | `test_new_assertions_are_candidates_and_never_appear_as_approved`, `test_pilot_exports_conform_and_keep_approved_apart` |
| Proposed rules not treated as effective law | `test_proposed_rules_and_guidance_never_become_approved_obligations`, `test_proposed_rule_with_an_effective_date_is_still_proposed` |
| Tests distinguish inferred and verified edges | `test_no_dangling_ids_and_inferred_edges_are_labelled`, `test_advisory_suggestion_can_be_approved_but_stays_advisory` |
| Live integrations report success or failure and coverage | `health --live` and `fetch-ecfr --live` print status; stager exits 2 with reasons when incomplete. Observed results are in `docs/sessions/` |

## Next tasks, in order

1. **Build the pilot corpus manifest for 21 CFR part 803.** Take the amendment dates from the eCFR change log, fetch the part on each date and the day before, and commit the manifest (hashes, URLs, dates), not the text. Gate: every section version traces to a manifest line; `verify-raw` passes.
2. **Have a person confirm the inferred API semantics** by reading the eCFR and Federal Register developer documentation in a browser, and correct `reports/` and the adapters where they differ.
3. **Parser review on real text.** Sample parsed sections of parts 803 and 820 against the eCFR web rendering and record hierarchy error rates. Add appendix handling.
4. **Implement reconciliation steps 2–4** (`RECONCILIATION_DESIGN.md`) for parts 803 and 820 and count how many changes link to exactly one final rule.
5. **Create the first real candidate assertions** for part 803 (§ 803.10 reporting duties, § 803.19 exemptions) and get them reviewed by someone qualified. This is the first step that needs a reviewer and cannot be done by code.
6. **Read-only API and property-graph export** once step 5 has produced approved content.

## Things that need a decision from the owner

- Whether the original v0.1 archive can be supplied.
- Who the qualified reviewer is, and how reviewer identity will be established.
- The contact identity for the HTTP User-Agent, and whether to register an api.data.gov key (needed for GovInfo and Regulations.gov).
- Whether to license ISO 13485 or keep its clauses as opaque references.
- The real RDF namespace to replace `https://example.org/regkg/`.
