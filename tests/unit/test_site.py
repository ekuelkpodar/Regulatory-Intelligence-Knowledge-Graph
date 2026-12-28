"""The explorer as a folder of pages: what each page holds, and what it does not."""
import json
import re

import pytest

from conftest import T0, UI_SOURCE
from regkg import explorer, pilot, site
from regkg.__main__ import main
from regkg.ingest import ecfr
from regkg.review import ReviewWorkflow
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore

# Synthetic, like every fixture. "zebrafinch" occurs nowhere else, so it marks this part's text.
SECOND_PART = b"""<DIV1 N="99" TYPE="TITLE"><DIV5 N="901" TYPE="PART"><HEAD>PART 901-SYNTHETIC SECOND PART</HEAD>
<DIV8 N="901.1" TYPE="SECTION"><HEAD>&#xA7; 901.1 Synthetic cross-reference.</HEAD>
<P>(a) A synthetic zebrafinch record kept under &#xA7; 900.3 of this chapter is also kept under &#xA7; 901.2.</P></DIV8>
<DIV8 N="901.2" TYPE="SECTION"><HEAD>&#xA7; 901.2 Synthetic second section.</HEAD><P>(a) Nothing further.</P></DIV8></DIV5></DIV1>"""
P900, P901 = "part/us-cfr-t99-pt900.html", "part/us-cfr-t99-pt901.html"


@pytest.fixture
def two_parts(tmp_path):
    workdir = tmp_path / "work"
    pilot.run(workdir, validate=False)
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        ecfr.normalize(SECOND_PART, raw=RawStore(workdir / "raw"), store=store, snapshot_date="2026-06-01",
                       snapshot_basis="fixture_declared", source_url="fixture://ecfr/synthetic-second-part.xml",
                       retrieved_at=T0, recorded_at=T0)
    return workdir


def data_of(path):
    page = path.read_text(encoding="utf-8")
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1))


def test_a_site_is_a_home_page_without_text_and_one_page_per_part(two_parts, tmp_path):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        report = site.build(store, workflow, tmp_path / "a")
        site.build(store, workflow, tmp_path / "b")
        whole = explorer.collect(store, workflow)
        approved, queued = workflow.approved(), workflow.queue()
    files = sorted(str(p.relative_to(tmp_path / "a")) for p in (tmp_path / "a").rglob("*") if p.is_file())
    assert files == ["index.html", P900, P901, "site.json"]
    for name in files:                                                  # the same store gives the same bytes
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes() or name == "site.json"
    assert (report["pages"], report["parts"], report["sections"]) == (3, 2, whole["counts"]["sections"])
    assert report["versions"] == whole["counts"]["versions"] and report["approved_assertions"] == len(approved) == 3
    assert report["unapproved_assertions"] == len(queued) == 3

    home = data_of(tmp_path / "a" / "index.html")
    assert home["parts"] == [] and home["site"]["here"] is None
    assert [p["page"] for p in home["site"]["parts"]] == [P900, P901]
    assert [row[0] for row in home["site"]["index"]] == [s["id"] for p in whole["parts"] for s in p["sections"]]
    home_page = (tmp_path / "a" / "index.html").read_text(encoding="utf-8")
    every_text = [v["text"] for p in whole["parts"] for s in p["sections"] for v in s["versions"]]
    assert every_text and not any(text in home_page for text in every_text)       # no provision text on the home page
    assert not any(a["id"] in home_page for a in approved)

    for position, name in enumerate((P900, P901)):                      # a part's page is that part of the one-page explorer
        page = data_of(tmp_path / "a" / name)
        other = "us-cfr-t99-pt90" + "10"[position] + ".html"
        want = json.loads(json.dumps(whole["parts"][position]))
        for section, built in zip(want["sections"], page["parts"][0]["sections"]):
            for cite, shown in zip(section["cites"], built["cites"]):
                assert shown.pop("page", None) == (other if cite["target_id"].startswith("/us/cfr/t99/s90" + "10"[position]) else None)
        assert page["parts"] == [want]
        assert page["site"]["here"] == want["id"] and page["site"]["home"] == "../index.html"
        assert [p["page"] for p in page["site"]["parts"]] == ["us-cfr-t99-pt900.html", "us-cfr-t99-pt901.html"]
    assert "zebrafinch" in (tmp_path / "a" / P901).read_text(encoding="utf-8")
    assert "zebrafinch" not in (tmp_path / "a" / P900).read_text(encoding="utf-8")

    for name in ("index.html", P900, P901):                             # every page keeps the one-page explorer's guarantees
        text = (tmp_path / "a" / name).read_text(encoding="utf-8")
        assert '<meta name="robots" content="noindex, nofollow">' in text and "default-src 'none'" in text
        ours = explorer.without_app(text)                         # the page without the bundled script
        assert len(ours) < len(text) and "http://" not in ours and "https://" not in ours and "not effective dates" in ours
        for item in queued:                                             # counted, never shown
            assert item["id"] not in text and json.dumps(item["object"])[1:-1] not in text
    assert all(a["id"] in (tmp_path / "a" / P900).read_text(encoding="utf-8") for a in approved)
    listing = (tmp_path / "a" / "site.json").read_text(encoding="utf-8")
    assert not any(text in listing for text in every_text)


