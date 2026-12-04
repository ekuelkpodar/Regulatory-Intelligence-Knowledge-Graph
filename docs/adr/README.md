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

Each record states its status and the session that accepted it. All are meant to be revisited at each roadmap gate.
