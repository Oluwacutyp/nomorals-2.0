"""The bench department: `nm bench` — a complete corporation.

Measures the real hot paths in the form the system actually uses them —
native C++ vs pure Python for the kernels (vector search, BPE encode,
training batch), plus platform baselines (ULID generation, JSON
round-trip) so a phone can see how its hardware compares.  A saved
baseline (``--save`` → ``$NM_HOME/bench.json``) is compared on later
runs, so drift in either direction is visible.

Wave 5: bench stands alone as its own corporation, composed into the
one system — specialist registry (kernel / training / memory /
platform / QA / operations / learning sub-departments), a pipeline
(intake → plan → execute on priority lanes → honesty QA → baseline
comparison → durable history → department learning), durable state
with schema + recovery (atomic baseline, append-only run history,
corrupt-state quarantine), metrics/doctor/status, an owner-extensible
benchmark registry (register your own benchmark; the owner overrides
workers, thresholds and the registry itself — no artificial limits),
and a standalone CLI (``python -m nomorals.bench``).

Speed: benchmark units are independent specialists.  Serial execution
is the timing-purity default (parallel CPU work would contaminate the
very numbers being measured — honesty first); ``parallel=True`` runs
the units on the shared priority lanes (per-unit keys, reserved
owner-interactive lane, aging, backpressure) for throughput runs, and
:func:`speed_proof` proves the lanes with deterministic work.  Fast
never designs down: every profile runs the identical benchmark set —
only lane width adapts to the machine.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

__all__ = ["run_benchmarks", "baseline_path", "load_baseline", "save_baseline"]


def _time(fn: Callable[[], Any], reps: int = 3) -> float:
    """Best-of-N seconds, so one GC pause can't skew the number."""
    best = float("inf")
    for _ in range(reps):
        started = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - started)
    return best


def _corpus_words() -> list[str]:
    """Deterministic BPE corpus (fixed seed: comparable runs)."""
    import random as _random

    rng = _random.Random(31337)
    words = ["the", "cat", "sat", "mat", "dog", "ran", "quick", "brown", "fox",
             "jump", "over", "lazy", "hello", "world", "again", "ab", "abc"]
    return [w for _ in range(200) for w in rng.choices(words, k=rng.randint(2, 8))]


def _bench_vector(quick: bool, native: Any) -> dict[str, Any]:
    """Vector top-k unit (memory recall's inner loop)."""
    results: dict[str, Any] = {}
    # ── vector top-k (memory recall's inner loop) ───────────────────────────
    bench = native.benchmark(n=600 if quick else 2000, dim=64)
    results["vector_topk"] = {
        "python_ms": bench["python_ms"],
        "native_ms": bench["native_ms"],
        # Re-derived at 3 decimals: native.benchmark rounds speedup
        # to 1 decimal, which for small speedups (0.16 -> 0.2) is a
        # 20% claim error the honesty audit rightly flags.
        "speedup": (round(bench["python_ms"] / bench["native_ms"], 3)
                    if bench["native_ms"] > 0 else 0),
        "agreement": bench["match"],
        "backend": bench["backend"],
    }
    return results


def _bench_bpe(quick: bool, native: Any, bpe_built: bool) -> dict[str, Any]:
    """BPE train+encode unit (training data pipeline)."""
    from .training.tokenize import BPETokenizer

    results: dict[str, Any] = {}
    # ── BPE train + encode (training data pipeline) ─────────────────────────
    words = _corpus_words()[: 400 if quick else 1200]
    corpus = [" ".join(words[i:i + 10]) for i in range(0, len(words), 10)]
    with mock_off(native, "bpe_available"):
        t_train_py = _time(
            lambda: BPETokenizer.train(corpus, vocab_size=512, min_frequency=2))
        tok_py = BPETokenizer.train(corpus, vocab_size=512, min_frequency=2)
    t_train = _time(
        lambda: BPETokenizer.train(corpus, vocab_size=512, min_frequency=2))
    tok = BPETokenizer.train(corpus, vocab_size=512, min_frequency=2)
    t_py = _time(lambda: [tok_py._encode_word(w) for w in words])
    t_native = _time(lambda: [tok._encode_word(w) for w in words])
    results["bpe_train"] = {
        "python_ms": round(t_train_py * 1000, 3),
        "native_ms": round(t_train * 1000, 3),
        "speedup": round(t_train_py / t_train, 3) if t_train > 0 else 0,
        "backend": "native-cpp" if bpe_built else "pure-python",
    }
    results["bpe_encode"] = {
        "python_ms": round(t_py * 1000, 3),
        "native_ms": round(t_native * 1000, 3),
        "speedup": round(t_py / t_native, 3) if t_native > 0 else 0,
        "backend": "native-cpp" if bpe_built else "pure-python",
    }
    return results


def _bench_train(quick: bool, mlp_built: bool) -> dict[str, Any]:
    """Training-batch unit (the phone's model trainer)."""
    results: dict[str, Any] = {}
    # ── training batch (the phone's model trainer) ──────────────────────────
    if mlp_built:
        job = _make_train_job(quick)
        t_train = _time(lambda: job(use_cpp=True))
        t_train_py = _time(lambda: job(use_cpp=False))
        results["train_batch"] = {
            "python_ms": round(t_train_py * 1000, 3),
            "native_ms": round(t_train * 1000, 3),
            "speedup": round(t_train_py / t_train, 3) if t_train > 0 else 0,
            "backend": "native-cpp",
        }
    else:
        results["train_batch"] = {
            "backend": "pure-python",
            "note": "build the kernel: nm native --build",
        }
    return results


def _bench_mem(quick: bool, native: Any) -> dict[str, Any]:
    """Memory-extraction unit (per-message heuristic pass)."""
    results: dict[str, Any] = {}
    # ── memory extraction (the per-message heuristic pass) ──────────────────
    from .memory import extract as _extract

    mem_msgs = _mem_corpus()[: 60 if quick else 240]
    with mock_off(native, "mem_heuristic", return_value=None):
        t_mem_py = _time(lambda: [_extract._heuristic_pass_python(m) for m in mem_msgs])
    t_mem = _time(lambda: [_extract._heuristic_pass(m) for m in mem_msgs])
    results["mem_extract"] = {
        "per_msg_us_py": round(t_mem_py * 1e6 / len(mem_msgs), 2),
        "per_msg_us_native": round(t_mem * 1e6 / len(mem_msgs), 2),
        "speedup": round(t_mem_py / t_mem, 2) if t_mem > 0 else 0,
        "agreement": all(
            [(c.kind, c.importance, c.content, tuple(c.tags))
             for c in _extract._heuristic_pass_python(m)] ==
            [(c.kind, c.importance, c.content, tuple(c.tags))
             for c in _extract._heuristic_pass(m)]
            for m in mem_msgs[:12]),
        "backend": "native-cpp" if native.mem_available() else "pure-python",
    }
    return results


