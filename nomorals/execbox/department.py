"""The execbox department as a complete corporation.

The runner specialists (language registry/detection, sandboxed
execution pipeline, CI repair loop, project green criteria — all in
``nomorals.execbox.__init__``, the package surface that keeps every
flat-module name) already cover the domain verbs. This organ is the
corporation around them — the departments a Hollywood/Google/Apple
grade operation has around its specialists, composed into the one
system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — parallel batch execution
  (:meth:`CodeRunner.run_many`) runs on bounded thread lanes sized
  by the profile-aware runtime tune (``core.runtune`` sizing
  envelope) with an owner override that is unlimited; capability
  never shrinks with the profile, only lane width adapts. Results
  keep input order (per-key ordering), one bad job never sinks the
  batch, a single owner-interactive run never waits behind a batch
  (it runs on the caller's own lane, immediately), and no caller
  waits behind a single-lane queue.
- **State / persistence** — run workdirs are durable session dirs
  (``workspace/runs/<stamp>/`` via the sandbox session store) with
  captured output files; the metrics/learning ledger is the shared
  department-learning journal + snapshot store under ``$NM_HOME``
  (append-only journal, compaction, corrupt-line recovery) — this
  department keeps no parallel store of its own.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, language availability, sandbox backend, plus a
  health/status surface (:func:`execbox_health`).
- **Recovery / supervision** — timeout process-group kill, fix
  escape containment, language-cache refresh, batch error
  isolation, and fail-open learning: a metrics/learning failure
  never breaks execution.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.execbox`` (demo / doctor / health / json /
  languages) prove the department operable alone, including a
  serial-vs-parallel batch speed proof on the same jobs.

Owner sovereignty: ``NM_EXECBOX_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work. Nothing here gates, filters or
refuses the owner's code — truly free; isolation/timeouts/egress
tokens are reliability and owner control, never moral filtering.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "execbox_health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "execbox"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "language_registry": {
        "module": "nomorals.execbox.languages",
        "responsibility": "30+-language registry with aliases, "
                          "binary probing, stampede-proof cached "
                          "availability, detection by extension/"
                          "shebang (env -S, versioned)/heuristic"},
    "runner_pipeline": {
        "module": "nomorals.execbox",
        "responsibility": "sandboxed execution pipeline stage: "
                          "compile+run, stdin via pipe (never "
                          "interpolated), output capture, workdir "
                          "file harvest, L1 offline / L2 egress-token"},
    "repair_loop": {
        "module": "nomorals.execbox",
        "responsibility": "CI loop: run -> fail -> model rewrite -> "
                          "re-run until green, honest red reporting"},
    "project_green": {
        "module": "nomorals.execbox",
        "responsibility": "whole-project green criteria: pytest / "
                          "unittest / npm / go / cargo / make / mvn / "
                          "gradle / entry file, bounded project walk, "
                          "sandboxed suite, contained atomic model "
                          "fixes with backup + restore-on-red"},
    "batch_lanes": {
        "module": "nomorals.execbox.department",
        "responsibility": "parallel batch lanes, per-key ordering, "
                          "owner-interactive lane, backpressure-free "
                          "fan-out, error isolation"},
    "metrics_learning": {
        "module": "nomorals.execbox",
        "responsibility": "per-action metrics ledger, health/status, "
                          "department_learning record_outcome wiring "
                          "on success AND failure, evolution targets"},
    "tool_surface": {
        "module": "nomorals.execbox",
        "responsibility": "run_code registry tool: run / until_green "
                          "/ languages / batch / health / metrics"},
    "run_journal": {
        "module": "nomorals.execbox.evidence.journal",
        "responsibility": "durable run history JSONL, replay "
                          "specs, per-language success/timeout truth"},
    "test_reports": {
        "module": "nomorals.execbox.evidence.reports",
        "responsibility": "pytest/unittest/JUnit/go/cargo/coverage "
                          "parsers, structured green/red verdicts, "
                          "unparseable is unverified"},
    "artifact_cache": {
        "module": "nomorals.execbox.evidence.cache",
        "responsibility": "content-addressed compile cache, LRU + "
                          "TTL, hit-rate metrics, fail-open miss"},
    "corporation": {
        "module": "nomorals.execbox.department",
        "responsibility": "specialists registry, lane sizing, QA "
                          "gate, standalone proof, doctor CLI"},
}


# ---------------------------------------------------------------------------
# Metrics + learning (ledger lives on the package surface; one truth)
# ---------------------------------------------------------------------------

def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one execbox outcome (delegates to the package ledger,
    which records into ``core.department_learning`` fail-open)."""
    from . import record_outcome as _record

    return _record(action, success, detail=detail,
                   latency_ms=latency_ms, status=status)


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    from . import metrics as _metrics

    return _metrics()


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    from . import learning_stats as _stats

    return _stats()


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no single-lane queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel batch execution.

    Precedence: explicit ``workers`` > ``NM_EXECBOX_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs
    the same languages, sandbox and repair loop; only width adapts
    (scheduling adapts, capability never shrinks).
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_EXECBOX_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None:
        # No owner override and no tune: CPU-bounded default.  The
        # old fallback sized lanes to the work itself, so a default
        # 10,000-job batch spawned 10,000 threads unasked.
        chosen = max(8, (os.cpu_count() or 4) * 4)
    elif chosen <= 0:
        # Explicit owner unlimited: sized to the work, no ceiling.
        chosen = max(items or 1, 1)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached.

    ``build_tune`` probes the machine; lanes must never pay that
    per call. Cached 30 s; owner env override bypasses entirely.
    """
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically. Aging/backpressure posture:
    lanes are sized to the work by default and the owner override
    is unlimited, so no job starves behind a fixed narrow pool;
    the owner-interactive single run never enters this queue at
    all — it executes immediately on the caller's lane.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="execbox-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def execbox_health(box: Any = None) -> dict[str, Any]:
    """Department health: specialists, languages, metrics, learning."""
    from . import CodeRunner

    runner = box if box is not None else CodeRunner(None)
    try:
        langs = runner.languages()
        available = sorted(n for n, info in langs.items()
                           if info.available)
        status = "ok" if available else "degraded"
        lang_block: dict[str, Any] = {
            "registered_count": len(langs),
            "registered": sorted(langs),
            "available": available,
            "unavailable": sorted(n for n, info in langs.items()
                                  if not info.available),
        }
    except Exception as exc:  # noqa: BLE001 — health never raises
        status = "degraded"
        lang_block = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "department": DEPARTMENT,
        "status": status,
        "specialists": SPECIALISTS,
        "languages": lang_block,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_EXECBOX_WORKERS",
                  "owner_lane": "single run executes immediately, "
                                "never queued behind a batch",
                  "capability_invariant": True},
        "caps": {"max_timeout_env": "NM_EXECBOX_MAX_TIMEOUT",
                 "max_output_env": "NM_EXECBOX_MAX_OUTPUT",
                 "max_rounds_env": "NM_EXECBOX_MAX_ROUNDS",
                 "note": "0 = unlimited on every cap; owner "
                         "override always wins"},
        "evidence": {
            "specialists": ["run_journal", "test_reports",
                            "artifact_cache"],
            "journal": "opt-in CodeRunner.attach_journal("
                       "evidence.RunJournal)",
        },
        "state": {
            "run_workdirs": "sandbox session dirs (durable, files "
                            "harvested into the run result)",
            "learning_ledger": "$NM_HOME/department_learning "
                               "journal+snapshot store (shared, "
                               "recovery on corrupt lines)",
        },
    }


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, detection, lanes, learning wiring, recovery."""
    from . import CodeRunner

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    box = CodeRunner(None)
    langs = box.languages()
    check("registry-breadth", len(langs) >= 30,
          f"{len(langs)} languages registered")
    check("python-available", langs["python"].available)
    check("detect-extension", box.detect_language("", "x.rs") == "rust")
    check("detect-shebang",
          box.detect_language("#!/usr/bin/env bash\necho hi") == "bash")
    check("detect-heuristic",
          box.detect_language("def f():\n    print(1)") == "python")
    from . import normalize_language

    check("aliases-resolve",
          normalize_language("py") == "python"
          and normalize_language("ts") == "typescript"
          and normalize_language("c++") == "cpp")
    check("detect-cpp-not-c",
          box.detect_language(
              "#include <iostream>\nint main(){std::cout<<1;}")
          == "cpp")
    check("detect-esm-not-python",
          box.detect_language("import fs from 'fs';\nconsole.log(1)")
          == "javascript")
    check("detect-versioned-shebang",
          box.detect_language("#!/usr/bin/python3.11\nx = 1")
          == "python")
    check("detect-env-s-shebang",
          box.detect_language("#!/usr/bin/env -S ruby -w\nx = 1")
          == "ruby")
    check("extract-code-block",
          CodeRunner._extract_code_block("```python\nprint(1)\n```") == "print(1)")
    check("extract-rejects-chatter",
          CodeRunner._extract_code_block("working on it, one moment") == "")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(
        lambda n: 1 // n, [1, 0, 2], workers=3, capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    _env_override = (os.environ.get("NM_EXECBOX_WORKERS") or "").strip()
    check("default-lanes-bounded",
          bool(_env_override)
          or resolve_workers(items=100_000) < 100_000,
          f"default width {resolve_workers(items=100_000)}")
    try:
        import tempfile
        from pathlib import Path as _Path

        from .evidence import (ArtifactCache, RunJournal, cache_key,
                                parse_output, replay_spec)

        report = parse_output(
            "FAILED tests/test_x.py::test_a - assert 1 == 2\n"
            "1 failed, 9 passed in 0.50s")
        check("evidence-pytest-report",
              report.verified and report.failed == 1
              and report.passed == 9 and not report.green
              and report.failures == ["tests/test_x.py::test_a"])
        check("evidence-unparseable-unverified",
              not parse_output("some random output").verified)
        with tempfile.TemporaryDirectory() as tmp:
            journal = RunJournal(_Path(tmp) / "runs.jsonl")
            journal.append_result(
                {"language": "python", "ok": True,
                 "exit_code": 0, "wall_s": 0.1,
                 "backend": "rlimit"},
                code="print(1)", timeout=5.0)
            journal.append_result(
                {"language": "python", "ok": False,
                 "exit_code": 1, "timed_out": True,
                 "wall_s": 5.0, "backend": "rlimit"},
                code="raise SystemExit(1)")
            agg = journal.aggregate()
            check("evidence-journal-aggregate",
                  agg["total"] == 2 and agg["ok"] == 1
                  and agg["timeouts"] == 1
                  and agg["by_language"]["python"][
                      "success_rate"] == 0.5)
            check("evidence-replay-hash-only",
                  not replay_spec(journal.last(1)[0])["replayable"]
                  and replay_spec(
                      journal.last(1)[0])["code_hash"])
            cache = ArtifactCache(_Path(tmp) / "cache",
                                  max_bytes=100)
            key = cache_key("int main(){}", language="c",
                            compiler="cc")
            artifact = _Path(tmp) / "a.out"
            artifact.write_bytes(b"x" * 60)
            path, was_hit = cache.get_or_build(
                key, lambda: artifact, language="c")
            path2, was_hit2 = cache.get_or_build(
                key, lambda: (_ for _ in ()).throw(
                    AssertionError("must not rebuild")),
                language="c")
            check("evidence-cache-hit",
                  not was_hit and was_hit2 and path == path2
                  and cache.stats()["hit_rate"] > 0)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("evidence-department", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    stats = learning_stats()
    check("learning-stats-consumed",
          "shared" in stats and "evolution_targets" in stats
          and "local" in stats)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: real runs + parallel speed proof
# ---------------------------------------------------------------------------

def _demo_context() -> Any:
    """Minimal context seam so the proof runs with no live system."""
    return SimpleNamespace(router=None)


def self_proof(*, jobs: int = 12, sleep_s: float = 0.25) -> dict[str, Any]:
    """Standalone proof: real sandboxed runs, no live system.

    Single run (owner lane) → failing run recorded as failure →
    until-green honest red without a model → parallel batch speed
    proof (same sleep jobs serial vs lanes, results identical and
    ordered) → QA gate → health. Raises on any failed step.
    """
    from . import CodeRunner

    started = time.perf_counter()
    box = CodeRunner(_demo_context())

    single = box.run("print(sum(range(10)))", lang="python")
    assert single["ok"] and single["stdout"].strip() == "45", single

    failing = box.run("raise SystemExit(3)", lang="python")
    assert not failing["ok"] and failing["exit_code"] == 3, failing

    red = box.run_until_green("raise SystemExit(1)", lang="python",
                              max_rounds=2)
    assert not red["green"] and red["history"], red

    # Speed proof: identical sleep jobs, serial path vs lanes.
    # Warm lane sizing first so tune probing is not timed.
    resolve_workers(items=jobs)
    code = f"import time; time.sleep({sleep_s}); print('done')"
    batch = [{"code": code, "lang": "python", "timeout": 30.0}
             for _ in range(jobs)]
    t0 = time.perf_counter()
    serial = [box.run(code, lang="python") for _ in range(jobs)]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = box.run_many(batch)
    parallel_s = time.perf_counter() - t0
    assert parallel["ok"] == jobs, parallel
    assert [r["stdout"] for r in parallel["results"]] == \
        [r["stdout"] for r in serial], "parallel results differ"
    assert parallel_s < serial_s, (
        f"lanes not faster: serial {serial_s:.2f}s "
        f"parallel {parallel_s:.2f}s")

    qa = qa_self_check()
    assert qa["ok"], f"qa failed: {qa}"
    health = execbox_health(box)
    assert health["status"] == "ok", health
    result = {
        "department": DEPARTMENT, "ok": True,
        "single_stdout": single["stdout"].strip(),
        "backend": single.get("backend", ""),
        "failing_exit_code": failing["exit_code"],
        "until_green_honest_red": not red["green"],
        "languages_available": health["languages"]["available"],
        "speed": {
            "jobs": jobs,
            "serial_s": round(serial_s, 3),
            "parallel_s": round(parallel_s, 3),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s else None,
            "workers": parallel["workers"],
            "results_equal": True,
            "note": "sleep jobs are latency-bound: lanes overlap "
                    "the wait; measured on the same jobs, not "
                    "asserted. Owner single run never queues.",
        },
        "qa": qa,
        "health_status": health["status"],
        "metrics": metrics(),
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.execbox [demo|doctor|health|json|languages]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.execbox",
        description="Execbox department standalone proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "languages"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(execbox_health(), indent=2, default=str))
            return 0
        if args.action == "languages":
            from . import CodeRunner

            langs = CodeRunner(None).languages()
            print(json.dumps(
                {"languages": [info.to_dict()
                               for info in langs.values()]},
                indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": execbox_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"execbox department standalone proof: ok "
                  f"(single run ok, failing run exit "
                  f"{proof['failing_exit_code']} recorded, "
                  f"until-green honest red, {sp['jobs']} jobs serial "
                  f"{sp['serial_s']}s vs parallel {sp['parallel_s']}s "
                  f"on {sp['workers']} lanes "
                  f"({sp['speedup']}x, results equal), "
                  f"languages available: "
                  f"{', '.join(proof['languages_available'])}, "
                  f"qa ok, health ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"execbox department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
