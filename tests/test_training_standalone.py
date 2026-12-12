"""Standalone tests for the training surface (census #18, training).

Covers only what this round added: the brain run-control tools
(:mod:`nomorals.training.brain_tools`), the ``NM_TRAIN_*`` caps
(:mod:`nomorals.training.caps`), the dry-run plan + honest backend
status (:mod:`nomorals.training.run_plan`), and the new
``nm train --plan / --conditions / --prepare-conditions`` flags.
All offline, in-memory DB, no GPU, no real run ever starts.
"""

from __future__ import annotations

import argparse
import io
import os
import unittest
from contextlib import redirect_stdout

from nomorals.agents.context import build_context
from nomorals.cmdline import _parser
from nomorals.cmdline.commands.train import _cmd_train
from nomorals.storage.db import Database
from nomorals.training import brain_tools, caps
from nomorals.training.registry import TrainingRegistry


def _ctx():
    db = Database(":memory:")
    db.migrate()
    return build_context(db=db, with_tools=False,
                         with_router=False, with_memory=False)


def _args(**overrides: object) -> argparse.Namespace:
    ns = argparse.Namespace(
        backends=False, run=False, backend="", base_model="",
        json=False, quick=False, status=False,
        export_telegram=False, continual=False, dataset="",
        plan=False, conditions=False, prepare_conditions=False,
        model="", model_name="", data_root="", demo_encoders=False,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def _run_cmd(args: argparse.Namespace, ctx) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _cmd_train(args, ctx)
    return rc, buf.getvalue()


class CapsTests(unittest.TestCase):
    def test_defaults_are_the_old_hardcoded_values(self) -> None:
        for name in ("NM_TRAIN_MAX_STEPS", "NM_TRAIN_MAX_ROW_CHARS",
                     "NM_TRAIN_MAX_ROWS", "NM_TRAIN_BUFFER_CAPACITY",
                     "NM_TRAIN_MAX_RUNS", "NM_TRAIN_MAX_PENDING"):
            os.environ.pop(name, None)
        self.assertEqual(caps.max_steps(), 6000)
        self.assertEqual(caps.max_row_chars(), 1600)
        self.assertEqual(caps.max_rows_hard(), 50_000)
        self.assertEqual(caps.buffer_capacity(), 2000)
        self.assertEqual(caps.max_runs(), 50)
        self.assertEqual(caps.max_pending(), 500)

    def test_zero_means_unlimited(self) -> None:
        os.environ["NM_TRAIN_MAX_STEPS"] = "0"
        os.environ["NM_TRAIN_MAX_ROWS"] = "0"
        try:
            self.assertEqual(caps.max_steps(), 0)
            self.assertEqual(caps.max_rows_hard(), 0)
            snap = caps.caps_snapshot()
            self.assertTrue(snap["NM_TRAIN_MAX_STEPS"]["unlimited"])
            self.assertTrue(snap["NM_TRAIN_MAX_STEPS"]["from_env"])
        finally:
            os.environ.pop("NM_TRAIN_MAX_STEPS", None)
            os.environ.pop("NM_TRAIN_MAX_ROWS", None)

    def test_unparseable_or_negative_falls_back_to_default(self) -> None:
        os.environ["NM_TRAIN_MAX_STEPS"] = "not-a-number"
        os.environ["NM_TRAIN_MAX_RUNS"] = "-3"
        try:
            self.assertEqual(caps.max_steps(), 6000)
            self.assertEqual(caps.max_runs(), 50)
        finally:
            os.environ.pop("NM_TRAIN_MAX_STEPS", None)
            os.environ.pop("NM_TRAIN_MAX_RUNS", None)


class PlanTests(unittest.TestCase):
    def test_dry_run_plan_never_starts_a_run(self) -> None:
        ctx = _ctx()
        plan = brain_tools.plan(ctx)
        self.assertFalse(plan["ready"])
        self.assertTrue(plan["blockers"])
        self.assertIn("caps", plan)
        self.assertEqual(TrainingRegistry(ctx.db).stats()["total"], 0)

    def test_plan_names_the_cost(self) -> None:
        ctx = _ctx()
        plan = brain_tools.plan(ctx)
        self.assertIn("cost_warning", plan)
        self.assertIn("GPU", plan["cost_warning"])

    def test_start_without_confirm_returns_plan_and_starts_nothing(self) -> None:
        ctx = _ctx()
        result = brain_tools.start(ctx)
        self.assertFalse(result["ok"])
        self.assertTrue(result["needs_confirmation"])
        self.assertIn("plan", result)
        self.assertEqual(TrainingRegistry(ctx.db).stats()["total"], 0)

    def test_start_with_confirm_but_unready_plan_refuses(self) -> None:
        ctx = _ctx()
        result = brain_tools.start(ctx, confirm="yes")
        self.assertFalse(result["ok"])
        self.assertIn("blockers", result)
        self.assertEqual(TrainingRegistry(ctx.db).stats()["total"], 0)

    def test_start_rejects_anything_but_exact_yes(self) -> None:
        ctx = _ctx()
        for confirm in ("yes please", "ok", "go", "y", "YES!"):
            result = brain_tools.start(ctx, confirm=confirm)
            self.assertTrue(result.get("needs_confirmation"),
                            f"confirm={confirm!r} must not start a run")


class StatusTests(unittest.TestCase):
    def test_status_lists_all_backends_honestly(self) -> None:
        ctx = _ctx()
        out = brain_tools.status(ctx)
        names = {row["name"] for row in out["backends"]["backends"]}
        self.assertTrue({"axolotl", "llama_factory", "mlx", "unsloth",
                         "native"} <= names)
        for row in out["backends"]["backends"]:
            self.assertIn("available", row)
            self.assertIn("reason", row)
        self.assertIn("has_gpu", out["backends"]["gpu"])

    def test_status_of_unknown_run_errors(self) -> None:
        ctx = _ctx()
        with self.assertRaises(Exception):
            brain_tools.status(ctx, run="no-such-run")

    def test_cancel_refuses_a_live_run(self) -> None:
        ctx = _ctx()
        registry = TrainingRegistry(ctx.db)
        run = registry.start("live-run")
        result = brain_tools.cancel(ctx, run=run.id)
        self.assertFalse(result["ok"])
        self.assertIn("live", result["error"])

    def test_promote_refuses_a_run_with_no_metrics(self) -> None:
        ctx = _ctx()
        registry = TrainingRegistry(ctx.db)
        run = registry.start("unevaluated-run")
        registry.complete(run, metrics={}, output_path="")
        result = brain_tools.promote(ctx, run=run.id)
        self.assertFalse(result["ok"])
        self.assertIn("metrics", result["error"])

    def test_cancel_reaps_a_crashed_run(self) -> None:
        ctx = _ctx()
        registry = TrainingRegistry(ctx.db)
        registry.start("crashed-run")
        result = brain_tools.cancel(ctx, reap="true")
        self.assertTrue(result["ok"])
        self.assertEqual(result["reaped"], 1)


class CliTests(unittest.TestCase):
    def test_plan_flag_parses_and_defaults_off(self) -> None:
        args = _parser().parse_args(["train", "--plan"])
        self.assertTrue(args.plan)
        args = _parser().parse_args(["train"])
        self.assertFalse(args.plan)
        self.assertFalse(args.conditions)
        self.assertFalse(args.prepare_conditions)

    def test_conditions_and_prepare_flags_parse(self) -> None:
        args = _parser().parse_args(
            ["train", "--conditions", "--model", "ltx_video"])
        self.assertTrue(args.conditions)
        self.assertEqual(args.model, "ltx_video")
        args = _parser().parse_args(
            ["train", "--prepare-conditions", "--data-root", "/tmp/x",
             "--demo-encoders"])
        self.assertTrue(args.prepare_conditions)
        self.assertTrue(args.demo_encoders)

    def test_cli_plan_is_a_dry_run(self) -> None:
        ctx = _ctx()
        rc, text = _run_cmd(_args(plan=True), ctx)
        self.assertEqual(rc, 1)  # not ready: no data on a fresh DB
        self.assertIn("NOT ready", text)
        self.assertEqual(TrainingRegistry(ctx.db).stats()["total"], 0)

    def test_cli_conditions_runs_the_parity_suite(self) -> None:
        ctx = _ctx()
        rc, text = _run_cmd(_args(conditions=True), ctx)
        self.assertIn("parity:", text)
        self.assertEqual(rc, 0)

    def test_cli_prepare_conditions_with_no_data_root_fails_honestly(self) -> None:
        ctx = _ctx()
        rc, _text = _run_cmd(
            _args(prepare_conditions=True, demo_encoders=True), ctx)
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