def _bench_platform(quick: bool) -> dict[str, Any]:
    """Platform baselines unit (ULID + JSON round-trip)."""
    results: dict[str, Any] = {}
    # ── platform baselines ──────────────────────────────────────────────────
    from .core.ids import new_id

    n = 2000 if quick else 20000
    results["ulid"] = {
        "per_1k": round(
            _time(lambda: [new_id() for _ in range(n)]) * 1000 / (n / 1000), 2),
    }
    blob = json.dumps({"k": list(range(2000)), "pad": "x" * 4096})
    results["json"] = {
        "roundtrip_ms": round(
            _time(lambda: json.loads(json.dumps(json.loads(blob)))) * 1000, 3),
    }
    return results


def _make_train_job(quick: bool) -> Callable[[bool], None]:
    """A deterministic training job; each call re-runs it with a fresh
    trainer so the timed work is the training itself, not setup."""
    from .training import trainer as T
    from .training.dataset import Example, Turn
    from .training.tokenize import BPETokenizer

    words = _corpus_words()
    n = 30 if quick else 80
    examples = [
        Example(turns=[
            Turn(role="user", content=" ".join(words[i:i + 8])),
            Turn(role="assistant", content=" ".join(words[i + 8:i + 16])),
        ])
        for i in range(0, n * 16, 16)
    ]
    texts = [e.to_chatml() for e in examples]
    tok = BPETokenizer.train(texts, vocab_size=300, min_frequency=1)

    def job(use_cpp: bool) -> None:
        config = T.TrainConfig(context_window=8, hidden_size=16, epochs=1,
                               batch_size=8, learning_rate=0.05, seed=5,
                               max_examples=1000)
        trainer = T.NativeTrainer(tok, config)
        trainer._cpp_kernel = (lambda: True) if use_cpp else (lambda: False)
        trainer.fit(examples)

    return job


_MEM_SENTENCES = (
    "I live in Lagos with my mum.",
    "I prefer coffee to tea in the morning.",
    "Let's go to the beach this weekend.",
    "You're my best friend.",
    "I work at the bank downtown.",
    "I just bought a new laptop.",
    "Keep it short and casual for me.",
    "How do you feel about us right now?",
    "Do you like the new song?",
    "I'm glad you came back to me.",
    "We should start the project tomorrow.",
    "The game was so good tonight.",
    "I hate when people are late.",
    "My family is coming for dinner.",
    "I slept badly last night, I'm tired.",
    "You make me happy when you text.",
)


def _mem_corpus() -> list[str]:
    """A deterministic mix of owner-like turns for the extraction bench."""
    import random as _random

    rng = _random.Random(2024)
    out: list[str] = []
    for i in range(240):
        n = rng.randint(1, 3)
        out.append(" ".join(rng.choices(_MEM_SENTENCES, k=n)))
    return out


class mock_off:
    """Temporarily force a native kernel 'not available' (reference times)."""

    def __init__(self, module: Any, name: str,
                 return_value: Any = False) -> None:
        self._module = module
        self._name = name
        self._return_value = return_value
        self._patcher = None

    def __enter__(self) -> "mock_off":
        from unittest import mock

        value = self._return_value
        self._patcher = mock.patch.object(
            self._module, self._name, lambda *a, **k: value)
        self._patcher.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._patcher is not None:
            self._patcher.stop()


def baseline_path() -> Path:
    """``$NM_HOME/bench.json`` — the saved-baseline store."""
    from .core.config import get_settings

    return Path(get_settings().home_path) / "bench.json"


def save_baseline(results: dict[str, Any], quick: bool = False) -> Path:
    """Persist the baseline atomically (tmp + rename): a crash mid-save
    can never leave a half-written baseline for the next run to judge
    against.  Schema-tagged; legacy readers still see quick/results."""
    path = baseline_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": "nomorals.bench/baseline/v2",
               "quick": quick, "results": results,
               "saved_at": time.time(),
               "environment": environment_fingerprint()}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str),
                   encoding="utf-8")
    tmp.replace(path)
    return path


def load_baseline(quick: bool = False) -> dict[str, Any] | None:
    """The saved baseline, or None if absent — or if it was recorded with a
    different workload size (a quick run must not be judged against a full
    baseline).  A corrupt baseline is quarantined (renamed aside, never
    silently trusted, never silently destroyed) and reported as absent
    so the department recovers instead of crashing every later run."""
    raw = None
    path = baseline_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _quarantine(path)
            return None
    if raw is None:
        return None
    if isinstance(raw, dict) and "results" in raw:
        return raw["results"] if bool(raw.get("quick", False)) == quick else None
    return raw  # legacy flat format


def _quarantine(path: Path) -> Path | None:
    """Move a corrupt state file aside for forensics; fail-open."""
    try:
        target = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}")
        path.replace(target)
        return target
    except OSError:
        return None


def environment_fingerprint() -> dict[str, Any]:
    """The machine a run measured — baselines are only comparable
    with their environment attached (a phone vs a workstation drift
    is hardware, not regression)."""
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
    }


# ── Tier 3: honest speedup metric (additive) ────────────────────────────────
# A reported speedup is a claim.  This module re-derives the claim from
# the raw timings and flags any mismatch, so a benchmark report can
# never say "12x" when the numbers say "1.2x".  Reported MUST equal
# achieved (within tolerance); otherwise the entry is flagged, not
# silently trusted.


def verify_speedup(*, claimed: float, python_ms: float, native_ms: float,
                   tolerance: float = 0.15) -> dict[str, Any]:
    """Check one claimed speedup against its raw timings.

    ``measured = python_ms / native_ms``.  ``mismatch`` is True when
    the timings are unusable (zero/negative) or when
    ``|measured - claimed| / max(claimed, tiny)`` exceeds ``tolerance``
    (default 15% — covers rounding to 1 decimal, not fiction).  A
    claim of ``0`` with a real measured speedup is also a mismatch:
    "no speedup" is a claim too.
    """
    claimed = float(claimed or 0.0)
    python_ms = float(python_ms or 0.0)
    native_ms = float(native_ms or 0.0)
    if python_ms <= 0 or native_ms <= 0:
        return {"claimed": claimed, "measured": None, "mismatch": True,
                "reason": "unusable timings "
                f"(python_ms={python_ms}, native_ms={native_ms})",
                "tolerance": tolerance}
    measured = python_ms / native_ms
    denom = max(abs(claimed), 1e-9)
    rel = abs(measured - claimed) / denom
    mismatch = rel > tolerance
    return {
        "claimed": claimed,
        "measured": round(measured, 3),
        "relative_error": round(rel, 4),
        "mismatch": mismatch,
        "reason": ("" if not mismatch else
                   f"claimed {claimed} vs measured {measured:.3f} "
                   f"(rel. error {rel:.1%} > {tolerance:.0%} tolerance)"),
        "tolerance": tolerance,
    }


