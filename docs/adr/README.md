# Architecture decision records

| ADR | Decision |
|---|---|
| [0001](0001-canonical-records-and-layers.md) | Canonical records and the raw → normalized → candidate → approved layers |
| [0002](0002-canonical-identifiers.md) | Identifier strategy and the legacy ID map |
| [0003](0003-temporal-model.md) | Observations, versions and separately sourced dates |
| [0004](0004-qualified-assertions-and-review.md) | Assertion nodes, review state machine, enforcement in three places |
| [0005](0005-raw-storage-and-manifest.md) | Content-addressed raw store and manifest |
| [0006](0006-dependencies-and-stack.md) | Standard library core, optional semantic stack, what is deferred |
| [0007](0007-change-events-and-link-proposals.md) | Change events, amendment pointers as notes, link proposals that select nothing |
| [0008](0008-candidates-and-projections.md) | Pattern-matched candidates, review commands, search / graph / API as projections |
| [0009](0009-retrieval-and-impact.md) | Evidence-only retrieval with abstention, cross-references, self-supervised baseline, draft impact reports |
| [0010](0010-api-tokens-and-explorer.md) | API tokens with reader and reviewer roles, reviewer-only queue, offline explorer, range and internal references |
| [0011](0011-naics-reference.md) | NAICS 2022 as hash-checked reference data; existence check of seed hints; no link from codes to provisions |
| [0012](0012-observation-notes-and-parser-upgrades.md) | Source notes kept per observation; a logged note change named as one; parser upgrades applied by rebuild while nothing is reviewed |
| [0013](0013-parser-upgrades-in-place.md) | A newer parser's paragraph structure is recorded beside the old one; text changes are refused in place; affected assertions are listed, never rewritten |
| [0014](0014-federal-register-text-from-govinfo.md) | Federal Register document text from GovInfo, checked against its document number; passages located by offset and not interpreted; a link packet for reviewers |
| [0015](0015-document-evidence-and-amendment-links.md) | Claims about an amending document (AMENDS, effective and compliance dates) quote that document from the raw store; evidence is part of the claim and re-checked at approval; a person's reading, reviewed like any other |
| [0016](0016-link-answers-event-keys-and-action-lines.md) | Approved links and dates are read into as-of answers, never copied; change events are named by a key that survives a rebuild; a document's own ACTION line is kept with the claim and pointed out when it is not a final rule |
| [0017](0017-review-ledger.md) | A review ledger backs up assertions, evidence and review history; a restore recomputes everything it can and trusts nothing else; the digest is not a signature |
| [0018](0018-industry-taxonomy-and-profiles.md) | Fifty industry profiles as discovery scopes in a new identifier namespace; seed labels resolve through explicit aliases; every target and NAICS pairing is a candidate; the loader fails closed |
| [0019](0019-source-registry.md) | A source registry that separates leads from implemented adapters; rights and rate limits stay unverified until read; no credential is stored |
| [0020](0020-plan-job-keys-and-coverage.md) | Dry-run plans with one job per law source, keyed by source, target, scope and adapter version; coverage with a stated denominator, nulls for unknowns and maturity that stops where people are needed |
| [0021](0021-images-appendices-and-one-store.md) | Images marked in the text instead of dropped; appendices as unstructured provisions of their own kind; a guarded table-rebuild migration; one store for all parts, rebuilt from raw with no network |
| [0022](0022-scripts-and-instruction-marks.md) | Superscripts and subscripts written apart from the text beside them (parser 1.4.0, store rebuilt); amendatory instructions found by their printed form, not by one opening sentence (locator 1.2.0) |
| [0023](0023-seed-explorer-title.md) | The seed explorer's page title renamed; the supplied files stay untouched and the test proves the title is the only difference |
| [0024](0024-site-of-pages-and-current-text.md) | The public explorer is a home page and one page per part, served from a key-value store; a part whose whole change log predates the source's history is taken at the title's current date |
| [0025](0025-part-headings-and-title-names.md) | A part's heading is kept verbatim per observation and a title's name comes from the held list of titles; both are shown as written and neither makes a version |
| [0026](0026-explorer-page-in-react.md) | The explorer page's script is React components bundled with React into the one self-contained file; the bundle is committed and checked against its source |

Each record states its status and the session that accepted it. All are meant to be revisited at each roadmap gate.
