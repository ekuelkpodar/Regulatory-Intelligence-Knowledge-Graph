import csv

import pytest

import build_legacy_map
from conftest import ROOT
from regkg import ids
from regkg.registry import EntityRegistry, RegistryError


def test_provision_ids_are_citation_derived():
    assert ids.cfr_section_id(21, "803.10") == "/us/cfr/t21/s803.10"
    assert ids.cfr_part_id("21", "820") == "/us/cfr/t21/pt820"
    assert ids.paragraph_id("/us/cfr/t21/s803.10", ["a", "1", "i"]) == "/us/cfr/t21/s803.10/a/1/i"


@pytest.mark.parametrize("citation,expected", [
    ("21 CFR 820", "/us/cfr/t21/pt820"),
    ("21 CFR part 820", "/us/cfr/t21/pt820"),
    ("21 CFR 803.10", "/us/cfr/t21/s803.10"),
    ("21 C.F.R. § 803.10(a)(1)", "/us/cfr/t21/s803.10/a/1"),
    ("45 CFR 164.308(a)(1)(ii)(A)", "/us/cfr/t45/s164.308/a/1/ii/A"),
])
def test_citation_resolver(citation, expected):
    assert ids.parse_cfr_citation(citation)["id"] == expected


@pytest.mark.parametrize("citation", ["NERC CIP", "DFARS 252.204-7012", "State-specific", "21 CFR 820.30 and 820.40",
                                      "21 CFR 820 et seq.", "21 CFR 820(a)", "", "21 USC 360"])
def test_citation_resolver_abstains_on_anything_ambiguous(citation):
    with pytest.raises(ids.IdentifierError):
        ids.parse_cfr_citation(citation)


def test_version_id_is_content_addressed_and_heading_sensitive():
    a = ids.version_id("/us/cfr/t99/s900.1", ids.text_digest("§ 900.1 Scope.", "text"))
    assert a == ids.version_id("/us/cfr/t99/s900.1", ids.text_digest("§ 900.1 Scope.", "text"))
    assert a != ids.version_id("/us/cfr/t99/s900.1", ids.text_digest("§ 900.1 Scope and applicability.", "text"))
    assert a.startswith("/us/cfr/t99/s900.1@sha256:")


def test_assertion_id_ignores_review_state_but_not_the_claim():
    base = {"subject": "s", "predicate": "HAS_OBLIGATION", "object": "o", "scope": {}, "jurisdiction": "us",
            "provision_version_id": "v", "span_start": 0, "span_end": 5, "method": "m", "supersedes": None}
    assert ids.assertion_id(base) == ids.assertion_id({**base, "status": "approved", "recorded_at": "later"})
    assert ids.assertion_id(base) != ids.assertion_id({**base, "object": "other"})


def test_rename_keeps_the_canonical_id():
    reg = EntityRegistry()
    cid = reg.mint("Authority", "us", "HHS OCR")
    reg.add_alias(cid, "HHS Office for Civil Rights")
    assert reg.resolve("Authority", "us", "HHS Office for Civil Rights") == cid
    assert reg.mint("Authority", "us", "hhs  office for civil rights") == cid   # idempotent, case/space-insensitive
    assert reg.labels(cid) == ["HHS OCR", "HHS Office for Civil Rights"]


def test_same_label_in_another_jurisdiction_is_a_different_entity():
    reg = EntityRegistry()
    us = reg.mint("Authority", "us", "Department of Health")
    ca = reg.mint("Authority", "us-ca", "Department of Health")
    assert us != ca and reg.resolve("Authority", "us-ca", "Department of Health") == ca


def test_slug_collision_between_distinct_labels_gets_distinct_ids():
    reg = EntityRegistry()
    a = reg.mint("Instrument", "us", "Rule A/B")
    b = reg.mint("Instrument", "us", "Rule A B")
    assert a != b and reg.resolve("Instrument", "us", "Rule A/B") == a


def test_merge_redirects_and_keeps_both_ids_resolvable():
    reg = EntityRegistry()
    a, b = reg.mint("Authority", "us", "Old Agency"), reg.mint("Authority", "us", "New Agency")
    reg.add_legacy(a, "auth_000000000001")
    reg.merge(a, b, note="agency reorganized")
    assert reg.canonical(a) == b
    assert reg.resolve("Authority", "us", "Old Agency") == b
    assert reg.resolve_legacy("auth_000000000001") == b
    with pytest.raises(RegistryError):
        reg.merge(b, a)                       # no cycles


def test_alias_cannot_be_bound_to_two_entities():
    reg = EntityRegistry()
    a, b = reg.mint("Authority", "us", "A"), reg.mint("Authority", "us", "B")
    with pytest.raises(RegistryError):
        reg.add_alias(a, "B")
    assert reg.resolve("Authority", "us", "B") == b


def test_registry_roundtrip(tmp_path):
    reg = EntityRegistry()
    a = reg.mint("Industry", "us", "Medical devices")
    reg.add_legacy(a, "ind_abc")
    reg.save(tmp_path / "r.csv")
    again = EntityRegistry.load(tmp_path / "r.csv")
    assert again.rows == reg.rows and again.resolve_legacy("ind_abc") == a


def test_every_legacy_seed_id_maps_to_exactly_one_canonical_id():
    with (ROOT / "data" / "canonical" / "legacy_id_map.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    with (ROOT / "data" / "nodes.csv").open() as handle:
        legacy = {r["id"] for r in csv.DictReader(handle)}
    assert {r["legacy_id"] for r in rows} == legacy
    assert len({r["canonical_id"] for r in rows}) == len(rows)
    registry = EntityRegistry.load(ROOT / "data" / "canonical" / "entity_registry.csv")
    assert all(registry.resolve_legacy(r["legacy_id"]) == r["canonical_id"] for r in rows)
    pointers = {r["label"]: r for r in rows if r["entity_type"] == "Instrument"}
    # two instruments legitimately point at the same part; non-CFR references get no pointer
    assert pointers["HIPAA Security Rule"]["cfr_pointer"] == pointers["HIPAA Privacy Rule"]["cfr_pointer"] == "/us/cfr/t45/pt164"
    assert pointers["Critical Infrastructure Protection standards"]["cfr_pointer"] == ""
    assert all(r["pointer_precision"] in ("", "part") for r in rows)


def test_legacy_map_rebuild_is_stable(tmp_path):
    import shutil
    shutil.copytree(ROOT / "data" / "canonical", tmp_path / "canonical")
    before = (tmp_path / "canonical" / "entity_registry.csv").read_bytes()
    build_legacy_map.build_map(ROOT / "data", tmp_path / "canonical")
    assert (tmp_path / "canonical" / "entity_registry.csv").read_bytes() == before
    assert (tmp_path / "canonical" / "legacy_id_map.csv").read_bytes() == (ROOT / "data" / "canonical" / "legacy_id_map.csv").read_bytes()
