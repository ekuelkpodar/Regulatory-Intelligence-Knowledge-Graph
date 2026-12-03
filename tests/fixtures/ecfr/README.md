# Synthetic eCFR-style fixtures

**These files are not law.** They imitate the element structure of eCFR XML
(DIV1..DIV8, flat `<P>` paragraphs, `<I>` italics, `CITA`/`AUTH`/`SOURCE` notes)
using an invented "Title 99" and invented text, so that nothing here can be
mistaken for, or cited as, a real federal regulation. Citations such as
"99 CFR 900.3" and "0 FR 0" do not exist.

| File | Stands for | Purpose |
|---|---|---|
| `title-99_2026-01-15.xml` | snapshot dated 2026-01-15 (API shape, `N="900.1"`) | baseline text |
| `title-99_2026-03-01.xml` | snapshot dated 2026-03-01 | § 900.3 amended, § 900.5 removed, § 900.6 added, § 900.1 heading renamed |
| `title-99_2026-06-01.xml` | snapshot dated 2026-06-01 | § 900.3 reverts to the January text |
| `bulk_shape.xml` | GovInfo bulk shape (`N="§ 900.1"`, `NODE` attributes) | same sections must get the same IDs |
| `part_only_api_shape.xml` | part-level API response: root is the PART, title only in `hierarchy_metadata` | same IDs as the full-title shape |
| `part_only_no_metadata.xml` | a bare PART with no title information at all | rejected unless the caller supplies the title |
| `ambiguous.xml` | `(h)(1)` followed by `(i)` with no deciding look-ahead | parser must flag, not guess |
| `malformed.xml` | truncated document | must raise and be quarantined |
| `duplicate_conflict.xml` | the same section twice with different text | must raise |
| `block_page.html` | an HTML interstitial served instead of XML | must be rejected, never stored as law |
