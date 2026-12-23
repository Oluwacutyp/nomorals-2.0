"""Audio department: a complete corporation, one system.

Specialists (every module in ``nomorals.audio``, including
subpackages) are registered below with the capability each owns.
This module is the department around them: specialist registry,
capability matrix, honest backend/state report, true-label learning
through ``nomorals.core.department_learning`` (success, failure,
denied access-paths and stale work recorded as what they are —
wired into the department's real surfaces, see README), health /
QA / speed / parallel-lane proofs, and a standalone CLI
(``python -m nomorals.audio.department
health|qa|speed|parallel|demo|learning|status|capabilities``)
that is hermetic: no network, no credentials, no downloads, no
real traffic.  Truly free: nothing here filters what the owner may
do; caps are owner-configurable and default unlimited, sizing
adapts to the machine while capability never designs down, and
the owner-interactive lane never waits behind background work.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_audio_outcome", "learning_stats", "backend_status",
    "department_status", "health", "qa_self_check", "speed_proof",
    "parallel_proof", "demo", "run_audio_department", "main",
]

DEPARTMENT = "audio"
SCHEMA = "audio-department/1"
MODULES = ('__init__', 'audiobook', 'caps', 'characters', 'dsp', 'edit', 'failures', 'fingerprint', 'lineage', 'melodic', 'melodic_bench', 'models', 'overview', 'pipeline', 'songrecon', 'songrecon_bench', 'soundscapes', 'soundscapes.engine', 'soundscapes.generators', 'soundscapes.render', 'soundscapes.stems', 'soundscapes.store', 'standalone', 'understanding', 'department')
CAPABILITIES = ('dsp', 'edit', 'fingerprint', 'melodic', 'songrecon', 'lineage', 'understanding', 'pipeline', 'audiobook', 'characters', 'overview', 'soundscapes', 'caps', 'failures', 'models', 'standalone_status', 'benchmarks', 'learning', 'health_qa', 'speed_proof', 'parallel_lanes', 'backend_honesty')


def _spec(name: str, unit: str, caps: tuple[str, ...],
          entrypoint: str, description: str) -> dict[str, Any]:
    return {"name": name, "unit": unit, "capabilities": caps,
            "entrypoint": entrypoint, "description": description}


SPECIALISTS = (
    _spec('audiobook', 'audiobook', ('audiobook',),
          'nomorals.audio.audiobook', 'EPUB → audiobook, one click, with store-compliant AI disclosure.'),
    _spec('caps', 'caps', ('caps',),
          'nomorals.audio.caps', 'Configurable limits for the audio package — no hard caps.'),
    _spec('characters', 'characters', ('characters',),
          'nomorals.audio.characters', 'Conversational story characters: talk to the people in your books.'),
    _spec('dsp', 'dsp', ('dsp',),
          'nomorals.audio.dsp', "Devon's own DSP toolbox — audio effects and enhancement, natively."),
    _spec('edit', 'edit', ('edit',),
          'nomorals.audio.edit', 'Transcript-as-timeline audio editing (Descript pattern, audio edition).'),
    _spec('failures', 'failures', ('failures',),
          'nomorals.audio.failures', 'Failure ledger for the audio subsystem (DSP toolbox).'),
    _spec('fingerprint', 'fingerprint', ('fingerprint',),
          'nomorals.audio.fingerprint', "Devon's own audio fingerprinting + acoustic analysis."),
    _spec('lineage', 'lineage', ('lineage',),
          'nomorals.audio.lineage', 'Sample / lineage analysis — SongRecon classes 4, 5 and 7.'),
    _spec('melodic', 'melodic', ('melodic',),
          'nomorals.audio.melodic', 'Melodic matching — SongRecon class 3: covers, re-performances, hums.'),
    _spec('melodic-bench', 'melodic_bench', ('benchmarks',),
          'nomorals.audio.melodic_bench', 'SR3 fixture-scope melodic sibling benchmark (doc 24 §8/§9).'),
    _spec('models', 'models', ('models',),
          'nomorals.audio.models', 'One general command that installs every missing model.'),
    _spec('overview', 'overview', ('overview',),
          'nomorals.audio.overview', 'Interactive Audio Overviews — the podcast you can talk to.'),
    _spec('pipeline', 'pipeline', ('pipeline',),
          'nomorals.audio.pipeline', 'Unified voice pipeline — capture → cleanup → transcribe → edit → multi-speaker TTS → master.'),
    _spec('songrecon', 'songrecon', ('songrecon',),
          'nomorals.audio.songrecon', 'SongRecon — the shared song-identification pipeline.'),
    _spec('songrecon-bench', 'songrecon_bench', ('benchmarks',),
          'nomorals.audio.songrecon_bench', 'SongRecon §9 benchmark — measured robustness for the local matcher.'),
    _spec('soundscapes', 'soundscapes', ('soundscapes',),
          'nomorals.audio.soundscapes', "Devon's own soundscape machine — the MyNoise organ (L4)."),
    _spec('soundscapes-engine', 'soundscapes.engine', ('soundscapes',),
          'nomorals.audio.soundscapes.engine', "Soundscape synthesis engine — Devon's own MyNoise core."),
    _spec('soundscapes-generators', 'soundscapes.generators', ('soundscapes',),
          'nomorals.audio.soundscapes.generators', 'The soundscape catalogue — generators and presets as data.'),
    _spec('soundscapes-render', 'soundscapes.render', ('soundscapes',),
          'nomorals.audio.soundscapes.render', 'Render a soundscape into a WAV file Devon can send.'),
    _spec('soundscapes-stems', 'soundscapes.stems', ('soundscapes',),
          'nomorals.audio.soundscapes.stems', 'Procedural scene stems — every sound a scene is built from.'),
    _spec('soundscapes-store', 'soundscapes.store', ('soundscapes',),
          'nomorals.audio.soundscapes.store', 'Durable soundscape state — named mixes, hearing, last render.'),
    _spec('standalone', 'standalone', ('standalone_status',),
          'nomorals.audio.standalone', 'Standalone status for the audio package — honest backend report.'),
    _spec('understanding', 'understanding', ('understanding',),
          'nomorals.audio.understanding', 'Audio understanding, first-class: structure, energy, sections, mood.'),
    _spec("department", "department",
          ("learning", "health_qa", "speed_proof", "parallel_lanes",
           "backend_honesty"),
          "nomorals.audio.department.health",
          "Learning ledger, health/QA/speed/parallel proof, "
          "honest backend report."),
)

TOOL_SPEC = {
    "name": "audio_department",
    "description": "Audio department: status, health, QA, speed, "
                   "parallel lanes, demo, learning, capabilities, "
                   "backends.",
    "actions": ["status", "health", "qa", "speed", "parallel",
                "demo", "learning", "capabilities", "backends"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    units = {s["unit"] for s in SPECIALISTS}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES
                          if c not in covered],
            "modules_uncovered": [m for m in MODULES
                                  if m not in units
                                  and m != "__init__"],
            "specialists": specialist_registry()}


def record_audio_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None
                         ) -> dict[str, Any]:
    """True-label department learning, fail-open.

    ``status`` carries the honest label when it is not plain
    success/failure: ``errored`` (ran and failed), ``denied``
    (access-path blocked, department untested), ``stale``
    (abandoned/cancelled — silence is failure), ``permission``
    (allowed, no work yet — never success)."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}



