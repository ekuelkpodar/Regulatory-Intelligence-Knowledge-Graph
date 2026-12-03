# Programmatic ingestion of CFR text from eCFR and GovInfo (state as of 2026-12-03)

Method note for the report writer. Most facts below were verified by live HTTP requests on 2026-12-03 against `www.ecfr.gov/api/...`, `www.govinfo.gov/bulkdata/...`, `api.govinfo.gov` (DEMO_KEY) and `www.federalregister.gov/api/v1/...`. Where a citation is an API URL, the stated fact is what that URL returned on that day. **Blocked:** every HTML page on ecfr.gov and federalregister.gov (including `/developers/documentation/api/v1`, its `.json` Swagger file, and all `/reader-aids/...` pages) returned `302 -> https://unblock.federalregister.gov/` (CAPTCHA wall) to automated clients. So the official eCFR Swagger text was NOT read directly; endpoint behaviour is documented from live probing, and reader-aid statements come from search-engine snippets only (marked as such).

## 1. eCFR API endpoints (versioner v1, search v1, admin v1): URL patterns, parameters, date semantics, formats

### Takeaway
The JSON/XML API under `https://www.ecfr.gov/api/` is open (no key) and is the only sanctioned programmatic path; three services exist (versioner, search, admin) plus an HTML renderer that is CAPTCHA-walled. Every content request is addressed by `{date}` + `title-{N}` + optional hierarchy filters, and a date is valid only if it is on or before the title's `up_to_date_as_of` and on or after roughly 2016-12-30/2017-01-01.

### Cited Findings

