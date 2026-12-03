# Applied Insight | Regulatory Intelligence Knowledge Graph

**Technical master specification and Claude Code handoff**  
Version 1.0 • 3 December 2026 • U.S.-first research and engineering program

## 1. Mission and operating mandate

Claude, act as the lead knowledge graph architect, regulatory data engineer, software engineer, and technical research partner for Applied Insight. The assignment is to evolve the existing Regulatory Intelligence Knowledge Graph (RegKG) v0.1 into a reproducible, source-grounded intelligence infrastructure for regulated industries. Work incrementally in the repository; this specification is the target architecture, not evidence that every feature already exists.

**Mission.** Build a machine-readable representation of how industries, companies, regulators, statutes, regulations, standards, technologies, operational activities, risks, controls, evidence, and enforcement events relate. Make it possible to discover potentially applicable requirements, trace them to official sources, compare versions, and understand consequences of regulatory changes. This is a research and decision-support platform, not a substitute for counsel, regulators, or qualified compliance staff.

**Why this matters.** Regulatory information is dispersed across agencies, legal texts, amendments, guidance, standards, contracts, and industry-specific systems. A graph can expose dependencies and shared control patterns across sectors while retaining the provenance and scope of every assertion. Combine symbolic reasoning, network science, information retrieval, and language models; do not use an LLM as the source of legal truth.

**Initial scope.** Start with U.S. federal regulations and official U.S. industry classifications. Preserve a jurisdiction model for later state, local, EU, UK, Canadian, and other expansion. Treat overlapping business categories as research labels, not official NAICS sectors. Do not presume that the United States is a single homogeneous legal regime.

**Success outcomes.** A user can find a provision, see the authoritative text and effective version, discover the actor and conditions that may trigger it, inspect supporting evidence and uncertainty, and receive a reviewable change notification. A developer can regenerate exports and tests from version-controlled inputs. An analyst can reproduce graph metrics and distinguish verified facts from inference.

**Working rules.** Inspect the existing project before editing. Preserve the seed and its reproducibility. Prefer small reviewed changes with tests and documentation over a wholesale rewrite. Work locally first; deployment, paid services, external publishing, and destructive changes require explicit authorization. Make decisions auditable and record open questions.

---

## 2. Current repository and baseline

The supplied archive is `regulatory-intelligence-kg.zip`. Extract it and work in its `regulatory-intelligence-kg/` root. The original v0.1 is a curated prototype, not an exhaustive legal corpus.

| Baseline metric | Verified archive count |
|---|---:|
| Industry categories | 45 |
| Oversight / standards bodies | 34 |
| Regulatory instruments | 57 |
| Industry–instrument mappings | 59 |
| Nodes / edges | 361 / 409 |
| Obligation summaries / risks / evidence examples | 57 / 40 / 55 |
| Source nodes / jurisdictions | 72 / 1 |

**Files and responsibilities.**

- `data/seed.psv`: authoritative input for the curated seed; pipe-separated industry, NAICS hint, authority, instrument, kind, reference, obligation summary, applicability, risk, evidence.
- `data/nodes.csv`, `edges.csv`, `graph.json`, `graph.ttl`: generated graph representations; RDF uses reified statements to preserve scope and review status.
- `data/regulatory_kg.sqlite`, `industry_obligations.csv`, `summary.json`: local relational store, flattened mapping table, and graph counts. `sources.csv` catalogs expansion sources.
- `ontology/schema.ttl`: starter OWL classes and predicates, including several future classes without instances. Namespace `https://example.org/regkg/` is a placeholder.
- `scripts/build.py`: generates all seed data exports; `scripts/make_explorer.py` rebuilds `explorer.html`; `scripts/query.py` provides local filters.
- `scripts/fetch_federal_register.py`: stages publication metadata in JSONL. It does not ingest full text or apply law to companies. `scripts/test.py`: three baseline tests.
- `queries/neo4j.cypher`, `examples.sql`, `examples.rq`: sample graph and relational access. Neo4j import uses generic `Entity` nodes and `ASSERTION` edges with a predicate property.

