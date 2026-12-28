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
| 1. Source foundation | pilot corpus, immutable raw artifacts, parser, provenance, version comparison | **Done** for 21 CFR parts 803, 807 and 820: committed manifests in `data/corpus/`, 30 snapshots, 105 section versions, all traced to an artifact. The parsed hierarchy has not been checked by a person, and the corpus starts in 2020 (the source did not serve its 2016 start date) |
| 2. Semantic foundation | canonical IDs, provision ontology, SHACL, candidate/approved workflow | **Done** for the mechanics. No real assertions yet |
| 3. Sector enrichment | NAICS crosswalk, reviewed pilot obligations, applicability fixtures | Applicability engine and synthetic fixtures done. 110 pattern-matched **candidate** obligations and exceptions exist for parts 803 and 820, with a review packet and a `decide` command; **none reviewed**. NAICS 2022 reference loaded and the seed's 43 hints confirmed to exist in it; **no reviewed crosswalk** from industry or code to provisions |
| 4. Graph and search | Neo4j integration, lexical retrieval, API, reproducible imports | Lexical search, property-graph CSV export, read-only API and rebuild-from-raw **done and tested locally**. The Neo4j loader was **run once against Neo4j 5 community** (counts matched the CSV); the API has token authentication with reader and reviewer roles |
| 5. Intelligence | GraphRAG benchmark, temporal changes, reviewed impact assessments | Cited retrieval with abstention, cross-reference graph, a self-supervised retrieval baseline, draft impact reports and a change digest are **built and measured once**. **No generated answers, no expert-judged benchmark, no reviewed impact assessment**: those need a gold set and a reviewer |
| 6. Product pilot | explorer, change digest, security review, customer feedback | Explorer over the canonical store, change digest and API tokens **built**. A security review exists but was done by the author (`SECURITY_REVIEW.md`). **No independent review, no customer feedback** |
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
| Projections keep approved and unapproved apart | `test_graph_export_keeps_approved_and_unapproved_apart`, `test_api_serves_approved_assertions_only`, `test_pilot_exports_conform_and_keep_approved_apart` |
| Imports are reproducible | `test_store_can_be_rebuilt_from_raw_artifacts`, `test_graph_export_is_deterministic_and_includes_change_events`, `test_search_index_is_a_rebuildable_projection` |
| Retrieval cites its evidence or abstains | `test_evidence_is_verbatim_and_fully_cited`, `test_retrieval_abstains_when_evidence_is_missing_or_thin` |
| Changed text flags the assertions that rest on it | `test_impact_lists_every_assertion_on_replaced_or_removed_text`, `test_identical_paragraphs_are_still_flagged_for_re_review` |
| Unapproved assertions reach an authenticated reviewer only | `test_token_mode_requires_a_token_and_only_a_reviewer_sees_the_queue`, `test_open_mode_rejects_requests_addressed_to_another_host`, `test_no_tokens_means_loopback_only`, `test_explorer_is_deterministic_and_shows_approved_assertions_only` |
| A rule with a later document on its docket or RIN carries a warning | `test_later_documents_on_the_same_docket_or_rin_are_listed_and_nothing_is_linked`, `test_candidates_carry_the_warning_and_page_ranges_tighten_pointer_matching`, `test_follow_ups_command_and_digest_show_the_warning` |
| Link proposals select nothing | `test_proposals_list_candidates_and_select_nothing`, `test_committed_link_proposals_are_staged_and_select_nothing` |
| Live integrations report success or failure and coverage | `health --live` and `fetch-ecfr --live` print status; stager exits 2 with reasons when incomplete. Observed results are in `docs/sessions/` |

## Second session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 1. Pilot corpus manifest | `corpus.py`; `build-corpus`, `write-manifest`, `verify-corpus`; manifests for parts 803 and 820 | Part 803 only was asked for; part 820 was added because step 4 needs it. Text for 2016-12-30 could not be fetched |
| 3. Parser on real text | One defect found and fixed: eCFR amendment pointers were being stored as provision text and created false versions (parser 1.1.0) | Comparison with the eCFR web rendering; appendix handling |
| 4. Reconciliation steps 2–4 | `reconcile.py`, migration `0002`, `propose-links`, `changes`; CFR-part filter on the stager; measured results in `data/corpus/README.md` | Step 5 (review of links) and step 7 (follow-up documents) |

Tests: 200 pytest tests and 3 baseline tests pass.

