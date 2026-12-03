# Applied Insight — Regulatory Intelligence Knowledge Graph v0.1

US-focused research prototype, 2026-12-03. 45 industry categories, 34 oversight/standards bodies, 57 instruments and 59 industry–instrument mappings. Categories overlap and are not official NAICS sectors; NAICS hints are approximate, not a complete crosswalk.

## Start

Open `explorer.html` in a browser (offline filtering; source links need internet). Or use Python 3.9+ standard library:

```sh
python scripts/query.py --industry Healthcare
python scripts/query.py --authority FDA
python scripts/query.py --risk 'Money laundering'
python scripts/build.py
python scripts/make_explorer.py
```

SQLite: `data/regulatory_kg.sqlite`, `queries/examples.sql`. CSV and JSON exports are in `data/`; RDF/Turtle includes reified statements, with a sample SPARQL query and starter OWL ontology. Neo4j: copy the two CSVs to your configured import directory, then use `queries/neo4j.cypher`. The Neo4j import was not run against a live Neo4j instance. The namespace `example.org` is a placeholder; replace it before publishing linked data. The graph's `POTENTIALLY_SUBJECT_TO` relation deliberately does not assert unconditional applicability.

## Provenance and limitations

`source_family_checked` indicates the relevant rule family or program was checked against official pages, not that every provision or summary was legally validated. `part_level_pointer_unverified` means a reference is a curated candidate and its exact applicability and current text require review. Risks and evidence are analyst suggestions, not universally required controls. There are no verified section-level obligations, individual company records, enforcement events, state-specific rules, EU laws, or regulatory restriction scores in the seed. No industry rank is asserted. Publication and effective dates and amendment history are not populated for the curated seed. Do not use this as a determination of compliance or as legal advice. An instrument may have different obligations for different actors, exceptions and dates.

## Expansion pipeline

```sh
python scripts/fetch_federal_register.py --start 2026-11-01 --end 2026-11-30 --max-pages 30
```

This fetcher stages Federal Register publication metadata only. It does not ingest the full legal text, infer industry mappings, or modify the curated graph. It requires internet; the live API call was not executed in the build environment. Use GovInfo bulk eCFR XML for full text, the Federal Register API for changes, Regulations.gov for dockets, NAICS for classifications, and QuantGov for empirical regulatory intensity. See `data/sources.csv`. Preserve publication vs effective date, amendment links, retrieval date, source hash, and exact provision reference. Mark proposed rules as nonbinding unless separately confirmed effective. Add section-level evidence and qualified review before publication. Use a versioned graph with an append-only change log; never overwrite prior legal states.

## Product roadmap

1. Ingest eCFR XML with title/chapter/part/section hierarchy, Federal Register events and exact legal references. Store raw objects and hashes; deduplicate by stable IDs and versions.
2. Add NAICS hierarchy, RegData relevance probabilities and restriction counts with dataset vintage; don't treat restriction count as compliance cost or legal applicability.
3. Extend ontology with Company, LegalProvision, InstrumentVersion, ApplicabilityCondition, Control, EnforcementAction and Technology. Link companies using verified identifiers and activities (SEC EDGAR, sector-specific registries); ingest EPA ECHO and FDA records. Keep factual claims separate from inferred links.
4. Extract atomic duties with actor, modality, action, object, condition, exception, deadline and source span; require human review. Record effective dates and jurisdiction. Use SHACL constraints and a legal review queue before any actionable output.
5. Deploy Neo4j or RDF store, PostgreSQL for review workflow, object storage for legal text, and a search index. Add read-only RAG and graph traversal with source citations; no autonomous compliance decisions.
6. Build a regulatory change dashboard, obligation-to-control mapping, evidence catalog and alerts with explicit applicability checks. Initial market candidates: medical devices, healthcare software, defense suppliers and electric utilities.

## Validation

The build checks SQLite integrity and foreign keys; `scripts/test.py` checks counts, unique identifiers, references and the staged fetcher using a simulated API response. All exports are generated from `data/seed.psv`.
