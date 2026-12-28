"""The explorer page's own script, run in a real browser on synthetic pages.

The unit tests read the template; these open the built page, once in each of
Chromium, Firefox and WebKit. They need Node and Playwright with those browsers
(see ``package.json`` here and the ``browser`` job in the workflow). A browser
that is not installed is skipped, unless ``REGKG_REQUIRE_BROWSER=1`` is set, as
it is in CI: then a missing browser is a failure, so the job cannot pass by
running nothing.
"""
import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import T0
from regkg import explorer, industries, pilot, site
from regkg.industries import coverage
from regkg.ingest import ecfr
from regkg.review import ReviewWorkflow
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore

HERE = Path(__file__).resolve().parent
DRIVER = HERE / "explorer_check.js"
SECTION = "/us/cfr/t99/s900.3"

# Synthetic, like every fixture: script marks, and text that would be markup if the page ever parsed it.
SYNTHETIC_PAGE_TEXT = b"""<DIV1 N="99" TYPE="TITLE"><DIV5 N="900" TYPE="PART"><HEAD>PART 900-SYNTHETIC</HEAD>
<DIV8 N="900.60" TYPE="SECTION"><HEAD>&#xA7; 900.60 Synthetic units.</HEAD>
<P>(a) The synthetic limit is 10<sup>3</sup> units of Sy<sub>2</sub>O and CT<sub>99.9</sub>.</P>
<P>(b) The synthetic label reads &lt;img src=x onerror="window.__regkg_hit=1"&gt; and &lt;script&gt;window.__regkg_hit=2&lt;/script&gt; exactly.</P></DIV8>
<DIV8 N="900.61" TYPE="SECTION"><HEAD>&#xA7; 900.61 Plain.</HEAD><P>(a) No raised text here.</P></DIV8></DIV5></DIV1>"""


ENGINES = ("chromium", "firefox", "webkit")
ROOT = HERE.parents[1]


def _browser_problem(engine):
    if not shutil.which("node"):
        return "node is not installed"
    probe = subprocess.run(["node", "-e", f"require('playwright').{engine}.launch().then(b => b.close())"],
                           cwd=HERE, capture_output=True, text=True, timeout=120)
    return None if probe.returncode == 0 else f"Playwright with {engine} is not available"


@pytest.fixture(scope="module", params=ENGINES)
def browser(request):
    problem = _browser_problem(request.param)
    if problem and os.environ.get("REGKG_REQUIRE_BROWSER") == "1":
        pytest.fail("REGKG_REQUIRE_BROWSER=1 but " + problem)
    if problem:
        pytest.skip(problem)
    return request.param


def run(engine, page, mode, *args):
    done = subprocess.run(["node", str(DRIVER), str(page), mode, *args], cwd=HERE, capture_output=True, text=True,
                          timeout=180, env=dict(os.environ, REGKG_BROWSER=engine))
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def quiet(seen):
    """No script error, nothing fetched, no dialog: the page is one file and stays one."""
    return seen == {"errors": [], "console_errors": [], "requests": [], "dialogs": 0}


@pytest.fixture(scope="module")
def pilot_page(tmp_path_factory):
    workdir = tmp_path_factory.mktemp("pilot")
    pilot.run(workdir, validate=False)
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        built = explorer.build(store, ReviewWorkflow(store), workdir / "explorer.html")
    assert built["sections"] == 6 and built["approved_assertions"] == 3
    return workdir / "explorer.html"


@pytest.fixture(scope="module")
def industries_page(tmp_path_factory):
    """The synthetic pilot corpus with the committed catalog beside it. The catalog is names and part numbers, no text."""
    workdir = tmp_path_factory.mktemp("industries")
    pilot.run(workdir, validate=False)
    catalog = industries.load(ROOT / "config", ROOT / "data" / "reference")
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        report = coverage.report(catalog, None, ROOT / "data" / "corpus", store=store)
        built = explorer.build(store, ReviewWorkflow(store), workdir / "explorer.html", industries=report)
    assert built["industries"] == 50
    return workdir / "explorer.html"