## Third session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 4. First real candidates | `extract/modal.py`, `extract-candidates`: 87 candidates for part 803 and 23 for part 820, each quoting a whole paragraph at exact offsets; `review-packet`, `decide` | Review. Candidates are pattern matches, not curated claims for § 803.10 and § 803.19 as the item described; a reviewer may prefer to write those by hand |
| 6. API and graph export | `api.py` and `serve`; `graph/property_graph.py`, `export-graph`, `queries/neo4j_canonical.cypher`; `search.py`, `build-search`, `search`; `rebuild-store` | A run against a live Neo4j instance; authentication; built ahead of approved content, so the approved endpoints are empty for the real corpus |

Tests: 238 pytest tests and 3 baseline tests pass.

## Fourth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 5. Run the Neo4j loader | `scripts/neo4j_check.sh`; loader run on Neo4j 5 community for the real and synthetic exports, counts matched. It exposed a CSV escaping defect, now fixed | Other Neo4j versions; query workloads |
| Phase 5: retrieval | `citations.py`, `retrieval.py`, paragraph-level index; `retrieve`, `benchmark`, `cross-references`; baseline numbers in `data/corpus/` | Generated answers; a benchmark judged by a person; semantic retrieval |
| Phase 5: impact | `impact.py`; `impact`, `digest`; draft report for the part 820 rewrite | Review of any impact report |

Tests: 267 pytest tests and 3 baseline tests pass.

## Fifth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 8. Wider cross-reference forms | Ranges expand over the sections the corpus holds; internal "paragraph (x) of this section" references are checked against the parse (`check-references`) | "Section 5", "this subpart", statute cites. The real corpus has no ranges, so the counts and the retrieval baseline are unchanged |
| 9. Phase 6 without a reviewer | Token authentication with reader and reviewer roles; reviewer-only queue endpoint; `explorer.py` and `build-explorer`; `docs/SECURITY_REVIEW.md` | User accounts, TLS, rate limiting; an independent security review; customer feedback |

Tests: 286 pytest tests and 3 baseline tests pass.

## Sixth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 7. NAICS reference data | `naics.py`; `fetch-naics`, `verify-naics`, `check-naics`; `data/reference/naics-2022.csv` (2,125 codes) with manifest; seed check: 43 of 43 hints exist | Review of whether each seed label fits its code; other vintages; concordances; any link from a code to a provision |

Tests: 304 pytest tests and 3 baseline tests pass.

## Seventh session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 7. Stage follow-up documents | Stager 2.1.0 stages page ranges; proposed rules staged for both parts; `reconcile.follow_ups`, `proposed_rules`, `follow-ups` command; warnings on link candidates, in the digest and the impact report; pointer matching uses the page range | Notices; follow-ups listed under another CFR part; any reviewed link between a follow-up and its rule |

Tests: 317 pytest tests and 3 baseline tests pass.

## Eighth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 9. A second pilot part | 21 CFR part 807 through the whole pipeline with no code change needed to ingest it: corpus and manifest, staged documents, link proposals, follow-ups, candidates, search, baseline, graph (Neo4j counts matched), explorer. One rule refined: an internal reference to a container paragraph now resolves | A part with appendices (807 has none), so appendix parsing is still untested. The part was chosen by the tool's own citation counts, not by the owner |

Tests: 320 pytest tests and 3 baseline tests pass.

## Ninth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 9. Next scope: more device parts | `add-part` runs every stage for one part and stops at the first incomplete one; `corpus-status` summarises the committed files. Parts 801, 806, 812, 821 and 830 built with it, each on the first run. Shortened paragraph designators ("(c)(1) through (4)") are now read correctly | Per-observation source notes: a change to a section's source note with no text change (§ 801.55, 2017-06-07) is not in the canonical store. Paragraph structure for sections that open with a numbered list (five sections) |

Tests: 342 pytest tests and 3 baseline tests pass.

## Tenth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 6. Parser review on real text; notes per observation | Source notes kept per observation (migration 0003), backfilled by `rebuild-store`; a logged note change is reported as such, so the log now agrees with the text on every comparable date in all eight parts. Parser 1.2.0 reads run-in headings: four section versions gained structure, 54 more candidates, every internal reference resolves. Baseline files record the index they were measured against | Structure for definition sections with numbered sub-items (§§ 801.3, 830.3). A way to re-parse paragraph structure in place: the store was rebuilt from raw, which is only acceptable while nothing is reviewed. Comparison with the eCFR web rendering by a person |

Tests: 345 pytest tests and 3 baseline tests pass.

