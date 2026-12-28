"""The explorer page's script: React components in ``ui/src/app.jsx``, bundled into ``src/regkg/explorer_app.js``.

The bundle is committed so that building a page needs Python only. These tests keep the committed file honest: it
is what the source builds to, it can sit inline in a page, and a page holds it exactly once.
"""
import os
import shutil
import subprocess

import pytest

from conftest import UI
from regkg import explorer, pilot
from regkg.review import ReviewWorkflow
from regkg.store import CanonicalStore


def test_the_committed_script_can_sit_inline_and_a_page_holds_it_once(tmp_path):
    script = explorer.app_script()
    assert script and script == explorer.APP.read_text(encoding="utf-8").strip()
    lowered = script.lower()
    for bad in ("</script", "<!--", "__data__", "__app__"):
        assert bad not in lowered, bad
    assert script.isascii()                                        # the bundler escapes everything else
    template = explorer.page_template()
    assert template.count(script) == 1 and template.count("__DATA__") == 1 and "__APP__" not in template
    pilot.run(tmp_path, validate=False)
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        explorer.build(store, ReviewWorkflow(store), tmp_path / "explorer.html")
    page = (tmp_path / "explorer.html").read_text(encoding="utf-8")
    # React's own code names a script tag in a string; without a comment opener before it, that cannot change how
    # the element is read. The element ends where we end it: the closing tag occurs twice in the whole page.
    assert page.count(script) == 1 and explorer.without_app(page).count("<script") == 2 and page.lower().count("</script") == 2
    assert page.index('<script id="data"') < page.index(script)   # the data is in place before the script reads it
    assert '<div id="root"></div>' in page and "default-src 'none'" in page


def test_a_script_that_could_leave_its_element_is_refused(tmp_path, monkeypatch):
    for text in ("x = '</script>';", "x = '</SCRIPT >';", "y = '<!-- ';", "z = '__DATA__';"):
        bad = tmp_path / "explorer_app.js"
        bad.write_text(text, encoding="utf-8")
        monkeypatch.setattr(explorer, "APP", bad)
        with pytest.raises(ValueError):
            explorer.app_script()
        with pytest.raises(ValueError):
            explorer.page_template()


def test_the_shell_must_hold_each_marker_once():
    for shell in ("no markers", "__DATA__ only", "__APP__ __APP__ __DATA__", "__APP__ __DATA__ __DATA__"):
        with pytest.raises(ValueError):
            explorer.page_template(shell)


def test_the_committed_script_is_what_the_source_builds_to(tmp_path):
    """Needs Node and ``npm ci`` in ``ui/``. Skipped without them, unless REGKG_REQUIRE_UI_BUILD=1 (as in CI)."""
    problem = None if shutil.which("node") else "node is not installed"
    if not problem and not (UI / "node_modules" / "esbuild").is_dir():
        problem = "ui/node_modules is missing (run npm ci in ui/)"
    if problem and os.environ.get("REGKG_REQUIRE_UI_BUILD") == "1":
        pytest.fail("REGKG_REQUIRE_UI_BUILD=1 but " + problem)
    if problem:
        pytest.skip(problem)
    out = tmp_path / "app.js"
    done = subprocess.run(["node", str(UI / "build.mjs"), str(out)], cwd=UI, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    assert out.read_bytes() == explorer.APP.read_bytes(), "src/regkg/explorer_app.js is stale: run `npm run build` in ui/"
