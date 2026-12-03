# ADR 0005 — Raw storage and manifest

Status: accepted for the first sprint (2026-12-03)

## Decision

- Raw bytes are stored at `objects/sha256/<2 hex>/<64 hex>`, written atomically and made read-only. Reads re-verify the hash.
- `manifest.jsonl` gets one line per retrieval event: artifact hash, byte length, source ID, URL, retrieval time, HTTP status, content type, the source's own version statement and how it is known, retrieval method, pagination, error. A failed retrieval is logged with a null artifact.
- Input is validated before it is admitted. Bytes that do not parse, an HTML page where XML was expected, a document with a DTD, or a response of the wrong shape go to `quarantine/` with a reason and never reach the object area or the canonical store.
- `source_version` is what the source says (for the eCFR, the point-in-time date requested). It is null when unknown.
- The HTTP client does not follow redirects. Official endpoints redirect automated clients to an interstitial page, and following it would store that page as content.

## Notes

- The layout is close to OCFL's content-addressed storage but is not an OCFL implementation.
- Corpora live outside Git (`var/`, `data/staged/` are ignored). Only manifests worth keeping and small synthetic fixtures are committed.
- Part-level and section-level responses from the eCFR differ byte-for-byte for the same law. That is why a provision version is identified by a hash of normalized text, separately from the artifact hash.
- The manifest is a file and is not locked. Concurrent writers are not supported.
