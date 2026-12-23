"""Wave 7 worker B: learning + power departments to corporation grade.

Covers both department organs (specialist registry covering every
module, capability invariant across profiles — and for power across
degradation levels — profile sizing with owner override, parallel
priority lanes with per-key FIFO + reserved owner lane, learning
with true labels, metrics/health/doctor/QA, standalone proof,
speed proof), the bug fixes (NM_HOME registry path, parallel
research, extraction inside sections, atomic registry upsert,
frontier rotation, reverify demotion, fair poll class
starvation, thread-safe monitor/ledger/backoff, injectable
thermal root, config clamps), and the tool surfaces.
Isolated: temp NM_HOME, synthetic samplers/researchers, temp DBs,
no network/credentials/live box.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Learning ledger + stores land in a temp home, never real."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for key in list(os.environ):
        if key.startswith(("NM_POWER_", "NM_LEARNING_", "NM_LEARN_")):
            monkeypatch.delenv(key, raising=False)
    yield


def _module_files(package: str) -> set[str]:
    root = Path(__file__).resolve().parent.parent / "nomorals" / package
    return {p.stem for p in root.glob("*.py")}


# ---------------------------------------------------------------------------
# Learning department
# ---------------------------------------------------------------------------

def test_learning_registry_owns_capabilities_and_covers_modules():
    from nomorals.learning import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert set(dept.MODULES) == _module_files("learning")
    assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.learning")
        assert spec["capabilities"] and spec["backends"]


def test_learning_capability_invariant_and_owner_override(monkeypatch):
    from nomorals.learning import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    monkeypatch.setenv("NM_LEARNING_WORKERS", "64")
    monkeypatch.setenv("NM_LEARNING_OWNER_RESERVE", "8")
    sizing = dept.learning_sizing("termux")
    assert sizing["workers"] == 64  # owner override, unlimited
    assert sizing["owner_reserve"] == 8
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


def test_learning_teach_and_failure_label(tmp_path):
    from nomorals.learning import department as dept

    db = str(tmp_path / "learning.db")
    module = dept._synthetic_module_db(db)
    out = dept.teach("greeting craft", module=module, db=db,
                     researcher=dept.synthetic_researcher)
    assert out["ok"] is True
    assert out["report"]["learned"] >= 1
    empty = dept.teach("", db=db, researcher=dept.synthetic_researcher)
    assert empty["ok"] is False
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["successes"] >= 1
    assert stats["shared"]["failures"] >= 1  # true label, not success
    assert "evolution_targets" in stats


def test_learning_true_labels():
    from nomorals.core.department_learning import classify_outcome
    from nomorals.learning import department as dept

    assert classify_outcome(False, "x", "errored") == "errored"
    assert classify_outcome(False, "", "denied") == "denied"
    assert classify_outcome(True, "", "permission") == "permission"
    assert classify_outcome(False, "", "stale") == "stale"
    denied = dept.record_learning_outcome(
        "teach", False, detail="owner-only surface", status="denied")
    assert denied["label"] == "denied"
    assert denied["success"] is False
    stats = dept.learning_stats()["shared"]
    assert stats["access"]["denied"] >= 1
    assert stats["failures"] == 0  # denied is never department failure


def test_learning_batch_parallel_order_isolation_owner_lane(tmp_path):
    from nomorals.learning import department as dept

    db = str(tmp_path / "learning.db")
    module = dept._synthetic_module_db(db)
    with dept.LearningPipeline(workers=4, owner_reserve=1) as pipe:
        batch = pipe.teach_many(
            [f"craft {i}" for i in range(6)], module=module, db=db,
            researcher=dept.synthetic_researcher)
        assert len(batch) == 6
        assert all(row["ok"] for row in batch)
        assert [r["report"]["area"] for r in batch] == [
            f"craft {i}" for i in range(6)]
        mixed = pipe.teach_many(
            ["", "craft mixed"], module=module, db=db,
            researcher=dept.synthetic_researcher)
        assert mixed[0]["ok"] is False
        assert mixed[1]["ok"] is True
        blockers = [pipe.submit(lambda: time.sleep(0.5),
                                background=True)
                    for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        result = pipe.submit(lambda: "owner-done",
                             owner=True).result(timeout=5)
        assert result == "owner-done"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)
        assert pipe.stats()["lanes"]["workers"] == 4


def test_learning_per_key_fifo():
    from nomorals.learning import department as dept

    order: list[int] = []
    lock = threading.Lock()

    def work(i: int) -> None:
        time.sleep(0.02 * (3 - i))  # later items would finish first
        with lock:
            order.append(i)

    with dept.LearningPipeline(workers=4, owner_reserve=1) as pipe:
        futures = [pipe.submit(lambda i=i: work(i), key="same-area")
                   for i in range(3)]
        for future in futures:
            future.result(timeout=5)
    assert order == [0, 1, 2]  # per-key FIFO despite parallel lanes


def test_learning_health_doctor_qa_self_test_speed():
    from nomorals.learning import department as dept

    assert dept.health()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.qa_self_check()["ok"] is True
    proof = dept.self_test()
    assert proof["ok"] is True, proof["checks"]
    speed = dept.speed_proof(areas=12, workers=6)
    assert speed["batch_ok"] == 12
    assert speed["lane_batch_s"] < speed["serial_s"]
    assert speed["owner_wait_s_under_saturation"] < 0.3


def test_learning_tool_surface_and_dispatch():
    from nomorals.learning import department as dept
    from nomorals.tools.learning_department import register

    tools: dict = {}

    class _Registry:
        context = None

        def register(self, name, description="", capability=None,
                     parameters=None):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    assert set(tools) == {"learning_department"}
    fn = tools["learning_department"]
    assert fn(action="health")["ok"] is True
    assert fn(action="metrics")["ok"] is True
    assert fn(action="learning")["ok"] is True
    assert fn(action="qa")["ok"] is True
    assert fn(action="frobnicate")["ok"] is False
    assert dept.run_learning_department("capabilities")["ok"] is True
    with pytest.raises(ValueError):
        dept.run_learning_department("frobnicate")


# -- learning bug fixes -------------------------------------------------------

def test_registry_path_honours_nm_home(tmp_path, monkeypatch):
    from nomorals.learning.config import default_registry_path

    monkeypatch.setenv("NM_HOME", str(tmp_path / "custom-home"))
    assert default_registry_path() == str(
        tmp_path / "custom-home" / "data" / "learning.db")


def test_extract_steps_inside_sections_and_cookie_technique():
    from nomorals.learning.extract import extract_techniques
    from nomorals.learning.research import Source

    sources = [Source(
        url="https://example.invalid/cookies", title="Cookies",
        text=("# Use HTTP cookies safely\n"
              "Cookies carry session state; a long section about "
              "cookie flags, cookie expiry and cookie consent "
              "mechanics in real browsers today.\n"
              "1. Set the Secure flag on every cookie\n"
              "- Rotate cookie secrets regularly\n"))]
    names = [d["name"] for d in extract_techniques(sources)]
    assert any("cookies safely" in n for n in names)
    assert any("Secure flag" in n for n in names)  # step in section
    assert any("Rotate cookie" in n for n in names)  # bullet too


def test_registry_atomic_upsert_under_parallel_record(tmp_path):
    from nomorals.learning.registry import LearnedRegistry

    registry = LearnedRegistry(str(tmp_path / "r.db"))
    skill = {"name": "Same trick", "module": "m", "status": "learned",
             "technique": "t", "implementation": {}, "sources": [],
             "verification": {"ok": True}, "verify_path": ""}
    errors: list[Exception] = []

    def record() -> None:
        try:
            for _ in range(20):
                registry.record_skill(dict(skill))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=record) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert registry.counts()["learned"] == 1


def test_frontier_rotation_and_reverify_demotion(tmp_path):
    from nomorals.learning.registry import LearnedRegistry

    registry = LearnedRegistry(str(tmp_path / "r.db"))
    registry.add_frontier("alpha craft", "https://a.invalid")
    registry.add_frontier("beta craft", "https://b.invalid")
    registry.note_frontier_attempt("alpha craft")
    assert registry.frontier()[0]["area"] == "beta craft"
    registry.record_skill({
        "name": "Orphan trick", "module": "m", "status": "learned",
        "technique": "t", "implementation": {}, "sources": [],
        "verification": {"ok": True},
        "verify_path": "no.such.module:verify"})
    out = registry.reverify("m", "Orphan trick")
    assert out["ok"] is False
    assert out["status"] == "stale"  # proof path gone = not learned
    assert registry.get_skill("m", "Orphan trick")["status"] == "stale"


def test_implement_hook_failure_is_recorded(tmp_path):
    from nomorals.learning.learner import UniversalLearner
    from nomorals.learning.registry import (
        LearnedRegistry, ModuleRegistration)
    from nomorals.learning.research import Source

    db = str(tmp_path / "r.db")
    registry = LearnedRegistry(db)
    # learn_config() takes no technique argument -> hook raises.
    registry.upsert_module(ModuleRegistration(
        "badhook", interests=["x"],
        verify="nomorals.learning.demo:verify_hello_skill",
        implement="nomorals.learning.config:learn_config"))
    learner = UniversalLearner(
        db, researcher=lambda area, max_sources=0: [Source(
            url="https://example.invalid/x", title="X",
            text="# Do the thing\nDo it well and completely.\n")])
    report = learner.learn("x", module="badhook")
    # hook raises -> refused AND recorded in the registry
    assert report["learned"] == 0
    assert report["rejected"] >= 1
    assert registry.counts()["rejected"] >= 1


def test_research_parallel_and_fetch_failure_keeps_snippet(monkeypatch):
    import nomorals.learning.research as research

    class _Hit:
        def __init__(self, url):
            self.provenance = {"url": url}
            self.title = url
            self.snippet = f"snippet {url}"

    class _Spine:
        def search(self, query):
            time.sleep(0.05)
            return type("R", (), {"hits": [
                _Hit("https://example.invalid/a"),
                _Hit("https://example.invalid/b")]})()

    import sys
    import types

    spine_mod = types.ModuleType("nomorals.search.spine")
    spine_mod.SearchSpine = _Spine
    monkeypatch.setitem(sys.modules, "nomorals.search.spine", spine_mod)
    web_mod = types.ModuleType("nomorals.tools.web")

    def _extract(url, max_chars=0):
        if url.endswith("/a"):
            raise RuntimeError("dead page")
        return {"title": "B", "text": "body b"}

    web_mod.web_extract = _extract
    monkeypatch.setitem(sys.modules, "nomorals.tools.web", web_mod)
    started = time.perf_counter()
    sources = research.default_research("craft")
    elapsed = time.perf_counter() - started
    assert [s.url for s in sources] == [
        "https://example.invalid/a", "https://example.invalid/b"]
    assert sources[0].snippet  # dead fetch keeps discovered evidence
    assert sources[1].text == "body b"
    assert elapsed < 0.14  # 3 queries in parallel, not serial 0.15+


# ---------------------------------------------------------------------------
# Power department
# ---------------------------------------------------------------------------

def test_power_registry_owns_capabilities_and_covers_modules():
    from nomorals.power import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert set(dept.MODULES) == _module_files("power")
    assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.power")
        assert spec["capabilities"] and spec["backends"]


def test_power_capability_invariant_across_profile_and_degradation(
        monkeypatch):
    from nomorals.power import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        for level in range(4):
            cell = matrix["profiles"][kind][f"level_{level}"]
            assert cell["capabilities"] == list(dept.CAPABILITIES)
    degraded = dept.power_sizing("workstation", degradation_level=3)
    full = dept.power_sizing("workstation", degradation_level=0)
    assert degraded["workers"] < full["workers"]  # scheduling adapts
    assert degraded["capabilities"] == full["capabilities"]
    monkeypatch.setenv("NM_POWER_DEPT_WORKERS", "64")
    pinned = dept.power_sizing("termux", degradation_level=3)
    assert pinned["workers"] == 64  # owner pin wins even degraded
    assert pinned["capabilities"] == list(dept.CAPABILITIES)


def test_power_true_labels_and_learning():
    from nomorals.core.department_learning import classify_outcome
    from nomorals.power import department as dept

    assert classify_outcome(False, "x", "errored") == "errored"
    assert classify_outcome(False, "", "denied") == "denied"
    assert classify_outcome(True, "", "permission") == "permission"
    assert classify_outcome(False, "", "stale") == "stale"
    dept.record_power_outcome("dispatch", True, detail="ok")
    dept.record_power_outcome("dispatch", False, detail="boom",
                              status="errored")
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["successes"] >= 1
    assert stats["shared"]["failures"] >= 1
    assert "evolution_targets" in stats


def test_power_batch_owner_lane_and_isolation(tmp_path):
    from nomorals.power import department as dept

    sched = dept.synthetic_scheduler(str(tmp_path / "p.db"), level=0)
    with dept.PowerPipeline(workers=4, owner_reserve=1) as pipe:
        specs = [{"task_type": f"batch-{i}",
                  "power_class": ("light", "medium", "heavy")[i % 3],
                  "subsystem": f"sub-{i % 3}"} for i in range(9)]
        specs.append({"task_type": "bad", "power_class": "ultra"})
        results = pipe.dispatch_many(sched, specs)
        assert sum(1 for r in results if r["ok"]) == 9
        assert results[-1]["ok"] is False
        blockers = [pipe.submit(lambda: time.sleep(0.5),
                                background=True)
                    for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        assert pipe.submit(lambda: "owner-done",
                           owner=True).result(timeout=5) == "owner-done"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)


def test_power_health_doctor_qa_self_test_speed():
    from nomorals.power import department as dept

    assert dept.health()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.qa_self_check()["ok"] is True
    proof = dept.self_test()
    assert proof["ok"] is True, proof["checks"]
    speed = dept.speed_proof(monitors=16, workers=8)
    assert speed["readings_identical"] is True
    assert speed["lane_batch_s"] < speed["serial_s"]
    assert speed["owner_wait_s_under_saturation"] < 0.3


def test_power_tool_surface_and_dispatch():
    from nomorals.power import department as dept
    from nomorals.tools.power_department import register

    tools: dict = {}

    class _Registry:
        context = None

        def register(self, name, description="", capability=None,
                     parameters=None):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    assert set(tools) == {"power_department"}
    fn = tools["power_department"]
    assert fn(action="health")["ok"] is True
    assert fn(action="metrics")["ok"] is True
    assert fn(action="learning")["ok"] is True
    assert fn(action="qa")["ok"] is True
    assert fn(action="frobnicate")["ok"] is False
    status = dept.run_power_department("status", "3")
    assert status["ok"] is True
    assert status["result"]["degradation_level"] == 3
    assert status["result"]["synthetic"] is True
    with pytest.raises(ValueError):
        dept.run_power_department("frobnicate")


# -- power bug fixes -----------------------------------------------------------

def test_fair_poll_light_flood_does_not_starve_heavy(tmp_path):
    from nomorals.power import department as dept

    sched = dept.synthetic_scheduler(str(tmp_path / "p.db"), level=0)
    for i in range(20):
        sched.dispatch(f"light-{i}", {}, power_class="light")
    heavy_id = sched.dispatch("heavy-critical", {},
                              power_class="heavy", tier="critical")
    medium_id = sched.dispatch("medium-job", {},
                               power_class="medium")
    batch = sched.poll("worker", batch=6)
    ids = {t.job_id for t in batch}
    assert heavy_id in ids
    assert medium_id in ids
    assert len(batch) == 6


def test_deferred_is_not_dropped_and_owner_force(tmp_path):
    from nomorals.power import department as dept

    sched = dept.synthetic_scheduler(str(tmp_path / "p.db"), level=3)
    sched.dispatch("heavy-critical", {}, power_class="heavy",
                   tier="critical")
    assert sched.poll("worker", batch=5) == []
    assert sched.deferred_heavy_count() == 1
    forced = sched.poll("worker", batch=5, force=True)
    assert [t.task_type for t in forced] == ["heavy-critical"]


def test_thermal_root_injectable_not_live_box(tmp_path):
    from nomorals.power.monitor import _LocalSampler

    power_root = tmp_path / "power_supply"
    thermal_root = tmp_path / "thermal"
    zone = thermal_root / "thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "temp").write_text("91000\n")
    power_root.mkdir()
    sampler = _LocalSampler(psutil_mod=None,
                            sysfs_root=str(power_root))
    sample = sampler.sample()
    # Fixture sibling thermal tree, never the host's real zones.
    assert sample.thermal_max_c == 91.0
    assert sample.thermal_state == "hot"
    empty = _LocalSampler(psutil_mod=None,
                          sysfs_root=str(tmp_path / "elsewhere"
                                         / "power_supply"))
    assert empty.sample().thermal_state is None


def test_config_clamps_and_low_battery_clamp(monkeypatch):
    from nomorals.power.config import power_config
    from nomorals.power.monitor import low_battery_pct

    monkeypatch.setenv("NM_POWER_LOW_BATTERY_PCT", "999")
    monkeypatch.setenv("NM_POWER_MAX_DEFERRALS", "-5")
    assert power_config()["low_battery_pct"] == 100.0
    assert power_config()["max_deferrals"] == 0
    assert low_battery_pct() == 100.0


def test_thread_safe_ledger_backoff_monitor():
    from nomorals.power import department as dept
    from nomorals.power.backoff import BackoffPolicy
    from nomorals.power.energy import EnergyLedger

    ledger = EnergyLedger()
    policy = BackoffPolicy(base=1.0, cap=10.0, strategy="decorrelated")
    monitor = dept.synthetic_monitor(1)
    errors: list[Exception] = []

    def hammer(i: int) -> None:
        try:
            for _ in range(100):
                ledger.record("job", 1.0, mem_mb=10.0)
                policy.next_delay(1, key=f"job-{i}")
                monitor.status()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(i,))
               for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert ledger.summary()["job"]["runs"] == 800


def test_deferred_tasks_limit(tmp_path):
    from nomorals.power import department as dept

    sched = dept.synthetic_scheduler(str(tmp_path / "p.db"), level=3)
    for i in range(10):
        sched.dispatch(f"heavy-{i}", {}, power_class="heavy",
                       tier="critical")
    assert len(sched.deferred_tasks(limit=3)) == 3
    assert len(sched.deferred_tasks()) == 10
    assert "more" in sched.summary()


def test_zero_backoff_deferral_counts_once_per_poll(tmp_path):
    """Fair-poll fill passes must not re-lease a just-deferred job
    (zero jitter delay) and escalate it within a single poll."""
    from nomorals.power import department as dept

    sched = dept.synthetic_scheduler(str(tmp_path / "p.db"), level=3)
    sched.dispatch("bulk-job", {}, power_class="light", tier="bulk")
    assert sched.poll("worker", batch=5) == []
    waiting = sched.deferred_tasks()
    assert len(waiting) == 1
    assert waiting[0]["deferred"] == 1
