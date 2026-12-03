import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

import fetch_federal_register
from conftest import ROOT
from regkg.ingest import federal_register as fr
from regkg.ingest.http import FetchError, HttpClient


def make_docs(n, day="2026-11-03"):
    docs = []
    for i in range(n):
        proposed = i % 3 == 0
        docs.append({"document_number": f"2026-{i:05d}", "type": "Proposed Rule" if proposed else "Rule",
                     "title": f"Synthetic document {i}", "publication_date": day,
                     "effective_on": "2027-01-01" if i % 4 == 0 else None, "cfr_references": [{"title": 99, "part": 900}]})
    return docs


class FakeApi:
    """Stands in for the Federal Register API. Never touches the network."""

    def __init__(self, docs, *, facet_total=None, clamp=None):
        self.docs, self.facet_total, self.clamp = docs, facet_total, clamp
        self.calls, self.fail = [], {}

    def _window(self, query):
        lo, hi = query["conditions[publication_date][gte]"][0], query["conditions[publication_date][lte]"][0]
        return [d for d in self.docs if lo <= d["publication_date"] <= hi]

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        assert headers["User-Agent"] and headers["Accept-Encoding"] == "gzip"
        plan = self.fail.get(len(self.calls))
        if plan:
            if isinstance(plan, Exception):
                raise plan
            return plan
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        docs = self._window(query)
        if "/facets/" in url:
            counts = {}
            for d in docs:
                counts.setdefault(d["publication_date"], {"count": 0, "name": "x"})["count"] += 1
            if self.facet_total is not None and counts:
                first = sorted(counts)[0]
                counts[first]["count"] += self.facet_total - len(docs)
            return 200, {"Content-Type": "application/json"}, json.dumps(counts).encode()
        page, per_page = int(query["page"][0]), int(query["per_page"][0])
        visible = docs[:self.clamp] if self.clamp else docs
        chunk = visible[(page - 1) * per_page: page * per_page]
        body = {"count": len(visible), "total_pages": -(-len(visible) // per_page), "results": chunk}
        return 200, {"Content-Type": "application/json"}, json.dumps(body).encode()


def stager(tmp_path, api, **client_kw):
    client = HttpClient(api, min_interval=0, sleep=lambda s: None, **client_kw)
    return fr.FederalRegisterStager(tmp_path / "staged", client=client)


def run(tmp_path, api, **kw):
    return stager(tmp_path, api).stage("2026-11-01", "2026-11-30", per_page=10, **kw)


def test_complete_run_reports_complete_with_matching_counts(tmp_path):
    report = run(tmp_path, FakeApi(make_docs(25)))
    assert report["completeness"] == "complete" and report["problems"] == []
    assert report["expected_documents"] == report["staged_documents"] == 25
    assert report["pages_fetched_this_run"] == 3


def test_everything_staged_is_unreviewed_and_never_effective_law(tmp_path):
    report = run(tmp_path, FakeApi(make_docs(25)))
    docs = fr.FederalRegisterStager.load_documents(Path(report["documents_path"]))
    assert all(d["review_status"] == "staged" and d["treat_as_effective_law"] is False for d in docs.values())
    assert report["proposed_rules_staged"] == sum(d["is_proposed"] for d in docs.values()) == 9


def test_proposed_rule_with_an_effective_date_is_still_proposed(tmp_path):
    report = run(tmp_path, FakeApi(make_docs(25)))
    doc = fr.FederalRegisterStager.load_documents(Path(report["documents_path"]))["2026-00000"]
    assert doc["source"]["type"] == "Proposed Rule" and doc["effective_on_as_published"] == "2027-01-01"
    assert doc["is_proposed"] and doc["document_class"] == "proposed_rule" and not doc["treat_as_effective_law"]
    assert doc["reconciliation_status"] == "not_applicable"


def test_missing_dates_stay_null(tmp_path):
    report = run(tmp_path, FakeApi(make_docs(25)))
    doc = fr.FederalRegisterStager.load_documents(Path(report["documents_path"]))["2026-00001"]
    assert doc["document_class"] == "final_rule" and doc["effective_on_as_published"] is None
    assert doc["compliance_date"] is None and doc["reconciliation_status"] == "not_started"


def test_page_budget_gives_incomplete_then_resume_finishes_without_refetching(tmp_path):
    api = FakeApi(make_docs(25))
    first = run(tmp_path, api, max_pages=1)
    assert first["completeness"] == "incomplete" and first["staged_documents"] == 10
    assert first["expected_documents"] is None and "page budget" in first["problems"][0]
    calls_after_first = len(api.calls)
    second = run(tmp_path, api)
    assert second["completeness"] == "complete" and second["staged_documents"] == 25
    resumed = api.calls[calls_after_first:]
    assert not any("page=1&" in u for u in resumed)            # page 1 was not fetched again
    assert not any("/facets/" in u for u in resumed)           # nor the expected count


def test_rerun_is_idempotent(tmp_path):
    api = FakeApi(make_docs(25))
    first = run(tmp_path, api)
    before = Path(first["documents_path"]).read_bytes()
    calls = len(api.calls)
    second = run(tmp_path, api)
    assert second["completeness"] == "complete" and second["pages_fetched_this_run"] == 0
    assert len(api.calls) == calls and Path(first["documents_path"]).read_bytes() == before


def test_silent_truncation_is_caught_by_the_independent_count(tmp_path):
    """The search clamps its own count; only the facet count reveals the missing documents."""
    report = run(tmp_path, FakeApi(make_docs(25), clamp=20))
    assert report["completeness"] == "incomplete"
    assert "staged 20 documents but the facet count was 25" in report["problems"][0]


def test_transient_errors_are_retried_with_backoff(tmp_path):
    api = FakeApi(make_docs(5))
    api.fail = {2: (503, {}, b""), 3: urllib.error.URLError("reset"), 4: (429, {"Retry-After": "2"}, b"")}
    sleeps = []
    client = HttpClient(api, min_interval=0, sleep=sleeps.append, max_attempts=4)
    report = fr.FederalRegisterStager(tmp_path / "s", client=client).stage("2026-11-01", "2026-11-30", per_page=10)
    assert report["completeness"] == "complete" and len(sleeps) == 3 and sleeps[2] == 2.0


def test_persistent_failure_is_reported_and_resumable(tmp_path):
    api = FakeApi(make_docs(5))
    api.fail = {n: (503, {}, b"") for n in range(2, 6)}
    report = run(tmp_path, api)
    assert report["completeness"] == "incomplete" and "HTTP 503" in report["problems"][0]
    assert any(r["error"] for r in stager(tmp_path, api).raw.manifest())      # the failure is in the provenance trail
    api.fail = {}
    assert run(tmp_path, api)["completeness"] == "complete"


def test_client_errors_are_not_retried(tmp_path):
    api = FakeApi(make_docs(5))
    api.fail = {1: (400, {}, b'{"errors":"Pagination limit exceeded"}')}
    report = run(tmp_path, api)
    assert report["completeness"] == "incomplete" and len(api.calls) == 1


def test_redirect_to_a_block_page_is_not_followed_or_saved(tmp_path):
    api = FakeApi(make_docs(5))
    api.fail = {1: (302, {"Location": "https://unblock.example/"}, b"")}
    report = run(tmp_path, api)
    assert report["completeness"] == "incomplete" and "redirect" in report["problems"][0]


def test_unexpected_bodies_are_quarantined(tmp_path):
    for body in (b"<html>captcha</html>", b'{"count": 3}', b"[]", b'{"count": 1, "results": [{"title": "no number"}]}'):
        api = FakeApi(make_docs(5))
        api.fail = {2: (200, {"Content-Type": "text/html"}, body)}
        work = tmp_path / str(abs(hash(body)))
        s = stager(work, api)
        report = s.stage("2026-11-01", "2026-11-30", per_page=10)
        assert report["completeness"] == "incomplete" and report["staged_documents"] == 0
        if b"no number" not in body:
            assert list((s.raw.root / "quarantine").glob("*.json"))


def test_excessive_retry_after_stops_instead_of_sleeping():
    sleeps = []
    client = HttpClient(lambda u, h, t: (429, {"Retry-After": "21711"}, b""), min_interval=0, sleep=sleeps.append)
    with pytest.raises(FetchError, match="above the"):
        client.get("https://example.invalid/")
    assert sleeps == []


def test_oversized_window_is_split_until_under_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "RESULT_CAP", 15)
    docs = make_docs(12, "2026-11-03") + [dict(d, document_number="B" + d["document_number"])
                                          for d in make_docs(12, "2026-11-20")]
    report = run(tmp_path, FakeApi(docs))
    assert report["completeness"] == "complete" and report["staged_documents"] == 24
    assert report["windows_total"] == 2


def test_single_day_over_the_cap_is_reported_not_truncated(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "RESULT_CAP", 5)
    report = run(tmp_path, FakeApi(make_docs(8)))
    assert report["completeness"] == "incomplete"
    assert any("exceeds the 5 result cap" in p for p in report["problems"])


def test_raw_responses_are_archived_and_linked(tmp_path):
    s = stager(tmp_path, FakeApi(make_docs(5)))
    report = s.stage("2026-11-01", "2026-11-30", per_page=10)
    docs = fr.FederalRegisterStager.load_documents(Path(report["documents_path"]))
    for doc in docs.values():
        page = json.loads(s.raw.get(doc["raw_artifact_sha256"]))
        assert doc["source"] in page["results"]
    assert s.raw.verify()["ok"]
    assert any(r["pagination"] == {"page": 1, "per_page": 10} for r in s.raw.manifest())


def test_long_ranges_are_windowed():
    assert fr.windows("2026-01-01", "2026-03-15") == [("2026-01-01", "2026-01-31"), ("2026-02-01", "2026-03-03"),
                                                     ("2026-03-04", "2026-03-15")]
    with pytest.raises(fr.StagingError):
        fr.windows("2026-02-01", "2026-01-01")


def test_arguments_are_validated(tmp_path):
    s = stager(tmp_path, FakeApi([]))
    for kw in ({"types": ("LAW",)}, {"per_page": 5000}, {"types": ()}):
        with pytest.raises(fr.StagingError):
            s.stage("2026-11-01", "2026-11-30", **kw)


def test_empty_range_is_complete_with_zero_documents(tmp_path):
    report = run(tmp_path, FakeApi([]))
    assert report["completeness"] == "complete" and report["staged_documents"] == 0 == report["expected_documents"]


def test_staged_documents_match_the_json_schema(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "src/regkg/schemas/staged_fr_document.schema.json").read_text())
    report = run(tmp_path, FakeApi(make_docs(8)))
    docs = fr.FederalRegisterStager.load_documents(Path(report["documents_path"]))
    for doc in docs.values():
        jsonschema.validate(doc, schema)
    sample = next(d for d in docs.values() if d["is_proposed"])
    for bad in ({**sample, "treat_as_effective_law": True}, {**sample, "review_status": "approved"},
                {**sample, "is_proposed": False}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)


