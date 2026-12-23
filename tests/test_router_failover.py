"""R8: router failover paths (nomorals.llm.router).

Covers the previously untested critical failover behavior: embed failover,
vision capability gating, failover bookkeeping (degraded/failed_providers/
fallback_note), the all-cooling-down path, probe(), and repair hooks.
All offline with mock providers.
"""

from __future__ import annotations

import unittest

from nomorals.llm.base import Message
from nomorals.core.errors import ModelError, ProviderUnavailable
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.router import LLMRouter, ProviderHealth


class _BoomChat(MockProvider):
    def chat(self, messages, params=None, **kw):
        raise RuntimeError("chat boom")


class _BoomEmbed(MockProvider):
    def embed(self, texts, **kw):
        raise RuntimeError("embed boom")


class _SickHealth(MockProvider):
    def health(self):
        raise RuntimeError("health check exploded")


def _router(**kw):
    return LLMRouter(cooldown_seconds=60.0, failure_threshold=2, **kw)


class EmbedFailoverTests(unittest.TestCase):
    def test_embed_failover_to_next_provider(self):
        r = _router()
        r.add(_BoomEmbed(model="bad"), name="bad", primary=True)
        r.add(MockProvider(model="good"), name="good")
        vectors = r.embed(["hello"])
        self.assertEqual(len(vectors), 1)
        self.assertEqual(len(vectors[0]), r.get("good").dimensions)

    def test_embed_no_capable_provider(self):
        r = _router()

        class _NoEmbed(MockProvider):
            @property
            def capabilities(self):
                return {"chat"}

        r.add(_NoEmbed(model="x"), name="x")
        # Contract: embed() never raises — it returns [] and records a
        # typed error on the router.
        self.assertEqual(r.embed(["hello"]), [])
        self.assertIn("embed", r.last_embed_error or "")
        self.assertEqual(r.last_embed_failure_class, "config")

    def test_embed_all_fail(self):
        r = _router()
        r.add(_BoomEmbed(model="b1"), name="b1")
        r.add(_BoomEmbed(model="b2"), name="b2")
        self.assertEqual(r.embed(["hello"]), [])
        self.assertIsNotNone(r.last_embed_error)
        self.assertEqual(r.last_embed_failure_class, "unknown")

    def test_embed_skips_cooling_down(self):
        r = _router()
        bad = _BoomEmbed(model="bad")
        r.add(bad, name="bad", primary=True)
        r.add(MockProvider(model="good"), name="good")
        r.embed(["x"])  # bad fails (1), good serves
        r.embed(["x"])  # bad fails (2) → over threshold → 60s cooldown
        before = r._health["bad"].failures
        self.assertEqual(before, 2)
        # bad is cooling down: served straight by good, no new failure logged
        vectors = r.embed(["x"])
        self.assertEqual(len(vectors[0]), r.get("good").dimensions)
        self.assertEqual(r._health["bad"].failures, before)


class VisionGatingTests(unittest.TestCase):
    def test_describe_image_requires_vision_capability(self):
        r = _router()
        r.add(MockProvider(model="m"), name="m")  # mock has no "vision" cap
        # Contract: routing failures return a typed error response,
        # never raise.
        resp = r.describe_image(b"bytes", "what is this")
        self.assertFalse(resp.ok)
        self.assertIn("vision", resp.error or "")


class FailoverBookkeepingTests(unittest.TestCase):
    def test_failover_marks_degraded_with_chain(self):
        r = _router()
        r.add(_BoomChat(model="bad"), name="bad", primary=True)
        r.add(MockProvider(model="good"), name="good")
        resp = r.chat([Message.user("hi")])
        self.assertTrue(resp.ok)
        self.assertTrue(resp.degraded)
        self.assertEqual(resp.failed_providers, ["bad"])
        self.assertIn("bad failed", resp.fallback_note)
        self.assertIn("served by good", resp.fallback_note)
        self.assertEqual(r.stats["failovers"], 1)

    def test_all_cooling_down(self):
        r = _router()
        r.add(_BoomChat(model="a"), name="a")
        r.add(_BoomChat(model="b"), name="b")
        r.chat([Message.user("hi")])  # failure 1 (no cooldown yet)
        r.chat([Message.user("hi")])  # failure 2 → both cooling down
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        self.assertIn("cooling down", resp.error)

    def test_total_failure_reports_chain(self):
        r = _router()
        r.add(_BoomChat(model="a"), name="a", primary=True)
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        self.assertEqual(resp.failed_providers, ["a"])
        self.assertIn("no provider served this call", resp.fallback_note)
        self.assertEqual(r.stats["failures"], 1)


