"""Wave 22 builder C: tech-radar producers + daily ladder wiring.

Local/scripted only -- no network, no credentials, no real provider
calls.  Scripted seams are labelled as such in the reports they feed.
"""
from __future__ import annotations

import json

from nomorals.capability_ladder.daily import (
    DAILY_JOB,
    TICK_TOOL,
    ensure_daily_ladder,
    ensure_daily_ladder_job,
    run_daily_tick,
)
from nomorals.capability_ladder.evolution import load_history
from nomorals.core.lanes import IDLE_CATEGORIES
from nomorals.tech_radar import TechRadar, TechRadarDepartment
from nomorals.tech_radar.producers import (
    DepartmentBenchmarkProducer,
    DependencyDriftProducer,
    LiveFetcherProducer,
    PlatformMatrixProducer,
    ProducerContext,
    StaleAssumptionProducer,
    default_producers,
    ladder_inputs,
    producer_idle_schedule,
    run_local_producers,
    run_producers,
    write_ladder_inputs,
)

NOW = 1_800_000_000.0


def _mini_repo(tmp_path):
    pkg = tmp_path / "nomorals" / "community"
    pkg.mkdir(parents=True)
    (pkg / "census.py").write_text(
        "MAX_MEMBERS = 200\n"
        "MAX_GROUPS = 50\n"
        "MAX_PINS = 10\n"
        "# Bot API cannot list group members, workaround: infer\n"
        "# telegram message cap is 4096 chars\n"
        "x = 1\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nrequires-python = ">=3.11"\n'
        'dependencies = ["alpha>=1.0,<2", "beta>=1.0"]\n'
        '[project.optional-dependencies]\n'
        'media = ["gamma>=2.0,<3", "delta>=1.0,<2"]\n',
        encoding="utf-8")
    return tmp_path


# ------------------------------------------------------------- producers

def test_stale_assumption_producer_real_findings(tmp_path):
    repo = _mini_repo(tmp_path)
    producer = StaleAssumptionProducer()
    signals = producer.produce(ProducerContext(repo_root=repo,
                                               clock=lambda: NOW))
    assert producer.last_scan["files_scanned"] == 1
    assert producer.last_scan["findings"] >= 4
    names = " ".join(s.name for s in signals)
    assert "limit constants" in names
    assert all(dict(s.raw)["provenance"] == "local_code_side"
               for s in signals)
    assert all(s.source.startswith("producer:") for s in signals)
    assert any("census.py:" in ev for s in signals for ev in s.evidence)


def test_dependency_drift_breaking_unbounded_absent(tmp_path):
    repo = _mini_repo(tmp_path)
    installed = {"alpha": "2.5", "beta": "1.4"}.get
    producer = DependencyDriftProducer(installed=installed)
    signals = producer.produce(ProducerContext(repo_root=repo,
                                               clock=lambda: NOW))
    assert producer.last_scan == {"declared": 4, "installed": 2,
                                  "out_of_bound": 1, "unbounded": 1,
                                  "absent": 2}
    breaking = [s for s in signals if s.breaking]
    assert len(breaking) == 1 and "alpha" in breaking[0].name
    assert any("without an upper bound" in s.name for s in signals)
    assert any("self-provisioning candidate" in s.name
               and "media" in s.name for s in signals)


def test_platform_matrix_injected_gap():
    producer = PlatformMatrixProducer(matrix={
        "list members": {"telegram": True, "whatsapp": False,
                         "discord": True},
        "polls": {"telegram": True, "whatsapp": True,
                  "discord": True},
    }, surfaces=("telegram", "whatsapp", "discord"))
    signals = producer.produce(ProducerContext(clock=lambda: NOW))
    assert len(signals) == 1
    assert "list members" in signals[0].name
    assert "whatsapp" in signals[0].name
    assert producer.last_scan["matrix_source"] == "injected"


def test_department_benchmark_wants_and_gap():
    radar = TechRadar(clock=lambda: NOW)
    producer = DepartmentBenchmarkProducer(benchmarks={
        "llm": {"metric": "reasoning", "ours": 0.7, "best": 0.9,
                "best_name": "best existing"}})
    signals = producer.produce(ProducerContext(
        radar=radar, clock=lambda: NOW))
    assert any("be-first gap" in s.name for s in signals)
    bench = [s for s in signals if "benchmark gap" in s.name]
    assert len(bench) == 1 and "0.7" in bench[0].name


