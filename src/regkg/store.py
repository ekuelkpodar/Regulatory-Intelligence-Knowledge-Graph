"""Canonical store (SQLite locally; schema kept portable to PostgreSQL).

This is the system of record for normalized provisions, their versions,
observations, qualified assertions and review events. Graph, RDF and search
indexes are projections rebuilt from here. The store is append-only: the schema
rejects UPDATE and DELETE on every content table.

Unlike scripts/build.py, nothing here ever drops data.
"""
from __future__ import annotations

import difflib
import json
import sqlite3
from pathlib import Path

from . import ids
from .storage.raw import utc_now

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


REBUILD_MARKER = "-- regkg: rebuilds-a-table"


class StoreError(RuntimeError):
    pass


def _shape(paragraphs: list) -> list:
    """A paragraph list without the byte offsets, which belong to one artifact and not to the text."""
    return [{k: v for k, v in p.items() if k not in ("raw_start", "raw_end")} for p in paragraphs]


class ReparseError(Exception):
    """A newer parser read something other than paragraph structure differently."""


class CanonicalStore:
    def __init__(self, path, migrations_dir: Path = None):
        self.path = str(path)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self._migrate(Path(migrations_dir or MIGRATIONS_DIR))

    def close(self) -> None:
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _migrate(self, directory: Path) -> None:
        has_table = self.con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
        applied = {r[0] for r in self.con.execute("SELECT name FROM schema_migrations")} if has_table else set()
        for script in sorted(directory.glob("*.sql")):
            if script.name in applied:
                continue
            text = script.read_text(encoding="utf-8")
            if text.startswith(REBUILD_MARKER):
                self._migrate_rebuilding(script.name, text)
            else:
                self.con.executescript("BEGIN;\n" + text + "\nCOMMIT;")
            self.con.execute("INSERT INTO schema_migrations VALUES (?, ?)", (script.name, utc_now()))
            self.con.commit()

    def _migrate_rebuilding(self, name: str, text: str) -> None:
        """Run a migration that replaces a table other tables refer to.

        SQLite only allows that with foreign-key enforcement off, and the switch
        cannot be changed inside a transaction. So enforcement is suspended, the
        script runs in one transaction, and it is committed only if every
        reference in the database still resolves and the file is intact.
        """
        self.con.commit()
        self.con.execute("PRAGMA foreign_keys = OFF")
        try:
            self.con.executescript("BEGIN;\n" + text)
            broken = self.con.execute("PRAGMA foreign_key_check").fetchall()
            intact = [r[0] for r in self.con.execute("PRAGMA integrity_check")]
            if broken or intact != ["ok"]:
                self.con.execute("ROLLBACK")
                raise StoreError(f"migration {name} would leave {len(broken)} broken references; nothing was changed")
            self.con.execute("COMMIT")
        except sqlite3.Error:
            if self.con.in_transaction:
                self.con.execute("ROLLBACK")
            raise
        finally:
            self.con.execute("PRAGMA foreign_keys = ON")

    # -- ingestion of parsed snapshots -------------------------------------
    def record_snapshot(self, parsed: dict, *, artifact_sha256: str, source_id: str, snapshot_date: str,
                        snapshot_basis: str, recorded_at: str = None) -> dict:
        """Record what one parsed artifact showed at ``snapshot_date``. Idempotent.

        Earlier versions are never touched. A section that is missing from an
        artifact covering its part is reported as absent by the queries; nothing
        is written for it, so the result does not depend on ingestion order.
        """
        _check_date(snapshot_date)
        recorded_at = recorded_at or utc_now()
        parser = parsed["parser"]
        cur = self.con.cursor()
        existing = cur.execute(
            "SELECT id FROM parse_runs WHERE artifact_sha256=? AND snapshot_date=? AND parser_version=?",
            (artifact_sha256, snapshot_date, parser["version"])).fetchone()
        if existing:
            # A run recorded before observation notes or part headings were kept has none: add them, and nothing else.
            added = headings = 0
            if not cur.execute("SELECT 1 FROM observation_notes WHERE parse_run_id=?", (existing["id"],)).fetchone():
                added = self._record_notes(cur, parsed, snapshot_date, artifact_sha256, existing["id"], recorded_at)
            if not cur.execute("SELECT 1 FROM part_headings WHERE parse_run_id=?", (existing["id"],)).fetchone():
                headings = self._record_part_headings(cur, parsed, snapshot_date, artifact_sha256, existing["id"], recorded_at)
            if added or headings:
                self.con.commit()
            return {"parse_run_id": existing["id"], "already_recorded": True, "new_provisions": 0,
                    "new_versions": 0, "observations": 0, "notes_backfilled": added, "headings_backfilled": headings}
        earlier = cur.execute(
            "SELECT id, parser_version FROM parse_runs WHERE artifact_sha256=? AND snapshot_date=? ORDER BY id",
            (artifact_sha256, snapshot_date)).fetchall()
        if earlier:
            return self._record_reparse(cur, parsed, artifact_sha256, source_id, snapshot_date, snapshot_basis, recorded_at)
        stats = {"already_recorded": False, "new_provisions": 0, "new_versions": 0, "observations": 0}
        try:
            cur.execute(
                "INSERT INTO parse_runs (artifact_sha256, source_id, snapshot_date, snapshot_basis, parser, "
                "parser_version, warnings, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                (artifact_sha256, source_id, snapshot_date, snapshot_basis, parser["name"], parser["version"],
                 json.dumps(parsed["warnings"]), recorded_at))
            run_id = cur.lastrowid
            for part in parsed["parts"]:
                stats["new_provisions"] += self._ensure_provision(cur, part, recorded_at)
                cur.execute("INSERT INTO snapshot_coverage VALUES (?,?,?,?)",
                            (part["id"], snapshot_date, artifact_sha256, run_id))
            for sec in parsed["sections"]:
                stats["new_provisions"] += self._ensure_provision(cur, sec, recorded_at)
                vid = ids.version_id(sec["id"], sec["text_sha256"])
                if not cur.execute("SELECT 1 FROM provision_versions WHERE id=?", (vid,)).fetchone():
                    cur.execute(
                        "INSERT INTO provision_versions VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (vid, sec["id"], sec["text_sha256"], sec["heading"], sec["text"],
                         json.dumps(sec["paragraphs"], sort_keys=True),
                         json.dumps([n for n in sec["notes"] if n["kind"] != "amendment_link"], sort_keys=True),
                         json.dumps(sec["hierarchy"], sort_keys=True), int(sec["hierarchy_reliable"]), recorded_at))
                    stats["new_versions"] += 1
                cur.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?)",
                            (sec["id"], snapshot_date, vid, artifact_sha256, sec["raw_start"], sec["raw_end"],
                             run_id, recorded_at))
                stats["observations"] += 1
            # Pending-amendment pointers belong to this observation, not to the version.
            for rec in parsed["parts"] + parsed["sections"]:
                for note in rec.get("notes", []):
                    if note["kind"] == "amendment_link":
                        cur.execute(
                            "INSERT INTO amendment_links (provision_id, snapshot_date, artifact_sha256, parse_run_id, "
                            "text, ref, recorded_at) VALUES (?,?,?,?,?,?,?)",
                            (rec["id"], snapshot_date, artifact_sha256, run_id, note["text"],
                             json.dumps(note.get("ref", {}), sort_keys=True), recorded_at))
            self._record_notes(cur, parsed, snapshot_date, artifact_sha256, run_id, recorded_at)
            self._record_part_headings(cur, parsed, snapshot_date, artifact_sha256, run_id, recorded_at)
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        stats["parse_run_id"] = run_id
        return stats

    def _record_reparse(self, cur, parsed: dict, artifact_sha256: str, source_id: str, snapshot_date: str,
                        snapshot_basis: str, recorded_at: str) -> dict:
        """Record what a different parser version makes of an artifact that is already in the store.

        Only paragraph structure may differ. If the new parser reads different
        text, a different set of sections or different parts, nothing is written
        and :class:`ReparseError` is raised: that would change what was observed,
        which an in-place upgrade must never do. Observations, versions, notes
        and coverage are left exactly as they are.
        """
        parser = parsed["parser"]
        stored = {r[0]: r[1] for r in cur.execute(
            "SELECT provision_id, version_id FROM observations WHERE artifact_sha256=? AND snapshot_date=?",
            (artifact_sha256, snapshot_date))}
        read = {sec["id"]: ids.version_id(sec["id"], sec["text_sha256"]) for sec in parsed["sections"]}
        if read != stored:
            differing = sorted(set(read) ^ set(stored)) + sorted(k for k in set(read) & set(stored) if read[k] != stored[k])
            raise ReparseError(
                f"parser {parser['version']} reads different text from artifact {artifact_sha256[:12]} at {snapshot_date} "
                f"({len(differing)} sections, first: {differing[0]}); an in-place re-parse may change paragraph "
                "structure only. Rebuild into an empty store instead.")
        covered = {r[0] for r in cur.execute(
            "SELECT part_id FROM snapshot_coverage WHERE artifact_sha256=? AND snapshot_date=?", (artifact_sha256, snapshot_date))}
        if covered != {part["id"] for part in parsed["parts"]}:
            raise ReparseError(f"parser {parser['version']} finds different parts in artifact {artifact_sha256[:12]}")
        stats = {"already_recorded": False, "reparsed": True, "new_provisions": 0, "new_versions": 0, "observations": 0,
                 "structures_recorded": 0, "structures_changed": []}
        try:
            cur.execute(
                "INSERT INTO parse_runs (artifact_sha256, source_id, snapshot_date, snapshot_basis, parser, "
                "parser_version, warnings, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                (artifact_sha256, source_id, snapshot_date, snapshot_basis, parser["name"], parser["version"],
                 json.dumps(parsed["warnings"]), recorded_at))
            run_id = cur.lastrowid
            for sec in parsed["sections"]:
                vid = read[sec["id"]]
                if cur.execute("SELECT 1 FROM version_structures WHERE version_id=? AND parser_version=?",
                               (vid, parser["version"])).fetchone():
                    continue
                current = self.get_version(vid)
                paragraphs = json.dumps(sec["paragraphs"], sort_keys=True)
                if (_shape(current["paragraphs"]) == _shape(sec["paragraphs"])
                        and current["hierarchy_reliable"] == bool(sec["hierarchy_reliable"])):
                    continue                                  # the structure in force already says this
                cur.execute(
                    "INSERT INTO version_structures (version_id, parser, parser_version, paragraphs, hierarchy_reliable, "
                    "parse_run_id, recorded_at) VALUES (?,?,?,?,?,?,?)",
                    (vid, parser["name"], parser["version"], paragraphs, int(sec["hierarchy_reliable"]), run_id, recorded_at))
                stats["structures_recorded"] += 1
                stats["structures_changed"].append(vid)
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        stats["parse_run_id"] = run_id
        return stats

    def structure_history(self, version_id: str) -> list:
        """Every paragraph structure recorded for a version, oldest first. The last one is in force."""
        row = self.con.execute("SELECT paragraphs, hierarchy_reliable, first_recorded_at FROM provision_versions WHERE id=?",
                               (version_id,)).fetchone()
        if not row:
            raise KeyError(version_id)
        out = [{"parser_version": None, "paragraphs": json.loads(row[0]), "hierarchy_reliable": bool(row[1]),
                "recorded_at": row[2], "basis": "as first recorded"}]
        for r in self.con.execute("SELECT parser_version, paragraphs, hierarchy_reliable, recorded_at FROM version_structures "
                                  "WHERE version_id=? ORDER BY id", (version_id,)):
            out.append({"parser_version": r[0], "paragraphs": json.loads(r[1]), "hierarchy_reliable": bool(r[2]),
                        "recorded_at": r[3], "basis": "re-parse"})
        return out

    @staticmethod
    def _record_notes(cur, parsed: dict, snapshot_date: str, artifact_sha256: str, run_id: int, recorded_at: str) -> int:
        """Keep every source note of this observation. Pending-amendment pointers have their own table."""
        count = 0
        for rec in parsed["parts"] + parsed["sections"]:
            kept = [n for n in rec.get("notes", []) if n["kind"] != "amendment_link"]
            for position, note in enumerate(kept):
                cur.execute(
                    "INSERT INTO observation_notes (provision_id, snapshot_date, artifact_sha256, parse_run_id, position, "
                    "kind, text, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                    (rec["id"], snapshot_date, artifact_sha256, run_id, position, note["kind"], note["text"], recorded_at))
                count += 1
        return count

    @staticmethod
    def _record_part_headings(cur, parsed: dict, snapshot_date: str, artifact_sha256: str, run_id: int, recorded_at: str) -> int:
        """Keep each part's heading as this observation showed it, verbatim. A part without one gets no row."""
        count = 0
        for part in parsed["parts"]:
            if part.get("heading"):
                cur.execute("INSERT INTO part_headings (part_id, snapshot_date, artifact_sha256, parse_run_id, heading, "
                            "recorded_at) VALUES (?,?,?,?,?,?)",
                            (part["id"], snapshot_date, artifact_sha256, run_id, part["heading"], recorded_at))
                count += 1
        return count

    def part_heading(self, part_id: str, snapshot_date: str = None):
        """A part's heading as the newest observation showed it (or the one of ``snapshot_date``). None if none is kept."""
        if snapshot_date is None:
            row = self.con.execute("SELECT heading FROM part_headings WHERE part_id=? ORDER BY snapshot_date DESC, "
                                   "parse_run_id DESC LIMIT 1", (part_id,)).fetchone()
        else:
            row = self.con.execute("SELECT heading FROM part_headings WHERE part_id=? AND snapshot_date=? "
                                   "ORDER BY parse_run_id DESC LIMIT 1", (part_id, snapshot_date)).fetchone()
        return row[0] if row else None

    def part_heading_history(self, part_id: str) -> list:
        """The part's headings in order of observation, one entry per run of equal headings."""
        out = []
        for day, heading in self.con.execute(
                "SELECT snapshot_date, heading FROM part_headings WHERE part_id=? ORDER BY snapshot_date, parse_run_id", (part_id,)):
            if out and out[-1]["heading"] == heading:
                out[-1]["last_observed"] = day
            else:
                out.append({"heading": heading, "first_observed": day, "last_observed": day})
        return out

    def record_title_names(self, rows: list, *, artifact_sha256: str, source_id: str, list_date: str = None,
                           recorded_at: str = None) -> int:
        """Record the names a list of titles gives, verbatim: ``rows`` of ``{"number", "name"}``. Idempotent per artifact."""
        if list_date is not None:
            _check_date(list_date)
        recorded_at, cur, count = recorded_at or utc_now(), self.con.cursor(), 0
        try:
            for row in rows:
                number, name = str(int(row["number"])), row.get("name")
                if not isinstance(name, str) or not name.strip():
                    continue
                if cur.execute("SELECT 1 FROM title_names WHERE title=? AND artifact_sha256=?", (number, artifact_sha256)).fetchone():
                    continue
                cur.execute("INSERT INTO title_names (title, name, list_date, artifact_sha256, source_id, recorded_at) "
                            "VALUES (?,?,?,?,?,?)", (number, name, list_date, artifact_sha256, source_id, recorded_at))
                count += 1
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return count

    def title_name(self, title):
        """A title's name from the newest list recorded. None if no list names it."""
        row = self.con.execute("SELECT name FROM title_names WHERE title=? ORDER BY list_date DESC, id DESC LIMIT 1",
                               (str(int(title)),)).fetchone()
        return row[0] if row else None

    def notes_at(self, provision_id: str, snapshot_date: str) -> list:
        """The source notes one observation showed, in order. Empty also when none were kept for it."""
        rows = self.con.execute(
            "SELECT kind, text FROM observation_notes WHERE provision_id=? AND snapshot_date=? "
            "AND parse_run_id=(SELECT MAX(parse_run_id) FROM observation_notes WHERE provision_id=? AND snapshot_date=?) "
            "ORDER BY position", (provision_id, snapshot_date, provision_id, snapshot_date)).fetchall()
        return [{"kind": r[0], "text": r[1]} for r in rows]

    @staticmethod
    def _ensure_provision(cur, rec: dict, recorded_at: str) -> int:
        if cur.execute("SELECT 1 FROM provisions WHERE id=?", (rec["id"],)).fetchone():
            return 0
        cur.execute("INSERT INTO provisions VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (rec["id"], rec["kind"], rec["jurisdiction"], rec["corpus"], rec["citation"], rec["title"],
                     rec["part"], rec.get("section"), rec.get("parent_id"), recorded_at))
        return 1

    def add_dated_fact(self, *, provision_id: str, date_kind: str, date_value: str, source_id: str,
                       source_ref: str, version_id: str = None, note: str = None, recorded_at: str = None) -> int:
        _check_date(date_value)
        cur = self.con.execute(
            "INSERT INTO dated_facts (provision_id, version_id, date_kind, date_value, source_id, source_ref, note, "
            "recorded_at) VALUES (?,?,?,?,?,?,?,?)",
            (provision_id, version_id, date_kind, date_value, source_id, source_ref, note, recorded_at or utc_now()))
        self.con.commit()
        return cur.lastrowid

    # -- temporal queries ---------------------------------------------------
    def snapshot_dates(self, provision_id: str = None) -> list:
        """Dates for which some ingested artifact covered the provision's part (or any part)."""
        if provision_id:
            rows = self.con.execute(
                "SELECT DISTINCT c.snapshot_date FROM snapshot_coverage c JOIN provisions p ON p.parent_id = c.part_id "
                "WHERE p.id=? ORDER BY 1", (provision_id,))
        else:
            rows = self.con.execute("SELECT DISTINCT snapshot_date FROM snapshot_coverage ORDER BY 1")
        return [r[0] for r in rows]

    def get_version(self, version_id: str) -> dict:
        row = self.con.execute("SELECT * FROM provision_versions WHERE id=?", (version_id,)).fetchone()
        if not row:
            raise KeyError(version_id)
        out = dict(row)
        for key in ("paragraphs", "notes", "hierarchy"):
            out[key] = json.loads(out[key])
        out["hierarchy_reliable"] = bool(out["hierarchy_reliable"])
        out["structure_parser_version"] = None            # None: the structure recorded with the text
        later = self.con.execute(
            "SELECT parser_version, paragraphs, hierarchy_reliable FROM version_structures WHERE version_id=? "
            "ORDER BY id DESC LIMIT 1", (version_id,)).fetchone()
        if later:
            out.update(paragraphs=json.loads(later[1]), hierarchy_reliable=bool(later[2]), structure_parser_version=later[0])
        return out

    def _state_at_snapshot(self, provision_id: str, part_id: str, snapshot_date: str) -> dict:
        """State of a provision in the artifact(s) covering its part at exactly ``snapshot_date``."""
        artifacts = [r[0] for r in self.con.execute(
            "SELECT artifact_sha256 FROM snapshot_coverage WHERE part_id=? AND snapshot_date=? ORDER BY 1",
            (part_id, snapshot_date))]
        seen = {r["artifact_sha256"]: r for r in self.con.execute(
            "SELECT * FROM observations WHERE provision_id=? AND snapshot_date=?", (provision_id, snapshot_date))}
        readings = {seen[a]["version_id"] if a in seen else None for a in artifacts}
        if len(readings) != 1:
            return {"state": "unknown", "version_id": None, "artifacts": artifacts, "conflict": True}
        version_id = readings.pop()
        if version_id is None:
            return {"state": "absent", "version_id": None, "artifacts": artifacts, "conflict": False}
        first = seen[artifacts[0]]
        return {"state": "present", "version_id": version_id, "artifacts": artifacts, "conflict": False,
                "raw_span": [first["raw_start"], first["raw_end"]], "artifact": artifacts[0]}

    def as_of(self, provision_id: str, date: str) -> dict:
        """What the ingested sources showed for a provision on ``date``.

        The answer is an *observation*, not a statement of what was legally in
        force: ``state`` is 'present', 'absent' or 'unknown'. It is 'unknown'
        before the first covering snapshot, when the provision was never observed,
        and when artifacts for the same date disagree. ``caveats`` lists reasons
        the observation may differ from the law in force.
        """
        _check_date(date)
        prov = self.con.execute("SELECT * FROM provisions WHERE id=?", (provision_id,)).fetchone()
        result = {"provision_id": provision_id, "as_of": date, "state": "unknown", "version": None,
                  "observed_snapshot_date": None, "artifact_sha256": None, "basis": None, "raw_span": None,
                  "caveats": []}
        if not prov:
            result["caveats"].append("provision has never been observed in any ingested source")
            return result
        result["citation"] = prov["citation"]
        dates = self.snapshot_dates(provision_id)
        earlier = [d for d in dates if d <= date]
        if not earlier:
            result["caveats"].append("requested date precedes the earliest ingested snapshot; no evidence either way")
            return result
        snapshot = earlier[-1]
        state = self._state_at_snapshot(provision_id, prov["parent_id"], snapshot)
        result["observed_snapshot_date"] = snapshot
        if state["conflict"]:
            result["caveats"].append(f"conflicting artifacts for snapshot {snapshot}; state is unknown")
            return result
        basis = self.con.execute(
            "SELECT r.snapshot_basis FROM snapshot_coverage c JOIN parse_runs r ON r.id = c.parse_run_id "
            "WHERE c.part_id=? AND c.snapshot_date=? ORDER BY c.artifact_sha256 LIMIT 1",
            (prov["parent_id"], snapshot)).fetchone()[0]
        result.update(state=state["state"], artifact_sha256=state["artifacts"][0], basis=basis)
        if state["state"] == "present":
            result["version"] = self.get_version(state["version_id"])
            result["raw_span"] = state["raw_span"]
            # The notes this observation showed; the version's own notes are the ones first seen with the text.
            result["observed_notes"] = self.notes_at(provision_id, snapshot)
        if snapshot != date:
            later = [d for d in dates if d > date]
            if later:
                result["caveats"].append(
                    f"no snapshot for {date}; using {snapshot}. The next snapshot is {later[0]}; "
                    "a change between snapshots would not be visible")
            else:
                result["caveats"].append(
                    f"latest ingested snapshot is {snapshot}; later amendments would not be visible (stale data)")
        # Sourced dates that disagree with what the snapshot shows.
        facts = self.con.execute(
            "SELECT * FROM dated_facts WHERE provision_id=? AND date_kind IN ('legal_effective','removal_effective') "
            "AND date_value<=? ORDER BY date_value, id", (provision_id, date)).fetchall()
        for fact in facts:
            if fact["date_kind"] == "legal_effective" and fact["version_id"] and fact["version_id"] != state["version_id"]:
                shown_already = self.con.execute(
                    "SELECT 1 FROM observations WHERE provision_id=? AND version_id=? AND snapshot_date<=?",
                    (provision_id, fact["version_id"], date)).fetchone()
                if not shown_already:
                    result["caveats"].append(
                        f"source conflict: {fact['source_id']} ({fact['source_ref']}) gives a legal effective date of "
                        f"{fact['date_value']} for version {fact['version_id']}, but the snapshot still shows other text")
            if fact["date_kind"] == "removal_effective" and state["state"] == "present":
                result["caveats"].append(
                    f"source conflict: {fact['source_id']} ({fact['source_ref']}) gives a removal effective date of "
                    f"{fact['date_value']}, but the snapshot still shows the provision")
        return result

    def history(self, provision_id: str) -> list:
        """Observed timeline: consecutive snapshots with the same state collapse into one entry.

        ``first_observed`` is the first snapshot in which we saw that state. It is
        not an effective date, and ``effective_date`` stays None unless separately sourced.
        """
        prov = self.con.execute("SELECT parent_id FROM provisions WHERE id=?", (provision_id,)).fetchone()
        if not prov:
            return []
        timeline = []
        for snapshot in self.snapshot_dates(provision_id):
            state = self._state_at_snapshot(provision_id, prov["parent_id"], snapshot)
            key = (state["state"], state["version_id"])
            if timeline and timeline[-1]["_key"] == key:
                timeline[-1]["last_observed"] = snapshot
                timeline[-1]["artifacts"] = sorted(set(timeline[-1]["artifacts"]) | set(state["artifacts"]))
            else:
                timeline.append({"_key": key, "state": state["state"], "version_id": state["version_id"],
                                 "first_observed": snapshot, "last_observed": snapshot,
                                 "artifacts": list(state["artifacts"]), "effective_date": None})
        while timeline and timeline[0]["state"] == "absent":
            timeline.pop(0)   # absence before the first sighting says nothing about the provision
        for entry in timeline:
            del entry["_key"]
        return timeline

    def diff(self, date_a: str, date_b: str, part_id: str = None) -> dict:
        """Compare what the sources showed at two dates. Unknown states are reported, not guessed."""
        _check_date(date_a)
        _check_date(date_b)
        query = "SELECT id FROM provisions WHERE kind IN ('section','appendix')"
        params = []
        if part_id:
            query += " AND parent_id=?"
            params.append(part_id)
        out = {"from": date_a, "to": date_b, "added": [], "removed": [], "changed": [], "unchanged": [], "unknown": []}
        for (pid,) in self.con.execute(query + " ORDER BY id", params).fetchall():
            a, b = self.as_of(pid, date_a), self.as_of(pid, date_b)
            if "unknown" in (a["state"], b["state"]):
                out["unknown"].append({"provision_id": pid, "from_state": a["state"], "to_state": b["state"]})
                continue
            if a["state"] == "absent" and b["state"] == "absent":
                continue
            if a["state"] == "absent":
                out["added"].append({"provision_id": pid, "to_version": b["version"]["id"]})
            elif b["state"] == "absent":
                out["removed"].append({"provision_id": pid, "from_version": a["version"]["id"]})
            elif a["version"]["id"] == b["version"]["id"]:
                out["unchanged"].append(pid)
            else:
                va, vb = a["version"], b["version"]
                text_diff = list(difflib.unified_diff(
                    (va["heading"] + "\n" + va["text"]).split("\n"), (vb["heading"] + "\n" + vb["text"]).split("\n"),
                    fromfile=f"{pid} @ {a['observed_snapshot_date']}", tofile=f"{pid} @ {b['observed_snapshot_date']}",
                    lineterm=""))
                out["changed"].append({"provision_id": pid, "from_version": va["id"], "to_version": vb["id"],
                                       "heading_changed": va["heading"] != vb["heading"],
                                       "text_changed": va["text"] != vb["text"], "diff": text_diff})
        return out

    def integrity(self) -> dict:
        check = self.con.execute("PRAGMA integrity_check").fetchone()[0]
        fk = self.con.execute("PRAGMA foreign_key_check").fetchall()
        return {"integrity": check, "foreign_key_violations": len(fk), "ok": check == "ok" and not fk}


def _check_date(value: str) -> None:
    from datetime import date
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise StoreError(f"expected an ISO date (YYYY-MM-DD), got {value!r}") from None