class ProbeTests(unittest.TestCase):
    def test_probe_reports_per_provider(self):
        r = _router()
        r.add(MockProvider(model="ok"), name="ok")
        r.add(_SickHealth(model="sick"), name="sick")
        self.assertEqual(r.probe(), {"ok": True, "sick": False})


class RepairHookTests(unittest.TestCase):
    def test_dict_repair_hook_called_on_failure(self):
        fired = []
        r = _router(repair_hooks={"fix": lambda: fired.append(1)})
        r.add(_BoomChat(model="a"), name="a")
        r.chat([Message.user("hi")])
        self.assertEqual(fired, [1])
        self.assertEqual(r.stats["repairs"], 1)
        # per-hook cooldown: a second immediate failure does not refire it
        r.chat([Message.user("hi")])
        self.assertEqual(fired, [1])

    def test_list_repair_hook_called(self):
        seen = []
        r = _router(repair_hooks=[lambda name, error: seen.append((name, error))])
        r.add(_BoomChat(model="a"), name="a")
        r.chat([Message.user("hi")])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "a")
        self.assertIn("boom", seen[0][1])

    def test_repair_hook_exception_swallowed(self):
        def _bad():
            raise RuntimeError("hook boom")

        r = _router(repair_hooks={"bad": _bad})
        r.add(_BoomChat(model="a"), name="a")
        r.chat([Message.user("hi")])  # hook raises — dispatch must survive
        r.chat([Message.user("hi")])
        self.assertEqual(r.stats["failures"], 2)


class _FlakyHealth(MockProvider):
    """Health probe flips with ``healthy`` — a fixed config, re-verified."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.healthy = False

    def health_detail(self):
        if self.healthy:
            return True, ""
        return False, "404 model not found"


class HealthRehabilitationTests(unittest.TestCase):
    """A provider that just proved it works must not stay parked.

    Regression: verify() reported "ok" after the operator fixed a
    config error, yet the 1h cooldown from the earlier failed verify
    kept every dispatch skipping the provider; likewise a routed
    success left cooldown/failure_class/last_error standing, so status
    reported a working provider as cooling/auth-failed.
    """

    def test_verify_ok_rehabilitates_cooling_provider(self):
        clock = [1000.0]
        r = LLMRouter(clock=lambda: clock[0], budget_mode="unlimited")
        provider = _FlakyHealth(model="m")
        r.add(provider, name="flaky", primary=True)
        report = r.verify()
        self.assertEqual(report["failed"], ["flaky"])
        self.assertTrue(r.is_cooling_down("flaky"))
        self.assertGreater(r.cooldown_remaining("flaky"), 0.0)
        # Operator fixes the model name and re-verifies: ok must mean
        # routable, not ok-but-parked for the rest of the hour.
        provider.healthy = True
        report = r.verify()
        self.assertEqual(report["ok"], ["flaky"])
        self.assertTrue(report["details"]["flaky"]["rehabilitated"])
        self.assertFalse(r.is_cooling_down("flaky"))
        self.assertEqual(r.cooldown_remaining("flaky"), 0.0)
        resp = r.chat([Message.user("hi")])
        self.assertTrue(resp.ok, resp.error)

    def test_record_success_clears_current_failure_surface(self):
        health = ProviderHealth(name="y")
        health.failure_class = "auth"
        health.record_failure("401 invalid api key", cooldown=600.0, now=100.0)
        self.assertFalse(health.available(100.0))
        health.record_success(12.0)
        self.assertEqual(health.cooldown_until, 0.0)
        self.assertEqual(health.failure_class, "")
        self.assertEqual(health.last_error, "")
        self.assertTrue(health.available(100.0))
        # History is kept, not erased.
        self.assertEqual((health.calls, health.failures), (2, 1))

    def test_available_at_clock_origin(self):
        # now=0.0 is a valid injected-clock reading, not "no clock".
        health = ProviderHealth(name="x")
        health.record_failure("boom", cooldown=30.0, now=0.0)
        self.assertFalse(health.available(0.0))
        self.assertTrue(health.available(30.0))

    def test_snapshot_cooling_down_uses_router_clock(self):
        clock = [1_000_000_000.0]
        r = LLMRouter(clock=lambda: clock[0], budget_mode="unlimited")
        r.add(MockProvider(model="m"), name="m")
        # Cooldown lapsed in router-clock units: dispatch would attempt
        # it, so the snapshot must not report it cooling.
        r._health["m"].cooldown_until = clock[0] - 60.0
        snap = r.stats_snapshot()
        self.assertFalse(snap["health"]["m"]["cooling_down"])
        r._health["m"].cooldown_until = clock[0] + 60.0
        snap = r.stats_snapshot()
        self.assertTrue(snap["health"]["m"]["cooling_down"])


if __name__ == "__main__":
    unittest.main()
