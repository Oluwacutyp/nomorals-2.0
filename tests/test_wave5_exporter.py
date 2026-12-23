"""Wave-5 exporter department corporation: parallel pipeline
equality, formats/manifest, ledger/checkpoints/resume, validation,
learning success+failure, health/QA, standalone proof, compat.
Mock dialogs only — no telethon, no network, no credentials."""

from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

import nomorals.exporter as exporter
from nomorals.exporter import department as dept


def _dialogs(count=6):
    return [(f"Friend {i}", [
        (False, f"hey {i}, call me at 0803456789{i}"),
        (True, f"sure, talk tonight about topic {i}"),
        (False, f"great, bring notes on topic {i}"),
        (True, f"will do, see you then {i}"),
    ]) for i in range(count)]


# ── import compatibility ─────────────────────────────────────────────

def test_original_surface_preserved():
    for name in ("export_telegram", "history_to_examples",
                 "scrub_examples", "register", "is_excluded_dialog",
                 "filter_excluded_dialogs", "contribution_report",
                 "ExportResult", "ExportStats"):
        assert hasattr(exporter, name), name
    assert "partner" in exporter.HARD_EXCLUSIONS
    assert exporter.CONSENT_NAMESPACES


def test_corporation_surface_reexported():
    for name in ("run_export_pipeline", "convert_examples",
                 "validate_examples", "exporter_health",
                 "exporter_self_proof", "EXPORTER_SPECIALISTS"):
        assert hasattr(exporter, name), name
    assert set(dept.SPECIALISTS) >= {
        "harvest", "windowing", "hygiene", "exclusions", "pipeline",
        "formats", "state", "registry", "qa", "metrics", "learning",
        "corporation"}


# ── parallel pipeline ────────────────────────────────────────────────

def test_parallel_pipeline_equals_serial():
    dialogs = _dialogs(8) + [("Friend 0", _dialogs(1)[0][1])]
    kept, pii, dupes = dept.run_export_pipeline(dialogs, workers=4)
    serial_kept, serial_pii, serial_dupes = exporter.scrub_examples(
        exporter.history_to_examples(dialogs))
    assert [e.to_dict() for e in kept] == \
        [e.to_dict() for e in serial_kept]
    assert (pii, dupes) == (serial_pii, serial_dupes)
    assert dupes >= 1 and pii >= 8
    blob = json.dumps([e.to_dict() for e in kept])
    assert "0803456789" not in blob


def test_pipeline_exclusions_and_owner_override():
    dialogs = _dialogs(2) + [
        ("partner: secret", [(False, "hi"), (True, "hello")]),
        ("vault notes", [(False, "hi"), (True, "hello")]),
    ]
    kept, _, _ = dept.run_export_pipeline(dialogs)
    assert all("partner" not in e.source and "vault" not in e.source
               for e in kept)
    # Excluded dialogs record as denied access-path, not failure.
    row = dept.metrics()["actions"]["export_excluded_dialog"]
    assert row["failure"] >= 2
    kept_all, _, _ = dept.run_export_pipeline(
        dialogs, owner_override_exclusions=True)
    assert len(kept_all) > len(kept)


def test_lanes_ordered_isolated_unlimited(monkeypatch):
    assert dept.parallel_map(lambda n: n * n, range(40), workers=8) == \
        [n * n for n in range(40)]
    out = dept.parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    assert out[0] == 1 and out[1]["ok"] is False and out[2] == 0
    assert dept.resolve_workers(0, items=500) >= 500
    monkeypatch.setenv("NM_EXPORTER_WORKERS", "0")
    assert dept.resolve_workers(items=64) >= 64
    monkeypatch.setenv("NM_EXPORTER_WORKERS", "3")
    assert dept.resolve_workers(items=64) == 3


def test_parallel_stage_faster_than_serial():
    dialogs = _dialogs(16)

    def stage(dialog):
        time.sleep(0.02)  # latency-bound mock harvest stage
        return dialog[0]

    t0 = time.perf_counter()
    serial = [stage(d) for d in dialogs]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = dept.parallel_map(stage, dialogs, workers=8)
    parallel_s = time.perf_counter() - t0
    assert serial == parallel
    assert parallel_s < serial_s / 2