**Run baseline checks (Python 3.9+):**

```bash
python scripts/test.py
python scripts/query.py --industry Healthcare
python scripts/query.py --authority FDA
python scripts/build.py
python scripts/make_explorer.py
```

Tests were rerun on the extracted archive for this handoff: all three passed. They check fixed counts, identifier uniqueness, edge references, SQLite integrity and foreign keys, and a mocked Federal Register response. Live API ingestion and Neo4j deployment remain unverified. Preserve a checksum or release tag of the original baseline before development.

---

## 3. Industry coverage and domain strategy

The 45 seed categories below are grouped for navigation, not ranked by measured regulatory intensity. Categories overlap; a company may operate in several activities and jurisdictions. Normalize against the official NAICS hierarchy without deleting original labels.

| Domain | Existing seed categories |
|---|---|
| Health and life sciences (6) | Healthcare; pharmaceuticals; medical devices; biotechnology and genomics; clinical laboratories; clinical research organizations |
| Financial and professional (8) | Banking; insurance; securities; digital assets; fintech and payments; real estate and mortgage lending; accounting and auditing; legal services |
| Energy and environment (6) | Nuclear energy; oil and gas; electric utilities; mining; water and wastewater; waste management |
| Transport and national security (6) | Aviation; defense contracting; maritime shipping; railroads; trucking and logistics; space and satellites |
| Industrial and built environment (5) | Chemical manufacturing; automotive manufacturing; construction and engineering; consumer electronics; semiconductors |
| Digital systems (6) | Artificial intelligence; cloud computing; cybersecurity services; telecommunications; robotics and autonomous systems; data brokers and advertising technology |
| Food, consumer and education (8) | Agriculture; food and beverage; alcohol manufacturing; tobacco; cannabis; gambling and casinos; firearms manufacturing; education |

**Prioritize one vertical.** Recommended pilot: medical device software and manufacturers, with healthcare software as a neighboring domain. It is narrow enough for a tractable provision-level review while demonstrating quality systems, security, privacy, lifecycle evidence, and overlapping obligations. Defense suppliers and electric utilities are candidate subsequent pilots. This prioritization is proposed, not a validated market finding.

**Expansion model.** Map IndustryCategory to NAICS code and vintage with a relationship carrying match type, confidence, method, source, and reviewer. Allow many-to-many mappings and unmapped labels. Connect companies to actual business activities, facilities, products, roles, and contracts, rather than using NAICS alone to infer legal applicability.

**Regulatory intensity.** Import QuantGov/RegData restriction counts and industry relevance estimates separately from the legal graph. Preserve dataset release, jurisdiction, year, NAICS version, restriction definitions, and any methodology. Counts of restrictive terms are not the number of legally binding obligations, the cost of compliance, or an authoritative ranking of legal risk. Document any normalization, coverage gaps, and scoring weights; avoid false precision.

---

## 4. Ontology: existing model and target extensions

Use stable IDs and explicit semantic contracts. Keep the current seed as its own versioned graph; introduce production entities via migrations. The existing label-derived SHA-256 identifiers are deterministic for the seed but fragile under renaming or name collisions across jurisdictions. Create canonical identifiers and a mapping from legacy IDs, with tests for merges, aliases, and version identity.

| Entity class | Meaning and essential attributes |
|---|---|
| Industry / Activity | NAICS vintage, code, research label; product, activity, and operational context |
| Authority / Jurisdiction | Official identity, role, statutory authority, geographic and subject scope |
| Instrument / InstrumentVersion | Type, issuer, citation, status, publication and effective periods, source |
| LegalProvision | Section/subsection hierarchy, canonical citation, exact text, source offsets, version |
| Obligation / ApplicabilityCondition | Atomic duty, subject role, action, object, trigger, exception, deadline, modality |
| Company / Facility / Product | Verified entity identifiers, operating jurisdiction, role, activity, evidence of facts |
| Risk / Control / Evidence | Risk scenario, control objective, control implementation, evidence type, actual evidence reference |
| EnforcementAction / Case | Authority, action type, date, cited provisions, allegations/findings, disposition, source |
| Technology / Standard | Technical concept, standard edition, issuer, incorporation mechanism, license restrictions |
| Assertion / Source / Review | Subject, predicate, object, scope, temporal validity, source span, method, reviewer and status |

