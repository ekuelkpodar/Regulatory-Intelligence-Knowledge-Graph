"""Immutable, content-addressed raw artifact store with an append-only manifest.

Layout under ``root``::

    objects/sha256/ab/abcdef...      raw bytes exactly as retrieved (read-only)
    manifest.jsonl                   one line per retrieval event (append-only)
    quarantine/<sha256>              bytes that failed validation, plus .json reason

Bytes are written before any normalization happens. Storing the same bytes twice
is a no-op for the object and a new line in the manifest: a retrieval is an
event, the artifact is a fact.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ..ids import sha256_hex

MANIFEST_FIELDS = (
    "artifact_sha256", "byte_length", "source_id", "source_url", "retrieved_at", "http_status",
    "content_type", "source_version", "source_version_basis", "retrieval_method", "pagination",
    "error", "notes",
)


class ArtifactCorrupt(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write(path: Path, data: bytes) -> None:
    """Write via a temp file in the same directory, fsync, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class RawStore:
    def __init__(self, root):
        self.root = Path(root)
        self.manifest_path = self.root / "manifest.jsonl"

    def object_path(self, sha256: str) -> Path:
        return self.root / "objects" / "sha256" / sha256[:2] / sha256

    def has(self, sha256: str) -> bool:
        return self.object_path(sha256).exists()

    def put(self, data: bytes, *, source_id: str, source_url: str, retrieved_at: str = None,
            http_status=None, content_type=None, source_version=None, source_version_basis=None,
            retrieval_method: str = "local_fixture", pagination=None, notes=None) -> dict:
        """Store bytes and append a manifest record. Returns the record.

        ``source_version`` is whatever the source itself says about the version
        (for eCFR, the point-in-time date requested); it is never invented: pass
        None when unknown and it is recorded as null.
        """
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("raw artifacts are bytes; do not decode before storing")
        data = bytes(data)
        digest = sha256_hex(data)
        path = self.object_path(digest)
        if path.exists():
            if sha256_hex(path.read_bytes()) != digest:
                raise ArtifactCorrupt(f"stored object {digest} no longer matches its hash")
        else:
            atomic_write(path, data)
            os.chmod(path, 0o444)
        record = {
            "artifact_sha256": digest, "byte_length": len(data), "source_id": source_id,
            "source_url": source_url, "retrieved_at": retrieved_at or utc_now(),
            "http_status": http_status, "content_type": content_type,
            "source_version": source_version, "source_version_basis": source_version_basis,
            "retrieval_method": retrieval_method, "pagination": pagination, "error": None, "notes": notes,
        }
        self._append(record)
        return record

    def record_failure(self, *, source_id: str, source_url: str, error: str, retrieved_at: str = None,
                       http_status=None, retrieval_method: str = "http_get") -> dict:
        """Failed retrievals are part of the provenance trail too."""
        record = dict.fromkeys(MANIFEST_FIELDS)
        record.update(source_id=source_id, source_url=source_url, error=error, http_status=http_status,
                      retrieved_at=retrieved_at or utc_now(), retrieval_method=retrieval_method)
        self._append(record)
        return record

    def _append(self, record: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        line = json.dumps({k: record.get(k) for k in MANIFEST_FIELDS}, sort_keys=True) + "\n"
        with self.manifest_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())

    def get(self, sha256: str) -> bytes:
        """Read an artifact, re-verifying its hash on every read."""
        path = self.object_path(sha256)
        if not path.exists():
            raise KeyError(sha256)
        data = path.read_bytes()
        if sha256_hex(data) != sha256:
            raise ArtifactCorrupt(f"artifact {sha256} failed hash verification")
        return data

    def manifest(self) -> list[dict]:
        if not self.manifest_path.exists():
            return []
        with self.manifest_path.open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def adopt(self, other: "RawStore") -> dict:
        """Copy another raw store's artifacts and retrieval records into this one. Nothing is rewritten.

        Every artifact is re-hashed as it is read. A manifest line this store
        already holds, word for word, is not added again, so adopting twice
        changes nothing. Records keep their own retrieval times and order.
        """
        have = {json.dumps(r, sort_keys=True) for r in self.manifest()}
        copied = records = 0
        for record in other.manifest():
            digest = record.get("artifact_sha256")
            if digest and not self.has(digest):
                path = self.object_path(digest)
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(path, other.get(digest))          # get() verifies the hash
                copied += 1
            line = json.dumps({k: record.get(k) for k in MANIFEST_FIELDS}, sort_keys=True)
            if line not in have:
                self._append(record)
                have.add(line)
                records += 1
        return {"artifacts_copied": copied, "records_added": records, "records_in_source": len(other.manifest())}

    def retrievals(self, sha256: str) -> list[dict]:
        return [r for r in self.manifest() if r.get("artifact_sha256") == sha256]

    def verify(self) -> dict:
        """Re-hash every object and cross-check the manifest."""
        corrupt, missing, checked = [], [], 0
        objects = self.root / "objects" / "sha256"
        on_disk = set()
        if objects.exists():
            for path in sorted(objects.glob("*/*")):
                checked += 1
                on_disk.add(path.name)
                if sha256_hex(path.read_bytes()) != path.name:
                    corrupt.append(path.name)
        for record in self.manifest():
            digest = record.get("artifact_sha256")
            if digest and digest not in on_disk and digest not in missing:
                missing.append(digest)
        return {"objects_checked": checked, "corrupt": corrupt, "missing": missing,
                "ok": not corrupt and not missing}

    def quarantine(self, data: bytes, *, reason: str, source_id: str, source_url: str,
                   retrieved_at: str = None) -> dict:
        """Keep unexpected input for inspection without letting it into the pipeline."""
        digest = sha256_hex(bytes(data))
        qdir = self.root / "quarantine"
        if not (qdir / digest).exists():
            atomic_write(qdir / digest, bytes(data))
        info = {"artifact_sha256": digest, "reason": reason, "source_id": source_id,
                "source_url": source_url, "retrieved_at": retrieved_at or utc_now()}
        atomic_write(qdir / f"{digest}.json", (json.dumps(info, sort_keys=True, indent=1) + "\n").encode())
        return info