# ── formats / manifest ───────────────────────────────────────────────

def test_formats_and_manifest(tmp_path):
    kept, _, _ = dept.run_export_pipeline(_dialogs(3))
    for fmt in dept.FORMATS:
        rows = dept.convert_examples(kept, fmt)
        assert len(rows) == len(kept)
    chatml = dept.convert_examples(kept, "chatml")
    assert chatml[0]["messages"][0]["role"] == "user"
    sharegpt = dept.convert_examples(kept, "sharegpt")
    assert sharegpt[0]["conversations"][0]["from"] == "human"
    alpaca = dept.convert_examples(kept, "alpaca")
    assert alpaca[0]["instruction"] and alpaca[0]["output"]
    with pytest.raises(ValueError, match="unknown export format"):
        dept.convert_examples(kept, "bogus")
    target = tmp_path / "out.jsonl"
    manifest = dept.write_export(target, kept, name="t",
                                 stats={"examples": len(kept)})
    assert manifest["rows"] == len(kept)
    assert dept.verify_manifest(target)["ok"]
    target.write_text(target.read_text() + "{}\n")
    verdict = dept.verify_manifest(target)
    assert not verdict["ok"] and "mismatch" in verdict["error"]
    assert not dept.verify_manifest(tmp_path / "missing.jsonl")["ok"]


# ── state department ─────────────────────────────────────────────────

def test_ledger_migration_quarantine_resume(tmp_path):
    path = tmp_path / "export-ledger.json"
    path.write_text(json.dumps([{"name": "legacy", "examples": 3}]))
    ledger = dept.ExportLedger(path)
    assert ledger.stats()["exports"] == 1
    assert any("migrat" in r for r in ledger.recovery)
    assert json.loads(path.read_text())["schema"] == 1
    ledger.record_export({"name": "new", "examples": 5})
    ledger.checkpoint("101", messages=4, examples=1)
    ledger.checkpoint("202", messages=9, examples=2)
    assert ledger.resume_plan(["101", "202", "303"]) == \
        {"skip": ["101", "202"], "harvest": ["303"]}
    again = dept.ExportLedger(path)
    assert again.stats()["exports"] == 2
    assert again.stats()["checkpoints"] == 2
    path.write_text("{corrupt")
    rebuilt = dept.ExportLedger(path)
    assert rebuilt.stats()["exports"] == 0 and rebuilt.recovery
    assert any("corrupt" in p.name for p in tmp_path.iterdir())


# ── QA department ────────────────────────────────────────────────────

def test_validate_and_quality():
    kept, _, _ = dept.run_export_pipeline(_dialogs(4))
    verdict = dept.validate_examples(kept)
    assert verdict["ok"], verdict["problems"]
    quality = dept.quality_report(kept)
    assert quality["examples"] == len(kept)
    assert 0 < quality["owner_turn_ratio"] < 1
    assert quality["sources"] == 4
    # Unscrubbed example must be flagged as PII residue.
    raw = exporter.history_to_examples(_dialogs(1))
    bad = dept.validate_examples(raw)
    assert not bad["ok"]
    assert any(p["problem"] == "pii-residue" for p in bad["problems"])


# ── export_telegram end-to-end (mock telethon) ───────────────────────

class _FakeClient:
    dialogs: list = []
    messages: dict = {}

    def __init__(self, *a, **kw):
        pass

    async def start(self):
        pass

    async def disconnect(self):
        pass

    def iter_dialogs(self):
        dialogs = type(self).dialogs

        async def _gen():
            for d in dialogs:
                yield d
        return _gen()

    def iter_messages(self, entity, limit=None, reverse=False):
        messages = type(self).messages.get(entity, [])

        async def _gen():
            for m in messages:
                yield m
        return _gen()


def _msg(text, out):
    return SimpleNamespace(raw_text=text, out=out)