**Versioner v1 (base `https://www.ecfr.gov/api/versioner/v1`)**
- `GET /titles.json` returns `{"titles":[{number,name,latest_amended_on,latest_issue_date,up_to_date_as_of,reserved}], "meta":{"date":"2026-12-01","import_in_progress":false}}`. On 2026-12-03 Title 21 was `latest_amended_on 2026-11-30, latest_issue_date 2026-11-30, up_to_date_as_of 2026-12-01`; Title 1 was `latest_amended_on 2022-12-29, latest_issue_date 2026-08-10`; Title 35 is `reserved:true` with null dates. — [titles.json](https://www.ecfr.gov/api/versioner/v1/titles.json)
- `GET /full/{YYYY-MM-DD}/title-{N}.xml?part=&subpart=&section=` (also accepts the other hierarchy levels) returns the XML subtree. Verified for `?part=820`, `?part=820&section=820.10`, `title-45.xml?part=164&section=164.512`. — [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)
- The `full` endpoint **requires compression**: without an `Accept-Encoding` header it returns HTTP 406 with body `<error><message>This endpoint requires response compression. Send an Accept-Encoding header that permits compression.</message><supportCode>11</supportCode></error>`. With `curl --compressed` it returns 200. — [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820)
- A date after the title's latest issue returns 404 JSON: `{"error":"The requested date 2026-12-02 is past the title's most recent issue date of 2026-12-01, see https://www.ecfr.gov/api/versioner/v1/titles for details"}`. A date before coverage returns 404 `{"error":"No matching content found."}` (tested 2016-06-01). — [full, future date](https://www.ecfr.gov/api/versioner/v1/full/2026-12-02/title-21.xml?part=820&section=820.1)
- `GET /structure/{date}/title-{N}.json?part=...` returns a nested tree of `{identifier,label,label_level,label_description,reserved,type,size,children}`; parts/subparts/sections add `volumes` (annual-edition volume, e.g. `["8"]`); chapters/parts add `descendant_range` (e.g. `"820.1 – 820.45"`); sections add `received_on` (ISO timestamp with offset, e.g. `2026-02-06T17:00:04-0500`). `type` values seen: `title, chapter, subchapter, part, subpart, section`. A reserved subpart range appears as identifier `C-O`, `reserved:true`, `size:0`; a reserved section range appears as identifier `820.20-820.30`. — [structure, part 820](https://www.ecfr.gov/api/versioner/v1/structure/2026-12-01/title-21.json?part=820)
- `GET /ancestry/{date}/title-{N}.json?part=&section=` returns `{"ancestors":[...]}` — the same node objects, root to leaf (title, chapter I, subchapter H, part 820, subpart A, section 820.10). — [ancestry](https://www.ecfr.gov/api/versioner/v1/ancestry/2026-12-01/title-21.json?part=820&section=820.10)
- `GET /versions/title-{N}.json?part=&section=&subpart=...` returns `{"content_versions":[{date,amendment_date,issue_date,identifier,name,part,substantive,removed,subpart,title,type}], "meta":{title,part,result_count,latest_amendment_date,latest_issue_date}}`. `result_count` is a string. `type` is `section` or `appendix`. Date filters use bracket syntax: `issue_date[gte]=2026-01-01`, `issue_date[on]=2026-02-02` (both verified; echoed back in `meta.issue_date`). — [versions, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- Third-party mirrors of the official OpenAPI list exactly five versioner GET operations: ancestry, full, structure, titles, versions. — [apis.io listing](https://apis.io/apis/ecfr/ecfr-versioner-service-api/)

**Search v1 (base `https://www.ecfr.gov/api/search/v1`)** — all verified live with `query=ISO 13485`
- `GET /results?query=&per_page=&page=&date=&hierarchy[title]=21&hierarchy[part]=820` returns `{"results":[{starts_on,ends_on,type,hierarchy{title,subtitle,chapter,subchapter,part,subpart,subject_group,section,appendix},hierarchy_headings,headings,full_text_excerpt,score,structure_index,reserved,removed,change_types}], "meta":{current_page,total_pages,total_count,max_score,description}}`. `ends_on:null` means the version is current; `change_types` example: `["effective"]`; matches are wrapped in `<strong>` in `headings`/excerpts. — [search results](https://www.ecfr.gov/api/search/v1/results?query=quality+management+system&per_page=2)
- `GET /count` -> `{"meta":{"total_count":9,"description":"Changes to sections matching 'ISO 13485'"}}`; `GET /summary` -> description only; `GET /counts/daily` -> `{"dates":{"2026-02-04":6,"2024-02-02":1,...}}`; `GET /counts/titles` -> `{"titles":{"21":9}}`; `GET /counts/hierarchy` -> nested `{level,hierarchy,hierarchy_heading,heading,structure_index,count,max_score,children}`; `GET /suggestions` -> `{"suggestions":[]}`. — [search count](https://www.ecfr.gov/api/search/v1/count?query=ISO+13485)

**Admin v1 (base `https://www.ecfr.gov/api/admin/v1`)**
- `GET /agencies.json` -> `{"agencies":[{name,short_name,display_name,sortable_name,slug,children[],cfr_references[{title,chapter|subtitle}]}]}`; 153 top-level agencies. FDA is a child of HHS with `cfr_references:[{"title":21,"chapter":"I"}]`; HHS itself maps to `45 subtitle A` among others. — [agencies.json](https://www.ecfr.gov/api/admin/v1/agencies.json)
- `GET /corrections/title/{N}.json` -> `{"ecfr_corrections":[{id,cfr_references[{cfr_reference,hierarchy}],corrective_action,error_corrected,error_occurred,fr_citation,position,display_in_toc,title,year,last_modified}]}`; 121 entries for Title 21. `GET /corrections.json?title=&date=` also works (returned an empty list for `date=2026-12-01`). — [corrections, title 21](https://www.ecfr.gov/api/admin/v1/corrections/title/21.json)

**Renderer v1**
- `GET /api/renderer/v1/content/enhanced/{date}/title-{N}?part=&section=` (HTML) returned 302 to the CAPTCHA wall for an automated client; robots.txt also disallows `/api/renderer/v1/content/` and `/api/versioner/v1/full/`. — [ecfr robots.txt](https://www.ecfr.gov/robots.txt)

**Date semantics (observed)**
- `titles.json`: `up_to_date_as_of` is the last date for which the title is known complete (the max valid `{date}`); `latest_issue_date` is the last date on which any content of the title was issued; `latest_amended_on` is the last amendment date. They differ: Title 1 was last amended 2022-12-29 but last issued 2026-08-10. — [titles.json](https://www.ecfr.gov/api/versioner/v1/titles.json)
- In all `content_versions` rows inspected for 21 CFR 820, 803, 11 and 45 CFR 164, `date == amendment_date`. `issue_date` is later than `amendment_date` only on `substantive:false` rows (e.g. 820.3 `amendment_date 2016-12-30, issue_date 2023-03-30, substantive false`; 164 Appendix A re-issued 2023-03-30 with the name changing from " - " to "—"). — [versions, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820); [versions, 45 CFR 164](https://www.ecfr.gov/api/versioner/v1/versions/title-45.json?part=164)
- Per OFR, the eCFR is updated daily and is "generally ... current within two business days." — [NARA About the e-CFR](https://www.archives.gov/federal-register/cfr/about-ecfr)

### Inferences
- `amendment_date` = date the change takes legal effect in the codification (the "as of" date to pass to `/full/{date}`); `issue_date` = date the eCFR editors issued that rendition. A non-substantive row is an editorial re-issue (markup/typography) of an existing amendment state, so a pipeline should key legal versions on `(identifier, amendment_date)` and treat `issue_date`/`substantive=false` as artifact revisions that change the hash but not the law. This is inferred from data, not from official text.
- Poll `titles.json` first; skip work when `meta.import_in_progress` is true and never request a date beyond `up_to_date_as_of`.
- With curl, use `-g` (or percent-encode `%5B`/`%5D`) for the bracket parameters.

### Gaps
- The official Swagger/OpenAPI text (parameter descriptions, any documented limits) at `https://www.ecfr.gov/developers/documentation/api/v1` could not be fetched (CAPTCHA redirect). The full list of accepted query parameters (e.g. `subtitle`, `chapter`, `subchapter`, `appendix`, `last_modified_*`, `order`, `agency_slugs[]` on search) is therefore unverified.
- Official definitions of `date` vs `amendment_date` vs `issue_date` were not read; the semantics above are empirical.

## 2. eCFR full-text XML structure and nested-paragraph resolution

### Takeaway
eCFR XML is SGML-derived: `DIV1..DIV9` with fixed TYPE mapping carry the hierarchy down to section/appendix, and everything below a section is a flat run of `<P>` elements whose `(a)(1)(i)(A)(1)(i)` nesting must be reconstructed from the marker text. The API XML and the GovInfo bulk XML are the same vocabulary but differ in attributes and bytes, and even the API's own bytes differ between part-level and section-level requests.

### Cited Findings

**Element model (GPO e-CFR XML User Guide, v1.0 Aug 2015)**
- Fixed mapping: `DIV1=TITLE, DIV2=SUBTITLE, DIV3=CHAPTER, DIV4=SUBCHAP, DIV5=PART, DIV6=SUBPART, DIV7=SUBJGRP, DIV8=SECTION, DIV9=APPENDIX`. Higher-numbered DIVs nest in lower ones but levels may be skipped (DIV8 directly under DIV5). — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- On `DIV1`, `N` is the **volume number**, not the title number (a multi-volume title has several `DIV1` blocks). `NODE` "is a structured value for internal use and may be changed at any time, so it should not be relied on." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- "the numbering scheme is hardcoded in the content and there is no nesting of elements to preserve indentation levels ... this is not deducible from the XML syntax alone." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- Outer wrapper of bulk files: `DLPSTEXTCLASS > HEADER(FILEDESC...) + TEXT > BODY > ECFRBRWS > AMDDATE, DIV1...`. — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- `<E T="..">` emphasis codes: `01` roman, `02` bold, `03` italic, `04`/`05` caps-small-caps, `51`/`52` superior/inferior. `EDNOTE` = editorial note and `EFFDNOT` = effective date note, each starting with `<HED>` then `<PSPACE>`. `FP`, `FP-1`, `FP-2`, `FP-DASH`, `FP1-2`, `FP2` are flush-paragraph variants. Images are `<img src=".../graphics/x.gif"/>` with PDFs in a graphics zip. — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)

**What the live files actually contain (2026-12-01 data)**
- Tag frequencies in bulk `ECFR-title21.xml`: `P 68238, I 31000, TD 24894, HEAD 9805, DIV8 8437, E 6382, CITA 5217, FP-1 4336, DIV 1336, DIV6 951, EXTRACT 544, FP 425, SOURCE 314, DIV5 275, AUTH 267, XREF 150, FP-DASH 145, img 138, EDNOTE 126, DIV7 102, FTNT 53, EFFDNOT 23, NOTE 22, APPRO 17, STARS 7, DIV9 5, SECAUTH 2`, plus `HD1/HD2/HD3`, `P2`, `P1`, `P-DASH`, `SU`, `sup`, `br`, `LI`, HTML `TABLE/TR/TH/TD`. Italic is overwhelmingly `<I>` and not `<E T="03">`. — [ECFR-title21.xml](https://www.govinfo.gov/bulkdata/ECFR/title-21/ECFR-title21.xml)
- Bulk form of a part header: `<DIV5 N="820" NODE="21:8.0.1.1.12" TYPE="PART">`, section `<DIV8 N="§ 820.1" NODE="21:8.0.1.1.12.1.1.1" TYPE="SECTION">` with `<HEAD>§ 820.1   Scope.</HEAD>` (three spaces). Declared encoding is UTF-8 (the 2015 guide says ISO-8859-1). — [ECFR-title21.xml](https://www.govinfo.gov/bulkdata/ECFR/title-21/ECFR-title21.xml)
- API form of the same nodes: `<DIV5 N="820" TYPE="PART" VOLUME="8" hierarchy_metadata="...">`, `<DIV8 N="820.10" TYPE="SECTION" hierarchy_metadata='{"path":"/on/_SUBSTITUTE_DATE_/title-21/section-820.10","citation":"21 CFR 820.10"}'>` — **no `NODE`**, `N` has **no "§ " prefix**, `VOLUME` added on part/subpart, `HEAD` has single spaces. — [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820)
- Byte-level instability inside the API: a part-level response is `application/xml`, prolog `<?xml version="1.0"?>`, numeric character references (`&#xA7;`, `&#x2014;`), and `hierarchy_metadata` on DIV5/DIV6 **double-escaped** (`&amp;quot;`); a section-level response is `text/xml`, prolog `<?xml version="1.0" encoding="UTF-8"?> `, literal UTF-8 characters, single-escaped `&quot;`. — [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820); [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)
- Part preamble: `<AUTH><HED>Authority:</HED><PSPACE>21 U.S.C. 351, ...</PSPACE></AUTH>` then `<SOURCE><HED>Source:</HED><PSPACE>89 FR 7523, Feb. 2, 2024, unless otherwise noted.</PSPACE></SOURCE>`. Section source credit: `<CITA TYPE="N">[61 FR 52654, Oct. 7, 1996, as amended at 78 FR 58822, Sept. 24, 2013]</CITA>` as the last child of the DIV8. — [full, part 820 on 2026-02-01](https://www.ecfr.gov/api/versioner/v1/full/2026-02-01/title-21.xml?part=820)
- Pending-amendment pointer: `<XREF ID="20241015" REFID="9" AMDINSN="1">Link to an amendment published at 89 FR 82945, Oct. 15, 2024.</XREF>` appears inside a section between publication and effectiveness. — [full, 820.3 on 2024-10-15](https://www.ecfr.gov/api/versioner/v1/full/2024-10-15/title-21.xml?part=820&section=820.3)
- Tables are HTML-like: `<DIV width="100%"><DIV class="gpotbl_div"><TABLE class="gpo_table" ...><CAPTION><P class="title">Table 1 to Paragraph (<E T="01">c</E>)(2)</P></CAPTION><THEAD>...<TBODY><TR><TD class="left border-right-single">868.6810</TD>...`. Note lower-numbered generic `DIV` (no digit) is a layout wrapper, not hierarchy. — [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)

**Realistic SECTION sample (verbatim from the API, 2026-12-01, table elided)**
```xml
<?xml version="1.0" encoding="UTF-8"?>
<DIV8 N="820.10" TYPE="SECTION" hierarchy_metadata="{&quot;path&quot;:&quot;/on/_SUBSTITUTE_DATE_/title-21/section-820.10&quot;,&quot;citation&quot;:&quot;21 CFR 820.10&quot;}">
<HEAD>§ 820.10 Requirements for a quality management system.</HEAD>
<P>A manufacturer subject to this part as described by § 820.1(a) must:</P>
<P>(a) <I>Document.</I> Document a quality management system that complies with the applicable requirements of ISO 13485 (incorporated by reference, see § 820.7) and other applicable requirements of this part; and</P>
<P>(b) <I>Applicable regulatory requirements.</I> Comply, as appropriate, with the other applicable regulatory requirements in this title, including, but not limited to the following, to fully comply with the listed ISO 13485 Clause:</P>
<P>(1) For Clause 7.5.8 in ISO 13485, Identification, the manufacturer must document a system to assign unique device identification to the medical device in accordance with the requirements of part 830 of this chapter.</P>
...
<P>(c) <I>Design and development.</I> Manufacturers of class II, class III, and those class I devices listed in paragraph (c)(1) of this section and table 1 to paragraph (c)(2) of this section must comply with ...</P>
<P>(1) Devices automated with computer software; and</P>
<P>(2) The devices listed in the following table:</P>
<DIV width="100%"><DIV class="gpotbl_div"><TABLE ...>...</TABLE></DIV></DIV>
<P>(d) <I>Devices that support or sustain life.</I> ...</P>
<P>(e) <I>Enforcement.</I> ...</P>
</DIV8>
```
— [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)

**Paragraph-marker patterns seen in the pilot parts (parser fixtures)**
- Unmarked intro paragraph before `(a)` (820.10, 820.7, 164.512). — [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)
- Two markers in one `<P>`, with an italic heading between them: `<P>(a) <I>Standard: Uses and disclosures required by law.</I> (1) A covered entity may ...` and em-dash form `<P>(b) <I>Standard: ...</I>—(1) <I>Permitted uses and disclosures.</I> A covered entity ...`. — [full, 45 CFR 164.512](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-45.xml?part=164&section=164.512)
- Levels 5 and 6 carry the italics **inside the parentheses**: `<P>(<I>1</I>) The information sought is relevant ...`, following `(f)(1)(ii)(C)`. This is the machine-readable discriminator between level-2 `(1)` and level-5 `(1)`, and between level-3 `(i)` and level-6 `(i)`. — [full, 45 CFR 164.512](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-45.xml?part=164&section=164.512)
- Definitions sections can have no markers at all, or mix them: 820.3 (current) has `(a)` intro then unmarked `<P><I>Batch</I> or <I>lot</I> means ...` paragraphs. — [full, 820.3](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.3)
- Cross-references inside text use the same parenthesised syntax (`§ 820.1(a)`, `paragraph (c)(1) of this section`), so markers must only be recognised at paragraph start. — [full, section 820.10](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820&section=820.10)

**Hierarchy heuristics used by others**
- LII (Cornell) uses the canonical order in 1 CFR 21.11(h) — six levels alternating lowercase letter, arabic numeral, lowercase roman, then uppercase letter, with italic numeral and italic roman at levels 5-6 — to assign depth. A one-marker-per-paragraph approach "worked fine for only about 60% of the random selection of sections"; "the main reason for failure was the presence of multiple enumerators within a single paragraph"; they built a pattern library and tagged 13,563 such nested paragraphs in Title 26 alone, and noted "there are actually 8 levels of nesting to be had, not 6." — [LII: A look at indentation](https://blog.law.cornell.edu/tech/2015/10/23/a-look-at-indentation)
- eregs `regulations-parser` treats depth as a **constraint-satisfaction problem** (python-constraint `Problem`): each paragraph gets variables `(type, idx, depth)`; marker types are `lower, upper, ints, roman, upper_roman, em_ints, em_roman, stars, markerless`. An ambiguous marker such as `i` is simply allowed to be either `lower[8]` or `roman[0]` and the solver keeps only assignments consistent with neighbours. — [markers.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/markers.py); [derive.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/derive.py)
- In that parser `lower` deliberately excludes the doubled letter `ii` (`tuple(a + a for a in ascii_lowercase if a != 'i')`) so `(ii)` is always roman; emphasised markers are kept as `<E T="03">1</E>` precisely "to distinguish them from previous levels." — [markers.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/markers.py)
- Its constraints: type must match marker; a marker must continue the previous sequence at its depth or start a new one at index 0 one level deeper; all markers under one parent share a type; an optional `depth_type_order` pins the expected type per depth. Remaining solutions are ranked by heuristics: `prefer_multiple_children` (dock a paragraph with exactly one child), `prefer_diff_types_diff_levels`, `prefer_shallow_depths`, `prefer_no_markerless_sandwich`. — [rules.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/rules.py); [heuristics.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/heuristics.py)
- The eregs docs concede that without marker/header guidance the parser "must make assumptions about the hierarchy of paragraphs ... not always accurate"; markerless paragraphs get synthetic ids like `p1`. — [regulations-parser docs](https://regulation-parser.readthedocs.io/en/latest/deeper/)

### Inferences
- A deterministic resolver for the pilot can be a stack machine instead of a solver: (1) tokenise leading markers of each `<P>` (allow several, separated by optional `<I>heading</I>` and `—`); (2) classify with italics-in-parens as a hard signal (`(<I>1</I>)` = level 5, `(<I>i</I>)` = level 6); (3) resolve `(i)`: roman if the open level-2 ancestor has no level-3 child yet or the previous level-3 sibling is absent and next sibling is `(ii)`; letter if the previous level-1 sibling is `(h)`. Same rule family for `(v)`, `(x)`, `(l)`, `(c)`, `(d)`, `(m)` and for uppercase `(I)`. One-paragraph lookahead ((ii) vs (j)) settles nearly all cases; emit an explicit `ambiguous` flag rather than guessing when it does not.
- Hash two things separately: the raw response bytes (provenance) and a canonical form (parse, drop `hierarchy_metadata`/`NODE`, NFC-normalise text, collapse whitespace), because raw bytes vary with request granularity, escaping and bulk-vs-API source even when the law is unchanged.
- Always fetch fixtures at one fixed granularity (recommend part-level) so byte hashes are comparable over time.

### Gaps
- No official schema (DTD/XSD) for the API flavour of eCFR XML was found; the `hierarchy_metadata` and `VOLUME` attributes are undocumented in the 2015 GPO guide.
- No published accuracy figure exists for eregs or LII final algorithms on Title 21/45.

## 3. GovInfo bulk data: ECFR collection vs annual CFR collection, package IDs, GovInfo API, schema differences, cadence

### Takeaway
GovInfo offers two different products: `ECFR` (one current-only XML per title, overwritten on update, same DIV vocabulary as ecfr.gov) and `CFR` (the annual edition per title-volume back to 1996, a different `CFRDOC` schema with `SECTION/SECTNO/SUBJECT`). Only the annual edition's PDF/text is official; for point-in-time history the eCFR API is required because GovInfo keeps no ECFR back-versions.

### Cited Findings
- ECFR bulk URL pattern: `https://www.govinfo.gov/bulkdata/ECFR/title-21/ECFR-title21.xml` plus `ECFR-title21-graphics.zip`; directory listings are available as JSON at `https://www.govinfo.gov/bulkdata/json/ECFR/title-21` (send `Accept: application/json`), giving `name, link, size, formattedLastModifiedTime, mimeType`. On 2026-12-03 Title 21 was 21,823,783 bytes, modified "01-Dec-2026 21:32". — [bulkdata JSON listing](https://www.govinfo.gov/bulkdata/json/ECFR/title-21)
- "Only the most recent e-CFR data will be available at endpoints on the FDsys Bulk Data Repository. Please see www.ecfr.gov to search and browse a point in time edition." OFR updates "on an irregular basis that can be as frequent as every day." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- The bulk ECFR file carries one `<AMDDATE>` per volume block; on 2026-12-03 Title 21 showed `Nov. 10, 2026`, `Oct. 13, 2026 (fm)`, `Sept. 25, 2026 (fm)` across volumes while the eCFR API reported the title amended 2026-11-30 — AMDDATE is per volume and is not a reliable whole-title currency stamp. — [ECFR-title21.xml](https://www.govinfo.gov/bulkdata/ECFR/title-21/ECFR-title21.xml); [titles.json](https://www.ecfr.gov/api/versioner/v1/titles.json)
- GovInfo API package IDs for ECFR are `ECFR-title{N}` (e.g. `ECFR-title12`, `dateIssued 2026-12-01`, `lastModified 2026-12-02T21:54:59Z`); 22 ECFR packages were modified since 2026-11-25. — [collections/ECFR](https://api.govinfo.gov/collections/ECFR/2026-11-25T00:00:00Z?offsetMark=*&pageSize=3&api_key=DEMO_KEY)
- Annual CFR bulk: `https://www.govinfo.gov/bulkdata/CFR/{year}/title-{N}/CFR-{year}-title{N}-vol{V}.xml`, plus a per-title zip `CFR-2025-title-21.zip`; years 1996-2026 are listed. Title 21 for 2025 has 9 volumes; part 820 is in vol 8 ("Parts 800 to 1299", "Revised as of April 1, 2025"). — [bulkdata CFR 2025 title 21](https://www.govinfo.gov/bulkdata/json/CFR/2025/title-21)
- As of 2026-12-03 the 2026 annual edition in bulk contained only titles 2, 3, 5, 6, 7, 9-16; Title 21 (April 1 revision) 2026 was not yet posted (`/CFR/2026/title-21` returned "The Requested Resource could not be found"). The newest official Title 21 text therefore still shows the pre-QMSR part 820. — [bulkdata CFR 2026](https://www.govinfo.gov/bulkdata/json/CFR/2026)
- Annual files are re-posted: CFR-2025 Title 21 volumes carried last-modified dates of 11-30 Nov 2026, and the API `lastModified` for `CFR-2025-title21-vol8` was `2026-11-30T16:58:26Z`. — [package summary](https://api.govinfo.gov/packages/CFR-2025-title21-vol8/summary?api_key=DEMO_KEY)
- Annual package/granule IDs: package `CFR-2025-title21-vol8`; section granule `CFR-2025-title21-vol8-sec820-5`; chapter node `CFR-2025-title21-vol8-chapI`. Package summary exposes `dateIssued 2025-04-01`, `partRange {from 800,to 1299}`, `volumeCount 9`, `suDocClassNumber`, and download links `xml, htm, pdf, mods, premis, zip, xhtml`; granule summary exposes `leafRange`, `granuleClass CONTENT|NODE|TOC`, per-granule `xml/pdf/mods/xhtml`. Vol 8 has 2,134 granules. — [granule summary](https://api.govinfo.gov/packages/CFR-2025-title21-vol8/granules/CFR-2025-title21-vol8-sec820-5/summary?api_key=DEMO_KEY)
- Annual schema: root `<CFRDOC xsi:noNamespaceSchemaLocation="CFRMergedXML.xsd">` with `AMDDATE`, `FMTR` (title page, `OENOTICE` official-edition notice), `TITLE > CHAPTER > SUBCHAP > PART > SUBPART > SECTION`, `BMTR` (finding aids). Part: `<PART><EAR>Pt. 820</EAR><HD SOURCE="HED">PART 820—QUALITY SYSTEM REGULATION</HD><CONTENTS>...<AUTH><HD SOURCE="HED">Authority:</HD><P>...</P></AUTH><SOURCE>...`. Section: `<SECTION><SECTNO>§ 820.5</SECTNO><SUBJECT>Quality system.</SUBJECT><P>...</P><CITA>...</CITA></SECTION>`. Italic is `<E T="03">`; tables are `GPOTABLE/BOXHD/CHED/ROW/ENT`; page breaks are `<PRTPAGE P="171"/>` inline. — [CFR-2025-title21-vol8.xml](https://www.govinfo.gov/bulkdata/CFR/2025/title-21/CFR-2025-title21-vol8.xml); [CFR-XML User Guide](https://github.com/usgpo/bulk-data/blob/main/CFR-XML_User-Guide.md)
- The annual edition shows not-yet-effective rules as notes, not text replacement: `<EXT-XREF HREF="20240202" REFID="24">Link to an amendment published at 89 FR 7523, Feb. 2, 2024.</EXT-XREF>` and `<EFFDNOTP><HD SOURCE="HED">Effective Date Note:</HD><P>At 89 FR 7523, Feb. 2, 2024, part 820 was revised, effective Feb. 2, 2026. For the convenience of the user, the new part 820 follows the te[xt of this part]...`. — [CFR-2025-title21-vol8.xml](https://www.govinfo.gov/bulkdata/CFR/2025/title-21/CFR-2025-title21-vol8.xml)
- GovInfo API (OpenAPI at `https://api.govinfo.gov/api-docs`, version 2.0) operations: `GET /collections`, `/collections/{collection}/{lastModifiedStartDate}[/{lastModifiedEndDate}]`, `/published/{dateIssuedStartDate}[/{end}]`, `/packages/{packageId}/summary`, `/packages/{packageId}/granules` (params `offsetMark, pageSize, md5, granuleClass`), `/packages/{packageId}/granules/{granuleId}/summary`, `/related/{accessId}[/{collection}]`, `POST /search`. Pagination is cursor-based (`offsetMark=*`, follow `nextPage`). An api.data.gov key is required (`?api_key=` or `X-Api-Key`). — [GovInfo api-docs](https://api.govinfo.gov/api-docs)
- GovInfo API default limits for regular keys: "36,000 requests per hour (Primary Rate limit), 1,200 requests per minute, 40 requests per second", rolling hourly; over-limit returns 429; headers `X-RateLimit-Limit`/`X-RateLimit-Remaining`. `DEMO_KEY` is far lower (observed `x-ratelimit-limit: 10`, exhausted after ~10 calls). — [usgpo/api README](https://github.com/usgpo/api/blob/main/README.md); contradicted in part by the generic 1,000/hour default in [api.data.gov developer manual](https://api.data.gov/docs/developer-manual)

**Schema differences in one table**

| Aspect | eCFR API XML | GovInfo ECFR bulk | GovInfo annual CFR |
| --- | --- | --- | --- |
| Root | bare `DIVn` subtree | `DLPSTEXTCLASS/.../ECFRBRWS` | `CFRDOC` (CFRMergedXML.xsd) |
| Hierarchy | `DIV1-9` + `TYPE` | same, plus `NODE` | named elements `PART/SUBPART/SECTION` |
| Section id | `N="820.10"` | `N="§ 820.10"` | `<SECTNO>§ 820.10</SECTNO>` |
| Heading | `HEAD` | `HEAD` | `SUBJECT` / `HD SOURCE="HED"` |
| Italic | `<I>` | `<I>` | `<E T="03">` |
| Tables | HTML `TABLE` | HTML `TABLE` | `GPOTABLE` |
| Time axis | any date since ~2017 | current only | one snapshot per year |
| Extra | `hierarchy_metadata`, `VOLUME` | `AMDDATE` per volume | `PRTPAGE`, front/back matter |

Sources for the table: [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820); [ECFR-title21.xml](https://www.govinfo.gov/bulkdata/ECFR/title-21/ECFR-title21.xml); [CFR-2025-title21-vol8.xml](https://www.govinfo.gov/bulkdata/CFR/2025/title-21/CFR-2025-title21-vol8.xml)

### Inferences
- Use the eCFR API as the versioned text source and the annual CFR as an independent official-edition checkpoint (e.g. compare the eCFR state at 2025-04-01 with `CFR-2025-title21-vol8`), not as a second feed of the same thing. Annual revision dates are staggered by title (Title 21 = April 1; Title 45 = October 1 by OFR convention — the latter not re-verified here).
- Because GovInfo overwrites `ECFR-title{N}.xml` in place, a pipeline wanting GovInfo-sourced history must archive each download itself with its hash and `lastModified`.
- A parser needs two front-ends (DIV-style and CFRDOC-style) feeding one internal model; paragraph logic is shared, but italic detection must accept both `<I>` and `<E T="03">`.

### Gaps
- No official statement of ECFR bulk refresh time-of-day or SLA was found; "as frequent as every day" plus observed nightly timestamps is all that is available.
- Whether `www.govinfo.gov/bulkdata` has a documented request-rate limit: none found.
- The `CFRMergedXML.xsd` itself was not downloaded/inspected.

## 4. Legal status, reuse terms, robots / rate-limit / access policies

### Takeaway
The eCFR is an unofficial editorial compilation; the official edition is the annual CFR (authenticated PDF/text on GovInfo) read together with the Federal Register and LSA. The text is public-domain U.S. Government work with reuse restricted only as to NARA seals/logos and claims of officialness. Access policy is "use the APIs": HTML scraping of ecfr.gov/federalregister.gov is CAPTCHA-blocked.

### Cited Findings
- "It is not an official legal edition of the CFR. The e-CFR is an editorial compilation of CFR material and Federal Register amendments produced by the OFR and the GPO." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- OFR: the e-CFR is "an unofficial editorial compilation"; until the Administrative Committee of the Federal Register grants it official status it "does not provide legal notice to the public or judicial notice to the courts"; users should verify against the official CFR, the Federal Register and the List of CFR Sections Affected on govinfo.gov, and should re-check the day after a scheduled effective date in case of delay or withdrawal. — [NARA About the e-CFR](https://www.archives.gov/federal-register/cfr/about-ecfr)
- Even GovInfo's XML is not the official format: "only the PDF and Text versions of CFR content on FDsys have legal status as parts of the official online format of the CFR"; bulk XML files "are not digitally signed." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md); same position for annual XML in [CFR-XML User Guide](https://github.com/usgpo/bulk-data/blob/main/CFR-XML_User-Guide.md)
- Official-edition notice printed in the annual volume: under 44 U.S.C. 1507 the contents of the CFR "shall be judicially noticed"; the CFR is "prima facie evidence of the original documents published in the Federal Register (44 U.S.C. 1510)." — [CFR-2025-title21-vol8.xml](https://www.govinfo.gov/bulkdata/CFR/2025/title-21/CFR-2025-title21-vol8.xml)
- Reuse: "there are no restrictions on re-use of information in the e-CFR documents because U.S. Government works are not subject to copyright"; but "only the OFR and GPO are entitled to represent that they are the providers of the official versions", and private republishers may not use the NARA seal or stylised CFR logos (36 CFR part 1200). User aids/metadata/tagging "are not part of the legal text." — [ECFR-XML-User-Guide](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- Access wall text served to automated clients: "Due to aggressive automated scraping of FederalRegister.gov and eCFR.gov, programmatic access to these sites is limited to access to our extensive developer APIs." A CAPTCHA grants access; a wider IP range can be requested via "Site Help". — [unblock.federalregister.gov](https://unblock.federalregister.gov/)
- ecfr.gov robots.txt (`User-agent: *`) disallows `/search`, `/recent-changes`, `/on/`, `/compare/`, `/my/`, `/auth/...`, and "developer tool links" `/api/renderer/v1/content/` and `/api/versioner/v1/full/`; no `Crawl-delay`. — [ecfr robots.txt](https://www.ecfr.gov/robots.txt)
- federalregister.gov robots.txt disallows only search/`/documents/current`/`/my/`/`/auth/` paths; `/api/v1/` is not disallowed and worked without a key. — [federalregister robots.txt](https://www.federalregister.gov/robots.txt)
- govinfo.gov robots.txt disallows Drupal internals and `/app/search/*`; `/bulkdata/` is not disallowed; LOCKSS crawling of the bulk repository is expressly permitted. — [govinfo robots.txt](https://www.govinfo.gov/robots.txt); [GovInfo policies](https://www.govinfo.gov/about/policies)
- Observed in this session: ~60 eCFR API calls and ~10 FR API calls with a generic User-Agent and no key over a few minutes all returned 200; no `X-RateLimit-*` or `Retry-After` headers are sent by ecfr.gov or federalregister.gov (responses carry `cache-control: no-store`). — [titles.json](https://www.ecfr.gov/api/versioner/v1/titles.json)

### Inferences
- robots.txt disallowing `/api/versioner/v1/full/` targets search-engine indexing ("Don't index developer tool links"); the unblock page simultaneously directs programmatic users to the APIs, so API use by a named client is consistent with stated policy. A conservative client should still send a descriptive User-Agent, send `Accept-Encoding: gzip`, serialise requests (about 1 request/second), cache by `(title, date, node)`, and back off on 429/5xx.
- Product labelling should say "source: eCFR (unofficial), OFR/GPO" and link the GovInfo official PDF for each provision.

### Gaps
- No published numeric rate limit for the eCFR or Federal Register APIs was found; the developer pages that might state one are behind the CAPTCHA wall.
- The exact current wording of the eCFR "legal status" reader aid was seen only as a search snippet ("not an official legal edition"), not fetched.
- No explicit User-Agent requirement was found for any of the three hosts.

## 5. Depth of eCFR point-in-time history; amendment dates, `substantive`, `removed`

### Takeaway
Point-in-time content starts at the first issue of 2017 (baseline version rows dated 2016-12-29/30); earlier dates 404. The versions endpoint is a per-section/appendix change log whose `removed:true` rows are tombstones and whose `substantive:false` rows are editorial re-issues.

### Cited Findings
- eCFR reader aids state the site shows the CFR "at points in time back to January 2017" (search snippet; page itself not fetchable). — [eCFR reader aids](https://www.ecfr.gov/reader-aids)
- Live test: `/full/2017-01-01`, `/full/2017-01-02`, `/full/2017-01-03` and even `/full/2016-12-30` return 21 CFR 820.1 (identical bytes); `/full/2016-06-01` returns 404 "No matching content found."; `/structure/2016-12-30/title-21.json` returns 404 `{}`. — [full, 2017-01-03](https://www.ecfr.gov/api/versioner/v1/full/2017-01-03/title-21.xml?part=820&section=820.1)
- Baseline rows: every section existing at the start has a row with `date = amendment_date = 2016-12-30` (Title 21 part 820/803, Title 45 part 164) or `2016-12-29` (21 CFR part 11); the `issue_date` of the part 820 baseline rows is `2016-12-31`. These are load baselines, not real amendment dates. — [versions, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- Part 820 has 73 version rows: 31 baseline rows; 1 row 2020-04-02 (820.1); 1 row 2024-10-15 (820.3); 1 row 2026-02-02 (820.3); 36 rows dated 2026-02-04, of which **27 are `removed:true`** (old 820.20, 820.22, ... 820.250) and 9 are new/replaced sections (820.1, 820.3, 820.5 [Reserved], 820.7, 820.10, 820.20-820.30 [Reserved], 820.35, 820.40 [Reserved], 820.45); plus 3 `substantive:false` rows. — [versions, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- A removed section's tombstone keeps the old `identifier` and `name` (e.g. `820.30 § 820.30 Design controls., removed:true`); reserved ranges become their own identifiers (`820.20-820.30`, name `§§ 820.20-820.30   [Reserved]`). — [versions, part 820](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=820)
- Change dates for the other pilot parts: 21 CFR 803 — 2016-12-30, 2020-04-02, 2023-03-21, 2025-12-04, 2026-02-02 (36 rows); 21 CFR 11 — 2016-12-29, 2021-12-03, 2022-02-01, 2023-03-02 (14 rows; latest issue 2024-07-23); 45 CFR 164 — 2016-12-30, 2020-11-24, 2024-04-26, 2024-06-25, 2026-11-19 (80 rows: 76 section, 4 appendix). — [versions, part 803](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=803); [versions, part 11](https://www.ecfr.gov/api/versioner/v1/versions/title-21.json?part=11); [versions, 45 CFR 164](https://www.ecfr.gov/api/versioner/v1/versions/title-45.json?part=164)
- Granularity: version rows exist only for `section` and `appendix` nodes; part-level facts (heading rename, AUTH/SOURCE change) have no row of their own. Part 820's heading changed from "QUALITY SYSTEM REGULATION" to "QUALITY MANAGEMENT SYSTEM REGULATION" between the 2026-02-03 and 2026-02-04 snapshots. — [full, part 820 on 2026-02-04](https://www.ecfr.gov/api/versioner/v1/full/2026-02-04/title-21.xml?part=820)
- The corrections endpoint records editorial errors with `error_occurred` / `error_corrected` dates and an `fr_citation` (e.g. id 4414, 21 CFR 1308.14, occurred 2026-08-27, corrected 2026-08-31), meaning historical snapshots between those dates were wrong as served. — [corrections, title 21](https://www.ecfr.gov/api/admin/v1/corrections/title/21.json)

### Inferences
- Version comparison algorithm: list rows from `/versions`, take the distinct `amendment_date`s per identifier, fetch `/full/{amendment_date}` and `/full/{amendment_date - 1 day}` at part granularity, diff canonical forms. Detect part-level metadata changes by diffing the part node itself, since they are invisible in `/versions`.
- Treat 2016-12-29/30 as "unknown, on or before" rather than as an effective date; true origin dates must come from `CITA`/`SOURCE` FR citations.
- Store corrections alongside versions so a snapshot can be flagged "later corrected".

### Gaps
- Official documentation of `substantive` and `removed` was not readable; meanings are inferred from the data (and consistent with field names).
- Whether a title-wide `/versions/title-21.json` call without filters is size-limited or paginated was not tested.

## 6. QMSR final rule (21 CFR 820) as a publication-vs-effective-date and IBR test case

### Takeaway
Confirmed: "Medical Devices; Quality System Regulation Amendments", FR Doc. 2024-01709, 89 FR 7496, published 2024-02-02, effective 2026-02-02, with a correction 2024-23701 at 89 FR 82945 (2024-10-15). The eCFR did not show the new part 820 text until the snapshot dated 2026-02-04 — two days after the legal effective date — which makes it an excellent fixture for "effective date is not snapshot date".

### Cited Findings
- FR API record: `document_number 2024-01709`, `type Rule`, `action "Final rule."`, `citation 89 FR 7496`, pages 7496-7525, vol. 89, `publication_date 2024-02-02`, `effective_on 2026-02-02`, agencies HHS / FDA, `docket_ids ["Docket No. FDA-2021-N-0507"]`, RIN `0910-AH99`, `cfr_references` 21 CFR part 4 and part 820. — [FR API 2024-01709](https://www.federalregister.gov/api/v1/documents/2024-01709.json)
- DATES text: "This rule is effective February 2, 2026. The incorporation by reference of certain material listed in this rule is approved by the Director of the Federal Register February 2, 2026." — [FR API 2024-01709](https://www.federalregister.gov/api/v1/documents/2024-01709.json)
- The regulatory text of new part 820 begins at 89 FR 7523 (the page the CFR `SOURCE` note cites: "89 FR 7523, Feb. 2, 2024, unless otherwise noted"), whereas the document starts at 7496 — citations to the same rule differ by page. — [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820)
- Correction: `2024-23701`, "Medical Devices; Quality System Regulation Amendments; Correction", `Final rule; correction.`, `89 FR 82945`, published 2024-10-15, `effective_on 2026-02-02`. The FR API's `corrections` array on the parent document is empty, so the link must be found by a CFR-part query. A query for 21 CFR 820 documents published since 2024-01-01 returns exactly these two. — [FR API documents search](https://www.federalregister.gov/api/v1/documents.json?conditions%5Bcfr%5D%5Btitle%5D=21&conditions%5Bcfr%5D%5Bpart%5D=820&conditions%5Bpublication_date%5D%5Bgte%5D=2024-01-01)
- IBR section as codified: § 820.7 incorporates "(a) ISO 9000:2015(E) ... Clause 3—Terms and definitions, Fourth edition, September 15, 2015. IBR approved for § 820.3" and "(b) ISO 13485:2016(E) ... Third edition, March 1, 2016; IBR approved for §§ 820.1, 820.3, 820.10, 820.35, and 820.45", citing 5 U.S.C. 552(a) and 1 CFR part 51. The incorporated ISO text itself is not in the CFR. — [full, part 820](https://www.ecfr.gov/api/versioner/v1/full/2026-12-01/title-21.xml?part=820)
- eCFR timeline for part 820 (section 820.3 SHA-256 prefixes of raw section responses): 2024-10-14 `24013fe2`; 2024-10-15 through 2026-02-01 `c1b0e47a` (only change: the `XREF` "Link to an amendment published at 89 FR 82945" added); 2026-02-02 and 02-03 `50fcbdee` (old definitions with an unlettered, quoted "Batch or lot" paragraph inserted — the correction applied to the old text); 2026-02-04 through 2026-12-01 `94a828f8` (QMSR text). The part had 31 `DIV8` sections on 2026-02-02/03 and 9 on 2026-02-04. — [full, 820.3 on 2026-02-02](https://www.ecfr.gov/api/versioner/v1/full/2026-02-02/title-21.xml?part=820&section=820.3); [full, 820.3 on 2026-02-04](https://www.ecfr.gov/api/versioner/v1/full/2026-02-04/title-21.xml?part=820&section=820.3)
- `structure` reports `received_on 2026-02-06T17:00:04-0500` for the new sections, i.e. the content dated 2026-02-04 was received by the eCFR system on 2026-02-06. § 820.10 has a later `received_on 2026-11-02` matching its non-substantive re-issue (`issue_date 2026-10-30`). — [structure, part 820](https://www.ecfr.gov/api/versioner/v1/structure/2026-12-01/title-21.json?part=820)
- Before effectiveness the official annual edition (revised April 1, 2025) carried old part 820 with an Effective Date Note: "At 89 FR 7523, Feb. 2, 2024, part 820 was revised, effective Feb. 2, 2026. For the convenience of the user, the new part 820 follows the te[xt of this part]". — [CFR-2025-title21-vol8.xml](https://www.govinfo.gov/bulkdata/CFR/2025/title-21/CFR-2025-title21-vol8.xml)
- eCFR search `counts/daily` for "ISO 13485" shows hits at 2024-02-02 (1), 2024-06-18 (1), 2026-02-02 (1), 2026-02-04 (6). — [search counts/daily](https://www.ecfr.gov/api/search/v1/counts/daily?query=ISO+13485)

### Inferences
- The data model needs at least four dates per change: FR publication date (2024-02-02), legal effective date (2026-02-02, from FR `effective_on`), eCFR `amendment_date` (2026-02-04) and eCFR `issue_date`/`received_on` (2026-02-04 / 2026-02-06). A query "what was in force on 2026-02-02?" answered from eCFR snapshots alone would wrongly return the old QS regulation; the FR `effective_on` must override.
- The 2026-02-02 intermediate state of 820.3 looks like an editorial artifact (a correction to the new text applied to the old text). No FR document for part 820 was published on 2026-02-04, so the 2-day offset is unexplained; it should be recorded as an observed discrepancy, not rationalised.
- IBR should be modelled as an edge from each "IBR approved for" section to an external standard node (edition, date, clause scope), with the standard's text out of corpus.

### Gaps
- The cause of the 2026-02-04 (rather than 2026-02-02) eCFR amendment date was not found in any source.
- The full FR XML of the rule (`.../full_text/xml/2024/02/02/2024-01709.xml`) was not fetched or parsed; amendatory-instruction structure is unverified here.
- Whether part 4 changes from the same rule show `2026-02-02` or `2026-02-04` in eCFR was not checked.

## 7. Open-source parsers worth learning from

### Takeaway
The most reusable prior art is the eregs `regulations-parser` (constraint-solver depth derivation) and LII's write-up of marker-pattern failures; GPO's two user guides are the only official schema documentation. None is a maintained drop-in library for the current eCFR API XML.

### Cited Findings
- `eregs/regulations-parser` (originated at CFPB, continued by 18F; forks at `18F/regulations-parser`, `cfpb/regulations-parser`): Python; parses annual CFR XML and FR notices into a tree; paragraph depth via the `python-constraint` library in `regparser/tree/depth/` (`markers.py`, `rules.py`, `derive.py`, `heuristics.py`, `pair_rules.py`). — [eregs/regulations-parser](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/derive.py)
- It models `STARS` (`* * *` in amendatory text) and `MARKERLESS` paragraphs as first-class marker types and adds "symmetry-breaking" constraints so equivalent solutions are not enumerated. — [rules.py](https://github.com/eregs/regulations-parser/blob/master/regparser/tree/depth/rules.py)
- CFPB's account of the problem: markers appear mid-line and inside citations, so naive matching fails, and ambiguity is inherent. — [CFPB: Rules about rules](https://cfpb.github.io/articles/rules-rules)
- `cmsgov/cmcs-eregulations` is described by the eRegs project as a modernised single-repository successor that uses the newer eCFR APIs. — [eregs technology page](https://eregs.github.io/technology)
- LII (Cornell) documented an iterative pattern-library approach and its 60% first-pass success rate. — [LII: A look at indentation](https://blog.law.cornell.edu/tech/2015/10/23/a-look-at-indentation)
- Official schema docs: GPO `usgpo/bulk-data` repository holds `ECFR-XML-User-Guide.md` (v1.0, Aug 2015) and `CFR-XML_User-Guide.md` (v1.0 Dec 2009, markdown 2015); both predate GovInfo (they say "FDsys") but the element vocabulary still matches live files. — [usgpo/bulk-data](https://github.com/usgpo/bulk-data/blob/main/ECFR-XML-User-Guide.md)
- Client libraries exist for the API (e.g. npm `@us-legal-tools/ecfr-sdk`, generated from the OpenAPI) and the R package `fedregs` for annual CFR text. — [ecfr-sdk on unpkg](https://unpkg.com/@us-legal-tools/ecfr-sdk@0.8.2/dist/api/generated/endpoints.d.ts); [fedregs](https://search.r-project.org/CRAN/packages/fedregs/index.html)

### Inferences
- For a deterministic, fixture-driven pipeline, borrow eregs' marker taxonomy and constraints but make the result reproducible: fixed candidate ordering, a single documented tie-break, and an explicit "unresolved" outcome, instead of weighted heuristic ranking.
- eregs targets annual-CFR markup (`<E T="03">`); its emphasis handling must be adapted to eCFR's `(<I>1</I>)` form.

### Gaps
- `cmcs-eregulations` parser source was not inspected (repository tree listing failed), so its paragraph approach is unverified.
- No `unitedstates/` GitHub project dedicated to CFR/eCFR parsing was found.
- Maintenance status and last-commit dates of the eregs repositories were not checked.
