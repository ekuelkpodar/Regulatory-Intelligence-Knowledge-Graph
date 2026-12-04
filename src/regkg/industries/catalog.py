"""Load and validate the industry catalog under ``config/``. Reads files only.

Validation fails closed: an unknown key, an unknown reference, a duplicate or
anything that looks like a credential or a fetch address in a profile is a
problem, and a catalog with problems is not loaded. Every problem is reported,
not only the first.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ids, naics

DEFAULT_CONFIG = Path("config")
DEFAULT_REFERENCE = Path("data") / "reference"
CANONICAL_PREFIX = "regkg:industry-profile/us/"
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_FACT = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
_PART = re.compile(r"^[0-9]+[A-Za-z]?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ENV = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SECRET_KEY = re.compile(r"(token|password|passwd|secret|api_?key|credential|authorization)", re.I)

TARGET_STATUSES = {"candidate", "verified", "rejected"}
UNRESOLVED_KINDS = {"range", "chapter", "section", "statute", "non_federal", "unspecified"}
NAICS_STATUSES = {"candidate", "reviewed", "rejected"}
NAICS_FITS = {"unreviewed", "exact", "broad", "narrow", "partial", "unknown"}
NAICS_ORIGINS = {"seed_hint", "expansion_brief", "proposed_unreviewed"}
ALIAS_RELATIONS = {"same_label", "relabelled", "split", "merged"}
ALIAS_STATUSES = {"unreviewed", "reviewed"}
AUTHORITY_KINDS = {"federal", "state_collective", "self_regulatory_or_standards", "unspecified_group"}
ADAPTER_STATUSES = {"implemented", "not_implemented"}
AUTH_KINDS = {"none", "api_key", "unverified"}
RIGHTS_STATUSES = {"unverified", "assumed_public_unconfirmed", "confirmed_public", "restricted"}
LAYERS = {"state", "tribal", "territorial", "local"}

PROFILE_KEYS = {"industry_id", "taxonomy_version", "name", "rank", "jurisdiction", "ecosystems", "legacy_aliases",
                "subindustries", "naics_candidates", "authorities", "targets", "unresolved_targets",
                "regulatory_themes", "data_source_leads", "required_facts", "state_primary",
                "jurisdiction_layers_not_covered", "review_policy"}
TARGET_KEYS = {"source", "title", "part", "status", "verified_at"}
SOURCE_KEYS = {"source_id", "name", "entry_point", "publisher", "jurisdiction", "content_kinds", "planned_use",
               "adapter", "access", "rights", "rate_policy", "owner"}


class CatalogError(ValueError):
    """The catalog is not usable. ``problems`` lists every reason."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__(f"{len(self.problems)} problem(s) in the industry catalog: " + "; ".join(self.problems[:5])
                         + (" ..." if len(self.problems) > 5 else ""))


class Catalog:
    def __init__(self, taxonomy, profiles, aliases, authorities, sources, registry_version):
        self.version = taxonomy["taxonomy_version"]
        self.taxonomy, self.registry_version = taxonomy, registry_version
        self.profiles = {p["industry_id"]: p for p in profiles}                    # in rank order
        self.aliases = aliases
        self.authorities = {a["authority_id"]: a for a in authorities}
        self.sources = {s["source_id"]: s for s in sources}
        self._by_label = {a["legacy_label"].casefold(): a["industry_id"] for a in aliases}
        self._by_label.update({a["legacy_registry_id"]: a["industry_id"] for a in aliases})

    def canonical_id(self, industry_id: str) -> str:
        return CANONICAL_PREFIX + industry_id

    def resolve(self, reference: str) -> dict:
        """The profile for an ID, a canonical ID, a current name, a seed label or a seed registry ID. KeyError if none."""
        text = str(reference).strip()
        if text.startswith(CANONICAL_PREFIX):
            text = text[len(CANONICAL_PREFIX):]
        if text in self.profiles:
            return self.profiles[text]
        for profile in self.profiles.values():
            if profile["name"].casefold() == text.casefold():
                return profile
        found = self._by_label.get(text) or self._by_label.get(text.casefold())
        if found:
            return self.profiles[found]
        raise KeyError(reference)

    def targets(self, profile: dict) -> list:
        """A profile's part-level targets with their canonical provision IDs. Rejected targets are left out."""
        return [{**t, "target_id": ids.cfr_part_id(t["title"], t["part"]), "citation": f"{t['title']} CFR part {t['part']}"}
                for t in profile["targets"] if t["status"] != "rejected"]