def test_cli_exit_code_reflects_completeness(tmp_path, capsys):
    api = FakeApi(make_docs(25))
    client = HttpClient(api, min_interval=0, sleep=lambda s: None)
    args = ["--start", "2026-11-01", "--end", "2026-11-30", "--per-page", "10", "--out", str(tmp_path)]
    assert fetch_federal_register.main(args + ["--max-pages", "1"], client=client) == 2
    assert fetch_federal_register.main(args, client=client) == 0
    assert '"completeness": "complete"' in capsys.readouterr().out


def test_urls_use_documented_parameters():
    url = urllib.parse.unquote(fr.documents_url("2026-11-01", "2026-11-30", ("RULE", "PRORULE"), 2, 200))
    assert url.startswith("https://www.federalregister.gov/api/v1/documents.json?per_page=200&page=2&order=oldest")
    assert "conditions[publication_date][gte]=2026-11-01" in url and "conditions[type][]=PRORULE" in url
    assert "fields[]=effective_on" in url
    assert "/documents/facets/daily?" in fr.facet_url("2026-11-01", "2026-11-30", ("RULE",))


def test_cfr_filter_reaches_both_endpoints_and_changes_the_run(tmp_path):
    api = FakeApi(make_docs(5))
    plain = run(tmp_path, api)
    narrowed = stager(tmp_path, api).stage("2026-11-01", "2026-11-30", per_page=10, cfr=(99, "900"))
    assert narrowed["completeness"] == "complete" and narrowed["query"]["cfr"] == {"title": 99, "part": "900"}
    assert narrowed["run_fingerprint"] != plain["run_fingerprint"] and "cfr" not in plain["query"]
    cfr_calls = [urllib.parse.parse_qs(urllib.parse.urlparse(u).query) for u in api.calls if "conditions%5Bcfr" in u]
    assert len(cfr_calls) == 2 and all(q["conditions[cfr][title]"] == ["99"] and q["conditions[cfr][part]"] == ["900"]
                                       for q in cfr_calls)


def test_window_days_widens_windows_and_is_validated(tmp_path):
    api = FakeApi(make_docs(5))
    report = stager(tmp_path, api).stage("2026-01-01", "2026-12-31", per_page=10, window_days=366)
    assert report["windows_total"] == 1 and report["completeness"] == "complete"
    for bad in ({"window_days": 0}, {"cfr": ("x", "900")}, {"cfr": (99, "9 0")}, {"cfr": (99,)}):
        with pytest.raises(fr.StagingError):
            stager(tmp_path, api).stage("2026-11-01", "2026-11-30", **bad)