def test_run_producers_dedupe_gate_hook_and_error_surface(tmp_path):
    repo = _mini_repo(tmp_path)
    radar = TechRadar(clock=lambda: NOW)
    ctx = ProducerContext(repo_root=repo, radar=radar,
                          clock=lambda: NOW)
    hooked = []
    report = run_producers(
        radar, [StaleAssumptionProducer()],
        ctx=ctx,
        gate_hook=lambda sig, ev: hooked.append(sig.id) or
        {"gate": "capability_proven", "threshold": 0.5})
    assert report["new"] == report["emitted"] > 0
    assert len(hooked) == report["new"]
    assert report["gate_hook"][0]["gate"] == "capability_proven"
    again = run_producers(radar, [StaleAssumptionProducer()], ctx=ctx)
    assert again["new"] == 0
    assert again["duplicates"] == again["emitted"]

    class Broken:
        name = "broken"
        provenance = "local_code_side"
        def produce(self, ctx):
            raise RuntimeError("boom")

    report = run_producers(radar, [Broken(),
                                   DepartmentBenchmarkProducer()],
                           ctx=ctx)
    assert report["errors"] and "boom" in report["errors"][0]["error"]
    assert report["producers"]["department_benchmark_gaps"]["new"] > 0


def test_producer_budget_and_owner_unlimited(tmp_path):
    repo = _mini_repo(tmp_path)
    producer = StaleAssumptionProducer()
    capped = producer.produce(ProducerContext(
        repo_root=repo, clock=lambda: NOW, budget=1))
    assert len(capped) == 1
    unlimited = producer.produce(ProducerContext(
        repo_root=repo, clock=lambda: NOW, budget=1,
        owner_override=True))
    assert len(unlimited) > 1


def test_live_fetcher_plugs_into_same_interface():
    producer = LiveFetcherProducer("mtproto-layers", lambda: [
        {"name": "MTProto layer 999", "kind": "protocol_layer",
         "external_id": "layer-999", "capabilities": ["list members"],
         "departments": ["community"], "maturity": "stable",
         "trust": 0.95}])
    radar = TechRadar(clock=lambda: NOW)
    report = run_producers(radar, [producer],
                           ctx=ProducerContext(radar=radar,
                                               clock=lambda: NOW))
    assert report["new"] == 1
    assert report["producers"]["live:mtproto-layers"]["provenance"] \
        == "live_fetcher"
    # never auto-registered in the default set
    assert all(p.provenance == "local_code_side"
               for p in default_producers())


def test_ladder_inputs_real_counts_no_invented_lags(tmp_path):
    repo = _mini_repo(tmp_path)
    radar = TechRadar(clock=lambda: NOW)
    run_producers(radar, default_producers(),
                  ctx=ProducerContext(repo_root=repo, radar=radar,
                                      clock=lambda: NOW))
    inputs = ladder_inputs(radar, now=NOW)
    assert inputs["signals"] == len(radar.signals) > 0
    # local signals have no external availability date -> no lags
    assert inputs["adoption_lags_days"] == []
    out = tmp_path / "inputs.json"
    write_ladder_inputs(radar, out, now=NOW)
    assert json.loads(out.read_text())["stale_assumptions"] == \
        inputs["stale_assumptions"]


def test_run_local_producers_standalone(tmp_path):
    repo = _mini_repo(tmp_path)
    state = tmp_path / "state"
    report = run_local_producers(repo_root=repo, state_dir=state,
                                 clock=lambda: NOW)
    assert report["new"] > 0 and not report["errors"]
    assert (state / "inputs.json").exists()
    assert (state / "ledger.jsonl").exists()
    second = run_local_producers(repo_root=repo, state_dir=state,
                                 clock=lambda: NOW)
    assert second["new"] == 0  # durable dedupe across runs


def test_producer_idle_schedule_labelled():
    specs = producer_idle_schedule()
    assert len(specs) == 1
    spec = specs[0]
    assert spec.category in IDLE_CATEGORIES
    assert spec.label.startswith(f"idle:{spec.category}:tech_radar:")
    assert spec.preemptible and spec.cooperative
    dept = TechRadarDepartment()
    names = {s.name for s in dept.idle_schedule(include_producers=True)}
    assert "tech_radar_producers" in names
    assert "tech_radar_producers" not in {
        s.name for s in dept.idle_schedule()}


# --------------------------------------------------------- daily wiring

class FakeCanonicalScheduler:
    """Duck canonical scheduler: ensure_job upsert by name."""

    def __init__(self):
        self.jobs = {}

    def ensure_job(self, name, spec, payload_kind, payload, **policies):
        status = "updated" if name in self.jobs else "created"
        self.jobs[name] = {"id": f"job-{len(self.jobs) + 1}",
                           "name": name, "spec": spec,
                           "payload_kind": payload_kind,
                           "payload": payload, "policies": policies}
        return {"status": status, "id": self.jobs[name]["id"]}


class FakeRegistry:
    def __init__(self):
        self.tools = {}
        self.extensions = []

    def register_capability_extension(self, capability):
        self.extensions.append(capability)

    def register(self, name, **kw):
        def deco(fn):
            self.tools[name] = (fn, kw)
            return fn
        return deco