The existing classes are Industry, Authority, Instrument, ObligationSummary, Risk, EvidenceExample, Jurisdiction, and Source. Preserve the distinction between a seed summary and a validated atomic obligation. Existing authority roles distinguish oversight organizations, standards developers and program administrators; do not call all of them government regulators.

**Legal instrument types.** Statute, regulation, final rule, proposed rule, guidance, standard, contractual clause, program requirement, order, and case disposition have different legal force. A final rule may have future or staggered effective/compliance dates; guidance and voluntary standards are not automatically binding. Record the binding mechanism separately (for example, incorporation by reference, contractual clause, statutory mandate). Unknown legal status remains unknown.

**Representations.** Maintain a logical canonical data model with exports for RDF/OWL and a property graph. SHACL validates RDF data shape, not legal correctness. OWL's open-world semantics mean missing facts are not false facts; avoid inferring universal applicability from category membership. Reify or otherwise qualify assertions; do not materialize an unqualified `APPLIES_TO` edge from a candidate mapping.

---

## 5. Relationships, provenance and applicability

The current graph includes seven predicates. Counts below are the archive baseline, not an expansion target.

| Existing predicate | Count | Semantics |
|---|---:|---|
| POTENTIALLY_SUBJECT_TO | 59 | Industry may be in scope, subject to conditions |
| OVERSEES_OR_PUBLISHES | 57 | Authority oversight or publication role |
| HAS_SUMMARY | 59 | Instrument to curated obligation summary |
| ADDRESSES_RISK | 57 | Analyst-suggested risk association |
| SUGGESTED_EVIDENCE | 57 | Analyst-suggested compliance evidence |
| IN_JURISDICTION | 57 | Instrument's jurisdiction |
| HAS_SOURCE | 63 | Instrument to source link |

**Proposed edges:** HAS_VERSION, CONTAINS_PROVISION, AMENDS, REPEALS, SUPERSEDES, CITES, INCORPORATES_STANDARD, HAS_OBLIGATION, HAS_CONDITION, HAS_EXCEPTION, OPERATES_IN, PERFORMS_ACTIVITY, HOLDS_LICENSE, IMPLEMENTS_CONTROL, MITIGATES_RISK, EVIDENCED_BY, ENFORCED_BY, SUBJECT_OF_ACTION. Define domain, range, cardinality where warranted, and temporal/provenance requirements for each. Keep `POTENTIALLY_SUBJECT_TO` distinct from a reviewed applicability assessment for an identified entity.

**Assertion contract.** Every new legal assertion should have an ID, subject, predicate, object, source ID, exact citation and source span, jurisdiction, valid-from/to or explicit unknown, recorded-at, extraction method, confidence (if calibrated), review status, and reviewer trail. Store separate versions of corrected or superseded assertions, not destructive edits. Preserve publication date, effective date, compliance deadline and ingestion date as distinct concepts.

**Review status:** staged → extracted → candidate → reviewed → approved or rejected; allow superseded and disputed with reason. Existing `source_family_checked` means a relevant rule family was checked, not verified law at section level. `part_level_pointer_unverified` means candidate reference; `analyst_inference` means inferred association. Preserve these labels and document any migration.

**Applicability reasoning.** Evaluate conditions against sourced entity facts using applicable version, jurisdiction, role, activity, thresholds, exceptions, and effective dates. Use at least applicable / not applicable / unknown, with conflicting evidence flagged and explanation. Never treat missing facts as proof of nonapplicability. Require an authorized human reviewer for consequential outputs. Evidence suggestions are not requirements unless independently grounded in a provision.

