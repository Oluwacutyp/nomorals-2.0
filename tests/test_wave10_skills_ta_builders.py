"""Wave 10 worker C: skills + ta + builders departments.

Real-bug regressions + department corporation proofs. Isolated:
temp dirs / in-memory stores / synthetic bars / fake dispatch only,
no network, no credentials. Every module of the three departments
is imported explicitly (doctor-style QA mapping).
"""
from __future__ import annotations

import importlib
import json
import time

import pytest

# Explicit module inventory: importing each one is the QA contract.
SKILL_MODULES = [
    "nomorals.skills.bench", "nomorals.skills.caps",
    "nomorals.skills.compiler", "nomorals.skills.department",
    "nomorals.skills.distill_files", "nomorals.skills.filebook",
    "nomorals.skills.layers", "nomorals.skills.manifest",
    "nomorals.skills.packs", "nomorals.skills.registry",
    "nomorals.skills.repair", "nomorals.skills.runner",
    "nomorals.skills.service",
]
TA_MODULES = [
    "nomorals.ta.adaptive", "nomorals.ta.analyst",
    "nomorals.ta.backtest", "nomorals.ta.caps",
    "nomorals.ta.data", "nomorals.ta.department",
    "nomorals.ta.errors", "nomorals.ta.evidence",
    "nomorals.ta.feeds", "nomorals.ta.indicators",
    "nomorals.ta.lessons", "nomorals.ta.macro",
    "nomorals.ta.math", "nomorals.ta.meta",
    "nomorals.ta.patterns", "nomorals.ta.pipeline",
    "nomorals.ta.regime", "nomorals.ta.risk",
    "nomorals.ta.sessions", "nomorals.ta.signals",
    "nomorals.ta.smc", "nomorals.ta.strategies",
    "nomorals.ta.structure",
]
BUILDER_MODULES = [
    "nomorals.builders.app_builder", "nomorals.builders.deliver",
    "nomorals.builders.department", "nomorals.builders.export",
    "nomorals.builders.install", "nomorals.builders.run",
    "nomorals.builders.scaffold", "nomorals.builders.smoke",
    "nomorals.builders.style", "nomorals.builders.verify",
]


@pytest.mark.parametrize("module", SKILL_MODULES + TA_MODULES
                         + BUILDER_MODULES)
def test_every_department_module_imports(module):
    assert importlib.import_module(module) is not None


# ── corporation contract (all three departments) ─────────────────────

@pytest.mark.parametrize("dept", ["skills", "ta", "builders"])
def test_department_corporation_contract(dept):
    mod = importlib.import_module(f"nomorals.{dept}.department")
    registry = mod.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert mod.health()["ok"] is True
    assert mod.qa_self_check()["ok"] is True
    # Capability invariant: identical on every profile kind.
    matrix = mod.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    caps = [set(v) for v in matrix["per_profile"].values()]
    assert all(c == caps[0] for c in caps)
    # Tool spec + dispatch surface.
    run = getattr(mod, f"run_{dept}_department")
    assert run("health")["ok"] is True
    assert run("capabilities")["capability_invariant_holds"] is True
    assert run("bogus-action")["ok"] is False
    assert mod.TOOL_SPEC["name"] == f"{dept}_department"


@pytest.mark.parametrize("dept,env", [("skills", "NM_SKILLS_WORKERS"),
                                      ("ta", "NM_TA_WORKERS"),
                                      ("builders", "NM_BUILDERS_WORKERS")])
def test_owner_pin_unlimited_and_profile_sizing(dept, env, monkeypatch):
    mod = importlib.import_module(f"nomorals.{dept}.department")
    sizing = getattr(mod, f"{dept}_sizing")
    assert sizing("embedded")["workers"] >= 2
    assert sizing("workstation")["workers"] >= \
        sizing("embedded")["workers"]
    # Capabilities never shrink on the smallest profile.
    assert sizing("embedded")["capabilities"] == \
        sizing("workstation")["capabilities"]
    monkeypatch.setenv(env, "64")
    assert sizing("embedded")["workers"] == 64  # owner pin wins
    monkeypatch.setenv(env, "not-a-number")
    assert sizing("pc")["workers"] >= 1  # bad pin ignored, no crash


