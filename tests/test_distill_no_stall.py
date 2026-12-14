"""Distill tick must not go silent (owner live screenshots 2026-12-13).

Root cause (measured): the distill tick's ``NativeTrainer.fit`` ran
pure-Python batch math at ~10 ms per training position (a 4-example
batch took 20 s), reported no observed progress at all, and never
checked for cancellation or abandonment — so a realistic tick
(hundreds of kept pairs, tens of thousands of positions) ran
hundreds of seconds silent, was abandoned at the 300 s window, and
the abandoned thread ground on for the whole fit holding one of the
2 abandoned-worker slots.  Two such abandonments latched the
scheduler: every tick failed with "abandoned worker cap reached
(2 live abandoned workers, cap 2 — the box is out of threads)".

The fix, pinned here:
* numpy vectorized batch math (same math, parity-tested) — the tick
  finishes in seconds, not minutes;
* observed progress per batch/example — the silence window extends
  while real work advances;
* cooperative stop — an abandoned worker unwinds promptly instead
  of lingering;
* the abandoned-worker cap is env-configurable with 0 = unlimited
  (default), so one stuck job can never latch every tick again.
"""

from __future__ import annotations

import os
import random
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.scheduler import Scheduler
from nomorals.core.progress import (
    current_worker_abandoned,
    register_worker,
    snapshot_for,
    unregister_worker,
)
from nomorals.storage.db import Database
from nomorals.training.dataset import Example, Turn
from nomorals.training.distill_driver import (
    DistillState,
    run_distill_once,
)
from nomorals.training.distillation import DistillationPair, DistillationStore
from nomorals.training.tokenize import BPETokenizer
from nomorals.training.trainer import NativeTrainer, TrainConfig

try:
    import numpy as _np

    _HAVE_NUMPY = True
except Exception:  # noqa: BLE001 - numpy is optional for the trainer
    _np = None  # type: ignore[assignment]
    _HAVE_NUMPY = False

_WORDS = ["the", "quick", "brown", "fox", "jumps", "over", "the",
          "lazy", "dog", "and", "runs", "through", "the", "forest",
          "to", "find", "food", "water", "shelter", "friends"]


def _text(n_words: int, seed: int) -> str:
    return " ".join(_WORDS[(seed + i * 7) % len(_WORDS)]
                    for i in range(n_words))


def _examples(count: int = 40) -> list[Example]:
    return [
        Example(turns=[
            Turn("user", f"please count the items in batch number {n}"),
            Turn("assistant", f"batch number {n} contains exactly {n} items."),
        ])
        for n in range(count)
    ]


def _pairs(count: int, answer_words: int = 120) -> list[DistillationPair]:
    # The pair index rides in the text: the store dedups by
    # hash(prompt, answer), so two identical texts would collapse.
    return [
        DistillationPair(
            prompt=_text(20, i) + f" number {i}",
            context=_text(10, i + 5),
            answer=_text(answer_words, i * 3 + 1) + f" number {i}",
            created_at=float(i))
        for i in range(count)
    ]


def _ctx(**kw):
    db = Database(":memory:")
    db.migrate()
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw2: SimpleNamespace(
            ok=True, value="ok", error=None))
    ctx = SimpleNamespace(db=db, tools=tools, settings=SimpleNamespace(),
                          extras={})
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _sched(**kw) -> Scheduler:
    return Scheduler(_ctx(), max_concurrent=2, **kw)


def _tool_row(name: str = "job1", *, run_timeout_s: float = 0.0) -> dict:
    return {"id": f"job-{name}", "name": name, "payload_kind": "tool",
            "payload": "{}", "run_timeout_s": run_timeout_s,
            "progress_unit": "", "progress_total": 0.0,
            "detached": False, "max_retries": 0, "retry_count": 0,
            "last_result": ""}


def _small_weights(rng: random.Random, hidden: int, vocab: int):
    emb = [[rng.uniform(-0.1, 0.1) for _ in range(hidden)]
           for _ in range(vocab)]
    hw = [[rng.uniform(-0.2, 0.2) for _ in range(hidden)]
          for _ in range(hidden)]
    hb = [0.0] * hidden
    ow = [[rng.uniform(-0.05, 0.05) for _ in range(vocab)]
          for _ in range(hidden)]
    ob = [0.0] * vocab
    return emb, hw, hb, ow, ob


