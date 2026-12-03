import json
import os

import pytest

from conftest import T0
from regkg.ids import sha256_hex
from regkg.storage.raw import ArtifactCorrupt, RawStore


def put(raw, data=b"<x/>", **kw):
    return raw.put(data, source_id="synthetic_fixture", source_url="fixture://x", retrieved_at=T0, **kw)


def test_put_is_content_addressed_and_traceable(raw):
    record = put(raw, source_version="2026-01-15", source_version_basis="fixture_declared")
    digest = sha256_hex(b"<x/>")
    assert record["artifact_sha256"] == digest and record["byte_length"] == 4
    assert raw.get(digest) == b"<x/>"
    assert raw.retrievals(digest)[0]["source_url"] == "fixture://x"


def test_unknown_source_version_is_recorded_as_null_not_invented(raw):
    assert put(raw)["source_version"] is None
    assert raw.manifest()[0]["source_version"] is None


def test_duplicate_bytes_are_stored_once_but_every_retrieval_is_logged(raw):
    put(raw)
    put(raw)
    assert len(raw.manifest()) == 2
    assert raw.verify() == {"objects_checked": 1, "corrupt": [], "missing": [], "ok": True}


def test_objects_are_read_only(raw):
    record = put(raw)
    mode = os.stat(raw.object_path(record["artifact_sha256"])).st_mode & 0o777
    assert mode == 0o444


def test_tampering_is_detected_on_read_and_verify(raw):
    record = put(raw)
    path = raw.object_path(record["artifact_sha256"])
    os.chmod(path, 0o644)
    path.write_bytes(b"<tampered/>")
    with pytest.raises(ArtifactCorrupt):
        raw.get(record["artifact_sha256"])
    with pytest.raises(ArtifactCorrupt):
        put(raw)
    assert raw.verify()["corrupt"] == [record["artifact_sha256"]]


def test_missing_object_is_reported(raw):
    record = put(raw)
    os.remove(raw.object_path(record["artifact_sha256"]))
    report = raw.verify()
    assert report["missing"] == [record["artifact_sha256"]] and not report["ok"]


def test_text_is_refused(raw):
    with pytest.raises(TypeError):
        raw.put("decoded text", source_id="s", source_url="u")


def test_failures_and_quarantine_are_kept_out_of_the_object_area(raw):
    raw.record_failure(source_id="s", source_url="u", error="HTTP 503", http_status=503, retrieved_at=T0)
    info = raw.quarantine(b"<html>", reason="block page", source_id="s", source_url="u", retrieved_at=T0)
    assert raw.manifest()[0]["error"] == "HTTP 503" and raw.manifest()[0]["artifact_sha256"] is None
    assert not raw.has(info["artifact_sha256"])
    assert json.loads((raw.root / "quarantine" / (info["artifact_sha256"] + ".json")).read_text())["reason"] == "block page"


def test_manifest_records_match_the_json_schema(raw):
    jsonschema = pytest.importorskip("jsonschema")
    from conftest import ROOT
    schema = json.loads((ROOT / "src/regkg/schemas/manifest_record.schema.json").read_text())
    put(raw)
    raw.record_failure(source_id="s", source_url="u", error="boom", retrieved_at=T0)
    for record in raw.manifest():
        jsonschema.validate(record, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**raw.manifest()[0], "error": "but it has an artifact"}, schema)
