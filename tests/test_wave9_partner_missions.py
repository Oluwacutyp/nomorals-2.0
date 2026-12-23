"""Wave-9 spine: partner + missions department organs.

Covers: roster/QA completeness, capability invariants, owner-lane
sizing, true-label learning (errored/denied/stale/permission —
permission never success, recovery is success, hold is denied),
parallel pipelines (per-chat/per-mission FIFO, owner lane under
saturation, fairness), fleet resume parallelism + failure
isolation, health watchdog whole-fleet scan, render-stage
learning, approval labels, and standalone self-tests.
Machinery-only: no network, credentials, or real traffic.
"""
from __future__ import annotations

import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner import department as partner_dept
from nomorals.missions import department as missions_dept


def _counts(stats):
    return stats.get("counts") or {}


class PartnerDepartmentTests(unittest.TestCase):
    def test_qa_roster_complete(self):
        qa = partner_dept.qa_self_check()
        self.assertTrue(qa["ok"], qa["problems"])
        self.assertEqual(qa["modules"], len(partner_dept.MODULES))

    def test_capability_invariant_all_profiles(self):
        for profile in partner_dept.PROFILE_KINDS:
            self.assertEqual(
                partner_dept.capability_matrix(profile)["capabilities"],
                list(partner_dept.CAPABILITIES))
            sizing = partner_dept.partner_sizing(profile, env={})
            self.assertGreaterEqual(sizing["owner_workers"], 2, profile)

    def test_owner_workers_env_pin_unlimited_and_sovereign(self):
        self.assertEqual(partner_dept.owner_workers(
            env={"NM_PARTNER_OWNER_WORKERS": "17"}), 17)
        self.assertEqual(partner_dept.owner_workers(
            env={"NM_PARTNER_OWNER_WORKERS": "1"}), 1)
        self.assertGreaterEqual(partner_dept.owner_workers(4, env={}), 4)

    def test_health_and_tool_spec(self):
        self.assertTrue(partner_dept.health()["ok"])
        self.assertEqual(partner_dept.TOOL_SPEC["name"],
                         "partner_department")
        bad = partner_dept.run_partner_department("nope")
        self.assertFalse(bad["ok"])

    def test_pipeline_fifo_owner_lane_and_failure_isolation(self):
        order = []
        lock = threading.Lock()

        def turn(n):
            time.sleep(0.02)
            with lock:
                order.append(n)
            return n

        with partner_dept.PartnerPipeline(workers=6,
                                          owner_reserve=2) as pipe:
            futs = [pipe.submit(turn, i, chat_key="g1",
                                action="test_turn") for i in range(5)]
            slow = [pipe.submit(lambda: time.sleep(0.15), chat_key=f"s{i}",
                                background=True, action="test_bg")
                    for i in range(8)]
            started = time.monotonic()
            self.assertEqual(pipe.submit(
                lambda: "owner", chat_key="owner", owner=True,
                action="test_owner").result(timeout=5), "owner")
            self.assertLess(time.monotonic() - started, 0.5)
            self.assertEqual([f.result(timeout=5) for f in futs],
                             list(range(5)))
            for f in slow:
                f.result(timeout=5)
        self.assertEqual(order, list(range(5)))

        results = partner_dept.run_parallel([
            {"fn": lambda: 1, "chat_key": "a"},
            {"fn": lambda: (_ for _ in ()).throw(ValueError("x")),
             "chat_key": "b"},
            {"fn": lambda: 3, "chat_key": "c"},
        ], workers=3)
        self.assertEqual([r["ok"] for r in results],
                         [True, False, True])

    def test_speed_and_fairness_proofs(self):
        speed = partner_dept.speed_proof(groups=10, per_group=2,
                                         slow_s=0.03)
        self.assertTrue(speed["ok"], speed)
        self.assertTrue(speed["per_chat_fifo"])
        self.assertLess(speed["owner_wait_s"], 0.5)
        self.assertGreater(speed["speedup"], 1.5)
        fairness = partner_dept.fairness_proof(groups=8)
        self.assertTrue(fairness["ok"], fairness)