def _read(path: Path, problems: list):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{path} is missing")
    except ValueError as exc:
        problems.append(f"{path} is not valid JSON: {exc}")
    return None


def _strings(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{path}[{index}]")
    elif isinstance(value, str):
        yield path, value


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def _check_keys(record, allowed, where, problems, required=None):
    if not isinstance(record, dict):
        problems.append(f"{where} is not an object")
        return False
    for key in sorted(set(record) - allowed):
        problems.append(f"{where}: unknown key {key!r}")
    for key in sorted((required if required is not None else allowed) - set(record)):
        problems.append(f"{where}: missing {key!r}")
    return not (set(record) - allowed) and not ((required if required is not None else allowed) - set(record))


def _check_sources(document, problems) -> list:
    sources = (document or {}).get("sources")
    if not isinstance(sources, list):
        problems.append("sources.json has no list of sources")
        return []
    seen, good = set(), []
    for index, source in enumerate(sources):
        where = f"source {source.get('source_id', index) if isinstance(source, dict) else index}"
        if not _check_keys(source, SOURCE_KEYS, where, problems):
            continue
        if source["source_id"] in seen:
            problems.append(f"{where}: duplicate source_id")
        seen.add(source["source_id"])
        if not re.match(r"^[a-z0-9]+(_[a-z0-9]+)*$", str(source["source_id"])):
            problems.append(f"{where}: source_id is not a lower-case identifier")
        ok = (_check_keys(source["adapter"], {"module", "status"}, where + " adapter", problems)
              and _check_keys(source["access"], {"auth", "credential_ref"}, where + " access", problems)
              and _check_keys(source["rights"], {"status", "note"}, where + " rights", problems)
              and _check_keys(source["rate_policy"], {"status", "note"}, where + " rate_policy", problems))
        if not ok:
            continue
        if source["adapter"]["status"] not in ADAPTER_STATUSES or \
                (source["adapter"]["status"] == "implemented") != bool(source["adapter"]["module"]):
            problems.append(f"{where}: adapter status and module disagree")
        if source["access"]["auth"] not in AUTH_KINDS:
            problems.append(f"{where}: unknown access.auth {source['access']['auth']!r}")
        reference = source["access"]["credential_ref"]
        if reference is not None and not (isinstance(reference, str) and _ENV.match(reference)):
            problems.append(f"{where}: credential_ref must name an environment variable; a value is never stored")
        if source["rights"]["status"] not in RIGHTS_STATUSES:
            problems.append(f"{where}: unknown rights status {source['rights']['status']!r}")
        if not source["rate_policy"]["status"]:
            problems.append(f"{where}: a rate policy status is required, 'unverified' if nobody has read one")
        entry = source["entry_point"]
        if entry and not (isinstance(entry, str) and entry.startswith("https://") and " " not in entry):
            problems.append(f"{where}: entry_point must be an https address or empty")
        for key in _keys({k: v for k, v in source.items() if k != "access"}):
            if _SECRET_KEY.search(key):
                problems.append(f"{where}: key {key!r} looks like a credential; credentials are never stored here")
        good.append(source)
    return good


def _check_profile(profile, where, context, problems):
    if not _check_keys(profile, PROFILE_KEYS, where, problems):
        return
    for path, text in _strings(profile):
        if "://" in text or text.lower().startswith("www."):
            problems.append(f"{where}: {path} holds an address; a profile names sources by ID and never says where to fetch")
    for key in _keys(profile):
        if _SECRET_KEY.search(key):
            problems.append(f"{where}: key {key!r} looks like a credential")
    if not (isinstance(profile["industry_id"], str) and _SLUG.match(profile["industry_id"])):
        problems.append(f"{where}: industry_id must be a lower-case slug")
    if profile["taxonomy_version"] != context["version"]:
        problems.append(f"{where}: taxonomy_version {profile['taxonomy_version']!r} is not {context['version']!r}")
    if not (isinstance(profile["name"], str) and profile["name"].strip()):
        problems.append(f"{where}: a name is required")
    if not isinstance(profile["rank"], int) or isinstance(profile["rank"], bool):
        problems.append(f"{where}: rank must be a whole number")
    if profile["jurisdiction"] != "US":
        problems.append(f"{where}: only jurisdiction 'US' is supported")
    if not isinstance(profile["state_primary"], bool):
        problems.append(f"{where}: state_primary must be true or false")
    if not profile["ecosystems"] or any(e not in context["ecosystems"] for e in profile["ecosystems"]):
        problems.append(f"{where}: ecosystems must name at least one known ecosystem")
    for authority in profile["authorities"]:
        if authority not in context["authorities"]:
            problems.append(f"{where}: unknown authority {authority!r}")
    if set(profile["jurisdiction_layers_not_covered"]) - LAYERS:
        problems.append(f"{where}: unknown jurisdiction layer")
    if profile["review_policy"] != {"human_approval": True, "primary_source": True}:
        problems.append(f"{where}: review_policy must require human approval and a primary source")
    for fact in profile["required_facts"]:
        if not (isinstance(fact, str) and _FACT.match(fact)):
            problems.append(f"{where}: required fact {fact!r} is not a lower-case identifier")
    seen = set()
    for sub in profile["subindustries"]:
        if _check_keys(sub, {"subindustry_id", "name"}, where + " subindustry", problems) and \
                (not _SLUG.match(str(sub["subindustry_id"])) or sub["subindustry_id"] in seen or seen.add(sub["subindustry_id"])):
            problems.append(f"{where}: subindustry {sub['subindustry_id']!r} is not a unique slug")
    seen = set()
    for target in profile["targets"]:
        if not _check_keys(target, TARGET_KEYS, where + " target", problems):
            continue
        label = f"{target['title']} CFR {target['part']}"
        if target["source"] not in context["sources"]:
            problems.append(f"{where}: target {label} names unknown source {target['source']!r}")
        if not isinstance(target["title"], int) or isinstance(target["title"], bool) or not 1 <= target["title"] <= 50:
            problems.append(f"{where}: target {label} has no CFR title between 1 and 50")
        if not (isinstance(target["part"], str) and _PART.match(target["part"])):
            problems.append(f"{where}: target {label} is not a single part; ranges and chapters go under unresolved_targets")
        if target["status"] not in TARGET_STATUSES:
            problems.append(f"{where}: target {label} has unknown status {target['status']!r}")
        verified = target["verified_at"]
        if (target["status"] == "verified") != bool(verified) or (verified and not _DATE.match(str(verified))):
            problems.append(f"{where}: target {label} is verified exactly when it has a verification date")
        key = (target["source"], target["title"], target["part"])
        if key in seen:
            problems.append(f"{where}: target {label} is listed twice")
        seen.add(key)
    for item in profile["unresolved_targets"]:
        if _check_keys(item, {"text", "kind"}, where + " unresolved target", problems) and item["kind"] not in UNRESOLVED_KINDS:
            problems.append(f"{where}: unresolved target kind {item['kind']!r} is unknown")
    seen = set()
    for item in profile["naics_candidates"]:
        if not _check_keys(item, {"code", "vintage", "status", "fit", "origin"}, where + " NAICS candidate", problems):
            continue
        reference = context["naics"].get(str(item["vintage"]))
        if reference is None:
            problems.append(f"{where}: NAICS vintage {item['vintage']!r} is not a loaded reference")
        elif reference.lookup(str(item["code"])) is None:
            problems.append(f"{where}: NAICS code {item['code']!r} is not in the {item['vintage']} reference")
        if item["status"] not in NAICS_STATUSES or item["fit"] not in NAICS_FITS or item["origin"] not in NAICS_ORIGINS:
            problems.append(f"{where}: NAICS candidate {item['code']!r} has an unknown status, fit or origin")
        if item["status"] != "reviewed" and item["fit"] != "unreviewed":
            problems.append(f"{where}: NAICS candidate {item['code']!r} states a fit nobody has reviewed")
        if (item["code"], item["vintage"]) in seen:
            problems.append(f"{where}: NAICS code {item['code']!r} is listed twice")
        seen.add((item["code"], item["vintage"]))


def validate(taxonomy, profiles, alias_document, authority_document, source_document, naics_references) -> tuple:
    """Check documents already read. Returns (problems, sources); ``profiles`` maps file stem to document."""
    problems = []
    sources = _check_sources(source_document, problems)
    authorities = (authority_document or {}).get("authorities") or []
    seen = set()
    for item in authorities:
        if _check_keys(item, {"authority_id", "label", "kind", "registry_id"}, "authority", problems):
            if item["kind"] not in AUTHORITY_KINDS or not _SLUG.match(str(item["authority_id"])) or item["authority_id"] in seen:
                problems.append(f"authority {item['authority_id']!r}: not a unique slug of a known kind")
            seen.add(item["authority_id"])
    if not _check_keys(taxonomy, {"taxonomy_version", "jurisdiction", "issued", "note", "ecosystems", "industries"},
                       "taxonomy.json", problems):
        return problems, sources
    listed = taxonomy["industries"]
    context = {"version": taxonomy["taxonomy_version"], "sources": {s["source_id"] for s in sources},
               "authorities": {a.get("authority_id") for a in authorities if isinstance(a, dict)},
               "ecosystems": {e.get("ecosystem_id") for e in taxonomy["ecosystems"] if isinstance(e, dict)},
               "naics": naics_references}
    if len(set(listed)) != len(listed):
        problems.append("taxonomy.json lists an industry twice")
    for stem in sorted(set(profiles) - set(listed)):
        problems.append(f"industries/{stem}.json is not listed in taxonomy.json")
    for stem in sorted(set(listed) - set(profiles)):
        problems.append(f"taxonomy.json lists {stem!r} but industries/{stem}.json is missing")
    ranks, names = {}, {}
    for stem, profile in sorted(profiles.items()):
        where = f"industry {stem}"
        _check_profile(profile, where, context, problems)
        if isinstance(profile, dict):
            if profile.get("industry_id") != stem:
                problems.append(f"{where}: the file name and industry_id differ")
            if profile.get("rank") in ranks:
                problems.append(f"{where}: rank {profile.get('rank')} is also used by {ranks[profile.get('rank')]}")
            ranks.setdefault(profile.get("rank"), stem)
            name = str(profile.get("name", "")).casefold()
            if name in names:
                problems.append(f"{where}: the name is also used by {names[name]}")
            names.setdefault(name, stem)
    if sorted(r for r in ranks if isinstance(r, int)) != list(range(1, len(profiles) + 1)):
        problems.append("ranks must run from 1 to the number of industries without gaps")
    alias_list = (alias_document or {}).get("aliases") or []
    labels, per_profile = {}, {}
    for alias in alias_list:
        if not _check_keys(alias, {"legacy_label", "legacy_registry_id", "industry_id", "relation", "status"}, "alias", problems):
            continue
        label = alias["legacy_label"].casefold()
        where = f"alias {alias['legacy_label']!r}"
        if label in labels:
            problems.append(f"{where}: the label resolves to both {labels[label]} and {alias['industry_id']}")
        labels[label] = alias["industry_id"]
        if alias["industry_id"] not in profiles:
            problems.append(f"{where}: unknown industry {alias['industry_id']!r}")
        if alias["relation"] not in ALIAS_RELATIONS or alias["status"] not in ALIAS_STATUSES:
            problems.append(f"{where}: unknown relation or status")
        for stem, profile in profiles.items():                     # an old label may not be another category's current name
            if isinstance(profile, dict) and stem != alias["industry_id"] and \
                    label in (stem, str(profile.get("name", "")).casefold()):
                problems.append(f"{where}: collides with the current name or ID of {stem}")
        per_profile.setdefault(alias["industry_id"], set()).add(alias["legacy_label"])
    for stem, profile in profiles.items():
        if isinstance(profile, dict) and set(profile.get("legacy_aliases") or []) != per_profile.get(stem, set()):
            problems.append(f"industry {stem}: legacy_aliases and aliases.json disagree")
    return problems, sources


def load(config_dir=DEFAULT_CONFIG, reference_dir=DEFAULT_REFERENCE) -> Catalog:
    """Read and validate the catalog. Raises :class:`CatalogError` listing every problem."""
    config_dir, problems = Path(config_dir), []
    taxonomy = _read(config_dir / "taxonomy.json", problems)
    alias_document = _read(config_dir / "aliases.json", problems)
    authority_document = _read(config_dir / "authorities.json", problems)
    source_document = _read(config_dir / "sources.json", problems)
    profiles = {}
    for path in sorted((config_dir / "industries").glob("*.json")):
        document = _read(path, problems)
        if document is not None:
            profiles[path.stem] = document
    references = {}
    try:
        reference = naics.Reference.load(reference_dir)
        references[str(reference.vintage)] = reference
    except (OSError, ValueError, KeyError) as exc:
        problems.append(f"the NAICS reference could not be loaded: {exc}")
    if problems:
        raise CatalogError(problems)
    problems, sources = validate(taxonomy, profiles, alias_document, authority_document, source_document, references)
    if problems:
        raise CatalogError(problems)
    ordered = sorted(profiles.values(), key=lambda p: p["rank"])
    return Catalog(taxonomy, ordered, alias_document["aliases"], authority_document["authorities"], sources,
                   source_document.get("registry_version"))
