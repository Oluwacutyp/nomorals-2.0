"""Wave 8 worker C: webgames + context departments.

Scope isolation / leakage tests are mandatory for context: group,
channel, gated and stranger scopes see own-room only; owner-private
and cross-chat enter only an owner DM on an ungated surface (or the
owner's explicit labelled override).  Webgames tests use fakes only
— no browser, no network, no real accounts.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.context import department as ctx_dept
from nomorals.context.budget import ContextBudget
from nomorals.context.cache import cache_plan
from nomorals.context.engine import ContextEngine
from nomorals.context.scope import (
    ContextScope, context_scope, leakage_audit, record_visible,
    scoped_lines)
from nomorals.context.sections import Section
from nomorals.context.snapshots import SnapshotStore, snapshot_diff
from nomorals.context.waste import simhash
from nomorals.webgames import department as wg_dept
from nomorals.webgames import life_sim
from nomorals.webgames.chat import handle_game
from nomorals.webgames.runner import RunConfig, Runner

RECORDS = [
    {"text": "ROOM-A-LINE", "chat_key": "telegram:-1"},
    {"text": "ROOM-B-LINE", "chat_key": "telegram:-2"},
    {"text": "OWNER-PRIVATE-LINE", "chat_key": "dm:owner",
     "owner_private": True},
    {"text": "UNTAGGED-LINE", "chat_key": ""},
]
ALL_LINES = {r["text"] for r in RECORDS}


def group_scope(key="telegram:-1", **kw):
    return context_scope(chat_key=key, platform="telegram",
                         kind="group", **kw)


class ScopeIsolationTest(unittest.TestCase):
    def test_group_own_room_only_even_for_owner(self):
        scope = group_scope(is_owner_chat=True)
        self.assertTrue(scope.restricted)
        self.assertEqual(scoped_lines(RECORDS, scope), ["ROOM-A-LINE"])

    def test_channel_and_stranger_and_gated_own_room_only(self):
        channel = context_scope(chat_key="telegram:-9",
                                platform="telegram", kind="channel",
                                is_owner_chat=True)
        self.assertEqual(scoped_lines(RECORDS, channel), [])
        stranger = context_scope(chat_key="dm:stranger",
                                 platform="telegram", kind="dm")
        self.assertEqual(scoped_lines(RECORDS, stranger), [])
        # Owner DM on a gated/public surface: identity decides,
        # the surface does not veto the owner (scope.py).
        gated = context_scope(chat_key="dm:owner",
                              platform="public_bot", kind="dm",
                              is_owner_chat=True)
        self.assertFalse(gated.restricted)
        self.assertTrue(gated.allow_owner_private)
        self.assertEqual(set(scoped_lines(RECORDS, gated)), ALL_LINES)

    def test_owner_ungated_dm_sees_everything(self):
        scope = context_scope(chat_key="dm:owner",
                              platform="telegram", kind="dm",
                              is_owner_chat=True)
        self.assertFalse(scope.restricted)
        self.assertEqual(set(scoped_lines(RECORDS, scope)), ALL_LINES)

    def test_owner_override_labelled_and_owner_only(self):
        scope = context_scope(chat_key="telegram:-1",
                              platform="telegram", kind="group",
                              is_owner_chat=True, owner_override=True)
        self.assertTrue(scope.owner_override)
        self.assertEqual(set(scoped_lines(RECORDS, scope)), ALL_LINES)
        stranger = context_scope(chat_key="dm:x", platform="telegram",
                                 kind="dm", is_owner_chat=False,
                                 owner_override=True)
        self.assertTrue(stranger.restricted)
        self.assertFalse(stranger.owner_override)

    def test_scope_dict_fails_closed(self):
        scope = ContextScope.from_dict({"chat_key": "telegram:-1"})
        self.assertTrue(scope.restricted)
        self.assertEqual(scoped_lines(RECORDS, scope), ["ROOM-A-LINE"])
        empty = ContextScope.from_dict({})
        self.assertEqual(scoped_lines(RECORDS, empty), [])
        self.assertFalse(record_visible(RECORDS[0], None))

    def test_engine_build_scope_gates_history_and_sections(self):
        engine = ContextEngine()
        history = [
            {"role": "user", "content": "ROOM-A-LINE",
             "chat_key": "telegram:-1"},
            {"role": "user", "content": "ROOM-B-LINE",
             "chat_key": "telegram:-2"},
            {"role": "user", "content": "OWNER-PRIVATE-LINE",
             "chat_key": "dm:owner", "owner_private": True},
        ]
        foreign = Section(name="memory", content="ROOM-B-SECTION",
                          meta={"chat_key": "telegram:-2"})
        private = Section(name="memory", content="PRIVATE-SECTION",
                          meta={"owner_private": True,
                                "chat_key": "dm:owner"})
        built = engine.build(history=history,
                             extra_sections=[foreign, private],
                             scope=group_scope(is_owner_chat=True))
        self.assertIn("ROOM-A-LINE", built.text)
        for leaked in ("ROOM-B-LINE", "OWNER-PRIVATE-LINE",
                       "ROOM-B-SECTION", "PRIVATE-SECTION"):
            self.assertNotIn(leaked, built.text)
        self.assertEqual(built.meta["scope"]["chat_key"],
                         "telegram:-1")
        self.assertEqual(len(built.meta["scope_dropped"]), 2)
        audit = leakage_audit(built.text, RECORDS, group_scope())
        self.assertTrue(audit["ok"], audit)

    def test_build_snapshot_matrix_zero_leakage(self):
        rows = ctx_dept._scope_matrix()
        self.assertTrue(all(r["ok"] for r in rows), rows)

    def test_snapshot_cross_room_restore_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(Path(tmp))
            built = ctx_dept.build_snapshot(
                group_scope(), {"history": RECORDS},
                record=False)["built"]
            ctx_dept.save_snapshot(store, "room-a", built,
                                   record=False)
            same = ctx_dept.load_snapshot(
                store, "room-a", scope=group_scope(), record=False)
            self.assertIn("ROOM-A-LINE", same["built"].text)
            with self.assertRaises(ValueError):
                ctx_dept.load_snapshot(
                    store, "room-a",
                    scope=group_scope("telegram:-2"), record=False)
            owner = context_scope(chat_key="dm:owner",
                                  platform="telegram", kind="dm",
                                  is_owner_chat=True)
            loaded = ctx_dept.load_snapshot(store, "room-a",
                                            scope=owner, record=False)
            self.assertTrue(loaded["ok"])

    def test_untagged_snapshot_refuses_restricted_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(Path(tmp))
            built = ContextEngine().build(system="hi")
            store.save("legacy", built)
            with self.assertRaises(ValueError):
                store.load("legacy", scope=group_scope())
            self.assertEqual(store.load("legacy").text, built.text)

    def test_parallel_build_many_isolated_and_ordered(self):
        requests = []
        for i in range(16):
            key = f"telegram:-{300 + i}"
            requests.append({
                "scope": group_scope(key),
                "categories": {"history": [
                    {"text": f"OWN-{i}", "chat_key": key},
                    {"text": "OTHER-SECRET",
                     "chat_key": "telegram:-999"},
                    {"text": "OWNER-SECRET", "chat_key": "dm:owner",
                     "owner_private": True}]}})
        with ctx_dept.ContextPipeline(workers=8,
                                      owner_reserve=1) as pipe:
            results = ctx_dept.build_many(requests, pipeline=pipe,
                                          record=False)
        for i, result in enumerate(results):
            self.assertTrue(result["ok"], result)
            self.assertIn(f"OWN-{i}", result["text"])
            self.assertNotIn("OTHER-SECRET", result["text"])
            self.assertNotIn("OWNER-SECRET", result["text"])
            self.assertTrue(result["leakage"]["ok"])


class ContextCorrectnessTest(unittest.TestCase):
    def test_stale_compaction_boundary_rejected(self):
        engine = ContextEngine()
        history = [("user", f"msg {i} " + "word " * 20)
                   for i in range(20)]
        _compacted, info = engine.compact_history(
            history, keep_last_n=3, boundary={"end_index": 15})
        self.assertEqual(info["entries_summarized"], 17)

    def test_compaction_boundary_fingerprint_roundtrip(self):
        engine = ContextEngine()
        history = [("user", f"msg {i} " + "word " * 20)
                   for i in range(12)]
        first, info1 = engine.compact_history(history, keep_last_n=3)
        second, info2 = engine.compact_history(
            first, keep_last_n=3, boundary=info1)
        self.assertFalse(info2["compacted"])
        self.assertEqual(len(second), len(first))
        # Same boundary against a different list: not trusted.
        other = [("user", f"other {i} " + "word " * 20)
                 for i in range(12)]
        _c, info3 = engine.compact_history(
            other, keep_last_n=3, boundary=info1)
        self.assertEqual(info3["entries_summarized"], 9)

    def test_extra_sections_not_mutated_by_build(self):
        section = Section(name="memory",
                          content="KEEP-ME " + "word " * 500,
                          priority=25)
        engine = ContextEngine()
        engine.build(extra_sections=[section],
                     budget=ContextBudget(200))
        self.assertFalse(section.truncated)
        self.assertIn("word " * 100, section.content)
        rebuilt = engine.build(extra_sections=[section],
                               budget=ContextBudget(100000))
        self.assertIn("KEEP-ME", rebuilt.text)

    def test_cache_plan_true_prefix_only(self):
        sections = [Section(name="a", content="x " * 10),
                    Section(name="h", content="y " * 10,
                            volatile=True),
                    Section(name="b", content="z " * 10)]
        plan = cache_plan(sections)
        self.assertEqual(plan.stable_prefix, ["a"])
        self.assertEqual(plan.stable_sections, ["a", "b"])
        self.assertEqual(plan.volatile_tail, ["h", "b"])
        self.assertLess(plan.cacheable_tokens, plan.total_tokens)

    def test_budget_rejects_nan_and_bool(self):
        with self.assertRaises(ValueError):
            ContextBudget(8000, history=float("nan"))
        with self.assertRaises(ValueError):
            ContextBudget(True)
        with self.assertRaises(ValueError):
            ContextBudget(float("inf"))

    def test_snapshot_diff_duplicate_sections_aggregate(self):
        engine = ContextEngine()
        older = engine.build(extra_sections=[
            Section(name="memory", content="one " * 20),
            Section(name="memory", content="two " * 20)])
        newer = engine.build(extra_sections=[
            Section(name="memory", content="one " * 20)])
        diff = snapshot_diff(older, newer)
        row = next(r for r in diff["sections"]
                   if r["name"] == "memory")
        self.assertLess(row["token_delta"], 0)

    def test_snapshot_parallel_same_name_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(Path(tmp))
            engine = ContextEngine()
            errors = []

            def save(i):
                try:
                    store.save("point", engine.build(
                        system=f"build {i} " + "word " * 50))
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=save, args=(i,))
                       for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertIn("build", store.load("point").text)
            self.assertEqual(
                [p for p in Path(tmp).glob("*.tmp")], [])

    def test_simhash_short_texts_differ(self):
        self.assertNotEqual(simhash("alpha beta"),
                            simhash("gamma delta"))

    def test_goals_nan_percent_not_measured(self):
        built = ContextEngine().build(
            goals=[{"title": "g", "percent": float("nan")}])
        goals = built.section("goals")
        self.assertNotIn("nan%", goals.content)


class ContextDepartmentTest(unittest.TestCase):
    def test_registry_covers_modules_and_capabilities(self):
        registry = ctx_dept.specialist_registry()
        self.assertEqual(registry["uncovered_modules"], [])
        self.assertEqual(registry["unowned_capabilities"], [])

    def test_capability_invariant_budget_all_profiles(self):
        matrix = ctx_dept.capability_matrix()
        self.assertTrue(matrix["capability_invariant_holds"])
        budgets = {v["context_budget_tokens"]
                   for v in matrix["profiles"].values()}
        self.assertEqual(budgets, {12000})
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_BUDGET_TOKENS": "99999"}):
            ctx_dept._SIZING_CACHE.clear()
            self.assertEqual(
                ctx_dept.context_sizing("termux")
                ["context_budget_tokens"], 99999)
            ctx_dept._SIZING_CACHE.clear()

    def test_health_qa_self_test(self):
        self.assertTrue(ctx_dept.health()["ok"])
        self.assertTrue(ctx_dept.qa_self_check()["ok"])
        self.assertTrue(ctx_dept.self_test()["ok"])

    def test_learning_records_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"NM_HOME": tmp}):
                ctx_dept.record_context_outcome("probe_ok", True)
                ctx_dept.record_context_outcome(
                    "probe_bad", False, detail="boom",
                    status="errored")
                ctx_dept.record_context_outcome(
                    "probe_denied", False, detail="cross-room",
                    status="denied")
                from nomorals.core.department_learning import (
                    department_learning_stats, flush)

                flush()
                stats = department_learning_stats("context")
                actions = {a["action"]: a for a in stats["actions"]}
                self.assertEqual(actions["probe_ok"]["successes"], 1)
                self.assertEqual(actions["probe_bad"]["failures"], 1)
                self.assertEqual(actions["probe_denied"]["denied"], 1)
                self.assertEqual(actions["probe_denied"]["failures"], 0)

    def test_dispatch_and_tool(self):
        result = ctx_dept.run_context_department("qa")
        self.assertTrue(result["ok"])
        with self.assertRaises(ValueError):
            ctx_dept.run_context_department("nope")
        from nomorals.tools.context_department import register

        registered = {}

        class Registry:
            def register(self, name, **kw):
                def deco(fn):
                    registered[name] = fn
                    return fn
                return deco

        register(Registry())
        self.assertTrue(registered["context_department"]("qa")["ok"])
        self.assertFalse(
            registered["context_department"]("bogus")["ok"])

    def test_speed_proof(self):
        proof = ctx_dept.speed_proof(12, workers=6)
        self.assertLess(proof["lane_s"], proof["serial_s"])
        self.assertLess(proof["owner_wait_s_under_saturation"], 0.3)
        self.assertTrue(proof["zero_leakage"])


class WebgamesRunnerTest(unittest.TestCase):
    def _runner(self, tmp, **cfg):
        runner = Runner(Path(tmp), RunConfig(**cfg))
        return runner

    def test_stop_start_does_not_resurrect_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, slots=2, delay=(0.01, 0.01))
            calls = []
            lock = threading.Lock()

            def cycle(index):
                with lock:
                    calls.append(index)
                time.sleep(0.03)

            runner._cycle = cycle
            runner.start()
            time.sleep(0.12)
            runner.stop(timeout=2)
            first = len(calls)
            runner.start()
            time.sleep(0.12)
            stopped = runner.stop(timeout=2)
            second = len(calls) - first
            self.assertEqual(stopped["alive"], 0)
            self.assertLessEqual(second, first + 4)
            self.assertFalse(runner.status()["running"])

    def test_cap_exited_slots_not_running_and_restartable(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, slots=1, daily_cap=1,
                                  delay=(0.0, 0.0))
            runner._stats["gifted_today"] = 1
            runner.start()
            time.sleep(0.2)
            self.assertFalse(runner.status()["running"])
            runner.configure(daily_cap=0)
            runner._cycle = lambda i: time.sleep(0.02)
            result = runner.start()
            self.assertTrue(result.get("started"))
            runner.stop(timeout=2)

    def test_daily_cap_atomic_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, daily_cap=3)
            claims = []

            def claim():
                claims.append(runner._claim_gift())

            threads = [threading.Thread(target=claim)
                       for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(claims.count(True), 3)

    def test_state_persists_config_and_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner.configure(target="someone", amount=123, slots=5)
            runner._bump("gifted", 7)
            runner._persist_state()
            reloaded = Runner(Path(tmp))
            self.assertEqual(reloaded.config.target, "someone")
            self.assertEqual(reloaded.config.amount, 123)
            self.assertEqual(reloaded.config.slots, 5)
            self.assertEqual(reloaded.status()["gifted"], 7)
            self.assertEqual(reloaded.status()["target_id"], "")

    def test_configure_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            with self.assertRaises(ValueError):
                runner.configure(target="@")
            with self.assertRaises(ValueError):
                runner.configure(bogus=1)
            runner.configure(max_slots=2)
            self.assertEqual(runner.config.slots, 2)

    def test_chat_verbs_validate_and_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = SimpleNamespace(home=tmp)
            self.assertEqual(handle_game("target @", ctx),
                             "target needs a handle")
            self.assertIn("@someone",
                          handle_game("target @someone", ctx))
            self.assertIn("2,500,000",
                          handle_game("amount 2,500,000", ctx))
            status = handle_game("status", ctx)
            self.assertIn("@someone", status)
            state = Path(tmp) / "data" / "webgames" / "state.json"
            self.assertTrue(state.is_file())


class WebgamesLifeSimTest(unittest.TestCase):
    def test_resolve_target_missing_id_is_none_not_string(self):
        class Resp:
            status = 200
            text = '{"players":[{"username":"death4all"}]}'

        class Client:
            def __init__(self, *a, **k):
                pass

            def request(self, *a, **k):
                return Resp()

        with mock.patch.object(life_sim, "HttpClient", Client):
            self.assertIsNone(life_sim.resolve_target("death4all"))

    def test_resolve_target_malformed_rows(self):
        class Resp:
            status = 200
            text = '{"players":[42,{"username":"x","id":7}]}'

        class Client:
            def __init__(self, *a, **k):
                pass

            def request(self, *a, **k):
                return Resp()

        with mock.patch.object(life_sim, "HttpClient", Client):
            self.assertEqual(life_sim.resolve_target("x"), "7")

    def test_register_null_result_is_failure_not_crash(self):
        from contextlib import contextmanager

        class Page:
            def evaluate(self, *a, **k):
                return None

        class Ctx:
            def cookies(self):
                return []

        @contextmanager
        def fake_with_page(*a, **k):
            yield Page(), Ctx()

        account = life_sim.Account(username="u")
        with mock.patch.object(life_sim, "with_page", fake_with_page):
            result = life_sim.register(account, root=Path("/tmp"),
                                    slot=0)
        self.assertEqual(result.state, "register_failed")

    def test_account_cookies_not_shared(self):
        a, b = life_sim.Account(), life_sim.Account()
        a.cookies["x"] = "1"
        self.assertEqual(b.cookies, {})

    def test_gift_and_qualify_guards(self):
        self.assertFalse(life_sim.gift(life_sim.Account(), "None", 5)["ok"])
        self.assertFalse(life_sim.gift(life_sim.Account(), "42", 0)["ok"])
        self.assertFalse(life_sim.qualify(life_sim.Account(), {}))

    def test_capture_cache_atomic_and_corrupt_recapture(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "save_payload.json"
            cache.write_text("{torn json", encoding="utf-8")
            self.assertIsNone(life_sim._read_payload_cache(cache))
            cache.write_text('{"owner":"x"}', encoding="utf-8")
            payload = life_sim.capture_payload(
                life_sim.Account(), root=Path(tmp), slot=0, cache=cache)
            self.assertEqual(payload, {"owner": "x"})

    def test_profile_dir_per_account_sanitized(self):
        from nomorals.webgames.driver import _profile_dir

        with tempfile.TemporaryDirectory() as tmp:
            path = _profile_dir(Path(tmp), 0,
                                profile_key="../evil/../x")
            self.assertTrue(str(path).startswith(tmp))
            other = _profile_dir(Path(tmp), 0, profile_key="0-acct2")
            self.assertNotEqual(path, other)


class WebgamesDepartmentTest(unittest.TestCase):
    def test_registry_covers_modules_and_capabilities(self):
        registry = wg_dept.specialist_registry()
        self.assertEqual(registry["uncovered_modules"], [])
        self.assertEqual(registry["unowned_capabilities"], [])

    def test_capability_invariant_all_profiles(self):
        matrix = wg_dept.capability_matrix()
        self.assertTrue(matrix["capability_invariant_holds"])
        self.assertEqual(
            wg_dept.webgames_sizing("termux")["capabilities"],
            list(wg_dept.CAPABILITIES))

    def test_health_qa_self_test(self):
        self.assertTrue(wg_dept.health()["ok"])
        self.assertTrue(wg_dept.qa_self_check()["ok"])
        self.assertTrue(wg_dept.self_test()["ok"])

    def test_slot_batch_failure_isolation_and_learning(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"NM_HOME": tmp}):
                def cycle(index):
                    if index == 2:
                        raise RuntimeError("synthetic boom")
                    return {"ok": True, "slot": index}

                results = wg_dept.slot_batch(5, cycle)
                self.assertEqual(
                    [r["ok"] for r in results],
                    [True, True, False, True, True])
                from nomorals.core.department_learning import (
                    department_learning_stats, flush)

                flush()
                stats = department_learning_stats("webgames")
                actions = {a["action"]: a for a in stats["actions"]}
                self.assertGreaterEqual(
                    actions["slot_cycle"]["successes"], 4)
                self.assertGreaterEqual(
                    actions["slot_cycle"]["failures"], 1)

    def test_dispatch_and_tool(self):
        self.assertTrue(wg_dept.run_webgames_department("qa")["ok"])
        with self.assertRaises(ValueError):
            wg_dept.run_webgames_department("start-farming")
        from nomorals.tools.webgames_department import register

        registered = {}

        class Registry:
            def register(self, name, **kw):
                def deco(fn):
                    registered[name] = fn
                    return fn
                return deco

        register(Registry())
        self.assertTrue(
            registered["webgames_department"]("health")["ok"])
        self.assertFalse(
            registered["webgames_department"]("bogus")["ok"])

    def test_speed_proof(self):
        proof = wg_dept.speed_proof(12, workers=6)
        self.assertLess(proof["lane_s"], proof["serial_s"])
        self.assertLess(proof["owner_wait_s_under_saturation"], 0.3)


if __name__ == "__main__":
    unittest.main()
