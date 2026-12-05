# Baseline audit — RegKG v0.1

Audit date: 2026-12-03. Scope: architecture and data quality of the v0.1 seed, as the starting point for the first sprint.

## 1. What was actually supplied

The handoff describes an archive, `regulatory-intelligence-kg.zip`, containing the seed, scripts, ontology, queries and exports. **That archive was not supplied.** The repository was empty (no commits), and the inputs were five files:

| File | SHA-256 | Kept at |
|---|---|---|
| `explorer.html` | `40966808…264177` | `docs/handoff/explorer_v0.1.html` |
| `README.md` | `5dd4581b…7c2f0d` | `docs/handoff/README_v0.1.md` |
| `CLAUDE.md` | `93cd97ec…443c1193` | merged into `CLAUDE.md` |
| `Regulatory_Intelligence_Claude_Handoff.md` | `eebaae45…a9ffc6d5` | repository root |
| `Regulatory_Intelligence_Claude_Handoff.docx` | `28c23611…2b8434070` | `docs/handoff/` |

Full hashes are in `docs/handoff/SHA256SUMS.txt`. The archive's own checksum cannot be recorded because the archive was never seen.

Consequences:

- The original `seed.psv`, `build.py`, `make_explorer.py`, `query.py`, `fetch_federal_register.py`, `test.py`, `schema.ttl`, the query files and `sources.csv` were **not available**. The versions in this repository are a reconstruction written to match the documented behaviour.
- "All three tests passed" in the handoff could not be re-observed against the original code. The reconstructed `scripts/test.py` has three tests covering the same ground, and they pass.

## 2. How the baseline was reconstructed, and how faithful it is

`explorer.html` embeds all 59 industry–instrument rows, with twelve fields each. `data/seed.psv` was written from those rows, in the same order.

| Check | Result |
|---|---|
| `scripts/make_explorer.py` regenerates `explorer.html` | **byte-identical** to the supplied file (same SHA-256) until the twenty-second session; since then identical except for the page title, renamed on purpose (ADR 0023). `docs/handoff/explorer_v0.1.html` is the supplied file, unchanged |
| Industry categories | 45 — matches the handoff |
| Oversight / standards bodies | 34 — matches |
| Instruments | 57 — matches |
| Industry–instrument mappings | 59 — matches |
| Obligation summaries / risks / evidence examples | 57 / 40 / 55 — matches |
| Jurisdictions | 1 — matches |
| Six of seven predicate counts | 59 / 57 / 59 / 57 / 57 / 57 — match |
| Source nodes | **69, not 72** |
| `HAS_SOURCE` edges | **57, not 63** |
| Nodes / edges | **358 / 403, not 361 / 409** |

The whole shortfall is in sources: 3 Source nodes and 6 `HAS_SOURCE` edges. The seed rows carry one source URL per mapping (56 distinct URLs); the original evidently had a few instruments with more than one source link and a 16-entry `sources.csv`. The reconstructed `sources.csv` has the 13 sources the handoff lists in §6. The missing three entries and six links were not invented to make the numbers match.

Other reconstruction choices that may differ from the original:

- **Seed columns.** The handoff lists ten seed columns. The reconstructed seed has twelve: it also carries `source_url` and `review_status`, because how the original builder derived them is unknown.
- **Legacy identifiers.** The handoff says IDs are "label-derived SHA-256". The exact recipe is unknown, so the reconstructed IDs (`inst_<12 hex>` etc.) will not equal the original ones. Anything that stored original v0.1 IDs cannot be joined to this graph without the original archive.
- **Authority roles.** NIST, NERC and PCAOB are labelled `standards_developer`, GSA `program_administrator`, everything else `oversight_organization`. This is a reconstruction of the three roles the handoff names, not the original assignment.
- **Export layouts** (CSV columns, JSON shape, Turtle, SQLite schema) follow the handoff's description but are not the original layouts.

If the archive turns up, diff it against this reconstruction before doing anything else; `tests/fixtures/baseline/v0.1_expected.json` records the documented counts so the gap stays visible.

## 3. Existing semantics

Eight classes have instances: Industry, Authority, Instrument, ObligationSummary, Risk, EvidenceExample, Jurisdiction, Source. Seven predicates connect them, all written as reified statements carrying a scope and a review status:

