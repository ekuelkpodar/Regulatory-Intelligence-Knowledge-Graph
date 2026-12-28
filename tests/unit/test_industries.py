"""The industry catalog, the dry-run plan and the coverage report.

The catalog under ``config/`` is read as committed; broken variants are copies in a temporary directory. Nothing
here uses the network, and a corpus directory made for a test holds counts only, never text.
"""
import csv
import hashlib
import importlib
import json
import shutil
import socket

import jsonschema
import pytest

from regkg import explorer, ids, industries
from regkg.__main__ import main
from regkg.industries import catalog as catalog_module, coverage, plan
from regkg.review import ReviewWorkflow, locate_quote

from conftest import ROOT, UI_SOURCE

CONFIG, REFERENCE, CORPUS = ROOT / "config", ROOT / "data" / "reference", ROOT / "data" / "corpus"
EXPECTED_IDS = """nuclear-energy banking pharmaceuticals healthcare aviation defense medical-devices insurance securities
oil-gas electricity biotechnology chemicals telecom food mining automotive maritime rail water waste construction
agriculture trucking education ai cloud cybersecurity digital-assets fintech labs clinical-research space tobacco alcohol
cannabis gaming firearms property-finance legal-services accounting electronics semiconductors robotics data-brokers
healthcare-it long-term-care emergency-security veterinary cosmetics""".split()


@pytest.fixture(scope="module")
def real():
    return industries.load(CONFIG, REFERENCE)


@pytest.fixture
def copy(tmp_path):
    """A private copy of the catalog, with helpers to change one file and reload."""
    target = tmp_path / "config"
    shutil.copytree(CONFIG, target)

    class Copy:
        path = target

        @staticmethod
        def edit(relative, change):
            file = target / relative
            document = json.loads(file.read_text(encoding="utf-8"))
            change(document)
            file.write_text(json.dumps(document), encoding="utf-8")

        @staticmethod
        def problems():
            with pytest.raises(industries.CatalogError) as caught:
                industries.load(target, REFERENCE)
            return caught.value.problems

        @staticmethod
        def load():
            return industries.load(target, REFERENCE)
    return Copy


def legacy_id(label):
    return "regkg:industry/us/" + ids.slugify(label)


