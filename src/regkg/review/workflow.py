"""Qualified assertions and their review state machine.

    staged -> extracted -> candidate -> reviewed -> approved | rejected
    candidate | reviewed | approved -> disputed   (reason required; this is the unpublish path)
    disputed -> candidate | rejected
    approved -> superseded                        (reason required)

Status is never stored on the assertion: it is the last entry of an append-only
event log, so the full trail survives. An assertion's content is immutable; a
correction is a new assertion that names the one it supersedes.

Rules enforced here (and, where possible, again in SQL and SHACL):

* a legal claim cannot be created with a quote that does not match the stored
  provision text exactly at the given offsets;
* whoever created an assertion cannot review or approve it, and review and
  approval need the reviewer / approver role;
* a binding predicate can be approved only when it is grounded in codified text -
  a proposed rule, guidance or an analyst suggestion never becomes an approved
  obligation;
* a claim about an amending act (``DOCUMENT_GROUNDED``) quotes the amending
  document instead, from a held raw artifact; the quote is checked against the
  bytes when the claim is created and again before approval, and only a final
  rule supports it. A rule's own words never ground an obligation;
* nothing outside 'approved' is ever returned by :meth:`approved`.
"""
from __future__ import annotations

import json

from .. import ids
from ..storage.raw import utc_now
from . import evidence as doc_evidence

STATUSES = ("staged", "extracted", "candidate", "reviewed", "approved", "rejected", "superseded", "disputed")
TRANSITIONS = {
    None: {"staged", "extracted", "candidate"},
    "staged": {"extracted", "candidate", "rejected"},
    "extracted": {"candidate", "rejected"},
    "candidate": {"reviewed", "rejected", "disputed"},
    "reviewed": {"approved", "rejected", "disputed"},
    "approved": {"disputed", "superseded"},
    "disputed": {"candidate", "rejected"},
    "rejected": set(),
    "superseded": set(),
}
ROLE_REQUIRED = {
    "reviewed": {"reviewer", "approver"},
    "approved": {"approver"},
    "rejected": {"reviewer", "approver"},
    "superseded": {"reviewer", "approver"},
}
REASON_REQUIRED = {"rejected", "disputed", "superseded"}
INDEPENDENT_OF_CREATOR = {"reviewed", "approved", "rejected"}

# Predicates that state what the law requires. They need exact source grounding and codified text.
BINDING_PREDICATES = {"HAS_OBLIGATION", "HAS_CONDITION", "HAS_EXCEPTION", "APPLICABILITY_ASSESSMENT",
                      "INCORPORATES_STANDARD", "AMENDS", "REPEALS", "SUPERSEDES",
                      "HAS_EFFECTIVE_DATE", "HAS_COMPLIANCE_DATE"}
# Binding predicates about an amending act. Their evidence is a quote from the amending document itself
# (document_evidence), not a span of CFR text, and they can be approved only from a final rule.
DOCUMENT_GROUNDED = {"AMENDS", "HAS_EFFECTIVE_DATE", "HAS_COMPLIANCE_DATE"}
DOCUMENT_CLASSES_THAT_BIND = {"final_rule"}
DOCUMENT_LEGAL_STATUSES = {"codified", "final_rule_not_yet_codified"}
# Predicates that are suggestions by construction and must never read as requirements.
ADVISORY_PREDICATES = {"POTENTIALLY_SUBJECT_TO", "ADDRESSES_RISK", "SUGGESTED_EVIDENCE", "HAS_SUMMARY",
                       "MITIGATES_RISK"}
LEGAL_STATUSES = ("codified", "final_rule_not_yet_codified", "proposed", "guidance", "voluntary_standard",
                  "contractual", "analyst", "unknown")


class ReviewError(ValueError):
    pass