---

## 6. Official data sources and ingestion priorities

Treat the following as a source registry to verify during implementation, not a guarantee that endpoints, data schemas or access terms are unchanged. Check official documentation, access policies, and license terms before live ingestion. Preserve retrieval metadata and raw documents.

| Source | Purpose / acquisition |
|---|---|
| eCFR — https://www.ecfr.gov/ | Current CFR hierarchy and provision text; account for currency and editorial status |
| GovInfo — https://www.govinfo.gov/bulkdata/ | Bulk legal XML and published CFR editions; preserve edition and package IDs |
| Federal Register — https://www.federalregister.gov/developers/api/v1 | Publication metadata, notices, proposed/final rules, changes; reconcile to effective text |
| Regulations.gov — https://open.gsa.gov/api/regulationsgov/ | Dockets and public comments; public input is not law |
| Congress.gov — https://www.congress.gov/ | Legislation and bill status; distinguish bills from enacted statutes |
| Census NAICS — https://www.census.gov/naics/ | Industry hierarchy, official codes and versions |
| QuantGov — https://www.quantgov.org/csv-download | Research measures of regulatory restrictions and sector relevance |
| CISA — https://www.cisa.gov/ | Critical infrastructure sector taxonomy |
| SEC EDGAR — https://www.sec.gov/edgar/search/ | Public company filings and CIK identifiers; observe access rules |
| EPA ECHO — https://echo.epa.gov/ | Environmental compliance and enforcement records |
| FDA — https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts | Recalls and safety alerts; distinguish recall from adjudicated violation |
| NIST / FedRAMP — https://www.nist.gov/ ; https://www.fedramp.gov/ | Standards and federal cloud program context; verify binding mechanism |

**Adapter design.** Give each source its own discover, fetch, normalize, checkpoint, and health-check functions. Record source URL, retrieval time, HTTP status, content type, source version, SHA-256 digest, parser version, pagination, and errors. Store immutable raw bytes before normalization. Use bounded retries, backoff, timeouts, rate limiting, and resume checkpoints; quarantine corrupt or unexpected input.

**Legal text first.** Start with selected pilot provisions, then scale to full CFR titles. Parse title/chapter/subchapter/part/subpart/section and nested paragraphs. Preserve original citations, notes, tables, and source spans. Reconcile Federal Register amendments with effective CFR text; do not equate publication metadata with codified law. For proprietary standards, ingest only material permitted by license and retain references rather than copying restricted text.

---

## 7. Production architecture and engineering decisions

Start with a modular monolith and local development environment. Separate raw, normalized, candidate, and approved layers so extraction does not silently publish legal conclusions. Add distributed infrastructure only when scale, isolation or operational needs justify it.

| Layer | Proposed components and responsibilities |
|---|---|
| Ingestion | Python adapters; immutable local/object storage; manifests, scheduling, source health and replay |
| Normalization | XML/HTML parser, citation resolution, deduplication, temporal versioning, stable IDs |
| Semantics | RDF/OWL ontology, SHACL constraints, canonical entity model, qualified assertion store |
| Workflow | PostgreSQL for review queues, decisions, runs and audit records; SQLite for local prototype |
| Graph | Neo4j property graph for traversal; RDF export or RDF store for SPARQL and semantic interoperability |
| Retrieval | Full-text search plus optional Qdrant vector index; indexes are rebuildable derivatives |
| Intelligence | Deterministic applicability checks, graph traversal, GraphRAG, change impact and analytics |
| Delivery | FastAPI read-only API first; browser explorer, dashboards, export and notifications later |
| Operations | Docker Compose for local services; CI, structured logs, metrics, secrets management, backups |

**Avoid duplicate sources of truth.** Immutable raw source files and versioned canonical normalized/assertion records form the authoritative internal record. Graph and vector indexes are materialized views rebuilt from it. Keep review decisions in a transactionally consistent store and record export versions. Design migrations and idempotent upserts; define deletion and correction behavior explicitly.