@pytest.mark.parametrize("dept", ["skills", "ta", "builders"])
def test_snapshot_store_recovery_and_quarantine(dept, tmp_path):
    mod = importlib.import_module(f"nomorals.{dept}.department")
    snap = tmp_path / "snapshot.json"
    assert mod.load_snapshot(path=snap)["ok"] is False
    saved = mod.save_snapshot({"probe": 1}, path=snap)
    assert saved["ok"] is True
    loaded = mod.load_snapshot(path=snap)
    assert loaded["ok"] is True
    assert loaded["snapshot"]["extra"] == {"probe": 1}
    snap.write_text("{corrupt", encoding="utf-8")
    corrupt = mod.load_snapshot(path=snap)
    assert corrupt["ok"] is False
    assert corrupt["quarantined_to"]
    assert not snap.exists()  # quarantined, not trusted


@pytest.mark.parametrize("dept", ["skills", "ta", "builders"])
def test_run_with_recovery_true_labels(dept):
    mod = importlib.import_module(f"nomorals.{dept}.department")
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("transient")
        return "done"

    recovered = mod.run_with_recovery(flaky, action="probe",
                                      attempts=3, backoff_s=0.001)
    assert recovered["ok"] is True and recovered["recovered"] is True
    assert recovered["attempts"] == 3

    def always_bad():
        raise ValueError("permanent")

    failed = mod.run_with_recovery(always_bad, action="probe",
                                   attempts=2, backoff_s=0.001,
                                   fallback="fb")
    assert failed["ok"] is False and failed["value"] == "fb"
    assert failed["fallback_used"] is True
    actions = mod.metrics()["actions"]["probe"]
    assert actions["success"] >= 1 and actions["failure"] >= 1


@pytest.mark.parametrize("dept", ["skills", "ta", "builders"])
def test_learning_records_success_and_failure(dept, monkeypatch):
    mod = importlib.import_module(f"nomorals.{dept}.department")
    record = getattr(mod, f"record_{dept}_outcome")
    ok = record("wave10_probe", True, detail="probe success")
    bad = record("wave10_probe", False, detail="probe failure")
    denied = record("wave10_probe", False, status="denied",
                    detail="access path")
    assert ok["recorded"] is True and ok["label"] == "success"
    assert bad["recorded"] is True
    assert bad["label"] in ("failure", "errored")  # graded failure
    assert denied["label"] == "denied"
    stats = mod.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["graded"] >= 2
    assert "evolution_targets" in stats


# ── skills: real bugs ────────────────────────────────────────────────

class _FakeTools:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def names(self):
        return list(self.behaviour)

    def call(self, tool, actor="", capabilities=None, **kw):
        self.calls.append(tool)
        return self.behaviour[tool](kw)


def _skill_runner(behaviour, manifests):
    from nomorals.skills.bench import SkillBench
    from nomorals.skills.registry import SkillRegistry
    from nomorals.skills.repair import RepairTicketStore
    from nomorals.skills.runner import SkillRunner
    from nomorals.storage.db import Database
    db = Database(":memory:")
    registry = SkillRegistry(db)
    for manifest in manifests:
        registry.install(manifest)
    bench = SkillBench(db)
    runner = SkillRunner(registry, _FakeTools(behaviour), bench=bench,
                         tickets=RepairTicketStore(db), actor="owner")
    return runner, bench, db


def test_skill_tool_returning_none_succeeds():
    from nomorals.core.result import Ok
    runner, bench, db = _skill_runner(
        {"nothing": lambda kw: Ok(None)},
        [{"name": "none_skill", "version": "1.0.0",
          "tools": ["nothing"], "description": "returns None"}])
    result = runner.run("none_skill", {})
    assert result.ok is True
    assert result.steps[0].attempts == 1  # not retried as failure
    db.close()


