"""The explorer page's own script, run in a real browser on synthetic pages.

The unit tests read the template; these open the built page. They need Node and
Playwright with Chromium (see ``package.json`` here and the ``browser`` job in
the workflow). Without them the tests are skipped, unless
``REGKG_REQUIRE_BROWSER=1`` is set, as it is in CI: then a missing browser is a
failure, so the job cannot pass by running nothing.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import T0
from regkg import explorer, pilot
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


def _browser_problem():
    if not shutil.which("node"):
        return "node is not installed"
    probe = subprocess.run(["node", "-e", "require('playwright').chromium.launch().then(b => b.close())"],
                           cwd=HERE, capture_output=True, text=True, timeout=120)
    return None if probe.returncode == 0 else "Playwright with Chromium is not available: " + probe.stderr.strip()[-300:]


@pytest.fixture(scope="module")
def browser():
    problem = _browser_problem()
    if problem and os.environ.get("REGKG_REQUIRE_BROWSER") == "1":
        pytest.fail("REGKG_REQUIRE_BROWSER=1 but " + problem)
    if problem:
        pytest.skip(problem)


def run(page, mode, *args):
    done = subprocess.run(["node", str(DRIVER), str(page), mode, *args], cwd=HERE, capture_output=True, text=True, timeout=180)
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
    seen = run(pilot_page, "pilot", SECTION)
    assert quiet(seen["seen"])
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
    assert "99 CFR 900.3" in hit["cites"] and [m.lower() for m in hit["marks"]] == ["quality records"]
    assert seen["filter_miss"]["cites"] == [] and seen["filter_miss"]["meta"].startswith("0 sections")
    assert seen["after_escape"]["cites"] == seen["overview"]["cites"]         # Escape clears the filter
    assert seen["theme_after_click"] == ["dark", "Light mode"]
    assert "99 CFR" not in seen["unknown_section_detail"][:40]              # an unknown address falls back, no error


def test_text_is_shown_as_text_and_the_filter_reaches_across_script_marks(browser, marks_page):
    queries = ["sy2o", "ct99.9", "Sy_{2}O", "103", "synthetic limit", "plain", "a.b(c", "<img", "sy2o(", "ct99x9"]
    seen = run(marks_page, "scripts", "/us/cfr/t99/s900.60", json.dumps(queries))
    assert quiet(seen["seen"])
    # markup-looking text is on the page as characters and made nothing
    assert '<img src=x onerror="window.__regkg_hit=1">' in seen["detail"] and "<script>window.__regkg_hit=2</script>" in seen["detail"]
    assert seen["injected"] == {"flag": None, "elements": 0}
    assert "10^3 units of Sy_{2}O and CT_99.9" in seen["detail"]              # the stored text, marks included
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
    widths = run(pilot_page, "layout", SECTION)["widths"]
    assert set(widths) == {"phone", "320", "800", "1280"}
    for name, measured in widths.items():
        assert measured["errors"] == [] and measured["outside"] == 0, name
        assert measured["scroll_width"] == measured["width"], name            # no sideways scroll
    for name in ("phone", "320", "800"):                                      # under 860 px the search box has its own row
        assert widths[name]["search_below_brand"] and widths[name]["search_width"] >= widths[name]["width"] - 40, name
    assert not widths["1280"]["search_below_brand"]