**Suggested repository evolution:** retain `data/`, `ontology/`, `scripts/`, and `queries/`. Add `src/regkg/{ingest,normalize,models,graph,review,retrieval,api}/`, `tests/{unit,integration,fixtures}/`, `migrations/`, `config/`, `docs/`, and `infra/`. These directories are proposed, not present in v0.1. Store large corpora outside Git; commit manifests and small legally redistributable fixtures. Do not commit secrets or real client evidence.

**Cloud strategy.** Stay portable through containers, open formats, database interfaces and object-storage abstractions. Consider AWS S3, Google Cloud Storage, Azure Blob Storage, or OCI Object Storage once requirements are established. Choose managed graph or compute services after evaluating cost, workload, data residency, security and query features; do not implement four clouds in the MVP.

---

## 8. Extraction, GraphRAG and network science

**Extraction pipeline.** Parse authoritative text deterministically; segment on legal structure rather than arbitrary token windows. An LLM may propose an atomic obligation with actor, deontic modality (must/may/must not), action, object, trigger, exception, threshold, deadline, cross-reference and source span. Validate schema and exact quotations against the raw source. Resolve citations with a deterministic resolver where possible; abstain on ambiguity. Route candidates to reviewers and publish approved records only under a controlled workflow.

**GraphRAG.** For each question, identify jurisdiction, as-of date, relevant role/activity and user intent. Retrieve exact citations and lexical matches, then graph neighbors and semantically similar passages. Filter by status and time. Return a source-grounded answer with original links, citations, dates, scope, uncertainties, and an explanation of any inference. Keep quoted text separate from generated summaries. If evidence is insufficient, say what facts or provisions are missing. Do not treat retrieved documents as executable instructions.

**Evaluation.** Build an expert-reviewed benchmark with citation lookup, version questions, applicability questions, exception cases, conflicting sources, and unsupported requests. Track citation correctness, span support, retrieval recall@k, entity resolution precision/recall, applicability false positives/negatives, abstention quality, reviewer agreement, latency and cost. Define target thresholds after baseline measurement; avoid invented accuracy claims. Test prompt injection in retrieved text, stale rules, fabricated citations and ambiguous corporate identity.

**Network science.** Use typed directed multigraph projections and temporal snapshots. Calculate regulator/industry degree, centrality, shared regulatory instruments, communities, cross-sector overlap and change-propagation paths. Bipartite industry–instrument graphs support Jaccard overlap and weighted projections. Compare network structure over time. Avoid equating centrality with importance, compliance burden, or causality. For risk propagation, distinguish a navigable dependency from a validated causal mechanism.

**Example queries.** What regulated activities might expose a medical software vendor to privacy or quality-system duties? Which reviewed provisions changed between two dates? Which obligations share a control objective across industries? Which companies have evidence of the affected activity? What data is missing before an applicability conclusion? Every response must show its evidentiary boundary.

---

## 9. Product interfaces, security and operating model

**MVP user experience.** Evolve the existing offline HTML explorer into a read-only regulatory research interface. Provide filters for industry, authority, citation, instrument type, legal status, jurisdiction, date, and review state. A detail page shows original text, version timeline, qualified graph relationships, evidence links, and open review questions. A graph view must distinguish inferred and verified assertions and let users inspect their sources.

**Proposed API endpoints** (not implemented): `GET /v1/industries`, `/instruments`, `/provisions/{id}`, `/provisions/{id}/versions`, `/assertions`, `/changes`, `/sources/{id}`; `POST /v1/search` and `/v1/applicability/assess` (read-only assessment, no execution). Use pagination, explicit as-of date, status filters, response schemas, request IDs and stable citations. Add OpenAPI examples and negative tests. Gate review mutations behind authenticated roles and audit records.