class NumpyParityTests(unittest.TestCase):
    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_batch_gradients_match_pure_python(self) -> None:
        """The numpy path is the same math as the pure path."""
        rng = random.Random(7)
        hidden, vocab, context = 8, 40, 4
        cfg = TrainConfig(hidden_size=hidden, context_window=context,
                          epochs=1, batch_size=4)
        tok = BPETokenizer.train(
            [e.to_chatml() for e in _examples(8)], vocab_size=400)
        trainer = NativeTrainer(tok, cfg)
        emb, hw, hb, ow, ob = _small_weights(rng, hidden, vocab)
        batch = [[rng.randrange(vocab) for _ in range(12)]
                 for _ in range(4)]
        pure = trainer._batch_gradients(batch, emb, hw, hb, ow, ob)
        vec = trainer._numpy_batch_gradients(batch, emb, hw, hb, ow, ob)
        self.assertEqual(pure[6], vec[6], "same position count")
        self.assertAlmostEqual(pure[0], vec[0], places=9,
                               msg=f"loss differs: {pure[0]} vs {vec[0]}")
        for name, a, b in zip(
                ("embed", "hidden_w", "hidden_b", "out_w", "out_b"),
                pure[1:6], vec[1:6], strict=True):
            _np.testing.assert_allclose(
                _np.asarray(a, dtype=float), _np.asarray(b, dtype=float),
                rtol=1e-9, atol=1e-12, err_msg=f"grad {name} differs")

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_fit_matches_pure_python(self) -> None:
        """Same data/seed: the numpy fit lands on the same loss."""
        examples = _examples(40)
        tok = BPETokenizer.train([e.to_chatml() for e in examples],
                                 vocab_size=400)
        cfg = dict(hidden_size=16, context_window=8, epochs=2,
                   batch_size=6, learning_rate=0.08)
        _, m_vec = NativeTrainer(
            tok, TrainConfig(vectorize=True, **cfg)).fit(examples)
        _, m_pure = NativeTrainer(
            tok, TrainConfig(vectorize=False, **cfg)).fit(examples)
        self.assertEqual(m_vec.backend, "numpy")
        self.assertEqual(m_pure.backend, "native")
        self.assertLess(abs(m_vec.final_loss - m_pure.final_loss), 1e-6,
                        f"loss diverged: {m_vec.final_loss} vs "
                        f"{m_pure.final_loss}")
        self.assertLess(m_vec.train_loss_history[-1],
                        m_vec.train_loss_history[0],
                        "numpy fit must still learn")


class ObservedProgressTests(unittest.TestCase):
    def test_fit_reports_observed_progress(self) -> None:
        """A fit advances the ledger: batches + examples move."""
        examples = _examples(24)
        tok = BPETokenizer.train([e.to_chatml() for e in examples],
                                 vocab_size=400)
        trainer = NativeTrainer(
            tok, TrainConfig(hidden_size=8, context_window=8, epochs=2,
                             batch_size=4))
        ident = threading.get_ident()
        register_worker(ident, unit="train_batches", total=0.0)
        self.addCleanup(unregister_worker, ident)
        trainer.fit(examples)
        snap = snapshot_for(ident)
        self.assertIsNotNone(snap, "the fit must register observation")
        units = snap["units"]  # type: ignore[union-attr]
        self.assertIn("train_batches", units)
        self.assertGreater(units["train_batches"], 0)
        self.assertIn("train_examples", units)
        self.assertGreater(units["train_examples"], 0)


