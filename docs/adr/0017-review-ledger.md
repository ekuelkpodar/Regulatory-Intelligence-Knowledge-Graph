# ADR 0017 — A review ledger: backing up and restoring what people recorded

Status: accepted for the sixteenth session (2026-12-04).

## Context

Everything in the canonical store except three tables can be rebuilt from the raw store: `rebuild-store` reproduces provisions, versions and change events exactly. Assertions, the document evidence they quote and the review events cannot be rebuilt. They are human records. Until now their only copy was the SQLite file under the git-ignored `var/`.

Today that file holds 688 pattern-matched candidates that a command can recreate. The next real step is review, and from the first decision onwards a lost or damaged file would lose a person's work with no way back. The backup has to exist before the work does.

A plain copy of the SQLite file is a backup too, but it cannot be read without the schema, cannot be checked against the text, and cannot be merged into a store that has moved on.

## Decision

**A ledger file.** `export-ledger` writes one JSON-lines file: a header, one record per assertion with every column, its document evidence and its review events in order, and an end line with counts and a SHA-256 of the lines above. The same store always gives the same bytes. A superseded assertion is written before its successor. The file contains provision and Federal Register text, so the command refuses a path outside the working directory, like the worksheet and the packets.

**A restore recomputes what it can and trusts nothing else.** `restore-ledger` is a check by default and records with `--commit`, all records or none:

- the digest, the counts and every assertion ID are recomputed (`verify-ledger` does this part alone, without a store);
- every claim is put through `ReviewWorkflow.propose(check_only=True)`, so the quote is compared with the provision version in the target store and each creation rule applies again;
- every document quote is read again from the bytes in the raw store, and the stored evidence row must be exactly what that reading gives;
- each history must be one the workflow could have produced: creation by the named creator in a pre-review state, allowed transitions with no gap, the required roles, the creator never reviewing their own claim, a reason where one is required, an approval only where `_check_publishable` passes, and "superseded" only where an approved assertion names it as the one it replaces;
- where the store already holds the assertion, the content must be identical, and one history must be the beginning of the other. The ledger's later events are added. A store that is ahead of an older ledger is left alone. Two histories that disagree refuse the ledger.

Times and names are restored as recorded. Nothing is updated or deleted; the tables' own triggers still forbid it.

**What the digest is.** It shows that a file is complete and unaltered since it was written. It is not a signature: someone who can rewrite the file can rewrite the digest. The tests forge ledgers with a correct digest for exactly that reason, and every rule above holds against them. What a forged ledger can still do is what a person at the command line can already do with `decide`: name any actor. Identity is question 19 and is not solved here.

**No rule is relaxed.** "Never rebuild a store that holds review decisions" stays. The ledger is the recovery path when a store is lost, not a routine for swapping stores under a reviewer.

## Consequences

- The real store's 688 assertions and 688 review events were exported, restored into a store rebuilt from the raw artifacts in a scratch directory, and exported again: the two files are byte-identical, and the assertion, event and status tables match. The real store was only read.
- A restore needs the same text. Assertions on a version the target store does not hold are refused, and so are their successors.
- A parser change that alters text (question 33) now has one more piece: decisions could be carried to a new store only for versions whose text is unchanged. That path is not built and not decided.
- Timestamps are not required to be in order. The workflow accepts a caller's time for a decision, so a real store can hold events dated out of sequence; the order of events is their order in the store.
- The ledger is as trustworthy as where it is kept. It should be copied off the machine; where to is the owner's decision (question 47).
