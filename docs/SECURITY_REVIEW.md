# Security review (self-review, 2026-12-03)

Scope: the read-only API (`src/regkg/api.py`), the offline explorer (`src/regkg/explorer.py`) and the handling of text from external sources. **This was written by the author of the code. It is not an independent review** and does not meet the phase 6 gate on its own.

## What the system holds

Public regulatory text, hashes and metadata, and unreviewed candidate assertions. No client data, personal data or credentials for other systems. The main risk is not disclosure of secrets; it is **an unreviewed claim being read as a verified duty**, and a page or API being reachable by someone it was not meant for.

## Checked

| Risk | Control | Evidence |
|---|---|---|
| Unapproved assertions shown as approved | Separate endpoint, reviewer token only, response labelled unapproved; approved endpoint reads the approved view only; explorer carries a count only | `test_token_mode_requires_a_token_and_only_a_reviewer_sees_the_queue`, `test_explorer_is_deterministic_and_shows_approved_assertions_only` |
| API exposed without authentication | Without tokens the server refuses non-loopback addresses | `test_no_tokens_means_loopback_only` |
| A web page reaching the local API through the browser (DNS rebinding) | Open mode requires a loopback `Host` header; no CORS headers are sent | `test_open_mode_rejects_requests_addressed_to_another_host` |
| Weak or leaked tokens | 32-character minimum; distinct per role; read from the environment or an owner-only file, never the command line or URL; kept as digests; compared in constant time | `test_weak_or_ambiguous_tokens_are_refused`, `test_tokens_come_from_the_environment_or_a_private_file`, `test_tokens_map_to_roles_and_nothing_else_matches` |
| Writes through the API | GET only; other methods return 405, with any token | `test_api_over_http_is_get_only_and_carries_the_disclaimer`, reviewer POST case |
| SQL injection | Parameterised queries throughout; search input is quoted as plain words | `test_projections.py` search tests |
| Script injection from source text in the explorer | Data embedded as JSON with `<`, `>`, `&` escaped; rendered with `textContent` only; content policy forbids network loads | `test_hostile_text_cannot_leave_the_data_block`; page opened in Chromium with no console errors and no network requests |
| Tampering with stored history | Append-only triggers; raw artifacts re-hashed on read | `test_history_cannot_be_rewritten`, `verify-raw` |
| Injection through the graph CSV | Quotes and backslashes rewritten; loader run against Neo4j 5 | `scripts/neo4j_check.sh` |
| Secrets in the repository | None used; `.env` and `var/` are git-ignored | — |

Ten of these rules were broken on purpose, one at a time. The tests failed for all ten after one test was added (ranges across titles).

## Not covered

- **No TLS.** Tokens and responses travel in clear text. Use a TLS-terminating proxy for anything beyond one machine.
- **No user accounts.** A token identifies a role, not a person; there is no expiry, rotation or revocation short of restarting with new tokens.
- **No rate limiting or lockout** on failed tokens, and no log of who read what.
- **`apply-decisions` trusts the actor name too**, and it records many decisions at once. It checks each row's quote hash and status and writes all rows or none, but it cannot tell who filled in the file. Anyone who can run the command can record decisions under any name.
- **The `decide` command trusts the actor name it is given.** Separation of duties is enforced between names, not between authenticated people.
- **Denial of service**: the server is the standard library's threaded server with no request limits beyond its defaults.
- **Dependencies**: the core has none; `rdflib` and `pyshacl` (optional) and the Neo4j image were not audited.
- **The explorer file contains provision text** and whatever approved assertions exist. Anyone given the file has all of it.
- No penetration test, no fuzzing, no review by a second person.

## Before wider use

An independent review, TLS, named reviewer identities, and a decision on where the service runs. None of these is started.