@pytest.fixture()
def fake_telegram(monkeypatch):
    mod = types.ModuleType("telethon")
    mod.TelegramClient = _FakeClient
    monkeypatch.setitem(sys.modules, "telethon", mod)
    _FakeClient.dialogs = [
        SimpleNamespace(id=101, title="Alice", entity="e101"),
        SimpleNamespace(id=202, title="partner: secret", entity="e202"),
    ]
    _FakeClient.messages = {
        "e101": [_msg("call 08034567890", False),
                 _msg("will call tonight", True),
                 _msg("thanks", False), _msg("see you", True)],
        "e202": [_msg("hi", False), _msg("hello", True)],
    }
    return _FakeClient


def _settings(tmp_path):
    return SimpleNamespace(
        chat=SimpleNamespace(telegram_api_id="123",
                             telegram_api_hash="hash",
                             telegram_session="session"),
        resolve=lambda rel: tmp_path / rel)


def test_export_telegram_parallel_manifest_ledger(
        fake_telegram, tmp_path):
    result = exporter.export_telegram(_settings(tmp_path), db=None,
                                      register=False)
    assert result.stats.dialogs == 1  # partner dialog excluded
    assert result.stats.excluded == 1
    assert result.stats.examples == 1
    assert result.stats.pii_scrubbed == 1
    path = Path(result.path)
    assert path.is_file()
    assert "08034567890" not in path.read_text()
    # Manifest + ledger sidecars from the corporation organ.
    assert dept.verify_manifest(path)["ok"]
    ledger = dept.ExportLedger(path.parent / "export-ledger.json")
    assert ledger.stats()["exports"] == 1
    row = dept.metrics()["actions"]["export_telegram"]
    assert row["success"] >= 1


def test_export_telegram_owner_override(fake_telegram, tmp_path):
    result = exporter.export_telegram(
        _settings(tmp_path), db=None, register=False,
        owner_override_exclusions=True)
    assert result.stats.dialogs == 2 and result.stats.excluded == 0
    assert result.stats.examples == 2


def test_export_telegram_failure_records_and_raises(tmp_path):
    settings = SimpleNamespace(
        chat=SimpleNamespace(telegram_api_id="", telegram_api_hash="",
                             telegram_session="s"),
        resolve=lambda rel: tmp_path / rel)
    # telethon may or may not be installed; either way it must raise
    # a named RuntimeError and record the failure outcome.
    before = dept.metrics()["actions"].get("export_telegram", {})
    with pytest.raises(RuntimeError):
        exporter.export_telegram(settings, db=None, register=False)
    after = dept.metrics()["actions"]["export_telegram"]
    assert after["failure"] == before.get("failure", 0) + 1


# ── learning / health / QA / proof ───────────────────────────────────

def test_learning_records_success_and_failure():
    before = dept.metrics()["actions"].get("wave5_probe", {})
    dept.record_outcome("wave5_probe", True, detail="ok")
    dept.record_outcome("wave5_probe", False, detail="errored: boom")
    after = dept.metrics()["actions"]["wave5_probe"]
    assert after["success"] == before.get("success", 0) + 1
    assert after["failure"] == before.get("failure", 0) + 1
    stats = dept.learning_stats()
    assert stats["department"] == "exporter"
    assert "shared" in stats and "evolution_targets" in stats


def test_health_and_qa():
    health = dept.exporter_health()
    assert health["status"] == "ok"
    assert health["formats"] == list(dept.FORMATS)
    qa = dept.qa_self_check()
    assert qa["ok"], qa["checks"]


def test_standalone_proof_and_cli(capsys):
    proof = dept.self_proof(dialogs=16)
    assert proof["ok"] and proof["qa"]["ok"]
    assert proof["manifest_verified"]
    assert proof["speed"]["parallel_stage_s"] < \
        proof["speed"]["serial_stage_s"]
    assert proof["speed"]["pipeline_parallel_equals_serial"]
    assert dept.main(["demo"]) == 0
    assert "standalone proof: ok" in capsys.readouterr().out
    assert dept.main(["health"]) == 0
    assert dept.main(["doctor"]) == 0


def test_main_module_dispatch(capsys):
    from nomorals.exporter.__main__ import main as exporter_main

    assert exporter_main(["health"]) == 0
    assert '"department": "exporter"' in capsys.readouterr().out
