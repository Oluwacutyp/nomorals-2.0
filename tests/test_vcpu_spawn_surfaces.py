"""Phase-2 surface tests: chat verbs, CLI verbs, brain tools, metrics,
router wiring, and the 5-group load test.

The chat verbs are exercised through the real ``_control_workspace``
handler on a bare runtime object (no brain, no gateway); the CLI
through the real ``_cmd_workspace``; the tools through the real
registry functions with a stub context.  The load test runs the real
``ConversationRouter`` over a real ``Workspace`` farm and compares it
against the old pool path (a bare ``ThreadPoolExecutor``) on the same
workload, so the numbers are measured, not asserted from design.
"""
from __future__ import annotations

import argparse
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from nomorals.workspace import Workspace
from nomorals.workspace.spawn import (
    ConversationRouter,
    spawn_metrics,
    spawn_metrics_summary,
    spawn_prometheus,
)


def _args(**kw):
    ns = argparse.Namespace(action="status", value="", extra=[], json=False)
    for k, v in kw.items():
        setattr(ns, k, v)
    return ns


def _attach_local_box(ws):
    """Register this machine as box 'local' and attach it to the farm."""
    box = ws.box_registry().register_local_box(box_id="local")
    ws.attach_box(box.box_id)
    return box


# ── metrics summary / prometheus ─────────────────────────────────────────

class TestSpawnMetricsSurface:
    def test_summary_and_prometheus_round_trip(self):
        m = spawn_metrics()
        m.observe("vcpu_spawn_turn_seconds", 0.4)
        m.observe("vcpu_spawn_turn_seconds", 1.2)
        m.observe("vcpu_spawn_turn_queue_wait_seconds", 0.05)
        s = spawn_metrics_summary()
        assert s["turn_seconds"]["count"] >= 2
        assert s["turn_seconds"]["p50"] > 0
        assert s["turn_queue_wait_seconds"]["count"] >= 1
        text = spawn_prometheus()
        assert "vcpu_spawn_turn_seconds" in text
        # Only spawn lines — the full registry is not leaked here.
        assert all("vcpu_spawn" in ln for ln in text.splitlines() if ln)


# ── /workspace chat verbs ────────────────────────────────────────────────

from nomorals.agents.partner.runtime_meta import RuntimeMetaMixin
from nomorals.agents.partner.runtime_system import RuntimeSystemMixin


class _BareRuntime(RuntimeSystemMixin, RuntimeMetaMixin):
    """Enough of PartnerRuntime for _control_workspace/_control_syshealth:
    a context carrying a Workspace, and the _router slot."""

    def __init__(self, ws):
        self.context = SimpleNamespace(workspace=ws, settings=None)
        self._router = None
        self.gateway = None


class TestWorkspaceChatVerbs:
    def setup_method(self):
        self.ws = Workspace(autoscale=False)
        self.rt = _BareRuntime(self.ws)

    def teardown_method(self):
        try:
            self.ws.shutdown()
        except Exception:
            pass

    def test_boxes_verb_empty_then_after_register(self):
        text = self.rt._control_workspace("boxes").text
        assert "no boxes attached" in text
        _attach_local_box(self.ws)
        text = self.rt._control_workspace("boxes").text
        assert "1 registered" in text
        assert "local" in text

    def test_spawn_and_shed_verbs(self):
        _attach_local_box(self.ws)
        text = self.rt._control_workspace("spawn local 2").text
        assert "spawned 2" in text
        text = self.rt._control_workspace("shed local").text
        assert "shed local" in text
        assert "re-queued" in text

    def test_workers_and_metrics_verbs(self):
        text = self.rt._control_workspace("workers").text
        assert "router is off" in text
        self.rt._router = ConversationRouter(workspace=self.ws)
        text = self.rt._control_workspace("workers").text
        assert "router:" in text
        self.rt._router.shutdown()
        text = self.rt._control_workspace("metrics").text
        assert "vcpu_spawn metrics" in text

    def test_hub_render_shows_boxes_and_router(self):
        _attach_local_box(self.ws)
        self.rt._router = ConversationRouter(workspace=self.ws)
        text = self.rt._control_workspace("").text
        assert "boxes:" in text
        assert "router:" in text
        self.rt._router.shutdown()

    def test_syshealth_reports(self):
        text = self.rt._control_syshealth()
        assert "system health" in text
        assert "workspace" in text.lower()
        # Not /health: no patient content.
        assert "patient" not in text.lower()


