"""Audit fixes — LLM: CR-13 (promotion gate), H-15 (budget / typed
errors / cheap verify), H-16 (mock opt-in)."""

from __future__ import annotations

import unittest

from nomorals.core.errors import ValidationError
from nomorals.llm.base import Message
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.providers.registry import build_provider
from nomorals.llm.registry import ModelRegistry
from nomorals.llm.router import LLMRouter
from nomorals.storage.db import Database
from nomorals.training.registry import RunStatus, TrainingRegistry


def _db_with_models() -> Database:
    db = Database(":memory:")
    db.migrate()
    return db


class _Spendable(MockProvider):
    """A mock-shaped provider that costs money (budget must gate it)."""

    zero_cost = False


class _BoomChat(MockProvider):
    def chat(self, messages, params=None, **kw):
        raise RuntimeError("chat boom")


class GateModeTests(unittest.TestCase):
    def setUp(self):
        self.db = _db_with_models()
        self.models = ModelRegistry(self.db)
        self.models.register("incumbent", kind="foundation", activate=True)
        self.models.record_eval("incumbent", {"score": 0.50})
        self.models.register_finetune(
            "ft-1", base_model="incumbent", output_path="/tmp/x")

    def tearDown(self):
        self.db.close()

    def test_strict_activate_refuses_ungated_finetune(self):
        with self.assertRaises(ValidationError):
            self.models.activate("ft-1")
        # Foundations are unaffected by the gate.
        self.models.register("other", kind="foundation")
        self.assertTrue(self.models.activate("other"))
        self.assertEqual(self.models.active().name, "other")

    def test_approval_force_needs_approver_reason_token(self):
        approval = ModelRegistry(self.db, gate_mode="approval")
        with self.assertRaises(ValidationError):
            approval.activate("ft-1", force=True)
        with self.assertRaises(ValidationError):
            approval.activate("ft-1", force=True, approver="owner")
        with self.assertRaises(ValidationError):
            approval.activate("ft-1", force=True, approver="owner",
                              reason="test")
        self.assertTrue(approval.activate(
            "ft-1", force=True, approver="owner", reason="test",
            confirmation_token="tok-1"))
        self.assertEqual(self.models.active().name, "ft-1")

    def test_disabled_mode_allows_with_warning(self):
        disabled = ModelRegistry(self.db, gate_mode="disabled")
        self.assertTrue(disabled.activate("ft-1"))
        self.assertEqual(self.models.active().name, "ft-1")

    def test_gate_status_reports_record(self):
        self.assertFalse(
            self.models.gate_status("ft-1")["has_passing_gate_record"])
        self.assertTrue(self.models.gate_status("ft-1")["gate_required"])
        self.assertTrue(self.models.gate_status("incumbent")["has_passing_gate_record"])


class BeatsIncumbentTests(unittest.TestCase):
    def setUp(self):
        self.db = _db_with_models()
        self.models = ModelRegistry(self.db)

    def tearDown(self):
        self.db.close()

    def test_both_scored_same_metric_set(self):
        self.models.register("inc", kind="foundation", activate=True)
        self.models.record_eval("inc", {"score": 0.50, "accuracy": 0.60})
        self.models.register_finetune("ft", base_model="inc", output_path="/tmp/x")
        self.models.record_eval("ft", {"score": 0.80, "accuracy": 0.70})
        self.assertTrue(self.models.beats_incumbent("ft"))
        self.assertTrue(self.models.beats_incumbent(
            "ft", metrics=("score", "accuracy")))
        self.models.record_eval("ft", {"score": 0.40, "accuracy": 0.70})
        self.assertFalse(self.models.beats_incumbent(
            "ft", metrics=("score", "accuracy")))

    def test_unscored_challenger_or_champion_never_beats(self):
        self.models.register("inc", kind="foundation", activate=True)
        self.models.record_eval("inc", {"score": 0.50})
        self.models.register_finetune("ft", base_model="inc", output_path="/tmp/x")
        # Challenger unscored.
        self.assertFalse(self.models.beats_incumbent("ft"))
        # Champion unscored (challenger scored).
        self.models.record_eval("ft", {"score": 0.90})
        self.models.register("inc2", kind="foundation", activate=True)
        self.assertFalse(self.models.beats_incumbent("ft"))

    def test_no_incumbent_requires_scored_candidate(self):
        self.models.register_finetune("ft", base_model="inc", output_path="/tmp/x")
        self.assertFalse(self.models.beats_incumbent("ft"))
        self.models.record_eval("ft", {"score": 0.90})
        self.assertTrue(self.models.beats_incumbent("ft"))


