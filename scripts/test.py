#!/usr/bin/env python3
"""Baseline checks for the v0.1 seed layer (standard library only): ``python scripts/test.py``.

Three tests, as in v0.1: graph counts and identifiers, SQLite integrity, and the
Federal Register stager against a simulated API. Exact counts are asserted only
while data/seed.psv is byte-identical to the pinned v0.1 seed; a changed seed is
checked against structural invariants instead, so growing the dataset does not
require editing magic numbers. The full suite is ``python -m pytest``.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))

import build  # noqa: E402
from regkg.ingest.federal_register import FederalRegisterStager  # noqa: E402
from regkg.ingest.http import HttpClient  # noqa: E402

EXPECTED = json.loads((ROOT / "tests" / "fixtures" / "baseline" / "v0.1_expected.json").read_text())


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.rows = build.read_seed(ROOT / "data" / "seed.psv")
        self.nodes, self.edges = build.build_graph(self.rows, build.read_catalog(ROOT / "data" / "sources.csv"))

    def test_counts_identifiers_and_references(self):
        node_ids = [n["id"] for n in self.nodes]
        edge_ids = [e["id"] for e in self.edges]
        self.assertEqual(len(node_ids), len(set(node_ids)), "duplicate node identifiers")
        self.assertEqual(len(edge_ids), len(set(edge_ids)), "duplicate edge identifiers")
        known = set(node_ids)
        self.assertFalse([e["id"] for e in self.edges if e["source"] not in known or e["target"] not in known],
                         "dangling edge references")
        summary = build.summarize(self.rows, self.nodes, self.edges)
        # invariants that hold for any seed
        self.assertEqual(summary["edges_by_predicate"]["POTENTIALLY_SUBJECT_TO"], len(self.rows))
        self.assertEqual(summary["edges_by_predicate"]["OVERSEES_OR_PUBLISHES"], summary["nodes_by_type"]["Instrument"])
        self.assertTrue(all(e["review_status"] == "analyst_inference" for e in self.edges
                            if e["predicate"] in ("ADDRESSES_RISK", "SUGGESTED_EVIDENCE")))
        self.assertFalse([e for e in self.edges if e["review_status"] in ("approved", "reviewed", "verified")],
                         "the seed must not contain approved or verified assertions")
        if _sha(ROOT / "data" / "seed.psv") == EXPECTED["seed_sha256"] and \
                _sha(ROOT / "data" / "sources.csv") == EXPECTED["sources_catalog_sha256"]:
            self.assertEqual(summary, EXPECTED["summary"])
            self.assertEqual(summary["nodes_by_type"]["Industry"], 45)
            self.assertEqual(summary["nodes_by_type"]["Authority"], 34)
            self.assertEqual(summary["nodes_by_type"]["Instrument"], 57)
            self.assertEqual(summary["industry_instrument_mappings"], 59)

    def test_sqlite_integrity_and_foreign_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kg.sqlite"
            build.write_sqlite(path, self.rows, self.nodes, self.edges)
            con = sqlite3.connect(path)
            try:
                self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], len(self.nodes))
                self.assertEqual(con.execute("SELECT COUNT(*) FROM edges").fetchone()[0], len(self.edges))
                self.assertEqual(con.execute("SELECT COUNT(*) FROM industry_obligations").fetchone()[0], len(self.rows))
            finally:
                con.close()

    def test_federal_register_stager_with_simulated_api(self):
        documents = [
            {"document_number": "2026-00001", "type": "Rule", "title": "Simulated final rule",
             "publication_date": "2026-11-03", "effective_on": None},
            {"document_number": "2026-00002", "type": "Proposed Rule", "title": "Simulated proposal",
             "publication_date": "2026-11-04", "effective_on": "2027-01-01"},
        ]

        def transport(url, headers, timeout):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "/facets/" in url:
                body = {"2026-11-03": {"count": 1, "name": "x"}, "2026-11-04": {"count": 1, "name": "y"}}
            else:
                page = int(query["page"][0])
                body = {"count": 2, "total_pages": 1, "results": documents if page == 1 else []}
            return 200, {"Content-Type": "application/json"}, json.dumps(body).encode()

        with tempfile.TemporaryDirectory() as tmp:
            client = HttpClient(transport, min_interval=0, sleep=lambda s: None)
            report = FederalRegisterStager(tmp, client=client).stage("2026-11-01", "2026-11-30")
            self.assertEqual(report["completeness"], "complete")
            self.assertEqual(report["staged_documents"], 2)
            staged = FederalRegisterStager.load_documents(Path(report["documents_path"]))
            self.assertTrue(all(d["review_status"] == "staged" and d["treat_as_effective_law"] is False
                                for d in staged.values()))
            self.assertTrue(staged["2026-00002"]["is_proposed"])
            self.assertIsNone(staged["2026-00001"]["effective_on_as_published"])  # unknown stays unknown


if __name__ == "__main__":
    unittest.main(verbosity=2)
