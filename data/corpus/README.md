# Pilot corpus records

Five files per CFR part (eight parts: 801, 803, 806, 807, 812, 820, 821, 830). Neither contains regulation text.

| File | What it is |
|---|---|
| `us-cfr-t21-pt803.manifest.json`, `us-cfr-t21-pt820.manifest.json` | The eCFR change log rows for the part, every snapshot fetched because of them (URL, retrieval time, SHA-256, byte length, parser version), the dates the eCFR would not serve, and every section version with the artifacts it was observed in |
| `us-cfr-t21-pt803.links.json`, `us-cfr-t21-pt820.links.json` | For each amendment date: the Federal Register final rules that might explain the change, why each is listed, and a comparison of the change log with the text that actually changed |

| `us-cfr-t21-pt803.candidates.json`, `us-cfr-t21-pt820.candidates.json` | Pattern-matched candidate obligations and exceptions: assertion ID, paragraph, matched phrase, version ID and character offsets. No text, and none reviewed |

| `us-cfr-t21-pt803.retrieval-baseline.json`, `us-cfr-t21-pt820.retrieval-baseline.json` | Heading-to-text retrieval baseline: per section, the rank at which it was found; metrics. No query text |
| `us-cfr-t21-pt820.impact-2026-02-04.json` | Draft impact report for the part 820 rewrite: sections and paragraphs that changed, and the candidates that quoted the earlier text. No text |

Generated on 2026-12-03 by `python -m regkg build-corpus`, `write-manifest` and `propose-links` (see the top-level README). The text itself is in the local raw store under the git-ignored `var/`; `verify-corpus` checks a local store against a manifest.

## How to read them

- The eCFR is an editorial compilation, not an official edition of the CFR.
- `snapshot_date`, `first_observed` and `last_observed` are dates on which the eCFR was asked what it showed. `amendment_date` and `issue_date` are the eCFR's own. None of them is a legal effective date.
- Everything is `staged`. Nobody has reviewed any of it.
- A link proposal lists candidates. It never selects one, including when there is exactly one. A confirmed link is a separate record made by a person with `propose-link` and approved by others (ADR 0015). None exists: no file here records one.
- `effective_on_as_published` is copied from the Federal Register API. It is not used to decide what is in force.

## What was observed