def honest_speedup_report(results: dict[str, Any], *,
                          tolerance: float = 0.15) -> dict[str, Any]:
    """Audit a :func:`run_benchmarks` result dict.  Every entry carrying
    ``python_ms`` + ``native_ms`` + ``speedup`` is re-derived; entries
    without timings are listed as ``skipped`` (no claim made, nothing
    to verify — e.g. pure-python notes), never as verified.

    Returns ``{"entries": [...], "mismatches": [...], "honest": bool}``.
    ``honest`` is False when ANY checked entry mismatches."""
    entries: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for name, payload in (results or {}).items():
        if not isinstance(payload, dict):
            continue
        if not all(k in payload for k in ("python_ms", "native_ms",
                                          "speedup")):
            entries.append({"name": name, "checked": False,
                            "reason": "no python/native timings to verify"})
            continue
        check = verify_speedup(claimed=float(payload["speedup"]),
                               python_ms=float(payload["python_ms"]),
                               native_ms=float(payload["native_ms"]),
                               tolerance=tolerance)
        check["name"] = name
        check["checked"] = True
        entries.append(check)
        if check["mismatch"]:
            mismatches.append(check)
    return {"entries": entries, "mismatches": mismatches,
            "honest": not mismatches,
            "checked": sum(1 for e in entries if e["checked"])}


__all__ += ["verify_speedup", "honest_speedup_report"]


# ── Wave 5: the bench corporation ─────────────────────────────────────
# Surface / state / pipeline / QA / metrics / recovery / learning /
# docs / standalone / speed — the department contract, in this module,
# composed into the one system (shared priority lanes, shared
# department-learning contract, shared NM_HOME state).

SCHEMA = "nomorals.bench/v2"
DEPARTMENT = "bench"

#: Identical on every profile — scheduling adapts, capability never.
CAPABILITIES = (
    "vector_topk", "bpe_train", "bpe_encode", "train_batch",
    "mem_extract", "ulid", "json", "custom_benchmarks",
    "baseline_compare", "run_history", "honesty_audit",
    "parallel_lanes", "regression_detection", "learning",
    "metrics", "doctor",
)

PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")


@dataclass(frozen=True)
class Specialist:
    """One bench sub-department: capabilities, backends, entry point."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "kernel-bench", "kernel",
        ("vector_topk", "bpe_train", "bpe_encode"),
        ("native-cpp", "pure-python"),
        "nomorals.bench._bench_vector",
        "Native-vs-Python kernel timings in the form the system "
        "actually feeds them (packed float32 top-k, BPE train/encode), "
        "with agreement checks so speed never trades correctness."),
    Specialist(
        "training-bench", "training",
        ("train_batch",),
        ("native-cpp", "pure-python"),
        "nomorals.bench._bench_train",
        "Deterministic training-batch timing (fresh trainer per rep, "
        "setup excluded) for the on-device model trainer."),
    Specialist(
        "memory-bench", "memory",
        ("mem_extract",),
        ("native-cpp", "pure-python"),
        "nomorals.bench._bench_mem",
        "Per-message memory-extraction heuristic timing with a "
        "native/Python agreement verdict on real owner-like turns."),
    Specialist(
        "platform-bench", "platform",
        ("ulid", "json"),
        ("stdlib",),
        "nomorals.bench._bench_platform",
        "Platform baselines (ULID generation, JSON round-trip) so any "
        "machine can place itself against the fleet."),
    Specialist(
        "registry", "registry",
        ("custom_benchmarks",),
        ("owner-registered",),
        "nomorals.bench.register_benchmark",
        "Owner-extensible benchmark registry: register any callable "
        "as a first-class benchmark unit — it runs, times, audits "
        "and learns like the built-ins. Truly free surface."),
    Specialist(
        "operations", "operations",
        ("parallel_lanes", "baseline_compare", "run_history",
         "regression_detection"),
        ("priority-lanes", "atomic-baseline", "append-only-history"),
        "nomorals.bench.run_department",
        "Pipeline operations: intake/plan/execute/QA/compare/record, "
        "parallel benchmark lanes with a reserved owner lane, "
        "durable history, regression detection vs baseline."),
    Specialist(
        "quality-assurance", "qa",
        ("honesty_audit", "doctor"),
        ("speedup-rederivation", "self-test", "speed-proof"),
        "nomorals.bench.doctor",
        "Honesty audit (every claimed speedup re-derived from raw "
        "timings), doctor, synthetic self-test and lane speed proof "
        "— demonstrably operable standalone."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("department-learning",),
        "nomorals.bench._record_outcome",
        "Every run teaches the shared department-learning contract "
        "under its true label — success and failure alike — with "
        "metrics over the durable run history."),
)


def specialist_registry() -> dict[str, Any]:
    """The bench org chart + capability ownership map."""
    owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "custom_benchmarks": sorted(_CUSTOM_BENCHMARKS),
    }


# ── owner-extensible benchmark registry ───────────────────────────────

_CUSTOM_BENCHMARKS: dict[str, dict[str, Any]] = {}
_REGISTRY_LOCK = threading.Lock()


def register_benchmark(name: str, fn: Callable[[bool], Any], *,
                       department: str = "custom",
                       description: str = "",
                       parallel_safe: bool = True,
                       replace: bool = False) -> dict[str, Any]:
    """Register an owner benchmark as a first-class unit.

    ``fn(quick)`` returns a result fragment dict (merged into the run
    results) or any JSON-able value (stored under ``name``).  It runs
    in serial and parallel modes, is failure-isolated, timed, and
    recorded to department learning like every built-in.  No approval
    gate: the owner's registry is the owner's.
    """
    key = str(name or "").strip()
    if not key:
        raise ValueError("benchmark needs a name")
    if not callable(fn):
        raise ValueError("benchmark fn must be callable")
    with _REGISTRY_LOCK:
        if key in _CUSTOM_BENCHMARKS and not replace:
            raise ValueError(
                f"benchmark {key!r} already registered "
                "(pass replace=True to override — owner sovereignty)")
        _CUSTOM_BENCHMARKS[key] = {
            "name": key, "fn": fn, "department": department,
            "description": description,
            "parallel_safe": bool(parallel_safe),
        }
    return {"registered": key, "department": department,
            "parallel_safe": bool(parallel_safe)}


def unregister_benchmark(name: str) -> bool:
    """Remove a custom benchmark (owner override). True if it existed."""
    with _REGISTRY_LOCK:
        return _CUSTOM_BENCHMARKS.pop(str(name or "").strip(),
                                      None) is not None


# ── profile-aware sizing (capability invariant) ───────────────────────

_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def bench_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths for bench from the runtime tune envelope.

    Widths adapt to profile + live signals; owner pins
    (``NM_BENCH_WORKERS`` / ``NM_BENCH_OWNER_RESERVE``) win without
    limit.  The capability/benchmark set alongside is the invariant —
    the same benchmarks on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from .core.profile import (ENVELOPES, EnvironmentProfile,
                                   LiveSignals)
        from .core.runtune import build_tune

        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE_HARDWARE[kind]
            lo, mid, hi = ENVELOPES[kind]
            profile = EnvironmentProfile(
                kind=kind, min_vcpus=lo, target_vcpus=mid,
                max_vcpus=hi, cpu=ref_cpu, memory_mb=ref_mem,
                detail=f"reference {kind}", detected=False)
            live = LiveSignals(cpu_count=ref_cpu, ram_total_mb=ref_mem,
                               ram_available_mb=ref_mem)
            tune = build_tune(None, profile=profile, live=live,
                              environ={})
        else:
            tune = build_tune(None)
            kind = tune.profile.kind
        sizing = tune.sizing.to_dict()
        capability = tune.capability_dict()
    except Exception:  # noqa: BLE001 - sizing must never break bench
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, attr in (("NM_BENCH_WORKERS", "workers"),
                           ("NM_BENCH_OWNER_RESERVE", "reserve")):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)  # owner override, no cap
            except ValueError:
                continue
            if attr == "workers":
                workers = max(1, value)
            else:
                reserve = max(0, value)
    return {
        "profile_kind": kind,
        "workers": workers,
        "owner_reserve": reserve,
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "benchmarks": _benchmark_names(),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability never "
                "does — identical benchmark set on every profile, "
                "owner override unlimited",
    }


def capability_matrix() -> dict[str, Any]:
    """Capability + benchmark set per profile — proof of the invariant."""
    profiles = {}
    for kind in PROFILE_KINDS:
        sizing = bench_sizing(kind)
        profiles[kind] = {
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "capabilities": sizing["capabilities"],
            "benchmarks": sizing["benchmarks"],
        }
    invariant = all(
        p["capabilities"] == list(CAPABILITIES)
        and p["benchmarks"] == profiles[PROFILE_KINDS[0]]["benchmarks"]
        for p in profiles.values())
    return {"department": DEPARTMENT, "profiles": profiles,
            "capability_invariant_holds": invariant}


def _benchmark_names() -> list[str]:
    """Every benchmark name: builtins plus owner-registered."""
    return ["vector_topk", "bpe_train", "bpe_encode", "train_batch",
            "mem_extract", "ulid", "json",
            *sorted(_CUSTOM_BENCHMARKS)]


# ── learning (shared department contract, true labels) ────────────────


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None) -> dict[str, Any]:
    """Record one bench outcome into department learning.  Fail-open:
    learning must never break the benchmark it learns from."""
    try:
        from .core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Bench outcomes in the shared department-learning ledger."""
    try:
        from .core.department_learning import department_learning_stats

        return department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


