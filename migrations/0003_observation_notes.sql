-- Source notes as each observation showed them. Additive only.
--
-- A version's own notes column holds the notes seen when that text was first
-- recorded. The source can change a note (the bracketed Federal Register
-- citation under a section, an effective-date note, the part's authority)
-- without changing the text, and it logs that as a change. These rows keep
-- every note of every observation, so such a change is visible in the store.
-- A note is editorial matter around the text; it never creates a version.
CREATE TABLE observation_notes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    provision_id   TEXT NOT NULL REFERENCES provisions(id),
    snapshot_date  TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    parse_run_id   INTEGER NOT NULL REFERENCES parse_runs(id),
    position       INTEGER NOT NULL,           -- order within the provision, from 0
    kind           TEXT NOT NULL,              -- citation_note, authority, source_note, editorial_note, effective_date_note, note
    text           TEXT NOT NULL,              -- verbatim
    recorded_at    TEXT NOT NULL
);
CREATE INDEX observation_notes_provision ON observation_notes (provision_id, snapshot_date);
CREATE INDEX observation_notes_run ON observation_notes (parse_run_id);

CREATE TRIGGER observation_notes_no_update BEFORE UPDATE ON observation_notes BEGIN SELECT RAISE(ABORT, 'observation_notes is append-only'); END;
CREATE TRIGGER observation_notes_no_delete BEFORE DELETE ON observation_notes BEGIN SELECT RAISE(ABORT, 'observation_notes is append-only'); END;
