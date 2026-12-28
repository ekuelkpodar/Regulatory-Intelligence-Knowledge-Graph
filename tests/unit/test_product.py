"""API authentication, the reviewer-only queue, the offline explorer, and wider reference handling.

Synthetic "Title 99" data only; the API tests talk to a server on localhost only.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request

import pytest

from conftest import UI_SOURCE
from regkg import api, citations, explorer, pilot, search
from regkg.__main__ import main
from regkg.review import ReviewWorkflow
from regkg.store import CanonicalStore

S = "/us/cfr/t99/s900."
READER, REVIEWER = "r" * 40, "v" * 40


# -- references: ranges and internal paragraphs ---------------------------------------
def test_a_range_names_its_end_and_expands_only_over_sections_the_corpus_holds(loaded):
    first, last = citations.extract("§§ 900.1 through 900.4 apply", 99)
    assert first["range_to"] == S + "4" and last["range_to"] is None
    assert citations.extract("§ 900.1 and § 900.4", 99)[0]["range_to"] is None
    known = {S + n for n in "12346"} | {"/us/cfr/t99/s901.2", "/us/cfr/t98/s900.2"}
    assert citations.sections_between(known, S + "1", S + "4") == [S + "2", S + "3"]
    assert citations.sections_between(known, S + "1", "/us/cfr/t99/s901.4") == []      # never across parts
    assert citations.sections_between(known, S + "1", "/us/cfr/t98/s900.4") == []      # or across titles
    assert citations.sections_between({S + "2", S + "10", S + "100"}, S + "1", S + "11") == [S + "2", S + "10"]


def test_internal_paragraph_references_are_found_and_checked_against_the_parse(loaded):
    refs = citations.internal("under paragraphs (c)(1) and (c)(2) of this section, or paragraph (a) of this section; "
                              "paragraph (b) alone, and paragraph (d) of § 900.9")
    assert [r["paragraph_path"] for r in refs] == [["c", "1"], ["c", "2"], ["a"]]
    summary = citations.internal_summary(loaded)
    assert summary["references"] >= 1 and summary["references"] == summary["resolved"] + summary["unknown"] + len(summary["unresolved"])
    assert 0 <= summary["resolved_as_container"] <= summary["resolved"]
    version_id = loaded.as_of(S + "1", "2026-06-01")["version"]["id"]
    assert all(r["resolves"] in (True, False, None) for r in citations.internal_for_version(loaded, version_id))


def test_a_shortened_designator_is_read_against_the_one_before_it(loaded, monkeypatch):
    def paths(text):
        return ["".join(f"({d})" for d in r["paragraph_path"]) for r in citations.internal(text)]
    assert paths("paragraphs (c)(1) through (4) of this section") == ["(c)(1)", "(c)(4)"]
    assert paths("paragraphs (c)(5)(i) through (v) of this section") == ["(c)(5)(i)", "(c)(5)(v)"]
    assert paths("paragraphs (c)(1)(i) and (iv) of this section") == ["(c)(1)(i)", "(c)(1)(iv)"]
    assert paths("paragraphs (c)(2)(i)(B) through (D) and (c)(2)(ii), (iv), (vii), and (viii) of this section") == [
        "(c)(2)(i)(B)", "(c)(2)(i)(D)", "(c)(2)(ii)", "(c)(2)(iv)", "(c)(2)(vii)", "(c)(2)(viii)"]
    assert paths("paragraphs (a)(1)(i)(A)(1) and (2) of this section") == ["(a)(1)(i)(A)(1)", "(a)(1)(i)(A)(2)"]
    # top-level designators, and ones that fit no level of the one before, stay as written
    assert paths("paragraphs (a), (b)(2) and (d) of this section") == ["(a)", "(b)(2)", "(d)"]
    assert paths("paragraphs (h) and (i) of this section") == ["(h)", "(i)"]
    assert paths("paragraphs (a) and (1) of this section") == ["(a)", "(1)"]
    # a new run starts afresh
    assert paths("paragraph (c)(1) of this section and paragraph (2) of this section") == ["(c)(1)", "(2)"]
    ref = citations.internal("paragraphs (c)(1) through (4) of this section")[1]
    assert (ref["written_path"], ref["completed"], ref["raw"]) == (["4"], True, "(4)")

    # "(b)(1)(i) and (v)" may mean the top-level (v): when only that reading exists in the parse, it is used
    version_id = loaded.as_of(S + "3", "2026-06-01")["version"]["id"]
    real = loaded.get_version

    def with_top_level_v(vid):
        version = real(vid)
        if vid == version_id:
            version["paragraphs"] = [{"path": ["b", "1", "i"], "text": "x"}, {"path": ["v"], "text": "y"}]
            version["text"] = "under paragraphs (b)(1)(i) and (v) of this section"
            version["hierarchy_reliable"] = True
        return version
    monkeypatch.setattr(loaded, "get_version", with_top_level_v)
    second = citations.internal_for_version(loaded, version_id)[1]
    assert (second["paragraph_path"], second["completed"], second["resolves"]) == (["v"], False, True)


def test_an_internal_reference_to_a_missing_paragraph_is_reported_not_hidden(loaded, monkeypatch):
    version_id = loaded.as_of(S + "3", "2026-06-01")["version"]["id"]
    real = loaded.get_version

    def with_reference(vid):
        version = real(vid)
        if vid == version_id:
            version["text"] += " See paragraph (z)(9) of this section."
        return version
    monkeypatch.setattr(loaded, "get_version", with_reference)
    missing = [r for r in citations.internal_for_version(loaded, version_id) if r["paragraph_path"] == ["z", "9"]]
    assert missing and missing[0]["resolves"] is False and missing[0]["paragraph_id"] == S + "3/z/9"
    assert any(u["paragraph_id"] == S + "3/z/9" for u in citations.internal_summary(loaded)["unresolved"])

    def container_only(vid):
        version = real(vid)
        if vid == version_id:
            version["paragraphs"] = [dict(p, path=["q"] + p["path"]) for p in version["paragraphs"] if p.get("path")]
            version["text"] += " See paragraph (q) of this section and paragraph (r) of this section."
        return version
    monkeypatch.setattr(loaded, "get_version", container_only)
    found = {tuple(r["paragraph_path"]): r for r in citations.internal_for_version(loaded, version_id)}
    assert (found[("q",)]["resolves"], found[("q",)]["resolves_as"]) == (True, "container")     # "(q)(1) ..." with no bare (q)
    assert (found[("r",)]["resolves"], found[("r",)]["resolves_as"]) == (False, None)

    def unreliable(vid):
        version = with_reference(vid)
        version["hierarchy_reliable"] = False
        return version
    monkeypatch.setattr(loaded, "get_version", unreliable)
    assert all(r["resolves"] is None for r in citations.internal_for_version(loaded, version_id))


# -- API authentication ---------------------------------------------------------------
@pytest.fixture
def served(tmp_path):
    pilot.run(tmp_path, validate=False)
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        search.build(store, tmp_path / "search.sqlite")
    return tmp_path


def running(workdir, tokens=None):
    server = api.serve(workdir, "127.0.0.1", 0, tokens)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


def get(url, token=None, headers=None):
    request = urllib.request.Request(url, headers=dict(headers or {}, **({"Authorization": f"Bearer {token}"} if token else {})))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, json.loads(response.read()), response.headers
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read()), exc.headers


@pytest.mark.parametrize("tokens", [
    {}, {"admin": "a" * 40}, {"reader": "short"}, {"reader": " " + "a" * 40}, {"reader": "a" * 40, "reviewer": "a" * 40},
    {"reader": None},
])
def test_weak_or_ambiguous_tokens_are_refused(tokens):
    with pytest.raises(ValueError):
        api.Tokens(tokens)


def test_tokens_map_to_roles_and_nothing_else_matches():
    tokens = api.Tokens({"reader": READER, "reviewer": REVIEWER})
    assert tokens.role_for(f"Bearer {READER}") == "reader" and tokens.role_for(f"bearer {REVIEWER}") == "reviewer"
    for bad in (None, "", READER, f"Basic {READER}", "Bearer ", f"Bearer {READER}x", f"Bearer {READER[:-1]}"):
        assert tokens.role_for(bad) is None
    assert READER not in repr(vars(tokens))                      # only digests are kept


def test_tokens_come_from_the_environment_or_a_private_file(tmp_path):
    assert api.Tokens.from_environment(env={}) is None
    assert api.Tokens.from_environment(env={"REGKG_API_READER_TOKEN": READER}).role_for(f"Bearer {READER}") == "reader"
    path = tmp_path / "tokens.json"
    path.write_text(json.dumps({"reader": READER, "reviewer": REVIEWER}))
    os.chmod(path, 0o644)
    if os.name == "posix":
        with pytest.raises(ValueError, match="readable by other users"):
            api.Tokens.from_environment(token_file=path)
    os.chmod(path, 0o600)
    assert api.Tokens.from_environment(token_file=path).role_for(f"Bearer {REVIEWER}") == "reviewer"


def test_no_tokens_means_loopback_only(served):
    for host in ("0.0.0.0", "192.0.2.10", "example.test", "::"):
        with pytest.raises(ValueError, match="non-loopback"):
            api.serve(served, host, 0)
    assert all(api.is_loopback(h) for h in ("127.0.0.1", "localhost", "::1", "[::1]", "127.8.8.8"))
    assert main(["--workdir", str(served), "serve", "--host", "0.0.0.0", "--port", "0"]) == 2


def test_open_mode_rejects_requests_addressed_to_another_host(served):
    server, thread, base = running(served)
    try:
        assert get(base + "/v1/provisions")[0] == 200
        status, body, _ = get(base + "/v1/provisions", headers={"Host": "attacker.test"})
        assert status == 403 and "loopback" in body["error"]
        assert get(base + "/v1/review/queue")[0] == 404                  # the queue does not exist without a reviewer
    finally:
        server.shutdown(), server.server_close(), thread.join(timeout=5)


def test_token_mode_requires_a_token_and_only_a_reviewer_sees_the_queue(served):
    server, thread, base = running(served, api.Tokens({"reader": READER, "reviewer": REVIEWER}))
    with CanonicalStore(served / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        queued, approved = {a["id"] for a in workflow.queue()}, {a["id"] for a in workflow.approved()}
    try:
        assert get(base + "/health")[0] == 200
        for path in ("/v1/provisions", "/v1/assertions/approved", "/v1/review/queue", "/v1/nothing"):
            status, body, headers = get(base + path)
            assert status == 401 and headers["WWW-Authenticate"].startswith("Bearer") and "data" not in body
            assert get(base + path, token="x" * 40)[0] == 401
        assert get(base + "/v1/provisions", token=READER)[0] == 200
        assert {a["id"] for a in get(base + "/v1/assertions/approved", token=READER)[1]["data"]} == approved
        assert get(base + "/v1/review/queue", token=READER)[0] == 404
        status, body, _ = get(base + "/v1/review/queue", token=REVIEWER)
        assert status == 200 and body["data"]["review_state"] == "unapproved" and "UNAPPROVED" in body["data"]["notice"]
        assert {a["id"] for a in body["data"]["items"]} == queued and queued and not queued & approved
        assert {a["id"] for a in get(base + "/v1/assertions/approved", token=REVIEWER)[1]["data"]} == approved
        request = urllib.request.Request(base + "/v1/review/queue", data=b"{}", method="POST",
                                         headers={"Authorization": f"Bearer {REVIEWER}"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10)
        assert refused.value.code == 405                                  # a reviewer token still cannot write
    finally:
        server.shutdown(), server.server_close(), thread.join(timeout=5)


def test_the_queue_is_out_of_reach_for_every_role_but_reviewer(served):
    assert api.handle(served, "/v1/review/queue", {}, role="reviewer")["items"]
    for role in ("reader",):
        with pytest.raises(api.ApiError) as err:
            api.handle(served, "/v1/review/queue", {}, role=role)
        assert err.value.status == 404
    with pytest.raises(api.ApiError) as err:
        api.handle(served, "/v1/provisions", {}, role="anonymous")
    assert err.value.status == 403


# -- explorer -------------------------------------------------------------------------
def test_explorer_is_deterministic_and_shows_approved_assertions_only(served, tmp_path):
    with CanonicalStore(served / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        first = explorer.build(store, workflow, tmp_path / "a.html")
        explorer.build(store, workflow, tmp_path / "b.html")
        data = explorer.collect(store, workflow)
        approved, queued = workflow.approved(), workflow.queue()
    page = (tmp_path / "a.html").read_text(encoding="utf-8")
    assert page == (tmp_path / "b.html").read_text(encoding="utf-8")
    assert first["approved_assertions"] == len(approved) == 3 and first["unapproved_assertions"] == len(queued) == 3
    assert all(a["id"] in page for a in approved)
    for item in queued:                                       # counted, never shown
        assert item["id"] not in page and json.dumps(item["object"])[1:-1] not in page
    sections = {s["id"]: s for p in data["parts"] for s in p["sections"]}
    assert sections[S + "1"]["unapproved_assertion_count"] == 1 and len(sections[S + "1"]["approved_assertions"]) == 1
    assert any(a["stale_grounding"] for a in sections[S + "3"]["approved_assertions"])
    ours = explorer.without_app(page)                         # the page without the bundled script (React and our components)
    assert len(ours) < len(page) and "__APP__" not in page
    assert "not effective dates" in ours and "http://" not in ours and "https://" not in ours
    assert "default-src 'none'" in page and "innerHTML" not in ours


def test_explorer_follows_the_observed_history(loaded, workflow):
    data = explorer.collect(loaded, workflow)
    sections = {s["id"]: s for s in data["parts"][0]["sections"]}
    changed = sections[S + "3"]
    assert len(changed["versions"]) >= 2 and changed["versions"][0]["diff_from_previous"] is None
    diff = changed["versions"][1]["diff_from_previous"]
    assert {tag for tag, _ in diff} >= {"+", "-"} and all(tag in " +-" for tag, _ in diff)
    for section in sections.values():
        for version in section["versions"]:
            assert loaded.get_version(version["id"])["text"] == version["text"]
        if not section["shown_in_latest_snapshot"]:
            assert section["cites"] == []
    assert any(not s["shown_in_latest_snapshot"] for s in sections.values())
    assert all(c["target_id"] != s["id"] for s in sections.values() for c in s["cites"])


def test_hostile_text_cannot_leave_the_data_block():
    hostile = {"text": "</script><script>alert(1)</script><!-- &   <img src=x onerror=alert(1)>"}
    embedded = explorer.embed(hostile)
    assert "<" not in embedded and ">" not in embedded and "&" not in embedded and " " not in embedded
    assert json.loads(embedded) == hostile
    assert explorer.TEMPLATE.count("__DATA__") == 1


def test_the_page_keeps_its_safety_properties_and_its_standing_statements():
    # what this project writes: the shell and the components. React itself is bundled beside them; the page's
    # policy (default-src 'none') is what keeps the whole script from loading anything.
    page = explorer.TEMPLATE + UI_SOURCE
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "http://", "https://",
                      "<link", "<img", "<iframe", "@import", "url(", "fetch(", "XMLHttpRequest", "dangerouslySetInnerHTML",
                      "WebSocket", "sendBeacon", "import("):
        assert forbidden not in page, forbidden
    imports = re.findall(r'^import .* from "([^"]+)";$', UI_SOURCE, re.M)
    assert sorted(imports) == ["react", "react-dom", "react-dom/client"]          # nothing else is bundled
    assert explorer.TEMPLATE.count("<script") == 2 and "default-src 'none'" in page          # the data block and one script
    assert "<script" not in UI_SOURCE
    for statement in ("These are observation dates, not effective dates.", "Effective date: unknown (not sourced)",
                      "Unreviewed candidates are not shown on this page.", "It loads nothing from the network."):
        assert statement in page, statement
    # a version is addressed by its position: the same text can be observed again, so an ID can occur twice in a section
    assert "v.id === state.version" not in page and 'go(s.id, i + 1, state.tab)' in page
    assert "It loads nothing from the network." in UI_SOURCE and "needs JavaScript" in explorer.TEMPLATE


def test_commands_build_the_explorer_and_check_references(served, capsys):
    assert main(["--workdir", str(served), "build-explorer"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["contains_provision_text"] and (served / "explorer.html").exists() and out["sections"] == 6
    assert main(["--workdir", str(served), "check-references"]) == 0
    assert json.loads(capsys.readouterr().out)["unresolved"] == []


def test_the_parts_are_grouped_by_title_from_the_citation_alone():
    page = explorer.TEMPLATE + UI_SOURCE
    assert 'const titleOf = c => { const m = /^([0-9]+) CFR/.exec(c || "");' in page      # no title name is invented
    assert "aside:not(.open) > :not(.listtoggle) { display:none; }" in page.split("@media (max-width: 860px)", 1)[1]
    for statement in ("not an official edition of the Code of Federal Regulations", "Nothing reviewed yet",
                      "Unreviewed candidates are counted and never shown."):
        assert statement in page, statement


def test_on_a_narrow_screen_the_search_box_takes_its_own_row():
    narrow = explorer.TEMPLATE.split("@media (max-width: 860px)", 1)[1].split("@media print", 1)[0]
    assert ".top { flex-wrap:wrap;" in narrow and ".search { order:5; flex:1 0 100%; max-width:none;" in narrow


def test_the_page_filter_is_widened_across_script_marks_and_leaves_the_text_alone():
    script = UI_SOURCE.split("function widened(q)", 1)[1].split("function matches(state)", 1)[0]
    # only where a letter meets a digit, and only by allowing the marks the parser writes
    assert "(LETTER.test(a) && DIGIT.test(b)) || (DIGIT.test(a) && LETTER.test(b))" in script
    assert r'source += "\\}?[_^]?\\{?"' in script
    assert "joins ? new RegExp(source" in script                  # a plain query stays a plain substring match
    assert "text.slice(hit[0], hit[1])" in script                 # what is shown is the stored text, marks included
    assert ".replace(/[_^{}]" not in UI_SOURCE            # nothing strips the marks from the text


def test_the_page_asks_not_to_be_indexed():
    # unreviewed material: wherever the page is put, it says so to crawlers itself
    assert explorer.TEMPLATE.count('<meta name="robots" content="noindex, nofollow">') == 1
