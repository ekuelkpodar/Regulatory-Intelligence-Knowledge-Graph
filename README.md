# Regulatory Intelligence Knowledge Graph

US-focused research prototype. Two layers live side by side:

- **Seed layer (v0.1)** — a curated table of 45 industry categories, 34 oversight and standards bodies, 57 instruments and 59 industry–instrument mappings, with CSV, JSON, RDF and SQLite exports and an offline explorer.
- **Canonical layer** — a pipeline that stores raw legal text immutably, parses it into provisions, keeps every version, and holds claims about that text in a candidate → reviewed → approved workflow.

This is a research and decision-support tool. It is not legal advice, not a compliance determination, and nothing in it has been reviewed by counsel. The canonical layer holds 189 CFR parts from 28 titles, which is every part the industry catalog names (20,824 sections, 452 appendices, 32,876 observed versions), with 73,022 pattern-matched candidates. The text of 168 of them is in the owner's local store; the 21 added on 2026-12-07 were loaded in a separate store and only their records are committed. None of it is reviewed: no candidate, amendment link or effective date has been confirmed by a person.

The v0.1 archive itself was not available when this repository was created. The seed layer was reconstructed from the supplied `explorer.html`; `docs/BASELINE_AUDIT.md` says exactly what matches the original and what does not.

## Live page