| Predicate | Count | Status carried | Meaning |
|---|---:|---|---|
| `POTENTIALLY_SUBJECT_TO` | 59 | seed status | industry may be in scope, subject to the stated conditions |
| `OVERSEES_OR_PUBLISHES` | 57 | seed status | oversight or publication role |
| `HAS_SUMMARY` | 59 | seed status | instrument → curated summary, one per mapping |
| `ADDRESSES_RISK` | 57 | `analyst_inference` | suggested association |
| `SUGGESTED_EVIDENCE` | 57 | `analyst_inference` | suggested evidence |
| `IN_JURISDICTION` | 57 | seed status | instrument's jurisdiction |
| `HAS_SOURCE` | 57 | seed status | instrument → source link |

Review status across the 59 mappings: 49 `part_level_pointer_unverified`, 10 `source_family_checked` (9 distinct instruments). Nothing in the seed is reviewed or approved at provision level, and the tests assert that.

## 4. Data quality findings

1. **No provision-level content.** Every reference is at part level or coarser ("21 CFR 820", "NERC CIP", "FedRAMP"). There is no legal text, no section, no date.
2. **Instrument identity is by label.** "HIPAA Security Rule" and "HIPAA Privacy Rule" both point at `45 CFR 164`; the reference is not a key, and the label is the only thing separating them. A rename would silently create a new node.
3. **Six of 57 instruments have no CFR citation** (NERC CIP, PCAOB AS, DFARS 252.204-7012, FedRAMP, NIST SP 800-53, state conduct rules). The citation resolver abstains on them rather than guessing.
4. **One jurisdiction for everything.** "State professional conduct rules" (kind `state_rule_family`, authority "State bars") is filed under the single "United States" jurisdiction. That is a modelling error waiting for the jurisdiction model.
5. **`kind` mixes legal force and document type.** `regulation`, `mandatory_standard`, `voluntary_framework`, `contract_clause`, `government_program`, `state_rule_family` — the binding mechanism is implied, not recorded.
6. **NAICS hints are free text of mixed depth** (2 to 6 digits, 43 distinct values for 45 industries), with no vintage.
7. **Several mappings are deliberately loose**, and say so in their scope text (e.g. Artificial intelligence → 16 CFR 314 "not a general AI law"). The scope column is doing real work and must travel with the edge; in every export it does.
8. **One source URL is likely unstable**: the FedRAMP link contains a dated path (`/2026/authority/m-24-15/scope/`). None of the 56 URLs was checked for liveness in this audit.
9. **The explorer shows review status** but has no way to filter by it or by instrument kind.

## 5. Risks carried by the v0.1 design

| Risk | Where | Handling in this sprint |
|---|---|---|
| Fixed-count tests break as soon as the dataset grows | original `test.py` (per handoff) | Exact counts are now asserted only while `seed.psv` matches a pinned hash; otherwise structural invariants apply |
| Builder drops and recreates SQLite | `scripts/build.py` | Kept for the seed only; the canonical store (`src/regkg/store.py`) is separate, append-only and never dropped |
| Label-hash identifiers | seed IDs | Canonical IDs plus a legacy map (`data/canonical/`), ADR 0002 |
| Placeholder namespace `https://example.org/regkg/` | all RDF | Unchanged; must be replaced before any linked-data publication |
| Generic `Entity` / `ASSERTION` Neo4j model, never run | `queries/neo4j.cypher` | Unchanged and still unverified |
| Fetcher without resume or completeness check | original fetcher (per handoff) | Replaced by a resumable stager with an independent completeness check |

## 6. Source coverage

| Source | State after this sprint |
|---|---|
| Curated seed | 59 mappings, part-level pointers only |
| eCFR | Adapter and parser implemented. Tested on synthetic fixtures; exercised once against the live API (see the session report). No corpus is committed |
| Federal Register | Stager implemented and tested against a simulated API; live health check only |
| GovInfo, Regulations.gov, Congress.gov, NAICS, QuantGov, CISA, EDGAR, ECHO, FDA, NIST, FedRAMP | Catalogued in `data/sources.csv`; not ingested |

## 7. Commands run for this audit

```bash
python scripts/build.py
python scripts/make_explorer.py
sed 's#<title>Regulatory Intelligence Knowledge Graph</title>#<title>Applied Insight | Regulatory Intelligence</title>#' explorer.html | cmp - docs/handoff/explorer_v0.1.html
python scripts/test.py
python scripts/query.py --industry Healthcare
python scripts/query.py --authority FDA
```

Observed: the build prints 358 nodes / 403 edges; `cmp` reports no difference; `test.py` runs 3 tests, all OK; the queries return 3 and 8 mappings.
