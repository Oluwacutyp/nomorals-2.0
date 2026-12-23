"""Wave 13 worker E: root entry corporations + spine speed evidence.

Entry: bare ``import nomorals`` must stay weightless (lazy PEP 562
surface, measured), identical objects on touch, failures named and
not cached, owner eager override, ``python -m nomorals`` exit-code
contract, robust version parsing.

Speed: agents/tools/core/media real-path proofs (saturation,
owner-lane latency, parallel vs measured serial, ordering) via
``bench.department_speed_proofs``, plus the two serial queues this
wave killed — redteam ``run_suite`` and the swarm pool pump.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import pytest


def _fresh(code: str, env_extra: dict | None = None) -> str:
    env = {"HOME": "/tmp", "NM_HOME": "/tmp/nm-w13e-test",
           "PATH": os.environ.get("PATH", "")}
    env.update(env_extra or {})
    return subprocess.check_output(
        [sys.executable, "-c", code], text=True, env=env,
        cwd=os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))


# ── entry corporation ───────────────────────────────────────────────

def test_bare_import_is_weightless():
    out = _fresh(
        "import sys, nomorals;"
        "heavy=[m for m in ('nomorals.family','nomorals.location',"
        "'nomorals.offline','nomorals.organs_bus',"
        "'nomorals.tier0_rollback','nomorals.cmdline')"
        " if m in sys.modules];"
        "print(len(sys.modules), heavy, nomorals.__version__)")
    count, heavy, version = out.split(None, 2)
    # Was 163 modules / ~297ms median; now stdlib + version only.
    assert int(count) < 100, out
    assert heavy == "[]", out
    assert version.strip() == "0.1.0"


def test_lazy_surface_identical_objects_and_stats():
    out = _fresh(
        "import nomorals;"
        "from nomorals.organs_bus import PersistedBus;"
        "assert nomorals.PersistedBus is PersistedBus;"
        "from nomorals import family, rollback;"
        "import nomorals.family as fam;"
        "assert family is fam;"
        "st=nomorals.entry_status();"
        "assert st['ok'] and 'PersistedBus' in st['loaded'], st;"
        "assert nomorals.lazy_load_stats()['PersistedBus']['loads']==1;"
        "print('ok', sorted(nomorals.__all__))")
    assert out.startswith("ok")


def test_lazy_failure_named_not_cached(monkeypatch):
    import nomorals

    monkeypatch.setitem(
        nomorals._LAZY, "w13_broken", ("no_such_module_w13", None))
    with pytest.raises(ImportError, match="w13_broken"):
        nomorals.__getattr__("w13_broken")
    assert "w13_broken" not in vars(nomorals)
    stats = nomorals.lazy_load_stats()["w13_broken"]
    assert stats["failures"] == 1 and "no_such_module" in (
        stats["last_error"])
    # Fix the cause: retry succeeds (failure was not cached).
    monkeypatch.setitem(
        nomorals._LAZY, "w13_broken", ("family", None))
    assert nomorals.__getattr__("w13_broken") is nomorals.family
    del vars(nomorals)["w13_broken"]


def test_eager_owner_override():
    out = _fresh(
        "import sys, nomorals;"
        "print('nomorals.family' in sys.modules,"
        " nomorals.entry_status()['loaded'])",
        {"NM_EAGER_ENTRY": "1"})
    assert out.startswith("True"), out
    assert "family" in out and "PersistedBus" in out


def test_preload_reports_per_name():
    import nomorals

    result = nomorals.preload("family", "no_such_name_w13")
    assert result == {"family": True, "no_such_name_w13": False}


def test_cli_facade_surface_and_thread_safe_load():
    import nomorals.cli as cli

    surface = cli.surface()
    assert surface["lazy_names"] > 100
    results: list = []
    threads = [threading.Thread(
        target=lambda: results.append(cli.main)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(results) == 8
    assert all(r is results[0] for r in results)
    assert cli.lazy_load_stats()["main"]["loads"] >= 1


def test_main_exit_code_contract(monkeypatch):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    monkeypatch.setattr(cli, "main", lambda argv: 7)
    assert entry.main([]) == 7

    def interrupt(argv):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "main", interrupt)
    assert entry.main([]) == 130

    def boom(argv):
        raise RuntimeError("w13 boom")

    monkeypatch.setattr(cli, "main", boom)
    monkeypatch.delenv("NM_TRACEBACK", raising=False)
    assert entry.main([]) == 1
    monkeypatch.setenv("NM_TRACEBACK", "1")
    with pytest.raises(RuntimeError, match="w13 boom"):
        entry.main([])


def test_version_parsing():
    from nomorals.version import (parse_version, version_info,
                                  version_tuple)

    assert str(version_info) == "0.1.0"
    assert version_tuple == (0, 1, 0)
    assert parse_version("v1.2").minor == 2
    rc = parse_version("2.0.0-rc.3")
    assert (rc.major, rc.releaselevel, rc.serial) == (
        2, "candidate", 3)
    assert parse_version("3.1.4+build.9").patch == 4
    with pytest.raises(ValueError, match="unparseable"):
        parse_version("not-a-version")


# ── serial queues killed ────────────────────────────────────────────

def _scenario(i: int, unit_s: float = 0.08):
    from nomorals.agents.redteam import AttackScenario

    def detect(_harness):
        time.sleep(unit_s)
        return False, "held"

    return AttackScenario(
        id=f"w13-{i}", name=f"s{i}", category="injection",
        description="d", severity="low", payload="p", target="t",
        detect=detect, make_harness=lambda: {"script": []})


def test_redteam_suite_parallel_order_and_serial_override():
    from nomorals.agents.redteam import RedTeam

    scenarios = [_scenario(i) for i in range(6)]
    team = RedTeam(sandbox_first=False)
    team.run_suite([_scenario(99, 0.01)], workers=1)  # warm imports
    started = time.perf_counter()
    parallel = team.run_suite(scenarios, workers=6, owner=True)
    parallel_s = time.perf_counter() - started
    assert [f.scenario_id for f in parallel.findings] == [
        f"w13-{i}" for i in range(6)]
    assert len(parallel.passed) == 6
    started = time.perf_counter()
    serial = team.run_suite(scenarios, workers=1)
    serial_s = time.perf_counter() - started
    assert len(serial.passed) == 6
    assert parallel_s < serial_s * 0.6, (parallel_s, serial_s)


def test_swarm_pool_concurrent_jobs_and_atomic_claim(tmp_path):
    from nomorals.media.download_swarm import (SwarmDownloader,
                                               SwarmPool,
                                               SwarmQueue)

    data = bytes(range(256)) * (1 << 14)  # 4 MiB

    def head(_url):
        return {"status": 200, "etag": "w13", "last_modified": "x",
                "content_length": str(len(data)),
                "accept_ranges": "bytes"}

    def stream(_url, start, end, headers=None):
        size = (end + 1 if end is not None else len(data)) - start
        time.sleep(0.05 * max(1, size >> 20))
        yield data[start:(end + 1 if end is not None else None)]

    queue = SwarmQueue(tmp_path / "q.json")
    ids = [queue.enqueue(f"https://proof.invalid/{i}.bin",
                         tmp_path / f"j{i}.bin", workers=1,
                         min_swarm_bytes=1) for i in range(4)]
    # Atomic claim: exactly one winner per job.
    assert queue.claim(ids[0]) is True
    assert queue.claim(ids[0]) is False
    queue.mark(ids[0], "queued")  # hand it back to the pool

    pool = SwarmPool(
        queue,
        downloader=SwarmDownloader(head=head,
                                   get_range_stream=stream),
        workers=4, job_concurrency=4)
    started = time.perf_counter()
    pool.start()
    try:
        deadline = started + 15
        while time.perf_counter() < deadline:
            if len(queue.list_jobs("done")) == 4:
                break
            time.sleep(0.02)
    finally:
        pool.stop()
    elapsed = time.perf_counter() - started
    assert len(queue.list_jobs("done")) == 4
    # Serial drain would be 4 jobs x 0.2s of transfer alone.
    assert elapsed < 0.55, elapsed
    for i in range(4):
        assert (tmp_path / f"j{i}.bin").read_bytes() == data


# ── department speed evidence ───────────────────────────────────────

def test_department_speed_proofs_all_spine_departments(tmp_path,
                                                        monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals import bench

    result = bench.department_speed_proofs(unit_s=0.03)
    assert result["ok"], result
    proofs = result["proofs"]
    assert set(proofs) == {"core", "tools", "agents", "media"}
    for name, proof in proofs.items():
        assert proof["ok"], proof
        assert proof["parallel_s"] < proof["serial_s"], proof
        assert proof["speedup"] and proof["speedup"] > 1.4, proof
    assert proofs["core"]["per_key_fifo_ok"]
    assert proofs["core"]["owner_wait_s_under_saturation"] < 0.3
    assert proofs["tools"]["owner_wait_s_under_saturation"] < 0.3
    assert proofs["agents"]["order_preserved"]
    assert proofs["media"]["bytes_ok"]
    # Learning wiring: verdicts recorded under each department.
    from nomorals.core.department_learning import (
        department_learning_stats, flush)

    flush()
    for name in proofs:
        stats = department_learning_stats(name)
        assert stats["known"] and stats["total"] >= 1, (name, stats)
        assert any(a["action"] == "speed_proof"
                   for a in stats["actions"]), stats