## Eleventh session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 6. A parser upgrade must reach an existing store before review starts | `version_structures` (migration 0004): a newer parser's paragraph structure is recorded beside the old one by `rebuild-store` on the existing store. A parser that reads different text is refused. `structure-changes` lists assertions to re-review; none is rewritten. Checked on the real 1.1.0 store: same result as a fresh rebuild for all 240 versions | A recorded re-review flag in the review history (it is a report). A path for parser changes that alter text |

Tests: 350 pytest tests and 3 baseline tests pass.

## Twelfth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 1. Make review practical at this volume | `review-worksheet` writes the queue as a CSV to fill in; `apply-decisions` checks it and, with `--commit`, records all rows or none under the person's name. Quote hash and status are checked per row; an empty decision is never an acceptance. `transition_many` records several decisions atomically | Any decision. A worksheet for link proposals. Authenticated reviewer identity |

Tests: 365 pytest tests and 3 baseline tests pass.

## Thirteenth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 3. Evidence for reviewing link proposals | Text of all 27 staged final rules fetched from GovInfo into the raw store; DATES statement and amendatory instructions located by offset; records without text committed; `link-packet` prints each change with the candidate rules' own words | Recording a confirmed link: assertions cannot yet quote a Federal Register document. Text of proposed rules (the command can fetch them; not run). `add-part` does not fetch text yet |

Tests: 388 pytest tests and 3 baseline tests pass.

## Fourteenth session (2026-12-03)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 3. Recording a confirmed link | Assertions about an amending document quote it from the raw store (`document_evidence`, migration 0005); `AMENDS`, `HAS_EFFECTIVE_DATE`, `HAS_COMPLIANCE_DATE`; `propose-link`, `propose-date` (a check by default), `link-status`; quote re-checked at approval; packet, worksheet, RDF/SHACL, graph and explorer carry the evidence; the link packet prints change-event numbers and the commands | Any link or date for the real corpus (a reviewer's act). Approved dates in `as-of` answers. Predicates for removals, corrections and delays |

Tests: 426 pytest tests and 3 baseline tests pass.

## Fifteenth session (2026-12-04)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 3. Recording a confirmed link, continued | `as-of` and `/v1/provision` list approved links and dates beside the observation, with caveats where they disagree; change events have a key that survives a rebuild and links store it; each claim keeps the document's own ACTION line, and a document that does not call itself a final rule is pointed out; text records regenerated (locator 1.1.0) | Any link or date for the real corpus. Predicates for removals, corrections, delays and stays. A finer staged class |

## Sixteenth session (2026-12-04)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 1. Review needs a backup before it starts | A review ledger (`ledger.py`, ADR 0017): `export-ledger`, `verify-ledger`, `restore-ledger`. A restore re-checks every quote and every decision and writes all or nothing. The real store's 688 records were restored into a store rebuilt from raw in a scratch directory and came back byte-identical | An off-machine copy; signing; carrying decisions across a parser change that alters text |

## Seventeenth session (2026-12-04)

| Plan item | Delivered | Not delivered |
|---|---|---|
| 8. An explorer a first user can find their way in | The offline explorer page redesigned (`explorer.py`, template only; the data it shows is unchanged): overview with counts, parts and observed changes; search across all parts with highlighted matches; a section view with tabs for text, changes, timeline, references, approved assertions and the change log; light and dark themes; keyboard use; addresses that survive back and forward; one column on a phone | A first user. An automated browser test in CI (checked by hand with a headless browser). A served version behind the API |

Tests: 478 pytest tests and 3 baseline tests pass.

## Eighteenth session (2026-12-04): 50-industry expansion, first sprint

| Brief item | Delivered | Not delivered |
|---|---|---|
| Taxonomy, configuration schema, source registry, coverage model, compatibility tests, dry-run onboarding | 50 profiles under `config/` with stable IDs and aliases for all 45 seed labels; a loader that fails closed and two JSON Schemas; a 32-source registry (4 adapters); `list-industries`, `industry-plan --dry-run` (168 jobs for 195 references), `industry-coverage` (8 of 168 selected parts held); an Industries view in the canonical explorer; ADRs 0018–0020 | Any ingestion outside 21 CFR; plan execution and a job runner; the relevance crosswalk; review of anything in the catalog; RegData, statutes, state law, semantic retrieval |

Tests: 530 pytest tests and 3 baseline tests pass. Report: `docs/sessions/2026-12-04-session-18.md`, which also holds the proposed cross-title pilot.

