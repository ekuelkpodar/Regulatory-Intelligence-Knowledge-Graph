# Legal / Regulatory Knowledge Graph Modeling: ontologies, identifiers, temporal versioning, provenance, qualified assertions (as of 2026-12-03)

Reading conventions used throughout:

- **[verified]** = fetched or executed in this research session (2026-12-03).
- **[tested locally]** = I ran it in a scratch virtualenv: Python 3.13.18, rdflib 7.6.0, pyshacl 0.40.2, owlrl 7.6.2 (latest on PyPI on 2026-12-03).
- **[not re-fetched]** = stable, well-known spec content cited from the canonical URL but not re-read this session. Treat as lower confidence and confirm wording before quoting.
- "Inferences" are my design recommendations, not sourced facts.

**Version facts at a glance (all checked 2026-12-03; details and caveats in the sections below)**

| Item | Status | Source |
|---|---|---|
| rdflib | 7.6.0 latest on PyPI; no RDF 1.2 parsing (tested); tracking issue #3524 open | [rdflib #3524](https://github.com/RDFLib/rdflib/issues/3524) |
| pyshacl | 0.40.2 latest; requires rdflib >= 7.3, < 8; SHACL 1.0 + parts of Advanced Features; no released SHACL 1.2 | [pySHACL changelog](https://raw.githubusercontent.com/RDFLib/pySHACL/master/CHANGELOG.md) |
| RDF 1.2 Concepts | Candidate Recommendation (snapshot 2026-04-07, drafts to 2026-11-16); not a Recommendation | [W3C history](https://www.w3.org/standards/history/rdf12-concepts/) |
| SHACL 1.2 Core | Working Draft (latest 2026-11-26); not yet Candidate Recommendation | [W3C history](https://www.w3.org/standards/history/shacl12-core/) |
| Web Annotation Data Model | W3C Recommendation, 2017-02-23 | [W3C](https://www.w3.org/TR/annotation-model/) |
| LegalRuleML Core 1.0 | OASIS Standard, 2021-08-30 | [OASIS](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html) |
| URN:LEX | RFC 9676, May 2025, Informational, Independent Submission | [RFC 9676](https://www.rfc-editor.org/rfc/rfc9676.txt) |
| 21 CFR 820.30 | Removed per eCFR as of 2026-02-04; FR effective date of the amending rule 2026-02-02 | [eCFR versions](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?section=820.30) |

---

## 1. Legal document identity standards (FRBR, Akoma Ntoso, ELI, URN:LEX, USLM, LII, eCFR)

### Takeaway
Every serious legal identifier scheme separates the abstract provision (FRBR work) from its dated text (expression) and its file (manifestation), and both AKN and USLM pair a citation-shaped, human-readable path that changes on renumbering with a separate immutable ID. For CFR, use a USLM-style citation path with no heading text for the provision, an `@date` suffix for the version, and treat redesignation as an explicit link between two provision IDs rather than as one ID that silently changes meaning.

### Cited Findings

**USLM (U.S. GPO / House OLRC)**
- [verified] Reference format is `[item][work][lang][portion][temporal][manifestation]`; references are logical paths starting with `/`. Work example `/us/usc/t5`; portion example `/s1/a/2`; temporal uses `@` plus an ISO 8601 date, e.g. `/us/usc/t5/s1/a@2013-05-02`; a bare `@` means "current time"; manifestation uses a `.` suffix (`.htm`); language uses `!`. — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified] The guide says FRBR "creates the conceptual framework" for USLM references. — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified] Big-level prefixes (case-insensitive): `t` title, `st` subtitle, `ch` chapter, `sch` subchapter, `p` part, `sp` subpart, `d` division, `sd` subdivision, `s` section, `art` article, `r` rule, `app` appendix. Small levels (subsection letters, paragraph numbers) have no prefix. The guide is internally inconsistent on "part" (`p` in the table, `ptIII` in a temporalId example). — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified] USLM distinguishes four attributes: `@id` (immutable, assigned at creation, preserved when the element moves, should be a GUID with an "id" prefix and "must not reflect any changeable aspect, such as a number"); `@identifier` (absolute path, "an evolving identity valid only for a specific time"); `@temporalId` (human-readable, document-scoped, recomputed on save, e.g. `s1201_a_1_A`); `@name` (parameterizable, e.g. `"s{num}"`). Versioning uses `@startPeriod` / `@endPeriod`, recommended at the lowest practical level. — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified] The guide contains no `/us/cfr/...` example; its only jurisdiction/document example is `/us/usc`. It also states that no preferred resolver exists for USLM. — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified via search summary only] A GPO / Office of the Federal Register pilot converted selected CFR titles (5, 12, 27, 40, from 2016 forward) and the Federal Register (2015 forward) to Beta USLM XML; the generally released Beta USLM covers enrolled bills, public/private laws and Statutes at Large, not the CFR. — [govinfo Beta USLM XML](https://www.govinfo.gov/features/beta-uslm-xml)

**Akoma Ntoso Naming Convention (OASIS LegalDocML)**
- [verified] Work IRI: `/akn/{country}/{doctype}/{subtype}/{actor}/{date}/{number}`, e.g. `/akn/sl/act/2004-02-13/2`. Expression IRI: work + `/` + ISO 639-2 language + `@` + version, e.g. `/akn/sl/act/2004-02-13/2/eng@2004-07-21` (English text as amended on that date). Manifestation: expression + `.` + format (`.pdf`, `.akn`). — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)
- [verified] A dangling `@` (`.../eng@`) means the original version; omitting the version resolves to the version in force when dereferenced; a colon instead of `@` (`.../eng:2007-01-01`) is a "virtual expression" meaning the closest version before that date, used when the exact version is unknown. — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)
- [verified] Components use `!` (`!main`, `!schedule_1`); portions use `~` plus an eId or range (`~art_3`, `~art_3->art_5`). — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)
- [verified] `eId` is expression-level and must be updated when the structural role changes (for example on renumbering). `wId` stays constant across all expressions of a work and is taken from a designated master expression. `GUID` is optional and application-specific. eId syntax: `[prefix "__"] element_ref ["_" number]`, e.g. `book_I__chp_2`. — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)