| | Part 803 | Part 820 |
|---|---|---|
| Change-log rows | 36 | 73 |
| Amendment dates | 5 | 5 |
| Snapshots held | 8 | 8 |
| Dates the eCFR did not serve (HTTP 404) | 2016-12-29, 2016-12-30 | 2016-12-29, 2016-12-30 |
| Sections / section versions | 26 / 32 | 35 / 41 |
| Parser warnings | 0 | 1 (reserved range §§ 820.20-820.30 skipped) |
| Final rules staged for the part, 2016-01-01 to 2026-12-03 | 6 (matches the API's own count) | 4 (matches) |

Link proposals for the changes after the start of the log, ±7 days:

| Amendment date | Part | Rows | Candidates by published effective date | All candidates, with basis |
|---|---|---|---|---|
| 2020-04-02 | 803 | 4 | one | 2020-06354 (effective date, publication date) |
| 2023-03-21 | 803 | 1 | one | 2023-05657 (effective date, publication date) |
| 2025-12-04 | 803 | 1 | none | 2025-21955 (publication date, eCFR pointer) — pointer added to § 803.18; text unchanged |
| 2026-02-02 | 803 | 1 | one | 2025-21955 (effective date, eCFR pointer) |
| 2020-04-02 | 820 | 1 | one | 2020-06354 (effective date, publication date) |
| 2024-10-15 | 820 | 1 | none | 2024-23701 (publication date, eCFR pointer), 2024-01709 (eCFR pointer) — pointer added to § 820.3; text unchanged |
| 2026-02-02 | 820 | 1 | two | 2024-01709, 2024-23701 (effective date, eCFR pointer) |
| 2026-02-04 | 820 | 37 | two | 2024-01709, 2024-23701 (effective date, eCFR pointer) |

On all eight dates the sections named by the change log are exactly the sections whose text or amendment pointer differs between the day before and that date. The two start-of-log dates cannot be compared because the eCFR did not serve them.

## Follow-up documents and proposed rules

Staged again on 2026-12-03 with page ranges and with proposed rules included (two requests per part).

| | Part 803 | Part 820 |
|---|---|---|
| Documents staged (rules / proposed rules) | 9 (6 / 3) | 7 (4 / 3) |
| Final rules with a later document on the same docket or RIN | 1 | 1 |
| Link candidates carrying a warning | 0 | 1 (2024-01709, followed by 2024-23701 "Final rule; correction.") |
| Change in which candidates are proposed, compared with first-page matching | none | none |

The part 803 rule with a later document is 2018-17770 (an order granting an alternative), followed by 2024-19414 (an order modifying it). It is not a candidate for any change, so no proposal carries its warning. Part 803 also has an open proposed rule, 2026-08826, listed as a proposal only.

A later document is listed because it shares identifiers, not because anyone confirmed what it does. Only documents staged under the same part can be found.

## Candidates

| | Part 803 (as shown 2026-02-02) | Part 820 (as shown 2026-02-04) |
|---|---|---|
| Sections read / paragraphs | 26 / 373 | 8 / 66 |
| Candidates | 87 | 23 |
| — obligation / prohibition / exception | 73 / 1 / 13 | 18 / 0 / 5 |
| Paragraphs skipped for having no stable ID | 9 | 17 |

A candidate means a paragraph contains "must", "shall", "required to", a negated form, or an exempting phrase. It is not a finding that a duty exists or applies to anyone. Duties stated without those phrases, such as items in a list under "you must … as follows:", are not listed.

## Retrieval baseline

Each section's heading was used as a query against paragraph text (headings are not in the index) and the section's rank recorded.

| | Part 803 | Part 820 |
|---|---|---|
| Headings used | 26 | 8 |
| Right section ranked first | 14 (0.538) | 5 (0.625) |
| In the top three / top five | 0.731 / 0.769 | 0.625 / 0.625 |
| Mean reciprocal rank | 0.644 | 0.625 |
| Not found in the top ten paragraphs | 5 | 3 |
| Queries the default rule would abstain on | 1 | 3 |
| Change when cited sections are appended | none | none |

This measures whether a section's own text can be found from its heading. Part 803's headings are questions; part 820's are short labels such as "Scope", which is why three find nothing. It is not a relevance judgement by a person and says nothing about how well legal questions would be answered.

## Draft impact report: part 820, 2026-02-03 to 2026-02-04

Candidates were generated on the text as shown on 2026-02-03 (104) and compared with 2026-02-04.

| | |
|---|---|
| Sections added / removed / changed | 4 / 27 / 4 |
| Candidates on a removed section | 90 |
| Candidates whose paragraph was removed | 7 |
| Candidates whose paragraph text changed | 7 |
| Candidates whose paragraph reads the same | 0 |
| Possible causes listed (unreviewed) | 2024-01709, 2024-23701 |

All 104 are flagged for re-review. The report draws no legal conclusion.

## Internal references

The latest text of the two parts has 11 references of the form "paragraph (x) of this section". All 11 resolve to a parsed paragraph. The text has no section ranges ("§§ A through B").

## Part 807 (added in the eighth session)

Establishment registration, device listing and premarket notification. Chosen because it is the device-specific part that the text of parts 803 and 820 cites most without it being in the corpus. Files: `us-cfr-t21-pt807.*` (manifest, links, candidates, retrieval baseline).

| | Part 807 |
|---|---|
| Change-log rows / amendment dates | 36 / 8 |
| Snapshots held | 14 (2018-02-20 to 2024-03-15) |
| Dates the eCFR did not serve (HTTP 404) | 2016-12-29, 2016-12-30 |
| Sections / section versions | 24 / 32 |
| Parser warnings; versions with unreliable hierarchy | 0; 0 |
| Documents staged (rules / proposed rules), complete | 8 (5 / 3) |
| Changes after the log start | 7 |
| Change log agrees with the text on every comparable date | yes (7 of 7) |
| Exactly one candidate by effective date / by any basis | 3 / 7 |
| Final rules with a later document on the same docket or RIN | 0 |
| Candidates (obligation / exception / prohibition) | 90 (56 / 30 / 4), from 239 paragraphs; 9 paragraphs had no ID |
| Heading-to-text baseline, 24 headings | first: 7 (0.292); top three 0.583; top five 0.667; MRR 0.451; 5 not found; 2 abstentions |
| With cited sections appended | MRR 0.454; 4 not found. The first measurable effect of expansion, and a small one |

No request returned HTTP 403 during this build (14 snapshot requests).

### The eCFR showed amended text before its effective date, then took it back

§ 807.87 was observed in this order:

| Snapshot dates | Text |
|---|---|
| 2018-02-20 | earlier text |
| 2018-02-21 to 2018-10-31 | amended text (adds a paragraph on clinical data) |
| 2018-11-01 to 2019-02-20 | earlier text again |
| 2019-02-21 to 2024-03-14 | amended text |

The Federal Register final rule 2018-03244 was published on 2018-02-21 with a published effective date of 2019-02-21. So the eCFR's point-in-time view shows the amendment from the day of publication, removes it on 2018-11-01, and shows it again on the published effective date. Nobody has reviewed which of those dates the amendment legally took effect. It is the clearest case so far of why a snapshot date is recorded as an observation and not as an effective date.

### Across the three parts

| | |
|---|---|
| Sections / section versions | 85 / 105 |
| Paragraphs in the search index | 1,078 |
| Candidates on current text | 200 (87 + 90 + 23). None reviewed |
| Distinct cross-references in current text | 128: 79 to provisions in the corpus, 49 outside |
| Internal "paragraph (x) of this section" references | 44, all resolve; 2 point at a paragraph that exists only as a container for its sub-paragraphs |
| Graph export | 338 nodes, 414 relationships; loaded into Neo4j 5 community, counts matched |

## Parts 801, 806, 812, 821 and 830 (added in the ninth session)

Labeling (801), reports of corrections and removals (806), investigational device exemptions (812), tracking (821) and unique device identification (830). Each was built with one command, `add-part --title 21 --part N --live`, and each run completed on the first attempt. Files: `us-cfr-t21-pt{801,806,812,821,830}.*`.

| | 801 | 806 | 812 | 821 | 830 |
|---|---|---|---|---|---|
| Change-log rows / amendment dates | 85 / 15 | 11 / 2 | 60 / 12 | 14 / 3 | 31 / 3 |
| Snapshots held | 28 | 2 | 22 | 4 | 4 |
| Sections / section versions | 40 / 48 | 6 / 7 | 33 / 45 | 10 / 12 | 20 / 23 |
| Sections whose paragraph hierarchy is marked unreliable | §§ 801.3, 801.62 | none | §§ 812.35, 812.36 | none | § 830.3 |
| Documents staged (of which proposed rules), complete | 18 (3) | 2 (0) | 13 (7) | 3 (0) | 3 (0) |
| Changes after the log start | 14 | 1 | 11 | 2 | 2 |
| Exactly one candidate by effective date | 9 | 1 | 5 | 2 | 1 |
| No candidate by effective date | 5 | 0 | 6 | 0 | 1 |
| Exactly one candidate by effective or publication date | 0 (14 have several) | 1 | 11 | 2 | 1 |
| Change log agrees with the text on every comparable date | no: 2017-06-07 | yes | yes | yes | yes |
| Candidates (obligation / exception / prohibition) | 143 (105 / 34 / 4) | 15 (10 / 5 / 0) | 106 (73 / 24 / 9) | 38 (20 / 17 / 1) | 28 (22 / 4 / 2) |
| Paragraphs with no ID, so no candidate | 33 | 2 | 9 | 3 | 6 |
| Heading-to-text baseline: headings; ranked first; MRR; not found | 38; 0.684; 0.778; 3 | 6; 0.5; 0.556; 2 | 33; 0.364; 0.453; 12 | 10; 0.2; 0.275; 6 | 20; 0.25; 0.456; 3 |

For every part the eCFR did not serve 2016-12-29 and 2016-12-30 (HTTP 404), so the first log date is not comparable. No request returned HTTP 403 in these builds (75 eCFR requests).

### What these parts showed

- **Part 801 has a rule that was delayed five times.** Final rule 2016-31950 is followed on its docket by 2017-02485, 2017-05526, 2017-10036, 2018-00555 and 2018-05347, each with "delay" in its action line, and by 2020-20437 and 2021-15980. 2018-00550 is followed by 2020-14082 and 2022-15828. Every link candidate for those rules carries the follow-up warning. Nobody has read the documents; the listing does not say what each one did.
- **Part 801 link proposals are ambiguous on the wider basis.** Matching on effective date gives one candidate for 9 of 14 changes and none for 5. Matching on effective or publication date gives several for all 14, because the delay documents were published close together. The narrower basis is the more useful one here; neither is a link.
- **One log row with no text change.** The change log lists § 801.55 on 2017-06-07. The section text is identical on 2017-06-06 and 2017-06-07. The raw XML differs only in the source note under the section, which gained "80 FR 18093, Apr. 3, 2015". Source notes are stored once per version, as first seen, so this change to a note is visible in the raw files and not in the canonical store.
- **Sections that open with definitions or numbered lists defeat the paragraph parser** (§§ 801.3, 801.62, 812.35, 812.36, 830.3): the first designator is "(1)" with no "(a)" before it, or a numbered list follows a lettered paragraph. The parser keeps the text unstructured and marks the hierarchy unreliable, so those sections get no candidates and their internal references are reported as unknown. Their text, hash and search entry are unaffected.
- **Shortened designators.** § 801.422 writes "paragraphs (c)(1) through (4)" and "(c)(2)(i)(B) through (D) and (c)(2)(ii), (iv), (vii), and (viii)". §§ 812.28 and 812.2 do the same. The reference check first read "(4)" as a top-level paragraph and reported 17 references as unresolved (9 in § 812.28, 7 in § 801.422, 1 in § 812.2). They are now completed from the designator before them; all 17 resolve.

### Across the eight parts

| | |
|---|---|
| Sections / section versions | 194 / 240 |
| Snapshots held | 90 |
| Changes after the log start | 45 |
| Paragraphs in the search index | 2,493 |
| Candidates on current text | 530. None reviewed |
| Cross-reference edges in the graph | 208 between provisions in the corpus; 123 citations to provisions outside it |
| Parts outside the corpus cited most | 21 CFR 1271 (22), 56 (16), 20 (12), 50 (12), 54 (6), 11 (6), 809 (5), 16 (5), 814 (4) |
| Internal "paragraph (x) of this section" references | 219: 200 resolve (6 as a container), 19 unknown because the hierarchy is unreliable, none unresolved |
| Graph export | 788 nodes, 988 relationships; loaded into Neo4j 5 community, counts matched |

The local store holds 634 candidates, not 530: 104 were extracted from the part 820 text that the 2026 rewrite replaced. The committed candidate files list current text only.

No device part of Title 21 has an appendix (checked against the eCFR structure for 2026-11-30; only parts 101 and 201 do), so appendix parsing is not needed for this pilot.

## Tenth session: source notes, run-in headings, and what the baseline is measured against

**Source notes are now kept per observation** (`observation_notes`, migration 0003). The § 801.55 row above is explained in the store itself: `us-cfr-t21-pt801.links.json` lists it under `in_log_with_only_a_note_change` and the 2017-06-07 comparison now reads `agrees`. With that, the change log agrees with the ingested text on every comparable date in all eight parts. The local store holds 1,981 notes over 90 snapshots (1,673 citation notes, 120 notes, 90 authority, 90 source notes, 8 effective-date notes).

**Parser 1.2.0 reads a heading that runs into the next level**: "(a) *Changes in investigational plan*—(1) *Changes requiring prior approval.*" and "(k) *Examples:* (1) …". Four section versions gained their paragraph structure (§ 801.62, § 812.36 and both versions of § 812.35). No text, hash or version ID changed; `verify-corpus` passes for all eight manifests against a store rebuilt from the raw files. Still unstructured: §§ 801.3 and 830.3 (definitions with numbered sub-items and no lettered paragraphs) and one superseded version each of §§ 801.420 and 801.421.

| | Before | After |
|---|---|---|
| Section versions with unreliable hierarchy | 8 | 4 (2 on current text) |
| Candidates on current text | 530 | 584 (part 801: 143 to 177; part 812: 106 to 126) |
| Internal references: resolve / unknown / unresolved | 200 / 19 / 0 | 219 / 0 / 0 (8 as a container) |

**The baseline depends on what else is in the index.** Term weights come from the whole index, so a part's heading-to-text scores move when other parts are added, with no change to its text. Each baseline file now records the index it was measured against (`index`). All eight were re-measured against the eight-part index:

| Part | Ranked first | MRR | Not found | Earlier figure, smaller index |
|---|---|---|---|---|
| 801 | 0.684 | 0.778 | 3 | same |
| 803 | 0.538 | 0.622 | 7 | MRR 0.644, 5 not found (two-part index) |
| 806 | 0.5 | 0.556 | 2 | same |
| 807 | 0.292 | 0.44 | 6 | MRR 0.451, 5 not found (three-part index) |
| 812 | 0.364 | 0.453 | 12 | same |
| 820 | 0.625 | 0.625 | 3 | same |
| 821 | 0.2 | 0.275 | 6 | same |
| 830 | 0.25 | 0.453 | 3 | MRR 0.456 |

The figures in the earlier sections of this file are as measured at the time.

## Thirteenth session: the text of the staged final rules

`us-cfr-t21-pt*.fr-text.json` records, for each staged final rule of a part, the GovInfo page fetched for it: URL, SHA-256, length, retrieval time, the document number and pages the page states, and character offsets of the passages a reviewer needs. No text.

| | |
|---|---|
| Documents staged as final rules across the eight parts (distinct; typed "Rule" by the API) | 27 |
| Of those, whose own ACTION line does not say "final rule" (2018-00550, 2018-17770, 2020-14082, 2022-15828, 2022-17231, 2024-19414: guidance or notification announcements and orders) | 6 |
| Fetched from GovInfo, first run | 27; none unavailable, none rejected; about 2.0 MB |
| With a DATES statement found | 27 |
| With amendatory instructions found | 17 (343 instructions), one of them a correction |
| With none found | 10: four delays or extensions of an effective date or comment period, and six notifications, orders or guidance announcements. Each was read by its action line, not by a reviewer |

`link-packet` turns these into a document per part under the git-ignored `var/`: for each change, the possible causes, each rule's own DATES statement and its instructions naming the part. For the part 820 rewrite it shows the 2024 rule's "This rule is effective February 2, 2026", its instruction "Revise part 820 to read as follows", and the correction's single instruction about a definition in § 820.3. Those are quotations. Nobody has decided what they mean for the change the eCFR shows at 2026-02-04.

## Limits

- 45 changes in eight parts, none reviewed. Nothing here supports a general claim about how often a change links to one rule.
- The Federal Register search was narrowed by the API's own CFR-part index. A rule that amends a part without being indexed under it would be missed; document 2025-21955 is indexed under part 803 and not part 820, for example.
- The eCFR returned HTTP 403 on 5 of 38 requests during the run, on URLs that otherwise worked. Each build was re-run until complete; the failures are in the local raw manifest.
- A re-fetch may not return byte-identical XML. `verify-corpus` reports a differing artifact for a date; the version IDs are the stable check.

## Cross-title pilot (nineteenth session, 2026-12-04)

Six more parts, each with a manifest, links, candidates and retrieval-baseline file and no Federal Register text file: 18 CFR 39, 31 CFR 1020, 40 CFR 141, 42 CFR 493, 45 CFR 164, 49 CFR 395. They were ingested into a separate working directory (`var/xtitle`), so `verify-corpus` for them runs against that store, and their retrieval baselines were measured on an index of those six parts only.

Known gaps in these parts: the parser drops images (formulas and figures) without a warning in 14 sections of parts 141, 493 and 395; 7 appendices in parts 141, 164 and 395 are not parsed; 44 sections are kept as unstructured text. Details and measurements: `docs/sessions/2026-12-04-session-19.md`.

`catalog-target-check.json` is a different kind of file: for each part the industry catalog names, whether the eCFR's table of contents lists it, under what heading, and with what reported size. It records existence on the date given and nothing about relevance.

## Parser 1.3.0 and one store (twentieth session, 2026-12-04)

Every file here was written again from one store, `var/all`, rebuilt from the raw artifacts of both earlier working directories with parser 1.3.0 (ADR 0021). Nothing was fetched. `verify-corpus <manifest> --workdir var/all` passes for all 14 manifests. The statements above about `var/corpus` and `var/xtitle` describe how the parts were first ingested.

- **Images are marked.** Where the source holds a formula or figure as an image, the text has `[image not reproduced: <file name>]`. 160 markers in 17 provisions: 21 CFR 801.422 and 801.430; 40 CFR 141.2, .40, .72, .74, .75; 42 CFR 493.923, .927, .931, .933, .937, .941, .959, .1274; 49 CFR 395.8 and its appendix. The text of those provisions is incomplete.
- **Appendices are held**: five in 40 CFR 141, one in 45 CFR 164, one in 49 CFR 395 (1,013 to 147,504 characters). Their text is unstructured and they yield no candidates. A manifest's `counts.appendices` counts them; `counts.sections` does not.
- **Version IDs**: 879 of the 948 earlier IDs are unchanged. The others changed because a marker or a space (for a line break) was added: 2 sections in part 801, 32 in part 141, 8 in part 493, 1 in part 395.
- **Candidates**: 584 for the eight device parts and 2,538 for the six others, as before; those on changed text have new IDs. None is reviewed.
- **Retrieval baselines** of the first 14 parts were measured on the one index of 14 parts and 979 versions. Those of the 154 parts added on 2026-12-05 and 06 were each measured on the index as it stood when the part was loaded, so they are not comparable with each other or with the first 14; each file records its index. They have not been re-measured.
- **Three parts have a single snapshot outside the plan** (21 CFR 54 and 56, 31 CFR 1021): their change log ends before the eCFR's retrievable history, so the builder took the part at the title's "up to date as of" date. The manifest lists it with the role `current_text_when_the_plan_gave_none`.
- Change events of appendices now name the appendix, so their keys differ from any computed before.

## Federal Register text for the six non-device parts (2026-12-04)

`fetch-fr-text --live` was run once per part against the staged documents. 75 documents typed "Rule" by the Federal Register API were fetched from GovInfo into the raw store of `var/all` (about 12 MB; none rejected, none unavailable); the records here hold hashes, URLs, offsets and counts, no text.

| Part | Documents | No DATES statement located | No amendatory instruction located |
|---|---|---|---|
| 18 CFR 39 | 2 | 0 | 2 |
| 31 CFR 1020 | 3 | 0 | 0 |
| 45 CFR 164 | 8 | 0 | 8 |
| 42 CFR 493 | 14 | 0 | 13 |
| 49 CFR 395 | 20 | 0 | 19 |
| 40 CFR 141 | 28 | 3 | 26 |

- **The locator finds almost no amendatory instructions for the part in these documents** (7 of 75). That is a statement about the locator, not about the rules: it was written against device rules, many of these documents amend several parts at once, and many are not rules. Nobody has read them.
- **Many are not final rules by their own ACTION line.** 34 say "Final rule."; the rest include corrections, interim final rules, notifications of enforcement discretion, waivers, regulatory determinations and guidance, and 3 have no ACTION line the header reader found. The line is copied as printed and classifies nothing.
- Proposed rules (89 staged) were not fetched, as for the device parts.
- Nothing is linked: no `AMENDS` or date claim exists for any part.

## Locator 1.3.0 (twenty-second session, 2026-12-05)

All 14 `*.fr-text.json` files were located again from the held texts (`fetch-fr-text --held-only`, no network). Two records changed besides the version, both in 42 CFR 493: 2022-24990 now has its one instruction (printed with a mark and no number under a "Correction" heading; `number` is null), and 2022-13052 gained the marked paragraph under "IV. Correction of Errors" in front of its two numbered instructions. Instructions are located in 47 of the 75 non-device documents; the other 28 print no instruction mark. No other file under `data/corpus/` changed.

## Parser 1.4.0 and locator 1.2.0 (twenty-first session, 2026-12-04)

Every file here was written again from a store rebuilt with parser 1.4.0 from the same raw artifacts (ADR 0022); nothing was fetched. `verify-corpus <manifest> --workdir var/all` passes for all 14 manifests.

- **Raised and lowered text** is written apart from the text beside it: `10^3`, `CT_99.9`, `H_{2}O`. 5,043 raised and 400 lowered runs in 53 provisions. 46 provisions have new version IDs (41 of them in 40 CFR 141); 894 of the 979 earlier IDs are unchanged. There are 980 versions: one appendix of part 141 gained a version because two snapshots differed only in a script.
- **Candidates**: 584 and 2,538 as before; those on changed text have new IDs. None is reviewed.
- **Federal Register text records** were located again from the held texts (`fetch-fr-text --held-only`). Instructions are found in 46 of the 75 documents for the six non-device parts, up from 7: the locator had required the words "is/are amended as follows", which EPA, CMS, HHS, FMCSA and FERC do not use. Of the other 29, 28 print no instruction mark (notifications, waivers, determinations, a delay, correction notes) and one correction (2022-24990) prints an unnumbered mark. The device records changed only in the locator version.
- Retrieval baselines were re-measured on the 980-version index.

## Twenty-one parts added for the infrastructure sectors (2026-12-07)

At the owner's request, 21 parts were added to the catalog and loaded with `add-part --live --max-requests 600`, one at a time, each followed by `fetch-fr-text --live`: 6 CFR 27; 14 CFR 139; 15 CFR 774 and 791; 18 CFR 12 and 40; 22 CFR 120; 28 CFR 36; 33 CFR 105 and 222; 40 CFR 142, 180, 355 and 372; 42 CFR 414; 47 CFR 4 and 9; 48 CFR 52 and 252; 49 CFR 172 and 1580. No part failed.

- 2,683 sections, 17 appendices, 5,227 versions, 1,477 snapshots (33 unavailable), 3,355 pattern-matched candidates, 1,536 Federal Register document records. None is reviewed.
- **They were loaded in a separate working directory**, a fresh `var/all` in a cloud container, not in the store that holds the other 168 parts. `verify-corpus` passed there for all 21 manifests. That directory is gone; to hold the text, run `add-part` for each part in the main store and check it against the manifest here.
- **Retrieval baselines** for these parts were measured on an index of these 21 parts only and are not comparable with the others.
- 15 CFR part 7 is reserved in the eCFR; part 791 was added in its place. 41 CFR part 102-74 was not added: a hyphenated part number is refused.
- Not looked at: unstructured sections and image markers in these parts.