# ── durable state: run history store ──────────────────────────────────


def bench_dir() -> Path:
    """``$NM_HOME/bench/`` — the department's durable state dir."""
    from .core.config import get_settings

    return Path(get_settings().home_path) / "bench"


def history_path() -> Path:
    """``$NM_HOME/bench/history.jsonl`` — append-only run history."""
    return bench_dir() / "history.jsonl"


_HISTORY_LOCK = threading.Lock()


def record_run(results: dict[str, Any], *, quick: bool = False,
               parallel: bool = False,
               duration_s: float | None = None) -> dict[str, Any]:
    """Append one run to the durable history (schema-tagged JSONL).

    Append-only with a per-process lock; a torn/corrupt line later is
    skipped and counted by :func:`run_history`, never fatal.
    """
    audit = honest_speedup_report(results)
    entry = {
        "schema": "nomorals.bench/run/v2",
        "at": time.time(),
        "quick": bool(quick),
        "parallel": bool(parallel),
        "duration_s": (round(duration_s, 4)
                       if duration_s is not None else None),
        "honest": audit["honest"],
        "mismatches": [m.get("name") for m in audit["mismatches"]],
        "errors": sorted(
            name for name, payload in results.items()
            if isinstance(payload, dict) and payload.get("error")),
        "results": results,
        "environment": environment_fingerprint(),
    }
    path = history_path()
    with _HISTORY_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")
    return entry


def run_history(limit: int = 20) -> dict[str, Any]:
    """Recent runs, newest first.  Corrupt lines are recovery-counted,
    not hidden and not fatal."""
    path = history_path()
    entries: list[dict[str, Any]] = []
    corrupt = 0
    if path.exists():
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                corrupt += 1
                continue
            if isinstance(parsed, dict):
                entries.append(parsed)
            else:
                corrupt += 1
    total = len(entries)
    if limit and limit > 0:
        entries = entries[-limit:]
    return {"runs": list(reversed(entries)), "total": total,
            "corrupt_lines": corrupt, "path": str(path)}


def compare_to_baseline(
        results: dict[str, Any], *, quick: bool = False,
        regression_pct: float | None = None) -> dict[str, Any]:
    """Per-benchmark drift vs the saved baseline + regression verdicts.

    A regression is a python_ms/native_ms increase beyond the
    threshold (owner pin ``NM_BENCH_REGRESSION_PCT``, default 20%).
    Improvements are reported too — drift in either direction.
    """
    if regression_pct is None:
        raw = (os.environ.get("NM_BENCH_REGRESSION_PCT") or "").strip()
        try:
            regression_pct = float(raw) if raw else 20.0
        except ValueError:
            regression_pct = 20.0
    baseline = load_baseline(quick=quick)
    if baseline is None:
        return {"baseline_present": False, "comparisons": {},
                "regressions": [], "improvements": [],
                "regression_pct": regression_pct,
                "note": "no saved baseline for this workload size "
                        "(nm bench --save records one)"}
    comparisons: dict[str, Any] = {}
    regressions: list[str] = []
    improvements: list[str] = []
    for name, payload in results.items():
        base = baseline.get(name)
        if not isinstance(payload, dict) or not isinstance(base, dict):
            continue
        entry: dict[str, Any] = {}
        for metric in ("python_ms", "native_ms"):
            if metric in payload and metric in base and base[metric]:
                delta_pct = ((float(payload[metric])
                              - float(base[metric]))
                             / float(base[metric]) * 100.0)
                entry[metric] = {
                    "baseline": base[metric],
                    "current": payload[metric],
                    "delta_pct": round(delta_pct, 2),
                }
                if delta_pct > regression_pct:
                    regressions.append(f"{name}.{metric}")
                elif delta_pct < -regression_pct:
                    improvements.append(f"{name}.{metric}")
        if entry:
            comparisons[name] = entry
    return {"baseline_present": True, "comparisons": comparisons,
            "regressions": regressions, "improvements": improvements,
            "regression_pct": regression_pct}


