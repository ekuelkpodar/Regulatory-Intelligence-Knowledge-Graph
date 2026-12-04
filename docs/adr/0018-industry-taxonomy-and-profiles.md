# ADR 0018 — Industry taxonomy 2.0: fifty profiles as discovery scopes

Status: accepted for the eighteenth session (2026-12-04).

## Context

The seed has 45 industry labels, each tied to one or two instruments by a summary nobody reviewed. The expansion brief names 50 industries with authorities, CFR targets, themes and data sources, and asks for one shared infrastructure with configurable industry modules, not 50 applications. The seed and its exports are a frozen baseline and may not change.

Two things could go wrong at once. An industry list invites the reading "this law applies to that industry", which the project forbids. And a second list beside the seed invites silent renaming, after which old identifiers resolve to nothing.

## Decision

**A profile is a discovery scope.** `config/industries/<id>.json` says where to look for an industry: candidate CFR parts, authorities, themes, facts an assessment would need, NAICS candidates. It never says a provision applies. Nothing in the catalog is read by the applicability engine, and no code turns a profile into an assertion. The chain the brief describes stays three separate steps: a candidate target in a profile; a reviewed statement that a provision is relevant to an industry (a crosswalk assertion, not built); and applicability to a subject, which needs facts about that subject.

**New identifiers in a new namespace.** A profile is `regkg:industry-profile/us/<id>`. The seed's `regkg:industry/us/<slug>` identifiers are untouched and cannot collide with it. The 50 IDs are fixed by a test; renaming one is a breaking change to make on purpose.

**Old labels resolve through an explicit alias file.** `config/aliases.json` maps each of the 45 seed labels and seed registry IDs to exactly one profile, with a relation (`same_label` for 31, `relabelled` for 14) and the status `unreviewed`. A label may not resolve to two profiles or shadow a current name. Five profiles are new and have no alias. `split` and `merged` exist as relations and are unused.

**Everything is marked as what it is.** Every target has status `candidate` and no verification date; `verified` requires a date and a date requires `verified`. Every NAICS candidate has fit `unreviewed`; the loader refuses a stated fit on an unreviewed candidate, a code that is not in the loaded vintage, and a vintage that is not loaded. Existence of a code is checked by software; whether it fits the industry is a person's judgement and is recorded separately.

**A target is one CFR part.** Ranges ("21 CFR 800–898"), chapters, statutes, single sections and state law go under `unresolved_targets` with the brief's own words and a kind. They are counted and shown, never planned and never counted as covered. Resolving one is a person's edit.

**The loader fails closed.** Unknown or missing keys, an address or a credential-like key in a profile, an unknown source or authority, duplicate targets, rank gaps, duplicate names and any disagreement between a profile and the alias file refuse the whole catalog with every problem listed. JSON Schemas for a profile and for the source registry are published under `src/regkg/schemas/`; the loader checks what a schema cannot (cross-file references).

**Configuration is data, not code.** Adding an industry is a JSON file and a line in `taxonomy.json`. No module per industry exists and none should.

## What this does not decide

- The grouping into ten ecosystems is the author's proposal for navigation. No reviewer has seen it.
- Seven NAICS codes for the five new industries were proposed here (two from the brief, five by the author) and verified only to exist.
- 36 targets are unresolved, and one profile (cosmetics) has no part-level target at all.
- The relevance crosswalk (provision ↔ industry, reviewed, with evidence) has no predicate, shape or table yet. It should be a qualified assertion like any other, with its own predicate and a rule that an industry code alone can never ground it. That needs its own ADR before anything is built.
- State, tribal, territorial and local law: every profile lists them as not covered. Six profiles are flagged `state_primary` because the brief itself says their law is mostly not federal.

## Consequences

The seed, its exports and the legacy explorer are byte-for-byte unchanged. A reader of the catalog sees 195 candidate targets and no claim about any of them. The cost is that the catalog is exactly as good as the brief it was typed from, and says so.
