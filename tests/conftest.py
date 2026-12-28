import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
UI = ROOT / "ui"
UI_SOURCE = (UI / "src" / "app.jsx").read_text(encoding="utf-8")      # the explorer page's components
for extra in (ROOT / "src", ROOT / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from regkg.ingest import ecfr  # noqa: E402
from regkg.review import ReviewWorkflow  # noqa: E402
from regkg.storage.raw import RawStore  # noqa: E402
from regkg.store import CanonicalStore  # noqa: E402

T0 = "2026-12-03T00:00:00Z"
PART = "/us/cfr/t99/pt900"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / "ecfr" / name).read_bytes()


@pytest.fixture
def raw(tmp_path):
    return RawStore(tmp_path / "raw")


@pytest.fixture
def store(tmp_path):
    with CanonicalStore(tmp_path / "canonical.sqlite") as s:
        yield s


def ingest(raw, store, snapshot, name=None):
    name = name or f"title-99_{snapshot}.xml"
    return ecfr.normalize(fixture_bytes(name), raw=raw, store=store, snapshot_date=snapshot,
                          snapshot_basis="fixture_declared", source_url=f"fixture://ecfr/{name}",
                          retrieved_at=T0, recorded_at=T0)


@pytest.fixture
def loaded(raw, store):
    """Store with the three synthetic snapshots ingested in date order."""
    for snapshot in ("2026-01-15", "2026-03-01", "2026-06-01"):
        assert ingest(raw, store, snapshot)["status"] == "ingested"
    return store


@pytest.fixture
def workflow(loaded):
    return ReviewWorkflow(loaded)


@pytest.fixture
def expected_baseline():
    return json.loads((FIXTURES / "baseline" / "v0.1_expected.json").read_text())


@pytest.fixture
def data_copy(tmp_path):
    """A private copy of the seed inputs, so build.py never rewrites the repository's exports in tests."""
    target = tmp_path / "data"
    target.mkdir()
    for name in ("seed.psv", "sources.csv"):
        shutil.copy(ROOT / "data" / name, target / name)
    return target
