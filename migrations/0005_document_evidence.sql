-- Evidence quoted from a document that is not a provision version. Additive only.
--
-- An assertion's own span points into a provision version (0001). A claim about
-- an amending act - "this final rule amends this section", "this rule states
-- this effective date" - is proved by the rule's words, not by the CFR text.
-- Each row is one exact quote from the text of a held raw artifact:
-- quote = text[span_start:span_end], where text is produced from the artifact's
-- bytes by text_method and hashes to text_sha256. Rows are written in the same
-- transaction as their assertion and never afterwards, so what a reviewer
-- accepts cannot gain or lose evidence later (docs/adr/0015).
CREATE TABLE document_evidence (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assertion_id    TEXT NOT NULL REFERENCES assertions(id),
    role            TEXT NOT NULL CHECK (role IN ('amendatory_instruction','dates_statement','other')),
    source_id       TEXT NOT NULL,             -- e.g. 'govinfo_fr_html'
    document_number TEXT NOT NULL,
    document_class  TEXT NOT NULL,             -- as staged: 'final_rule', 'proposed_rule', ...
    artifact_sha256 TEXT NOT NULL,             -- raw artifact the text was produced from
    text_method     TEXT NOT NULL,             -- how the text was produced from the bytes
    text_sha256     TEXT NOT NULL,
    span_start      INTEGER NOT NULL,
    span_end        INTEGER NOT NULL,
    quote           TEXT NOT NULL,
    recorded_at     TEXT NOT NULL,
    CHECK (span_start >= 0 AND span_start < span_end),
    CHECK (length(quote) = span_end - span_start),
    UNIQUE (assertion_id, artifact_sha256, span_start, span_end)
);
CREATE INDEX document_evidence_assertion ON document_evidence (assertion_id);
CREATE INDEX document_evidence_document ON document_evidence (document_number);

CREATE TRIGGER document_evidence_no_update BEFORE UPDATE ON document_evidence BEGIN SELECT RAISE(ABORT, 'document_evidence is append-only'); END;
CREATE TRIGGER document_evidence_no_delete BEFORE DELETE ON document_evidence BEGIN SELECT RAISE(ABORT, 'document_evidence is append-only'); END;