def backend_status() -> dict[str, Any]:
    """The standalone report, verbatim — present only when the
    binary is on PATH / module imports / token is set."""
    from .standalone import audio_status
    status = audio_status()
    return {"ok": bool(status.get("ok")),
            "core_ready": bool(status.get("core_ready")),
            "backends": status.get("backends"),
            "missing": status.get("missing") or [],
            "engines": status.get("engines"),
            "caps": status.get("caps"),
            "note": status.get("note")}


def _dept_checks(check: Any) -> None:
    import math

    from .caps import effective_caps
    from .dsp import gain_db, normalize_peak, resample
    from .edit import EFFECTS_NAMES
    from .pipeline import PipelineConfig
    from .standalone import audio_status

    status = audio_status()
    check("core ready on stdlib alone",
          status["core_ready"] is True
          and "ffmpeg" in status["backends"])
    check("caps default unlimited",
          all(v["unlimited"] or v["value"] == "site_default"
              or "slider" in k
              for k, v in effective_caps().items()))
    check("normalize_peak finite + bounded",
          max(abs(s) for s in normalize_peak([0.1, -0.5, 0.25]))
          <= 0.89 + 1e-9)
    check("NaN gain does not poison buffer",
          list(gain_db([0.5, -0.5], 8000, db=float("nan")))
          == [0.5, -0.5])
    check("inf sample does not zero the buffer",
          any(s != 0 for s in
              normalize_peak([float("inf"), 0.5])))
    try:
        resample([0.1, 0.2], 0, 8000)
        check("resample rejects invalid rate", False, "no raise")
    except ValueError:
        check("resample rejects invalid rate", True)
    check("resample valid rate changes length",
          len(resample([0.0] * 800, 8000, 16000)) > 800)
    check("fx surface present", len(EFFECTS_NAMES) >= 5,
          str(EFFECTS_NAMES[:5]))
    cfg = PipelineConfig.from_dict({"master": False,
                                    "target_lufs": -14})
    check("pipeline config round-trip",
          cfg.master is False and cfg.target_lufs == -14.0)
    check("gain math", math.isclose(
        list(gain_db([0.5], 8000, db=6.0206))[0], 1.0, abs_tol=0.01))