class ReviewWorkflow:
    def __init__(self, store, raw=None):
        self.store = store
        self.con = store.con
        self.raw = raw            # needed only to create or approve a claim that quotes a document

    # -- creation ----------------------------------------------------------
    def propose(self, *, subject: str, predicate: str, object: str, created_by: str, method: str,
                jurisdiction: str = "us", scope: dict = None, provision_version_id: str = None,
                span: tuple = None, quote: str = None, source_legal_status: str = "unknown",
                valid_from: str = None, valid_to: str = None, valid_to_open: bool = False,
                confidence: float = None, supersedes: str = None, initial_status: str = "candidate",
                recorded_at: str = None, document_evidence: list = None, check_only: bool = False) -> str:
        """Create an assertion in a pre-review state. Returns its ID (idempotent for identical claims).

        ``document_evidence`` is a list of quotes from a held document (see
        :mod:`regkg.review.evidence`); it is required for, and only allowed on,
        a ``DOCUMENT_GROUNDED`` predicate. With ``check_only`` every rule is
        applied and the ID returned, and nothing is written.
        """
        if initial_status not in TRANSITIONS[None]:
            raise ReviewError(f"an assertion cannot be created as {initial_status!r}")
        if source_legal_status not in LEGAL_STATUSES:
            raise ReviewError(f"unknown source_legal_status {source_legal_status!r}")
        if not all(isinstance(v, str) and v.strip() for v in (subject, predicate, object, created_by, method)):
            raise ReviewError("subject, predicate, object, created_by and method are required")
        if confidence is not None and not 0.0 <= confidence <= 1.0:
            raise ReviewError("confidence must be within [0, 1] (and only set when calibrated)")
        if (span is None) != (quote is None):
            raise ReviewError("span and quote must be given together")
        artifact = None
        if span is not None:
            if not provision_version_id:
                raise ReviewError("a source span needs a provision_version_id")
            start, end = span
            try:
                version = self.store.get_version(provision_version_id)
            except KeyError:
                raise ReviewError(f"unknown provision version {provision_version_id}") from None
            if not (0 <= start < end <= len(version["text"])) or version["text"][start:end] != quote:
                raise ReviewError("quote does not match the provision text at the given offsets")
            row = self.con.execute("SELECT artifact_sha256 FROM observations WHERE version_id=? "
                                   "ORDER BY snapshot_date, artifact_sha256 LIMIT 1", (provision_version_id,)).fetchone()
            artifact = row[0] if row else None
        elif provision_version_id:
            try:
                self.store.get_version(provision_version_id)
            except KeyError:
                raise ReviewError(f"unknown provision version {provision_version_id}") from None
        evidence_rows = []
        if predicate in DOCUMENT_GROUNDED:
            if not document_evidence:
                raise ReviewError(f"{predicate} is a claim about an amending document and needs an exact quote from it")
            if span is not None or provision_version_id:
                raise ReviewError(f"{predicate} quotes the amending document, not a provision version")
            if source_legal_status not in DOCUMENT_LEGAL_STATUSES:
                raise ReviewError(f"{predicate} cannot rest on a source with legal status {source_legal_status!r}")
            try:
                evidence_rows = [doc_evidence.verify(self.raw, item) for item in document_evidence]
            except doc_evidence.EvidenceError as exc:
                raise ReviewError(str(exc)) from None
            for row in evidence_rows:
                if row["document_class"] not in DOCUMENT_CLASSES_THAT_BIND:
                    raise ReviewError(f"a {row['document_class']} does not support {predicate}; only a final rule does")
            keys = [(r["artifact_sha256"], r["span_start"], r["span_end"]) for r in evidence_rows]
            if len(set(keys)) != len(keys):
                raise ReviewError("the same passage is quoted twice")
            evidence_rows.sort(key=lambda r: (r["artifact_sha256"], r["span_start"], r["span_end"]))
        elif document_evidence:
            raise ReviewError(f"{predicate} cannot be grounded in a quote from another document; "
                              "only the provision text supports it")
        elif predicate in BINDING_PREDICATES and span is None:
            raise ReviewError(f"{predicate} is a legal claim and needs an exact source span")
        if supersedes and not self.con.execute("SELECT 1 FROM assertions WHERE id=?", (supersedes,)).fetchone():
            raise ReviewError(f"unknown superseded assertion {supersedes}")
        payload = {
            "subject": subject, "predicate": predicate, "object": object, "scope": scope or {},
            "jurisdiction": jurisdiction, "provision_version_id": provision_version_id,
            "span_start": span[0] if span else None, "span_end": span[1] if span else None,
            "method": method, "supersedes": supersedes,
            "document_evidence": [[r["artifact_sha256"], r["span_start"], r["span_end"], r["role"]]
                                  for r in evidence_rows],
        }
        aid = ids.assertion_id(payload)
        if check_only or self.con.execute("SELECT 1 FROM assertions WHERE id=?", (aid,)).fetchone():
            return aid
        now = recorded_at or utc_now()
        try:
            self.con.execute(
                "INSERT INTO assertions (id, subject, predicate, object, scope, jurisdiction, provision_version_id, "
                "span_start, span_end, quote, source_artifact_sha256, source_legal_status, valid_from, valid_to, "
                "valid_to_open, method, confidence, created_by, supersedes, recorded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, subject, predicate, object, json.dumps(scope or {}, sort_keys=True), jurisdiction,
                 provision_version_id, payload["span_start"], payload["span_end"], quote, artifact,
                 source_legal_status, valid_from, valid_to, int(bool(valid_to_open)), method, confidence,
                 created_by, supersedes, now))
            self.con.execute(
                "INSERT INTO review_events (assertion_id, from_status, to_status, actor, actor_role, reason, at) "
                "VALUES (?,?,?,?,?,?,?)", (aid, None, initial_status, created_by, "extractor", "created", now))
            if evidence_rows:
                self.con.executemany(
                    "INSERT INTO document_evidence (assertion_id, role, source_id, document_number, document_class, "
                    "artifact_sha256, text_method, text_sha256, span_start, span_end, quote, recorded_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(aid, r["role"], r["source_id"], r["document_number"], r["document_class"], r["artifact_sha256"],
                      r["text_method"], r["text_sha256"], r["span_start"], r["span_end"], r["quote"], now)
                     for r in evidence_rows])
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return aid

    # -- state -------------------------------------------------------------
    def get(self, assertion_id: str) -> dict:
        row = self.con.execute("SELECT * FROM assertions WHERE id=?", (assertion_id,)).fetchone()
        if not row:
            raise KeyError(assertion_id)
        out = dict(row)
        out["scope"] = json.loads(out["scope"])
        out["valid_to_open"] = bool(out["valid_to_open"])
        out["status"] = self.status(assertion_id)
        out["document_evidence"] = [dict(r) for r in self.con.execute(
            "SELECT role, source_id, document_number, document_class, artifact_sha256, text_method, text_sha256, "
            "span_start, span_end, quote FROM document_evidence WHERE assertion_id=? "
            "ORDER BY artifact_sha256, span_start, span_end", (assertion_id,))]
        return out

    def status(self, assertion_id: str) -> str:
        row = self.con.execute("SELECT status FROM assertion_status WHERE assertion_id=?", (assertion_id,)).fetchone()
        if not row:
            raise KeyError(assertion_id)
        return row[0]

    def history(self, assertion_id: str) -> list:
        return [dict(r) for r in self.con.execute(
            "SELECT from_status, to_status, actor, actor_role, reason, at FROM review_events "
            "WHERE assertion_id=? ORDER BY id", (assertion_id,))]

    def check_transition(self, assertion_id: str, to_status: str, *, actor: str, role: str, reason: str = None) -> str:
        """Raise :class:`ReviewError` if the decision is not allowed. Writes nothing. Returns the current status."""
        assertion = self.get(assertion_id)
        current = assertion["status"]
        if to_status not in STATUSES:
            raise ReviewError(f"unknown status {to_status!r}")
        if to_status not in TRANSITIONS[current]:
            raise ReviewError(f"transition {current} -> {to_status} is not allowed")
        if to_status in ROLE_REQUIRED and role not in ROLE_REQUIRED[to_status]:
            raise ReviewError(f"role {role!r} may not move an assertion to {to_status}")
        if to_status in INDEPENDENT_OF_CREATOR and actor == assertion["created_by"]:
            raise ReviewError("separation of duties: the creator of an assertion cannot review, approve or reject it")
        if to_status in REASON_REQUIRED and not (reason and reason.strip()):
            raise ReviewError(f"a reason is required to mark an assertion {to_status}")
        if to_status == "approved":
            reviewers = {e["actor"] for e in self.history(assertion_id) if e["to_status"] == "reviewed"}
            if not reviewers:
                raise ReviewError("an assertion must be reviewed before it is approved")
            self._check_publishable(assertion)
        return current

    def transition(self, assertion_id: str, to_status: str, *, actor: str, role: str, reason: str = None,
                   at: str = None) -> None:
        current = self.check_transition(assertion_id, to_status, actor=actor, role=role, reason=reason)
        self.con.execute(
            "INSERT INTO review_events (assertion_id, from_status, to_status, actor, actor_role, reason, at) "
            "VALUES (?,?,?,?,?,?,?)", (assertion_id, current, to_status, actor, role, reason, at or utc_now()))
        self.con.commit()

    def transition_many(self, decisions: list, *, actor: str, role: str, at: str = None) -> int:
        """Record several decisions by one person, all or none.

        ``decisions`` is a list of (assertion_id, to_status, reason). Every one is
        checked exactly as :meth:`transition` checks it before anything is
        written; one refusal refuses the whole list. An assertion may appear once.
        """
        seen = set()
        checked = []
        for assertion_id, to_status, reason in decisions:
            if assertion_id in seen:
                raise ReviewError(f"{assertion_id} appears more than once")
            seen.add(assertion_id)
            current = self.check_transition(assertion_id, to_status, actor=actor, role=role, reason=reason)
            checked.append((assertion_id, current, to_status, actor, role, reason, at or utc_now()))
        try:
            self.con.executemany(
                "INSERT INTO review_events (assertion_id, from_status, to_status, actor, actor_role, reason, at) "
                "VALUES (?,?,?,?,?,?,?)", checked)
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(checked)

    def _check_publishable(self, assertion: dict) -> None:
        predicate = assertion["predicate"]
        if predicate in DOCUMENT_GROUNDED:
            rows = assertion["document_evidence"]
            if not rows:
                raise ReviewError("a claim about an amending document cannot be approved without a quote from it")
            if assertion["source_legal_status"] not in DOCUMENT_LEGAL_STATUSES:
                raise ReviewError(f"a claim about an amending document cannot be approved from a source with legal "
                                  f"status {assertion['source_legal_status']!r}")
            for row in rows:
                if row["document_class"] not in DOCUMENT_CLASSES_THAT_BIND:
                    raise ReviewError(f"a {row['document_class']} does not support {predicate}; only a final rule does")
                try:                                   # the bytes are read and compared again; nothing is taken on trust
                    doc_evidence.verify(self.raw, doc_evidence.from_row(row))
                except doc_evidence.EvidenceError as exc:
                    raise ReviewError(f"the quoted document evidence could not be verified: {exc}") from None
        elif predicate in BINDING_PREDICATES:
            if assertion["span_start"] is None or not assertion["provision_version_id"]:
                raise ReviewError("a legal claim cannot be approved without a provision version and source span")
            if assertion["source_legal_status"] != "codified":
                raise ReviewError(
                    f"a binding claim cannot be approved from a source with legal status "
                    f"{assertion['source_legal_status']!r}; only codified text supports it")

    def unpublish(self, assertion_id: str, *, actor: str, role: str, reason: str) -> None:
        """Emergency path: take an approved assertion out of the approved set immediately."""
        self.transition(assertion_id, "disputed", actor=actor, role=role, reason=reason)

    def supersede(self, old_id: str, new_id: str, *, actor: str, role: str, reason: str) -> None:
        """Retire an approved assertion in favour of an approved successor that names it."""
        new = self.get(new_id)
        if new["supersedes"] != old_id:
            raise ReviewError("the successor must have been created with supersedes=<old assertion>")
        if new["status"] != "approved":
            raise ReviewError("the successor must be approved before the old assertion is superseded")
        self.transition(old_id, "superseded", actor=actor, role=role, reason=reason)

    # -- reading -----------------------------------------------------------
    def approved(self, as_of: str = None) -> list:
        """Approved assertions only. With ``as_of``, those not known to be out of validity on that date.

        An assertion whose validity is unknown is still returned, with
        ``validity_known = False``, so the caller can show the uncertainty.
        """
        out = []
        for row in self.con.execute("SELECT id FROM approved_assertions ORDER BY id").fetchall():
            item = self.get(row[0])
            item["validity_known"] = item["valid_from"] is not None and (
                item["valid_to"] is not None or item["valid_to_open"])
            if as_of:
                if item["valid_from"] and as_of < item["valid_from"]:
                    continue
                if item["valid_to"] and as_of > item["valid_to"]:
                    continue
            item["stale_grounding"] = self._stale(item, as_of)
            out.append(item)
        return out

    def _stale(self, item: dict, as_of: str = None):
        """True when the text an approved assertion quotes is no longer what the sources show.

        Approval is tied to one exact provision version. If a later snapshot shows
        different text (or none), the assertion needs re-review; it is flagged, not
        silently carried forward. None means the assertion has no text grounding.
        """
        vid = item["provision_version_id"]
        if not vid:
            return None
        provision_id = vid.split("@", 1)[0]
        if as_of is None:
            dates = self.store.snapshot_dates(provision_id)
            if not dates:
                return None
            as_of = dates[-1]
        state = self.store.as_of(provision_id, as_of)
        if state["state"] == "unknown":
            return None
        return state["state"] != "present" or state["version"]["id"] != vid

    def queue(self, statuses=("candidate", "reviewed", "disputed")) -> list:
        """Review queue export: everything awaiting a human decision, with its evidence."""
        out = []
        rows = self.con.execute(
            "SELECT assertion_id FROM assertion_status WHERE status IN (%s) ORDER BY assertion_id"
            % ",".join("?" * len(statuses)), tuple(statuses)).fetchall()
        for (aid,) in rows:
            item = self.get(aid)
            item["advisory"] = item["predicate"] in ADVISORY_PREDICATES
            item["history"] = self.history(aid)
            out.append(item)
        return out


def locate_quote(text: str, quote: str) -> tuple:
    """Find the unique span of ``quote`` in ``text``. Abstains (raises) if absent or repeated."""
    if not quote:
        raise ReviewError("empty quote")
    first = text.find(quote)
    if first == -1:
        raise ReviewError("quote not found in the provision text")
    if text.find(quote, first + 1) != -1:
        raise ReviewError("quote occurs more than once; give explicit offsets")
    return first, first + len(quote)