def test_ensure_daily_job_canonical_and_refusal():
    scheduler = FakeCanonicalScheduler()
    first = ensure_daily_ladder_job(scheduler)
    assert first["scheduled"] and first["name"] == DAILY_JOB
    job = scheduler.jobs[DAILY_JOB]
    assert job["spec"] == "cron 17 3 * * *"
    assert job["payload"] == {"tool": TICK_TOOL, "args": {}}
    assert job["policies"]["routine"] is True
    assert job["policies"]["overlap_policy"] == "skip"
    second = ensure_daily_ladder_job(scheduler)
    assert second["already_scheduled"]  # idempotent upsert

    class Legacy:
        def schedule_cron(self, *a):
            pass
    refused = ensure_daily_ladder_job(Legacy())
    assert not refused["scheduled"] and "non-canonical" in refused["error"]


def test_register_tick_tool_and_ensure_both():
    registry = FakeRegistry()
    scheduler = FakeCanonicalScheduler()
    out = ensure_daily_ladder(scheduler, registry)
    assert out["tool"] == TICK_TOOL and not out["errors"]
    assert out["job"]["scheduled"]
    fn, kw = registry.tools[TICK_TOOL]
    assert kw["result_protocol"] == "dict_ok"
    assert registry.extensions == ["sys.capability_ladder"]


def _scripted_payload(verdict="regressing", alert=True):
    def runner(**kw):
        return ({
            "alert": alert,
            "alert_reasons": [f"velocity verdict {verdict}"] if alert
            else [],
            "baseline": {"missions_passed_heldout": 1,
                         "missions_total": 2,
                         "claim_level": "local_slice_only"},
            "velocity": {"verdict": verdict},
            "tech_radar_inputs": {"present": True},
            "claim_level": "local_slice_only",
            "mission_failures": [
                {"mission": "m1", "passed_heldout": False,
                 "score": 0.4, "failure_categories": ["planning"],
                 "strategy_change": "plan before acting"}],
        }, 2 if alert else 0)
    return runner


def test_daily_tick_failure_learning_on_regression(tmp_path):
    state = tmp_path / "ladder"
    report = run_daily_tick(
        state_dir=state, recorded_at=NOW,
        daily_runner=_scripted_payload(),
        producer_runner=lambda: {"emitted": 3, "new": 3,
                                 "duplicates": 0, "errors": [],
                                 "ladder_inputs": {"stale_assumptions": 1}})
    assert report["provenance"] == "scripted"  # labelled, not real
    assert not report["ok"] and report["exit_code"] == 2
    assert report["velocity_verdict"] == "regressing"
    learning = report["failure_learning"]
    assert learning and learning["mission_failures"][0]["mission"] == "m1"
    lines = (state / "failure_learning.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["kind"] == "failure_learning"


def test_daily_tick_disabled_marker_and_owner_override(tmp_path):
    state = tmp_path / "ladder"
    state.mkdir()
    (state / "DISABLED").write_text("paused\n")
    skipped = run_daily_tick(
        state_dir=state, daily_runner=_scripted_payload(alert=False),
        producer_runner=lambda: {})
    assert skipped["ok"] and skipped["skipped"] == "disabled_marker"
    forced = run_daily_tick(
        state_dir=state, owner_override=True, unlimited=True,
        daily_runner=_scripted_payload(verdict="evolving", alert=False),
        producer_runner=lambda: {"emitted": 0, "new": 0,
                                 "duplicates": 0, "errors": []})
    assert forced["ok"] and forced["owner_override"]
    assert forced["failure_learning"] is None


def test_daily_tick_one_mission_end_to_end(tmp_path):
    """Standalone proof: real producers (mini repo) + one real ladder
    mission through the daily tick; velocity ledger appended."""
    from nomorals.capability_ladder.variants import MISSIONS
    repo = _mini_repo(tmp_path)
    state = tmp_path / "ladder"
    report = run_daily_tick(
        state_dir=state, repo_root=repo, nm_home=tmp_path / "nm",
        missions=[MISSIONS[0]], recorded_at=NOW)
    assert report["provenance"] == "local_slice"
    assert report["producers"]["new"] > 0
    assert report["baseline"]["missions_total"] == 1
    history = load_history(state)
    assert len(history["entries"]) == 1
    entry = history["entries"][0]
    assert entry["stale_assumptions"] is not None  # producer-fed
    assert entry["claim_level"] == "local_slice_only"
    # first run: insufficient history is an alert, failure-learning
    # record written -- named, never silent
    assert report["velocity_verdict"] == "insufficient_history"
    assert report["failure_learning"] is not None
