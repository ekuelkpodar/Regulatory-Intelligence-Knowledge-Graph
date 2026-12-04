-- regkg: rebuilds-a-table
-- Canonical store, migration 0006: appendices become provisions.
--
-- SQLite cannot widen a CHECK constraint in place, so the provisions table is
-- copied into one that also allows kind 'appendix'. Every row is carried over
-- unchanged and both append-only triggers are created again. The marker on the
-- first line makes the store run this script with foreign-key enforcement
-- suspended and refuse to commit unless every reference still resolves.
CREATE TABLE provisions_wider (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('part','section','appendix')),
    jurisdiction  TEXT NOT NULL,
    corpus        TEXT NOT NULL,
    citation      TEXT NOT NULL,
    title         TEXT NOT NULL,
    part          TEXT NOT NULL,
    section       TEXT,
    parent_id     TEXT,
    first_recorded_at TEXT NOT NULL
);
INSERT INTO provisions_wider SELECT * FROM provisions;
DROP TABLE provisions;
ALTER TABLE provisions_wider RENAME TO provisions;
CREATE TRIGGER provisions_no_update BEFORE UPDATE ON provisions BEGIN SELECT RAISE(ABORT, 'provisions is append-only'); END;
CREATE TRIGGER provisions_no_delete BEFORE DELETE ON provisions BEGIN SELECT RAISE(ABORT, 'provisions is append-only'); END;
