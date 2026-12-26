"""Wave 184: explain-command parity composition."""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.explain_command import (explain_is_write,
                                            explain_query,
                                            format_explain_query)

TAR_ROFF = """\\
.TH TAR 1
.SH NAME
tar \\- an archiving utility
.SH OPTIONS
.TP
\\fB\\-c\\fR, \\fB\\-\\-create\\fR
Create a new archive.
.TP
\\fB\\-z\\fR, \\fB\\-\\-gzip\\fR
Filter the archive through gzip.
.TP
\\fB\\-f\\fR, \\fB\\-\\-file\\fR=\\fIARCHIVE\\fR
Use archive file or device ARCHIVE.
"""


def _man_root(tmp_path: Path) -> str:
    section = tmp_path / "man" / "man1"
    section.mkdir(parents=True)
    with gzip.open(section / "tar.1.gz", "wt",
                   encoding="utf-8") as fh:
        fh.write(TAR_ROFF)
    return str(tmp_path / "man")


def test_catalogue_status_paged_reads_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 8, 3):
        out = explain_query("actions", limit=3, offset=offset,
                            home=home)
        assert out["ok"] and out["total"] == 8
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 8
    assert out["post_only"] == ["explain", "ingest",
                                "explain_and_run"]
    assert explain_is_write("run") and explain_is_write("rebuild")
    assert not explain_is_write("show")
    status = explain_query("status", home=home)
    assert status["corpus_present"] is False
    assert status["pages"] == 0 and status["explanations"] == 0
    assert explain_query("list", home=home)["total"] == 0
    assert not (tmp_path / "home").exists()  # reads touch nothing
    assert "Provenance:" in format_explain_query(status)
    bad = explain_query("explode", home=home)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("explain", {"command": "tar -c", "limit": True}),
        ("explain", {"command": "tar -c", "offset": -1}),
        ("explain", {"command": 42}),
        ("explain", {"command": "  "}),
        ("explain", {"command": "x" * 4001}),
        ("explain", {"command": "tar", "force": "yes"}),
        ("explain_and_run", {"command": "tar",
                             "timeout": math.nan}),
        ("explain_and_run", {"command": "tar", "timeout": True}),
        ("explain_and_run", {"command": "tar", "timeout": -5}),
        ("show", {}),
        ("ingest", {"man_roots": [42]}),
        ("ingest", {"man_roots": 42}),
        (42, {}),
    ]
    for action, kw in cases:
        out = explain_query(action, home=home, **kw)
        assert not out["ok"], (action, kw)
        assert out["error_kind"] == "bad_input", (action, kw)
    missing = explain_query(
        "ingest", man_roots="/no/such/man/root", home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert not (tmp_path / "home").exists()


def test_ingest_explain_grounded_and_paged(tmp_path):
    home = str(tmp_path / "home")
    root = _man_root(tmp_path)
    ingested = explain_query("ingest", man_roots=root, home=home)
    assert ingested["ok"] and ingested["pages"] == 1
    assert ingested["missing_roots"] == []
    again = explain_query("ingest", man_roots=[root, root],
                          home=home)
    assert again["ok"] and again["skipped"] == 1  # deduped roots
    out = explain_query("explain", command="tar -czf a.tgz dir",
                        home=home, limit=2, offset=0)
    assert out["ok"] and out["unknown_count"] == 0
    assert out["grounded_count"] >= 4
    assert out["total"] > 2 and out["has_more"] is True
    assert out["sources"] == ["man"]
    rest = explain_query("explain", command="tar -czf a.tgz dir",
                         home=home, limit=100, offset=2)
    tokens = [f["token"] for f in out["fragments"]]
    tokens += [f["token"] for f in rest["fragments"]]
    assert tokens[:4] == ["tar", "-c", "-z", "-f"]
    assert "Create a new archive" in out["reply"]
    assert "Create a new archive" in format_explain_query(
        explain_query("explain", command="tar -c", home=home))
    status = explain_query("status", home=home)
    assert status["corpus_present"] is True
    assert status["pages"] == 1 and status["explanations"] == 3


def test_unknown_marked_never_guessed_and_rungs_named(tmp_path):
    home = str(tmp_path / "home")
    out = explain_query("explain", command="frobnicate --wiggle",
                        home=home, auto_ingest=False)
    assert out["ok"] and out["unknown_count"] == 2
    assert out["rungs_available"] == {
        "man": True, "help": False, "tldr": False,
        "llm_summary": False}
    text = format_explain_query(out)
    assert "no documentation on this host" in text
    helped = explain_query(
        "explain", command="frobnicate --wiggle", home=home,
        auto_ingest=False,
        help_fetcher=lambda name: (
            "Usage: frobnicate [OPTION]\n"
            "  --wiggle  Wiggle the widget.\n"))
    assert helped["ok"] and helped["sources"] == ["help"]
    assert "Wiggle the widget" in helped["reply"]


def test_list_show_prefix_ambiguous_and_not_found(tmp_path):
    home = str(tmp_path / "home")
    first = explain_query("explain", command="tar -c", home=home,
                          auto_ingest=False)
    second = explain_query("explain", command="grep -r x .",
                           home=home, auto_ingest=False)
    listed = explain_query("list", home=home, limit=1)
    assert listed["total"] == 2 and listed["has_more"] is True
    filtered = explain_query("list", query="grep", home=home)
    assert filtered["total"] == 1
    assert filtered["explanations"][0]["explanation_id"] == \
        second["explanation_id"]
    shown = explain_query(
        "show", explanation_id=first["explanation_id"][:6],
        home=home)
    assert shown["ok"] and shown["command"] == "tar -c"
    assert shown["total"] == len(shown["fragments"])
    missing = explain_query("show", explanation_id="zzzzzz",
                            home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    # Ambiguous prefix: seed two ids sharing a prefix in the store.
    store_path = Path(home) / "data" / "explanations.json"
    data = json.loads(store_path.read_text(encoding="utf-8"))
    for suffix in ("aaaaaa", "aaaaab"):
        data["explanations"][suffix] = {
            "explanation_id": suffix, "command": "tar",
            "fragments": [], "created_at": "2026-01-01T00:00:00"}
    store_path.write_text(json.dumps(data), encoding="utf-8")
    ambiguous = explain_query("show", explanation_id="aaaaa",
                              home=home)
    assert not ambiguous["ok"]
    assert ambiguous["error_kind"] == "refused"
    assert sorted(ambiguous["matches"]) == ["aaaaaa", "aaaaab"]
    exact = explain_query("show", explanation_id="aaaaaa",
                          home=home)
    assert exact["ok"]


def test_explain_and_run_runner_honesty(tmp_path):
    home = str(tmp_path / "home")
    no_runner = explain_query(
        "explain_and_run", command="tar -c", home=home,
        auto_ingest=False)
    assert no_runner["ok"] and no_runner["run"] is None
    assert no_runner["run_status"] == "unavailable"
    assert "nothing was run" in no_runner["run_error"]
    calls = []

    def runner(command, timeout=0):
        calls.append((command, timeout))
        return {"exit_code": 0, "stdout": "ran\n", "stderr": ""}

    ran = explain_query("explain_and_run", command="tar -c",
                        home=home, auto_ingest=False,
                        runner=runner, timeout=5)
    assert ran["ok"] and ran["run"]["exit_code"] == 0
    assert calls == [("tar -c", 5.0)]
    assert "Ran in sandbox: exit 0" in format_explain_query(ran)
    refused = explain_query(
        "explain_and_run", command="tar -c", home=home,
        auto_ingest=False, runner=lambda c, timeout=0: None)
    assert refused["run"] is None
    assert refused["run_status"] == "refused"
    # A bad command never reaches the runner.
    calls.clear()
    bad = explain_query("explain_and_run", command=" ", home=home,
                        runner=runner)
    assert not bad["ok"] and calls == []


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_explain_command(
        request("GET", {"action": "status"}))
    assert status == 200
    assert json.loads(payload)["corpus_present"] is False
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_explain_command(
            request("GET", {"action": "explain",
                            "command": "tar -c"}))
    assert exc.value.status == 400
    assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError):
        endpoints.h_devon_explain_command(
            request("POST", body={"action": "explain",
                                  "command": "tar -c",
                                  "limit": True}))
    root = _man_root(tmp_path)
    status, _ctype, payload = endpoints.h_devon_explain_command(
        request("POST", body={"action": "ingest",
                              "man_roots": root}))
    assert status == 200 and json.loads(payload)["pages"] == 1
    status, _ctype, payload = endpoints.h_devon_explain_command(
        request("POST", body={"action": "explain",
                              "command": "tar -czf a.tgz dir"}))
    out = json.loads(payload)
    assert status == 200 and out["unknown_count"] == 0
    assert "Create a new archive" in out["reply"]
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_explain_command(
            request("GET", {"action": "show",
                            "explanation_id": "zzzzzz"}))
    assert exc.value.status == 404