## Nineteenth session (2026-12-04): the cross-title pilot

| Asked | Delivered | Not delivered |
|---|---|---|
| Run the bounded pilot, then the other open items | Six parts in six titles ingested live, one at a time, capped at 120 requests per source (`add-part --max-requests`): 18 CFR 39, 31 CFR 1020, 45 CFR 164, 49 CFR 395, 42 CFR 493, 40 CFR 141. 524 sections, 708 versions, 2,538 unreviewed candidates; all six manifests verify. `check-targets --live`: all 168 catalog targets exist in the eCFR | Catalog review and legal review (people); Federal Register text for the pilot parts; a parser fix for dropped images and skipped appendices; one store for all 14 parts |

Findings that change the plan: images (formulas, figures) are dropped from 14 sections without a warning; 7 appendices are skipped; 12 of 42 sections of 45 CFR 164 have no resolved paragraph structure; the 168 selected parts are about 96 MB of current text and would yield tens of thousands of pattern matches. Tests: 552 pytest tests and 3 baseline tests pass. Report: `docs/sessions/2026-12-04-session-19.md`.

## Twentieth session (2026-12-04): images, appendices, one store

| Asked | Delivered | Not delivered |
|---|---|---|
| Fix the image gap and bring appendices into scope | Parser 1.3.0: every image is marked in the text and warned about (160 markers in 17 provisions); 7 appendices are provisions of kind `appendix` (migration 0006). One store for all 14 parts, `var/all`, rebuilt from both raw stores with no network; all 14 manifests verify; committed records regenerated and baselines re-measured on the one index (ADR 0021) | The content of an image; paragraph addresses inside an appendix; sub- and superscripts; any human comparison with the eCFR's rendering |

Tests: 567 pytest tests and 3 baseline tests pass. Report: `docs/sessions/2026-12-04-session-20.md`.

## Twenty-first session (2026-12-04): Federal Register text for the six non-device parts

`fetch-fr-text --live` for 18 CFR 39, 31 CFR 1020, 40 CFR 141, 42 CFR 493, 45 CFR 164 and 49 CFR 395: 75 documents held, none rejected or unavailable; records in `data/corpus/*.fr-text.json`. All 14 parts now have every record on file. The locator found a DATES statement in 72 and an amendatory instruction for the part in only 7; about 40 of the 75 are not plain final rules by their ACTION line. No link is proposed as a claim and nothing is reviewed. Details: `data/corpus/README.md`.

## Twenty-first session, continued (2026-12-04): five smaller items

| Asked | Delivered | Not delivered |
|---|---|---|
| Phone layout of the explorer | The header wraps under 860 px and the search box takes its own row; no element overflows at 320, 390, 800 or 1280 px | — |
| Why the locator found 7 of 75 | The cause (one required opening sentence) and a fix: locator 1.2.0 enters by the printed form; 46 of 75 located, device documents unchanged | Any reading of what the located instructions do |
| Scripts kept apart | Parser 1.4.0; store rebuilt from raw; all 14 manifests verify; records and baselines regenerated (ADR 0022) | Search across the mark ("Cl2" against "Cl_2") |
| Rename "Applied Insight" | `CLAUDE.md` title and the package description | The seed `explorer.html`, its template and the handoff documents: they are pinned byte for byte to the supplied v0.1 baseline by tests |
| The NAICS test that failed once | Cause found and fixed: the test built its workbook twice and `zipfile` stamped the clock, so the bytes differed across a two-second boundary | — |

### Twenty-second session (2026-12-05)

| Item | Done | Not done |
|---|---|---|
| The last unlocated correction | Locator 1.3.0 takes the marked, unnumbered paragraph directly under a "Correction" heading; 47 of 75 located, the other 28 print no mark; all records located again offline | Any reading of the located passages |
| Search across script marks | `search` also tries "Cl2" as the adjacent words "Cl 2"; stored text and index unchanged | Whole numbers ("103" for "10^3"); retrieval |
| Review material for the eight device parts | Worksheets (584 rows, decisions empty), review packets and link packets under `var/all/review/pt<N>/` | Every decision: that is the reviewer's |
| Rename in the seed explorer | Page title of `explorer.html` and its template; baseline re-pinned on purpose with the supplied hash kept (ADR 0023) | The supplied documents under `docs/handoff/` and the handoff specification: they are records of what was supplied |
| Explorer filter across script marks | The page's filter allows the parser's marks where a letter meets a digit ("cl2" finds "Cl_2"); checked in a browser on a synthetic page | — (a browser test followed the same day, see below) |
| Screenshots | All eleven retaken from the synthetic page: byte-identical to the committed ones, so none changed | — |