def test_skill_retry_markers_case_insensitive():
    from nomorals.skills.runner import SkillRunner
    policy = {"non_retryable_errors": ["PERMANENT"],
              "retryable_errors": ["Transient"]}
    assert SkillRunner._should_retry("permanent boom", policy) is False
    assert SkillRunner._should_retry("TRANSIENT boom", policy) is True


def test_continued_on_error_is_not_bench_success():
    from nomorals.core.result import Err, Ok
    runner, bench, db = _skill_runner(
        {"explode": lambda kw: Err("kaboom"),
         "finish": lambda kw: Ok({"done": True})},
        [{"name": "degraded", "version": "1.0.0",
          "tools": ["explode", "finish"],
          "output_schema": {"done": "bool"},
          "on_error": [{"continue": True,
                        "fallback": {"done": False}}],
          "description": "continue past failure"}])
    result = runner.run("degraded", {})
    assert result.ok is True  # chain completed via continue-on-error
    assert result.continued_steps == [0]
    score = bench.score("degraded")
    assert score["runs"] == 1
    assert score["successes"] == 0  # degraded, never bench success
    db.close()


def test_skills_demo_and_speed_proof():
    from nomorals.skills.department import demo, speed_proof
    assert demo()["ok"] is True
    proof = speed_proof(jobs=16, workers=8, sleep_s=0.02)
    assert proof["ok"] is True
    assert proof["owner_wait_s"] < proof["serial_estimate_s"] / 2


def test_skills_run_many_parallel_per_skill():
    from nomorals.skills.department import run_many

    class _Service:
        def run(self, name, inputs, version=""):
            time.sleep(0.02)
            return {"ok": True, "name": name}

    started = time.monotonic()
    results = run_many(_Service(),
                       [{"name": f"s{i}"} for i in range(12)],
                       workers=6)
    elapsed = time.monotonic() - started
    assert [r["name"] for r in results] == [f"s{i}" for i in range(12)]
    assert elapsed < 12 * 0.02 / 2


# ── ta: real bugs ────────────────────────────────────────────────────

def test_ta_split_embargo_refuses_leakage_params():
    from nomorals.ta.data import make_synthetic, split_embargo
    df = make_synthetic(200, seed=1)
    with pytest.raises(ValueError):
        split_embargo(df, test_frac=1.5)
    with pytest.raises(ValueError):
        split_embargo(df, test_frac=0.0)
    with pytest.raises(ValueError):
        split_embargo(df, embargo_bars=-5)  # overlap = leakage
    train, test = split_embargo(df, test_frac=0.25, embargo_bars=10)
    assert train.index[-1] < test.index[0]


def test_ta_quality_report_empty_and_inversions_scored():
    import pandas as pd

    from nomorals.ta.data import make_synthetic, quality_report
    empty = quality_report(pd.DataFrame(
        columns=["open", "high", "low", "close", "volume"]))
    assert empty["bars"] == 0 and empty["verdict"] == "TRASH"
    df = make_synthetic(200, seed=2)
    assert quality_report(df)["quality_score"] >= 90
    bad = df.copy()
    bad.loc[bad.index[:40], "high"] = bad["low"].iloc[:40] - 1.0
    bad.loc[bad.index[:40], "volume"] = -5.0
    report = quality_report(bad)
    assert report["n_inversions"] >= 40
    assert report["n_negative_volume"] >= 40
    assert report["quality_score"] < 70  # impossible bars cost score