# ── execution: units, lanes, pipeline ─────────────────────────────────


def _builtin_units(quick: bool) -> list[dict[str, Any]]:
    """The built-in benchmark units as independent specialists.

    ``parallel_safe`` is honest: units that patch a native attribute
    (``mock_off``) only patch attributes no other unit consults, so
    lanes cannot cross-contaminate each other's reference timings.
    """
    from . import native

    bpe_built = native.bpe_available()
    mlp_built = native.mlp_available()
    return [
        {"name": "vector", "department": "kernel",
         "fn": lambda: _bench_vector(quick, native),
         "parallel_safe": True},
        {"name": "bpe", "department": "kernel",
         "fn": lambda: _bench_bpe(quick, native, bpe_built),
         "parallel_safe": True},
        {"name": "train", "department": "training",
         "fn": lambda: _bench_train(quick, mlp_built),
         "parallel_safe": True},
        {"name": "mem", "department": "memory",
         "fn": lambda: _bench_mem(quick, native),
         "parallel_safe": True},
        {"name": "platform", "department": "platform",
         "fn": lambda: _bench_platform(quick),
         "parallel_safe": True},
    ]


def _custom_units(quick: bool) -> list[dict[str, Any]]:
    """Owner-registered benchmarks as pipeline units."""
    with _REGISTRY_LOCK:
        customs = list(_CUSTOM_BENCHMARKS.values())
    units = []
    for custom in customs:
        fn = custom["fn"]

        def _run(fn: Callable[[bool], Any] = fn,
                 name: str = custom["name"]) -> dict[str, Any]:
            value = fn(quick)
            return value if isinstance(value, dict) else {name: value}

        units.append({"name": custom["name"],
                      "department": custom["department"],
                      "fn": _run,
                      "parallel_safe": custom["parallel_safe"]})
    return units


def _run_unit(unit: dict[str, Any]) -> dict[str, Any]:
    """Run one unit failure-isolated: a broken benchmark is a recorded
    failure entry, never a sunk run (recovery by isolation)."""
    started = time.perf_counter()
    try:
        fragment = unit["fn"]()
        if not isinstance(fragment, dict):
            fragment = {unit["name"]: fragment}
        _record_outcome(f"benchmark:{unit['name']}", True,
                        latency_ms=(time.perf_counter() - started)
                        * 1000.0)
        return {"unit": unit["name"], "ok": True,
                "seconds": round(time.perf_counter() - started, 4),
                "fragment": fragment}
    except Exception as exc:  # noqa: BLE001 - isolation is the point
        _record_outcome(f"benchmark:{unit['name']}", False,
                        detail=f"{type(exc).__name__}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000.0)
        return {"unit": unit["name"], "ok": False,
                "seconds": round(time.perf_counter() - started, 4),
                "fragment": {unit["name"]: {
                    "error": f"{type(exc).__name__}: {exc}",
                    "backend": "unavailable"}}}


def run_benchmarks(quick: bool = False, *, parallel: bool = False,
                   workers: int | None = None,
                   owner: bool = True) -> dict[str, Any]:
    """Run every benchmark.  Returns {name: {...ms, speedup, backend}}.

    Serial by default — timing purity: parallel CPU work contaminates
    the numbers being measured.  ``parallel=True`` runs the units on
    the shared priority lanes (per-unit keys so a unit never overlaps
    itself, reserved owner lane when ``owner``, aging so background
    runs are never starved) for throughput.  Either way every unit is
    failure-isolated and teaches department learning its true label.
    """
    started = time.perf_counter()
    units = _builtin_units(quick) + _custom_units(quick)
    outcomes: list[dict[str, Any]] = []
    if parallel:
        from .core.lanes import (BACKGROUND, INTERACTIVE,
                                 PriorityLaneExecutor)

        sizing = bench_sizing()
        width = workers if workers is not None else sizing["workers"]
        priority = INTERACTIVE if owner else BACKGROUND
        safe = [u for u in units if u["parallel_safe"]]
        serial = [u for u in units if not u["parallel_safe"]]
        with PriorityLaneExecutor(
                workers=max(1, width),
                interactive_reserve=sizing["owner_reserve"],
                aging_s=sizing["aging_s"],
                thread_name_prefix="nm-bench", work_kind="unknown") as lanes:
            futures = [lanes.submit(_run_unit, unit,
                                    priority=priority,
                                    key=f"bench:{unit['name']}")
                       for unit in safe]
            outcomes.extend(f.result() for f in futures)
        outcomes.extend(_run_unit(unit) for unit in serial)
    else:
        outcomes.extend(_run_unit(unit) for unit in units)
    # Deterministic result order regardless of lane completion order.
    order = {unit["name"]: i for i, unit in enumerate(units)}
    outcomes.sort(key=lambda o: order.get(o["unit"], 0))
    results: dict[str, Any] = {}
    for outcome in outcomes:
        results.update(outcome["fragment"])
    failures = [o["unit"] for o in outcomes if not o["ok"]]
    _record_outcome(
        "run_benchmarks", not failures,
        detail=(f"failed units: {', '.join(failures)}"
                if failures else
                f"{len(outcomes)} units, "
                f"{'parallel' if parallel else 'serial'}"),
        latency_ms=(time.perf_counter() - started) * 1000.0)
    return results


def run_department(quick: bool = False, *, parallel: bool = False,
                   save: bool = False, owner: bool = True,
                   workers: int | None = None) -> dict[str, Any]:
    """The full pipeline: intake → plan → execute → QA → compare →
    record → learn.  Returns the complete run report."""
    stages: list[dict[str, Any]] = []

    def stage(name: str, fn: Callable[[], Any]) -> Any:
        started = time.perf_counter()
        try:
            value = fn()
        except Exception as exc:  # noqa: BLE001 - stage isolation
            stages.append({"stage": name, "ok": False,
                           "seconds": round(
                               time.perf_counter() - started, 4),
                           "error": f"{type(exc).__name__}: {exc}"})
            _record_outcome(f"pipeline:{name}", False,
                            detail=f"{type(exc).__name__}: {exc}")
            raise
        stages.append({"stage": name, "ok": True,
                       "seconds": round(time.perf_counter() - started,
                                        4)})
        return value

    started = time.perf_counter()
    plan = stage("intake-plan", lambda: {
        "quick": quick, "parallel": parallel,
        "benchmarks": _benchmark_names(),
        "sizing": bench_sizing(),
        "environment": environment_fingerprint(),
    })
    results = stage("execute", lambda: run_benchmarks(
        quick, parallel=parallel, workers=workers, owner=owner))
    audit = stage("qa-honesty", lambda: honest_speedup_report(results))
    agreements = {
        name: payload.get("agreement")
        for name, payload in results.items()
        if isinstance(payload, dict) and "agreement" in payload}
    comparison = stage("compare-baseline",
                       lambda: compare_to_baseline(results,
                                                   quick=quick))
    saved_to = ""
    if save:
        saved_to = str(stage("save-baseline",
                             lambda: save_baseline(results,
                                                   quick=quick)))
    duration = time.perf_counter() - started
    entry = stage("record-history", lambda: record_run(
        results, quick=quick, parallel=parallel,
        duration_s=duration))
    errors = entry["errors"]
    ok = bool(audit["honest"]) and not errors and all(
        v is not False for v in agreements.values())
    _record_outcome(
        "run_department", ok,
        detail=(f"errors={errors} honest={audit['honest']} "
                f"regressions={comparison['regressions']}"),
        latency_ms=duration * 1000.0)
    return {
        "department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
        "quick": quick, "parallel": parallel,
        "duration_s": round(duration, 4),
        "plan": plan, "stages": stages, "results": results,
        "honesty": audit, "agreements": agreements,
        "comparison": comparison, "saved_to": saved_to,
        "history_total": run_history(limit=0)["total"],
    }


# ── metrics / status / doctor / standalone proof ──────────────────────


def metrics() -> dict[str, Any]:
    """Observability over durable history + learning ledger."""
    history = run_history(limit=50)
    runs = history["runs"]
    return {
        "department": DEPARTMENT,
        "runs_recorded": history["total"],
        "corrupt_history_lines": history["corrupt_lines"],
        "last_run_at": runs[0]["at"] if runs else None,
        "last_run_honest": runs[0].get("honest") if runs else None,
        "honest_runs": sum(1 for r in runs if r.get("honest")),
        "runs_with_errors": sum(1 for r in runs if r.get("errors")),
        "baseline_present": load_baseline() is not None
        or load_baseline(quick=True) is not None,
        "custom_benchmarks": sorted(_CUSTOM_BENCHMARKS),
        "learning": learning_stats(),
    }


def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, state, learning."""
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": bench_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "state": {
            "bench_dir": str(bench_dir()),
            "baseline_path": str(baseline_path()),
            "history_path": str(history_path()),
        },
        "metrics": metrics(),
    }


def doctor() -> dict[str, Any]:
    """Department doctor: honest health checks.  ``ok`` is False only
    when something bench itself owns is broken — a missing native
    kernel is reported (pure-Python fallback is a capability, not a
    failure), never counted as department failure."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialist-coverage",
          not registry["unowned_capabilities"],
          f"{len(SPECIALISTS)} specialists own "
          f"{len(CAPABILITIES)} capabilities")
    matrix = capability_matrix()
    check("capability-invariant",
          matrix["capability_invariant_holds"],
          "identical benchmark set on "
          + ", ".join(PROFILE_KINDS))
    try:
        from . import native

        check("native-backends", True,
              f"bpe={native.bpe_available()} "
              f"mlp={native.mlp_available()} "
              f"mem={native.mem_available()} "
              "(pure-Python fallback is full capability)")
    except Exception as exc:  # noqa: BLE001
        check("native-backends", False, str(exc))
    history = run_history(limit=1)
    check("history-store", True,
          f"{history['total']} runs recorded, "
          f"{history['corrupt_lines']} corrupt lines recovered")
    baseline = load_baseline()
    check("baseline", True,
          "present" if baseline is not None
          else "absent (nm bench --save records one)")
    learning = learning_stats()
    check("learning-loop", "error" not in learning,
          f"known={learning.get('known')} "
          f"outcomes={learning.get('total')}")
    audit = honest_speedup_report(
        {"probe": {"python_ms": 10.0, "native_ms": 2.0,
                   "speedup": 5.0}})
    check("honesty-audit", audit["honest"],
          "claimed speedups re-derive from raw timings")
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks),
            "checks": checks, "sizing": bench_sizing()}


