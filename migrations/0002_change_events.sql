-- Reconciliation records (docs/RECONCILIATION_DESIGN.md, steps 2 and 4). Additive only.
--
-- change_events: one row per row of a source's own change log (for the eCFR,
-- the "versions" endpoint). The dates are the source's dates, copied verbatim.
-- They are not legal effective dates. provision_id is deliberately not a
-- foreign key: the log can name a section that no ingested snapshot contains.
CREATE TABLE change_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id        TEXT NOT NULL,
    provision_id   TEXT,                       -- NULL when the unit is not one section (appendix, range)
    unit_type      TEXT NOT NULL,              -- the source's own word: 'section', 'appendix', ...
    identifier     TEXT NOT NULL,
    name           TEXT,
    amendment_date TEXT NOT NULL,              -- date the source assigns to the change
    issue_date     TEXT NOT NULL,              -- date the source published that change
    substantive    INTEGER,                    -- NULL = not stated
    removed        INTEGER,                    -- NULL = not stated
    source_id      TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,             -- raw change-log response this row was read from
    review_status  TEXT NOT NULL DEFAULT 'staged' CHECK (review_status = 'staged'),
    recorded_at    TEXT NOT NULL
);
CREATE INDEX change_events_part ON change_events (part_id, amendment_date);

-- amendment_links: editorial pointers the source attaches to a part or section
-- while an amendment is pending. They belong to an observation, not to a
-- version: the same text is seen with and without one.
CREATE TABLE amendment_links (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    provision_id   TEXT NOT NULL REFERENCES provisions(id),
    snapshot_date  TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    parse_run_id   INTEGER NOT NULL REFERENCES parse_runs(id),
    text           TEXT NOT NULL,              -- verbatim, e.g. "Link to an amendment published at 89 FR 82945, Oct. 15, 2024."
    ref            TEXT NOT NULL,              -- JSON of the source element's attributes
    recorded_at    TEXT NOT NULL
);
CREATE INDEX amendment_links_provision ON amendment_links (provision_id, snapshot_date);

-- link_proposals: for one part and one amendment date, the Federal Register
-- final rules that *might* be the cause. A proposal is not an assertion and
-- selects nothing: zero, one and several candidates are all recorded as such
-- and stay 'staged' until a reviewer turns one into an AMENDS assertion.
CREATE TABLE link_proposals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id          TEXT NOT NULL,
    amendment_date   TEXT NOT NULL,
    change_event_ids TEXT NOT NULL,            -- JSON list
    method           TEXT NOT NULL,
    tolerance_days   INTEGER NOT NULL,
    candidates       TEXT NOT NULL,            -- JSON list, see regkg.reconcile
    outcome_effective TEXT NOT NULL CHECK (outcome_effective IN
                       ('log_start','no_candidate','one_candidate','multiple_candidates')),
    outcome_any      TEXT NOT NULL CHECK (outcome_any IN
                       ('log_start','no_candidate','one_candidate','multiple_candidates')),
    documents_considered INTEGER NOT NULL,
    review_status    TEXT NOT NULL DEFAULT 'staged' CHECK (review_status = 'staged'),
    recorded_at      TEXT NOT NULL
);
CREATE INDEX link_proposals_part ON link_proposals (part_id, amendment_date);

CREATE TRIGGER change_events_no_update BEFORE UPDATE ON change_events BEGIN SELECT RAISE(ABORT, 'change_events is append-only'); END;
CREATE TRIGGER change_events_no_delete BEFORE DELETE ON change_events BEGIN SELECT RAISE(ABORT, 'change_events is append-only'); END;
CREATE TRIGGER link_proposals_no_update BEFORE UPDATE ON link_proposals BEGIN SELECT RAISE(ABORT, 'link_proposals is append-only'); END;
CREATE TRIGGER link_proposals_no_delete BEFORE DELETE ON link_proposals BEGIN SELECT RAISE(ABORT, 'link_proposals is append-only'); END;
CREATE TRIGGER amendment_links_no_update BEFORE UPDATE ON amendment_links BEGIN SELECT RAISE(ABORT, 'amendment_links is append-only'); END;
CREATE TRIGGER amendment_links_no_delete BEFORE DELETE ON amendment_links BEGIN SELECT RAISE(ABORT, 'amendment_links is append-only'); END;
