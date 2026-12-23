"""Capability verification matrix: honesty is the contract.

Seeded statuses must come only from the cited repo sources; a
verified mark beyond the seed exists only where a passed check was
recorded with evidence.  These tests pin that: no invented
verification, no auto-upgrade, failed checks never verify.
"""

from __future__ import annotations

import json

import pytest

from nomorals.verification.matrix import (
    DEPARTMENTS,
    DOMAINS,
    STATUSES,
    Row,
    build_matrix,
    gaps,
    ledger_path,
    load_ledger,
    org_chart,
    record_verification,
    render_human,
    run_evidence_qa,
    seed_rows,
    summarize,
)


def _by_name(rows, domain):
    return {r.name: r for r in rows if r.domain == domain}


# ── seeding from the real repo sources ───────────────────────────────


def test_llm_seed_matches_status_md():
    llm = _by_name(seed_rows(), "llm")
    assert llm["groq"].status == "verified_live"
    assert llm["groq"].last_verified == "2026-11-04"
    assert "STATUS.md" in llm["groq"].evidence
    # An explicitly unverified provider is never dressed up.
    for name in ("deepseek", "gemini", "ollama", "openrouter"):
        assert llm[name].status == "unverified", name
        assert llm[name].last_verified == ""
    assert llm["anthropic"].status == "docs_verified"
    assert llm["venice"].status == "docs_verified"
    # Mock passed an offline conformance suite — that is not live.
    assert llm["mock"].status == "docs_verified"
    assert "not a live verification" in llm["mock"].evidence


def test_no_invention_in_seed():
    rows = seed_rows()
    assert rows, "seed must not be empty"
    for row in rows:
        assert row.status in STATUSES
        assert row.evidence.strip(), row
        assert row.how_to_verify.strip(), row
        assert row.risk.strip(), row
        if row.status == "verified_live":
            # Live marks carry a stated date and a cited source.
            assert row.last_verified, row
            assert row.source, row
    # Declared backend tables / binary presence prove declaration and
    # presence only — none of those domains seeds as verified.
    for row in rows:
        if row.domain in ("voice", "media", "bridge", "tools"):
            assert row.status == "unknown", row
            assert row.last_verified == "", row


def test_voice_media_bridge_tables_discovered():
    rows = seed_rows()
    voice = _by_name(rows, "voice")
    assert "tts:kokoro" in voice and "tts:chatterbox" in voice
    assert "stt:faster-whisper" in voice
    media = _by_name(rows, "media")
    assert "videogen:ltx" in media
    assert "lipsync:wav2lip" in media
    assert "vocals:diffsinger" in media
    bridge = _by_name(rows, "bridge")
    assert bridge, "bridge/bin binaries should seed rows"
    for row in bridge.values():
        assert "measured this run" in row.evidence
        assert "presence is not a functional verification" in row.evidence


def test_tool_census_claim_vs_unmeasured_live_count():
    tools = _by_name(seed_rows(), "tools")
    census = tools["tool_registry_census"]
    assert census.status == "unknown"
    assert isinstance(census.extra["claimed_tool_count"], int)
    assert census.extra["claimed_tool_count"] > 0
    # The live count is a separate field, unknown until measured —
    # the claim is never silently promoted to a measurement.
    assert census.extra["live_tool_count"] is None
    assert census.extra["live_count_status"] == "unknown-until-measured"
    assert "register_builtins" in census.how_to_verify


def test_conflicting_sources_demote_to_unknown(tmp_path):
    root = tmp_path / "repo"
    (root / "nomorals" / "llm" / "providers").mkdir(parents=True)
    (root / "nomorals" / "llm" / "STATUS.md").write_text(
        "| Provider | Class | Transport | Auth | Default model | "
        "Capabilities | Verified | When | How |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        "| acme | `x:Acme` | http-openai | bearer | m | chat | "
        "verified live | 2026-01-01 | claimed live |\n"
        "| beta | `x:Beta` | http-openai | bearer | m | chat | "
        "not verified | — | no live verification recorded |\n",
        encoding="utf-8")
    (root / "nomorals" / "llm" / "providers" / "registry.py").write_text(
        "register_provider_spec(ProviderSpec(\n"
        "    id='acme',\n"
        "    verification=Verification(status='unverified', "
        "when='', how='no live verification recorded')))\n"
        "register_provider_spec(ProviderSpec(\n"
        "    id='beta',\n"
        "    verification=Verification(status='unverified', "
        "when='', how='no live verification recorded')))\n",
        encoding="utf-8")
    llm = _by_name(seed_rows(root), "llm")
    # STATUS.md claims live, registry says unverified: conflict wins
    # over the flattering source.
    assert llm["acme"].status == "unknown"
    assert "CONFLICT" in llm["acme"].evidence
    assert llm["acme"].last_verified == ""
    assert llm["beta"].status == "unverified"


