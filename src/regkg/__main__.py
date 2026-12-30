"""Command line for the canonical pipeline: ``python -m regkg <command>`` (with src/ on PYTHONPATH).

Local commands work on files only. Commands that touch the network require the
explicit --live flag and report success or failure; nothing is fetched implicitly.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from . import citations, corpus, ids, impact, ledger, linkpacket, links, naics, onboard, pilot, reconcile, retrieval, search
from .extract import modal
from .graph import property_graph
from .graph import rdf_export
from .ingest import ecfr, fr_text
from .ingest.http import FetchError, HttpClient
from .review import ReviewError, ReviewWorkflow, packet, worksheet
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
    p = sub.add_parser("add-part", help="run every stage for one CFR part and write its committed records (unreviewed)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--out", type=Path, default=Path("data/corpus"))
    p.add_argument("--live", action="store_true", help="required: confirms network requests are intended")
    p.add_argument("--max-requests", type=int, help="stop after this many requests to each source (retries count); re-run to resume")
    p = sub.add_parser("rederive-part", help="write a held part's committed records again from the local stores (no network)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--out", type=Path, default=Path("data/corpus"))
    p.add_argument("--staged-until", required=True, help="end date of the Federal Register run already staged for the part")
    p = sub.add_parser("corpus-status", help="summarise the committed records of every part (files only)")
    p.add_argument("--dir", type=Path, default=Path("data/corpus"))
    def catalog_options(p, corpus=True):
        p.add_argument("--config", type=Path, default=Path("config"), help="the industry catalog")
        p.add_argument("--reference", type=Path, default=Path("data/reference"), help="NAICS reference files")
        if corpus:
            p.add_argument("--corpus", type=Path, default=Path("data/corpus"), help="committed corpus records")
            p.add_argument("--industry", action="append", help="an industry ID, name or seed label; repeat for several")
            p.add_argument("--all", action="store_true", help="every industry in the catalog")
            p.add_argument("--out", type=Path, help="also write the report to this file")
    p = sub.add_parser("list-industries", help="validate the industry catalog and list its categories (files only)")
    catalog_options(p, corpus=False)
    p = sub.add_parser("industry-plan", help="deduplicated ingestion plan for industries; a dry run that fetches and writes nothing")
    catalog_options(p)
    p.add_argument("--dry-run", action="store_true", help="required: executing a plan is not built")
    p = sub.add_parser("industry-coverage", help="selected, held and missing targets per industry (files only)")
    catalog_options(p)
    p = sub.add_parser("agent-profiles",
                       help="derive the agent governance profiles from the catalog (files only)")
    catalog_options(p, corpus=False)
    p.add_argument("--write", type=Path, metavar="DIR", nargs="?", const=Path("data/agents"),
                   help="write one file per industry (default data/agents); without it, nothing is written")
    p = sub.add_parser("check-targets", help="does each part the industry catalog names exist in the eCFR? one request per title")
    catalog_options(p, corpus=False)
    p.add_argument("--out", type=Path, default=Path("data/corpus/catalog-target-check.json"))
    p.add_argument("--live", action="store_true", help="required: confirms network requests are intended")
    p.add_argument("--max-requests", type=int, default=60)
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

    p = sub.add_parser("follow-ups", help="for each staged final rule, later staged documents on the same docket or RIN")
    p.add_argument("--documents", required=True, type=Path, nargs="+", help="documents.jsonl files written by the stager")
    p.add_argument("--title", type=int)
    p.add_argument("--part")
    p.add_argument("--out", type=Path)
    p = sub.add_parser("extract-candidates", help="propose candidate obligations and exceptions by pattern (unreviewed)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--as-of", help="snapshot date to read; default: the latest ingested snapshot of the part")
    p.add_argument("--out", type=Path, help="write a summary (IDs, offsets and counts; no text) to this file")
    p = sub.add_parser("review-packet", help="write the review queue as a readable document (contains provision text)")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--part", help="limit to one part ID, e.g. /us/cfr/t21/pt803")
    p = sub.add_parser("fetch-fr-text", help="fetch the GovInfo text of staged Federal Register documents (unreviewed)")
    p.add_argument("--documents", required=True, type=Path, help="documents.jsonl written by the stager")
    p.add_argument("--include-proposed", action="store_true", help="also fetch proposed rules; default: final rules only")
    p.add_argument("--out", type=Path, help="write the records (hashes, offsets, counts; no text) to this file")
    p.add_argument("--live", action="store_true", help="required: confirms network requests are intended")
    p.add_argument("--held-only", action="store_true",
                   help="locate again in the texts already held; no network, so --live is not needed")
    p = sub.add_parser("link-packet", help="write the link proposals of a part with each rule's own words (contains text)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--documents", required=True, type=Path, help="documents.jsonl written by the stager")
    p.add_argument("--fr-text", required=True, type=Path, help="records written by fetch-fr-text")
    p.add_argument("--out", required=True, type=Path, help="must be inside the working directory")
    for name, text in (("propose-link", "check a claim that a final rule amends a provision; record it only with --commit"),
                       ("propose-date", "check a claim that a final rule states a date; record it only with --commit")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--document", required=True, help="Federal Register document number")
        p.add_argument("--fr-text", required=True, type=Path, help="records written by fetch-fr-text")
        p.add_argument("--start", required=True, type=int, help="first character of the quoted passage in the document text")
        p.add_argument("--end", required=True, type=int, help="one past its last character")
        p.add_argument("--actor", required=True, help="the person making the claim; they cannot review or approve it")
        p.add_argument("--documents", type=Path, help="documents.jsonl written by the stager, to warn about later documents")
        p.add_argument("--commit", action="store_true", help="record the candidate; without it nothing is written")
        if name == "propose-link":
            p.add_argument("--provision", required=True, help="the provision amended, e.g. /us/cfr/t21/s820.3")
            p.add_argument("--change-event", action="append", default=[],
                           help="a change event this explains: its key (chg_...) or its number in this store")
            p.add_argument("--resulting-version", help="the provision version the person says resulted")
            p.add_argument("--role", default="amendatory_instruction", choices=["amendatory_instruction", "other"])
        else:
            p.add_argument("--kind", required=True, choices=["effective", "compliance"])
            p.add_argument("--date", required=True, help="the date as the person read it, YYYY-MM-DD")
            p.add_argument("--provision", action="append", default=[], help="a provision the date covers (repeatable)")
            p.add_argument("--whole-document", action="store_true", help="the date covers everything the document amends")
            p.add_argument("--role", default="dates_statement", choices=["dates_statement", "other"])
    p = sub.add_parser("link-status", help="where the links of a part stand: recorded claims by review status (no text)")
    p.add_argument("--title", required=True, type=int)
    p.add_argument("--part", required=True)
    p.add_argument("--out", type=Path)
    p = sub.add_parser("review-worksheet", help="write the review queue as a CSV to fill in (contains provision text)")
    p.add_argument("--out", required=True, type=Path, help="must be inside the working directory")
    p.add_argument("--part", help="limit to one part ID, e.g. /us/cfr/t21/pt803")
    p.add_argument("--status", choices=["candidate", "reviewed"], action="append",
                   help="which assertions to list; default: both")
    p = sub.add_parser("apply-decisions", help="check a filled-in review worksheet; record it only with --commit")
    p.add_argument("worksheet", type=Path)
    p.add_argument("--actor", required=True, help="the person who filled in the worksheet")
    p.add_argument("--role", required=True, choices=["reviewer", "approver"])
    p.add_argument("--commit", action="store_true", help="record the decisions; without it nothing is written")
    p = sub.add_parser("export-ledger", help="back up assertions, their evidence and review history (contains text)")
    p.add_argument("--out", required=True, type=Path, help="must be inside the working directory")
    p = sub.add_parser("verify-ledger", help="check a ledger file's digest and assertion IDs; needs no store")
    p.add_argument("ledger", type=Path)
    p = sub.add_parser("restore-ledger", help="check a ledger against this store; add its records only with --commit")
    p.add_argument("ledger", type=Path)
    p.add_argument("--commit", action="store_true", help="add the records; without it nothing is written")
    p = sub.add_parser("decide", help="record a review decision on an assertion")
    p.add_argument("assertion")
    p.add_argument("--to", required=True, choices=["reviewed", "approved", "rejected", "disputed", "candidate"])
    p.add_argument("--actor", required=True)
    p.add_argument("--role", required=True, choices=["reviewer", "approver"])
    p.add_argument("--reason")
    p = sub.add_parser("adopt-raw", help="copy another working directory's raw artifacts and staged documents into this one (no network)")
    p.add_argument("source", type=Path, help="the other working directory")
    sub.add_parser("rebuild-store", help="re-create provisions, versions and change events from the raw store (no network)")
    p = sub.add_parser("structure-changes", help="versions a later parser structured differently, and the assertions to re-review")
    p.add_argument("--out", type=Path, help="write the report (IDs and counts; no text) to this file")
    sub.add_parser("build-search", help="rebuild the lexical search index from the canonical store")
    p = sub.add_parser("search", help="search provision text (matches, not applicability)")
    p.add_argument("query")
    p.add_argument("--part")
    p.add_argument("--all-versions", action="store_true", help="include versions the latest snapshot no longer shows")
    p.add_argument("--limit", type=int, default=10)
    p = sub.add_parser("retrieve", help="evidence paragraphs with citations for a question, or an abstention")
    p.add_argument("question")
    p.add_argument("--part")
    p.add_argument("-k", type=int, default=5)
    p = sub.add_parser("benchmark", help="measure retrieval: heading-to-text for a part, or a file of cases")
    p.add_argument("--part", help="part ID for the heading-to-text baseline, e.g. /us/cfr/t21/pt803")
    p.add_argument("--cases", type=Path, help='JSON list of {"query": ..., "expected": [provision ids]}')
    p.add_argument("--out", type=Path, help="write the result (ranks and metrics; no query text) to this file")
    p = sub.add_parser("cross-references", help="list the provisions a provision's latest text refers to")
    p.add_argument("provision")
    p = sub.add_parser("impact", help="draft impact report: what changed between two dates and which assertions rest on it")
    p.add_argument("--part", required=True, help="part ID, e.g. /us/cfr/t21/pt820")
    p.add_argument("--from", dest="date_a", required=True)
    p.add_argument("--to", dest="date_b", required=True)
    p.add_argument("--out", type=Path)
    p = sub.add_parser("digest", help="write a change digest for a part (markdown)")
    p.add_argument("--part", required=True)
    p.add_argument("--out", required=True, type=Path)
    p = sub.add_parser("export-graph", help="write the property-graph CSV projection (approved and unapproved apart)")
    p.add_argument("--out", type=Path)
    p = sub.add_parser("serve", help="run the read-only API (GET only). Without tokens: loopback only, approved only")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--token-file", type=Path,
                   help='JSON file {"reader": "...", "reviewer": "..."}, owner-readable only. '
                        "Otherwise REGKG_API_READER_TOKEN / REGKG_API_REVIEWER_TOKEN are used if set")
    p = sub.add_parser("build-explorer", help="write the offline explorer page for the canonical store (contains provision text)")
    p.add_argument("--out", type=Path)
    p.add_argument("--config", type=Path, default=Path("config"), help="industry catalog; left out of the page if absent")
    p.add_argument("--reference", type=Path, default=Path("data/reference"))
    p.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    p = sub.add_parser("build-site", help="write the explorer as a home page and one page per part (contains provision text)")
    p.add_argument("--out", type=Path, required=True, help="an empty or absent directory, under var/")
    p.add_argument("--indexable", action="store_true", help="let search engines index the pages (the owner's decision); "
                                                            "without it every page asks not to be indexed")
    p.add_argument("--base-url", help="the site's own address, to write a sitemap; needs --indexable")
    p.add_argument("--config", type=Path, default=Path("config"), help="industry catalog; left out of the site if absent")
    p.add_argument("--reference", type=Path, default=Path("data/reference"))
    p.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    sub.add_parser("check-references", help="count internal paragraph references and list those that do not resolve")

    p = sub.add_parser("fetch-naics", help="fetch the Census NAICS code list and write the reference CSV and manifest")
    p.add_argument("--vintage", default="2022", choices=sorted(naics.URLS))
    p.add_argument("--out", type=Path, default=Path("data/reference"))
    p.add_argument("--live", action="store_true", help="required: confirms network requests are intended")
    p = sub.add_parser("check-naics", help="check the seed's naics_hint values against the reference (existence only)")
    p.add_argument("--vintage", default="2022")
    p.add_argument("--reference", type=Path, default=Path("data/reference"))
    p.add_argument("--seed", type=Path, default=Path("data/seed.psv"))
    p.add_argument("--out", type=Path)
    p = sub.add_parser("verify-naics", help="check the reference CSV against its manifest and, if held, the raw workbook")
    p.add_argument("--vintage", default="2022")
    p.add_argument("--reference", type=Path, default=Path("data/reference"))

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
    if args.command in ("fetch-ecfr", "health", "build-corpus", "fetch-naics", "add-part", "fetch-fr-text", "check-targets") and not args.live \
            and not (args.command == "fetch-fr-text" and args.held_only):
        print("refusing to use the network without --live", file=sys.stderr)
        return 2

    if args.command == "corpus-status":
        _emit(onboard.status(args.dir))
        return 0

    if args.command in ("list-industries", "industry-plan", "industry-coverage", "agent-profiles"):
        from . import industries
        from .industries import coverage as industry_coverage, plan as industry_plan
        try:
            catalog = industries.load(args.config, args.reference)
        except industries.CatalogError as exc:
            _emit({"status": "refused", "problems": exc.problems})
            return 1
        if args.command == "list-industries":
            _emit({"taxonomy_version": catalog.version, "source_registry_version": catalog.registry_version,
                   "counts": {"industries": len(catalog.profiles), "legacy_aliases": len(catalog.aliases),
                              "authorities": len(catalog.authorities), "sources": len(catalog.sources),
                              "sources_with_an_adapter": sum(s["adapter"]["status"] == "implemented"
                                                             for s in catalog.sources.values())},
                   "industries": [{"rank": p["rank"], "industry_id": p["industry_id"], "name": p["name"],
                                   "canonical_id": catalog.canonical_id(p["industry_id"]),
                                   "legacy_aliases": p["legacy_aliases"], "part_level_targets": len(p["targets"]),
                                   "unresolved_targets": len(p["unresolved_targets"]), "state_primary": p["state_primary"]}
                                  for p in catalog.profiles.values()],
                   "note": catalog.taxonomy["note"]})
            return 0
        if args.command == "agent-profiles":
            from .agents import GENERATOR_VERSION, build_all
            documents = build_all(catalog)
            written = []
            if args.write is not None:
                from .agents import write as write_profiles
                written = [str(path) for path in write_profiles(catalog, args.write)]
            _emit({"generator_version": GENERATOR_VERSION, "taxonomy_version": catalog.version,
                   "counts": {"profiles": len(documents),
                              "capabilities": sum(len(d["capabilities"]) for d in documents.values()),
                              "prohibited": sum(1 for d in documents.values() for c in d["capabilities"]
                                                if c["disposition"] == "prohibited"),
                              "written": len(written)},
                   "industries": [{"industry_id": i, "state_primary": d["regulatory_basis"]["state_primary"],
                                   "flags": sorted(k for k, v in d["risk_flags"].items() if v),
                                   "prohibited": [c["capability"] for c in d["capabilities"]
                                                  if c["disposition"] == "prohibited"],
                                   "verified_by_person": d["provenance"]["verified_by_person"]}
                                  for i, d in documents.items()],
                   "written": written,
                   "note": "A design scope for agents, not applicability and not a compliance determination."})
            return 0
        if bool(args.industry) == bool(args.all):
            _emit({"status": "refused", "error": "name one or more industries with --industry, or pass --all"})
            return 1
        if args.command == "industry-plan" and not args.dry_run:
            _emit({"status": "refused", "error": "only a dry run exists: pass --dry-run. Executing a plan is not built, "
                                                 "and this command never fetches."})
            return 1
        try:
            report = (industry_plan.build(catalog, args.industry, args.corpus) if args.command == "industry-plan"
                      else industry_coverage.report(catalog, args.industry, args.corpus))
        except KeyError as exc:
            _emit({"status": "refused", "error": f"unknown industry {exc.args[0]!r}; see list-industries"})
            return 1
        if args.out:
            _write_json(args.out, report)
        _emit(report)
        return 0

    raw, store = _open(args)
    try:
        if args.command == "check-targets":
            from . import industries
            from .industries import targets as industry_targets
            try:
                catalog = industries.load(args.config, args.reference)
                report = industry_targets.check(catalog, HttpClient(min_interval=1.5, max_requests=args.max_requests), raw)
            except industries.CatalogError as exc:
                _emit({"status": "refused", "problems": exc.problems})
                return 1
            except FetchError as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            _write_json(args.out, report)
            _emit({k: v for k, v in report.items() if k != "targets"})
            return 0 if report["complete"] else 1
        if args.command == "rederive-part":
            report = onboard.rederive(args.workdir, raw, store, args.title, args.part, out_dir=args.out,
                                      stage_until=args.staged_until)
            _emit(report)
            return 0 if report["complete"] else 1
        if args.command == "add-part":
            report = onboard.add_part(args.workdir, raw, store, args.title, args.part, out_dir=args.out,
                                      ecfr_client=HttpClient(min_interval=1.5, max_requests=args.max_requests),
                                      fr_client=HttpClient(max_requests=args.max_requests))
            _emit(report)
            return 0 if report["complete"] else 1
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
            _emit(reconcile.change_events(store, ids.cfr_part_id(args.title, args.part)))
            return 0
        if args.command == "follow-ups":
            from .ingest.federal_register import FederalRegisterStager
            if (args.title is None) != (args.part is None):
                print("--title and --part go together", file=sys.stderr)
                return 2
            documents = {}
            for path in args.documents:
                documents.update(FederalRegisterStager.load_documents(path))
            rules = reconcile.follow_ups(list(documents.values()), title=args.title, part=args.part)
            report = {"review_status": "staged", "staged_documents": len(documents), "final_rules": len(rules),
                      "rules_with_later_documents": sum(bool(r["later_documents"]) for r in rules),
                      "note": ("Unreviewed. Later documents are listed because they share a docket, a RIN or a correction "
                               "reference with the rule; none is linked. Only staged documents can be found, so an empty "
                               "list is not evidence that a rule stands unmodified."),
                      "rules": rules}
            if args.out:
                _write_json(args.out, report)
            _emit(report)
            return 0
        if args.command == "propose-links":
            from .ingest.federal_register import FederalRegisterStager
            documents = list(FederalRegisterStager.load_documents(args.documents).values())
            report = onboard.links_report(store, documents, title=args.title, part=args.part,
                                          tolerance_days=args.tolerance_days)
            if args.out:
                _write_json(args.out, report)
            _emit(report)
            return 0
        if args.command == "extract-candidates":
            part_id = ids.cfr_part_id(args.title, args.part)
            day = args.as_of or ecfr.checkpoint(store, part_id)["latest"]
            if not day:
                _emit({"status": "failed", "error": f"no snapshot of {part_id} has been ingested"})
                return 1
            report = modal.propose_for_part(store, ReviewWorkflow(store, raw), part_id, as_of=day)
            if args.out:
                _write_json(args.out, report)
            _emit({k: report[k] for k in ("part_id", "as_of", "method", "sections", "paragraphs", "counts",
                                          "skipped", "note")})
            return 0
        if args.command == "review-packet":
            workflow = ReviewWorkflow(store, raw)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(packet.render(store, workflow, part_id=args.part, workdir=args.workdir), encoding="utf-8")
            _emit({"packet": str(args.out), "note": "Contains provision text. Keep it out of Git."})
            return 0
        if args.command == "fetch-fr-text":
            from .ingest.federal_register import FederalRegisterStager
            documents = list(FederalRegisterStager.load_documents(args.documents).values())
            classes = ("final_rule", "proposed_rule") if args.include_proposed else ("final_rule",)
            result = fr_text.fetch_all(None if args.held_only else HttpClient(min_interval=1.5), raw, documents,
                                       classes=classes, held_only=args.held_only)
            if args.out:
                # whether a file was fetched in this run or an earlier one is not a fact about the document
                stable = {**{k: v for k, v in result.items() if k != "counts"},
                          "held": result["counts"]["fetched"] + result["counts"]["already_held"],
                          "documents": [{**r, "status": "held" if r["status"] in ("fetched", "already_held") else r["status"]}
                                        for r in result["documents"]]}
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(stable, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            _emit({k: v for k, v in result.items() if k != "documents"})
            return 0 if result["complete"] else 1
        if args.command == "link-packet":
            from .ingest.federal_register import FederalRegisterStager
            out, root = args.out.resolve(), Path(args.workdir).resolve()
            if root not in out.parents:
                _emit({"status": "refused", "error": "the packet contains Federal Register and CFR text; write it "
                                                     f"inside the working directory ({root})"})
                return 1
            documents = list(FederalRegisterStager.load_documents(args.documents).values())
            records = json.loads(args.fr_text.read_text(encoding="utf-8"))["documents"]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(linkpacket.render(store, raw, documents, records, title=args.title, part=args.part),
                           encoding="utf-8")
            _emit({"packet": str(args.out), "note": "Contains text. Keep it out of Git. It selects no rule and "
                                                    "records nothing."})
            return 0
        if args.command in ("propose-link", "propose-date"):
            from .ingest.federal_register import FederalRegisterStager
            try:
                records = json.loads(args.fr_text.read_text(encoding="utf-8")).get("documents", [])
                documents = (list(FederalRegisterStager.load_documents(args.documents).values())
                             if args.documents else None)
                common = dict(text_records=records, document_number=args.document, span=(args.start, args.end),
                              created_by=args.actor, role=args.role, documents=documents, commit=args.commit)
                if args.command == "propose-link":
                    report = links.propose_amends(ReviewWorkflow(store, raw), raw, provision_id=args.provision,
                                                  change_events=args.change_event,
                                                  resulting_version_id=args.resulting_version, **common)
                else:
                    report = links.propose_date(ReviewWorkflow(store, raw), raw, kind=args.kind, date=args.date,
                                                provision_ids=args.provision, whole_document=args.whole_document,
                                                **common)
            except (OSError, ValueError) as exc:                  # LinkError and a malformed file are both ValueError
                _emit({"status": "refused", "error": str(exc)})
                return 1
            if not report["committed"]:
                report["note"] = "Nothing recorded: this was a check. Read the quote, then run again with --commit. " + report["note"]
            _emit(report)
            return 0
        if args.command == "link-status":
            report = links.status(store, ReviewWorkflow(store, raw), ids.cfr_part_id(args.title, args.part))
            if args.out:
                _write_json(args.out, report)
            _emit(report)
            return 0
        if args.command == "review-worksheet":
            out, root = args.out.resolve(), Path(args.workdir).resolve()
            if root not in out.parents:
                _emit({"status": "refused", "error": "the worksheet contains provision text; write it inside the "
                                                     f"working directory ({root})"})
                return 1
            items = worksheet.rows(store, ReviewWorkflow(store, raw), part_id=args.part,
                                   statuses=tuple(args.status or ("candidate", "reviewed")))
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(worksheet.to_csv(items), encoding="utf-8")
            _emit({"worksheet": str(args.out), "rows": len(items),
                   "note": "Contains provision text. Keep it out of Git. Fill in 'decision' (accept, reject, dispute) "
                           "and 'reason'; an empty decision means not looked at."})
            return 0
        if args.command == "apply-decisions":
            try:
                sheet = worksheet.read(args.worksheet)
            except (OSError, ReviewError) as exc:
                _emit({"status": "refused", "error": str(exc)})
                return 1
            report = worksheet.apply(ReviewWorkflow(store, raw), sheet, actor=args.actor, role=args.role, commit=args.commit)
            report.pop("decisions")
            report["note"] = ("recorded" if report["committed"] else
                              "nothing recorded: fix the problems listed" if report["problems"] else
                              "nothing recorded: no row has a decision" if not report["counts"]["to_record"] else
                              "nothing recorded: this was a check; run again with --commit")
            _emit(report)
            return 0 if not report["problems"] else 1
        if args.command == "export-ledger":
            out, root = args.out.resolve(), Path(args.workdir).resolve()
            if root not in out.parents:
                _emit({"status": "refused", "error": "the ledger contains provision and Federal Register text; write "
                                                     f"it inside the working directory ({root})"})
                return 1
            text = ledger.export(store)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            summary = ledger.read(text)
            _emit({"ledger": str(args.out), **summary["counts"], "sha256_of_the_records": summary["sha256"],
                   "note": "Contains text. Keep it out of Git, and keep a copy somewhere other than this working "
                           "directory: it is the only backup of what people recorded. The digest shows the file is "
                           "complete; it is not a signature."})
            return 0
        if args.command in ("verify-ledger", "restore-ledger"):
            try:
                text = args.ledger.read_text(encoding="utf-8")
                if args.command == "verify-ledger":
                    summary = ledger.read(text)
                    _emit({"status": "ok", **summary["counts"], "sha256_of_the_records": summary["sha256"],
                           "note": "The file is complete and every assertion ID matches its claim. Quotes are checked "
                                   "against text only by restore-ledger."})
                    return 0
                report = ledger.restore(store, raw, text, commit=args.commit)
            except (OSError, ValueError) as exc:                  # LedgerError is a ValueError
                _emit({"status": "refused", "error": str(exc)})
                return 1
            report["note"] = ("recorded" if report["committed"] else
                              "nothing recorded: fix the problems listed" if report["problems"] else
                              "nothing to record: the store already holds everything in the ledger"
                              if not (report["counts"]["assertions_to_add"] or report["counts"]["review_events_to_add"])
                              else "nothing recorded: this was a check; run again with --commit")
            _emit(report)
            return 0 if not report["problems"] else 1
        if args.command == "decide":
            workflow = ReviewWorkflow(store, raw)
            try:
                workflow.transition(args.assertion, args.to, actor=args.actor, role=args.role, reason=args.reason)
            except KeyError:
                _emit({"status": "refused", "error": f"unknown assertion {args.assertion}"})
                return 1
            except ReviewError as exc:
                _emit({"status": "refused", "error": str(exc)})
                return 1
            _emit({"assertion": args.assertion, "status": workflow.status(args.assertion),
                   "history": workflow.history(args.assertion)})
            return 0
        if args.command == "adopt-raw":
            import shutil
            source = args.source
            if not (source / "raw" / "manifest.jsonl").exists() or source.resolve() == Path(args.workdir).resolve():
                _emit({"status": "refused", "error": "the source must be another working directory with a raw store"})
                return 1
            result = raw.adopt(RawStore(source / "raw"))
            staged_raw = None
            if (source / "staged" / "raw" / "manifest.jsonl").exists():      # the Federal Register API responses
                staged_raw = RawStore(Path(args.workdir) / "staged" / "raw").adopt(RawStore(source / "staged" / "raw"))
            staged = 0
            for run in sorted((source / "staged" / "federal_register").glob("*")):
                target = Path(args.workdir) / "staged" / "federal_register" / run.name
                if run.is_dir() and not target.exists():
                    shutil.copytree(run, target)
                    staged += 1
            _emit(dict(result, staged_raw=staged_raw, staged_runs_copied=staged, raw_store=raw.verify()))
            return 0
        if args.command == "rebuild-store":
            result = corpus.rebuild_from_raw(raw, store)
            _emit(result)
            return 0 if not result["problems"] else 1
        if args.command == "structure-changes":
            result = impact.restructured(store, ReviewWorkflow(store, raw))
            if args.out:
                args.out.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            _emit(result)
            return 0
        if args.command == "build-search":
            _emit(search.build(store, Path(args.workdir) / "search.sqlite"))
            return 0
        if args.command == "search":
            try:
                _emit(search.search(Path(args.workdir) / "search.sqlite", args.query, part_id=args.part,
                                    all_versions=args.all_versions, limit=args.limit))
            except search.SearchError as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            return 0
        index = Path(args.workdir) / "search.sqlite"
        if args.command == "retrieve":
            try:
                _emit(retrieval.retrieve(index, store, args.question, part_id=args.part, k=args.k))
            except search.SearchError as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            return 0
        if args.command == "benchmark":
            if bool(args.part) == bool(args.cases):
                print("give exactly one of --part or --cases", file=sys.stderr)
                return 2
            try:
                if args.cases:
                    cases = json.loads(args.cases.read_text(encoding="utf-8"))
                    result = {"benchmark": "case_file", "part_id": args.part,
                              **retrieval.evaluate(index, store, cases, part_id=args.part),
                              "note": "Cases supplied by the caller."}
                else:
                    result = onboard.baseline_report(index, store, args.part)
            except search.SearchError as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            if args.out:
                _write_json(args.out, result)
            _emit({k: v for k, v in result.items() if k != "per_case"})
            return 0
        if args.command == "cross-references":
            state = store.as_of(args.provision, ecfr.checkpoint(store, store.con.execute(
                "SELECT COALESCE(parent_id, id) FROM provisions WHERE id=?", (args.provision,)).fetchone()[0])["latest"]) \
                if store.con.execute("SELECT 1 FROM provisions WHERE id=?", (args.provision,)).fetchone() else None
            if not state or state["state"] != "present":
                _emit({"status": "failed", "error": "provision is not present in the latest ingested snapshot"})
                return 1
            _emit(citations.for_version(store, state["version"]["id"]))
            return 0
        if args.command == "impact":
            report = impact.assess(store, ReviewWorkflow(store, raw), args.part, args.date_a, args.date_b)
            if args.out:
                _write_json(args.out, report)
            _emit({k: report[k] for k in ("part_id", "from", "to", "status", "counts", "change_events",
                                          "possible_causes", "note")})
            return 0
        if args.command == "digest":
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(impact.digest(store, ReviewWorkflow(store, raw), args.part), encoding="utf-8")
            _emit({"digest": str(args.out)})
            return 0
        if args.command == "export-graph":
            result = property_graph.export(store, ReviewWorkflow(store, raw), args.out or Path(args.workdir) / "graph")
            _emit(result)
            return 0 if not result["dangling_references"] else 1
        if args.command == "fetch-naics":
            url = naics.URLS[args.vintage]
            try:
                status, _, body = HttpClient().get(url, accept="*/*")
                _emit(naics.ingest(body, raw, vintage=args.vintage, source_url=url, out_dir=args.out, http_status=status))
            except FetchError as exc:
                raw.record_failure(source_id=naics.SOURCE_ID, source_url=url, error=str(exc), http_status=exc.status)
                _emit({"status": "failed", "error": str(exc), "http_status": exc.status})
                return 1
            except naics.NaicsError as exc:
                raw.quarantine(body, reason=str(exc), source_id=naics.SOURCE_ID, source_url=url)
                _emit({"status": "quarantined", "error": str(exc)})
                return 1
            return 0
        if args.command in ("check-naics", "verify-naics"):
            try:
                reference = naics.Reference.load(args.reference, args.vintage)
            except (OSError, naics.NaicsError, KeyError, ValueError) as exc:
                _emit({"status": "failed", "error": str(exc)})
                return 1
            if args.command == "verify-naics":
                info = json.loads((args.reference / f"naics-{args.vintage}.manifest.json").read_text(encoding="utf-8"))
                report = {"csv_matches_manifest": True, "codes": len(reference.records),
                          "raw_workbook_held": raw.has(info["source_artifact_sha256"]), "csv_matches_raw_workbook": None}
                if report["raw_workbook_held"]:
                    again = naics.to_csv(naics.build_records(naics.parse_xlsx(raw.get(info["source_artifact_sha256"]))))
                    report["csv_matches_raw_workbook"] = naics.sha256_hex(again) == info["csv_sha256"]
                _emit(report)
                return 0 if report["csv_matches_raw_workbook"] is not False and report["codes"] == info["codes"] else 1
            with args.seed.open(encoding="utf-8", newline="") as handle:
                report = naics.check_hints(reference, list(csv.DictReader(handle, delimiter="|")))
            if args.out:
                _write_json(args.out, report)
            _emit({k: report[k] for k in ("vintage", "distinct_hints", "found", "not_found", "note")})
            return 0 if not report["not_found"] else 1
        if args.command in ("build-explorer", "build-site"):
            from . import explorer
            coverage = None
            if (args.config / "taxonomy.json").exists():
                from . import industries
                from .industries import coverage as industry_coverage
                try:
                    coverage = industry_coverage.report(industries.load(args.config, args.reference), None, args.corpus, store)
                except industries.CatalogError as exc:
                    _emit({"status": "refused", "problems": exc.problems})
                    return 1
            if args.command == "build-site":
                from . import site
                if args.out.exists() and any(args.out.iterdir()):
                    _emit({"status": "refused", "reason": f"{args.out} is not empty"})
                    return 1
                try:
                    report = site.build(store, ReviewWorkflow(store, raw), args.out, industries=coverage,
                                        indexable=args.indexable, base_url=args.base_url)
                except ValueError as exc:
                    _emit({"status": "refused", "reason": str(exc)})
                    return 1
                _emit({k: v for k, v in report.items() if k != "part_pages"})
                return 0
            _emit(explorer.build(store, ReviewWorkflow(store, raw), args.out or Path(args.workdir) / "explorer.html",
                                 industries=coverage))
            return 0
        if args.command == "check-references":
            report = citations.internal_summary(store)
            _emit(report)
            return 0 if not report["unresolved"] else 1
        if args.command == "serve":
            from . import api
            try:
                tokens = api.Tokens.from_environment(token_file=args.token_file)
                server = api.serve(args.workdir, args.host, args.port, tokens)
            except (ValueError, OSError) as exc:
                print(f"cannot start: {exc}", file=sys.stderr)
                return 2
            mode = "bearer tokens required" if tokens else "open mode: loopback only, no authentication"
            print(f"read-only API on http://{args.host}:{server.server_address[1]} ({mode}; Ctrl-C to stop)", file=sys.stderr)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        if args.command == "health":
            from .ingest.federal_register import FederalRegisterStager
            client = HttpClient(max_attempts=2)
            _emit([ecfr.health_check(client),
                   FederalRegisterStager(Path(args.workdir) / "staged", client=client, raw_store=raw).health_check()])
            return 0
        if args.command == "as-of":
            _emit(links.as_of(store, ReviewWorkflow(store, raw), args.provision, args.date))
        elif args.command == "history":
            _emit(store.history(args.provision))
        elif args.command == "diff":
            _emit(store.diff(args.date_a, args.date_b, args.part))
        elif args.command == "verify-raw":
            report = raw.verify()
            _emit(report)
            return 0 if report["ok"] else 1
        elif args.command == "queue":
            _emit(ReviewWorkflow(store, raw).queue())
        elif args.command == "approved":
            _emit(ReviewWorkflow(store, raw).approved())
        elif args.command == "export-rdf":
            out = args.out or Path(args.workdir) / "export"
            result = rdf_export.export(store, ReviewWorkflow(store, raw), out)
            result["shacl"] = {n: rdf_export.validate(result[n]["path"]) for n in ("approved", "unapproved")}
            _emit(result)
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