def test_ta_align_frames_how_and_volume_honesty():
    from nomorals.ta.data import align_frames, make_synthetic
    a = make_synthetic(100, seed=3)
    b = make_synthetic(100, seed=4).iloc[50:]
    with pytest.raises(ValueError):
        align_frames({"a": a, "b": b}, how="sideways")
    gapped = a.drop(a.index[40:50])
    outer = align_frames({"a": a, "g": gapped}, how="outer")
    # Bars g never traded: volume 0, never forward-filled fabrication.
    assert (outer["g"]["volume"].iloc[40:50] == 0.0).all()
    assert outer["g"]["close"].iloc[40] == gapped["close"].iloc[39]


def test_ta_feed_cache_ttl_zero_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_TA_CACHE_DIR", str(tmp_path))
    from nomorals.ta import feeds
    from nomorals.ta.data import make_synthetic
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        return make_synthetic(50, seed=5)

    feeds._cached("kraken", "BTCUSDT", "1h", 50, 0, fetch)
    assert calls["n"] == 1
    assert list(tmp_path.glob("*.pkl")) == []  # disabled = no write
    feeds._cached("kraken", "btcusdt", "1h", 50, 300, fetch)
    feeds._cached("kraken", "BTCUSDT", "1h", 50, 300, fetch)
    assert calls["n"] == 2  # case-normalised key: second was a hit
    assert feeds.cache_clear() == 1


def test_ta_demo_speed_and_analyze_many():
    from nomorals.ta.data import make_synthetic
    from nomorals.ta.department import analyze_many, demo, speed_proof
    assert demo()["ok"] is True
    assert speed_proof(symbols=6, workers=3, bars=300)["ok"] is True
    frames = {f"S{i}": make_synthetic(300, seed=20 + i)
              for i in range(4)}
    frames["BROKEN"] = make_synthetic(10, seed=99).iloc[:0]
    results = analyze_many(frames, workers=4)
    assert results["S0"]["ok"] is True
    assert results["BROKEN"]["ok"] is False  # isolated, batch survives


# ── builders: real bugs ──────────────────────────────────────────────

