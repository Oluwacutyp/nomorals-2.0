"""Wave-10: partner core + characters + accounts departments.

Covers: roster/QA completeness, capability invariants, owner-lane
sizing, true-label learning (errored/denied/stale/permission —
permission never success, recovery is success), parallel pipelines
(per-key FIFO, owner lane under saturation, fairness), state
persistence/migration/corruption recovery, circuit breaker, and
the real bug fixes: mood finite-guards + thread safety + snapshot,
affect indexing equivalence, character-store id collisions /
parallel load / honest import counts, casting negative-n and NaN
guards, parallel health sweep, parallel-probe cascades, and OAuth
refresh singleflight + string expires_in.
Machinery-only: no network, credentials, or real traffic.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.accounts import department as accounts_dept
from nomorals.characters import department as characters_dept
from nomorals.partner import department as partner_dept

DEPTS = (partner_dept, characters_dept, accounts_dept)


def _counts(stats):
    return stats.get("counts") or {}


class DepartmentCorporationTests(unittest.TestCase):
    def test_qa_roster_complete_all(self):
        for dept in DEPTS:
            qa = dept.qa_self_check()
            self.assertTrue(qa["ok"], (dept.DEPARTMENT, qa["problems"]))
            self.assertEqual(qa["modules"], len(dept.MODULES))

    def test_capability_invariant_all_profiles(self):
        for dept in DEPTS:
            sizing_fn = getattr(dept, f"{dept.DEPARTMENT}_sizing")
            for profile in dept.PROFILE_KINDS:
                self.assertEqual(
                    dept.capability_matrix(profile)["capabilities"],
                    list(dept.CAPABILITIES), (dept.DEPARTMENT, profile))
                sizing = sizing_fn(profile, env={})
                self.assertGreaterEqual(sizing["owner_workers"], 1)
                self.assertGreater(sizing["workers"],
                                   sizing["owner_workers"] - 1)

    def test_owner_env_pins_unlimited(self):
        cases = [
            (partner_dept, "NM_PARTNER_CORE_OWNER_WORKERS"),
            (characters_dept, "NM_CHARACTERS_OWNER_WORKERS"),
            (accounts_dept, "NM_ACCOUNTS_OWNER_WORKERS"),
        ]
        for dept, env_name in cases:
            self.assertEqual(
                dept.owner_workers(env={env_name: "17"}), 17)
            self.assertEqual(dept.owner_workers(env={env_name: "1"}), 1)
            self.assertGreaterEqual(dept.owner_workers(4, env={}), 4)

    def test_health_doctor_tool_spec_and_bad_action(self):
        for dept in DEPTS:
            self.assertTrue(dept.health()["ok"], dept.DEPARTMENT)
            self.assertTrue(dept.doctor()["ok"], dept.DEPARTMENT)
            runner = getattr(dept, f"run_{dept.DEPARTMENT}_department")
            self.assertFalse(runner("nope")["ok"])
            self.assertTrue(runner("capabilities")["ok"])
            self.assertTrue(runner("specialists")["ok"])

    def test_state_roundtrip_migration_corruption(self):
        for dept in DEPTS:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "state.json")
                store = dept.DepartmentStateStore(path)
                store.save({"probe": [1, 2]})
                self.assertEqual(store.load()["data"]["probe"], [1, 2])
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("{corrupt")
                recovered = store.load()
                self.assertTrue(store.recovered_from_corruption)
                self.assertEqual(recovered["data"], {})
                self.assertTrue(os.path.exists(store.quarantine_path))
                legacy = dept.DepartmentStateStore(
                    os.path.join(tmp, "legacy.json"))
                with open(legacy.path, "w", encoding="utf-8") as fh:
                    json.dump({"old": True}, fh)
                migrated = legacy.load()
                self.assertEqual(migrated["data"], {"old": True})
                self.assertIn("migrated_from", migrated)

    def test_circuit_breaker_and_recovery_labels(self):
        for dept in DEPTS:
            breaker = dept.CircuitBreaker(
                "test", threshold=2, cooldown_s=0.05)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    breaker.call(
                        lambda: (_ for _ in ()).throw(ValueError("x")),
                        action="wave10_circuit")
            self.assertEqual(breaker.state, "open")
            with self.assertRaises(RuntimeError):
                breaker.call(lambda: "never", action="wave10_circuit")
            time.sleep(0.06)
            self.assertEqual(
                breaker.call(lambda: "ok", action="wave10_circuit"),
                "ok")
            self.assertEqual(breaker.state, "closed")

            attempts = {"n": 0}

            def flaky():
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise ValueError("transient")
                return "recovered"

            self.assertEqual(
                dept.run_with_recovery(
                    flaky, action="wave10_recovery", backoff_s=0.001),
                "recovered")
            with self.assertRaises(ValueError):
                dept.run_with_recovery(
                    lambda: (_ for _ in ()).throw(ValueError("dead")),
                    action="wave10_recovery_dead", attempts=2,
                    backoff_s=0.001)

    def test_pipeline_fifo_owner_lane_failure_isolation(self):
        for dept in DEPTS:
            pipe_cls = getattr(
                dept, {"partner": "PartnerCorePipeline",
                       "characters": "CharactersPipeline",
                       "accounts": "AccountsPipeline"}[dept.DEPARTMENT])
            key_name = {"partner": "chat_key",
                        "characters": "character_key",
                        "accounts": "account_key"}[dept.DEPARTMENT]
            order = []
            lock = threading.Lock()

            def turn(n):
                time.sleep(0.02)
                with lock:
                    order.append(n)
                return n

            with pipe_cls(workers=6, owner_reserve=2) as pipe:
                futs = [pipe.submit(turn, i, action="wave10_turn",
                                    **{key_name: "g1"})
                        for i in range(5)]
                slow = [pipe.submit(
                    lambda: time.sleep(0.15), background=True,
                    action="wave10_bg", **{key_name: f"s{i}"})
                    for i in range(8)]
                started = time.monotonic()
                self.assertEqual(pipe.submit(
                    lambda: "owner", owner=True,
                    action="wave10_owner",
                    **{key_name: "owner"}).result(timeout=5), "owner")
                self.assertLess(time.monotonic() - started, 0.5,
                                dept.DEPARTMENT)
                self.assertEqual([f.result(timeout=5) for f in futs],
                                 list(range(5)))
                for fut in slow:
                    fut.result(timeout=5)
            self.assertEqual(order, list(range(5)), dept.DEPARTMENT)

            results = dept.run_parallel([
                {"fn": lambda: 1, key_name: "a"},
                {"fn": lambda: (_ for _ in ()).throw(ValueError("x")),
                 key_name: "b"},
                {"fn": lambda: 3, key_name: "c"},
            ], workers=3)
            self.assertEqual([r["ok"] for r in results],
                             [True, False, True])

    def test_speed_and_fairness_proofs(self):
        for dept in DEPTS:
            speed = dept.speed_proof(groups=10, per_group=2,
                                     slow_s=0.03)
            self.assertTrue(speed["ok"], (dept.DEPARTMENT, speed))
            self.assertTrue(speed["per_key_fifo"])
            self.assertLess(speed["owner_wait_s"], 0.5)
            self.assertGreater(speed["speedup"], 1.5)
            fairness = dept.fairness_proof(groups=8)
            self.assertTrue(fairness["ok"], (dept.DEPARTMENT, fairness))

    def test_true_label_learning_all(self):
        for dept in DEPTS:
            record = getattr(dept, f"record_{dept.DEPARTMENT}_outcome")
            before = _counts(dept.learning_stats()["stats"])
            record("wave10_ok", True)
            record("wave10_err", False, status="errored",
                   detail="boom")
            record("wave10_denied", True, status="denied",
                   detail="held")
            record("wave10_stale", False, status="stale",
                   detail="abandoned")
            record("wave10_perm", True, status="permission",
                   detail="granted")
            after = _counts(dept.learning_stats()["stats"])
            self.assertEqual(after.get("success", 0),
                             before.get("success", 0) + 1,
                             dept.DEPARTMENT)
            self.assertEqual(after.get("errored", 0),
                             before.get("errored", 0) + 1)
            self.assertEqual(after.get("denied", 0),
                             before.get("denied", 0) + 1)
            self.assertEqual(after.get("stale", 0),
                             before.get("stale", 0) + 1)
            self.assertEqual(after.get("permission", 0),
                             before.get("permission", 0) + 1)

    def test_demo_and_self_test(self):
        for dept in DEPTS:
            demo = dept.demo()
            self.assertIsInstance(demo, dict)
            self.assertTrue(dept.self_test()["ok"], dept.DEPARTMENT)


class PartnerBugFixTests(unittest.TestCase):
    def _engine(self):
        from nomorals.partner.mood import MoodEngine
        from nomorals.partner.persona import default_persona
        return MoodEngine(default_persona().baselines,
                          now=1_700_000_000.0)

    def test_nan_never_maxes_a_dimension(self):
        engine = self._engine()
        before = engine.snapshot().values["happiness"]
        engine.apply({"happiness": float("nan"),
                      "energy": float("inf"),
                      "trust": float("-inf")})
        after = engine.snapshot()
        self.assertEqual(after.values["happiness"], before)
        for value in after.values.values():
            self.assertTrue(value == value and abs(value) != float("inf"))
        engine.set_dimensions({"happiness": float("nan")})
        self.assertEqual(engine.snapshot().values["happiness"], before)
        spike = engine.spike("moved", intensity=float("nan"))
        self.assertEqual(spike.intensity, 0.0)
        engine.note_event("compliment", intensity=float("nan"))
        self.assertEqual(engine.snapshot().values["happiness"], before)

    def test_nan_baselines_repaired(self):
        from nomorals.partner.mood import MoodEngine
        engine = MoodEngine({"happiness": float("nan"),
                             "energy": float("inf")},
                            now=1_700_000_000.0)
        self.assertEqual(engine.baselines["happiness"], 50.0)
        self.assertTrue(all(0.0 <= v <= 100.0
                            for v in engine.snapshot().values.values()))

    def test_current_is_snapshot_not_live(self):
        engine = self._engine()
        snap = engine.current()
        snap.values["happiness"] = 0.0
        snap.label = "angry"
        self.assertNotEqual(engine.snapshot().values["happiness"], 0.0)
        self.assertNotEqual(engine.snapshot().label, "angry")

    def test_parallel_apply_no_lost_updates(self):
        engine = self._engine()
        engine.set_dimensions({"happiness": 50.0})

        def bump():
            for _ in range(50):
                engine.apply({"happiness": 0.1})

        threads = [threading.Thread(target=bump) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        # 8*50*0.1 = +40 from 50, clamped/invariants may trim a
        # little, but lost updates would land far below.
        self.assertGreater(engine.snapshot().values["happiness"], 85.0)

    def test_affect_batch_parallel_and_caps(self):
        texts = ["I LOVE this!!", "not happy at all", "meh",
                 "thank you so much, grateful"] * 4
        rows = partner_dept.score_affect_batch(texts, workers=4)
        self.assertEqual(len(rows), len(texts))
        from nomorals.partner.affect import score_affect
        for text, row in zip(texts, rows):
            self.assertEqual(row["dominant"],
                             score_affect(text).dominant, text)

    def test_affect_long_text_fast_path(self):
        from nomorals.partner.affect import score_affect
        text = ("the quick brown fox jumps over the lazy dog "
                "and I am happy about it ") * 400
        started = time.monotonic()
        reading = score_affect(text)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIn("joy", reading.scores)


class CharactersBugFixTests(unittest.TestCase):
    def test_store_id_collision_and_legacy_fallback(self):
        from nomorals.characters.character import Character
        from nomorals.characters.store import CharacterStore
        with tempfile.TemporaryDirectory() as tmp:
            store = CharacterStore(tmp)
            a = Character(id="x" * 40 + "AAAA", name="A")
            b = Character(id="x" * 40 + "BBBB", name="B")
            store.save(a)
            store.save(b)
            self.assertEqual(store.get(a.id).name, "A")
            self.assertEqual(store.get(b.id).name, "B")
            self.assertEqual(len(store.all()), 2)
            # Legacy bank file (pre-wave-10 naming) still loads.
            legacy = Character(id="legacy1", name="Legacy")
            with open(os.path.join(tmp, "legacy1.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(legacy.to_dict(), fh)
            self.assertEqual(store.get("legacy1").name, "Legacy")
            store.save(legacy)
            names = [c.name for c in store.all()]
            self.assertEqual(names.count("Legacy"), 1)
            self.assertTrue(store.delete("legacy1"))
            self.assertIsNone(store.get("legacy1"))

    def test_store_corrupt_isolated_and_reported(self):
        from nomorals.characters.character import Character
        from nomorals.characters.store import CharacterStore
        with tempfile.TemporaryDirectory() as tmp:
            store = CharacterStore(tmp)
            for i in range(6):
                store.save(Character(id=f"c{i}", name=f"C{i}"))
            with open(os.path.join(tmp, "broken.json"), "w",
                      encoding="utf-8") as fh:
                fh.write("{nope")
            self.assertEqual(len(store.all()), 6)
            self.assertIn("broken.json", store.corrupt_files())

    def test_import_all_honest_counts(self):
        from nomorals.characters.character import Character
        from nomorals.characters.store import CharacterStore
        with tempfile.TemporaryDirectory() as tmp:
            store = CharacterStore(tmp)
            rows = [Character(id="i1", name="One").to_dict(),
                    Character(id="i2", name="Two").to_dict(),
                    {"bogus": True, "name": 12345, "persona": "x"}]
            # from_dict may or may not reject the bogus row; counts
            # must always sum to the input size.
            stats = store.import_all(rows)
            self.assertEqual(sum(stats.values()), 3, stats)
            again = store.import_all(rows[:2])
            self.assertEqual(again["skipped"], 2)
            over = store.import_all(rows[:2], overwrite=True)
            self.assertEqual(over["overwritten"], 2)

    def test_casting_negative_n_and_nan(self):
        from nomorals.characters.casting import (
            cast_against, cast_for, cast_for_audience, chemistry)
        from nomorals.characters.character import Character
        chars = [Character(id=f"c{i}", name=f"C{i}",
                           persona={"witty": float("nan")},
                           skills={"music": float("inf")},
                           roles=["dj"]) for i in range(12)]
        self.assertEqual(cast_for(chars, n=0), [])
        self.assertEqual(cast_for(chars, n=-3), [])
        self.assertEqual(cast_against(chars, n=-1), [])
        self.assertEqual(cast_for_audience(chars, {"witty": 1.0},
                                           n=-2), [])
        picked = cast_for(chars, role="dj",
                          traits={"witty": float("nan")},
                          skills=["music"], n=3)
        self.assertEqual(len(picked), 3)
        for _c, score, _why in picked:
            self.assertTrue(0.0 <= score <= 1.0)
        chem = chemistry(chars[0], chars[1])
        self.assertTrue(0.0 <= chem <= 1.0)

    def test_cast_batch_parallel(self):
        from nomorals.characters.seeds import seed_characters
        rows = characters_dept.cast_batch(
            [{"role": "podcast_host", "n": 2},
             {"role": "dj", "n": 1},
             {"bogus_kwarg": True}], seed_characters(), workers=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(rows[0]), 2)
        self.assertEqual(rows[2], [])


class AccountsBugFixTests(unittest.TestCase):
    def _fake_manager(self, count=8, delay=0.08):
        infos = [SimpleNamespace(service=f"svc{i}",
                                 username=f"user{i}")
                 for i in range(count)]

        class _Manager:
            def list_accounts(self, active_only=False):
                return list(infos)

            def resolve_account(self, service, username):
                time.sleep(delay)
                raise LookupError("machinery-only")

        return _Manager()

    def test_health_sweep_parallel_order_preserved(self):
        from nomorals.accounts.health import check_all_health
        started = time.monotonic()
        sweep = check_all_health(self._fake_manager(),
                                 SimpleNamespace(), timeout=1.0)
        elapsed = time.monotonic() - started
        self.assertEqual([a["service"] for a in sweep["accounts"]],
                         [f"svc{i}" for i in range(8)])
        self.assertEqual(sweep["summary"], {"unknown": 8})
        # Serial would be >= 0.64s of probe delay alone.
        self.assertLess(elapsed, 0.45)
        serial = check_all_health(self._fake_manager(count=3),
                                  SimpleNamespace(), timeout=1.0,
                                  workers=1)
        self.assertEqual(len(serial["accounts"]), 3)

    def test_temp_mail_cascade_parallel_probe_preference(self):
        from nomorals.accounts import temp_mail
        probed = []
        lock = threading.Lock()

        class _Prov:
            def __init__(self, name, ok):
                self.name, self.ok = name, ok

            def probe(self):
                time.sleep(0.15)
                with lock:
                    probed.append(self.name)
                return self.ok

            def grab_address(self):
                return SimpleNamespace(
                    address=f"{self.name}@example.test",
                    provider=self.name)

        providers = {"slowdead": _Prov("slowdead", False),
                     "winner": _Prov("winner", True),
                     "later": _Prov("later", True)}
        started = time.monotonic()
        with mock.patch.object(
                temp_mail, "get_provider",
                side_effect=lambda n: providers[n]):
            addr = temp_mail.grab_address_cascade(
                ["slowdead", "winner", "later"])
        elapsed = time.monotonic() - started
        self.assertEqual(addr.provider, "winner")
        self.assertEqual(sorted(probed),
                         ["later", "slowdead", "winner"])
        self.assertLess(elapsed, 0.35)  # serial probes: >= 0.45s

    def test_temp_sms_cascade_parallel_probe_preference(self):
        from nomorals.accounts import temp_sms

        class _Prov:
            def __init__(self, name, ok):
                self.name, self.ok = name, ok

            def probe(self):
                time.sleep(0.15)
                return self.ok

            def list_numbers(self, country="us", limit=3):
                return [SimpleNamespace(
                    number="+1000", masked="+1***", country=country,
                    country_name="US", provider=self.name,
                    inbox_id="1")]

            def rank_numbers(self, numbers):
                return numbers

        providers = {"dead": _Prov("dead", False),
                     "winner": _Prov("winner", True)}
        started = time.monotonic()
        with mock.patch.object(
                temp_sms, "get_provider",
                side_effect=lambda n: providers[n]):
            result = temp_sms.grab_number_cascade(
                providers=("dead", "winner"))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["provider"], "winner")
        self.assertLess(time.monotonic() - started, 0.25)  # serial >= 0.3s

    def test_oauth_refresh_singleflight_and_string_expiry(self):
        from nomorals.accounts.sessions import (
            OAuthToken, SessionManager)

        class _Vault:
            class db:
                @staticmethod
                def transaction():
                    import contextlib
                    return contextlib.nullcontext()

                @staticmethod
                def execute(*a, **k):
                    return None

                @staticmethod
                def query_one(*a, **k):
                    return None

            def store(self, **kw):
                return None

        sm = SessionManager.__new__(SessionManager)
        sm.vault = _Vault()
        sm._sessions = {}
        sm._refresh_locks = {}
        sm._refresh_locks_guard = threading.Lock()

        calls = {"n": 0}
        lock = threading.Lock()

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({
                    "access_token": "fresh",
                    "expires_in": "3600",  # string: used to crash
                    "refresh_token": "rotated",
                    "token_type": "Bearer", "scope": "",
                }).encode()

        def fake_urlopen(req, timeout=10):
            with lock:
                calls["n"] += 1
            time.sleep(0.05)
            return _Resp()

        # Seed an expired stored token so set_oauth_token has a home.
        from nomorals.accounts.sessions import Session
        session = Session(service="svc", username="u")
        session.oauth_token = OAuthToken(
            access_token="old", expires_at=time.time() - 10,
            refresh_token="old-rt")
        sm._sessions["svc/u"] = session
        with mock.patch.object(sm, "get_session",
                               return_value=session), \
                mock.patch.object(sm, "update_session",
                                  return_value=None), \
                mock.patch("urllib.request.urlopen", fake_urlopen):
            results = []
            threads = [threading.Thread(
                target=lambda: results.append(sm.refresh_oauth_token(
                    "svc", "u", "old-rt", "cid", "cs",
                    "https://example.test/token")))
                for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(results), 6)
        self.assertTrue(all(r.access_token == "fresh"
                            for r in results))
        # Singleflight + rotation check: one network refresh total.
        self.assertEqual(calls["n"], 1)

    def test_accounts_tool_department_action_no_vault(self):
        from nomorals.tools.accounts import accounts_tool
        result = accounts_tool("department",
                               {"sub_action": "qa"}, context=None)
        self.assertTrue(result["ok"], result)

    def test_characters_tool_department_action(self):
        from nomorals.tools.characters import run_characters
        payload = json.loads(run_characters(None, "department", "qa"))
        self.assertTrue(payload["ok"], payload)

    def test_partner_core_tool_registers(self):
        from nomorals.tools.partner_department import register
        registered = {}

        class _Registry:
            def register(self, name, **kw):
                def deco(fn):
                    registered[name] = fn
                    return fn
                return deco

        register(_Registry())
        self.assertIn("partner_department", registered)
        self.assertIn("partner_core_department", registered)
        self.assertTrue(registered["partner_core_department"]("qa")["ok"])


if __name__ == "__main__":
    unittest.main()
