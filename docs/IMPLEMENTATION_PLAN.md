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
| 1. Source foundation | pilot corpus, immutable raw artifacts, parser, provenance, version comparison | **Done** for 21 CFR parts 803 and 820: committed manifests in `data/corpus/`, 16 snapshots, 73 section versions, all traced to an artifact. The parsed hierarchy has not been checked by a person, and the corpus starts in 2020 (the source did not serve its 2016 start date) |
| 2. Semantic foundation | canonical IDs, provision ontology, SHACL, candidate/approved workflow | **Done** for the mechanics. No real assertions yet |
| 3. Sector enrichment | NAICS crosswalk, reviewed pilot obligations, applicability fixtures | Applicability engine and synthetic fixtures done. Crosswalk and reviewed obligations **not started**; they need a qualified reviewer |
| 4. Graph and search | Neo4j integration, lexical retrieval, API, reproducible imports | Not started |
| 5. Intelligence | GraphRAG benchmark, temporal changes, reviewed impact assessments | Temporal diff done; change events and unreviewed link proposals done for the two pilot parts. Rest not started |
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
| Every section version traces to a manifest line | `test_every_section_version_traces_to_a_manifest_line`, `test_committed_manifest_is_self_consistent_and_carries_no_text`, `verify-corpus` |
| Link proposals select nothing | `test_proposals_list_candidates_and_select_nothing`, `test_committed_link_proposals_are_staged_and_select_nothing` |
| Live integrations report success or failure and coverage | `health --live` and `fetch-ecfr --live` print status; stager exits 2 with reasons when incomplete. Observed results are in `docs/sessions/` |

## Second session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 1. Pilot corpus manifest | `corpus.py`; `build-corpus`, `write-manifest`, `verify-corpus`; manifests for parts 803 and 820 | Part 803 only was asked for; part 820 was added because step 4 needs it. Text for 2016-12-30 could not be fetched |
| 3. Parser on real text | One defect found and fixed: eCFR amendment pointers were being stored as provision text and created false versions (parser 1.1.0) | Comparison with the eCFR web rendering; appendix handling |
| 4. Reconciliation steps 2–4 | `reconcile.py`, migration `0002`, `propose-links`, `changes`; CFR-part filter on the stager; measured results in `data/corpus/README.md` | Step 5 (review of links) and step 7 (follow-up documents) |

Tests: 200 pytest tests and 3 baseline tests pass.

## Next tasks, in order

1. **Have a person confirm the inferred API semantics** by reading the eCFR and Federal Register developer documentation in a browser, and correct `reports/` and the adapters where they differ. Two new things to confirm: what the eCFR's intermittent HTTP 403 means, and whether the `AMDINSN` and `REFID` attributes on amendment pointers identify the amendatory instruction.
2. **Parser review on real text.** Sample parsed sections of parts 803 and 820 against the eCFR web rendering and record hierarchy error rates. Add appendix handling. Needs a person or browser access.
3. **Review the eight link proposals** (`data/corpus/*.links.json`) against the rules' amendatory text, record each confirmed link as an `AMENDS` assertion and each legal effective date as a dated fact. Needs a reviewer. The three proposals with two candidates need the rule text to separate them.
4. **Create the first real candidate assertions** for part 803 (§ 803.10 reporting duties, § 803.19 exemptions) and get them reviewed by someone qualified.
5. **Stage follow-up documents** (corrections, delays, stays, withdrawals) and warn on rules that have one, as in step 7 of the reconciliation design. Fetch `start_page` and `end_page` so an amendment pointer can be matched to exactly one document.
6. **Read-only API and property-graph export** once tasks 3 or 4 have produced approved content.

## Things that need a decision from the owner

- Whether the original v0.1 archive can be supplied.
- Who the qualified reviewer is, and how reviewer identity will be established.
- The contact identity for the HTTP User-Agent, and whether to register an api.data.gov key (needed for GovInfo and Regulations.gov).
- Whether to license ISO 13485 or keep its clauses as opaque references.
- The real RDF namespace to replace `https://example.org/regkg/`.