@pytest.fixture(scope="module")
def selected_part_page(tmp_path_factory):
    """The synthetic pilot corpus beside a one-profile report made up here: one part the page holds, one it does not."""
    workdir = tmp_path_factory.mktemp("selected")
    pilot.run(workdir, validate=False)
    catalog = industries.load(ROOT / "config", ROOT / "data" / "reference")
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        report = copy.deepcopy(coverage.report(catalog, None, ROOT / "data" / "corpus", store=store))
        part_id = explorer.collect(store, ReviewWorkflow(store))["parts"][0]["id"]
        profile = next(i for i in report["industries"] if i["slices"])
        held = dict(profile["slices"][0], target_id=part_id, citation="99 CFR part 900", state="complete", sections=5, snapshots=3,
                    assertions={"approved": 3, "candidate": 2}, shared_with=[], missing_files=[])
        absent = dict(profile["slices"][0], target_id="/us/cfr/t99/pt901", citation="99 CFR part 901", state="not_attempted",
                      sections=None, snapshots=None, assertions=None, shared_with=[])
        profile.update(industry_id="synthetic-widgets", canonical_id="regkg:industry-profile/us/synthetic-widgets",
                       name="Synthetic widgets", slices=[held, absent])
        report["industries"] = [profile]
        explorer.build(store, ReviewWorkflow(store), workdir / "explorer.html", industries=report)
    return workdir / "explorer.html"


SECOND_PART = b"""<DIV1 N="99" TYPE="TITLE"><DIV5 N="901" TYPE="PART"><HEAD>PART 901-SYNTHETIC SECOND PART</HEAD>
<DIV8 N="901.1" TYPE="SECTION"><HEAD>&#xA7; 901.1 Synthetic cross-reference.</HEAD>
<P>(a) A synthetic zebrafinch record kept under &#xA7; 900.3 of this chapter is also kept under &#xA7; 901.2.</P></DIV8>
<DIV8 N="901.2" TYPE="SECTION"><HEAD>&#xA7; 901.2 Synthetic second section.</HEAD><P>(a) Nothing further.</P></DIV8></DIV5></DIV1>"""


@pytest.fixture(scope="module")
def site_home(tmp_path_factory):
    """A site over two synthetic parts, the second citing the first, with the committed catalog beside them."""
    workdir = tmp_path_factory.mktemp("site")
    pilot.run(workdir, validate=False)
    raw = RawStore(workdir / "raw")
    catalog = industries.load(ROOT / "config", ROOT / "data" / "reference")
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        ecfr.normalize(SECOND_PART, raw=raw, store=store, snapshot_date="2026-06-01", snapshot_basis="fixture_declared",
                       source_url="fixture://ecfr/synthetic-second-part.xml", retrieved_at=T0, recorded_at=T0)
        report = coverage.report(catalog, None, ROOT / "data" / "corpus", store=store)
        built = site.build(store, ReviewWorkflow(store, raw), workdir / "site", industries=report)
    assert built["pages"] == 3
    return workdir / "site" / "index.html"


@pytest.fixture(scope="module")
def marks_page(tmp_path_factory):
    workdir = tmp_path_factory.mktemp("marks")
    raw = RawStore(workdir / "raw")
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        ecfr.normalize(SYNTHETIC_PAGE_TEXT, raw=raw, store=store, snapshot_date="2026-06-01", snapshot_basis="fixture_declared",
                       source_url="fixture://ecfr/synthetic-page.xml", retrieved_at=T0, recorded_at=T0)
        explorer.build(store, ReviewWorkflow(store, raw), workdir / "explorer.html")
    return workdir / "explorer.html"


LABEL = {"text": "text", "changes": "changes", "timeline": "timeline", "references": "references",
         "assertions": "assertions", "log": "change log"}


