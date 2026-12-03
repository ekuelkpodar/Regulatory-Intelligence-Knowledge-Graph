"""Command line for the canonical pipeline: ``python -m regkg <command>`` (with src/ on PYTHONPATH).

Local commands work on files only. Commands that touch the network require the
explicit --live flag and report success or failure; nothing is fetched implicitly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import corpus, pilot, reconcile
from .graph import rdf_export
from .ingest import ecfr
from .ingest.http import FetchError, HttpClient
from .review import ReviewWorkflow
from .storage.raw import RawStore
from .store import CanonicalStore

DEFAULT_WORKDIR = Path("var") / "regkg"


def _open(args):
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    return RawStore(workdir / "raw"), CanonicalStore(workdir / "canonical.sqlite")


def _emit(value) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="regkg", description=__doc__.splitlines()[0])
    parser.add_argument("--workdir", default=str(DEFAULT_WORKDIR), help="raw store + canonical store location")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pilot-fixture", help="run the synthetic end-to-end pilot")
    p.add_argument("--no-validate", action="store_true")

    p = sub.add_parser("ingest-xml", help="ingest a local eCFR-style XML file as one snapshot")
    p.add_argument("file", type=Path)
    p.add_argument("--snapshot-date", required=True, help="point-in-time date the file represents (never guessed)")
    p.add_argument("--snapshot-basis", required=True, help="how that date is known, e.g. ecfr_point_in_time_request")
    p.add_argument("--source-url", required=True)
    p.add_argument("--source-id", default="local_file")
    p.add_argument("--title", type=int, help="CFR title, needed only if the file has no TITLE element or metadata")

    p = sub.add_parser("fetch-ecfr", help="fetch one CFR part at one date from the eCFR API and ingest it")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--live", action="store_true", help="required: confirms a network request is intended")

    p = sub.add_parser("build-corpus", help="fetch a part's change log and every snapshot it implies; write a manifest")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--manifest", type=Path, help="where to write the manifest (hashes and dates, no text)")
    p.add_argument("--live", action="store_true", help="required: confirms network requests are intended")
    p.add_argument("--retry-unavailable", action="store_true", help="request dates again that returned 404 before")
    p = sub.add_parser("write-manifest", help="write a part's corpus manifest from the local stores (no network)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--out", required=True, type=Path)
    p = sub.add_parser("verify-corpus", help="check the local stores against a committed corpus manifest")
    p.add_argument("manifest", type=Path)
    p = sub.add_parser("changes", help="list the change events recorded for a part")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p = sub.add_parser("propose-links", help="list staged final rules that might explain each change (proposals only)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--documents", required=True, type=Path, help="documents.jsonl written by the stager")
    p.add_argument("--tolerance-days", type=int, default=reconcile.DEFAULT_TOLERANCE_DAYS)
    p.add_argument("--out", type=Path, help="also write the proposals and their summary to this file")

    p = sub.add_parser("health", help="check source endpoints")
    p.add_argument("--live", action="store_true")

    p = sub.add_parser("as-of", help="what the ingested sources showed for a provision on a date")
    p.add_argument("provision")
    p.add_argument("date")
    p = sub.add_parser("history", help="observed timeline of a provision")
    p.add_argument("provision")
    p = sub.add_parser("diff", help="compare two dates")
    p.add_argument("date_a")
    p.add_argument("date_b")
    p.add_argument("--part")
    sub.add_parser("verify-raw", help="re-hash every raw artifact")
    sub.add_parser("queue", help="export the review queue (unapproved assertions awaiting a decision)")
    sub.add_parser("approved", help="list approved assertions only")
    p = sub.add_parser("export-rdf", help="write approved.ttl / unapproved.ttl and SHACL-validate them")
    p.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    if args.command == "pilot-fixture":
        _emit(pilot.run(Path(args.workdir), validate=not args.no_validate))
        return 0
    if args.command in ("fetch-ecfr", "health", "build-corpus") and not args.live:
        print("refusing to use the network without --live", file=sys.stderr)
        return 2

    raw, store = _open(args)
    try:
        if args.command == "ingest-xml":
            result = ecfr.normalize(args.file.read_bytes(), raw=raw, store=store, snapshot_date=args.snapshot_date,
                                    snapshot_basis=args.snapshot_basis, source_url=args.source_url,
                                    source_id=args.source_id, retrieval_method="local_file", title=args.title)
            _emit(result)
            return 0 if result["status"] == "ingested" else 1
        if args.command == "fetch-ecfr":
            client = HttpClient()
            try:
                got = ecfr.fetch(client, args.title, args.part, args.date)
            except FetchError as exc:
                raw.record_failure(source_id=ecfr.SOURCE_ID, source_url=ecfr.full_url(args.title, args.date, args.part),
                                   error=str(exc), http_status=exc.status)
                _emit({"status": "failed", "error": str(exc), "http_status": exc.status})
                return 1
            data = got.pop("data")
            result = ecfr.normalize(data, raw=raw, store=store, **got)
            _emit(result)
            return 0 if result["status"] == "ingested" else 1
        if args.command == "build-corpus":
            try:
                result = corpus.build(HttpClient(min_interval=1.5), raw, store, args.title, args.part,
                                      retry_unavailable=args.retry_unavailable)
            except (FetchError, ValueError) as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            if args.manifest:
                _write_json(args.manifest, corpus.manifest(raw, store, args.title, args.part))
                result["manifest"] = str(args.manifest)
            _emit(result)
            return 0 if result["complete"] else 1
        if args.command == "write-manifest":
            _write_json(args.out, corpus.manifest(raw, store, args.title, args.part))
            _emit({"manifest": str(args.out)})
            return 0
        if args.command == "verify-corpus":
            report = corpus.verify(json.loads(args.manifest.read_text(encoding="utf-8")), raw, store)
            _emit(report)
            return 0 if report["ok"] else 1
        if args.command == "changes":
            from . import ids
            _emit(reconcile.change_events(store, ids.cfr_part_id(args.title, args.part)))
            return 0
        if args.command == "propose-links":
            from .ingest.federal_register import FederalRegisterStager
            documents = list(FederalRegisterStager.load_documents(args.documents).values())
            proposals = reconcile.propose_links(store, documents, title=args.title, part=args.part,
                                                tolerance_days=args.tolerance_days)
            report = {"corpus_id": proposals[0]["part_id"] if proposals else None, "review_status": "staged",
                      "staged_documents": len(documents), "summary": reconcile.summarize(proposals),
                      "tolerance_days": args.tolerance_days, "method": reconcile.METHOD,
                      "note": ("Unreviewed. Candidates are listed, never selected. Dates are copied from the "
                               "sources; none is a reviewed legal effective date."),
                      "log_against_text": reconcile.compare_log_with_text(
                          store, proposals[0]["part_id"]) if proposals else [],
                      "proposals": proposals}
            if args.out:
                _write_json(args.out, report)
            _emit(report)
            return 0
        if args.command == "health":
            from .ingest.federal_register import FederalRegisterStager
            client = HttpClient(max_attempts=2)
            _emit([ecfr.health_check(client),
                   FederalRegisterStager(Path(args.workdir) / "staged", client=client, raw_store=raw).health_check()])
            return 0
        if args.command == "as-of":
            _emit(store.as_of(args.provision, args.date))
        elif args.command == "history":
            _emit(store.history(args.provision))
        elif args.command == "diff":
            _emit(store.diff(args.date_a, args.date_b, args.part))
        elif args.command == "verify-raw":
            report = raw.verify()
            _emit(report)
            return 0 if report["ok"] else 1
        elif args.command == "queue":
            _emit(ReviewWorkflow(store).queue())
        elif args.command == "approved":
            _emit(ReviewWorkflow(store).approved())
        elif args.command == "export-rdf":
            out = args.out or Path(args.workdir) / "export"
            result = rdf_export.export(store, ReviewWorkflow(store), out)
            result["shacl"] = {n: rdf_export.validate(result[n]["path"]) for n in ("approved", "unapproved")}
            _emit(result)
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
