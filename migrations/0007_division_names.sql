-- The names the source gives a part and a title. Additive only.
--
-- A part's heading ("PART 820—QUALITY MANAGEMENT SYSTEM REGULATION") stands in every artifact that holds the part,
-- and the source can change it: these rows keep it verbatim as each observation showed it, like the source notes.
-- A heading is a label around the text; it never creates a version and no date here is an effective date.
--
-- A title's name ("Food and Drugs") is not in a part's artifact. It comes from the source's own list of titles,
-- kept in the raw store; each row names the artifact it was read from and the date that list gives for itself.
CREATE TABLE part_headings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id         TEXT NOT NULL REFERENCES provisions(id),
    snapshot_date   TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    parse_run_id    INTEGER NOT NULL REFERENCES parse_runs(id),
    heading         TEXT NOT NULL,              -- verbatim
    recorded_at     TEXT NOT NULL,
    UNIQUE (part_id, parse_run_id)
);
CREATE INDEX part_headings_part ON part_headings (part_id, snapshot_date);

CREATE TRIGGER part_headings_no_update BEFORE UPDATE ON part_headings BEGIN SELECT RAISE(ABORT, 'part_headings is append-only'); END;
CREATE TRIGGER part_headings_no_delete BEFORE DELETE ON part_headings BEGIN SELECT RAISE(ABORT, 'part_headings is append-only'); END;

CREATE TABLE title_names (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,              -- the title's number, as in provisions.title
    name            TEXT NOT NULL,              -- verbatim
    list_date       TEXT,                       -- the date the list gives for itself; not an effective date
    artifact_sha256 TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    recorded_at     TEXT NOT NULL,
    UNIQUE (title, artifact_sha256)
);

CREATE TRIGGER title_names_no_update BEFORE UPDATE ON title_names BEGIN SELECT RAISE(ABORT, 'title_names is append-only'); END;
CREATE TRIGGER title_names_no_delete BEFORE DELETE ON title_names BEGIN SELECT RAISE(ABORT, 'title_names is append-only'); END;