class CooperativeStopTests(unittest.TestCase):
    def test_abandoned_flag_unwinds_fit(self) -> None:
        """An abandoned worker stops training promptly, not in hours."""
        examples = _examples(50)
        tok = BPETokenizer.train([e.to_chatml() for e in examples],
                                 vocab_size=400)
        trainer = NativeTrainer(
            tok, TrainConfig(hidden_size=8, context_window=8, epochs=50,
                             batch_size=4))
        thread = threading.current_thread()
        thread._scheduler_abandoned = True  # type: ignore[attr-defined]
        self.addCleanup(delattr, thread, "_scheduler_abandoned")
        self.assertTrue(current_worker_abandoned())
        t0 = time.perf_counter()
        _, metrics = trainer.fit(examples)
        waited = time.perf_counter() - t0
        self.assertLess(metrics.steps, 5,
                        "the abandoned fit must stop after the first batch")
        self.assertLess(waited, 30.0,
                        "the unwind must be prompt, not a full fit")


class DistillTickTests(unittest.TestCase):
    def test_distill_tick_completes(self) -> None:
        """The real tick on 200 pairs trains instead of going silent.

        Pure Python took ~500 s for 100 pairs (measured 2026-12-13);
        the vectorized tick must finish far inside the 300 s window.
        """
        store = DistillationStore()
        for pair in _pairs(200):
            self.assertTrue(store.add(pair))
        ctx = SimpleNamespace(db=None)
        t0 = time.perf_counter()
        out = run_distill_once(ctx, force=True, store=store,
                               state=DistillState())
        waited = time.perf_counter() - t0
        self.assertEqual(out.get("status"), "trained",
                         f"tick did not train: {out}")
        self.assertLess(waited, 120.0,
                        f"tick took {waited:.1f}s — still at risk of the "
                        "300 s silence window")

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_train_local_adapter_reports_numpy_backend(self) -> None:
        from nomorals.training.distillation import train_local_adapter

        examples = _pairs(40)
        _model, metrics, _info = train_local_adapter(examples)
        self.assertEqual(metrics.backend, "numpy")