# ── ledger: record -> persist -> reload ──────────────────────────────


def test_record_persist_reload(tmp_path):
    home = tmp_path / "nm-home"
    entry = record_verification(
        "deepseek", "llm", "verified_live",
        "one real chat call returned 200 with content",
        result="passed", recorded_by="test", home=home,
        when="2026-12-22T00:00:00+00:00")
    assert entry["result"] == "passed"
    assert ledger_path(home).exists()
    on_disk = json.loads(ledger_path(home).read_text(encoding="utf-8"))
    assert on_disk["entries"][0]["evidence"].startswith("one real")

    entries, error = load_ledger(home)
    assert error is None and len(entries) == 1

    matrix = build_matrix(home=home)
    row = next(r for r in matrix["rows"]
               if r["domain"] == "llm" and r["name"] == "deepseek")
    assert row["status"] == "verified_live"
    assert row["origin"] == "ledger"
    assert row["last_verified"] == "2026-12-22T00:00:00+00:00"
    # The seed it replaced stays auditable.
    assert row["extra"]["seed_status"] == "unverified"
    assert "one real chat call" in row["evidence"]
    assert matrix["ledger"]["entries"] == 1


def test_record_never_auto_marks_verified(tmp_path):
    home = tmp_path / "nm-home"
    # No result passed in -> refused (result has no default).
    with pytest.raises(TypeError):
        record_verification("deepseek", "llm", "verified_live",
                            "trust me", home=home)  # type: ignore[call-arg]
    # A failed check cannot verify anything.
    with pytest.raises(ValueError, match="cannot mark"):
        record_verification("deepseek", "llm", "verified_live",
                            "call returned 401", result="failed",
                            home=home)
    # Evidence is mandatory.
    with pytest.raises(ValueError, match="evidence"):
        record_verification("deepseek", "llm", "verified_live", "  ",
                            result="passed", home=home)
    # Unknown domain/status refused.
    with pytest.raises(ValueError, match="domain"):
        record_verification("x", "nope", "verified_live", "ran it",
                            result="passed", home=home)
    with pytest.raises(ValueError, match="status"):
        record_verification("x", "llm", "probably_fine", "ran it",
                            result="passed", home=home)
    # Nothing was written by any refused record.
    assert not ledger_path(home).exists()
    # A failed check CAN be recorded honestly as unverified.
    record_verification("deepseek", "llm", "unverified",
                        "call returned 401", result="failed", home=home)
    matrix = build_matrix(home=home)
    row = next(r for r in matrix["rows"]
               if r["domain"] == "llm" and r["name"] == "deepseek")
    assert row["status"] == "unverified"
    assert row["last_verified"] == ""


def test_corrupt_ledger_is_reported_not_ignored(tmp_path):
    home = tmp_path / "nm-home"
    path = ledger_path(home)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    entries, error = load_ledger(home)
    assert entries == [] and error
    matrix = build_matrix(home=home)
    assert matrix["ledger"]["error"]
    with pytest.raises(ValueError, match="broken ledger"):
        record_verification("deepseek", "llm", "verified_live",
                            "ran it", result="passed", home=home)


def test_ledger_can_add_new_capability(tmp_path):
    home = tmp_path / "nm-home"
    record_verification("tts:newbackend", "voice", "verified_live",
                        "synthesized one line, output measured",
                        result="passed", home=home)
    matrix = build_matrix(home=home)
    row = next(r for r in matrix["rows"] if r["name"] == "tts:newbackend")
    assert row["status"] == "verified_live"
    assert row["origin"] == "ledger"


# ── summary + gaps ───────────────────────────────────────────────────