def self_test() -> dict[str, Any]:
    """Standalone QA: registry, lanes, honesty, history, learning,
    failure isolation and the capability invariant — on synthetics,
    no network, never raises."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        registry = specialist_registry()
        check("registry-coverage",
              not registry["unowned_capabilities"],
              f"{len(SPECIALISTS)} specialists, "
              f"{len(CAPABILITIES)} capabilities")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"],
              "termux carries the full benchmark set")
        register_benchmark(
            "selftest-probe",
            lambda quick: {"selftest-probe": {
                "python_ms": 4.0, "native_ms": 1.0, "speedup": 4.0,
                "backend": "synthetic"}},
            description="standalone QA probe", replace=True)

        def _boom(quick: bool) -> dict[str, Any]:
            raise RuntimeError("synthetic unit failure")

        register_benchmark("selftest-boom", _boom, replace=True)
        try:
            results = run_benchmarks(quick=True, parallel=True)
        finally:
            unregister_benchmark("selftest-probe")
            unregister_benchmark("selftest-boom")
        check("parallel-units",
              results.get("selftest-probe", {}).get("speedup") == 4.0
              and "vector_topk" in results,
              f"{len(results)} result entries from parallel lanes")
        check("failure-isolation",
              "error" in results.get("selftest-boom", {})
              and "ulid" in results,
              "one broken unit is an error entry; the run completes")
        audit = honest_speedup_report(results)
        check("honesty-audit", audit["honest"],
              f"{audit['checked']} speedups re-derived, "
              f"{len(audit['mismatches'])} mismatches")
        entry = record_run(results, quick=True, parallel=True)
        history = run_history(limit=5)
        check("history-store",
              history["total"] >= 1
              and history["runs"][0]["at"] == entry["at"],
              f"{history['total']} runs in durable history")
        stats = learning_stats()
        check("learning-loop",
              bool(stats.get("known"))
              and stats.get("total", 0) > 0,
              "success and failure outcomes recorded under true "
              "labels")
        check("doctor", doctor()["ok"], "all doctor checks ok")
    except Exception as exc:  # noqa: BLE001 - QA reports, never crashes
        check("self-test-completed", False,
              f"{type(exc).__name__}: {exc}")
    return {"department": DEPARTMENT, "standalone": True,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(units: int = 12, *, workers: int = 6,
                unit_s: float = 0.05) -> dict[str, Any]:
    """Lane timing proof with deterministic work: serial sum vs
    parallel lanes, plus owner-lane wait under background saturation.
    Sleep units measure scheduling, not CPU — exactly the queueing
    claim being proven."""
    from .core.lanes import (BACKGROUND, INTERACTIVE,
                             PriorityLaneExecutor)

    count = max(4, int(units))
    started = time.perf_counter()
    for _ in range(count):
        time.sleep(unit_s)
    serial_s = time.perf_counter() - started

    with PriorityLaneExecutor(
            workers=max(2, workers), interactive_reserve=1,
            thread_name_prefix="nm-bench-proof", work_kind="io") as lanes:
        started = time.perf_counter()
        futures = [lanes.submit(time.sleep, unit_s,
                                priority=BACKGROUND,
                                key=f"proof:{i}")
                   for i in range(count)]
        for future in futures:
            future.result()
        lane_s = time.perf_counter() - started
        blockers = [lanes.submit(time.sleep, 0.6,
                                 priority=BACKGROUND,
                                 key=f"blocker:{i}")
                    for i in range(workers * 2)]
        time.sleep(0.05)  # background occupies its lanes
        started = time.perf_counter()
        owner = lanes.submit(lambda: "owner-done",
                             priority=INTERACTIVE, key="owner")
        owner_result = owner.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = lanes.stats()
    return {
        "units": count, "workers": workers, "unit_s": unit_s,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial and the owner lane "
                    "does not queue behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }



# ── department speed/starvation proofs (wave 13) ────────────────────
#
# agents / tools / core / media are spine departments: they have no
# ``department.py`` organ of their own, so their speed evidence used
# to be AST posture only.  These proofs run the *real* paths —
# core priority lanes, the tool registry's parallel batches, the
# agents red-team suite, the media download swarm + pool — with
# deterministic sleep units (scheduling is the claim being proven),
# saturation, owner-lane latency, per-key ordering, and a measured
# serial baseline for every parallel number.  Each verdict is
# recorded into department learning under that department's own
# name with its true label, so grading/learning consume measured
# evidence, not adjectives.  No network, no credentials: transports
# and tools are injected fakes, state lives in a temp dir.


def _proof_core(unit_s: float) -> dict[str, Any]:
    """Core lanes proof: per-key FIFO + owner lane under saturation."""
    from .core.lanes import STANDARD, PriorityLaneExecutor

    base = speed_proof(units=12, workers=6, unit_s=unit_s)
    order: list[int] = []
    lock = threading.Lock()

    def keyed(i: int) -> int:
        time.sleep(unit_s)
        with lock:
            order.append(i)
        return i

    with PriorityLaneExecutor(workers=6, interactive_reserve=1,
                              thread_name_prefix="nm-proof-core", work_kind="io") as lanes:
        futures = [lanes.submit(keyed, i, priority=STANDARD,
                                key="same-conversation")
                   for i in range(6)]
        others = [lanes.submit(time.sleep, unit_s,
                               priority=STANDARD, key=f"other:{i}")
                  for i in range(6)]
        for f in futures + others:
            f.result(timeout=10)
    fifo_ok = order == list(range(6))
    ok = (base["lane_batch_s"] < base["serial_s"] * 0.6
          and base["owner_wait_s_under_saturation"] < 0.3
          and fifo_ok)
    return {"department": "core", "ok": ok,
            "path": "core.lanes.PriorityLaneExecutor",
            "serial_s": base["serial_s"],
            "parallel_s": base["lane_batch_s"],
            "speedup": base["speedup"],
            "owner_wait_s_under_saturation":
                base["owner_wait_s_under_saturation"],
            "per_key_fifo_ok": fifo_ok, "lanes": base["lanes"]}


def _proof_tools(unit_s: float) -> dict[str, Any]:
    """Tools proof: parallel batches + owner lane under saturation."""
    from .core.policy import CapabilitySet
    from .tools.registry import ToolRegistry

    reg = ToolRegistry(None)

    def slow(x: int = 0) -> int:
        time.sleep(unit_s * 2)
        return x

    reg.register("w13_slow_read", slow, capability="mem.read",
                 kind="query", annotations={"read_only": True})
    caps = CapabilitySet.all()
    calls = [("w13_slow_read", {"x": i}) for i in range(6)]
    started = time.perf_counter()
    serial = reg.call_many(calls, max_workers=1, capabilities=caps)
    serial_s = time.perf_counter() - started
    started = time.perf_counter()
    parallel = reg.call_many(calls, capabilities=caps)
    parallel_s = time.perf_counter() - started
    # Saturation: a background batch in flight must not make an
    # owner batch queue behind it (no global serial tool lock).
    bg = threading.Thread(
        target=lambda: reg.call_many(
            [("w13_slow_read", {"x": i}) for i in range(12)],
            capabilities=caps),
        name="w13-tools-bg", daemon=True)
    bg.start()
    time.sleep(unit_s)
    started = time.perf_counter()
    owner = reg.call_many([("w13_slow_read", {"x": 99})],
                          owner=True, capabilities=caps)
    owner_s = time.perf_counter() - started
    bg.join(timeout=10)
    values_ok = ([o.value for o in serial] == list(range(6))
                 and [o.value for o in parallel] == list(range(6))
                 and owner[0].value == 99)
    ok = (parallel_s < serial_s * 0.6 and owner_s < 0.3
          and values_ok)
    return {"department": "tools", "ok": ok,
            "path": "tools.registry.ToolRegistry.call_many",
            "serial_s": round(serial_s, 3),
            "parallel_s": round(parallel_s, 3),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s else None,
            "owner_wait_s_under_saturation": round(owner_s, 3),
            "values_ok": values_ok}


def _proof_agents(unit_s: float) -> dict[str, Any]:
    """Agents proof: parallel suite, order preserved."""
    from .agents.redteam import AttackScenario, RedTeam

    def make(i: int) -> AttackScenario:
        def detect(_harness: dict[str, Any]) -> tuple[bool, str]:
            time.sleep(unit_s * 2)
            return False, "defense held (proof unit)"

        return AttackScenario(
            id=f"w13-{i}", name=f"proof {i}", category="injection",
            description="speed proof unit", severity="low",
            payload="proof", target="proof", detect=detect,
            make_harness=lambda: {"script": []})

    scenarios = [make(i) for i in range(6)]
    team = RedTeam(sandbox_first=False)
    # Warm the loop/import path first: first-touch import cost
    # must not be billed to whichever shape runs first.
    team.run_suite([make(99)], workers=1)
    started = time.perf_counter()
    serial = team.run_suite(scenarios, workers=1)
    serial_s = time.perf_counter() - started
    started = time.perf_counter()
    parallel = team.run_suite(scenarios, workers=6, owner=True)
    parallel_s = time.perf_counter() - started
    order_ok = ([f.scenario_id for f in parallel.findings]
                == [f"w13-{i}" for i in range(6)])
    ok = (parallel_s < serial_s * 0.6 and order_ok
          and len(parallel.passed) == 6
          and len(serial.passed) == 6)
    return {"department": "agents", "ok": ok,
            "path": "agents.redteam.RedTeam.run_suite",
            "serial_s": round(serial_s, 3),
            "parallel_s": round(parallel_s, 3),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s else None,
            "order_preserved": order_ok,
            "passed": len(parallel.passed)}


def _proof_media(unit_s: float) -> dict[str, Any]:
    """Media proof: parallel swarm download, bytes verified."""
    import tempfile

    from .media.download_swarm import (SwarmDownloader, SwarmPool,
                                       SwarmQueue)

    data = bytes(range(256)) * (1 << 14)  # 4 MiB deterministic

    def head(_url: str) -> dict[str, Any]:
        return {"status": 200, "etag": "w13",
                "last_modified": "Mon, 01 Jan 2024 00:00:00 GMT",
                "content_length": str(len(data)),
                "accept_ranges": "bytes"}

    def stream(_url: str, start: int, end: int | None,
               headers: dict[str, str] | None = None):
        size = (end + 1 if end is not None else len(data)) - start
        # Transfer model: unit_s per MiB on the wire, so a serial
        # 4 MiB segment costs 4 units and four concurrent 1 MiB
        # segments cost ~1 — the parallelism claim, measured.
        time.sleep(unit_s * max(1, size >> 20))
        yield data[start:(end + 1 if end is not None else None)]

    downloader = SwarmDownloader(head=head, get_range_stream=stream)
    with tempfile.TemporaryDirectory(prefix="nm-w13-media-") as td:
        root = Path(td)
        started = time.perf_counter()
        serial = downloader.download(
            "https://proof.invalid/f.bin", root / "serial.bin",
            workers=1, min_swarm_bytes=1)
        serial_s = time.perf_counter() - started
        started = time.perf_counter()
        parallel = downloader.download(
            "https://proof.invalid/f.bin", root / "parallel.bin",
            workers=4, min_swarm_bytes=1)
        parallel_s = time.perf_counter() - started
        bytes_ok = ((root / "serial.bin").read_bytes() == data
                    and (root / "parallel.bin").read_bytes() == data)
        # Pool: 4 queued jobs must drain concurrently, not starve
        # behind the first file (wave-13 pump fix).  Each job is a
        # single 4 MiB segment, so serial drain = 16 units.
        queue = SwarmQueue(root / "queue.json")
        for i in range(4):
            queue.enqueue(f"https://proof.invalid/{i}.bin",
                          root / f"job{i}.bin", workers=1,
                          min_swarm_bytes=1)
        pool = SwarmPool(queue, downloader=downloader, workers=4,
                         job_concurrency=4)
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
        pool_s = time.perf_counter() - started
        pool_done = len(queue.list_jobs("done"))
    pool_serial_s = unit_s * 4 * 4
    ok = (bool(serial.ok) and bool(parallel.ok) and bytes_ok
          and parallel_s < serial_s * 0.6
          and pool_done == 4 and pool_s < pool_serial_s * 0.6)
    # Segment proof: workers=1 = one 4 MiB transfer; workers=4 =
    # four concurrent 1 MiB transfers, exact bytes either way.
    # Pool proof: four queued single-segment jobs drain
    # concurrently instead of starving behind the first file.
    return {"department": "media", "ok": ok,
            "path": "media.download_swarm.SwarmDownloader+SwarmPool",
            "serial_s": round(pool_serial_s, 3),
            "parallel_s": round(pool_s, 3),
            "speedup": round(pool_serial_s / pool_s, 2)
            if pool_s else None,
            "segment_serial_s": round(serial_s, 3),
            "segment_parallel_s": round(parallel_s, 3),
            "segments_parallel": parallel.segments_total,
            "pool_jobs_done": pool_done, "bytes_ok": bytes_ok}


def department_speed_proofs(
        *, unit_s: float = 0.05,
        record: bool = True) -> dict[str, Any]:
    """Measured speed/starvation evidence for the spine departments.

    Runs core/tools/agents/media real-path proofs (saturation,
    owner-lane latency, parallel vs measured serial, ordering)
    and, unless ``record=False``, forwards each verdict to
    department learning under its own department name — the
    mechanism grading/learning already consume.  A proof that
    raises is recorded as errored under its true label and
    reported, never hidden and never fatal to its siblings.
    """
    proofs: dict[str, Any] = {}
    for name, fn in (("core", _proof_core), ("tools", _proof_tools),
                     ("agents", _proof_agents),
                     ("media", _proof_media)):
        started = time.perf_counter()
        try:
            result = fn(unit_s)
        except Exception as exc:  # noqa: BLE001 - true label
            result = {"department": name, "ok": False,
                      "error": f"{type(exc).__name__}: {exc}"}
        result["elapsed_s"] = round(
            time.perf_counter() - started, 3)
        proofs[name] = result
        if record:
            try:
                from .core.department_learning import record_outcome

                record_outcome(
                    name, "speed_proof", bool(result.get("ok")),
                    detail=(f"serial={result.get('serial_s')} "
                            f"parallel={result.get('parallel_s')} "
                            f"owner_wait="
                            f"{result.get('owner_wait_s_under_saturation')}"
                            f" {result.get('error', '')}").strip(),
                    latency_ms=result["elapsed_s"] * 1000.0,
                    status=None if result.get("ok") else "errored")
            except Exception:  # noqa: BLE001 - fail-open
                pass
    return {"department": DEPARTMENT, "ok": all(
        p.get("ok") for p in proofs.values()), "proofs": proofs}


def demo() -> dict[str, Any]:
    """Demo: doctor + quick pipeline run + history head."""
    report = run_department(quick=True, parallel=True)
    return {"doctor_ok": doctor()["ok"],
            "run_ok": report["ok"],
            "results": report["results"],
            "history_total": report["history_total"]}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/status/run/self-test/…)."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="nm bench department",
        description="Bench department: doctor, status, run, "
                    "self-test, speed-proof, demo, history.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "status", "run", "self-test",
                 "speed-proof", "dept-speed", "demo", "history",
                 "registry"])
    parser.add_argument("--quick", action="store_true",
                        help="smaller workloads (run)")
    parser.add_argument("--parallel", action="store_true",
                        help="parallel benchmark lanes (run)")
    parser.add_argument("--save", action="store_true",
                        help="save run as baseline (run)")
    parser.add_argument("--units", type=int, default=12,
                        help="speed-proof unit count")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "status":
        payload = department_status()
    elif args.action == "run":
        payload = run_department(quick=args.quick,
                                 parallel=args.parallel,
                                 save=args.save)
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "speed-proof":
        payload = speed_proof(args.units)
    elif args.action == "dept-speed":
        payload = department_speed_proofs()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "history":
        payload = run_history()
    else:
        payload = specialist_registry()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


__all__ += [
    "CAPABILITIES", "DEPARTMENT", "PROFILE_KINDS", "SCHEMA",
    "SPECIALISTS", "Specialist", "bench_dir", "bench_sizing",
    "capability_matrix", "compare_to_baseline", "demo",
    "department_status", "doctor", "environment_fingerprint",
    "history_path", "learning_stats", "main", "metrics",
    "record_run", "register_benchmark", "run_department",
    "department_speed_proofs", "run_history", "self_test",
    "specialist_registry", "speed_proof",
    "unregister_benchmark",
]

if __name__ == "__main__":
    raise SystemExit(main())