def seed_rows():
    with (ROOT / "data" / "seed.psv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="|"))


def fake_corpus(directory, title, part, leave_out=()):
    """Committed-file stand-ins for one part: counts only."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"us-cfr-t{title}-pt{part}"
    (directory / f"{stem}.manifest.json").write_text(json.dumps(
        {"counts": {"snapshots": 3, "unavailable": 0, "sections": 12, "section_versions": 14}}))
    for name in plan.COMMITTED_FILES:
        if name not in leave_out:
            (directory / f"{stem}.{name}.json").write_text(json.dumps({"counts": {"candidates": 7}}))
    return directory


def run(capsys, *argv):
    code = main(list(argv))
    return code, json.loads(capsys.readouterr().out)


# -- the catalog as committed -------------------------------------------------------------------
def test_there_are_fifty_profiles_with_the_identifiers_this_release_fixed(real):
    assert list(real.profiles) == EXPECTED_IDS and len(set(EXPECTED_IDS)) == 50
    assert [p["rank"] for p in real.profiles.values()] == list(range(1, 51))
    assert real.version == "2.0.0" and real.taxonomy["industries"] == EXPECTED_IDS
    for industry_id, profile in real.profiles.items():
        assert real.canonical_id(industry_id) == "regkg:industry-profile/us/" + industry_id
        assert profile["review_policy"] == {"human_approval": True, "primary_source": True}
        assert set(profile["jurisdiction_layers_not_covered"]) == {"state", "tribal", "territorial", "local"}
    assert len({p["name"] for p in real.profiles.values()}) == 50


def test_the_profile_identifiers_never_collide_with_the_seed_registry(real):
    old = {legacy_id(row["industry"]) for row in seed_rows()}
    new = {real.canonical_id(i) for i in real.profiles}
    assert len(old) == 45 and not old & new
    assert all(i.startswith("regkg:industry/us/") for i in old)                 # the legacy scheme is untouched


def test_every_seed_label_and_seed_registry_id_resolves_to_exactly_one_profile(real):
    labels = sorted({row["industry"] for row in seed_rows()})
    aliases = {a["legacy_label"]: a for a in real.aliases}
    assert len(labels) == 45 and sorted(aliases) == labels and len(real.aliases) == 45
    for label in labels:
        profile = real.resolve(label)
        assert label in profile["legacy_aliases"]
        assert real.resolve(legacy_id(label)) is profile
        assert aliases[label]["legacy_registry_id"] == legacy_id(label)
        assert aliases[label]["status"] == "unreviewed"
    assert sum(len(p["legacy_aliases"]) for p in real.profiles.values()) == 45
    assert sorted(i for i, p in real.profiles.items() if not p["legacy_aliases"]) == sorted(
        ["healthcare-it", "long-term-care", "emergency-security", "veterinary", "cosmetics"])


def test_a_profile_resolves_by_id_canonical_id_and_name_and_nothing_else(real):
    profile = real.profiles["healthcare-it"]
    for reference in ("healthcare-it", "regkg:industry-profile/us/healthcare-it", "Electronic health records and healthcare IT",
                      "  electronic health records and healthcare it "):
        assert real.resolve(reference) is profile
    for unknown in ("health", "regkg:industry/us/nothing", "", "541"):
        with pytest.raises(KeyError):
            real.resolve(unknown)


def test_nothing_in_the_catalog_claims_to_be_verified_or_reviewed(real):
    for profile in real.profiles.values():
        assert all(t["status"] == "candidate" and t["verified_at"] is None for t in profile["targets"])
        assert all(n["status"] == "candidate" and n["fit"] == "unreviewed" for n in profile["naics_candidates"])
    assert all(alias["status"] == "unreviewed" for alias in real.aliases)
    assert all(s["rate_policy"]["status"] == "unverified" for s in real.sources.values())
    assert all(s["rights"]["status"] != "confirmed_public" for s in real.sources.values())
    assert all(s["access"]["credential_ref"] is None for s in real.sources.values())


def test_every_naics_candidate_exists_in_the_reference_and_seed_hints_are_marked(real):
    from regkg import naics
    reference = naics.Reference.load(REFERENCE, "2022")
    hints = {}
    for row in seed_rows():
        hints.setdefault(row["industry"], set()).update(c.strip() for c in row["naics_hint"].split(",") if c.strip())
    for profile in real.profiles.values():
        from_seed = set().union(*(hints[label] for label in profile["legacy_aliases"])) if profile["legacy_aliases"] else set()
        for item in profile["naics_candidates"]:
            assert item["vintage"] == 2022 and reference.lookup(item["code"]) is not None
            assert (item["origin"] == "seed_hint") == (item["code"] in from_seed)


def test_an_implemented_adapter_names_a_module_that_exists(real):
    implemented = {s["source_id"]: s["adapter"]["module"] for s in real.sources.values() if s["adapter"]["status"] == "implemented"}
    assert set(implemented) == {"ecfr_versioner_v1", "federal_register_api_v1", "govinfo_fr_html", "census_naics"}
    for module in implemented.values():
        importlib.import_module(module)
    assert set(plan.ADAPTERS) <= set(implemented)
    used = {t["source"] for p in real.profiles.values() for t in p["targets"]}
    assert used == {"ecfr_versioner_v1"}                                # no profile plans against a source without an adapter


def test_the_config_files_satisfy_the_published_schemas():
    schemas = ROOT / "src" / "regkg" / "schemas"
    profile_schema = json.loads((schemas / "industry_profile.schema.json").read_text())
    files = sorted((CONFIG / "industries").glob("*.json"))
    assert len(files) == 50
    for file in files:
        jsonschema.validate(json.loads(file.read_text()), profile_schema)
    jsonschema.validate(json.loads((CONFIG / "sources.json").read_text()),
                        json.loads((schemas / "source_registry.schema.json").read_text()))
    broken = json.loads(files[0].read_text())
    broken["targets"].append({"source": "ecfr_versioner_v1", "title": 21, "part": "800-899", "status": "candidate", "verified_at": None})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, profile_schema)
    broken = json.loads(files[0].read_text())
    broken["applies_to_all_companies"] = True
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, profile_schema)


def test_the_seed_and_its_exports_are_not_touched_by_the_catalog(expected_baseline):
    seed = (ROOT / "data" / "seed.psv").read_bytes()
    assert hashlib.sha256(seed).hexdigest() == expected_baseline["seed_sha256"]
    assert len(seed_rows()) == 59
    assert not any(path.suffix == ".json" and "industr" in path.name for path in (ROOT / "data").glob("*"))


# -- the loader fails closed ---------------------------------------------------------------------
def test_a_duplicate_alias_or_one_claimed_by_two_industries_is_refused(copy):
    copy.edit("aliases.json", lambda d: d["aliases"].append(dict(d["aliases"][0], industry_id="banking")))
    assert any("resolves to both" in p for p in copy.problems())


def test_an_alias_that_shadows_a_current_name_or_id_is_refused(copy):
    copy.edit("aliases.json", lambda d: d["aliases"].append(
        {"legacy_label": "Cosmetics and personal care products", "legacy_registry_id": "regkg:industry/us/x",
         "industry_id": "chemicals", "relation": "merged", "status": "unreviewed"}))
    copy.edit("industries/chemicals.json", lambda d: d["legacy_aliases"].append("Cosmetics and personal care products"))
    assert any("collides with the current name or ID" in p for p in copy.problems())


def test_a_profile_and_the_alias_file_must_agree(copy):
    copy.edit("industries/banking.json", lambda d: d["legacy_aliases"].clear())
    assert "industry banking: legacy_aliases and aliases.json disagree" in copy.problems()


def test_a_target_that_names_an_unknown_source_is_refused(copy):
    copy.edit("industries/banking.json", lambda d: d["targets"][0].update(source="sec_edgar_v9"))
    assert any("names unknown source 'sec_edgar_v9'" in p for p in copy.problems())


def test_a_source_removed_from_the_registry_breaks_every_profile_that_uses_it(copy):
    copy.edit("sources.json", lambda d: d["sources"].remove(next(s for s in d["sources"] if s["source_id"] == "ecfr_versioner_v1")))
    problems = copy.problems()
    assert sum("names unknown source 'ecfr_versioner_v1'" in p for p in problems) == 216


@pytest.mark.parametrize("change, message", [
    (lambda n: n.update(vintage=2017), "NAICS vintage 2017 is not a loaded reference"),
    (lambda n: n.update(code="999999"), "NAICS code '999999' is not in the 2022 reference"),
    (lambda n: n.update(fit="exact"), "states a fit nobody has reviewed"),
    (lambda n: n.update(origin="guessed"), "unknown status, fit or origin"),
])
def test_a_naics_candidate_must_exist_in_a_loaded_vintage_and_claim_no_unreviewed_fit(copy, change, message):
    copy.edit("industries/banking.json", lambda d: change(d["naics_candidates"][0]))
    assert any(message in p for p in copy.problems())


@pytest.mark.parametrize("target, message", [
    ({"part": "800-899"}, "is not a single part"),
    ({"part": "chapter I"}, "is not a single part"),
    ({"title": 0}, "no CFR title between 1 and 50"),
    ({"title": "21"}, "no CFR title between 1 and 50"),
    ({"status": "approved"}, "unknown status 'approved'"),
    ({"status": "verified"}, "verified exactly when it has a verification date"),
    ({"verified_at": "2026-12-04"}, "verified exactly when it has a verification date"),
])
def test_a_target_is_one_part_with_an_honest_status(copy, target, message):
    copy.edit("industries/medical-devices.json", lambda d: d["targets"][0].update(target))
    assert any(message in p for p in copy.problems())


def test_the_same_target_twice_in_one_profile_is_refused(copy):
    copy.edit("industries/medical-devices.json", lambda d: d["targets"].append(dict(d["targets"][0])))
    assert any("is listed twice" in p for p in copy.problems())


def test_a_profile_cannot_carry_unknown_keys_addresses_or_credentials(copy):
    copy.edit("industries/cloud.json", lambda d: d.update(applies_to="every cloud provider"))
    assert any("unknown key 'applies_to'" in p for p in copy.problems())
    copy.edit("industries/cloud.json", lambda d: (d.pop("applies_to"), d["data_source_leads"].append("https://example.invalid/feed")))
    assert any("holds an address" in p for p in copy.problems())
    copy.edit("industries/cloud.json", lambda d: (d["data_source_leads"].pop(), d["review_policy"].update(api_key="x")))
    assert any("looks like a credential" in p for p in copy.problems())


def test_a_profile_cannot_drop_the_review_policy_or_a_jurisdiction_layer(copy):
    copy.edit("industries/cloud.json", lambda d: d["review_policy"].update(human_approval=False))
    assert any("must require human approval" in p for p in copy.problems())
    copy.edit("industries/cloud.json", lambda d: (d["review_policy"].update(human_approval=True), d.pop("required_facts")))
    assert any("missing 'required_facts'" in p for p in copy.problems())


def test_ranks_names_files_and_the_taxonomy_list_must_agree(copy):
    copy.edit("industries/cosmetics.json", lambda d: d.update(rank=49))
    problems = copy.problems()
    assert any("is also used by" in p for p in problems) and any("without gaps" in p for p in problems)
    copy.edit("industries/cosmetics.json", lambda d: d.update(rank=50, name="Medical devices"))
    assert any("the name is also used by" in p for p in copy.problems())
    copy.edit("industries/cosmetics.json", lambda d: d.update(name="Cosmetics and personal care products", industry_id="cosmetic"))
    assert any("the file name and industry_id differ" in p for p in copy.problems())


def test_a_missing_or_unlisted_profile_file_is_refused(copy):
    (copy.path / "industries" / "veterinary.json").unlink()
    assert "taxonomy.json lists 'veterinary' but industries/veterinary.json is missing" in copy.problems()
    shutil.copy(CONFIG / "industries" / "veterinary.json", copy.path / "industries" / "veterinary.json")
    shutil.copy(CONFIG / "industries" / "veterinary.json", copy.path / "industries" / "pets.json")
    assert any("industries/pets.json is not listed in taxonomy.json" in p for p in copy.problems())


def test_a_source_holds_no_credential_and_no_plain_http_address(copy):
    def first(d):
        return d["sources"][0]
    copy.edit("sources.json", lambda d: first(d)["access"].update(credential_ref="sk-live-0123456789"))
    assert any("must name an environment variable" in p for p in copy.problems())
    copy.edit("sources.json", lambda d: first(d)["access"].update(credential_ref="REGKG_ECFR_KEY"))
    assert copy.load().sources["ecfr_versioner_v1"]["access"]["credential_ref"] == "REGKG_ECFR_KEY"
    copy.edit("sources.json", lambda d: first(d).update(entry_point="http://www.ecfr.gov/"))
    assert any("must be an https address" in p for p in copy.problems())
    copy.edit("sources.json", lambda d: (first(d).update(entry_point="https://www.ecfr.gov/"), first(d)["adapter"].update(module=None)))
    assert any("adapter status and module disagree" in p for p in copy.problems())
    copy.edit("sources.json", lambda d: (first(d)["adapter"].update(module="regkg.ingest.ecfr"), first(d)["rights"].update(token="abc")))
    assert any("unknown key 'token'" in p for p in copy.problems())


def test_a_source_id_is_unique_in_the_registry(copy):
    copy.edit("sources.json", lambda d: d["sources"].append(dict(d["sources"][0])))
    assert "source ecfr_versioner_v1: duplicate source_id" in copy.problems()


def test_a_broken_file_is_reported_not_raised(copy, tmp_path):
    (copy.path / "aliases.json").write_text("{not json")
    assert any("aliases.json is not valid JSON" in p for p in copy.problems())
    with pytest.raises(industries.CatalogError) as caught:
        industries.load(tmp_path / "nowhere", REFERENCE)
    assert any("is missing" in p for p in caught.value.problems)


def test_without_the_naics_reference_the_catalog_does_not_load(tmp_path):
    with pytest.raises(industries.CatalogError) as caught:
        industries.load(CONFIG, tmp_path)
    assert any("NAICS" in p for p in caught.value.problems)


# -- the plan -------------------------------------------------------------------------------------
def test_the_plan_is_deterministic_and_counts_each_part_once(real, tmp_path):
    empty = tmp_path / "corpus"
    empty.mkdir()
    first, second = plan.build(real, None, empty), plan.build(real, None, empty)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["dry_run"] is True
    totals = first["totals"]
    references = sum(len(p["targets"]) for p in real.profiles.values())
    unique = {(t["title"], t["part"]) for p in real.profiles.values() for t in p["targets"]}
    assert totals["target_references"] == references == 216
    assert totals["jobs"] == len(unique) == len({j["job_key"] for j in first["jobs"]}) == 189
    assert totals["references_saved_by_deduplication"] == references - len(unique)
    assert totals["by_state"] == {"planned": 189}
    assert totals["estimated_requests"] is None and totals["estimated_storage_bytes"] is None
    assert all(j["state"] == "planned" and j["committed"] is None for j in first["jobs"])
    assert [j["target_id"] for j in first["jobs"]] == [j["target_id"] for j in sorted(first["jobs"], key=plan._order)]


def test_the_order_in_which_industries_are_named_does_not_change_the_plan(real):
    a = plan.build(real, ["cloud", "healthcare", "healthcare-it"], CORPUS)
    b = plan.build(real, ["Electronic health records and healthcare IT", "healthcare", "cloud", "cloud"], CORPUS)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["industries"] == ["healthcare", "cloud", "healthcare-it"] and a["totals"]["industries"] == 3   # rank order, once


def test_one_part_asked_for_by_three_industries_is_one_job(real):
    report = plan.build(real, ["healthcare", "healthcare-it", "cloud"], CORPUS)
    hipaa = [j for j in report["jobs"] if j["target_id"] == ids.cfr_part_id(45, "164")]
    assert len(hipaa) == 1
    assert hipaa[0]["requested_by"] == ["cloud", "healthcare", "healthcare-it"]
    assert set(hipaa[0]["target_statuses"].values()) == {"candidate"}
    for industry in ("healthcare", "healthcare-it", "cloud"):
        assert hipaa[0]["job_key"] in report["targets_by_industry"][industry]
    assert report["totals"]["jobs"] == len(report["jobs"]) < report["totals"]["target_references"]
    assert report["totals"]["shared_jobs"] == sum(len(j["requested_by"]) > 1 for j in report["jobs"])
    alone = plan.build(real, ["cloud"], CORPUS)
    assert next(j for j in alone["jobs"] if j["target_id"] == hipaa[0]["target_id"])["job_key"] == hipaa[0]["job_key"]


def test_a_job_key_depends_on_source_target_scope_and_adapter_version_only():
    scope = {"kind": "part_history", "from": "2017-01-01"}
    key = plan.job_key("ecfr_versioner_v1", "/us/cfr/t45/pt164", scope, "1")
    assert key == plan.job_key("ecfr_versioner_v1", "/us/cfr/t45/pt164", dict(reversed(list(scope.items()))), "1")
    assert key.startswith("job_") and len(key) == 24
    others = {plan.job_key("ecfr_versioner_v2", "/us/cfr/t45/pt164", scope, "1"),
              plan.job_key("ecfr_versioner_v1", "/us/cfr/t45/pt160", scope, "1"),
              plan.job_key("ecfr_versioner_v1", "/us/cfr/t45/pt164", dict(scope, **{"from": "2018-01-01"}), "1"),
              plan.job_key("ecfr_versioner_v1", "/us/cfr/t45/pt164", scope, "2")}
    assert len(others) == 4 and key not in others


def test_held_and_partly_held_parts_are_told_apart_from_committed_files(real, tmp_path):
    corpus = fake_corpus(tmp_path / "corpus", 45, "164")
    fake_corpus(corpus, 45, "160", leave_out=("candidates", "fr-text"))
    report = plan.build(real, ["healthcare-it"], corpus)
    states = {j["citation"]: j["state"] for j in report["jobs"]}
    assert states["45 CFR part 164"] == "succeeded" and states["45 CFR part 160"] == "partial"
    assert states["45 CFR part 170"] == "planned"
    partial = next(j for j in report["jobs"] if j["citation"] == "45 CFR part 160")
    assert partial["committed"]["missing_files"] == ["candidates", "fr-text"] and partial["committed"]["candidates"] is None
    assert report["totals"]["by_state"] == {"partial": 1, "planned": 3, "succeeded": 1}


def test_what_cannot_be_planned_is_listed_and_never_becomes_a_job(real):
    report = plan.build(real, ["cosmetics", "defense"], CORPUS)
    assert report["targets_by_industry"]["cosmetics"] == []
    assert {u["industry_id"] for u in report["unresolved_targets"]} == {"cosmetics", "defense"}
    assert len(report["unresolved_targets"]) == report["totals"]["unresolved_targets"] == sum(
        len(real.profiles[i]["unresolved_targets"]) for i in ("cosmetics", "defense"))
    assert "candidates" in report["note"] and "Nothing was fetched" in report["note"]
    with pytest.raises(KeyError):
        plan.build(real, ["no-such-industry"], CORPUS)


PILOT = ["18 CFR part 39", "31 CFR part 1020", "40 CFR part 141", "42 CFR part 493", "45 CFR part 164", "49 CFR part 395"]


def test_the_plan_for_the_committed_corpus_finds_every_record_of_the_fourteen_held_parts(real):
    report = plan.build(real, None, CORPUS)
    held = {j["citation"] for j in report["jobs"] if j["state"] == "succeeded"}
    assert held >= set(PILOT + [f"21 CFR part {n}" for n in (801, 803, 806, 807, 812, 820, 821, 830)])
    assert all(j["committed"]["missing_files"] == [] for j in report["jobs"] if j["state"] == "succeeded")
    assert all(j["committed"]["missing_files"] for j in report["jobs"] if j["state"] == "partial")
    # a state of the files, not of review. The catalog's other parts are being loaded (2026-12-05), so only the sum is fixed
    states = report["totals"]["by_state"]
    assert sum(states.values()) == 189 and set(states) <= {"planned", "partial", "succeeded"}
    manifests = len(list(CORPUS.glob("*.manifest.json")))
    assert states.get("partial", 0) + states.get("succeeded", 0) == manifests >= 14


def test_planning_opens_no_socket_and_writes_no_file(real, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the plan must not use the network")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    corpus = fake_corpus(tmp_path / "corpus", 21, "801")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    plan.build(real, None, corpus)
    coverage.report(real, None, corpus)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


# -- coverage -------------------------------------------------------------------------------------
def test_coverage_counts_selected_parts_only_and_never_reports_an_unknown_as_zero(real, tmp_path):
    corpus = fake_corpus(tmp_path / "corpus", 21, "812")
    fake_corpus(corpus, 21, "814", leave_out=("links",))
    report = coverage.report(real, ["medical-devices", "cosmetics", "clinical-research"], corpus)
    devices, research, cosmetics = report["industries"]                # rank order, whatever order was asked for
    assert devices["targets"]["coverage"] == {"numerator": 1, "denominator": 10, "fraction": 0.1}
    assert devices["targets"]["partial"] == 1 and devices["targets"]["not_attempted"] == 8
    assert devices["targets"]["blocked"] is None and devices["targets"]["stale"] is None
    assert devices["approved_assertions"] is None and report["review_counts_from"] is None
    by_citation = {s["citation"]: s for s in devices["slices"]}
    assert by_citation["21 CFR part 812"]["level"] == "L3" and by_citation["21 CFR part 812"]["shared_with"] == ["clinical-research"]
    assert by_citation["21 CFR part 814"]["level"] == "L2" and by_citation["21 CFR part 814"]["state"] == "partial"
    untouched = by_citation["21 CFR part 801"]
    assert untouched["level"] == "L1" and untouched["state"] == "not_attempted"
    assert all(untouched[k] is None for k in ("sections", "snapshots", "pattern_candidates", "missing_files", "assertions"))
    assert devices["maturity"]["lowest_slice"] == "L1" and devices["maturity"]["highest_slice"] == "L3"

    assert cosmetics["targets"]["expected"] == 0 and cosmetics["targets"]["coverage"]["fraction"] is None
    assert cosmetics["maturity"]["lowest_slice"] == "L0" and cosmetics["pattern_candidates"] is None
    assert len(cosmetics["unresolved_targets"]) >= 1
    assert research["targets"]["complete"] == 1                                 # the part held once counts for both
    assert report["totals"]["unique_targets_complete"] == 1 and report["totals"]["unique_targets_partial"] == 1
    assert report["totals"]["industries_with_no_part_level_target"] == 1
    assert report["totals"]["approved_assertions"] is None
    assert set(report["levels"]) == {"L0", "L1", "L2", "L3"}                    # nothing above L3 is awarded by software
    for industry in report["industries"]:
        assert industry["jurisdiction"] == {"federal": "selected targets only", "state": "not covered", "tribal": "not covered",
                                            "territorial": "not covered", "local": "not covered"}
    assert "Nothing here says a provision applies" in report["note"]


def test_coverage_of_the_committed_corpus(real):
    report = coverage.report(real, None, CORPUS)
    devices = next(i for i in report["industries"] if i["industry_id"] == "medical-devices")
    share = devices["targets"]["coverage"]                       # eight device parts first; the other two since 2026-12-05
    assert share["denominator"] == 10 and 8 <= share["numerator"] <= 10 and share["fraction"] == share["numerator"] / 10
    assert devices["pattern_candidates"] >= 584
    totals = report["totals"]
    assert (totals["industries"], totals["unique_targets"]) == (50, 189) and totals["industries_with_no_part_level_target"] == 1
    # the catalog's other parts are being loaded (2026-12-05): the fourteen first parts are a floor, the files give the sum
    assert totals["unique_targets_complete"] >= 14 and totals["industries_with_a_held_target"] >= 12
    assert totals["unique_targets_complete"] + totals["unique_targets_partial"] == len(list(CORPUS.glob("*.manifest.json")))
    assert sum(i["targets"]["complete"] > 0 for i in report["industries"]) >= 12
    hipaa = [i["industry_id"] for i in report["industries"]
             if any(s["citation"] == "45 CFR part 164" and s["state"] == "complete" for s in i["slices"])]
    assert hipaa == ["healthcare", "cloud", "cybersecurity", "healthcare-it", "long-term-care"]   # held once, shown for five


def test_with_a_store_coverage_counts_assertions_by_status_and_approved_ones_separately(real, loaded, tmp_path):
    workflow = ReviewWorkflow(loaded)
    section = "/us/cfr/t99/s900.3"
    version = loaded.as_of(section, "2026-03-01")["version"]
    quote = "Quality records must be retained for 5 years from the date of manufacture."
    for n in range(2):
        workflow.propose(subject=section, predicate="HAS_OBLIGATION", object=f"synthetic {n}", created_by="extractor:x",
                         method="manual_fixture", provision_version_id=version["id"], span=locate_quote(version["text"], quote),
                         quote=quote, source_legal_status="codified", recorded_at="2026-12-03T00:00:00Z")
    counts = coverage._review_counts(loaded, "/us/cfr/t99/pt900")
    assert counts["candidate"] == 2 and counts["approved"] == 0 and sum(counts.values()) == 2
    assert coverage._review_counts(None, "/us/cfr/t99/pt900") is None
    report = coverage.report(real, ["cosmetics"], tmp_path, store=loaded)
    assert report["review_counts_from"] == "the canonical store" and report["totals"]["approved_assertions"] == 0


# -- the commands ---------------------------------------------------------------------------------
def test_list_industries_prints_fifty_and_refuses_a_broken_catalog(capsys, copy):
    code, out = run(capsys, "list-industries", "--config", str(CONFIG), "--reference", str(REFERENCE))
    assert code == 0 and out["counts"] == {"industries": 50, "legacy_aliases": 45, "authorities": 83, "sources": 32,
                                           "sources_with_an_adapter": 4}
    assert [i["industry_id"] for i in out["industries"]] == EXPECTED_IDS
    assert out["industries"][6]["canonical_id"] == "regkg:industry-profile/us/medical-devices"
    copy.edit("industries/banking.json", lambda d: d["targets"][0].update(source="nowhere"))
    code, out = run(capsys, "list-industries", "--config", str(copy.path), "--reference", str(REFERENCE))
    assert code == 1 and out["status"] == "refused" and any("unknown source" in p for p in out["problems"])


def test_industry_plan_needs_the_dry_run_flag_and_a_choice_of_industries(capsys, tmp_path):
    base = ["--config", str(CONFIG), "--reference", str(REFERENCE), "--corpus", str(CORPUS)]
    code, out = run(capsys, "industry-plan", "--industry", "cloud", *base)
    assert code == 1 and "pass --dry-run" in out["error"]
    for choice in ([], ["--all", "--industry", "cloud"]):
        code, out = run(capsys, "industry-plan", "--dry-run", *choice, *base)
        assert code == 1 and out["status"] == "refused"
    code, out = run(capsys, "industry-plan", "--dry-run", "--industry", "clouds", *base)
    assert code == 1 and "unknown industry 'clouds'" in out["error"]


def test_industry_plan_is_reproducible_writes_only_where_told_and_touches_no_store(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    base = ["--config", str(CONFIG), "--reference", str(REFERENCE), "--corpus", str(CORPUS)]
    argv = ["--workdir", str(tmp_path / "work"), "industry-plan", "--dry-run", "--industry", "Cloud computing",
            "--industry", "healthcare-it", *base]
    code, first = run(capsys, *argv)
    assert code == 0 and first["dry_run"] is True and first["totals"]["industries"] == 2
    assert first["totals"]["target_references"] - first["totals"]["jobs"] == first["totals"]["references_saved_by_deduplication"] == 1
    assert list(tmp_path.iterdir()) == []                                       # no working directory, no store, no file
    code, second = run(capsys, *argv, "--out", str(tmp_path / "out" / "plan.json"))
    assert second == first and json.loads((tmp_path / "out" / "plan.json").read_text()) == first
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out"]
    code, everything = run(capsys, "industry-plan", "--dry-run", "--all", *base)
    assert code == 0 and everything["totals"]["jobs"] == 189


def test_industry_coverage_command(capsys, tmp_path):
    base = ["--config", str(CONFIG), "--reference", str(REFERENCE), "--corpus", str(CORPUS)]
    code, out = run(capsys, "industry-coverage", "--industry", "Medical devices", *base)
    assert code == 0 and out["industries"][0]["targets"]["coverage"]["fraction"] in (0.8, 0.9, 1.0)
    code, out = run(capsys, "industry-coverage", "--all", *base, "--corpus", str(tmp_path))
    assert code == 0 and out["totals"]["unique_targets_complete"] == 0 and out["totals"]["industries_with_a_held_target"] == 0
    code, out = run(capsys, "industry-coverage", *base)
    assert code == 1 and out["status"] == "refused"


# -- the explorer ----------------------------------------------------------------------------------
def test_the_explorer_carries_the_industry_view_with_counts_only(real, loaded, tmp_path):
    workflow = ReviewWorkflow(loaded)
    report = coverage.report(real, None, CORPUS, store=loaded)
    report["industries"][6]["slices"][0]["assertions"] = {"approved": 2, "candidate": 5, "reviewed": 1}
    report["industries"][6]["slices"][5]["assertions"] = None                         # as for a part that is not held
    view = explorer.industry_view(report)
    first = view["industries"][6]["slices"][0]
    assert first["approved_assertions"] == 2 and first["unapproved_assertions"] == 6
    assert "assertions" not in first and "job_key" not in first
    assert view["industries"][6]["slices"][5]["approved_assertions"] is None      # not held: unknown, not zero
    assert "does not say that any provision applies" in view["notice"]

    out = explorer.build(loaded, workflow, tmp_path / "page.html", industries=report)
    assert out["industries"] == 50
    page = (tmp_path / "page.html").read_text(encoding="utf-8")
    data = json.loads(page.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])
    assert len(data["industries"]["industries"]) == 50
    assert json.dumps(data["industries"]).count("regkg:industry-profile/us/") == 50
    assert "candidate\": 5" not in page                                          # no status breakdown leaves the store

    plain = explorer.build(loaded, workflow, tmp_path / "plain.html")
    assert plain["industries"] is None
    data = json.loads((tmp_path / "plain.html").read_text(encoding="utf-8")
                      .split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])
    assert data["industries"] is None


def test_the_industry_view_keeps_its_standing_statements():
    template = explorer.TEMPLATE + UI_SOURCE
    for statement in ("unreviewed profile", "mostly state law, not covered", "has not been reviewed",
                      "No code, label or profile on this page establishes that a provision applies",
                      "not of the law that governs the industry", "Named but not resolved to a part"):
        assert statement in template
    for word in ("compliant", "Compliant", "certified", "applies to you"):
        assert word not in template


def test_build_explorer_reads_the_catalog_from_the_command_line(capsys, tmp_path):
    work = tmp_path / "work"
    assert main(["--workdir", str(work), "pilot-fixture"]) == 0
    capsys.readouterr()
    base = ["--config", str(CONFIG), "--reference", str(REFERENCE), "--corpus", str(CORPUS)]
    code, out = run(capsys, "--workdir", str(work), "build-explorer", *base)
    assert code == 0 and out["industries"] == 50
    code, out = run(capsys, "--workdir", str(work), "build-explorer", "--config", str(tmp_path / "none"))
    assert code == 0 and out["industries"] is None


# -- do the named parts exist? ---------------------------------------------------------------------
class FakeStructure:
    """A table of contents per title holding every part the catalog names, minus what a test removes."""

    def __init__(self, catalog, missing=(), reserved=(), failing=()):
        self.parts, self.missing, self.reserved, self.failing, self.calls = {}, set(missing), set(reserved), set(failing), []
        for profile in catalog.profiles.values():
            for t in profile["targets"]:
                self.parts.setdefault(t["title"], set()).add(t["part"])

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        if url.endswith("/titles.json"):
            return 200, {}, json.dumps({"titles": [{"number": n, "up_to_date_as_of": "2026-01-15"} for n in range(1, 51)]}).encode()
        title = int(url.rsplit("title-", 1)[1].split(".")[0])
        if title in self.failing:
            return 404, {}, b""
        parts = [{"type": "part", "identifier": p, "label_description": f"Synthetic heading {title}-{p}",
                  "reserved": (title, p) in self.reserved, "size": 10,
                  "children": [{"type": "subpart", "children": [{"type": "section"}, {"type": "section"}]}]}
                 for p in sorted(self.parts[title]) if (title, p) not in self.missing]
        return 200, {}, json.dumps({"type": "title", "children": [{"type": "chapter", "children": parts}]}).encode()


def test_the_target_check_finds_missing_and_reserved_parts_and_changes_no_status(real, raw):
    from regkg.industries import targets
    from regkg.ingest.http import HttpClient
    api = FakeStructure(real, missing={(45, "164")}, reserved={(21, "814")})
    report = targets.check(real, HttpClient(api, min_interval=0, sleep=lambda s: None), raw)
    assert report["complete"] and report["counts"] == {"found": 187, "reserved": 1, "not_found": 1, "not_checked": 0, "targets": 189}
    by = {t["citation"]: t for t in report["targets"]}
    assert by["45 CFR part 164"]["result"] == "not_found" and by["45 CFR part 164"]["heading_as_published"] is None
    assert by["45 CFR part 164"]["requested_by"] == ["cloud", "cybersecurity", "healthcare", "healthcare-it", "long-term-care"]
    assert by["21 CFR part 814"]["result"] == "reserved"
    assert by["21 CFR part 820"] == {**by["21 CFR part 820"], "result": "found", "sections_listed": 2,
                                     "heading_as_published": "Synthetic heading 21-820"}
    assert len(api.calls) == 1 + len(report["titles"]) == 29                     # the list of titles, then one request per title
    assert all(t["artifact_sha256"] and t["as_of"] == "2026-01-15" for t in report["titles"].values())
    assert all(t["status"] == "candidate" for p in real.profiles.values() for t in p["targets"])
    assert "no target's status was changed" in report["note"]


def test_a_title_that_cannot_be_read_leaves_its_targets_unchecked_not_missing(real, raw):
    from regkg.industries import targets
    from regkg.ingest.http import HttpClient
    report = targets.check(real, HttpClient(FakeStructure(real, failing={21}), min_interval=0, sleep=lambda s: None), raw)
    assert not report["complete"] and report["problems"] == [{"title": 21, "error": "HTTP 404"}]
    states = {t["result"] for t in report["targets"] if t["citation"].startswith("21 CFR")}
    assert states == {"not_checked"} and report["counts"]["not_found"] == 0 and report["counts"]["not_checked"] == 33      # 33 distinct parts of title 21


def test_check_targets_needs_live(capsys, tmp_path):
    assert main(["--workdir", str(tmp_path), "check-targets"]) == 2
    assert "without --live" in capsys.readouterr().err and not list(tmp_path.iterdir())