class PartnerLearningLabelTests(unittest.TestCase):
    def test_true_labels_recorded(self):
        before = _counts(partner_dept.learning_stats()["stats"])
        partner_dept.record_partner_outcome("wave9_ok", True)
        partner_dept.record_partner_outcome(
            "wave9_err", False, status="errored", detail="boom")
        partner_dept.record_partner_outcome(
            "wave9_denied", False, status="denied", detail="held")
        partner_dept.record_partner_outcome(
            "wave9_stale", False, status="stale", detail="abandoned")
        partner_dept.record_partner_outcome(
            "wave9_perm", True, status="permission", detail="granted")
        after = _counts(partner_dept.learning_stats()["stats"])
        self.assertEqual(after.get("success", 0),
                         before.get("success", 0) + 1)
        self.assertEqual(after.get("errored", 0),
                         before.get("errored", 0) + 1)
        self.assertEqual(after.get("denied", 0),
                         before.get("denied", 0) + 1)
        self.assertEqual(after.get("stale", 0),
                         before.get("stale", 0) + 1)
        # Permission is an access-path label, never success.
        self.assertEqual(after.get("permission", 0),
                         before.get("permission", 0) + 1)

    def test_failure_ledger_labels_recovery_and_hold(self):
        from nomorals.agents.partner.brain_gate import BrainGate
        from nomorals.agents.partner.failures import record_failure

        before = _counts(partner_dept.learning_stats()["stats"])
        record_failure("wave9.site", RuntimeError("real failure"))
        gate = BrainGate()
        gate.note_hold(platform="whatsapp", chat_key="g")
        gate.note_healthy()
        after = _counts(partner_dept.learning_stats()["stats"])
        self.assertEqual(after.get("errored", 0),
                         before.get("errored", 0) + 1)
        self.assertEqual(after.get("denied", 0),
                         before.get("denied", 0) + 1)
        # Recovery teaches success, not another failure.
        self.assertEqual(after.get("success", 0),
                         before.get("success", 0) + 1)

    def test_approvals_permission_denied_and_send(self):
        from nomorals.agents.partner.approvals import (
            _direct_approve, _direct_deny)

        class FakeDB:
            def __init__(self):
                self.rows = {
                    "p1": {"status": "pending", "platform": "telegram",
                           "chat_id": "1", "kind": "dm",
                           "content": "hi"},
                    "p2": {"status": "pending"},
                }

            def query_one(self, _sql, params):
                return self.rows.get(params[0])

            def execute(self, _sql, params):
                pass

        ctx = SimpleNamespace(db=FakeDB())
        gateway = SimpleNamespace(
            send=lambda *a: SimpleNamespace(ok=True, error=""))
        before = _counts(partner_dept.learning_stats()["stats"])
        self.assertTrue(_direct_approve(ctx, gateway, "p1")["ok"])
        self.assertTrue(_direct_deny(ctx, "p2")["ok"])
        after = _counts(partner_dept.learning_stats()["stats"])
        self.assertEqual(after.get("permission", 0),
                         before.get("permission", 0) + 1)
        self.assertEqual(after.get("denied", 0),
                         before.get("denied", 0) + 1)
        self.assertEqual(after.get("success", 0),
                         before.get("success", 0) + 1)


class MissionsDepartmentTests(unittest.TestCase):
    def test_qa_roster_complete(self):
        qa = missions_dept.qa_self_check()
        self.assertTrue(qa["ok"], qa["problems"])

    def test_capability_invariant_and_sizing(self):
        for profile in missions_dept.PROFILE_KINDS:
            self.assertEqual(
                missions_dept.capability_matrix(profile)["capabilities"],
                list(missions_dept.CAPABILITIES))
        sizing = missions_dept.missions_sizing(
            env={"NM_MISSIONS_RESUME_WORKERS": "9"})
        self.assertEqual(sizing["resume_workers"], 9)
        self.assertTrue(missions_dept.health()["ok"])
        self.assertEqual(missions_dept.TOOL_SPEC["name"],
                         "missions_department")

    def test_terminal_label_truth_table(self):
        self.assertEqual(missions_dept.terminal_label("done"),
                         (True, None))
        self.assertEqual(missions_dept.terminal_label("failed"),
                         (False, "errored"))
        self.assertEqual(missions_dept.terminal_label("cancelled"),
                         (False, "denied"))
        self.assertEqual(missions_dept.terminal_label("paused"),
                         (False, "pending"))

    def test_true_labels_recorded(self):
        before = _counts(missions_dept.learning_stats()["stats"])
        missions_dept.record_mission_outcome("wave9_done", True)
        missions_dept.record_mission_outcome(
            "wave9_failed", False, status="errored")
        missions_dept.record_mission_outcome(
            "wave9_cancelled", False, status="denied")
        missions_dept.record_mission_outcome(
            "wave9_granted", True, status="permission")
        missions_dept.record_mission_outcome(
            "wave9_stale", False, status="stale")
        after = _counts(missions_dept.learning_stats()["stats"])
        for label in ("success", "errored", "denied", "permission",
                      "stale"):
            self.assertEqual(after.get(label, 0),
                             before.get(label, 0) + 1, label)

    def test_speed_and_fairness_proofs(self):
        speed = missions_dept.speed_proof(fleet=16, slow_s=0.03)
        self.assertTrue(speed["ok"], speed)
        self.assertLess(speed["owner_wait_s"], 0.5)
        self.assertGreater(speed["speedup"], 1.5)
        fairness = missions_dept.fairness_proof(fleet=10)
        self.assertTrue(fairness["ok"], fairness)
        self.assertEqual(fairness["same_mission_peak_concurrency"], 1)

    def test_resume_parallel_order_isolation_and_speed(self):
        class FakeRunner:
            def run(self, mission, max_iterations=8):
                time.sleep(0.05)
                if mission.id == "bad":
                    raise RuntimeError("bad row")
                return SimpleNamespace(mission_id=mission.id,
                                       status="done")

        fleet = [SimpleNamespace(id=f"m{i}", priority=0)
                 for i in range(8)]
        fleet.insert(3, SimpleNamespace(id="bad", priority=0))
        errors = []
        started = time.monotonic()
        results = missions_dept.resume_parallel(
            FakeRunner(), fleet, workers=6,
            on_error=lambda m, e: errors.append(m.id))
        elapsed = time.monotonic() - started
        self.assertEqual([r.mission_id for r in results],
                         [f"m{i}" for i in range(8)])
        self.assertEqual(errors, ["bad"])
        # Serial would be 9 * 0.05 = 0.45s; parallel must beat it.
        self.assertLess(elapsed, 0.35)


