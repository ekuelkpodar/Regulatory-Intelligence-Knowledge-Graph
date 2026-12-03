"""Entity registry: minted canonical IDs, aliases, merges and the legacy-ID map.

The registry file (CSV, append-only by convention and by API) is the source of
truth for entities that have no authoritative citation. An ID is minted once;
later renames add an alias, merges add a redirect. Nothing is ever deleted.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .ids import IdentifierError, slugify

FIELDS = ["record", "canonical_id", "entity_type", "jurisdiction", "value", "note"]
# record kinds: entity (value = preferred label at mint time), alias (value = alias label),
# legacy (value = legacy v0.1 ID), redirect (value = surviving canonical ID)


class RegistryError(ValueError):
    pass


class EntityRegistry:
    def __init__(self, rows=None):
        self.rows: list[dict] = []
        self._entities: dict[str, dict] = {}
        self._alias: dict[tuple, str] = {}
        self._legacy: dict[str, str] = {}
        self._redirect: dict[str, str] = {}
        for row in rows or []:
            self._apply(dict(row))

    # -- persistence -------------------------------------------------------
    @classmethod
    def load(cls, path: Path) -> "EntityRegistry":
        if not Path(path).exists():
            return cls()
        with Path(path).open(encoding="utf-8", newline="") as handle:
            return cls(csv.DictReader(handle))

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _key(entity_type: str, jurisdiction: str, label: str) -> tuple:
        return (entity_type, jurisdiction, " ".join(label.lower().split()))

    def _apply(self, row: dict) -> None:
        kind, cid = row["record"], row["canonical_id"]
        if kind == "entity":
            if cid in self._entities:
                raise RegistryError(f"duplicate entity {cid}")
            self._entities[cid] = row
            self._bind_alias(row["entity_type"], row["jurisdiction"], row["value"], cid)
        elif kind == "alias":
            self._require(cid)
            self._bind_alias(row["entity_type"], row["jurisdiction"], row["value"], cid)
        elif kind == "legacy":
            self._require(cid)
            if self._legacy.get(row["value"], cid) != cid:
                raise RegistryError(f"legacy ID {row['value']} already mapped to {self._legacy[row['value']]}")
            self._legacy[row["value"]] = cid
        elif kind == "redirect":
            self._require(cid)
            self._require(row["value"])
            if self.canonical(row["value"]) == cid:
                raise RegistryError("redirect would create a cycle")
            self._redirect[cid] = row["value"]
        else:
            raise RegistryError(f"unknown record kind {kind!r}")
        self.rows.append({f: row.get(f, "") for f in FIELDS})

    def _require(self, cid: str) -> None:
        if cid not in self._entities:
            raise RegistryError(f"unknown canonical ID {cid}")

    def _bind_alias(self, entity_type, jurisdiction, label, cid) -> None:
        key = self._key(entity_type, jurisdiction, label)
        if self._alias.get(key, cid) != cid:
            raise RegistryError(f"alias {label!r} already bound to {self._alias[key]} in {jurisdiction}")
        self._alias[key] = cid

    # -- public API --------------------------------------------------------
    def canonical(self, cid: str) -> str:
        """Follow merge redirects to the surviving ID."""
        seen = set()
        while cid in self._redirect:
            if cid in seen:
                raise RegistryError("redirect cycle")
            seen.add(cid)
            cid = self._redirect[cid]
        return cid

    def resolve(self, entity_type: str, jurisdiction: str, label: str):
        cid = self._alias.get(self._key(entity_type, jurisdiction, label))
        return self.canonical(cid) if cid else None

    def resolve_legacy(self, legacy_id: str):
        cid = self._legacy.get(legacy_id)
        return self.canonical(cid) if cid else None

    def mint(self, entity_type: str, jurisdiction: str, label: str, note: str = "") -> str:
        """Return the existing ID for this label, or mint a new one. Idempotent."""
        existing = self.resolve(entity_type, jurisdiction, label)
        if existing:
            return existing
        base = f"regkg:{slugify(entity_type)}/{jurisdiction}/{slugify(label)}"
        cid, n = base, 2
        while cid in self._entities:  # slug collision between distinct labels
            cid, n = f"{base}~{n}", n + 1
        self._apply({"record": "entity", "canonical_id": cid, "entity_type": entity_type,
                     "jurisdiction": jurisdiction, "value": label, "note": note})
        return cid

    def add_alias(self, cid: str, label: str, note: str = "") -> None:
        self._require(cid)
        ent = self._entities[cid]
        if self.resolve(ent["entity_type"], ent["jurisdiction"], label) == self.canonical(cid):
            return
        self._apply({"record": "alias", "canonical_id": cid, "entity_type": ent["entity_type"],
                     "jurisdiction": ent["jurisdiction"], "value": label, "note": note})

    def add_legacy(self, cid: str, legacy_id: str, note: str = "") -> None:
        if self._legacy.get(legacy_id) == cid:
            return
        ent = self._entities.get(cid) or {}
        self._apply({"record": "legacy", "canonical_id": cid, "entity_type": ent.get("entity_type", ""),
                     "jurisdiction": ent.get("jurisdiction", ""), "value": legacy_id, "note": note})

    def merge(self, loser: str, survivor: str, note: str = "") -> None:
        """Record that ``loser`` is the same entity as ``survivor``. Both IDs keep resolving."""
        if loser == survivor:
            raise RegistryError("cannot merge an entity into itself")
        ent = self._entities.get(loser) or {}
        self._apply({"record": "redirect", "canonical_id": loser, "entity_type": ent.get("entity_type", ""),
                     "jurisdiction": ent.get("jurisdiction", ""), "value": survivor, "note": note})

    def labels(self, cid: str) -> list[str]:
        return [r["value"] for r in self.rows if r["canonical_id"] == cid and r["record"] in ("entity", "alias")]


__all__ = ["EntityRegistry", "RegistryError", "IdentifierError"]
