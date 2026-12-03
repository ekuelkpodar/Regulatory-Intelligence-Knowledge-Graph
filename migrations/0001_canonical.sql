-- Canonical store, migration 0001. Additive only; never edit an applied migration.
-- Every table holding legal content, claims or decisions is append-only, enforced by triggers.
-- NULL in a date column means "unknown". It never means "not applicable" and is never filled in by inference.

CREATE TABLE schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TABLE provisions (
    id            TEXT PRIMARY KEY,          -- citation-derived, e.g. /us/cfr/t21/s803.10
    kind          TEXT NOT NULL CHECK (kind IN ('part','section')),
    jurisdiction  TEXT NOT NULL,
    corpus        TEXT NOT NULL,
    citation      TEXT NOT NULL,
    title         TEXT NOT NULL,
    part          TEXT NOT NULL,
    section       TEXT,
    parent_id     TEXT,
    first_recorded_at TEXT NOT NULL
);

CREATE TABLE provision_versions (            -- an expression: one exact text of one provision
    id            TEXT PRIMARY KEY,          -- <provision_id>@sha256:<digest prefix>
    provision_id  TEXT NOT NULL REFERENCES provisions(id),
    text_sha256   TEXT NOT NULL,
    heading       TEXT NOT NULL,
    text          TEXT NOT NULL,
    paragraphs    TEXT NOT NULL,             -- JSON
    notes         TEXT NOT NULL,             -- JSON
    hierarchy     TEXT NOT NULL,             -- JSON
    hierarchy_reliable INTEGER NOT NULL,
    first_recorded_at TEXT NOT NULL,
    UNIQUE (provision_id, text_sha256)
);

CREATE TABLE parse_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_sha256 TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    snapshot_date   TEXT NOT NULL,           -- the point-in-time date the SOURCE says this artifact represents
    snapshot_basis  TEXT NOT NULL,           -- how we know that date (e.g. 'ecfr_point_in_time_request', 'fixture_declared')
    parser          TEXT NOT NULL,
    parser_version  TEXT NOT NULL,
    warnings        TEXT NOT NULL,           -- JSON
    recorded_at     TEXT NOT NULL,
    UNIQUE (artifact_sha256, snapshot_date, parser_version)
);

-- Which parts an artifact fully covered at a snapshot date. Absence is derived, never stored:
-- a section is "absent" at a date when a covering artifact for its part does not contain it.
-- This keeps answers independent of the order in which snapshots happen to be ingested.
CREATE TABLE snapshot_coverage (
    part_id         TEXT NOT NULL REFERENCES provisions(id),
    snapshot_date   TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    parse_run_id    INTEGER NOT NULL REFERENCES parse_runs(id),
    PRIMARY KEY (part_id, snapshot_date, artifact_sha256)
);

-- A provision's exact text as found in one artifact at one snapshot date.
CREATE TABLE observations (
    provision_id    TEXT NOT NULL REFERENCES provisions(id),
    snapshot_date   TEXT NOT NULL,
    version_id      TEXT NOT NULL REFERENCES provision_versions(id),
    artifact_sha256 TEXT NOT NULL,
    raw_start       INTEGER NOT NULL,
    raw_end         INTEGER NOT NULL,
    parse_run_id    INTEGER NOT NULL REFERENCES parse_runs(id),
    recorded_at     TEXT NOT NULL,
    PRIMARY KEY (provision_id, snapshot_date, artifact_sha256)
);
CREATE INDEX observations_by_date ON observations(snapshot_date);

-- Dated facts about a provision or version, each with its own provenance. Kinds are deliberately
-- separate: the Federal Register effective date and the eCFR amendment date of one change can differ.
CREATE TABLE dated_facts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provision_id  TEXT NOT NULL REFERENCES provisions(id),
    version_id    TEXT REFERENCES provision_versions(id),
    date_kind     TEXT NOT NULL CHECK (date_kind IN
                    ('fr_publication','legal_effective','compliance','ecfr_amendment','ecfr_issue','removal_effective')),
    date_value    TEXT NOT NULL,
    source_id     TEXT NOT NULL,
    source_ref    TEXT NOT NULL,             -- e.g. FR document number or API URL
    review_status TEXT NOT NULL DEFAULT 'staged',
    note          TEXT,
    recorded_at   TEXT NOT NULL
);