def test_the_page_runs_routes_and_keeps_its_standing_statements(browser, pilot_page):
    seen = run(browser, pilot_page, "pilot", SECTION)
    assert quiet(seen["seen"])
    assert seen["industries_nav_hidden"] is True                             # built without the catalog: the view is not offered
    assert "Observation dates are not effective dates" in seen["notice"] and "not legal advice" in seen["notice"]
    assert seen["overview"]["meta"].startswith("5 sections") and "99 CFR 900.3" in seen["overview"]["cites"]
    for tab, shown in seen["tabs"].items():                                 # every tab renders and is the one selected
        assert len(shown["selected"]) == 1 and LABEL[tab] in shown["selected"][0].lower(), (tab, shown["selected"])
        assert "99 CFR 900.3" in shown["detail"], tab
    text = seen["tabs"]["text"]["detail"]
    assert "Quality records" in text and "3 observed versions" in text and "2 approved assertions" in text
    assert seen["tabs"]["text"]["detail"] != seen["tabs"]["changes"]["detail"] != seen["tabs"]["timeline"]["detail"]
    assert "effective date" in seen["tabs"]["timeline"]["detail"].lower()
    hit = seen["filter_hit"]
    # the hit is marked in the list and in the open section's text, each as the store wrote it
    assert "99 CFR 900.3" in hit["cites"] and {m.lower() for m in hit["marks"]} == {"quality records"}
    assert "Quality records" in hit["marks"] and "quality records" in hit["marks"]
    # marking a hit changes no character of a paragraph, also one that opens with a designator
    assert hit["paragraphs"] and all("[object" not in p and "," + "," not in p for p in hit["paragraphs"])
    assert any(p.startswith("(a)") for p in hit["paragraphs"]) and any("quality records" in p for p in hit["paragraphs"])
    assert seen["filter_miss"]["cites"] == [] and seen["filter_miss"]["meta"].startswith("0 sections")
    assert seen["after_escape"]["cites"] == seen["overview"]["cites"]         # Escape clears the filter
    assert seen["theme_after_click"] == ["dark", "Light mode"]
    assert "99 CFR" not in seen["unknown_section_detail"][:40]              # an unknown address falls back, no error
    frame = seen["frame"]                                                   # where the section is, and its neighbours
    assert frame["crumbs"] == ["BUTTON All parts", "BUTTON 99 CFR part 900", "SPAN 99 CFR 900.3"]
    assert [p.split(" ", 1)[0] for p in frame["pager"]] == ["prev", "next"] and all("99 CFR 900." in p for p in frame["pager"])
    assert frame["after_step"].startswith("#s=") and frame["after_step"] != "#s=" + SECTION     # a neighbour opens
    assert "Observation dates are not effective dates" in frame["about"] and "not an official edition" in frame["about"]


def test_text_is_shown_as_text_and_the_filter_reaches_across_script_marks(browser, marks_page):
    queries = ["sy2o", "ct99.9", "Sy_{2}O", "103", "synthetic limit", "plain", "a.b(c", "<img", "sy2o(", "ct99x9"]
    seen = run(browser, marks_page, "scripts", "/us/cfr/t99/s900.60", json.dumps(queries))
    assert quiet(seen["seen"])
    # markup-looking text is on the page as characters and made nothing
    assert '<img src=x onerror="window.__regkg_hit=1">' in seen["detail"] and "<script>window.__regkg_hit=2</script>" in seen["detail"]
    assert seen["injected"] == {"flag": None, "elements": 0}
    assert "10^3 units of Sy_{2}O and CT_99.9" in seen["detail"]              # the stored text, marks included
    # a section with one observed version has no version picker, and nothing is written in its place
    assert "false" not in seen["detail"] and "undefined" not in seen["detail"] and "null" not in seen["detail"]
    found = seen["filters"]
    assert found["sy2o"]["cites"] == ["99 CFR 900.60"] and found["sy2o"]["marks"] == ["Sy_{2}O"]
    assert found["ct99.9"]["marks"] == ["CT_99.9"] and found["Sy_{2}O"]["marks"] == ["Sy_{2}O"]
    assert found["103"]["cites"] == []                      # a whole number is not split
    assert found["synthetic limit"]["marks"] == ["synthetic limit"]
    assert found["plain"]["cites"] == ["99 CFR 900.61"]
    assert found["a.b(c"]["cites"] == []                    # characters special to a pattern are typed characters here
    assert found["sy2o("]["cites"] == [] and found["ct99x9"]["cites"] == []   # also when the query is widened: "." is a dot
    assert found["<img"]["cites"] == ["99 CFR 900.60"] and found["<img"]["marks"] == ["<img"]