class EvaluateAndDemoteTests(unittest.TestCase):
    def setUp(self):
        self.db = _db_with_models()
        self.models = ModelRegistry(self.db)
        self.runs = TrainingRegistry(self.db)
        self.models.register("incumbent", kind="foundation", activate=True)

    def tearDown(self):
        self.db.close()

    def test_evaluate_margin_none_fails_with_unscored_champion(self):
        # Champion is ACTIVE but unscored: margin is None and the
        # challenger must not pass.
        self.models.register_finetune("ft", base_model="incumbent",
                                      output_path="/tmp/x")
        self.models.record_eval("ft", {"score": 0.90})
        run = self.runs.start("r1", base_model="incumbent", output_model="ft")
        run.metrics = {"score": 0.90}
        self.runs.save(run)
        self.assertFalse(self.runs.evaluate(run))
        self.assertFalse(self.runs.get(run.id).gate_passed)
        reason = self.runs.get(run.id).metadata["gate"]["reason"]
        self.assertIn("champion unscored", reason)

    def test_demote_failure_stays_promoted(self):
        self.models.record_eval("incumbent", {"score": 0.50})
        self.models.register_finetune("ft", base_model="incumbent",
                                      output_path="/tmp/x")
        self.models.record_eval("ft", {"score": 0.90})
        run = self.runs.start("r1", base_model="incumbent", output_model="ft")
        run.metrics = {"score": 0.90}
        self.runs.save(run)
        self.assertTrue(self.runs.evaluate(run))
        self.assertTrue(self.runs.promote(run))
        # The displaced incumbent is gone: demote cannot restore it.
        self.models.delete("incumbent")
        self.assertFalse(self.runs.demote(run, reason="bad"))
        saved = self.runs.get(run.id)
        self.assertEqual(saved.status, RunStatus.PROMOTED)
        self.assertTrue(saved.metadata.get("demote_failed"))
        self.assertEqual(self.models.active().name, "ft")


class BudgetTests(unittest.TestCase):
    def test_required_budget_blocks_spendable_but_not_zero_cost(self):
        r = LLMRouter(budget_mode="required")
        r.add(_Spendable(model="spend"), name="spend", primary=True)
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        self.assertEqual(resp.failure_class, "budget")
        self.assertIn("budget", resp.error or "")
        # Mock is zero-cost: exempt from the budget gate.
        r2 = LLMRouter(budget_mode="required")
        r2.add(MockProvider(model="m"), name="m", primary=True)
        self.assertTrue(r2.chat([Message.user("hi")]).ok)
        # A budget unblocks the spendable provider.
        r.set_daily_budget(10.0)
        self.assertTrue(r.chat([Message.user("hi")]).ok)

    def test_unlimited_budget_is_explicit_opt_in(self):
        r = LLMRouter(budget_mode="unlimited")
        r.add(_Spendable(model="spend"), name="spend", primary=True)
        self.assertTrue(r.chat([Message.user("hi")]).ok)
        self.assertEqual(r.stats_snapshot()["budget_mode"], "unlimited")
        self.assertFalse(r.stats_snapshot()["budget_configured"])
        with self.assertRaises(ValueError):
            LLMRouter(budget_mode="whatever")

    def test_route_price_reads_model_registry(self):
        db = _db_with_models()
        try:
            models = ModelRegistry(db)
            models.register("spendable", kind="foundation")
            models.set_pricing("spendable", price_in=2.5, price_out=5.0)
            r = LLMRouter()
            r.set_model_registry(models)
            self.assertEqual(r._route_price("spendable"), 2.5)
            self.assertEqual(r._route_price("unknown-model"), 0.0)
        finally:
            db.close()

    def test_embed_safe_returns_typed_error_never_raises(self):
        r = LLMRouter()

        class _NoEmbed(MockProvider):
            @property
            def capabilities(self):
                return {"chat"}

        r.add(_NoEmbed(model="x"), name="x")
        vectors, error = r.embed_safe(["hello"])
        self.assertEqual(vectors, [])
        self.assertIn("embed", error)
        self.assertEqual(r.last_embed_failure_class, "config")
        self.assertEqual(r.embed(["hello"]), [])

    def test_verify_uses_health_probe_not_chat(self):
        r = LLMRouter()
        r.add(_BoomChat(model="boom"), name="boom")
        report = r.verify()
        # _BoomChat.chat raises, but health is fine — verify must pass
        # because it probes health, never chat.
        self.assertIn("boom", report["ok"])
        self.assertEqual(report["failed"], [])

    def test_empty_router_chat_returns_typed_error(self):
        r = LLMRouter()
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        self.assertTrue(resp.error)


class MockOptInTests(unittest.TestCase):
    def test_mock_build_requires_explicit_opt_in(self):
        with self.assertRaises(ValueError):
            build_provider("mock")
        provider = build_provider("mock", allow_mock=True)
        self.assertTrue(provider.zero_cost)
        self.assertEqual(provider.model, "mock-7b")

    def test_mock_spec_declares_opt_in(self):
        from nomorals.llm.providers.registry import list_provider_specs
        spec = next(s for s in list_provider_specs() if s.id == "mock")
        self.assertTrue(spec.requires_explicit_opt_in)
        self.assertTrue(spec.to_dict()["requires_explicit_opt_in"])


if __name__ == "__main__":
    unittest.main()