class AbandonedCapTests(unittest.TestCase):
    def _live_sleepers(self, count: int):
        stop = threading.Event()
        threads = []
        for _ in range(count):
            t = threading.Thread(target=stop.wait, args=(30.0,),
                                 daemon=True)
            t.start()
            threads.append(t)
        self.addCleanup(stop.set)
        for t in threads:
            self.addCleanup(t.join, 5.0)
        return threads

    def test_default_cap_is_unlimited(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("NM_SCHEDULER_MAX_ABANDONED_WORKERS", None)
            sched = _sched()
        self.assertEqual(sched._max_total_abandoned, 0)

    def test_env_sets_cap(self) -> None:
        with mock.patch.dict(os.environ,
                             {"NM_SCHEDULER_MAX_ABANDONED_WORKERS": "2"}):
            sched = _sched()
        self.assertEqual(sched._max_total_abandoned, 2)

    def test_gate_allows_starts_with_live_abandoned_when_unlimited(self):
        """Default: two live abandoned workers must not latch the box."""
        sched = _sched()
        self.assertEqual(sched._max_total_abandoned, 0)
        sleepers = self._live_sleepers(2)
        sched._record_abandoned("job-a", sleepers[0], "", 300.0)
        sched._record_abandoned("job-b", sleepers[1], "", 300.0)
        self.assertEqual(sched.total_abandoned_count(), 2)
        self.assertIsNone(sched._reserve_payload_slot(),
                          "unlimited cap must not refuse new starts")
        sched._release_payload_slot()

    def test_gate_refuses_when_cap_set(self):
        """An explicit cap still gates, as before."""
        with mock.patch.dict(os.environ,
                             {"NM_SCHEDULER_MAX_ABANDONED_WORKERS": "1"}):
            sched = _sched()
        sleepers = self._live_sleepers(1)
        sched._record_abandoned("job-a", sleepers[0], "", 300.0)
        self.assertEqual(sched.total_abandoned_count(), 1)
        reason = sched._reserve_payload_slot()
        self.assertIsNotNone(reason)
        self.assertIn("abandoned worker cap reached", reason)

    def test_dead_abandoned_workers_are_pruned(self):
        sched = _sched()
        done = threading.Thread(target=lambda: None)
        done.start()
        done.join(timeout=5.0)
        self.assertFalse(done.is_alive())
        sched._record_abandoned("job-a", done, "", 300.0)
        self.assertEqual(sched.total_abandoned_count(), 0)


class GuardedRunTests(unittest.TestCase):
    def test_real_fit_completes_through_guarded_run(self) -> None:
        """A real trainer fit through the guarded run completes —
        it reports observed progress, so the 5 s window extends."""
        examples = _examples(20)
        tok = BPETokenizer.train([e.to_chatml() for e in examples],
                                 vocab_size=400)
        sched = _sched()

        def _work(payload, job_name="", **_kw):
            trainer = NativeTrainer(
                tok, TrainConfig(hidden_size=8, context_window=8,
                                 epochs=1, batch_size=4))
            trainer.fit(examples)
            return "distilled", None, None

        sched._run_tool_report = _work
        row = _tool_row("real-fit")
        ok, summary, timed_out, _d, _doc, _sil = sched._run_payload_guarded(
            row, timeout_s=5.0)
        self.assertTrue(ok, f"guarded fit must complete: {summary}")
        self.assertFalse(timed_out)


class AdamWVectorizeTests(unittest.TestCase):
    """_AdamW.step: numpy path is the same math as the pure path."""

    def _params_grads(self, rng):
        params = {
            "w2": [[rng.uniform(-0.5, 0.5) for _ in range(6)]
                   for _ in range(4)],
            "b1": [rng.uniform(-0.5, 0.5) for _ in range(5)],
        }
        grads = {
            "w2": [[rng.uniform(-0.1, 0.1) for _ in range(6)]
                   for _ in range(4)],
            "b1": [rng.uniform(-0.1, 0.1) for _ in range(5)],
        }
        return params, grads

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_step_matches_pure_python(self) -> None:
        from nomorals.training.trainer import _AdamW

        rng = random.Random(11)
        p_vec, g_vec = self._params_grads(rng)
        rng = random.Random(11)
        p_pure, g_pure = self._params_grads(rng)
        vec = _AdamW()
        pure = _AdamW()
        for _ in range(5):
            vec.step(p_vec, g_vec, 0.05, 0.01, vectorize=True)
            pure.step(p_pure, g_pure, 0.05, 0.01, vectorize=False)
        for name in p_vec:
            _np.testing.assert_allclose(
                _np.asarray(p_vec[name], dtype=float),
                _np.asarray(p_pure[name], dtype=float),
                rtol=1e-12, atol=1e-12,
                err_msg=f"adamw param {name} differs")

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_step_matches_after_pure_steps(self) -> None:
        """Moments kept as lists by pure steps convert cleanly."""
        from nomorals.training.trainer import _AdamW

        rng = random.Random(3)
        params, grads = self._params_grads(rng)
        opt = _AdamW()
        opt.step(params, grads, 0.05, 0.01, vectorize=False)
        before = [row[:] for row in params["w2"]]
        opt.step(params, grads, 0.05, 0.01, vectorize=True)
        self.assertNotEqual(params["w2"], before, "vectorized step must move weights")
        for row in params["w2"]:
            self.assertTrue(all(v == v for v in row), "no NaN in weights")

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_adamw_fit_matches_pure_python(self) -> None:
        """An AdamW fit lands on the same loss either path."""
        examples = _examples(30)
        tok = BPETokenizer.train([e.to_chatml() for e in examples],
                                 vocab_size=400)
        cfg = dict(hidden_size=8, context_window=8, epochs=2,
                   batch_size=6, learning_rate=0.05, optimizer="adamw")
        _, m_vec = NativeTrainer(
            tok, TrainConfig(vectorize=True, **cfg)).fit(examples)
        _, m_pure = NativeTrainer(
            tok, TrainConfig(vectorize=False, **cfg)).fit(examples)
        self.assertEqual(m_vec.backend, "numpy")
        self.assertLess(abs(m_vec.final_loss - m_pure.final_loss), 1e-6,
                        f"adamw loss diverged: {m_vec.final_loss} vs "
                        f"{m_pure.final_loss}")


class EvaluateVectorizeTests(unittest.TestCase):
    """evaluate(): numpy path is the same NLL as the pure path."""

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_evaluate_matches_pure_python(self) -> None:
        rng = random.Random(7)
        hidden, vocab, context = 8, 40, 4
        cfg = TrainConfig(hidden_size=hidden, context_window=context,
                          epochs=1, batch_size=4)
        tok = BPETokenizer.train(
            [e.to_chatml() for e in _examples(8)], vocab_size=400)
        trainer = NativeTrainer(tok, cfg)
        emb, hw, hb, ow, ob = _small_weights(rng, hidden, vocab)
        samples = [[rng.randrange(vocab) for _ in range(14)]
                   for _ in range(6)]
        pure = trainer._pure_evaluate(samples, emb, hw, hb, ow, ob)
        vec = trainer._numpy_evaluate(samples, emb, hw, hb, ow, ob)
        self.assertAlmostEqual(pure, vec, places=9,
                               msg=f"evaluate differs: {pure} vs {vec}")

    @unittest.skipUnless(_HAVE_NUMPY, "numpy required for the vectorized path")
    def test_evaluate_is_fast_on_long_held_out(self) -> None:
        """The held-out set that used to grind per position now runs
        in well under a second — the per-epoch eval no longer risks
        the tick window on a big store."""
        rng = random.Random(9)
        hidden, vocab, context = 16, 120, 8
        cfg = TrainConfig(hidden_size=hidden, context_window=context,
                          epochs=1, batch_size=4)
        tok = BPETokenizer.train(
            [e.to_chatml() for e in _examples(8)], vocab_size=400)
        trainer = NativeTrainer(tok, cfg)
        emb, hw, hb, ow, ob = _small_weights(rng, hidden, vocab)
        samples = [[rng.randrange(vocab) for _ in range(60)]
                   for _ in range(200)]
        started = time.perf_counter()
        loss = trainer.evaluate(samples, emb, hw, hb, ow, ob)
        elapsed = time.perf_counter() - started
        self.assertGreater(loss, 0.0, "NLL must be positive")
        self.assertLess(elapsed, 5.0,
                        f"vectorized evaluate took {elapsed:.2f}s")


class DistillationStoreBoundTests(unittest.TestCase):
    """DistillationStore: configurable cap, unlimited by default."""

    def test_default_is_unlimited(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DISTILL_STORE_MAX_PAIRS", None)
            store = DistillationStore()
        self.assertEqual(store.max_pairs, 0)
        for pair in _pairs(5):
            self.assertTrue(store.add(pair))
        self.assertEqual(len(store), 5)

    def test_env_cap_evicts_oldest(self) -> None:
        with mock.patch.dict(os.environ,
                             {"NM_DISTILL_STORE_MAX_PAIRS": "3"}):
            store = DistillationStore()
        self.assertEqual(store.max_pairs, 3)
        for pair in _pairs(5):
            self.assertTrue(store.add(pair))
        self.assertEqual(len(store), 3)
        kept = [p.prompt for p in store.pairs()]
        self.assertEqual(kept, [p.prompt for p in _pairs(5)[2:]],
                         "newest three pairs must survive")

    def test_cap_bounds_the_file_too(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pairs.jsonl"
            store = DistillationStore(path, max_pairs=2)
            for pair in _pairs(4):
                store.add(pair)
            self.assertEqual(len(store), 2)
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2, "on-disk file must be capped too")
            reloaded = DistillationStore(path, max_pairs=2)
            self.assertEqual(len(reloaded), 2)

    def test_over_cap_file_prunes_on_load(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pairs.jsonl"
            store = DistillationStore(path)  # unlimited: writes all 5
            for pair in _pairs(5):
                store.add(pair)
            self.assertEqual(len(store), 5)
            capped = DistillationStore(path, max_pairs=2)
            self.assertEqual(capped.max_pairs, 2)
            self.assertEqual(len(capped), 2)
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)

    def test_explicit_kwarg_beats_env(self) -> None:
        with mock.patch.dict(os.environ,
                             {"NM_DISTILL_STORE_MAX_PAIRS": "1"}):
            store = DistillationStore(max_pairs=4)
        self.assertEqual(store.max_pairs, 4)
        for pair in _pairs(4):
            store.add(pair)
        self.assertEqual(len(store), 4)


if __name__ == "__main__":
    unittest.main()
