"""Wave-14 verification: specialist bench + honest overlay.

Covers records/domains/intake/ledger/qa/direction/report split,
forged verified marks refused by the ledger overlay, latest
recorded_at wins, future-schema ledger refusal, record
validation, owner domain replacement, QA duplicate/source-only
evidence, gaps/query/diff fixes, export/import, QA/proof/CLI.
"""

from __future__ import annotations

import importlib
import json

import pytest

import nomorals.verification as ver
import nomorals.verification.department
import nomorals.verification.direction
import nomorals.verification.domains
import nomorals.verification.intake
import nomorals.verification.ledger
import nomorals.verification.matrix
import nomorals.verification.qa
import nomorals.verification.records
import nomorals.verification.report
from nomorals.verification import department as dept
from nomorals.verification.matrix import _apply_ledger
from nomorals.verification.records import Row


def test_specialists_are_real_modules():
    for name, spec in dept.SPECIALISTS.items():
        assert importlib.import_module(spec["module"]), name
    for sub in ("records", "domains", "intake", "ledger", "qa",
                "direction", "report", "matrix", "department"):
        assert importlib.import_module(f"nomorals.verification.{sub}")


def test_forged_verified_mark_never_upgrades():
    rows = [Row("cap", "llm", "unverified", "seed evidence")]
    _apply_ledger(rows, [{
        "domain": "llm", "name": "cap", "status": "verified_live",
        "result": "failed", "evidence": "hand-edited",
        "recorded_at": "2026-01-01"}])
    assert rows[0].status == "unverified"
    rows = [Row("cap", "llm", "unverified", "seed evidence")]
    _apply_ledger(rows, [{
        "domain": "llm", "name": "cap", "status": "verified_live",
        "result": "passed", "evidence": "",
        "recorded_at": "2026-01-01"}])
    assert rows[0].status == "unverified"
    # Latest recorded_at wins over file order.
    rows = [Row("cap", "llm", "unverified", "seed evidence")]
    _apply_ledger(rows, [
        {"domain": "llm", "name": "cap", "status": "unverified",
         "result": "failed", "evidence": "newer failure",
         "recorded_at": "2026-06-01"},
        {"domain": "llm", "name": "cap", "status": "verified_live",
         "result": "passed", "evidence": "older pass",
         "recorded_at": "2026-01-01"}])
    assert rows[0].status == "unverified"


def test_ledger_future_schema_and_validation(tmp_path):
    home = tmp_path / "home"
    path = ver.ledger_path(home)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": 99, "entries": []}))
    entries, error = ver.load_ledger(home)
    assert entries == [] and "newer" in error
    with pytest.raises(ValueError):
        ver.record_verification("x", "llm", "verified_live", "ev",
                                result="passed", home=home)
    home2 = tmp_path / "home2"
    with pytest.raises(ValueError):
        ver.record_verification("x", "llm", "verified_live", "ev",
                                result="passed", home=home2,
                                when="2999-01-01")
    with pytest.raises(ValueError):
        ver.record_verification("x", "llm", "verified_live", "ev",
                                result="passed", home=home2,
                                when="not-a-date")
    with pytest.raises(ValueError):
        ver.record_verification("", "llm", "verified_live", "ev",
                                result="passed", home=home2)
    entry = ver.record_verification(
        "x", "llm", "verified_live", "ran it, saw it",
        result="passed", home=home2)
    assert entry["status"] == "verified_live"


def test_ledger_export_import(tmp_path):
    home = tmp_path / "a"
    ver.record_verification("cap", "tools", "verified_live",
                            "evidence", result="passed", home=home)
    bundle = ver.export_ledger(home)
    other = tmp_path / "b"
    assert ver.import_ledger(bundle, other)["added"] == 1
    assert ver.import_ledger(bundle, other)["added"] == 0  # deduped
    bad = {"schema": 2, "entries": [{"name": "x"}, "junk"]}
    result = ver.import_ledger(bad, other)
    assert result["malformed"] == 2 and result["added"] == 0
    with pytest.raises(ValueError):
        ver.import_ledger({"schema": 99, "entries": []}, other)


def test_owner_domain_replacement_runs():
    def seeder(root):
        return [Row("owner-voice", "voice", "unknown",
                    "owner seeder ran")]

    ver.register_domain("voice", seeder, risk="owner risk",
                        weight=7)
    try:
        rows = ver.seed_rows(use_cache=False)
        assert any(r.name == "owner-voice" for r in rows)
        assert ver.domain_weight("voice") == 7
        assert ver.domain_risk("voice") == "owner risk"
    finally:
        assert ver.unregister_domain("voice")
        ver.clear_seed_cache()
    with pytest.raises(ValueError):
        ver.register_domain("bad name!", seeder)
    with pytest.raises(ValueError):
        ver.register_domain("ok-name", seeder, weight="heavy")


def test_qa_duplicates_and_source_only_evidence():
    rows = [Row("a", "llm", "unknown", "x"),
            Row("a", "llm", "unknown", "y"),
            Row("b", "llm", "verified_live",
                "[source: somewhere]", last_verified="2026-01-01"),
            Row("c", "nope-domain", "verified_live",
                "[source: x]", last_verified="2999-01-01")]
    qa = ver.run_evidence_qa(rows)
    problems = " | ".join(v["problem"] for v in qa["violations"])
    assert "duplicate" in problems
    assert "source citation" in problems
    assert "not registered" in problems
    assert rows[2].status == "unknown"
    assert rows[3].status == "unknown"
    assert rows[3].age_days is None


def test_gaps_query_diff_fixes():
    rows = [Row("a", "llm", "unverified", "ev", risk="r",
                how_to_verify="run the thing"),
            Row("b", "voice", "unknown", "ev")]
    with pytest.raises(ValueError):
        ver.gaps(rows, limit=-1)
    assert ver.gaps(rows, limit=1)[0]["name"] == "a"
    assert ver.query_rows(rows, domain="LLM")[0]["name"] == "a"
    assert ver.query_rows(rows, text="run the thing")
    assert len(ver.query_rows(rows, offset=1)) == 1
    with pytest.raises(ValueError):
        ver.query_rows(rows, offset=-1)
    diff = ver.diff_matrices(
        {"rows": [{"domain": "llm", "name": "a",
                   "status": "unknown", "evidence": "old"},
                  {"domain": "llm"}]},  # malformed ignored
        {"rows": [{"domain": "llm", "name": "a",
                   "status": "unknown", "evidence": "new"}]})
    assert diff["evidence_changes"]
    assert diff["unchanged"] == 0
    assert "| Domain |" in ver.render_markdown(
        {"rows": [rows[0].to_dict()]})
    assert ver.render_csv({"rows": [rows[0].to_dict()]}).startswith(
        "domain,name")
    assert ver.render_human({})  # missing keys never crash
    assert ver.render_gaps([{"rank": 1}])  # partial rows safe


def test_row_roundtrip_deep_copy():
    row = Row("a", "llm", "unknown", "ev",
              extra={"claims": {"x": 1}})
    clone = Row.from_dict(row.to_dict())
    clone.extra["claims"]["x"] = 99
    assert row.extra["claims"]["x"] == 1
    assert Row("a", "llm", "bogus", "").validate()


def test_qa_proof_cli(capsys):
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"forged-verified-refused", "duplicate-rows-named",
            "ledger-export-import", "report-formats"} <= names
    proof = dept.self_proof()
    assert proof["ok"]
    assert dept.main(["specialists"]) == 0
    assert "intake" in capsys.readouterr().out
    assert dept.main(["ledger"]) == 0
    health = dept.health()
    assert "llm" in health["domains"]["registered"]
