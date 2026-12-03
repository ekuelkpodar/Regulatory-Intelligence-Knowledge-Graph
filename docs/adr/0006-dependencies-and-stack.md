# ADR 0006 — Dependencies and stack

Status: accepted for the first sprint (2026-12-03)

## Decision

- The pipeline core runs on the Python standard library (3.9+): parsing with `xml.parsers.expat`, storage with `sqlite3`, HTTP with `urllib`. `scripts/test.py` needs nothing else.
- `rdflib` and `pyshacl` are optional (`pip install '.[semantic]'`) and used only to validate RDF exports. `pytest` and `jsonschema` are development dependencies. Tests that need an optional package skip when it is missing.
- SHACL 1.0, because pyshacl 0.40 implements 1.0 and SHACL 1.2 was still a Working Draft when checked.
- A modular monolith in `src/regkg/`. No services, containers or cloud resources.

## Deferred, with the trigger for revisiting

| Deferred | Revisit when |
|---|---|
| PostgreSQL | more than one writer, or review decisions made through an API |
| Neo4j | traversal queries are needed that recursive SQL handles badly; the existing Cypher import is still unverified |
| Vector index, GraphRAG, LLM extraction | a reviewed gold set exists to measure them against |
| FastAPI read-only API | the canonical store has real pilot content worth serving |
| Docker Compose, CI beyond the test workflow | there is a second service to compose |
| Regulations.gov, Congress.gov, NAICS crosswalk, RegData | phase 3 |

## Consequences

- Anyone can run the pipeline and the baseline tests with a bare Python install.
- The expat-based parser is stricter and smaller than an lxml one, and gives byte offsets directly.