def test_builders_validate_sources_vendor_and_pycache(tmp_path):
    from nomorals.builders.verify import validate_sources
    (tmp_path / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    vendor = tmp_path / ".venv" / "lib"
    vendor.mkdir(parents=True)
    (vendor / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    step = validate_sources(tmp_path)
    assert step.ok is True  # vendor syntax is not the project's fault
    assert "1 files" in step.detail
    assert list(tmp_path.rglob("__pycache__")) == []
    (tmp_path / "bad.py").write_text("def bad(:\n", encoding="utf-8")
    assert validate_sources(tmp_path).ok is False


def test_builders_unknown_step_refused(tmp_path):
    from nomorals.builders.verify import build_and_verify
    with pytest.raises(ValueError, match="unknown build step"):
        build_and_verify("cli_tool", "x", tmp_path, steps=["test"])
    with pytest.raises(ValueError, match="unknown build step"):
        build_and_verify("cli_tool", "x", tmp_path, skip=["bogus"])


def test_builders_missing_project_report_explains(tmp_path):
    from nomorals.builders.verify import build_and_verify
    report = build_and_verify("cli_tool", "ghost", tmp_path,
                              steps=["validate"])
    assert report.ok is False
    assert report.broken == ["scaffold"]
    assert "not found" in report.steps[0].detail


def test_builders_empty_test_cmd_captured_not_raised(tmp_path):
    from nomorals.builders.scaffold import ScaffoldResult
    from nomorals.builders.verify import run_project_tests
    result = ScaffoldResult(kind="cli_tool", name="x",
                            project_dir=tmp_path)
    step = run_project_tests(result)
    assert step.ok is False
    assert "no test command" in step.detail


def test_builders_report_atomic_round_trip_and_coercion(tmp_path):
    from nomorals.builders.verify import BuildReport, BuildStep
    report = BuildReport(kind="cli_tool", name="x", elapsed=1.5)
    report.steps.append(BuildStep("validate", True, "a | b", 0.1))
    saved = report.save(tmp_path / "deep" / "report.json")
    loaded = BuildReport.load(saved)
    assert loaded.ok is True and loaded.steps[0].detail == "a | b"
    assert "\\|" in loaded.as_markdown()
    # Malformed fields coerce instead of crashing recovery.
    saved.write_text(json.dumps({
        "kind": "cli_tool", "name": "x", "elapsed": "junk",
        "steps": [{"name": "validate", "ok": True,
                   "elapsed": "junk", "attempts": "junk"}, "junk"]}),
        encoding="utf-8")
    coerced = BuildReport.load(saved)
    assert coerced.elapsed == 0.0
    assert len(coerced.steps) == 1
    assert coerced.steps[0].attempts == 1


TEMPLATE_MODULES = [
    "nomorals.builders.templates.bot.bot",
    "nomorals.builders.templates.bot.run",
    "nomorals.builders.templates.bot.tests.test_bot",
    "nomorals.builders.templates.cli_tool.run",
    "nomorals.builders.templates.cli_tool.tool",
    "nomorals.builders.templates.cli_tool.tests.test_tool",
    "nomorals.builders.templates.dashboard.run",
    "nomorals.builders.templates.dashboard.tests.test_dashboard",
    "nomorals.builders.templates.rest_api.run",
    "nomorals.builders.templates.rest_api.tests.test_api",
    "nomorals.builders.templates.telegram_bot.run",
    "nomorals.builders.templates.telegram_bot.tests.test_tgbot",
    "nomorals.builders.templates.webapp.run",
    "nomorals.builders.templates.webapp.tests.test_app",
]

SKILL_LIBRARY_SCRIPTS = [
    "nomorals.skills.library.bughunter.skills.offensive-osint.scripts.dashboard",
    "nomorals.skills.library.bughunter.skills.offensive-osint.scripts.h1_reference",
    "nomorals.skills.library.bughunter.skills.offensive-osint.scripts.secret_scan",
]


def _module_source_path(dotted: str):
    from pathlib import Path
    parts = dotted.split(".")[1:]  # drop "nomorals"
    return Path(__file__).resolve().parent.parent.joinpath(
        "nomorals", *parts).with_suffix(".py")


@pytest.mark.parametrize("module", TEMPLATE_MODULES
                         + SKILL_LIBRARY_SCRIPTS)
def test_shipped_template_and_library_sources_compile(module):
    """Every shipped template/library source is QA'd: it must at
    least compile cleanly as delivered to the owner."""
    path = _module_source_path(module)
    assert path.is_file(), module
    compile(path.read_bytes(), str(path), "exec", dont_inherit=True)


def test_every_template_kind_scaffolds_and_validates(tmp_path):
    """All six template kinds scaffold into runnable, valid projects
    in parallel — the builders corporation's shipped surface."""
    from nomorals.builders.department import build_many
    from nomorals.builders.scaffold import KINDS
    results = build_many([
        {"kind": kind, "name": f"demo_{kind}",
         "dest": str(tmp_path / kind),
         "steps": ["scaffold", "validate"]}
        for kind in KINDS], workers=6)
    assert [r["kind"] for r in results] == list(KINDS)
    assert all(r["ok"] for r in results), results


def test_builders_demo_speed_and_build_many(tmp_path):
    from nomorals.builders.department import build_many, demo, speed_proof
    assert demo()["ok"] is True
    proof = speed_proof(projects=4, workers=4, files_each=12)
    assert proof["ok"] is True
    assert proof["pycache_pollution"] == 0
    results = build_many([
        {"kind": "cli_tool", "name": "one", "dest": str(tmp_path / "a"),
         "steps": ["scaffold", "validate"]},
        {"kind": "cli_tool", "name": "two", "dest": str(tmp_path / "b"),
         "steps": ["scaffold", "validate"]},
        {"kind": "no_such_kind", "name": "bad",
         "dest": str(tmp_path / "c"), "steps": ["scaffold"]},
    ], workers=3)
    assert [r["ok"] for r in results] == [True, True, False]