def test_a_page_name_is_a_plain_file_name_or_nothing():
    assert site.page_stem("/us/cfr/t21/pt820") == "us-cfr-t21-pt820"
    for odd in ("/us/cfr/../etc", "/us/cfr/t21/pt 820", "/us/cfr/t21/pt820.html", "", "/US/cfr/t1/pt1", "/us/cfr/t1/pt1?x"):
        with pytest.raises(ValueError):
            site.page_stem(odd)


def test_the_template_follows_only_plain_page_names():
    pattern = re.search(r"const PAGE_NAME = /(.*?)/;", UI_SOURCE).group(1)
    for good in ("index.html", "../index.html", "part/us-cfr-t21-pt820.html", "us-cfr-t21-pt820.html"):
        assert re.match(pattern, good), good
    for bad in ("//example.org/x.html", "javascript:alert(1)", "../../x.html", "part/../x.html", "x.html?y", "a/b/c.html",
                "x.htm", "data:text/html,x", "part/x.html#s", "/index.html", "X.html"):
        assert not re.match(pattern, bad), bad


def test_the_command_writes_a_site_and_refuses_a_directory_that_holds_something(two_parts, tmp_path, capsys):
    out = tmp_path / "site"
    assert main(["--workdir", str(two_parts), "build-site", "--out", str(out), "--config", str(tmp_path / "none")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pages"] == 3 and report["industries"] is None and "part_pages" not in report
    assert report["largest_page"]["path"] in (P900, P901) and (out / "index.html").exists()
    assert main(["--workdir", str(two_parts), "build-site", "--out", str(out), "--config", str(tmp_path / "none")]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "refused"


# -- what is uploaded, and what the Worker will look up ------------------------------------
import base64
import gzip
import importlib.util
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy" / "cloudflare"


def _pack():
    spec = importlib.util.spec_from_file_location("regkg_site_pack", DEPLOY / "pack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_packing_gives_every_page_back_unchanged_and_the_same_bytes_each_time(two_parts, tmp_path, capsys):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        site.build(store, ReviewWorkflow(store), tmp_path / "pages")
    pack = _pack()
    assert pack.main(tmp_path / "pages", tmp_path / "up") == 0 and pack.main(tmp_path / "pages", tmp_path / "up2") == 0
    assert json.loads(capsys.readouterr().out.split("}\n{")[0] + "}")["pages"] == 3
    bulk = json.loads((tmp_path / "up" / "bulk-000.json").read_text())
    assert (tmp_path / "up" / "bulk-000.json").read_bytes() == (tmp_path / "up2" / "bulk-000.json").read_bytes()
    assert sorted(item["key"] for item in bulk) == ["index.html.gz", P900 + ".gz", P901 + ".gz"]      # site.json is not uploaded
    for item in bulk:
        assert item["base64"] is True
        assert gzip.decompress(base64.b64decode(item["value"])) == (tmp_path / "pages" / item["key"][:-3]).read_bytes()
    assert set(json.loads((tmp_path / "up" / "keys.json").read_text())) == {item["key"] for item in bulk}


def test_packing_refuses_a_page_without_its_noindex_tag_and_a_file_that_is_not_a_page(two_parts, tmp_path, capsys):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        site.build(store, ReviewWorkflow(store), tmp_path / "pages")
    pack = _pack()
    page = tmp_path / "pages" / P901
    page.write_text(page.read_text(encoding="utf-8").replace('<meta name="robots" content="noindex, nofollow">', ""), encoding="utf-8")
    (tmp_path / "pages" / "ledger.json").write_text("{}")
    assert pack.main(tmp_path / "pages", tmp_path / "up") == 1
    problems = json.loads(capsys.readouterr().out)["problems"]
    assert any("ledger.json" in p for p in problems) and any(P901 in p and "noindex" in p for p in problems)
    assert not list((tmp_path / "up").glob("bulk-*"))


def test_the_worker_looks_up_page_names_only_and_never_drops_noindex():
    worker = (DEPLOY / "worker.js").read_text(encoding="utf-8")
    pattern = re.search(r"const PART_PAGE = /(.*?)/;", worker).group(1).replace("\\/", "/")
    assert re.match(pattern, "/part/us-cfr-t21-pt820.html")
    for bad in ("/part/x.html.gz", "/part/../index.html", "/part/a/b.html", "/site.json", "/part/X.html", "/part/.html",
                "/upload/keys.json", "/part/x.html/"):
        assert not re.match(pattern, bad), bad
    # noindex goes on pages and on every refusal unless the one variable says "true"; there is no other way to drop it
    assert 'const COMMON = indexable ? SAFE : { ...SAFE, "X-Robots-Tag": "noindex, nofollow" };' in worker
    assert 'const indexable = env.INDEXABLE === "true";' in worker and worker.count("...COMMON") == 2
    assert worker.count("X-Robots-Tag") == 1 and worker.count("INDEXABLE") == 2          # the comment and the one read
    assert "put(" not in worker and "delete(" not in worker and "fetch(" in worker and worker.count("fetch(") == 1
    config = (DEPLOY / "wrangler.jsonc").read_text(encoding="utf-8")
    assert '"workers_dev": false' in config and '"preview_urls": false' in config
    for name in ("worker.js", "wrangler.jsonc", "build.sh", "publish.sh", "pack.py"):               # no token in the repository
        assert not re.search(r"(?i)api[_-]?token\s*[:=]\s*[\"']?[A-Za-z0-9_-]{20,}", (DEPLOY / name).read_text(encoding="utf-8")), name


# -- letting search engines in: the owner's decision, off unless asked for -------------------
def test_pages_ask_not_to_be_indexed_unless_the_build_is_told_otherwise(two_parts, tmp_path):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        closed = site.build(store, workflow, tmp_path / "closed")
        opened = site.build(store, workflow, tmp_path / "open", indexable=True, base_url="https://synthetic.example")
    assert closed["indexable"] is False and closed["sitemap"] is False and not (tmp_path / "closed" / "sitemap.xml").exists()
    assert opened["indexable"] is True and opened["sitemap"] is True
    for name in ("index.html", P900, P901):
        shut, wide = ((tmp_path / d / name).read_text(encoding="utf-8") for d in ("closed", "open"))
        assert site.NOINDEX in shut and site.INDEX not in shut
        assert site.INDEX in wide and "noindex" not in wide
        assert data_of(tmp_path / "closed" / name) == data_of(tmp_path / "open" / name)      # the same page otherwise
        assert "not legal advice" in re.search(r'<meta name="description" content="([^"]*)">', wide).group(1)
        assert "http://" not in explorer.without_app(wide) and "https://" not in explorer.without_app(wide)                              # the address is in the sitemap only
    assert "<title>99 CFR part 901 · RegKG canonical explorer</title>" in (tmp_path / "open" / P901).read_text(encoding="utf-8")
    assert "<title>RegKG canonical explorer</title>" in (tmp_path / "open" / "index.html").read_text(encoding="utf-8")
    sitemap = (tmp_path / "open" / "sitemap.xml").read_text(encoding="utf-8")
    assert re.findall(r"<loc>(.*?)</loc>", sitemap) == [
        "https://synthetic.example/", "https://synthetic.example/" + P900, "https://synthetic.example/" + P901]


@pytest.mark.parametrize("base", ["http://synthetic.example", "https://synthetic.example/", "https://synthetic.example/x",
                                  "synthetic.example", "https://Synthetic.example", "https://a b", ""])
def test_a_sitemap_needs_a_plain_https_address_and_an_indexable_site(two_parts, tmp_path, base):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        with pytest.raises(ValueError):
            site.build(store, ReviewWorkflow(store), tmp_path / "a", indexable=True, base_url=base)
        with pytest.raises(ValueError):
            site.build(store, ReviewWorkflow(store), tmp_path / "b", base_url="https://synthetic.example")
    assert not (tmp_path / "a" / "sitemap.xml").exists() and not (tmp_path / "b").exists()


def test_packing_takes_one_kind_of_page_and_a_sitemap_only_for_an_indexable_site(two_parts, tmp_path, capsys):
    with CanonicalStore(two_parts / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        site.build(store, workflow, tmp_path / "closed")
        site.build(store, workflow, tmp_path / "open", indexable=True, base_url="https://synthetic.example")
    pack = _pack()
    assert pack.main(tmp_path / "open", tmp_path / "up1") == 1                         # indexable pages, not asked for
    assert pack.main(tmp_path / "closed", tmp_path / "up2", indexable=True) == 1       # asked for, pages say noindex
    assert pack.main(tmp_path / "open", tmp_path / "up3", indexable=True) == 0
    capsys.readouterr()
    keys = sorted(json.loads((tmp_path / "up3" / "keys.json").read_text()))
    assert keys == ["index.html.gz", P900 + ".gz", P901 + ".gz", "sitemap.xml.gz"]
    mixed = tmp_path / "open" / P900
    mixed.write_text(mixed.read_text(encoding="utf-8").replace("</head>", site.NOINDEX + "</head>", 1), encoding="utf-8")
    assert pack.main(tmp_path / "open", tmp_path / "up4", indexable=True) == 1         # both tags on one page
    assert "the other one" in capsys.readouterr().out


def test_the_command_takes_the_two_flags_and_refuses_a_sitemap_alone(two_parts, tmp_path, capsys):
    base = ["--workdir", str(two_parts), "build-site", "--config", str(tmp_path / "none")]
    assert main(base + ["--out", str(tmp_path / "a"), "--base-url", "https://synthetic.example"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "refused"
    assert main(base + ["--out", str(tmp_path / "b"), "--indexable", "--base-url", "https://synthetic.example"]) == 0
    assert json.loads(capsys.readouterr().out)["indexable"] is True and (tmp_path / "b" / "sitemap.xml").exists()