| The page's script in a browser, in CI | `tests/browser/`: three tests open synthetic pages in Chromium (routing, tabs, filter, theme, text shown as text, header widths, no request, no script error); a `browser` job requires them | — (extended the same day: Industries view, keyboard, print; Chromium, Firefox and WebKit) |

| Review material for the six other parts | Worksheets (2,538 rows, decisions empty), review packets and link packets under `var/all/review/t<T>-pt<N>/` | Every decision |
| Load every catalog part and make the site hold them (owner's request, twenty-third session) | 154 parts loaded one at a time, 168 held in all, each with its Federal Register text records; a part view in the explorer; `build-site` and a KV-backed Worker; the current-text snapshot for parts whose log predates the source's history (ADR 0024) | Worksheets for the new parts, re-measured baselines, a person looking at any of it |
| Make the explorer look professional (owner's request, twenty-fourth session) | Template restyled and restructured with no data change: parts grouped by CFR title, breadcrumb and neighbours on a section, a folded section list at one column, closing statements; screenshots retaken; site republished | Part and title names (the store holds none); text search across parts on the home page |
| Show part and title names (owner's request, twenty-fifth session) | Migration 0007 (`part_headings`, `title_names`), filled by `rebuild-store` from the raw store; names on the pages as the source writes them (ADR 0025) | Names in the search index, graph, RDF and API; a part's earlier headings on its page |
| Explorer page in React (owner's request, twenty-seventh session) | `ui/src/app.jsx` bundled into `src/regkg/explorer_app.js` and put inline by `explorer.page_template()`; one self-contained file per page as before; bundle checked against its source in CI (ADR 0026) | done; not published |

## Next tasks, in order

0. **Have a person review the industry catalog**: aliases, new NAICS codes, ecosystem grouping, 36 unresolved targets, starting from `data/corpus/catalog-target-check.json`. The parser gaps are marked and the 14 parts are in one store (session 20); review capacity is still unanswered, so no further part should be ingested. This does not replace task 1, which the pilot made five times larger.

1. **Review the candidates**, starting with part 803 (87 rows). Run `review-worksheet`, fill in the decisions, then `apply-decisions`; or `review-packet` and `decide` for single ones. Needs a qualified reviewer. Phases 3 and 5 cannot close without one. Run `export-ledger` after each sitting and keep a copy outside the working directory.
2. **Write a reviewed question set** for part 803. It replaces the heading-to-text baseline and is the precondition for any generated answer.
3. **Review the link proposals** (45 changes across eight parts) with `link-packet`, recording each confirmed link with `propose-link` and each date read from a rule with `propose-date` (a second person reviews, an approver approves), starting with the ones that carry a follow-up warning (part 820, and the five-times-delayed rule in part 801) and with § 807.87, where the eCFR showed an amendment a year before its published effective date and then withdrew it.
4. **Have an analyst read `data/reference/seed-naics-check.json`** and confirm or correct each pairing.
5. **Have a person confirm the inferred API semantics** in the eCFR and Federal Register developer documentation, including the intermittent HTTP 403 and what the eCFR's point-in-time view means for a rule that is published but not yet effective.
6. **Parser review on real text** against the eCFR web rendering, starting with the four sections that gained structure in parser 1.2.0 and the two still unstructured (§§ 801.3, 830.3). A parser upgrade no longer needs a rebuild (ADR 0013).
7. **An independent security review**, and a decision on identity.
8. **Show the explorer to a first user** and record what they could not find.
9. **Decide the next scope with the owner.** The eight parts cite 21 CFR 1271, 56, 50, 20, 54 and 11 most among parts not held; 814 (premarket approval) and 809 (in vitro diagnostics) are the nearest device parts. `add-part` makes each one a single command, but every added part adds unreviewed material.

## Things that need a decision from the owner

- Whether the original v0.1 archive can be supplied.
- Whether to ingest any further part before a reviewer exists.
- Where the review ledger is kept once decisions exist (it quotes text, so not this repository).
- Who the qualified reviewer is, and how reviewer identity will be established.
- The contact identity for the HTTP User-Agent, and whether to register an api.data.gov key (needed for GovInfo and Regulations.gov).
- Whether to license ISO 13485 or keep its clauses as opaque references.
- The real RDF namespace to replace `https://example.org/regkg/`.