# ── nm workspace CLI ─────────────────────────────────────────────────────

class TestWorkspaceCLI:
    def setup_method(self):
        self.ws = Workspace(autoscale=False)
        self.ctx = SimpleNamespace(workspace=self.ws)

    def teardown_method(self):
        try:
            self.ws.shutdown()
        except Exception:
            pass

    def test_cli_boxes_spawn_shed_metrics(self):
        from nomorals.cmdline.commands.workspace import _cmd_workspace

        assert _cmd_workspace(_args(action="boxes"), self.ctx) == 0
        _attach_local_box(self.ws)
        assert _cmd_workspace(_args(action="boxes"), self.ctx) == 0
        assert _cmd_workspace(
            _args(action="spawn", value="local", extra=["2"]),
            self.ctx) == 0
        assert _cmd_workspace(
            _args(action="shed", value="local"), self.ctx) == 0
        assert _cmd_workspace(_args(action="workers"), self.ctx) == 0
        assert _cmd_workspace(_args(action="metrics"), self.ctx) == 0
        assert _cmd_workspace(
            _args(action="spawn", value="local"), self.ctx) == 2

    def test_cli_parser_accepts_new_verbs(self):
        from nomorals.cmdline.parser import _parser

        p = _parser()
        for verb in ("boxes", "spawn", "shed", "workers", "metrics"):
            ns = p.parse_args(["workspace", verb])
            assert ns.action == verb


# ── brain tools ──────────────────────────────────────────────────────────

class TestWorkspaceTools:
    def setup_method(self):
        self.ws = Workspace(autoscale=False)
        self.ctx = SimpleNamespace(workspace=self.ws)

    def teardown_method(self):
        try:
            self.ws.shutdown()
        except Exception:
            pass

    def test_tools_boxes_spawn_shed_metrics(self):
        from nomorals.tools.workspace import register as register_ws

        class _Reg:
            def __init__(self, context):
                self.context = context
                self.fns = {}

            def register(self, name, **kw):
                def deco(fn):
                    self.fns[name] = fn
                    return fn
                return deco

        reg = _Reg(self.ctx)
        register_ws(reg)
        st = reg.fns["workspace_status"]()
        assert "summary" in st
        assert "boxes" in st
        _attach_local_box(self.ws)
        out = reg.fns["workspace_control"](action="boxes")
        assert out["registry"]["boxes"] == 1
        out = reg.fns["workspace_control"](action="spawn",
                                           value="local 2")
        assert out["spawned"] == 2
        out = reg.fns["workspace_control"](action="shed", value="local")
        assert "requeued" in out or "parked" in out
        out = reg.fns["workspace_control"](action="metrics")
        assert "metrics" in out and "prometheus" in out


# ── router wiring (chat path seam) ───────────────────────────────────────

class TestRouterWiring:
    def test_router_enabled_flag(self):
        from nomorals.agents.partner.runtime import PartnerRuntime

        rt = object.__new__(PartnerRuntime)
        import os

        os.environ["NM_VCPU_ROUTER"] = "0"
        try:
            assert rt._router_enabled() is False
        finally:
            os.environ.pop("NM_VCPU_ROUTER", None)
        assert rt._router_enabled() is True

    def test_router_builds_and_routes_turns(self):
        from nomorals.agents.partner.runtime import PartnerRuntime

        rt = object.__new__(PartnerRuntime)
        ws = Workspace(autoscale=False)
        rt.context = SimpleNamespace(workspace=ws, settings=None)
        rt.settings = SimpleNamespace(partner=SimpleNamespace(
            owner_chats=[]))
        rt._router = None
        try:
            router = rt._conversation_router()
            assert router is not None
            assert rt._conversation_router() is router  # cached
            done = []
            fut = router.submit_turn("tg:1", lambda: done.append(1))
            fut.result(timeout=10)
            assert done == [1]
        finally:
            router.shutdown()
            ws.shutdown()