The canonical explorer is published at **regulatoryontology.com**: a home page and one page per part (189 parts since 2026-12-18), copied from the local store, public, and since 2026-12-07 open to search engines at the owner's request (a sitemap lists the pages). It is a research prototype and nothing on it is reviewed. `build-site --out var/site/pages` writes the pages; how they are deployed and taken down: `deploy/cloudflare/README.md`. The home page searches citations and headings; the text of a part is searched on that part's page. Parts and titles carry the names the source gives them (a part's heading as its newest snapshot showed it, a title's name from the eCFR's list of titles), as written.

## Screenshots

### Canonical explorer

`build-explorer` writes one offline page over the canonical store. These screenshots were taken from the synthetic "Title 99" fixture corpus (`pilot-fixture`), not from real regulation text, so the sections and the three approved assertions they show are test data. The Industries views read the committed catalog, so their figures are real.

| Overview | Search |
|---|---|
| ![Overview: counts of parts, sections, observed versions and assertions, and the sections whose text changed](docs/images/explorer-overview.png) | ![Search for "quality records": the section list narrows to the match, with the matched words highlighted](docs/images/explorer-search.png) |
| Counts for the whole store, each held part, and the sections whose observed text changed. | Press `/` to search citations, headings and text across all parts. |

| Section text | Changes between observed versions |
|---|---|
| ![A section's text with paragraph designators, its observed versions and status badges](docs/images/explorer-section.png) | ![Changes tab: a section's second observed version compared line by line with the first](docs/images/explorer-changes.png) |
| The text as observed, one card per version. Dates are observation dates, not effective dates. | Added lines in green, removed lines in red, against the version observed before. |

| Timeline | Approved assertions |
|---|---|
| ![Timeline tab: when each version of the section was first and last observed](docs/images/explorer-timeline.png) | ![Assertions tab: two approved obligations with their quotes, flagged for re-review because the quoted text has since changed](docs/images/explorer-assertions.png) |
| When each version was first and last seen in a snapshot. | Approved assertions only, each with its exact quote. One whose quoted text has since changed is flagged for re-review. |

| Industries | One industry profile |
|---|---|
| ![Industries view: the 50 industry profiles with how many of their selected federal parts are held](docs/images/explorer-industries.png) | ![Industry profile for medical devices: the selected federal parts, which are held, and assertion counts](docs/images/explorer-industry.png) |
| The 50 profiles and how many of each one's selected parts are held. A profile is a discovery scope, not applicability. | The parts a profile names, whether each is held, and counts of approved and not-approved assertions. |

| Dark theme | On a phone |
|---|---|
| ![A section's text in the dark theme](docs/images/explorer-dark.png) | <img src="docs/images/explorer-mobile.png" alt="The explorer at phone width: the search box on its own row under the header" width="300"> |

### Seed explorer (v0.1)

`explorer.html` at the repository root is the original offline page over the curated seed table.

![Seed explorer: 45 industries, 34 authorities, 57 instruments and 59 mappings, with search and filters](docs/images/seed-explorer.png)

## Start

Open `explorer.html` in a browser (offline filtering; source links need internet). Or, with Python 3.9+ and no other dependencies:

```sh
python scripts/test.py                          # 3 baseline checks
python scripts/query.py --industry Healthcare
python scripts/query.py --authority FDA
python scripts/query.py --risk 'Money laundering'
python scripts/build.py                         # regenerate every seed export from data/seed.psv
python scripts/make_explorer.py
```

`scripts/build.py` deletes and recreates `data/regulatory_kg.sqlite`. Use it for the seed only.

The full test suite needs the development extras:

```sh
pip install '.[dev]'
python -m pytest
```

Six of those tests open the built explorer page in Chromium, Firefox and WebKit (`tests/browser/`, synthetic pages only). They need Node and Playwright (`cd tests/browser && npm install && npx playwright install chromium firefox webkit`); a browser that is not installed is skipped; CI runs them in a job of their own, where a missing browser is a failure.

## The canonical pipeline

```sh
export PYTHONPATH=src
python -m regkg --workdir var/pilot pilot-fixture     # end-to-end run on synthetic "Title 99" fixtures
python -m regkg --workdir var/pilot history /us/cfr/t99/s900.3
python -m regkg --workdir var/pilot as-of   /us/cfr/t99/s900.3 2026-04-10
python -m regkg --workdir var/pilot diff 2026-01-15 2026-03-01 --part /us/cfr/t99/pt900
python -m regkg --workdir var/pilot approved          # approved assertions only
python -m regkg --workdir var/pilot queue             # everything awaiting a human decision
python -m regkg --workdir var/pilot verify-raw        # re-hash every stored artifact
python -m regkg --workdir var/pilot export-rdf        # approved.ttl / unapproved.ttl + SHACL validation
```

Network access is always explicit:

```sh
python -m regkg --workdir var/live health --live
python -m regkg --workdir var/live fetch-ecfr --title 21 --part 803 --date 2026-12-01 --live
python scripts/fetch_federal_register.py --start 2026-11-01 --end 2026-11-30 --max-pages 30
```

`var/` and `data/staged/` are ignored by Git. Legal text is never committed.

### Corpus: 189 CFR parts

Held parts: all 189 parts the industry catalog names, in 28 titles. The first 14 were 21 CFR 801, 803, 806, 807, 812, 820, 821 and 830 (medical devices), and 18 CFR 39, 31 CFR 1020, 40 CFR 141, 42 CFR 493, 45 CFR 164 and 49 CFR 395 (a cross-title pilot); the next 154 were loaded in the twenty-third session (ADR 0024), and 21 more were added to the catalog and loaded on 2026-12-07 at the owner's request, in a separate working directory (see `data/corpus/README.md`). `data/corpus/` holds five files for each part: a manifest, link proposals, candidates, a retrieval baseline and Federal Register text records. They contain URLs, dates, hashes, offsets and version IDs, and no regulation text. The text itself lives in one git-ignored working directory, `var/all`. To rebuild the corpus locally and check it against the committed manifest:

```sh
python -m regkg --workdir var/all build-corpus --title 21 --part 803 --live      # change log + every snapshot it implies
python -m regkg --workdir var/all verify-corpus data/corpus/us-cfr-t21-pt803.manifest.json
python scripts/fetch_federal_register.py --start 2016-01-01 --end 2026-12-03 --types RULE PRORULE \
       --cfr-title 21 --cfr-part 803 --window-days 4000 --out var/all/staged
python -m regkg --workdir var/all propose-links --title 21 --part 803 --documents <documents.jsonl printed above>
python -m regkg --workdir var/all follow-ups --title 21 --part 803 --documents <documents.jsonl printed above>
python -m regkg --workdir var/all changes --title 21 --part 803
```

One command runs all of those stages for a part and writes its manifest, links, candidates and baseline files, stopping at the first stage that is incomplete:

```bash
python -m regkg --workdir var/all add-part --title 21 --part 806 --live
python -m regkg corpus-status                                                      # what is committed, per part; no network
```

To read what a rule itself says, fetch its text from GovInfo and print the link packet:

```bash
python -m regkg --workdir var/all fetch-fr-text --documents <documents.jsonl> --out data/corpus/us-cfr-t21-pt820.fr-text.json --live
python -m regkg --workdir var/all fetch-fr-text --held-only --documents <documents.jsonl> --out data/corpus/us-cfr-t21-pt820.fr-text.json   # locate again; no network
python -m regkg --workdir var/all link-packet --title 21 --part 820 --documents <documents.jsonl> \
       --fr-text data/corpus/us-cfr-t21-pt820.fr-text.json --out var/all/review/links-820.md
```

`fetch-fr-text` keeps each page in the raw store and refuses a page whose document number is not the one asked for. The packet quotes each candidate rule's DATES statement and its amendatory instructions for the part; it selects no rule and records nothing.

`build-corpus` is resumable and exits non-zero while any snapshot is missing for a reason other than the source not serving that date. `propose-links` lists the final rules that might explain each change and selects none of them. `follow-ups` lists, for each staged final rule, the later staged documents that share its docket, its RIN or a correction reference; a rule with one carries a warning in the link proposals and the change digest until someone has read it. Proposed rules that name the part are listed separately and are never candidates. See `data/corpus/README.md` for what was observed.

### Candidates, review, search, graph and API

```sh
python -m regkg --workdir var/all rebuild-store                                # provisions and versions again from raw artifacts
python -m regkg --workdir var/all adopt-raw <other working directory>         # copy its raw artifacts and staged documents in; no network
python -m regkg --workdir var/all rederive-part --title 21 --part 803 --staged-until 2026-12-03   # committed records again; no network
python -m regkg --workdir var/all extract-candidates --title 21 --part 803     # pattern-matched candidates, unreviewed
python -m regkg --workdir var/all review-packet --out var/all/review_packet.md --part /us/cfr/t21/pt803
python -m regkg --workdir var/all decide <assertion id> --to reviewed --actor <name> --role reviewer
python -m regkg --workdir var/all review-worksheet --part /us/cfr/t21/pt803 --out var/all/review/part-803.csv
python -m regkg --workdir var/all apply-decisions var/all/review/part-803.csv --actor <name> --role reviewer            # a check
python -m regkg --workdir var/all apply-decisions var/all/review/part-803.csv --actor <name> --role reviewer --commit   # records
python -m regkg --workdir var/all propose-link --document <FR number> --fr-text data/corpus/us-cfr-t21-pt820.fr-text.json \
    --provision /us/cfr/t21/s820.1 --start <n> --end <n> --change-event <chg_...> --actor <name>      # a check; --commit records a candidate
python -m regkg --workdir var/all propose-date --document <FR number> --fr-text data/corpus/us-cfr-t21-pt820.fr-text.json \
    --kind effective --date <YYYY-MM-DD> --start <n> --end <n> --whole-document --actor <name>
python -m regkg --workdir var/all link-status --title 21 --part 820            # recorded links by review status; no text
python -m regkg --workdir var/all export-ledger --out var/all/backup/ledger.jsonl   # assertions, evidence, review history
python -m regkg --workdir var/all verify-ledger var/all/backup/ledger.jsonl        # digest and assertion IDs; needs no store
python -m regkg --workdir <another> restore-ledger <ledger file>                         # a check; --commit records all or nothing
python -m regkg --workdir var/all build-search
python -m regkg --workdir var/all search "user facility annual report"
python -m regkg --workdir var/all export-graph                                 # CSV for Neo4j; approved and unapproved apart
python -m regkg --workdir var/all serve                                        # read-only API on 127.0.0.1:8000
python -m regkg --workdir var/all build-explorer                               # offline page: var/all/explorer.html
python -m regkg --workdir var/all check-references                             # internal paragraph references that do not resolve
```

Retrieval, measurement and change impact:

```sh
python -m regkg --workdir var/all retrieve "When must a user facility submit an annual report?"
python -m regkg --workdir var/all benchmark --part /us/cfr/t21/pt803           # heading-to-text baseline
python -m regkg --workdir var/all cross-references /us/cfr/t21/s803.10
python -m regkg --workdir var/all impact --part /us/cfr/t21/pt820 --from 2026-02-03 --to 2026-02-04
python -m regkg --workdir var/all digest --part /us/cfr/t21/pt803 --out var/all/digest-803.md
scripts/neo4j_check.sh var/all/graph                                           # needs Docker; throwaway local container
```

`build-explorer` writes one self-contained page for reading the corpus: an overview, search across all parts, and for each section its observed text, the differences between observed versions, a timeline, cross-references, approved assertions and the source's change-log rows. It has light and dark themes, works from the keyboard (`/` to search, arrow keys in the list) and on a phone, and loads nothing from the network. It contains text, so it stays under `var/`.

`retrieve` returns paragraphs verbatim with citation, version and offsets, plus the provisions they cross-reference. It writes no answer, and abstains when the best passage covers under half of the question's content words. `impact` is a draft for a reviewer: it lists what the snapshots show changed and every assertion that quotes replaced or removed text, and draws no legal conclusion.

Assertions and review decisions cannot be rebuilt from raw artifacts. `export-ledger` writes them to one file; keep a copy away from the working directory, and out of Git, since it quotes text. `restore-ledger` puts them into a store that holds the same text: it compares every quote again, reads document quotes again from the raw store, and refuses any history the review workflow could not have produced. It never overwrites, and restoring a ledger is not review.

After a parser upgrade, `rebuild-store` on the existing store records the new paragraph structure beside the old one, and `structure-changes` lists the assertions that need another look; text, version IDs and assertions are not altered.

`extract-candidates` matches phrases ("must", "shall", "does not apply", …) and quotes the whole paragraph. It decides nothing: every result is a `candidate` until a reviewer and then an approver accept it with `decide`. The review packet contains provision text and stays out of Git.

For more than a handful of decisions, `review-worksheet` writes the queue as a CSV with one row per assertion and two empty columns. A person fills in `decision` (`accept`, `reject` or `dispute`) and `reason`; an empty decision means the row was not looked at. `apply-decisions` checks the whole file and records nothing unless `--commit` is given, and then all rows or none. A row is refused if its quote hash does not match the assertion, if the assertion's status has changed since the worksheet was written, or if the workflow would refuse the same decision made with `decide`. The worksheet contains provision text and can only be written inside the working directory.

`propose-link` is how a person writes down that a final rule amended a provision, after reading the rule in the link packet. The claim quotes the rule itself (normally the amendatory instruction) by character offsets into the text held in the raw store; `propose-date` does the same for an effective or compliance date the person read from the rule. Both show the quote and write nothing without `--commit`, and what they write is a `candidate`: someone else reviews it and an approver approves it, with the same commands as any other assertion. The quote is compared with the stored bytes when the claim is made and again at approval. No command reads a date out of a rule or picks a link. None has been recorded for the real corpus.

`as-of` and `/v1/provision` return what the snapshots showed and, beside it, the approved links and dates for the provision (`confirmed_amendments`). Approved claims are read each time and copied nowhere, so a disputed claim disappears from the next answer. A claim never changes the observed state: if an approved effective date is later than the day the text first appeared, or has passed without the text appearing, the answer says so in a caveat. Each claim keeps the document's own ACTION line; 6 of the 27 documents the Federal Register API types as rules describe themselves as guidance or notification announcements or orders, and the link packet marks them.

The API is GET only and serves `/health`, `/v1/provisions`, `/v1/provision?id=…&as_of=…`, `/v1/history`, `/v1/diff`, `/v1/changes`, `/v1/search` and `/v1/assertions/approved`. It has two modes.

- **Open** (no tokens set): no authentication, loopback addresses only, and it never serves an assertion that is not approved. `serve --host 0.0.0.0` is refused.
- **Token**: set `REGKG_API_READER_TOKEN` and `REGKG_API_REVIEWER_TOKEN` (at least 32 characters each, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"`), or pass `--token-file` with a JSON file only its owner can read. Every `/v1` request then needs `Authorization: Bearer <token>`. A reviewer token also reaches `/v1/review/queue`, which returns the unapproved assertions labelled as unapproved. Decisions are still recorded with `decide`; the API never writes.

The tokens are shared secrets, not user accounts, and the server speaks plain HTTP. Put it behind a TLS-terminating proxy before using it across a network. `docs/SECURITY_REVIEW.md` lists what was checked and what was not.

`build-explorer` writes one self-contained HTML page over the canonical store: text as observed, version history with differences, change-log rows, cross-references and approved assertions. Unapproved assertions appear as a count only. The page contains provision text, so it stays in the git-ignored working directory. The original `explorer.html` (seed data) is unchanged.

The page's script is written as React components (`ui/src/app.jsx`) and bundled with React into `src/regkg/explorer_app.js`, which is committed, so the commands above need Python only. To change the page: `cd ui && npm ci && npm run build`, then commit the source and the bundle together; a test rebuilds the bundle and compares (ADR 0026). The page is still one file that loads nothing.

### Industry catalog: 50 profiles, a dry-run plan and coverage

```sh
python -m regkg list-industries                                   # validate config/ and list the 50 profiles
python -m regkg industry-plan --dry-run --industry healthcare-it --industry cloud
python -m regkg industry-plan --dry-run --all --out var/plan.json # 216 target references -> 189 jobs
python -m regkg industry-coverage --all                           # what is selected, held and missing
```

`config/` holds a taxonomy of 50 industry profiles (`regkg:industry-profile/us/<id>`), aliases for the 45 seed labels, 83 authorities and a registry of 32 sources, of which 4 have an adapter. A profile is a **discovery scope**: candidate CFR parts, authorities, themes and the facts an assessment would need. It does not say that a provision applies to anyone. Every target, alias and NAICS pairing is an unreviewed candidate typed from the expansion brief.

All three commands read files only. `industry-plan` exists only as a dry run: a part named by several industries is one job (45 CFR 164 is named by five), and requests and storage are reported as unknown. Coverage counts the part-level targets a profile names and nothing else: today all 189 selected parts have every record on file, and none is reviewed. `check-targets --live` asks the eCFR's table of contents whether each named part exists (`data/corpus/catalog-target-check.json`: all 189 do); it says nothing about relevance.

Since parser 1.3.0 an image (a formula or figure) is marked in the text as `[image not reproduced: <file name>]` and appendices are provisions of their own kind with unstructured text (ADR 0021). A marked section is known to be incomplete: its image is not read. All held parts are in one store, `var/all`; the first 14 were rebuilt there from the raw artifacts (`adopt-raw`, `rebuild-store`, `rederive-part`; none uses the network). Ranges, statutes and state law in the brief are listed as unresolved and are outside the count. `build-explorer` adds an Industries view from the same report. Decisions: ADRs 0018–0021.

### NAICS reference data

```sh
python -m regkg fetch-naics --live        # Census 2022 code list -> data/reference/ (one request)
python -m regkg verify-naics              # CSV against its manifest and, if held, the raw workbook
python -m regkg check-naics               # do the seed's naics_hint values exist in that vintage?
```

`data/reference/naics-2022.csv` holds the 2,125 codes of the 2022 vintage with level and parent; its manifest records the source URL, retrieval time and hashes. All 43 distinct `naics_hint` values in the seed exist in that vintage (`data/reference/seed-naics-check.json`). That is an existence check: nobody has judged whether each seed industry label matches the official title, and a code never establishes that a regulation applies.

### What the pipeline guarantees

| Property | How |
|---|---|
| Raw bytes are immutable and traceable | content-addressed files, re-hashed on read, with a manifest line per retrieval |
| A provision ID survives a heading change | IDs come from the citation (`/us/cfr/t21/s803.10`), not the label |
| Changed text makes a new version; nothing is erased | versions are content-addressed and the tables reject UPDATE and DELETE |
| Identical input gives identical output | no timestamps in IDs; results do not depend on ingestion order |
| Dates are never invented | a snapshot date is an observation; effective, compliance and publication dates are separate sourced facts, null when unknown |
| Unknown is not "no" | temporal queries and applicability both return `unknown` when evidence is missing or conflicting |
| Unreviewed claims never appear as approved | status comes from an append-only event log; approved items are read through one view; RDF export splits approved from everything else |
| Proposed rules are not treated as law | staged Federal Register documents carry `treat_as_effective_law: false`; a binding claim can be approved only from codified text |
| A quote must be real | a claim is rejected unless its quote equals the stored text at the given offsets |
| A link to a rule is proved by the rule | an `AMENDS` or date claim must quote the Federal Register document from a held raw artifact; the quote is re-checked against the bytes at approval; only a final rule supports it, and a rule's words never ground an obligation |
| Human records can be backed up and put back | the review ledger holds every assertion with its evidence and history; a restore recomputes IDs, re-checks quotes against text and bytes, replays the workflow's rules, and writes all records or none |
| The author cannot approve their own claim | checked in Python and again in SHACL on the export |

### Layout

```
data/               seed.psv, generated seed exports, sources.csv, canonical/ (ID registry, legacy map)
ontology/           schema.ttl (seed), regkg-core.ttl (provisions, versions, assertions), shapes.ttl (SHACL)
scripts/            seed build, explorer, query, Federal Register staging CLI, baseline tests, legacy map
src/regkg/          ids, registry, storage/raw, normalize (eCFR XML parser), store, review, applicability,
                    ingest (http, ecfr, federal_register), graph/rdf_export, pilot, schemas/
config/             industry taxonomy, 50 profiles, aliases, authorities, source registry (hand-edited, validated on load)
migrations/         canonical store schema (additive SQL)
queries/            sample SQL, SPARQL and Cypher for the seed
tests/              unit tests and synthetic fixtures
docs/               BASELINE_AUDIT, IMPLEMENTATION_PLAN, adr/, RECONCILIATION_DESIGN, OPEN_QUESTIONS, sessions/, handoff/
reports/            research report behind the design choices; research_notes/ holds the underlying notes
```

### Agent governance profiles: a design scope for AI agents in each industry

```
PYTHONPATH=src python -m regkg agent-profiles                    # validate and report (files only)
PYTHONPATH=src python -m regkg agent-profiles --write            # regenerate data/agents/ (50 files)
```

`src/regkg/agents/` derives one profile per industry from the catalog: which agent capabilities to open,
which need a named person's approval, which stay closed, and which controls must be on. The schema is
`src/regkg/schemas/agent_governance_profile.schema.json`; the output is `data/agents/*.json`, generated and
diffed in CI, so regenerate it rather than editing it (ADR 0027).

A profile is a **design scope for agents**, the way an industry profile is a discovery scope. It states no
applicability, makes no compliance determination and is not legal advice. The CFR parts in it are the
catalog's unreviewed candidates.

Each profile carries eleven risk flags read off that industry's own authorities and parts (PHI, sensitive
PII, AML and sanctions, export control, CUI, safety-critical, consequential decisions, financial
transactions, clinical judgment, licensed profession, minors' data), 12 to 14 capabilities with a
disposition and a tier, intake facts that must be on record before a gated action, an audit-log and
citation requirement, and blocking evaluation gates.

`src/regkg/agents/decide.py` turns a profile plus a request into `allow`, `allow_with_controls`,
`require_approval` or `deny` with the rule IDs behind it. Agent control of a physical or safety system is
prohibited in all 50; only the 8 industries flagged for financial transactions can move value; a
prohibition cannot be lifted by an approval; an approval must name a person, not a flag; and because
`verified_by_person` is false in all 50, tier 4 capabilities (filings, money movement, binding decisions)
are closed until a person reviews the profile. `record_retention_years` is null in all 50 by design: the
basis names the candidate recordkeeping parts instead of inventing a number.

`policy/industry_agent.rego` mirrors those rules for OPA. It has never been executed here and no test
covers it; see `policy/README.md`.

## Seed layer: provenance and limitations

SQLite: `data/regulatory_kg.sqlite`, with `queries/examples.sql`. RDF/Turtle uses reified statements only, with `queries/examples.rq`. Neo4j: copy `data/nodes.csv` and `data/edges.csv` to the import directory and use `queries/neo4j.cypher`; this import has never been run against a live Neo4j instance. The namespace `https://example.org/regkg/` is a placeholder; replace it before publishing linked data. `POTENTIALLY_SUBJECT_TO` deliberately does not assert unconditional applicability.

`source_family_checked` means the relevant rule family or program was checked against official pages, not that every provision or summary was legally validated. `part_level_pointer_unverified` means a reference is a curated candidate whose exact applicability and current text need review. Risks and evidence are analyst suggestions (`analyst_inference`), not required controls. The seed has no verified section-level obligations, company records, enforcement events, state-specific rules, EU laws or restriction scores, and no publication or effective dates. No industry ranking is asserted. NAICS hints are approximate, not a crosswalk.

## Canonical layer: limitations

- **No reviewed content.** Every fixture is synthetic and labelled so. The pilot corpus is real text held locally. The only assertions about real law are unreviewed, pattern-matched candidates; none is approved.
- **Paragraph hierarchy is inferred.** The XML has flat paragraphs. The parser flags what it cannot place and assigns no ID there, but a clean parse is not an expert-verified one. 56 sections are kept as unstructured text. Appendices are held as unstructured text with no paragraph addresses. Reserved section ranges are reported and skipped.
- **Images are marked, not read.** Where the source gives a formula or figure as an image, the text has `[image not reproduced: <file name>]` (160 markers in 17 provisions). Those provisions are incomplete. Superscripts and subscripts are written in plain-text form (`10^3`, `CT_99.9`, `H_{2}O`). The `search` command also tries a term such as "Cl2" as the adjacent words "Cl 2", so it finds "Cl_2"; a number typed whole ("103" for "10^3") is not found. The explorer page's filter is widened the same way. Tables are flattened into rows.
- **eCFR is not an official legal edition**, and the date it shows a change can differ from the Federal Register effective date. See `docs/adr/0003-temporal-model.md`.
- **Only the eCFR XML shape is parsed.** The annual CFR edition on GovInfo uses another schema.
- **Federal Register staging is metadata only.** It has been run live once per held part, narrowed to that part; a broad date-range run has only been tested against a simulated API.
- **Federal Register text is located, not interpreted.** 6,095 document records are held for the 189 parts (5,078 distinct documents; a document that amends several parts is recorded under each). The locator finds no amendatory instruction in 1,782 of those records; in the cross-title pilot, where this was looked at, 28 of 75 printed no instruction mark at all, being notifications, waivers, determinations and the like that the API types "Rule". It finds passages and does not say what they do. Proposed rules are not fetched.
- **Follow-up warnings are keyword and identifier matches.** A later document is listed because it shares a docket or RIN, not because anyone confirmed it modifies the rule. Only staged documents can be found (rules and proposed rules listed under the same CFR part), so no warning does not mean no follow-up. Notices are not staged.
- **Links between rules and codified text are proposals.** `propose-links` lists candidates from dates and from the eCFR's own amendment pointers. The means to record a confirmed link and a date exist since the fourteenth session; none has been recorded, so no link has been reviewed and no legal effective date is held. An approved link or date would appear in `as-of` answers, with a caveat where it disagrees with a snapshot; with none approved, the answer says so. Removals, corrections, delays and stays have no record of their own.
- **The device corpus starts in 2020.** The eCFR change log begins at 2016-12-30 but the eCFR did not serve that date or the day before, so the earliest text held is the 2020-04-01 snapshot.
- **Candidates are pattern matches.** 584 exist on current text for the eight device parts and 2,538 for the six others; none has been reviewed. Appendices and unstructured sections yield none. Two sections whose paragraph structure the parser could not establish (§§ 801.3, 830.3) have none. A duty stated without one of the matched phrases is not found; how many are missed or wrong is unmeasured.
- **The ledger is a backup, not proof.** Its digest shows a file is complete, not who wrote it. It is only as safe as the place it is kept, and no off-machine copy is made by the software.
- **Authentication is two shared tokens.** No user accounts, expiry, rate limiting, audit log of reads, or TLS. Reviewer and approver identities in the `decide` command are still strings supplied by the caller. The security review in `docs/SECURITY_REVIEW.md` was done by the author of the code, not independently.
- **The Neo4j loader is lightly verified.** `queries/neo4j_canonical.cypher` was run against Neo4j 5 community in a local container (again in the fourteenth session, after it gained two edge types); node and relationship counts matched the CSV for the real export and for a synthetic one holding an approved link. No other version, no large graph, no query workload.
- **Retrieval is lexical only** (SQLite FTS5), with no generated answers and no semantic search. The only measurement is a heading-to-text baseline (`data/corpus/README.md`): on the 14-part index the right section ranked first for 12 of 26 headings in part 803, and for between 16% and 66% of headings across the parts. That is not a relevance judgement by a person and says nothing about legal questions.
- **Cross-references cover the standard written forms only** ("§ 803.33", "part 807", "21 CFR 820.30"). "Section 5", "this subpart" and statute cites are not resolved. Adding cited sections to results did not improve the baseline.
- **Impact reports are drafts.** They compare text; they do not say what a change means or when it took effect.
- **The NAICS data is a reference, not a crosswalk.** The seed's hints are confirmed to be real 2022 codes; the pairing of industry label and code is unreviewed, and several labels are narrower than the official title they point to (for example "Cannabis" at 1114, "Firearms manufacturing" at 3329). No provision is linked to a code. Other vintages and concordances between vintages are not loaded.
- **Not built:** a job runner for the industry plan, the content of images, LLM extraction, semantic retrieval, a reviewed industry-to-provision crosswalk, RegData import, company or enforcement data, user accounts.
- API field meanings for eCFR and the Federal Register were inferred from live responses; the official documentation pages refused automated access. See `reports/`.

## Where next

`docs/IMPLEMENTATION_PLAN.md` has the phased plan and the next task. `docs/OPEN_QUESTIONS.md` lists what is unresolved.
