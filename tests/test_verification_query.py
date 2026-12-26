"""Wave 189: verification parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.verification import (
    format_verification_query,
    main,
    register,
    verification_is_write,
    verification_query,
)
from nomorals.verification import matrix as organ


def test_paged_reads_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 19, 5):
        out = verification_query("actions", limit=5, offset=offset,
                                 home=home)
        assert out["ok"] and out["total"] == 19
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 19
    assert out["post_only"] == ["diff", "record", "compact",
                                "import"]
    assert verification_is_write("record")
    assert verification_is_write("compact")
    assert verification_is_write("import")
    assert verification_is_write("diff")
    assert not verification_is_write("gaps")

    status = verification_query("status", home=home)
    assert status["ledger_present"] is False
    assert status["summary"]["total"] > 0
    assert "no ledger yet" in status["note"]
    assert status["domains"] == ["llm", "voice", "media",
                                 "bridge", "tools"]

    summary = verification_query("summary", home=home)
    assert summary["ok"]
    assert [d["id"] for d in summary["departments"]] == [
        "intake", "records", "evidence_qa", "direction"]
    assert len(summary["pipeline"]) == 5
    assert "Verification studio" in summary["reply"]
    json.dumps(summary)

    domains, offset = [], 0
    while True:
        page = verification_query("domains", limit=2,
                                  offset=offset, home=home)
        assert page["ok"] and page["total"] == 5
        domains += [r["domain"] for r in page["domains"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert domains == ["llm", "voice", "media", "bridge", "tools"]
    llm_domain = verification_query("domains", query="llm",
                                    home=home)["domains"][0]
    assert llm_domain["total"] > 0 and llm_domain["risk"]
    assert llm_domain["weight"] == 3

    rows, offset = [], 0
    while True:
        page = verification_query("list", domain="LLM", limit=5,
                                  offset=offset, home=home)
        assert page["ok"]
        rows += [r["name"] for r in page["rows"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert len(rows) == len(set(rows)) == page["total"]
    assert "groq" in rows
    docs = verification_query("list", status="DOCS_VERIFIED",
                              home=home)
    assert docs["ok"] and docs["total"] >= 1
    assert all(r["status"] == "docs_verified"
               for r in docs["rows"])

    domain = verification_query("domain", domain="llm", limit=3,
                                home=home)
    assert domain["ok"] and domain["count"] == 3
    assert domain["has_more"] is True
    assert "evidence:" in domain["reply"]
    missing = verification_query("domain", domain="nope189",
                                 home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"

    row = verification_query("row", name="groq", home=home)
    assert row["ok"] and row["row"]["status"] == "verified_live"
    assert row["row"]["last_verified"] == "2026-11-04"
    assert "STATUS.md" in row["row"]["evidence"]
    unknown = verification_query("row", name="nope189", home=home)
    assert not unknown["ok"]
    assert unknown["error_kind"] == "not_found"
    assert "nothing invented" in unknown["error"]

    gaps = verification_query("gaps", limit=3, home=home)
    assert gaps["ok"] and gaps["count"] == 3
    assert gaps["gaps"][0]["rank"] == 1
    assert all(g["gap_reason"] for g in gaps["gaps"])
    assert "verify:" in gaps["reply"]

    report = verification_query("report", format="markdown",
                                domain="llm", limit=2, home=home)
    assert report["ok"] and report["count"] == 2
    assert "| Domain | Capability |" in report["report"]
    csv_report = verification_query("report", format="csv",
                                    limit=1, home=home)
    assert csv_report["report"].startswith("domain,name")
    human = verification_query("report", home=home)
    assert "Capability verification matrix" in human["report"]

    qa = verification_query("qa", home=home)
    assert qa["ok"] and qa["qa"]["checked"] == \
        status["summary"]["total"]
    departments = verification_query("departments", limit=2,
                                     home=home)
    assert departments["total"] == 4
    assert departments["count"] == 2
    for action in ("history", "stats", "export"):
        out = verification_query(action, home=home)
        assert out["ok"], action
    assert not (tmp_path / "home").exists()  # reads touch nothing


def test_record_history_export_import_compact_diff(tmp_path):
    home = str(tmp_path / "home")
    refused = verification_query(
        "record", name="deepseek", domain="llm",
        status="verified_live", result="failed",
        evidence="call returned 401", home=home)
    assert not refused["ok"]
    assert not (tmp_path / "home").exists()

    recorded = verification_query(
        "record", name="deepseek", domain="LLM",
        status="verified_live", result="passed",
        evidence="one real chat call returned content",
        recorded_by="wave189", home=home)
    assert recorded["ok"]
    assert recorded["row"]["status"] == "verified_live"
    assert recorded["row"]["origin"] == "ledger"
    assert recorded["row"]["extra"]["seed_status"] == "unverified"
    assert Path(recorded["ledger_path"]).is_file()

    verification_query(
        "record", name="deepseek", domain="llm",
        status="verified_live", result="passed",
        evidence="second real call also returned content",
        home=home)
    history = verification_query("history", name="deepseek",
                                 domain="LLM", limit=1, home=home)
    assert history["ok"] and history["total"] == 2
    assert history["count"] == 1 and history["has_more"] is True
    rest = verification_query("history", query="second real",
                              home=home)
    assert rest["total"] == 1
    stats = verification_query("stats", home=home)
    assert stats["stats"]["entries"] == 2
    assert stats["stats"]["capabilities"] == 1

    exported = verification_query("export", limit=100, home=home)
    assert exported["ok"] and exported["total"] == 2
    other = str(tmp_path / "other")
    imported = verification_query(
        "import", bundle=exported["bundle"], home=other)
    assert imported["ok"] and imported["imported"]["added"] == 2
    again = verification_query(
        "import", bundle=exported["bundle"], home=other)
    assert again["imported"]["added"] == 0  # deduped
    row = verification_query("row", name="deepseek", home=other)
    assert row["row"]["status"] == "verified_live"

    compacted = verification_query("compact", home=home)
    assert compacted["ok"]
    assert compacted["compacted"]["before"] == 2
    assert compacted["compacted"]["after"] == 1
    assert Path(compacted["compacted"]["backup"]).is_file()
    history = verification_query("history", home=home)
    assert history["total"] == 1
    assert "second real" in history["entries"][0]["evidence"]

    before = {"rows": [
        {"domain": "llm", "name": "a", "status": "unknown",
         "evidence": "old"},
        {"domain": "llm", "name": "gone", "status": "unknown",
         "evidence": "x"}]}
    after = {"rows": [
        {"domain": "llm", "name": "a", "status": "verified_live",
         "evidence": "new"},
        {"domain": "llm", "name": "new", "status": "unknown",
         "evidence": "y"}]}
    diff = verification_query("diff", before=before, after=after,
                              home=home)
    assert diff["ok"]
    assert diff["transitions"][0]["now"] == "verified_live"
    assert diff["added"][0]["name"] == "new"
    assert diff["removed"][0]["name"] == "gone"
    assert "1 status transition" in diff["reply"]

    # A registered owner domain is a real domain on every action.
    organ.register_domain(
        "wave189dom",
        lambda root: [organ.Row("thing189", "wave189dom",
                                "unknown", "seeded by owner")],
        risk="test risk", weight=2)
    try:
        domain = verification_query("domain", domain="wave189dom",
                                    home=home)
        assert domain["ok"] and domain["total"] == 1
        rec = verification_query(
            "record", name="thing189", domain="wave189dom",
            status="docs_verified", result="passed",
            evidence="read the docs end to end", home=home)
        assert rec["ok"]
        assert rec["row"]["status"] == "docs_verified"
        domains = verification_query("domains", query="wave189",
                                     home=home)
        assert domains["domains"][0]["weight"] == 2
    finally:
        organ.unregister_domain("wave189dom")
        organ.clear_seed_cache()


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        (123, {}),
        ("bogus", {}),
        ("list", {"limit": True}),
        ("list", {"limit": 1.5}),
        ("list", {"limit": 0}),
        ("list", {"offset": -1}),
        ("list", {"status": "probably_fine"}),
        ("list", {"domain": 123}),
        ("list", {"stale_only": "yes"}),
        ("gaps", {"include_stale": "yes"}),
        ("domain", {}),
        ("row", {}),
        ("report", {"format": "pdf"}),
        ("record", {"name": "x"}),
        ("record", {"name": "x", "domain": "nope189",
                    "status": "unknown", "result": "failed",
                    "evidence": "ran it"}),
        ("record", {"name": 123, "domain": "llm",
                    "status": "unknown", "result": "failed",
                    "evidence": "ran it"}),
        ("record", {"name": "x", "domain": "llm",
                    "status": "verified_live", "result": "passed",
                    "evidence": "  "}),
        ("record", {"name": "x", "domain": "llm",
                    "status": "unknown", "result": "maybe",
                    "evidence": "ran it"}),
        ("record", {"name": "x", "domain": "llm",
                    "status": "unknown", "result": "failed",
                    "evidence": "ran it", "when": "2999-01-01"}),
        ("record", {"name": "x", "domain": "llm",
                    "status": "unknown", "result": "failed",
                    "evidence": "ran it", "when": "not-a-date"}),
        ("import", {}),
        ("import", {"bundle": {"entries": "nope"}}),
        ("import", {"bundle": {"schema": True, "entries": []}}),
        ("import", {"bundle": {"schema": 99, "entries": []}}),
        ("import", {"bundle": {"entries": []},
                    "replace": "yes"}),
        ("diff", {"before": {"rows": []}}),
        ("diff", {"before": [], "after": {}}),
        ("status", {"home": 123}),
    ]
    for action, kwargs in cases:
        kwargs.setdefault("home", home)
        out = verification_query(action, **kwargs)
        assert not out["ok"], (action, kwargs, out)
        assert out["error_kind"] == "bad_input", (action, kwargs)
    assert not (tmp_path / "home").exists()


def test_corrupt_ledger_and_sibling_root_fixes(tmp_path):
    home = tmp_path / "home"
    path = organ.ledger_path(home)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    status = verification_query("status", home=str(home))
    assert status["ok"]  # seeded rows still answer, error named
    assert "LEDGER ERROR" in status["note"]
    for action, kwargs in (
            ("history", {}), ("stats", {}), ("export", {}),
            ("compact", {}),
            ("record", {"name": "deepseek", "domain": "llm",
                        "status": "verified_live",
                        "result": "passed", "evidence": "ran it"}),
            ("import", {"bundle": {"entries": []}})):
        out = verification_query(action, home=str(home), **kwargs)
        assert not out["ok"], action
        assert out["error_kind"] == "refused", action
    # The corrupt file was never emptied or appended over.
    assert path.read_text(encoding="utf-8") == "{not json"

    # Empty home is "not given" (NM_HOME), never the cwd.
    assert organ.ledger_path("").name == "ledger.json"
    assert not str(organ.ledger_path("  ")).startswith(
        "verification/")
    with pytest.raises(ValueError):
        organ.ledger_path(123)  # type: ignore[arg-type]
    # A negative/future schema is refused, not read as empty.
    neg = tmp_path / "neg"
    neg_path = organ.ledger_path(neg)
    neg_path.parent.mkdir(parents=True)
    neg_path.write_text(json.dumps({"version": -1, "entries": []}),
                        encoding="utf-8")
    entries, error = organ.load_ledger(neg)
    assert entries == [] and error

    # Import cannot launder a verified mark past the record gate.
    other = tmp_path / "other"
    bundle = {"schema": 2, "entries": [
        {"name": "x", "domain": "llm", "status": "verified_live"},
        {"name": "y", "domain": "llm", "status": "verified_live",
         "result": "failed", "evidence": "401"},
        {"name": 123, "domain": "llm", "status": "unknown",
         "result": "failed", "evidence": "ran it"},
        {"name": "z", "domain": "LLM", "status": "UNVERIFIED",
         "result": "failed", "evidence": "ran it, failed",
         "recorded_at": "2999-01-01"},
        {"name": "ok", "domain": "LLM", "status": "UNVERIFIED",
         "result": "failed", "evidence": "ran it, failed"}]}
    imported = verification_query("import", bundle=bundle,
                                  home=str(other))
    assert imported["ok"]
    assert imported["imported"]["added"] == 1
    assert imported["imported"]["malformed"] == 4
    history = verification_query("history", domain="llm",
                                 home=str(other))
    assert history["total"] == 1
    assert history["entries"][0]["name"] == "ok"
    assert history["entries"][0]["domain"] == "llm"

    # Organ surfaces refuse garbage types instead of crashing.
    with pytest.raises(ValueError):
        organ.diff_matrices([], {})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        organ.query_rows([], text=123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        organ.record_verification(123, "llm", "unknown", "e",  # type: ignore[arg-type]
                                  result="failed", home=other)
    assert organ.domain_weight(" LLM ") == 3
    assert organ.domain_weight(123) == 0  # type: ignore[arg-type]
    md = organ.render_markdown({"rows": [
        {"domain": "llm", "name": "a|b\nc",
         "status": "unknown", "last_verified": ""}]})
    assert "a\\|b c" in md
    assert organ.render_human({"summary": {
        "weakest_domains": [{"domain": "llm"}]}})
    assert organ.render_markdown(None)  # type: ignore[arg-type]


def test_format_plain_words_parity(tmp_path):
    home = str(tmp_path / "home")
    status_text = format_verification_query(
        verification_query("status", limit=3, home=home))
    assert "Verification actions:" in status_text
    assert "…more — ask for the next page." in status_text
    assert "seeded statuses — no ledger yet" in status_text
    assert "Provenance:" in status_text
    full = format_verification_query(
        verification_query("actions", limit=100, home=home))
    assert "record (POST-only)" in full
    assert "import (POST-only)" in full
    row_text = format_verification_query(
        verification_query("row", name="groq", home=home))
    assert "[llm] groq — verified_live" in row_text
    assert "evidence:" in row_text
    gaps_text = format_verification_query(
        verification_query("gaps", limit=2, home=home))
    assert "Verification gaps (2, worst first):" in gaps_text
    error_text = format_verification_query(
        verification_query("row", name="nope189", home=home))
    assert error_text.startswith("Verification:")
    assert "nothing invented" in error_text
    assert format_verification_query({}) == "Verification: failed"
    assert format_verification_query(None) == \
        "Verification: failed"


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_verification(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["ledger_present"] is False
    assert out["summary"]["total"] > 0
    status, _ctype, payload = endpoints.h_devon_verification(
        request("GET", {"action": "row", "name": "groq"}))
    out = json.loads(payload)
    assert status == 200
    assert out["row"]["status"] == "verified_live"
    status, _ctype, payload = endpoints.h_devon_verification(
        request("GET", {"action": "list", "domain": "llm",
                        "limit": "2", "offset": "2"}))
    out = json.loads(payload)
    assert status == 200 and out["count"] == 2
    assert out["has_more"] is True
    assert not (tmp_path / "home").exists()  # GET created nothing

    for action in ("record", "compact", "import", "diff"):
        with pytest.raises(HttpError) as exc:
            endpoints.h_devon_verification(
                request("GET", {"action": action,
                                "evidence": "secret-ish text"}))
        assert exc.value.status == 400
        assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_verification(
            request("GET", {"action": "row", "name": "nope189"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_verification(
            request("GET", {"action": "list",
                            "status": "probably_fine"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_verification(
            request("POST", body={
                "action": "record", "name": "deepseek",
                "domain": "llm", "status": "verified_live",
                "result": "failed", "evidence": "401"}))
    assert exc.value.status == 400  # failed check cannot verify
    assert not (tmp_path / "home").exists()

    status, _ctype, payload = endpoints.h_devon_verification(
        request("POST", body={
            "action": "record", "name": "deepseek",
            "domain": "llm", "status": "verified_live",
            "result": "passed",
            "evidence": "one real chat call returned content",
            "by": "wave189"}))
    out = json.loads(payload)
    assert status == 200
    assert out["row"]["status"] == "verified_live"
    # The write landed in the NM_HOME ledger the brain reads.
    status, _ctype, payload = endpoints.h_devon_verification(
        request("GET", {"action": "history", "name": "deepseek"}))
    out = json.loads(payload)
    assert out["total"] == 1
    assert out["entries"][0]["recorded_by"] == "wave189"
    status, _ctype, payload = endpoints.h_devon_verification(
        request("POST", body={
            "action": "diff",
            "before": {"rows": []},
            "after": {"rows": [{"domain": "llm", "name": "a",
                                "status": "unknown",
                                "evidence": "e"}]}}))
    out = json.loads(payload)
    assert status == 200 and out["added"][0]["name"] == "a"


def test_brain_tool_and_cli_parity(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))

    class _FakeRegistry:
        def __init__(self):
            self.registered = {}

        def register(self, name, **kwargs):
            def decorator(fn):
                self.registered[name] = (kwargs, fn)
                return fn
            return decorator

    registry = _FakeRegistry()
    register(registry)
    kwargs, fn = registry.registered["verification_matrix"]
    assert kwargs["capability"] == "fs.write"
    summary = fn("summary")
    assert summary["ok"] and summary["summary"]["total"] > 0
    assert "Verification studio" in summary["text"]
    llm = fn("list", domain="LLM")
    assert llm["ok"] and llm["count"] == llm["total"] > 0
    assert not fn("list", status="bogus")["ok"]
    assert not fn("list", limit=-1)["ok"]
    assert not fn("bogus")["ok"]
    assert not fn(123)["ok"]  # type: ignore[arg-type]
    gaps = fn("gaps", limit=3)
    assert gaps["ok"] and gaps["count"] == 3
    assert not (tmp_path / "home").exists()  # reads wrote nothing
    recorded = fn("record", domain="llm", name="deepseek",
                  status="verified_live", result="passed",
                  evidence="one real chat call returned content")
    assert recorded["ok"]
    assert recorded["row"]["status"] == "verified_live"

    assert main(["summary"]) == 0
    assert "verification matrix" in capsys.readouterr().out.lower()
    assert main(["row", "--name", "deepseek", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["row"]["status"] == "verified_live"
    assert main(["history", "--name", "deepseek"]) == 0
    assert "deepseek" in capsys.readouterr().out
    assert main(["report", "--format", "markdown",
                 "--domain", "llm", "--limit", "2"]) == 0
    assert "| Domain |" in capsys.readouterr().out
    bundle_file = tmp_path / "bundle.json"
    assert main(["export", "--limit", "100", "--json"]) == 0
    exported = json.loads(capsys.readouterr().out)
    bundle_file.write_text(json.dumps(exported["bundle"]),
                           encoding="utf-8")
    monkeypatch.setenv("NM_HOME", str(tmp_path / "other"))
    assert main(["import", "--bundle", str(bundle_file)]) == 0
    assert "1 added" in capsys.readouterr().out
    assert main(["record", "--domain", "llm", "--name", "gemini",
                 "--status", "verified_live",
                 "--evidence", "trust me"]) == 1
    assert "error" in capsys.readouterr().err