class MissionsWiringTests(unittest.TestCase):
    """Real runner/store paths, isolated in-memory-ish fakes."""

    def _runner_with_fleet(self, fleet):
        from nomorals.missions.runner import MissionRunner

        runner = MissionRunner.__new__(MissionRunner)
        runner.store = SimpleNamespace(
            resumable=lambda: list(fleet),
            latest_checkpoint=lambda _mid: None)
        return runner

    def test_health_scans_whole_fleet_past_limit(self):
        now = time.time()
        fleet = []
        for i in range(60):
            fleet.append(SimpleNamespace(
                id=f"m{i}", name=f"m{i}", status="running",
                state={}, created_at=now, updated_at=now))
        # The stuck one sits past the display limit (position 59),
        # with an ancient heartbeat via state.
        fleet[59].state = {"heartbeat": {"at": now - 100000,
                                         "pid": 99999999}}
        runner = self._runner_with_fleet(fleet)
        with mock.patch(
                "nomorals.missions.runner.mission_liveness",
                side_effect=lambda m: {
                    "heartbeat_age_s": (
                        100000.0 if m.id == "m59" else 1.0)}):
            report = runner.health(limit=50)
        self.assertEqual(report["total_active"], 60)
        self.assertTrue(report["truncated"])
        self.assertEqual(len(report["active"]), 50)
        self.assertIn("m59", report["stuck"])

    def test_resume_all_is_parallel(self):
        fleet = [SimpleNamespace(id=f"m{i}", priority=0)
                 for i in range(8)]
        runner = self._runner_with_fleet(fleet)

        def fake_run(mission, max_iterations=8):
            time.sleep(0.05)
            return SimpleNamespace(mission_id=mission.id,
                                   status="done")

        runner.run = fake_run
        with mock.patch.dict(os.environ,
                             {"NM_MISSIONS_RESUME_WORKERS": "6"}):
            started = time.monotonic()
            results = runner.resume_all(max_iterations=2)
            elapsed = time.monotonic() - started
        self.assertEqual(len(results), 8)
        self.assertLess(elapsed, 0.3)  # serial would be 0.4s+

    def test_render_stage_learning_success_and_error(self):
        from nomorals.missions.render_queue import advance_render

        mission = SimpleNamespace(
            id="r1", status="pending", terminal=False,
            budget_exhausted=False, spent_wall=0.0, spent_tokens=0,
            budget_wall=0.0, budget_tokens=0, wall_remaining=float("inf"),
            state={"render": {"cache_key": "k", "stages": {},
                              "stage": "queued"}},
            charge=lambda wall=0.0, tokens=0: None)
        store = SimpleNamespace(
            get=lambda _mid: mission,
            set_status=lambda _mid, status, note="": setattr(
                mission, "status", status),
            save=lambda m: m,
            checkpoint=lambda m, label="": None)
        before = _counts(missions_dept.learning_stats()["stats"])
        out = advance_render(
            store, "r1",
            render_fn=lambda stage, state: {"output": "/tmp/x.mp4"})
        self.assertEqual(out["stage"], "proxy")
        with self.assertRaises(RuntimeError):
            advance_render(
                store, "r1",
                render_fn=lambda stage, state: (_ for _ in ()).throw(
                    RuntimeError("render boom")))
        after = _counts(missions_dept.learning_stats()["stats"])
        self.assertEqual(after.get("success", 0),
                         before.get("success", 0) + 1)
        self.assertEqual(after.get("errored", 0),
                         before.get("errored", 0) + 1)


class StandaloneProofTests(unittest.TestCase):
    def test_partner_self_test(self):
        self.assertTrue(partner_dept.self_test()["ok"])

    def test_missions_self_test(self):
        self.assertTrue(missions_dept.self_test()["ok"])

    def test_lazy_package_exports(self):
        from nomorals.agents.partner import PartnerPipeline
        from nomorals.missions import MissionPipeline
        self.assertIs(PartnerPipeline, partner_dept.PartnerPipeline)
        self.assertIs(MissionPipeline, missions_dept.MissionPipeline)


if __name__ == "__main__":
    unittest.main()