def test_the_header_fits_at_every_width(browser, pilot_page):
    widths = run(browser, pilot_page, "layout", SECTION)["widths"]
    assert set(widths) == {"phone", "320", "800", "1280"}
    for name, measured in widths.items():
        assert measured["errors"] == [] and measured["outside"] == 0, name
        assert measured["scroll_width"] == measured["width"], name            # no sideways scroll
    for name in ("phone", "320", "800"):                                      # under 860 px the search box has its own row
        assert widths[name]["search_below_brand"] and widths[name]["search_width"] >= widths[name]["width"] - 40, name
    assert not widths["1280"]["search_below_brand"]
    # one column: the list of sections is folded away until it is asked for or a search is typed
    for name in ("phone", "320", "800"):
        assert widths[name]["list_shown"] is False and widths[name]["after_toggle"] == [True, "true"] and widths[name]["after_typing"], name
    assert widths["1280"]["list_shown"] is True


def test_the_industries_view_lists_filters_and_opens_a_profile_without_claiming_anything(browser, industries_page):
    seen = run(browser, industries_page, "industries", SECTION, "medical dev", "Medical devices")
    assert quiet(seen["seen"]) and seen["nav_hidden"] is False
    index = seen["index"]
    assert len(index["cards"]) == 50 and len(set(index["cards"])) == 50 and index["pressed"] == ["All"]
    assert "Where to look, by industry" in index["detail"] and "does not say that any provision applies" in index["detail"]
    assert "no legal reviewer has checked" in index["detail"] and "unreviewed profile" in index["detail"]
    held = seen["held_only"]
    assert held["pressed"] == ["With a held part"] and 0 < len(held["cards"]) < 50 and set(held["cards"]) < set(index["cards"])
    assert seen["filtered"]["cards"] and all("medical dev" in name.lower() for name in seen["filtered"]["cards"][:1])
    assert len(seen["filtered"]["cards"]) < 50
    assert seen["no_match"]["cards"] == [] and "No industry profile matches." in seen["no_match"]["detail"]
    profile = seen["profile"]
    assert profile["hash"] == "#i=medical-devices" and profile["tables"] >= 1
    for statement in ("unreviewed profile", "Selected federal parts", "it has not been reviewed",
                      "No code, label or profile on this page establishes that a provision applies"):
        assert statement in profile["detail"], statement
    assert "regkg:industry-profile/us/medical-devices" in profile["detail"]
    assert "compliant" not in profile["detail"].lower() and "covered" not in profile["detail"].lower().replace("not covered", "")
    assert seen["back"]["cards"] == 50 and seen["unknown"]["cards"] == 50      # an unknown profile falls back to the list
    assert seen["sections_again"]["cards"] == 0 and seen["sections_again"]["cites"] > 0


def test_a_part_opens_from_the_overview_a_profile_and_the_part_list(browser, selected_part_page):
    seen = run(browser, selected_part_page, "part", "synthetic-widgets", "99 CFR part 900", "99 CFR 900.3")
    assert quiet(seen["seen"])
    for way in ("from_overview", "from_profile", "from_list"):
        view = seen[way]
        assert view["hash"].startswith("#p=") and view["chosen"] == "0", way
        assert view["title"].startswith("99 CFR part 900") and "99 CFR 900.3" in view["links"] and len(view["links"]) == 6, way
        for statement in ("say when a snapshot was taken, not when a rule took effect", "counted, never shown",
                          "does not mean this part applies", "SYNTHETIC WIDGET QUALITY RULES"):
            assert statement in view["detail"], (way, statement)
    assert seen["from_overview"]["hash"] == seen["from_profile"]["hash"] == seen["from_list"]["hash"]
    assert seen["section"]["hash"] == "#s=" + SECTION.replace("/", "%2F")       # a section opens from the part's table
    held, absent = seen["profile"]["rows"]
    # the part's name stands under its citation, as the source writes it and without the repeated "PART 900—"
    assert held[0] == "99 CFR part 900SYNTHETIC WIDGET QUALITY RULES" and held[1] == "held" and "\u2014" not in "".join(held[:6])
    assert absent[0] == "99 CFR part 901" and absent[1] == "not loaded" and absent[3:6] == ["not loaded"] * 3
    assert seen["profile"]["buttons"] == ["99 CFR part 900"]                  # only a part the page holds can be opened
    assert "says nothing about what the part contains" in seen["profile"]["detail"]
    assert seen["back_to_profile"]["hash"] == "#i=synthetic-widgets"
    for way in ("all_again", "unknown"):                                     # "All parts" and an unknown part show the overview
        assert seen[way]["chosen"] == ("-1" if way == "all_again" else seen[way]["chosen"])
        assert "What the ingested snapshots contain" in seen[way]["detail"] and "← All parts" not in seen[way]["detail"]