**ELI (European Legislation Identifier)**
- [verified] ELI has four pillars: URI templates built from recommended components (identification), the ELI ontology for metadata (description), RDFa/JSON-LD embedded in pages (publication), and a synchronisation protocol. The model "follows the FRBR principles". Extensions: ELI-DL for draft legislation (2021–2022) and ELI-Impact for amendments, consolidated versions and court decisions. — [EU Vocabularies: ELI](https://op.europa.eu/en/web/eu-vocabularies/eli)
- [verified via search summary only] Core classes `eli:LegalResource`, `eli:LegalExpression`, `eli:Format`, aligned to schema.org `Legislation` / `LegislationObject`. Date properties include `eli:date_document`, `eli:date_publication`, `eli:first_date_entry_in_force`, `eli:date_no_longer_in_force`; `eli:versionDate` maps to `schema:legislationDateVersion`. URI templates follow RFC 6570 and are registered per member state. — [ELI schema.org alignment file](https://gamma.op.europa.eu/documents/3938058/11669184/eli-sdo.ttl); [ELI register](https://eur-lex.europa.eu/content/eli-register/about.html)

**URN:LEX**
- [verified] Published as RFC 9676, "LEX: A Uniform Resource Name (URN) Namespace for Sources of Law", May 2025, by Spinosa, Francesconi and Lupo. It is an Independent Submission, Informational: "It is not a standard and does not have the consensus of the IETF." — [RFC 9676](https://www.rfc-editor.org/rfc/rfc9676.txt)

**legislation.gov.uk**
- [verified] Three URI levels: identifier `http://www.legislation.gov.uk/id/{type}/{year}/{number}[/{section}]` (usually 303-redirects to a document URI); document `/{type}/{year}/{number}[/{section}][/{authority}][/{extent}][/{version}]`; representation = document + `/data.ext`. — [legislation.gov.uk developer URIs](https://www.legislation.gov.uk/developer/uris)
- [verified] Version segment values: none (current revised), `enacted` / `made` / `created` (original), `YYYY-MM-DD` (point in time, e.g. `/ukpga/1985/67/1997-06-01`), `prospective`. Dates before the 1 February 1991 base date redirect to the base-date version; dates before enactment return 404; sections not in force on the date are still returned but flagged. — [legislation.gov.uk developer URIs](https://www.legislation.gov.uk/developer/uris)

**eCFR (probed directly against the live API on 2026-12-03)**
- [verified] `GET /api/versioner/v1/titles.json` returns per title `latest_amended_on`, `latest_issue_date`, `up_to_date_as_of`, `reserved`. — [eCFR titles endpoint](https://www.ecfr.gov/api/versioner/v1/titles.json)
- [verified] `GET /api/versioner/v1/versions/title-21.json?section=820.30` returns `content_versions[]` with fields `date`, `amendment_date`, `issue_date`, `identifier`, `name`, `part`, `subpart`, `title`, `type`, `substantive` (bool), `removed` (bool). The earliest version returned for this section is dated 2016-12-30 (issue date 2016-12-31). — [eCFR versions endpoint](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?section=820.30)
- [verified] `GET /api/versioner/v1/full/{YYYY-MM-DD}/title-21.xml?section=820.30` returns point-in-time XML. It returns HTTP 406 unless the client sends an `Accept-Encoding` header permitting compression. The root element carries `hierarchy_metadata` with `"path":"/on/_SUBSTITUTE_DATE_/title-21/section-820.30"` and `"citation":"21 CFR 820.30"`, which confirms the public site pattern `/on/{date}/title-{n}/section-{id}`. — [eCFR full endpoint](https://www.ecfr.gov/api/versioner/v1/full/2026-02-02/title-21.xml?section=820.30)
- [verified] `GET /api/versioner/v1/ancestry/{date}/title-21.json?section=820.30` returns the hierarchy title → chapter I → subchapter H → part 820 → subpart C → section, each with `identifier`, `label`, `label_level`, `label_description`, `type`, `reserved`. — [eCFR ancestry endpoint](https://www.ecfr.gov/api/versioner/v1/ancestry/2026-02-02/title-21.json?section=820.30)
- [verified] In the returned section XML, paragraphs are flat `<P>` elements whose designators are inline text (`<P>(a) <I>General.</I> (1) Each manufacturer ...`); there is no nested element per paragraph level. — [eCFR full endpoint](https://www.ecfr.gov/api/versioner/v1/full/2026-02-02/title-21.xml?section=820.30)
- [verified] The human-facing pages `https://www.ecfr.gov/on/2026-02-02/title-21/section-820.30` and `/current/title-21/section-820.30` returned HTTP 302 to `https://unblock.federalregister.gov/` for a scripted client; the `/api/` endpoints returned 200. — [eCFR site](https://www.ecfr.gov/current/title-21/section-820.30)

**Worked example that matters for this project: 21 CFR 820.30 no longer exists**
- [verified] The eCFR versions endpoint lists a third version of § 820.30 dated 2026-02-04 with `removed: true`. The full-text endpoint returns the old "Design controls" text for 2026-02-02 and HTTP 404 `{"error":"No matching content found."}` for 2026-02-04. — [eCFR versions endpoint](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?section=820.30)
- [verified] The part-820 version list for 2026-02-04 shows most old sections (820.20, 820.22, 820.25, 820.30, 820.50 … 820.250) with `removed: true`; new or changed entries include `820.10 Requirements for a quality management system`, `820.7 Incorporation by reference`, `820.35 Control of records`, `820.45 Device labeling and packaging controls`, and a range entry whose `identifier` is literally `820.20-820.30` with name `§§ 820.20-820.30 [Reserved]`. — [eCFR versions endpoint, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- [verified] The Federal Register API gives the amending rule as document 2024-01709, 89 FR 7496, "Medical Devices; Quality System Regulation Amendments", published 2024-02-02, `effective_on` 2026-02-02; a technical-amendments rule (2025-21955, 90 FR 55978, published 2025-12-04) has the same effective date. — [Federal Register 2024-01709](https://www.federalregister.gov/documents/2024/02/02/2024-01709/medical-devices-quality-system-regulation-amendments); [Federal Register 2025-21955](https://www.federalregister.gov/documents/2025/12/04/2025-21955/medical-devices-quality-management-system-regulation-technical-amendments)
- [verified] So the Federal Register effective date (2026-02-02) and the eCFR `date` / `amendment_date` on the removal record (2026-02-04) differ by two days for this change, and eCFR still serves the old text at 2026-02-02.
- [verified] The ancestry endpoint at 2026-02-02 labels part 820 "Quality System Regulation": the heading is point-in-time data, not identity. — [eCFR ancestry endpoint](https://www.ecfr.gov/api/versioner/v1/ancestry/2026-02-02/title-21.json?section=820.30)

**Cornell LII and govinfo**
- [verified] `https://www.law.cornell.edu/cfr/text/21/820.30` returned HTTP 200 on 2026-12-03 with page title "21 CFR § 820.30 - Design controls." and breadcrumb "PART 820—QUALITY SYSTEM REGULATION". The URL pattern is `/cfr/text/{title}/{section}` with no date component. — [LII 21 CFR 820.30](https://www.law.cornell.edu/cfr/text/21/820.30)
- [verified] govinfo's link service `https://www.govinfo.gov/link/cfr/21/820?sectionnum=30&year=mostrecent&link-type=details` redirected to `.../app/details/CFR-2025-title21-vol8/CFR-2025-title21-vol8-sec820-30`, i.e. the annual-edition identifier pattern `CFR-{year}-title{n}-vol{v}-sec{part}-{section}`. — [govinfo link service](https://www.govinfo.gov/link/cfr/21/820?sectionnum=30&year=mostrecent&link-type=details)

### Inferences
- **Comparison for CFR provision IDs.**

  | Scheme | Heading in ID? | Renumbering | Point in time | Fit for CFR |
  |---|---|---|---|---|
  | USLM path | No | `@identifier` changes; immutable `@id` GUID carries continuity | `@YYYY-MM-DD` | Best syntactic fit; `/us/cfr/...` is an extrapolation, not documented |
  | AKN NC | No | `eId` changes, `wId` constant | `@date`, plus `:` for "closest before" | Good model, but work IRI is built around act date/number, awkward for a codified title |
  | ELI | Template-dependent | Relations in ontology, not in URI | Version date in template | Use its vocabulary (dates, relations), not its URI |
  | URN:LEX | No | Not examined | Version component | Informational RFC, no U.S. federal deployment found |
  | eCFR URL | No | New URL; old one 404s after removal date | `/on/{date}/` | Use as the source locator, not as your ID |
  | LII URL | No | Not examined | None | Alias only |

- **Recommended pattern.** Provision ID = `/us/cfr/t21/s820.30` (jurisdiction / corpus / title / section, optionally `/a/1/i`), never including heading or part name. Provision version ID = provision ID + `@{valid_from}` plus a short content hash for disambiguation. Do not put chapter/subchapter/part/subpart in the section's ID: CFR section numbers already embed the part, and the intermediate hierarchy is reorganised more often than sections are renumbered. Store the hierarchy as dated ancestry edges.
- **Renumbering and redesignation.** Keep citation-derived IDs deterministic and let continuity be a relation (`rk:redesignatedFrom`, `rk:replacedBy`, `rk:splitInto`, `rk:mergedFrom`). The reason is specific to this project: deciding that new § 820.10 "is" old § 820.30 is a judgement, so it belongs in the candidate → approved assertion pipeline. Baking it into an opaque shared ID would smuggle an unreviewed inference into identity. USLM's `@id` and AKN's `wId` show the alternative (an immutable ID assigned by the authoring authority), but neither is published for the CFR, so you would be minting it yourself.
- **Section-number reuse and tombstones.** A removed section needs an explicit version record with `status = removed` and a `valid_from`, mirroring eCFR's `removed: true`. Never infer removal from a 404.
- **Paragraph-level IDs are derived data.** Because eCFR XML does not structure paragraph levels, `/s820.30/a/1` comes from your parser. Record the parser name and version on every paragraph-level provision, and anchor assertions to the section version plus a text selector so they survive parser fixes.
- **Reserved ranges.** Identifiers such as `820.20-820.30` appear in the feed. Give them a distinct type (`ReservedRange`) rather than forcing them into the section ID grammar.
- **Jurisdiction model for later expansion.** Follow the AKN/USLM first path segment: `/us` for federal, then `/us-ca` style ISO 3166-2 codes for states, `/eu`, `/gb`. Keep `jurisdiction` and `corpus` as separate columns so the string is never parsed for meaning.

### Gaps
- I found no official documentation of a `/us/cfr/...` USLM path. The task's example `/us/cfr/t21/s820.30` is a reasonable extrapolation of the USC grammar; whether GPO's CFR pilot used `pt`, `p` or omitted the part level is unverified.
- Current status of the CFR-to-USLM pilot is unknown; the sources found are older GPO announcements.
- ELI class and property details came from search summaries, not from the OWL file or the property table. Confirm exact property names (`eli:version_date` vs `eli:versionDate`, `eli:consolidates`, `eli:changes`) against the ontology before reusing them.
- URN:LEX syntax details (how versions and partitions are written) were not read beyond the RFC front matter.
- The official eCFR developer documentation page could not be read (redirect to an unblock page). All eCFR facts above come from live API responses, so undocumented fields such as `substantive` are described by observation only. The earliest date eCFR supports is inferred from one section (2016-12-30), not from documentation.
- Why eCFR dates the part-820 change 2026-02-04 rather than 2026-02-02 is unexplained.
- Whether LII's page for § 820.30 shows a removal notice in the body was not checked; only the title and breadcrumb were read.

---

## 2. Identifier design: citation-derived vs opaque vs content-addressed; aliases, merges, splits

### Takeaway
Use each kind of ID where its failure mode is harmless: citation-derived IDs for things the law itself names, content hashes for bytes, opaque time-sortable IDs for things you create (assertions, review events, ingestion runs). Never derive an ID from a label or heading.

### Cited Findings
- [verified] USLM requires that the immutable `@id` "must not reflect any changeable aspect, such as a number", while the citation-shaped `@identifier` is "an evolving identity valid only for a specific time". — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)
- [verified] AKN makes the same split: `eId` must change when structure or numbering changes; `wId` is constant across expressions. — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)
- [verified] legislation.gov.uk handles legacy and alternate identifiers with HTTP redirects rather than duplicate records: calendar-year IDs 301 to regnal-year IDs (`/id/ukpga/1907/51` → `/id/ukpga/Edw7/7/51`), non-canonical type codes 301 to canonical ones, and ambiguous IDs return 300 Multiple Choices. — [legislation.gov.uk developer URIs](https://www.legislation.gov.uk/developer/uris)
- [verified] Headings and part names change while the citation persists: part 820 is "Quality System Regulation" at 2026-02-02, and the 2026 rule set that amended it is titled "Quality Management System Regulation Technical Amendments". — [eCFR ancestry endpoint](https://www.ecfr.gov/api/versioner/v1/ancestry/2026-02-02/title-21.json?section=820.30); [Federal Register 2025-21955](https://www.federalregister.gov/documents/2025/12/04/2025-21955/medical-devices-quality-management-system-regulation-technical-amendments)
- [verified] eCFR distinguishes substantive from non-substantive re-issues of identical citations: § 820.30 has two versions with the same `date` (2016-12-30) but different `issue_date` values and `substantive: true` / `false`. — [eCFR versions endpoint](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?section=820.30)

### Inferences
- **Decision table.**

  | Record | ID strategy | Why |
  |---|---|---|
  | Source (publisher/feed) | Short hand-assigned slug (`ecfr`, `fr`, `govinfo`) | Few, stable, human-curated |
  | Raw artifact | `sha256:{hex}` of the exact bytes received | Deduplicates, proves integrity, makes re-ingestion idempotent |
  | Legal document | Citation-derived (`/us/cfr/t21`, `/us/fr/2024-01709`) | The law names it |
  | Provision | Citation-derived path, no heading | Deterministic, rebuildable from source |
  | Provision version | Provision ID + `@valid_from` + 8–12 hex chars of normalised-text hash | Two versions on one date exist in practice |
  | Qualified assertion | Opaque ULID or UUIDv7 | No natural key; time-sortable helps append-only logs |
  | Review event | Opaque ULID or UUIDv7 | Same |

- **Do not hash labels.** An ID such as `hash("Design controls")` breaks on a heading edit, collides across parts that share a heading, and hides the change (the old node simply disappears). Hash content only for artifacts and for version disambiguation, and state the normalisation (Unicode NFC, whitespace collapse) next to the hash.
- **Content hash is not identity for versions.** eCFR re-issues unchanged text (`substantive: false`). Key versions on (provision, valid_from, text hash) and record each re-issue as a new observation of the same version, not a new version.
- **Alias table.** One append-only table: `alias_id, alias_value, alias_scheme (ecfr_url | lii_url | govinfo_pkg | legacy_internal | prior_citation), target_id, relation (same_as | redirect | prior_designation), valid_from, valid_to, recorded_at, asserted_by`. Resolution returns one target or an explicit multiple-choice list, as legislation.gov.uk does.
- **Merges and splits.** Never repoint or delete the old ID. Create the new ID(s), add `succeeded_by` rows (one-to-many for splits, many-to-one for merges), and mark the old record's status. Assertions stay attached to the provision version they were made against; a new assertion on the successor is a new record linked by `prov:wasDerivedFrom`.
- **Opaque IDs for assertions should not encode status or graph.** Status changes are events; an ID that contains "candidate" becomes a lie on approval.

### Gaps
- I found no authoritative comparison of ULID vs UUIDv7 for this use; the choice between them is engineering preference. Python's stdlib support for UUIDv7 depends on the interpreter version and was not checked.
- No published account of how commercial regtech vendors mint provision IDs was found.

---

## 3. Temporal modeling: bitemporal, multiple legal dates, unknown dates, append-only chains

### Takeaway
You need two independent clocks (when the law says something vs when your system learned it) and at least five named legal dates, each with its own source. The part-820 example shows that even two official U.S. sources disagree by two days on "when", so every date must carry where it came from.

### Cited Findings
- [verified] eCFR exposes three dates per content version: `date`, `amendment_date`, `issue_date`. For § 820.30 one version has `date` 2016-12-30 with `issue_date` 2024-06-03 and `substantive: false`. Title-level metadata adds `latest_amended_on`, `latest_issue_date`, `up_to_date_as_of`. — [eCFR versions endpoint](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?section=820.30); [eCFR titles endpoint](https://www.ecfr.gov/api/versioner/v1/titles.json)
- [verified] The Federal Register API exposes `publication_date` and `effective_on` separately: rule 2024-01709 was published 2024-02-02 and is effective 2026-02-02, a two-year gap. — [Federal Register 2024-01709](https://www.federalregister.gov/documents/2024/02/02/2024-01709/medical-devices-quality-system-regulation-amendments)
- [verified] eCFR serves the pre-amendment text of § 820.30 for 2026-02-02 and records the removal at 2026-02-04, while the Federal Register gives 2026-02-02 as the effective date. — [eCFR versions endpoint, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- [verified] legislation.gov.uk models point-in-time with a date path segment, has an explicit `prospective` version for text not yet in force, returns not-in-force sections flagged rather than omitted, and clamps dates before its 1991 base date. — [legislation.gov.uk developer URIs](https://www.legislation.gov.uk/developer/uris)
- [verified] AKN distinguishes a known version date (`@2004-07-21`) from an unknown one (`:2007-01-01`, "closest before") and from the original (`@`). — [AKN Naming Convention v1.0](https://docs.oasis-open.org/legaldocml/akn-nc/v1.0/os/akn-nc-v1.0-os.html)
- [verified via search summary only] ELI separates `date_document`, `date_publication`, `first_date_entry_in_force` and `date_no_longer_in_force`. — [ELI schema.org alignment file](https://gamma.op.europa.eu/documents/3938058/11669184/eli-sdo.ttl)
- [verified] LegalRuleML models time as TemporalCharacteristics pairing a legal status ("in force", "efficacious") with a status development ("starts") at a time, i.e. it separates being in force from being efficacious. — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified] USLM versions with `@startPeriod` / `@endPeriod` at the lowest practical level. — [USLM User Guide](https://raw.githubusercontent.com/usgpo/uslm/main/USLM-User-Guide.md)

### Inferences
- **Date fields on a provision version (valid time).** `publication_date` (FR publication), `effective_date` (legally effective), `compliance_date` (when regulated parties must comply; may be later and may differ by entity class, so model it as zero-to-many rows with a scope note), `valid_from` / `valid_to` (the interval this text is the codified text), `source_reported_date` (eCFR `date`), `source_issue_date` (eCFR `issue_date`).
- **System fields (transaction time).** `retrieved_at` on the raw artifact, `recorded_at` on every row, `superseded_at` set only by inserting a successor row, never by updating text.
- **Unknown is a value.** For each legal date store a pair: the value and a status from a closed list: `known`, `unknown`, `not_applicable`, `not_yet_determined`, `inferred`. A null date with no status is ambiguous between "we did not look" and "the source does not say". An `inferred` date is a candidate assertion and must not sit in the approved layer until reviewed.
- **Every date carries its source.** Minimum: `date_source` (artifact ID) and, where available, the span. The 2026-02-02 vs 2026-02-04 discrepancy means a single `effective_date` column without provenance will be wrong for one of the two consumers.
- **Append-only version chain.** `provision_version(id, provision_id, valid_from, valid_to, text_hash, status, supersedes_version_id, recorded_at)`. Closing a version's `valid_to` is itself an insert of a new row or event, not an update. In SQLite, enforce with `BEFORE UPDATE` / `BEFORE DELETE` triggers that `RAISE(ABORT)`, and expose "current" as a view.
- **Point-in-time query.** "Text of X as of legal date D as known at system time T" = versions with `valid_from <= D < valid_to` among rows with `recorded_at <= T` and not superseded at T. Both parameters should be explicit in the API; default T to now.
- **Future-effective text.** Ingest it when published, flag it `prospective` (the legislation.gov.uk term), and keep it out of "in force" answers until `effective_date`.
- **Non-substantive re-issues.** Record as a new observation linked to the existing version, so the version chain reflects legal change only.

### Gaps
- The bitemporal terminology (valid time vs transaction time) was applied from general database practice; I did not fetch a primary source for it this session.
- How EUR-Lex / CELLAR represents consolidated versions and point-in-time in its Common Data Model was not researched; nothing here should be read as describing CELLAR.
- The semantics of eCFR `date` vs `amendment_date` are undocumented in what I could read; they were equal in every record I saw.
- CFR "compliance date" has no structured field in either API response I examined; it appears to live only in Federal Register preamble text. Unverified.

---

## 4. Qualified assertions in RDF: reification, named graphs, RDF 1.2, n-ary, PROV-O, Web Annotation, nanopublications

### Takeaway
RDF 1.2 is not finished and rdflib cannot parse it, so do not build on triple terms in 2026. The pragmatic design with rdflib today is an assertion node (n-ary pattern) typed as a `prov:Entity`, carrying its subject/predicate/object, status, PROV links and a Web Annotation selector, with named graphs used only to partition by trust level.

### Cited Findings
- [verified] RDF 1.2 Concepts and Abstract Data Model: Candidate Recommendation Snapshot 7 April 2026; Candidate Recommendation Drafts on 11, 12, 13, 15 and 16 November 2026; no Proposed Recommendation or Recommendation entry. The first public working draft was 16 May 2023. — [W3C publication history, rdf12-concepts](https://www.w3.org/standards/history/rdf12-concepts/)
- [verified via search summary] RDF 1.2 adds triple terms as a fourth kind of node; a triple term is used as the object of a triple with predicate `rdf:reifies`, and it is not asserted merely by being referenced. — [RDF 1.2 Concepts CR, 2026-04-07](https://www.w3.org/TR/2026/CR-rdf12-concepts-20260407/)
- [tested locally] rdflib 7.6.0 (latest release) fails with `BadSyntax` on all three RDF 1.2 Turtle forms I tried: annotation syntax `{| ... |}`, triple-term syntax `<<( s p o )>>`, and reified-triple syntax `<< s p o >>`. Its registered parsers are Turtle, TriG, N-Triples, N-Quads, N3, RDF/XML, TriX, JSON-LD, HexTuples and patch; none is an RDF 1.2 parser.
- [verified] rdflib has an open tracking issue "Tracking: RDF 1.2 support" (#3524, opened 2026-08-22, updated 2026-11-30) and open, unmerged pull requests "Add RDF 1.2 TripleTerm core model" (#3525) and "Add RDF 1.2 directional language-tagged strings" (#3526). — [rdflib issue #3524](https://github.com/RDFLib/rdflib/issues/3524); [rdflib PR #3525](https://github.com/RDFLib/rdflib/pull/3525)
- [verified] pyshacl 0.40.0 pins `rdflib[html]>=7.3.0,<8.0`, so any rdflib 8 with RDF 1.2 would also need a new pyshacl. — [pySHACL changelog](https://raw.githubusercontent.com/RDFLib/pySHACL/master/CHANGELOG.md)
- [verified] Web Annotation Data Model is a W3C Recommendation of 23 February 2017. `TextQuoteSelector`: exactly one `exact`, plus recommended `prefix` and `suffix`. `TextPositionSelector`: `start` (inclusive) and `end` (exclusive) as non-negative integers. Text must be normalised before recording (tags removed, entities decoded), and positions count Unicode code points. `refinedBy` chains selectors. `TimeState` records `sourceDate` and a `cached` copy. A `SpecificResource` has exactly one `source` and zero or more selectors. — [Web Annotation Data Model](https://www.w3.org/TR/annotation-model/)
- [tested locally] In the RDF vocabulary these appear as `oa:hasSource`, `oa:hasSelector`, `oa:exact`, `oa:start`, `oa:end` (the JSON-LD keys are `source`, `selector`); the shapes in section 5 use the RDF names and validate under pyshacl.
- [not re-fetched] PROV-O provides `prov:wasDerivedFrom`, `prov:wasGeneratedBy`, `prov:wasAttributedTo`, `prov:wasAssociatedWith`, `prov:generatedAtTime`, `prov:wasRevisionOf`, `prov:wasInvalidatedBy`, and qualified forms (`prov:qualifiedAssociation` with `prov:hadRole`, `prov:qualifiedDerivation`). — [PROV-O](https://www.w3.org/TR/prov-o/)
- [not re-fetched] Nanopublications package one assertion as four named graphs: head, assertion, provenance, publication info. — [Nanopublication guidelines](https://nanopub.net/guidelines/working_draft/)
- [verified] Wikidata's statement model is a deployed n-ary design: each statement has a rank, qualifiers and references, and the query service derives a "best rank" simple triple from it. — [Wikidata Help:Ranking](https://www.wikidata.org/wiki/Help:Ranking)
- [tested locally] pyshacl validated an rdflib `Dataset` containing two named graphs plus a default graph, and reported violations from nodes in the named graphs. Validating one named graph on its own produced extra false violations because type triples for referenced nodes lived in another graph.

### Inferences
- **Option comparison for this project.**

  | Option | Works in rdflib 7.6 | Can hold status, reviewer, span, version | SHACL-validatable | Verdict |
  |---|---|---|---|---|
  | `rdf:Statement` reification | Yes | Yes | Yes | Works but semantically weak and verbose; no advantage over a purpose-built class |
  | Named graph per assertion | Yes | Yes, as triples about the graph IRI | Awkward: SHACL targets nodes, not graphs | Too many graphs; use graphs for layers instead |
  | RDF 1.2 triple terms | No | Yes | Not in pyshacl | Revisit after REC and rdflib support |
  | N-ary assertion node | Yes | Yes | Yes, straightforward | **Recommended** |
  | Nanopublication | Yes (it is just four graphs) | Yes | Per-graph shapes needed | Good export format, heavy as the internal model |

- **Recommended shape of an assertion.**
  ```turtle
  d:asrt-01JD... a rk:Assertion , prov:Entity ;
      rk:subject d:prov-us-cfr-t21-s820.10 ;        # what the claim is about
      rk:predicate rk:imposesObligationOn ;
      rk:object d:actor-class-device-manufacturer ; # or rk:objectLiteral
      rk:aboutProvisionVersion d:pv-...@2026-02-04-9f3a1c ;
      rk:status rk:candidate ;                      # materialised from the event log
      rk:extractedBy d:agent-extractor-v3 ;
      prov:wasGeneratedBy d:run-01JD... ;
      prov:generatedAtTime "2026-12-03T10:00:00Z"^^xsd:dateTime ;
      rk:confidence 0.82 ;
      rk:hasSourceSpan d:span-... .
  d:span-... a oa:SpecificResource ;
      oa:hasSource d:artifact-sha256-... ;
      oa:hasSelector [ a oa:TextQuoteSelector ; oa:exact "..." ; oa:prefix "..." ; oa:suffix "..." ;
                       oa:refinedBy [ a oa:TextPositionSelector ; oa:start 1042 ; oa:end 1187 ] ] .
  ```
- **Store both selectors.** The quote selector survives re-parsing and small offsets shifts; the position selector is fast and unambiguous against one exact artifact. Bind the position selector to the artifact hash, and state the normalisation used, because the Web Annotation model requires normalised text and counts Unicode code points. Python `str` indexes match that; UTF-8 byte offsets and JavaScript UTF-16 offsets do not.
- **Named graphs as trust layers, not as assertion containers.** Use a small fixed set: `g:source` (documents, provisions, versions: deterministic ingestion), `g:candidate`, `g:approved`, `g:rejected`, `g:events`. The plain "truthy" triple (`d:provision rk:imposesObligationOn d:actor`) is written only into `g:approved`, derived from an approved assertion node. A consumer that queries `g:approved` alone can never see a candidate. This is the same idea as Wikidata's best-rank `wdt:` triples.
- **Never write the plain triple for a candidate.** If candidates exist only as assertion nodes, no query over ordinary triples can mistake them for facts, regardless of graph selection mistakes.
- **PROV mapping.** Extraction run = `prov:Activity`; extractor (model + prompt version) = `prov:SoftwareAgent`; reviewer = `prov:Person`; assertion = `prov:Entity`; `prov:wasDerivedFrom` points to the provision version and the artifact; a corrected assertion is a new entity with `prov:wasRevisionOf`.
- **The canonical store is SQLite, RDF is a projection.** Given rdflib's limits and the append-only requirement, keep rows as the system of record and generate the RDF dataset deterministically. That also removes any need for RDF-level transactions.
- **Migration path to RDF 1.2.** The assertion-node pattern maps mechanically to `d:asrt rdf:reifies <<( s p o )>>` later, because RDF 1.2 reifiers are also nodes with properties.

### Gaps
- Whether RDF 1.2 will reach Recommendation in early 2027 is unknown; the history page shows continuing CR drafts in November 2026 and nothing later.
- Status of the other RDF 1.2 documents (Turtle, N-Triples, Semantics) and of SPARQL 1.2 was not checked individually.
- PROV-O and nanopublication details are from memory of the specs, not re-read.
- I did not test rdflib's open RDF 1.2 pull requests, nor Oxigraph's RDF 1.2 support (pyshacl 0.40 can validate a `pyoxigraph.Store`, per its changelog).

---

## 5. SHACL: what Core can do, pyshacl maturity, SHACL 1.2 status, example shapes

### Takeaway
SHACL 1.0 Core plus `sh:sparql`, as implemented by pyshacl 0.40.2, is enough to enforce "approved ⇒ reviewer + source span + provision version + reviewer ≠ extractor", and I confirmed that by running it. SHACL 1.2 is still a Working Draft and pyshacl shows no released 1.2 support, so write shapes against SHACL 1.0.

### Cited Findings
- [verified] SHACL 1.2 Core has only Working Draft entries: first public working draft 18 March 2025, latest Working Draft 26 November 2026, 66 entries in total, no Candidate Recommendation. In November 2025 the working group had hoped to reach CR in January 2026. — [W3C publication history, shacl12-core](https://www.w3.org/standards/history/shacl12-core/); [Data Shapes WG announcement, Nov 2025](https://lists.w3.org/Archives/Public/public-review-announce/2025Nov/0000.html)
- [verified] pyshacl latest version is 0.40.2. Its changelog dates 0.40.0 at 2026-07-08 and 0.40.1 / 0.40.2 at 2026-07-28; the summary of the PyPI page I received said 0.40.2 was released "Oct 28, 2026". These conflict; I could not resolve which is right. — [pySHACL changelog](https://raw.githubusercontent.com/RDFLib/pySHACL/master/CHANGELOG.md); [PyPI pyshacl](https://pypi.org/project/pyshacl/)
- [verified] pyshacl states it "is developed to adhere to the SHACL Recommendation" of 20 July 2017. Python >= 3.9. Inference options `none` (default), `rdfs`, `owlrl`, `both`. CLI exit codes: 0 conformant, 1 non-conformant, 2 runtime error, 3 feature not implemented. — [PyPI pyshacl](https://pypi.org/project/pyshacl/)
- [verified] Implemented per the features file: all Core constraint components, all property path forms, `sh:sparql`, SPARQL-based constraint components (`sh:validator`, `sh:select`, `sh:ask`), and from Advanced Features custom and SPARQL targets, SHACL functions, node expressions, expression constraints, triple rules and SPARQL rules. Not implemented: `sh:order` / `sh:group` / `sh:defaultValue` as non-validating characteristics, annotation properties, `sh:entailment`. Two known W3C test failures: ill-formed datatype literals, and pre-binding of `$shapesGraph`. — [pySHACL FEATURES](https://raw.githubusercontent.com/RDFLib/pySHACL/master/FEATURES.md)
- [verified] pyshacl 0.40.0 breaking changes: `rdflib.ConjunctiveGraph` is no longer accepted (use `rdflib.Dataset`); `validate_each()` returns results keyed by input index; minimum `rdflib>=7.3.0,<8.0` and `owlrl>=7.6.1,<8`. It added an optional Oxigraph backend. Version 0.31.0 (2026-01-16) added multi-graph validation. — [pySHACL changelog](https://raw.githubusercontent.com/RDFLib/pySHACL/master/CHANGELOG.md)
- [verified] The pyshacl changelog for 0.30.0–0.40.2 does not mention SHACL 1.2 or RDF 1.2. A GitHub search of the pySHACL repository for "SHACL 1.2" found no pull requests; issue #318 "Support for RDF 1.2" was closed on 2026-07-08. A June 2026 rdflib-dev mailing list thread referred to SHACL 1.2 support "about to land" in pySHACL, which I could not confirm in any release. — [pySHACL changelog](https://raw.githubusercontent.com/RDFLib/pySHACL/master/CHANGELOG.md); [pySHACL issue #318](https://github.com/RDFLib/pySHACL/issues/318); [rdflib-dev thread](https://groups.google.com/g/rdflib-dev/c/eq7ZTFCxDk4)
- [tested locally] The shapes below ran under pyshacl 0.40.2 with `inference="none"`, `advanced=False`, `meta_shacl=True` in about 0.18 s on a toy dataset and produced exactly the expected four violations and no others:

  | Test node | Defect | Reported constraint component |
  |---|---|---|
  | `d:ok` | none | (conforms) |
  | `d:cand` | candidate, no review | (conforms) |
  | `d:noPV` | no provision version | `MinCountConstraintComponent` |
  | `d:noReview` | approved, no review event | `OrConstraintComponent` |
  | `d:selfApproved` | reviewer = extractor | `OrConstraintComponent` |
  | `d:wrongSpan` | span points at an artifact unrelated to the version | `SPARQLConstraintComponent` |

  ```turtle
  @prefix sh: <http://www.w3.org/ns/shacl#> .
  @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
  @prefix prov: <http://www.w3.org/ns/prov#> .
  @prefix oa: <http://www.w3.org/ns/oa#> .
  @prefix rk: <https://example.org/regkg/ont#> .

  rk: sh:declare [ sh:prefix "rk" ; sh:namespace "https://example.org/regkg/ont#"^^xsd:anyURI ] .

  rk:AssertionShape a sh:NodeShape ;
    sh:targetClass rk:Assertion ;
    sh:property [ sh:path rk:status ; sh:minCount 1 ; sh:maxCount 1 ;
                  sh:in ( rk:candidate rk:reviewed rk:approved rk:rejected rk:superseded rk:disputed ) ] ;
    sh:property [ sh:path rk:aboutProvisionVersion ; sh:minCount 1 ; sh:maxCount 1 ;
                  sh:class rk:ProvisionVersion ] ;
    # implication in Core: NOT approved, OR all approved-requirements hold
    sh:or ( [ sh:not [ sh:property [ sh:path rk:status ; sh:hasValue rk:approved ] ] ]
            rk:ApprovedRequirements ) .

  rk:ApprovedRequirements a sh:NodeShape ;
    sh:property [ sh:path rk:hasSourceSpan ; sh:minCount 1 ; sh:node rk:SpanShape ] ;
    sh:property [ sh:path rk:hasReviewEvent ;          # at least one approving event with a reviewer
                  sh:qualifiedValueShape [
                      sh:property [ sh:path rk:decision ; sh:hasValue rk:approve ] ;
                      sh:property [ sh:path prov:wasAssociatedWith ; sh:minCount 1 ; sh:nodeKind sh:IRI ] ] ;
                  sh:qualifiedMinCount 1 ] ;
    sh:property [ sh:path ( rk:hasReviewEvent prov:wasAssociatedWith ) ;   # separation of duties
                  sh:disjoint rk:extractedBy ] .

  rk:SpanShape a sh:NodeShape ;
    sh:property [ sh:path oa:hasSource ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path oa:hasSelector ; sh:minCount 1 ;
       sh:or ( [ sh:class oa:TextQuoteSelector ;
                 sh:property [ sh:path oa:exact ; sh:minCount 1 ; sh:datatype xsd:string ] ]
               [ sh:class oa:TextPositionSelector ;
                 sh:property [ sh:path oa:start ; sh:minCount 1 ; sh:datatype xsd:nonNegativeInteger ] ;
                 sh:property [ sh:path oa:end ; sh:minCount 1 ; sh:datatype xsd:nonNegativeInteger ] ] ) ] .

  rk:SpanVersionAgreement a sh:NodeShape ;      # cross-node join: needs SPARQL
    sh:targetClass rk:Assertion ;
    sh:sparql [ sh:message "source span points at an artifact not linked to the assertion's provision version" ;
      sh:prefixes rk: ;
      sh:select """
        SELECT $this ?span WHERE {
          $this rk:hasSourceSpan ?span ; rk:aboutProvisionVersion ?pv .
          ?span <http://www.w3.org/ns/oa#hasSource> ?src .
          FILTER NOT EXISTS { ?pv rk:textFrom ?src }
        }""" ] .
  ```
- [tested locally] When a rule is wrapped in `sh:or`, pyshacl reports only `OrConstraintComponent` with a generic message; the custom `sh:message` values on the inner property shapes were not surfaced. The two different defects (`noReview`, `selfApproved`) were indistinguishable in the report.
- [tested locally] Validating only the candidate named graph reported a false `sh:class` violation for a valid candidate, because the `rk:ProvisionVersion` type triple was in a different graph.

### Inferences
- **What Core handles.** Cardinality, datatypes, closed value lists, class membership, property-pair comparisons (`sh:disjoint`, `sh:equals`, `sh:lessThan` for `valid_from < valid_to`), nested shapes, qualified cardinality, and conditional rules via `sh:or` + `sh:not`.
- **What Core cannot do, and the fix.**

  | Need | Why Core falls short | Use |
  |---|---|---|
  | Compare values across different focus nodes or joins | Property-pair constraints only compare two paths from the same focus node | `sh:sparql` |
  | "Exactly one current version per provision" | Needs aggregation over a filtered set | `sh:sparql` or a SQL unique index |
  | Legal state transitions (candidate → approved only via reviewed) | SHACL sees one graph snapshot, not history | Application code plus SQL constraints on the event log |
  | "Nothing was deleted" | Same | SQLite triggers |
  | Date arithmetic beyond ordering | No arithmetic in Core | `sh:sparql` |

- **Get useful error messages.** Because `sh:or` hides the reason, prefer one of: (a) materialise a class `rk:ApprovedAssertion` during projection and target it with `sh:targetClass`, giving one precise result per failed property; (b) keep a separate shapes file per layer and validate `g:approved` content against the strict file. Option (a) is simplest. Keep the `sh:or` form as a safety net.
- **Validate the whole dataset, not a single graph**, or duplicate the needed type triples into each layer.
- **Open world vs closed world.** OWL axioms infer; they do not reject. An OWL `minCardinality 1` on `rk:reviewedBy` never fails on missing data; a reasoner just assumes an unknown reviewer exists. SHACL checks what is present. Use OWL (lightly) for the class hierarchy, domains/ranges as documentation and `owl:disjointWith` between status classes; use SHACL for every "must have". Run pyshacl with `inference="none"` for gatekeeping so that RDFS domain/range inference cannot fabricate a type that makes bad data pass, and add `rdfs` inference only if shapes target superclasses.
- **Where to run it.** As a pre-publish gate on the projected dataset and in CI, with exit code 1 blocking. Enforce the same invariants again in SQLite (`CHECK`, `NOT NULL`, foreign keys, triggers), because SQLite is the system of record and SHACL only sees the projection.
- **`sh:closed`** is worth enabling on `rk:Assertion` and `rk:ReviewEvent` to catch misspelled properties, with `sh:ignoredProperties ( rdf:type )`.

### Gaps
- Exact pyshacl 0.40.2 release date is unresolved (July vs October 2026).
- Which SHACL 1.2 features exist on pyshacl's development branch is unknown; none are in a release I could confirm.
- Performance on realistic sizes (10^5–10^6 triples) was not measured; my test was a toy dataset.
- I did not test `advanced=True` SPARQL targets or the Oxigraph backend.
- SHACL 1.0 Recommendation text was not re-read; statements about what Core "cannot" do rest on my knowledge of the spec plus the tests above.

---

## 6. Obligation / norm modeling: LegalRuleML, deontic modalities, ODRL, FRO, LKIF, atomic obligations, three-valued applicability

### Takeaway
Borrow LegalRuleML's vocabulary (deontic type, bearer, source association, alternatives for competing readings) and its idea that rules link many-to-many to provisions, but store obligations as flat "atomic obligation" records rather than executable rules. Model applicability as an explicit three-valued result with a recorded reason, never as a boolean.

### Cited Findings
- [verified] LegalRuleML Core Specification v1.0 is an OASIS Standard dated 30 August 2021 (editors Palmirani, Governatori, Athan, Boley, Paschke, Wyner). — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified] Deontic specifications: Obligation, Prohibition, Permission, Right, each directed at a Bearer with an optional AuxiliaryParty. Statement types: ConstitutiveStatement (defines concepts), PrescriptiveStatement (prescribes behaviour), PenaltyStatement, ReparationStatement (links a penalty to a prescriptive statement), OverrideStatement (precedence between rules). — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified] Rules are strict, defeasible or defeaters; "Defeasibility is the property that a conclusion is open in principle to revision." Conflicts are resolved by superiority relations. — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified] LegalSource / Reference identify legal texts, and Association elements link them to rules, allowing many-to-many mappings between rules and provisions. Alternatives hold mutually exclusive renderings capturing competing interpretations of the same source. Context scopes associations. Authority, Jurisdiction, Agents and Roles record who acts in what function. — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified] SuborderList is an ordered list of deontic specifications where each applies only if the preceding ones were violated (layered penalties). — [LegalRuleML Core v1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.html)
- [verified via search summary] The Financial Regulation Ontology (FRO), an open-source OWL project by Jurgen Ziemer / Jayzed Data Models (tutorial copyright 2016), loads CFR and USC titles for investment and banking into LKIF and aligns LKIF with FIBO: laws in LKIF, business data in FIBO. Modules cover the Investment Advisers Act and CFR parts 217, 225, 252. The description is the project's own. — [finregont.com](https://finregont.com); [FRO reference ontologies](https://finregont.com/reference-ontologies/)
- [verified via search summary] Dal Pont, Galli, Sartor and Contissa (ICAIL 2025), "Lost in EU Regulation? Don't Worry, AI Found the Obligation", describe a pipeline of obligation detection, deontic filtering, deontic analysis and knowledge-graph representation over the GDPR, DSA and AI Act, with code published. — [paper PDF](https://cris.unibo.it/retrieve/23b1f8a2-a4f7-4a5c-8af9-87179fedfce1/3769126.3769260.pdf); [code](https://github.com/thiagordp/obligation_extraction_for_compliance)
- [verified via search summary] In Kleene's strong three-valued logic, `false AND unknown = false` and an expression whose inputs are all unknown is unknown. — [Three-valued logic](https://en.wikipedia.org/wiki/Three-valued_logic)
- [not re-fetched] ODRL 2.2 (W3C Recommendation 2018) models Permission, Prohibition and Duty with assigner, assignee, action, target and constraints. — [ODRL Information Model 2.2](https://www.w3.org/TR/odrl-model/)

### Inferences
- **Atomic obligation record (one normative statement, one actor, one action).**

  | Field | Content | Notes |
  |---|---|---|
  | `modality` | obligation / prohibition / permission / right / definition / exemption | LegalRuleML's four plus two non-deontic kinds that occur constantly in the CFR |
  | `bearer` | actor class ("manufacturer of a class II device") | Controlled vocabulary entry or free text plus candidate mapping |
  | `counterparty` | to whom it is owed (often the agency) | LegalRuleML AuxiliaryParty |
  | `action` | verb phrase ("establish and maintain procedures") | Keep the verbatim phrase and a normalised verb |
  | `object` | what is acted on | |
  | `condition` | zero-to-many triggering conditions | Each with its own source span |
  | `exception` | zero-to-many carve-outs, with link to the excepting provision | Often lives in a different section |
  | `deadline` / `frequency` | time bound or recurrence | Structured where possible, verbatim always |
  | `penalty_ref` | link to a penalty statement | LegalRuleML ReparationStatement |
  | `source_spans` | one or more selectors into one provision version | Mandatory |
  | `cross_refs` | provisions cited inside the text | Separate candidate assertions |

  Each atomic obligation is itself a qualified assertion (section 4) and goes through the same review workflow. Every field mapping to a controlled vocabulary is its own candidate assertion, so a reviewer can approve the extraction of the sentence while rejecting the actor mapping.
- **Splitting rule.** "Each manufacturer shall establish and maintain procedures" is two atomic obligations (establish; maintain) only if they can be separately complied with. Record the split decision; do not split silently.
- **Competing interpretations.** Follow LegalRuleML Alternatives: allow several approved or disputed assertions over the same span, grouped by an `alternative_set_id`, instead of forcing one winner.
- **Three-valued applicability.** `applicability(obligation, entity_profile) → applicable | not_applicable | unknown`, with:
  - one row per evaluated condition (`condition_id`, `result`, `evidence`, `evaluated_at`, `rule_version`);
  - Kleene conjunction over conditions, so one definite false gives `not_applicable` even if other conditions are unknown, and otherwise any unknown gives `unknown`;
  - exceptions evaluated the same way and applied as defeaters: an exception that is `unknown` makes the overall result `unknown`, never `applicable`;
  - `unknown` split in storage into `unknown_missing_fact` (the profile lacks a datum) and `unknown_unresolved_text` (the condition itself is not yet an approved assertion), because the remedies differ: ask the user vs send to review.
  - Never coerce `unknown` to `not_applicable` in a UI or export.
- **What not to adopt.** Full LegalRuleML XML, defeasible reasoners and LKIF/FIBO imports are heavy for a small Python project and add dependencies without helping the candidate/approved separation. FRO is a useful precedent that CFR text can be loaded into an OWL legal ontology, but I found no evidence of maintenance or independent evaluation. ODRL fits licences and policies better than statutory duties; borrow only the names if you want W3C-recognisable terms.
- **OWL classes to define.** `rk:Norm` with subclasses per modality, `rk:ActorClass`, `rk:Condition`, `rk:Exception`, `rk:ApplicabilityDetermination`; align by annotation (`skos:closeMatch`) to LegalRuleML concepts rather than importing them.

### Gaps
- I found no public documentation of the exact "atomic obligation" schemas used by commercial regtech vendors. The field list above is a synthesis of LegalRuleML concepts and the academic pipeline cited, not a documented industry standard.
- I found no source describing three-valued applicability in a rules-as-code or compliance product; the search returned only general logic references. The design above is my inference.
- The Dal Pont et al. paper and a second paper surfaced by search (arXiv 2604.23585, "ComplianceNLP") were not read in full; the latter's venue and claims are unverified and are not relied on here.
- LKIF and FIBO were not examined directly. LegalRuleML's RDFS/metamodel serialisation was not checked (the fetched portion covered roughly the first 40 % of the specification).

---

## 7. Review workflow state machines, separation of duties, audit logs

### Takeaway
Keep status as a value derived from an append-only event log, never as an editable field, and keep wrong or outdated assertions visible with a reason rather than deleting them. Wikidata's deprecated rank and the Evidence and Conclusion Ontology's manual/automatic split are the two closest deployed precedents.

### Cited Findings
- [verified] Wikidata has three ranks. Preferred: the most current or consensus value. Normal: default, no judgement. Deprecated: statements known to be errors or outdated knowledge. Deprecation is not for correct historical values, which keep normal rank with start/end time qualifiers. — [Wikidata Help:Ranking](https://www.wikidata.org/wiki/Help:Ranking)
- [verified] "Marking erroneous statements as deprecated instead of simply deleting such statements has three benefits": it stops re-addition of the wrong value, documents how knowledge changed, and supports the role of a secondary knowledge base linking to sources. The qualifier "reason for deprecated rank" (P2241) is recommended. — [Wikidata Help:Ranking](https://www.wikidata.org/wiki/Help:Ranking)
- [verified] The query service's default ("truthy") view uses best rank only: preferred if any exists, otherwise normal; deprecated statements are never returned unless specifically requested. Ranks and references are independent, and "All statements, including deprecated ones, must be verifiable." — [Wikidata Help:Ranking](https://www.wikidata.org/wiki/Help:Ranking)
- [verified via search summary] The Evidence and Conclusion Ontology (ECO) has two root branches: evidence type, and assertion method, which records whether a human made the assertion (manual assertion) or a fully automated process did (automatic assertion). Each evidence-type term has a manual and an automatic child. More than 30 resources including the Gene Ontology use it. — [ECO 2019 paper, PMC6323956](https://pmc.ncbi.nlm.nih.gov/articles/PMC6323956); [ECO 2022 paper, PMC8728134](https://pmc.ncbi.nlm.nih.gov/articles/PMC8728134)
- [verified] legislation.gov.uk keeps the original (`enacted` / `made`) text addressable forever alongside revised and dated versions, and exposes not-yet-in-force text under a separate `prospective` label. — [legislation.gov.uk developer URIs](https://www.legislation.gov.uk/developer/uris)
- [tested locally] SHACL Core `sh:disjoint` over the path `( rk:hasReviewEvent prov:wasAssociatedWith )` against `rk:extractedBy` detects a self-approved assertion (section 5).

### Inferences
- **States.**

  | State | Meaning | Who can cause it |
  |---|---|---|
  | `staged` | Raw artifact stored, not parsed | Ingestor |
  | `extracted` | Structure parsed deterministically (provisions, versions) | Parser |
  | `candidate` | A model or heuristic proposed an assertion | Extractor |
  | `reviewed` | A human looked and recorded an opinion; not yet binding | Reviewer |
  | `approved` | Accepted into the trusted layer | Approver (may equal reviewer in a small team, never the extractor) |
  | `rejected` | Judged wrong; kept with reason | Reviewer / approver |
  | `disputed` | An approved or reviewed assertion has been challenged | Any reviewer |
  | `superseded` | Replaced by a newer assertion, or its provision version was replaced | System (on new version) or approver |

- **Allowed transitions.** candidate → reviewed → approved | rejected; candidate → rejected; approved → disputed → approved | rejected; approved → superseded; any non-terminal → superseded when the underlying provision version is replaced. No transition out of rejected; a retry is a new assertion with `prov:wasRevisionOf`.
- **Supersession on legal change is automatic but not silent.** When a new provision version arrives, every approved assertion on the old version stays approved for that version (it was and remains true of that text). A new candidate is generated against the new version, pre-filled from the old one and flagged `carried_forward`. It must be re-reviewed. Unchanged text hash for the cited span can justify a lighter review step, but still a recorded event.
- **Event log schema (SQLite, append-only).** `review_event(event_id ULID, assertion_id, from_state, to_state, actor_id, actor_type (human | software), decision, reason_code, comment, evidence_span_id, occurred_at, recorded_at, prev_event_hash, event_hash)`. Triggers block UPDATE and DELETE. `event_hash = sha256(prev_event_hash || canonical_json(row))` gives cheap tamper evidence. Current status is a view over the latest event per assertion; materialise it for speed but treat the log as authoritative.
- **Separation of duties, enforced three times.** (1) SQL: a trigger rejects an approving event whose `actor_id` equals the assertion's `extracted_by`, and rejects any approving event with `actor_type = software`. (2) Application: the approve function takes a reviewer identity from the session, not from input. (3) SHACL on the projection, as tested.
- **Borrow from Wikidata.** Rejected and superseded assertions are excluded from default queries but retrievable; a `reason_code` is mandatory (closed list such as `misread_text`, `wrong_actor`, `out_of_scope`, `duplicate`, `text_changed`, `superseded_by_new_version`). "Superseded because the law changed" is not an error state, exactly as Wikidata reserves deprecation for errors and uses time qualifiers for history.
- **Borrow from ECO.** Record `assertion_method` (automatic / manual / manual-after-automatic) separately from `status`. An approved assertion that began as a model output is still distinguishable from one a human wrote from scratch.
- **Reviewer evidence.** Approval should reference the span the reviewer actually confirmed. If it differs from the extractor's span, store both.

### Gaps
- I found no published description of the editorial state machines used by legal publishers (Westlaw, Lexis, legislation.gov.uk editorial system). The legislation.gov.uk point reflects what its public URIs expose, not its internal workflow.
- Gene Ontology annotation file details (the "assigned by" field, evidence code to ECO mapping) were not retrieved.
- Wikidata's reference model (Help:Sources) was not fetched; only ranking was.
- Hash-chained logs are common practice but I cite no source for them here.

---

## 8. Property-graph projection (Neo4j) and rebuildable derived indexes

### Takeaway
Project approved facts as plain relationships for traversal and also keep each assertion as an intermediate node, because a Neo4j relationship cannot be the endpoint of another relationship and review events and spans need something to attach to. Treat Neo4j and any vector index as disposable builds from the SQLite store.

### Cited Findings
- [verified via search summary] Published work on RDF 1.2 to labelled-property-graph mapping describes two ends of a spectrum: treat the reified statement as a node (complete, but no annotation ever lives on an edge), or map annotations onto edge properties (natural for LPGs, but the pairing "is a modeling pattern that RDF 1.2 data may follow, not one guaranteed by the data model"). — [Semantic Web Journal submission swj4028](https://semantic-web-journal.net/system/files/swj4028.pdf)
- [verified via search summary] A property-graph provenance paper frames the requirement as attaching "source, evidence, curator, pipelineRun (and often collection time) to a relationship or to a specific property value", and reports an empirical study in Neo4j of storage, loading and query-time overhead for richer provenance models. I did not read its numbers. — [CEUR-WS Vol-4322 paper 18](https://ceur-ws.org/Vol-4322/paper_18.pdf)
- [verified via search summary] Neosemantics creates a contextual node when importing RDF so the data can be converted back, and that node is not meant to be edited by users. — [PREC: semantic translation of property graphs](https://arxiv.org/pdf/2110.12996)
- [verified] Wikidata's two-level publication (full statements with rank, qualifiers and references, plus derived best-rank simple triples) is a deployed example of a fast simple layer derived from a rich qualified layer. — [Wikidata Help:Ranking](https://www.wikidata.org/wiki/Help:Ranking)

### Inferences
- **Hybrid projection.**
  ```
  (:Provision)-[:HAS_VERSION]->(:ProvisionVersion)
  (:Assertion {id, status, modality, confidence})-[:ABOUT]->(:ProvisionVersion)
  (:Assertion)-[:SUBJECT]->(x)   (:Assertion)-[:OBJECT]->(y)
  (:Assertion)-[:EVIDENCED_BY]->(:Span)-[:IN]->(:Artifact)
  (:Assertion)<-[:REVIEWED]-(:ReviewEvent)-[:BY]->(:Agent)
  // derived shortcut, approved only:
  (x)-[:IMPOSES_OBLIGATION_ON {assertion_id, version_id, valid_from, valid_to}]->(y)
  ```
  The shortcut relationship carries only keys and validity dates, so traversals stay fast and any hop can be traced back to the assertion node. Relationship properties alone are insufficient: a relationship cannot be linked to a review event or a span, and multi-valued evidence does not fit scalar properties.
- **Hard separation in the projection.** Either build two databases (approved-only for consumers; full for the review tool) or give candidate nodes a distinct label (`:CandidateAssertion`) and never create shortcut relationships for them. The first is safer: a query cannot leak what is not loaded.
- **Rebuildable derivatives.** Every projection (RDF dataset, Neo4j, FTS5 index, vector index) is produced by a deterministic job from SQLite and stamped with `build_id`, source snapshot `recorded_at` high-water mark, schema version and (for vectors) embedding model name and version. Nothing is ever written to a projection that is not first in SQLite. A rebuild from empty must reproduce the same node and edge keys, which the ID scheme in section 2 guarantees.
- **Vector index specifics.** Embed provision-version text chunks keyed by (version ID, chunk selector, text hash). A changed embedding model means a full rebuild into a new index, then a pointer swap. Retrieval results return version IDs, and the answer layer re-checks status and validity in SQLite before use.
- **Do you need Neo4j yet?** For a small stdlib-first project, SQLite recursive CTEs plus rdflib SPARQL cover hierarchy and cross-reference traversal. Defer Neo4j until a concrete multi-hop query is too slow or too awkward; the projection design above costs nothing to keep ready.

### Gaps
- No official Neo4j guidance on relationship properties vs intermediate nodes was retrieved, and current neosemantics documentation (RDF-star / RDF 1.2 import behaviour, version compatibility) was not checked.
- The quantitative overhead results in the CEUR-WS paper were not read.
- No sources were gathered on vector-index rebuild practice; that part is engineering inference.