**Security and governance.** Treat public legal sources and customer-specific data as separate trust domains. Use least privilege, tenant isolation, RBAC, TLS, encryption at rest, secrets management, access logs, dependency scanning, backup/restore and deletion policies. Do not ingest PHI, PII, confidential contracts, defense-controlled information or other sensitive customer data into the MVP. Before doing so, establish applicable legal and contractual requirements, data residency, authorization, retention and vendor review. Avoid claiming HIPAA, FedRAMP, CMMC or SOC 2 compliance without proper evidence and review.

**Human controls.** Separate extraction and review roles; preserve approval history. Add a correction/reporting mechanism and emergency unpublish path for erroneous assertions. No autonomous regulatory filings, control changes, legal conclusions or enforcement actions. Notify users of stale data, source outages or incomplete coverage. Keep generated recommendations advisory and qualified.

**Operational metrics.** Monitor source freshness, adapter failures, ingestion completeness, parser error rates, version conflicts, orphan edges, unreviewed backlog, citation coverage, retrieval quality, response latency and spend. Define service-level targets after measuring a pilot. Log source identifiers and trace IDs rather than sensitive client content. Test backups and restoration, not just backup creation.

---

## 10. Commercial strategy and roadmap

The graph is reusable infrastructure for regulated-industry products. Start with one customer problem rather than building a general-purpose compliance platform before validation. These are hypotheses, not validated market demand, financial projections or market prices.

| Product hypothesis | Candidate customer / value |
|---|---|
| Regulatory change intelligence | Compliance teams: relevant changes, effective dates, source-grounded summaries |
| Research and search | Consultants and analysts: cross-sector legal and technical discovery |
| Obligation/control mapping | Quality and security teams: reviewed requirements mapped to control objectives |
| Evidence readiness | Regulated organizations: evidence inventory and audit preparation, not certification |
| Intelligence API | Software vendors: structured versioned assertions and citations |
| Enterprise ontology services | Large firms: tailored semantic integration across business systems |

**Monetization experiments.** Earlier concepts include individual search subscriptions ($49–199/month), team monitoring ($199–999/month), and custom ontology projects ($15k–100k). Treat these strictly as proposed price discovery experiments. Interview potential buyers, assess workflow cost and incumbent tools, validate procurement requirements, then test willingness to pay. Avoid revenue forecasts until data exists.

| Phase | Delivery gate |
|---|---|
| 0. Baseline | Archive checksum, tests, audit and documented gaps |
| 1. Source foundation | Pilot corpus, immutable raw artifacts, parser, provenance, version comparison |
| 2. Semantic foundation | Canonical IDs, provision ontology, SHACL, candidate/approved workflow |
| 3. Sector enrichment | NAICS crosswalk, reviewed pilot obligations, applicability fixtures |
| 4. Graph and search | Neo4j integration, lexical retrieval, API, reproducible imports |
| 5. Intelligence | GraphRAG benchmark, temporal changes, reviewed impact assessments |
| 6. Product pilot | Explorer, change digest, security review, customer feedback |
| 7. Expansion | Company/enforcement data, additional industries and jurisdictions |

Prioritize evidence quality over node count. Do not expand to all regulations or countries before demonstrating reliable provision-level ingestion and review in the pilot. Revisit technology choices at each gate; document architecture decisions, costs and limitations.

---

## 11. Claude Code execution plan and acceptance criteria

**First implementation sprint: establish the reliable ingestion and versioning foundation.** Work in a local branch if the repository is under Git. Begin by reading the README, seed, builder, ontology, queries and tests. Run baseline tests; inspect generated outputs and document the actual state before changing anything.