def test_summary_counts_and_weakest():
    rows = seed_rows()
    summary = summarize(rows)
    assert summary["total"] == len(rows)
    assert sum(summary["by_status"].values()) == len(rows)
    for domain, bucket in summary["by_domain"].items():
        assert sum(bucket["by_status"].values()) == bucket["total"]
    scores = [w["score"] for w in summary["weakest_domains"]]
    assert scores == sorted(scores)
    # llm is the only domain with any live verification in the seed.
    assert summary["weakest_domains"][-1]["domain"] == "llm"


def test_gaps_ranking():
    rows = [
        Row(name="a", domain="llm", status="docs_verified",
            evidence="e", risk="r", how_to_verify="h"),
        Row(name="b", domain="media", status="unknown",
            evidence="e", risk="r", how_to_verify="h"),
        Row(name="c", domain="llm", status="unverified",
            evidence="e", risk="r", how_to_verify="h"),
        Row(name="d", domain="llm", status="verified_live",
            evidence="e", risk="r", how_to_verify="h"),
        Row(name="e", domain="bridge", status="unknown",
            evidence="e", risk="r", how_to_verify="h"),
    ]
    ranked = gaps(rows)
    assert [g["name"] for g in ranked] == ["c", "e", "b", "a"]
    assert [g["rank"] for g in ranked] == [1, 2, 3, 4]
    assert all(g["gap_reason"] for g in ranked)
    assert gaps(rows, limit=2)[-1]["name"] == "e"


# ── tool + CLI surface ───────────────────────────────────────────────


class _FakeRegistry:
    def __init__(self):
        self.registered = {}

    def register(self, name, **kwargs):
        def decorator(fn):
            self.registered[name] = (kwargs, fn)
            return fn
        return decorator