CREATE TABLE assertions (
    id            TEXT PRIMARY KEY,
    subject       TEXT NOT NULL,
    predicate     TEXT NOT NULL,
    object        TEXT NOT NULL,
    scope         TEXT NOT NULL,             -- JSON; conditions under which the claim is made
    jurisdiction  TEXT NOT NULL,
    provision_version_id TEXT REFERENCES provision_versions(id),
    span_start    INTEGER,
    span_end      INTEGER,
    quote         TEXT,
    source_artifact_sha256 TEXT,
    source_legal_status TEXT NOT NULL CHECK (source_legal_status IN
                    ('codified','final_rule_not_yet_codified','proposed','guidance','voluntary_standard',
                     'contractual','analyst','unknown')),
    valid_from    TEXT,                      -- NULL = unknown
    valid_to      TEXT,                      -- NULL = unknown or open; see valid_to_known
    valid_to_open INTEGER NOT NULL DEFAULT 0,-- 1 = known to be open-ended
    method        TEXT NOT NULL,             -- e.g. 'manual_curation', 'llm_candidate:<model>', 'seed_import'
    confidence    REAL,                      -- only if calibrated; NULL otherwise
    created_by    TEXT NOT NULL,
    supersedes    TEXT REFERENCES assertions(id),
    recorded_at   TEXT NOT NULL,
    CHECK ((span_start IS NULL) = (span_end IS NULL)),
    CHECK ((span_start IS NULL) = (quote IS NULL)),
    CHECK (span_start IS NULL OR provision_version_id IS NOT NULL)
);

CREATE TABLE review_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assertion_id  TEXT NOT NULL REFERENCES assertions(id),
    from_status   TEXT,
    to_status     TEXT NOT NULL CHECK (to_status IN
                    ('staged','extracted','candidate','reviewed','approved','rejected','superseded','disputed')),
    actor         TEXT NOT NULL,
    actor_role    TEXT NOT NULL,
    reason        TEXT,
    at            TEXT NOT NULL
);
CREATE INDEX review_events_by_assertion ON review_events(assertion_id, id);

CREATE VIEW assertion_status AS
SELECT a.id AS assertion_id,
       (SELECT e.to_status FROM review_events e WHERE e.assertion_id = a.id ORDER BY e.id DESC LIMIT 1) AS status
FROM assertions a;

-- The only sanctioned way to read publishable assertions.
CREATE VIEW approved_assertions AS
SELECT a.* FROM assertions a JOIN assertion_status s ON s.assertion_id = a.id WHERE s.status = 'approved';

CREATE TRIGGER provisions_no_update BEFORE UPDATE ON provisions BEGIN SELECT RAISE(ABORT, 'provisions is append-only'); END;
CREATE TRIGGER provisions_no_delete BEFORE DELETE ON provisions BEGIN SELECT RAISE(ABORT, 'provisions is append-only'); END;
CREATE TRIGGER provision_versions_no_update BEFORE UPDATE ON provision_versions BEGIN SELECT RAISE(ABORT, 'provision_versions is append-only'); END;
CREATE TRIGGER provision_versions_no_delete BEFORE DELETE ON provision_versions BEGIN SELECT RAISE(ABORT, 'provision_versions is append-only'); END;
CREATE TRIGGER parse_runs_no_update BEFORE UPDATE ON parse_runs BEGIN SELECT RAISE(ABORT, 'parse_runs is append-only'); END;
CREATE TRIGGER parse_runs_no_delete BEFORE DELETE ON parse_runs BEGIN SELECT RAISE(ABORT, 'parse_runs is append-only'); END;
CREATE TRIGGER snapshot_coverage_no_update BEFORE UPDATE ON snapshot_coverage BEGIN SELECT RAISE(ABORT, 'snapshot_coverage is append-only'); END;
CREATE TRIGGER snapshot_coverage_no_delete BEFORE DELETE ON snapshot_coverage BEGIN SELECT RAISE(ABORT, 'snapshot_coverage is append-only'); END;
CREATE TRIGGER observations_no_update BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT, 'observations is append-only'); END;
CREATE TRIGGER observations_no_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT, 'observations is append-only'); END;
CREATE TRIGGER dated_facts_no_update BEFORE UPDATE ON dated_facts BEGIN SELECT RAISE(ABORT, 'dated_facts is append-only'); END;
CREATE TRIGGER dated_facts_no_delete BEFORE DELETE ON dated_facts BEGIN SELECT RAISE(ABORT, 'dated_facts is append-only'); END;
CREATE TRIGGER assertions_no_update BEFORE UPDATE ON assertions BEGIN SELECT RAISE(ABORT, 'assertions is append-only'); END;
CREATE TRIGGER assertions_no_delete BEFORE DELETE ON assertions BEGIN SELECT RAISE(ABORT, 'assertions is append-only'); END;
CREATE TRIGGER review_events_no_update BEFORE UPDATE ON review_events BEGIN SELECT RAISE(ABORT, 'review_events is append-only'); END;
CREATE TRIGGER review_events_no_delete BEFORE DELETE ON review_events BEGIN SELECT RAISE(ABORT, 'review_events is append-only'); END;