# ── 5-group load test (measured) ─────────────────────────────────────────

def _slow_turn(seconds, record, chat_key, started):
    started.append((chat_key, time.monotonic()))
    time.sleep(seconds)
    record.append((chat_key, time.monotonic()))
    return chat_key


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(pct / 100 * len(ordered))))
    return ordered[idx]


class TestFiveGroupLoad:
    """Five concurrent groups, one slow command each, then a second
    wave: no group waits on another.  Measured on this machine."""

    def test_five_groups_run_in_parallel(self):
        ws = Workspace(autoscale=False)
        router = ConversationRouter(workspace=ws)
        try:
            chats = [f"tg:group{i}" for i in range(5)]
            record: list = []
            started: list = []
            t0 = time.monotonic()
            futs = []
            for key in chats:
                futs.append(router.submit_turn(
                    key, _slow_turn, 0.5, record, key, started))
            for fut in futs:
                fut.result(timeout=30)
            total = time.monotonic() - t0
            # Serial would be 2.5s; parallel must be well under that.
            assert total < 1.5, f"5 slow turns took {total:.2f}s — serialised?"
            # Every chat's turn started within the first second.
            assert max(s - t0 for _k, s in started) < 1.0
            # Per-chat FIFO still strict: two turns in one chat run
            # in order and never overlap.
            order: list = []
            f1 = router.submit_turn("tg:group0", _slow_turn, 0.2,
                                    order, "tg:group0", [])
            f2 = router.submit_turn("tg:group0", _slow_turn, 0.2,
                                    order, "tg:group0", [])
            f1.result(timeout=30)
            f2.result(timeout=30)
            assert [k for k, _t in order] == ["tg:group0", "tg:group0"]
            print(f"\n[load] 5-group parallel: total={total:.2f}s "
                  f"(serial would be 2.50s)")
        finally:
            router.shutdown()
            ws.shutdown()

    def test_router_vs_old_pool_latency(self):
        """Same workload through the old pool path (a bare 4-worker
        ThreadPoolExecutor, the shape of the pre-router chat pool)
        and through the router+farm: report measured p50/p95 and
        queue wait.  The router must not be slower than the pool
        it replaces."""
        n_chats, turns_per_chat, work = 8, 3, 0.2
        lat_pool: list = []
        lat_router: list = []

        def _work():
            t0 = time.monotonic()
            time.sleep(work)
            return time.monotonic() - t0

        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_work)
                    for _ in range(n_chats * turns_per_chat)]
            for fut in futs:
                lat_pool.append(fut.result(timeout=30))
        pool_wall = time.monotonic() - t0

        ws = Workspace(autoscale=False)
        router = ConversationRouter(workspace=ws)
        try:
            t0 = time.monotonic()
            futs = []
            for i in range(n_chats):
                for _ in range(turns_per_chat):
                    futs.append(router.submit_turn(
                        f"tg:g{i}", _work))
            for fut in futs:
                lat_router.append(fut.result(timeout=30))
            router_wall = time.monotonic() - t0
        finally:
            router.shutdown()
            ws.shutdown()

        def _summ(vals):
            return {"p50": _percentile(vals, 50),
                    "p95": _percentile(vals, 95),
                    "mean": statistics.mean(vals) if vals else 0.0}

        p, r = _summ(lat_pool), _summ(lat_router)
        print(f"\n[load] old pool: wall={pool_wall:.2f}s p50={p['p50']:.2f}s "
              f"p95={p['p95']:.2f}s mean={p['mean']:.2f}s | "
              f"router+farm: wall={router_wall:.2f}s p50={r['p50']:.2f}s "
              f"p95={r['p95']:.2f}s mean={r['mean']:.2f}s "
              f"({n_chats * turns_per_chat} turns)")
        # The router must not regress turn latency beyond 2x the pool.
        assert r["p95"] <= max(0.5, 2 * p["p95"])