def _dept_workload(i: int) -> float:
    import math

    from .dsp import gain_db, normalize_peak
    samples = [math.sin(2 * math.pi * (220 + i) * n / 8000)
               for n in range(4000)]
    out = normalize_peak(gain_db(samples, 8000, db=3.0))
    import hashlib
    blob = (f"audio-{i}".encode()) * 8192
    for _ in range(60):
        blob = hashlib.sha256(blob).digest() * 4096
    return round(sum(abs(s) for s in out), 4) + len(blob)


def demo() -> dict[str, Any]:
    import math

    from .dsp import normalize_peak
    from .standalone import audio_status
    samples = [0.5 * math.sin(n / 10) for n in range(800)]
    out = normalize_peak(samples)
    status = audio_status()
    return {"ok": bool(out), "peak": round(max(abs(s) for s in out), 3),
            "core_ready": status["core_ready"],
            "missing_backends": status["missing"],
            "dsp_effects": len(status["engines"]["dsp_effects"])}


def qa_self_check() -> dict[str, Any]:
    """Hermetic department proof.  No network, no credentials."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": str(detail)[:300]})

    try:
        _dept_checks(check)
    except Exception as exc:  # noqa: BLE001 - QA failure is data
        check("department checks completed", False,
              f"{type(exc).__name__}: {exc}")
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered", not matrix["modules_uncovered"],
          str(matrix["modules_uncovered"]))
    backends = backend_status()
    check("backend report honest (present/missing named)",
          isinstance(backends, dict) and "ok" in backends
          and "missing" in backends, str(backends.get("missing")))
    ok_all = all(c["ok"] for c in checks)
    record_audio_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix,
            "backends": backends}


def parallel_proof() -> dict[str, Any]:
    """Owner lane never waits behind background; per-key FIFO;
    failure isolation — on the one shared lane executor."""
    from ..core.lanes import (BACKGROUND, INTERACTIVE,
                              PriorityLaneExecutor)
    started = time.perf_counter()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1, work_kind="io")
    try:
        slow = [executor.submit(time.sleep, 0.3,
                                priority=BACKGROUND)
                for _ in range(3)]
        t0 = time.perf_counter()
        owner = executor.submit(lambda: "owner",
                                priority=INTERACTIVE)
        owner_wait = time.perf_counter() - t0
        owner_result = owner.result(timeout=5)
        order: list[int] = []
        futs = [executor.submit(order.append, i, key="same-key")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        bad = executor.submit(
            lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        isolated = False
        try:
            bad.result(timeout=5)
        except RuntimeError:
            isolated = True
        for fut in slow:
            fut.result(timeout=5)
        ok = (owner_result == "owner" and owner_wait < 0.25
              and order == list(range(20)) and isolated)
    finally:
        executor.shutdown(wait=True)
    elapsed = time.perf_counter() - started
    record_audio_outcome("parallel_proof", ok,
                         latency_ms=elapsed * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": order == list(range(20)),
            "failure_isolated": isolated,
            "seconds": round(elapsed, 4)}


def speed_proof() -> dict[str, Any]:
    """Department workload: serial vs parallel lanes, measured."""
    from ..core.lanes import PriorityLaneExecutor
    items = list(range(24))
    t0 = time.perf_counter()
    serial = [_dept_workload(i) for i in items]
    serial_s = time.perf_counter() - t0
    executor = PriorityLaneExecutor(workers=8, interactive_reserve=1, work_kind="cpu")
    try:
        t0 = time.perf_counter()
        futs = [executor.submit(_dept_workload, i) for i in items]
        parallel = [f.result(timeout=30) for f in futs]
        parallel_s = time.perf_counter() - t0
    finally:
        executor.shutdown(wait=True)
    ok = serial == parallel and len(serial) == len(items)
    record_audio_outcome("speed_proof", ok,
                         latency_ms=parallel_s * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "items": len(items),
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s > 0 else None}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "backends": backend_status(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]],
            "backends_missing": qa["backends"].get("missing")}


def run_audio_department(action: str = "health") -> dict[str, Any]:
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status}
    fn = verbs.get((action or "health").strip().lower())
    if fn is None:
        return {"ok": False, "department": DEPARTMENT,
                "error": f"unknown action {action!r}",
                "actions": sorted(verbs)}
    return fn()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    data = run_audio_department(verb)
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