def test_a_site_of_several_pages_links_its_home_page_and_its_parts(browser, site_home):
    seen = run(browser, site_home, "site", "quality rec", "zebrafinch", "/us/cfr/t99/s901.1")
    pages = ("/index.html", "/part/us-cfr-t99-pt900.html", "/part/us-cfr-t99-pt901.html")
    requests = seen["seen"].pop("requests")                    # moving between the site's own files, and nothing else;
    assert all(r.startswith("file://") and r.split("#")[0].endswith(pages) for r in requests), requests   # not every engine reports a file
    assert seen["seen"] == {"errors": [], "console_errors": [], "dialogs": 0}
    home = seen["home"]
    assert home["cards"] == ["A part/us-cfr-t99-pt900.html", "A part/us-cfr-t99-pt901.html"]
    assert len(home["list"]) == 8 and all(row.startswith("A part/us-cfr-t99-pt90") for row in home["list"])
    assert "A part/us-cfr-t99-pt900.html#s=%2Fus%2Fcfr%2Ft99%2Fs900.3 99 CFR 900.3" in home["list"]
    assert "say when a snapshot was taken, not when a rule took effect" in home["detail"] and not home["gone_offered"]
    assert "zebrafinch" not in site_home.read_text(encoding="utf-8")           # the home page carries no provision text
    assert seen["home_filter"]["cites"] == ["99 CFR 900.3"] and "citation or heading" in seen["home_filter"]["meta"]
    assert seen["home_text_filter"]["cites"] == [] and "each part's page" in seen["home_text_filter"]["meta"]
    part = seen["part"]
    assert part["file"] == "part/us-cfr-t99-pt901.html" and part["title"].startswith("99 CFR part 901")
    assert part["options"][0] == "All parts (home page)" and len(part["options"]) == 3 and part["gone_offered"]
    assert [row.split(" ", 2)[0] for row in part["list"]] == ["BUTTON", "BUTTON"]     # its own sections open in place
    assert seen["part_text_filter"]["cites"] == ["99 CFR 901.1"]               # a part's text is searched on its page
    assert seen["refs"] == ["A 99 CFR 900.3 us-cfr-t99-pt900.html#s=%2Fus%2Fcfr%2Ft99%2Fs900.3", "BUTTON 99 CFR 901.2 "]
    assert seen["cited"]["file"] == "part/us-cfr-t99-pt900.html#s=%2Fus%2Fcfr%2Ft99%2Fs900.3"
    assert "Quality records" in seen["cited"]["detail"] and "2 approved assertions" in seen["cited"]["detail"]
    assert seen["by_list"]["file"] == "part/us-cfr-t99-pt901.html"
    assert seen["industries"] == {"file": "site/index.html#i=all", "cards": 50}
    assert seen["back_home"]["file"] == "site/index.html"


def test_the_keyboard_reaches_the_filter_the_list_a_section_and_a_tab(browser, pilot_page):
    seen = run(browser, pilot_page, "keyboard", "900.3")
    assert quiet(seen["seen"]) and len(seen["cites"]) >= 2
    first, second = seen["cites"][:2]
    assert [(key, at["id"], at["cite"]) for key, at in seen["steps"]] == [
        ("/", "q", None), ("ArrowDown", None, first), ("ArrowDown", None, second), ("ArrowUp", None, first), ("ArrowUp", "q", None)]
    assert seen["typed"] == "a/b"
    assert seen["filtered_cites"] and seen["filtered_cites"][0] in seen["opened"]["detail"]     # Enter opens the first match
    assert seen["opened"]["hash"].startswith("#s=/us/cfr/t99/s900.")
    assert len(seen["tab_by_key"]) == 1 and "timeline" in seen["tab_by_key"][0].lower()


def test_print_drops_the_controls_and_keeps_the_text_and_the_notice(browser, pilot_page):
    seen = run(browser, pilot_page, "print", SECTION)
    assert quiet(seen["seen"])
    assert seen["screen"] == {"search": True, "theme": True, "list": True, "tabs": True, "notice": True, "detail": True}
    assert seen["print"] == {"search": False, "theme": False, "list": False, "tabs": False, "notice": True, "detail": True}
    notice, detail = seen["print_text"]
    assert "Observation dates are not effective dates" in notice and "99 CFR 900.3" in detail
