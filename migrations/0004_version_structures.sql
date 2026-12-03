-- Paragraph structure of a version as a later parser read it. Additive only.
--
-- A version row is written once, with the paragraph structure of the parser
-- that first saw the text. The text and its hash do not depend on that
-- structure, so a parser that reads paragraphs better must not create a new
-- version, and it must not rewrite the old row either. Its reading is recorded
-- here. The structure in force for a version is the row with the highest id,
-- or the version's own columns when there is none. Nothing is removed: an
-- assertion made against an earlier structure can still be compared with it.
CREATE TABLE version_structures (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id     TEXT NOT NULL REFERENCES provision_versions(id),
    parser         TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    paragraphs     TEXT NOT NULL,              -- JSON, same shape as provision_versions.paragraphs
    hierarchy_reliable INTEGER NOT NULL,
    parse_run_id   INTEGER NOT NULL REFERENCES parse_runs(id),
    recorded_at    TEXT NOT NULL,
    UNIQUE (version_id, parser_version)
);
CREATE INDEX version_structures_version ON version_structures (version_id);

CREATE TRIGGER version_structures_no_update BEFORE UPDATE ON version_structures BEGIN SELECT RAISE(ABORT, 'version_structures is append-only'); END;
CREATE TRIGGER version_structures_no_delete BEFORE DELETE ON version_structures BEGIN SELECT RAISE(ABORT, 'version_structures is append-only'); END;