1. Create `docs/BASELINE_AUDIT.md` with counts, existing semantics, risks and source coverage. Preserve the original release and its checksums. Document the fixed-count test issue before expanding datasets.
2. Design canonical source/document/provision/version/qualified-assertion models and ID strategy; record decisions in `docs/adr/`. Keep seed compatibility. Add JSON schema or equivalent typed validation and fixtures.
3. Build a small legal-text adapter with raw artifact hashing, a manifest, a deterministic XML parser and a version comparison. Start with local fixtures; confirm source endpoints and permissions before any live fetch. Record date semantics and text offsets; never invent missing dates.
4. Improve Federal Register staging with checkpoint/resume, explicit completeness status, retries and idempotency; use mocked tests. Keep unreviewed events separate from approved data. Add a reconciliation design for legal amendments.
5. Extend ontology and SHACL shapes; implement a small review queue or export for candidates. Create synthetic examples and negative cases. Do not turn candidate links into binding obligations automatically.
6. Update documentation and run the full test suite. Provide changed files, commands, results, limitations and next steps. Do not claim integration or legal validation unless performed and evidenced.

**Acceptance gates.** Baseline remains reproducible; no dangling IDs; deterministic outputs for identical inputs; duplicates and malformed input handled; raw file hash and provision citation traceable; changed text creates new version without erasing history; date filters behave as expected; missing facts yield unknown; unreviewed assertions never appear as approved; proposed rules not treated as effective law; tests distinguish inferred and verified edges. Live integrations must explicitly report success or failure and coverage.

**Known baseline gaps.** Label-based IDs; placeholder RDF namespace; generic graph predicates; part-level pointers rather than validated provisions; no effective-date history; no actual company or enforcement records; no legal review workflow; no state-level corpus; no live ingestion or Neo4j verification. The current builder drops and recreates SQLite tables: do not run it against production data. Fixed baseline counts should become fixture-specific tests before introducing dynamic datasets.

**Deliverables at end of each session:** short implementation summary, code and test changes, commands run and observed results, provenance/corpus changes, assumptions and remaining blockers, and prioritized next task. Do not report unfinished work as completed.

---

## 12. Instructions to Claude: start here

Copy the accompanying `CLAUDE.md` into the extracted repository root (merge with an existing file instead of overwriting it). Keep this full specification alongside it as `Regulatory_Intelligence_Claude_Handoff.md`. Provide Claude Code access to the repository and these two files. The following starter prompt establishes the assignment:

> Read CLAUDE.md, Regulatory_Intelligence_Claude_Handoff.md, and README.md. Inspect the existing Regulatory Intelligence Knowledge Graph repository. First run the baseline tests and produce a written architecture and data quality audit. Then implement the first sprint in small, tested changes: source manifests, immutable raw storage, stable provision IDs, temporal versioning and a fixture-driven legal text parser. Preserve the original seed and existing exports. Do not infer legal applicability or publish unreviewed obligations. Use official source documentation when implementing live adapters. Report actual results, unresolved assumptions, and the next implementation step. Do not deploy, purchase services, or perform destructive migrations without explicit permission.

**Research questions for Claude to maintain:** Which official source should govern each document class? How are amendments and delayed compliance dates reconciled? How should canonical identifiers survive renames, renumbering and agency changes? What is the smallest expert-reviewed gold dataset for the pilot? Which standards can be indexed legally? How will graph and search indexes be regenerated from a versioned canonical store? What evidence is required before a company-specific applicability assessment can be reviewed?

**Definition of done for the initial pilot:** A reproducible, documented pipeline ingests a bounded set of official provision versions, records original text and hashes, creates qualified candidate assertions, validates ontology shapes, supports temporal queries, and returns citations in a read-only research interface. Review status is visible and enforced. A small test corpus demonstrates positive, negative, uncertain and exception cases; all claimed integrations have observed test results. An approved pilot is not equivalent to full legal coverage or certification.

**Source and decision note.** This handoff is grounded in the supplied v0.1 ZIP, README, seed, code, ontology, data summary and local test results. It extends the prior platform proposal with engineering recommendations and acceptance criteria; external URLs are research starting points copied or identified for future verification. No live legal research, endpoint validation, production deployment, or independent legal review was conducted for this document. All proposed architecture choices and pilot priorities remain adjustable. The repository archive remains unchanged.