def test_tool_surface(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    from nomorals.tools.verification import register

    registry = _FakeRegistry()
    register(registry)
    kwargs, fn = registry.registered["verification_matrix"]
    assert kwargs["capability"] == "fs.write"
    assert kwargs["result_protocol"] == "dict_ok"

    summary = fn("summary")
    assert summary["ok"] and summary["summary"]["total"] > 0
    assert "weakest" in summary["text"].lower() or summary["text"]

    llm = fn("domain", domain="llm")
    assert llm["ok"]
    assert any(r["name"] == "groq" and r["status"] == "verified_live"
               for r in llm["rows"])
    assert not fn("domain", domain="nope")["ok"]
    assert not fn("bogus")["ok"]

    gap_result = fn("gaps", limit=3)
    assert gap_result["ok"] and gap_result["count"] == 3
    assert all(g["status"] != "verified_live"
               for g in gap_result["gaps"])

    # Read actions wrote nothing.
    assert not (tmp_path / "nm-home").exists()

    recorded = fn("record", domain="llm", name="deepseek",
                  status="verified_live", result="passed",
                  evidence="one real chat call returned content")
    assert recorded["ok"]
    assert recorded["row"]["status"] == "verified_live"
    # Refused record surfaces as ok=False, not a silent upgrade.
    refused = fn("record", domain="llm", name="gemini",
                 status="verified_live", result="failed",
                 evidence="401")
    assert not refused["ok"]


def test_cli_main(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    from nomorals.tools.verification import main

    assert main(["summary"]) == 0
    assert "verification matrix" in capsys.readouterr().out.lower()

    assert main(["summary", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["summary"]["total"] > 0

    assert main(["record", "--domain", "llm", "--name", "deepseek",
                 "--status", "verified_live", "--result", "passed",
                 "--evidence", "one real chat call returned content",
                 "--by", "test"]) == 0
    capsys.readouterr()
    assert main(["domain", "--domain", "llm", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    row = next(r for r in payload["rows"] if r["name"] == "deepseek")
    assert row["status"] == "verified_live"

    # A record with no result is refused, exit 1.
    assert main(["record", "--domain", "llm", "--name", "gemini",
                 "--status", "verified_live",
                 "--evidence", "trust me"]) == 1
    assert "error" in capsys.readouterr().err


# ── the studio: departments, pipeline, Evidence QA ───────────────────


def test_department_structure():
    chart = org_chart()
    assert [d["id"] for d in chart] == [
        "intake", "records", "evidence_qa", "direction"]
    for dept in chart:
        assert dept["name"] and dept["mandate"]
        assert dept["specialists"], dept["id"]
        for specialist in dept["specialists"]:
            # Every specialist maps to real code and states the
            # honesty rule bounding its work.
            assert specialist["role"] and specialist["code"]
            assert specialist["sources"] and specialist["honesty_rule"]
    intake = chart[0]
    # One intake specialist per domain, covering every domain once.
    assert sorted(s["domain"] for s in intake["specialists"]) == \
        sorted(DOMAINS)
    # The charter is not mutated through the returned copy.
    chart[0]["specialists"][0]["role"] = "tampered"
    assert DEPARTMENTS[0]["specialists"][0]["role"] != "tampered"
    assert org_chart()[0]["specialists"][0]["role"] != "tampered"


def test_pipeline_inspectable_in_summary(tmp_path):
    matrix = build_matrix(home=tmp_path / "nm-home")
    pipeline = matrix["pipeline"]
    assert [s["department"] for s in pipeline] == [
        "intake", "records", "evidence_qa", "direction", "direction"]
    assert [s["stage"] for s in pipeline] == [1, 2, 3, 4, 5]
    total = matrix["summary"]["total"]
    assert pipeline[0]["rows_out"] == total  # no ledger rows yet
    assert pipeline[2]["rows_checked"] == total
    assert pipeline[3]["gaps_ranked"] == \
        total - matrix["summary"]["by_status"]["verified_live"]
    # Real seed passes its own quality bar with zero violations.
    assert matrix["qa"] == {"checked": total, "violations": [],
                            "demoted": 0}
    # Department workload is this run's real numbers.
    depts = {d["id"]: d for d in matrix["departments"]}
    intake = depts["intake"]
    assert intake["workload"]["rows_seeded"] == total
    assert sum(s["rows_seeded"] for s in intake["specialists"]) == total
    assert depts["records"]["workload"]["recorded_checks"] == 0
    assert depts["evidence_qa"]["workload"]["rows_checked"] == total
    assert depts["direction"]["workload"]["next_up"].startswith("llm/")
    # Human rendering shows the studio and the pipeline.
    text = render_human(matrix)
    for needle in ("Verification studio — departments:",
                   "Intake & Seeding", "Records & Ledger",
                   "Evidence QA", "Direction & Gaps",
                   "llm specialist", "Pipeline:"):
        assert needle in text, needle


def test_evidence_qa_demotes_unsupported_verified():
    rows = [
        Row(name="nodate", domain="llm", status="verified_live",
            evidence="claimed", risk="r", how_to_verify="h"),
        Row(name="noevidence", domain="llm", status="docs_verified",
            evidence="", risk="r", how_to_verify="h"),
        Row(name="bogus", domain="llm", status="probably_fine",
            evidence="e", risk="r", how_to_verify="h"),
        Row(name="stale-date", domain="llm", status="unknown",
            evidence="e", last_verified="2026-01-01",
            risk="r", how_to_verify="h"),
        Row(name="solid", domain="llm", status="verified_live",
            evidence="live traffic", last_verified="2026-11-04",
            risk="r", how_to_verify="h"),
    ]
    qa = run_evidence_qa(rows)
    by_name = {r.name: r for r in rows}
    assert by_name["nodate"].status == "unknown"
    assert "Evidence QA demoted" in by_name["nodate"].evidence
    assert by_name["noevidence"].status == "unknown"
    assert by_name["bogus"].status == "unknown"
    assert by_name["stale-date"].status == "unknown"
    assert by_name["stale-date"].last_verified == ""
    assert by_name["solid"].status == "verified_live"
    assert qa["checked"] == 5
    assert qa["demoted"] == 3
    assert len(qa["violations"]) == 4


def test_tool_summary_carries_studio(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    from nomorals.tools.verification import register

    registry = _FakeRegistry()
    register(registry)
    _, fn = registry.registered["verification_matrix"]
    summary = fn("summary")
    assert summary["ok"]
    assert [d["id"] for d in summary["departments"]] == [
        "intake", "records", "evidence_qa", "direction"]
    assert len(summary["pipeline"]) == 5
    assert summary["qa"]["violations"] == []
    assert "Verification studio" in summary["text"]
    # JSON-serializable end to end (CLI --json depends on it).
    json.dumps(summary)
