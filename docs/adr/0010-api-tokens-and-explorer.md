# ADR 0010 — API tokens, a reviewer-only queue and an offline explorer

Status: accepted for the fifth session (2026-12-03)

## Context

Phase 6 asks for an explorer, a change digest, a security review and customer feedback. The digest exists. The API had no authentication, which was the stated reason it had no endpoint for unapproved assertions, and the only explorer was the v0.1 page over seed data.

## Decision

- **Two modes.** Without tokens the API serves loopback only, checks the `Host` header, and has no path to unapproved assertions. With tokens every `/v1` request needs a bearer token.
- **Two roles, two shared tokens.** Reader sees what open mode serves. Reviewer also sees `/v1/review/queue`. To a reader that path answers 404, the same as any unknown path.
- **The API still never writes.** Review decisions go through the `decide` command, so the append-only review history has one writer path.
- **Tokens come from the environment or an owner-only file**, are at least 32 characters, differ per role, are kept as digests and compared in constant time.
- **The explorer is a generated file, not a server.** One HTML page with the data embedded, rebuilt from the store, working offline. It shows approved assertions and only counts the rest. Because it contains provision text it is written to the working directory and not committed.
- **Source text is untrusted in the page.** It is embedded as escaped JSON and rendered with `textContent`; the page's policy forbids network access.
- **Range references expand only over sections the corpus holds**, and are marked as expansions. Internal paragraph references are checked against the parse and reported, never turned into edges.
- **A self-review is recorded as a self-review.** `docs/SECURITY_REVIEW.md` says who wrote it and what it leaves out.

## Consequences

- Shared tokens are enough for a small trusted pilot and no more. Identity, TLS and rate limiting are open.
- The rule "no endpoint for unapproved assertions without authentication" becomes "unapproved assertions only to an authenticated reviewer, labelled".
- The explorer goes stale when the store changes; it must be rebuilt, like the search index.
- Phase 6's gate is not met: there is no independent security review and no customer feedback.
