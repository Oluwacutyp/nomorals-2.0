"""Wave-14 cmdline: concurrent batches, lane fairness, boot/help,
declared handler surface, and the previously untested command
modules.  Hermetic: no network, no credentials, temp NM_HOME.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import nomorals.cmdline.dispatch as dispatch
from nomorals.cmdline.department import boot_proof, speed_proof

# The 43 modules the department grader found untested: importing
# each and checking its declared handler surface is the contract
# that keeps a lazy command from rotting unseen.
UNTESTED_COMMAND_MODULES = (
    "nomorals.cmdline.commands.anime",
    "nomorals.cmdline.commands.benchmark",
    "nomorals.cmdline.commands.bet",
    "nomorals.cmdline.commands.brain",
    "nomorals.cmdline.commands.breach",
    "nomorals.cmdline.commands.cloudcam",
    "nomorals.cmdline.commands.control",
    "nomorals.cmdline.commands.core_surfaces",
    "nomorals.cmdline.commands.data",
    "nomorals.cmdline.commands.desk",
    "nomorals.cmdline.commands.director",
    "nomorals.cmdline.commands.extensions",
    "nomorals.cmdline.commands.facemcap",
    "nomorals.cmdline.commands.facemesh",
    "nomorals.cmdline.commands.finance_commerce",
    "nomorals.cmdline.commands.g2p",
    "nomorals.cmdline.commands.games",
    "nomorals.cmdline.commands.golden",
    "nomorals.cmdline.commands.immune",
    "nomorals.cmdline.commands.improve",
    "nomorals.cmdline.commands.location",
    "nomorals.cmdline.commands.markets",
    "nomorals.cmdline.commands.mcp",
    "nomorals.cmdline.commands.mind",
    "nomorals.cmdline.commands.mission",
    "nomorals.cmdline.commands.money",
    "nomorals.cmdline.commands.native",
    "nomorals.cmdline.commands.publicface",
    "nomorals.cmdline.commands.pulse",
    "nomorals.cmdline.commands.pulses",
    "nomorals.cmdline.commands.queue",
    "nomorals.cmdline.commands.recover",
    "nomorals.cmdline.commands.robot",
    "nomorals.cmdline.commands.room",
    "nomorals.cmdline.commands.scene",
    "nomorals.cmdline.commands.sentence",
    "nomorals.cmdline.commands.snapshot",
    "nomorals.cmdline.commands.studios",
    "nomorals.cmdline.commands.ticket",
    "nomorals.cmdline.commands.timeline",
    "nomorals.cmdline.commands.travel",
    "nomorals.cmdline.commands.visuals",
    "nomorals.cmdline.emit",
)


@pytest.mark.parametrize("module_name", UNTESTED_COMMAND_MODULES)
def test_command_module_imports_with_declared_surface(module_name):
    mod = importlib.import_module(module_name)
    declared = getattr(mod, "__all__", None)
    assert declared, f"{module_name} declares no __all__"
    for name in declared:
        assert hasattr(mod, name), f"{module_name}.__all__ -> {name}"
    if ".commands." in module_name and not module_name.endswith(".scene"):
        handlers = [n for n in declared if n.startswith("_cmd_")]
        assert handlers, f"{module_name} declares no _cmd_ handler"
        assert all(callable(getattr(mod, h)) for h in handlers)


def test_emit_json_and_text(capsys):
    import argparse

    from nomorals.cmdline.emit import _emit

    _emit(argparse.Namespace(json=True), {"a": 1}, "prose")
    assert '"a": 1' in capsys.readouterr().out
    _emit(argparse.Namespace(), {"a": 1}, "prose")
    assert capsys.readouterr().out.strip() == "prose"


def test_concurrent_batches_do_not_queue_behind_each_other(monkeypatch):
    """Two dispatch_many batches overlap: no batch-behind-batch queue.

    Same command name serialises *within* a batch (resource FIFO),
    so each 4-command batch takes ~4 sleeps; if batches queued
    behind each other the pair would take ~8.
    """
    lock = threading.Lock()
    state = {"in_flight": 0, "peak": 0}

    def fake_run(cmd: str) -> str:
        with lock:
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])
        try:
            time.sleep(0.15)
            return f"ran {cmd}"
        finally:
            with lock:
                state["in_flight"] -= 1

    monkeypatch.setattr(dispatch, "run_command_string", fake_run)
    # Warm dispatcher construction (settings + lane imports) so the
    # timing below measures queueing, not first-import cost; then
    # time one batch alone as the baseline.
    dispatch.dispatch_many(["profile capability"])
    t0 = time.perf_counter()
    dispatch.dispatch_many(["profile capability"] * 4)
    single_s = time.perf_counter() - t0
    state["peak"] = 0
    results: dict[str, list[str]] = {}

    def batch(name: str, cmd: str) -> None:
        results[name] = dispatch.dispatch_many([cmd] * 4)

    # Different commands per batch: same-command FIFO is global on
    # the shared lanes (by design); different commands must overlap.
    threads = [threading.Thread(target=batch, args=("a", "profile capability")),
               threading.Thread(target=batch, args=("b", "mesh shard health"))]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    elapsed = time.perf_counter() - started
    assert results["a"] == ["ran profile capability"] * 4
    assert results["b"] == ["ran mesh shard health"] * 4
    assert state["peak"] >= 2, "batches never overlapped"
    assert elapsed < single_s * 1.6, (
        f"batches queued: pair {elapsed:.2f}s vs single "
        f"{single_s:.2f}s")
    # Routed streams restored after the last batch leaves.
    assert not isinstance(sys.stdout, dispatch._ThreadRoutedStream)


def test_lane_owner_reserve_and_same_command_fifo():
    dispatcher = dispatch._CoreLaneDispatcher()
    try:
        slow = [dispatcher.submit(time.sleep, 0.4, lane="brain",
                                  owner=False, resource=f"cli:slow{i}")
                for i in range(6)]
        started = time.perf_counter()
        owner = dispatcher.submit(lambda: "owner", lane="brain",
                                  owner=True, resource="cli:profile")
        assert owner.result(timeout=5) == "owner"
        owner_wait = time.perf_counter() - started
        assert owner_wait < 0.35, \
            f"owner starved behind background: {owner_wait:.2f}s"
        order: list[int] = []
        futs = [dispatcher.submit(order.append, i, lane="deterministic",
                                  owner=True, resource="cli:fx")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        assert order == list(range(20))  # same-command FIFO
        for fut in slow:
            fut.result(timeout=5)
    finally:
        dispatcher.shutdown(wait=True)


def test_speed_and_boot_proof_exact():
    speed = speed_proof(reps=20)
    assert speed["outputs_match"] is True
    assert speed["ok"] is True
    assert speed["parse_cached_median_ms"] < 5.0
    assert speed["parser_commands"] == speed["dispatch_commands"] > 200
    boot = boot_proof()
    assert boot["ok"] is True
    assert boot["commands"] == boot["parser_commands"]


def test_fresh_process_help_imports_no_command_modules(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    script = (
        "import sys, time\n"
        "t0 = time.perf_counter()\n"
        "from nomorals.cmdline.dispatch import main\n"
        "rc = main(['--help'])\n"
        "elapsed = time.perf_counter() - t0\n"
        "loaded = [m for m in sys.modules "
        "if m.startswith('nomorals.cmdline.commands.')]\n"
        "print(f'RC={rc} ELAPSED={elapsed:.3f} LOADED={len(loaded)}')\n"
        "print(','.join(sorted(loaded)))\n"
    )
    env = {"PATH": os.environ.get("PATH", ""),
           "HOME": str(tmp_path), "NM_HOME": str(tmp_path / "nm"),
           "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run([sys.executable, "-c", script],
                          capture_output=True, text=True, env=env,
                          cwd=str(repo), timeout=60)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "RC=0" in proc.stdout
    assert "LOADED=0" in proc.stdout, proc.stdout[-500:]
    elapsed = float(proc.stdout.split("ELAPSED=")[1].split()[0])
    assert elapsed < 5.0


def test_idea_drive_inside_running_loop():
    from nomorals.cmdline.commands.idea import _drive

    async def main() -> int:
        async def work() -> int:
            await asyncio.sleep(0)
            return 42

        return _drive(work())

    assert asyncio.run(main()) == 42

    async def failing() -> None:
        async def boom() -> None:
            raise ValueError("idea boom")

        _drive(boom())

    with pytest.raises(ValueError, match="idea boom"):
        asyncio.run(failing())
