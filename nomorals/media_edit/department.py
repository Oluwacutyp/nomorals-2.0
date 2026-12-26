"""Media Edit department: a complete corporation, one system.

Specialists (every module in ``nomorals.media_edit``, including
subpackages) are registered below with the capability each owns.
This module is the department around them: specialist registry,
capability matrix, honest backend/state report, true-label learning
through ``nomorals.core.department_learning`` (success, failure,
denied access-paths and stale work recorded as what they are —
wired into the department's real surfaces, see README), health /
QA / speed / parallel-lane proofs, and a standalone CLI
(``python -m nomorals.media_edit.department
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
    "record_media_edit_outcome", "learning_stats", "backend_status",
    "department_status", "health", "qa_self_check", "speed_proof",
    "parallel_proof", "demo", "run_media_edit_department", "main",
    "metrics", "doctor", "media_edit_sizing",
]

DEPARTMENT = "media_edit"
SCHEMA = "media_edit-department/1"
MODULES = ('__init__', '_model_cache', 'avatar', 'captions', 'chat', 'clothes', 'comfy', 'cv_ops', 'cv_video', 'edittext', 'faceswap', 'faceswap_guard', 'generate', 'images', 'intent', 'jobs', 'layers', 'limits', 'models', 'productclip', 'productshot', 'segment', 'standalone', 'studio', 'transcript_edit', 'upscale', 'video_models', 'videos', 'department', 'query', '__main__')
CAPABILITIES = ('images', 'videos', 'cv_ops', 'cv_video', 'studio', 'layers', 'intent', 'jobs', 'generate', 'avatar', 'captions', 'transcript_edit', 'segment', 'upscale', 'faceswap', 'clothes', 'edittext', 'product', 'comfy', 'models', 'limits', 'chat', 'standalone_status', 'learning', 'health_qa', 'speed_proof', 'parallel_lanes', 'backend_honesty', 'parity_query')


def _spec(name: str, unit: str, caps: tuple[str, ...],
          entrypoint: str, description: str) -> dict[str, Any]:
    return {"name": name, "unit": unit, "capabilities": caps,
            "entrypoint": entrypoint, "description": description}


SPECIALISTS = (
    _spec('-model-cache', '_model_cache', ('models',),
          'nomorals.media_edit._model_cache', 'Shared model-file cache for the heavy vision stack.'),
    _spec('avatar', 'avatar', ('avatar',),
          'nomorals.media_edit.avatar', 'Talking-head avatar pipeline: photo + audio → lip-synced video.'),
    _spec('captions', 'captions', ('captions',),
          'nomorals.media_edit.captions', 'Caption pipeline: faster-whisper (word timestamps) → .ass → FFmpeg burn-in.'),
    _spec('chat', 'chat', ('chat',),
          'nomorals.media_edit.chat', '/imgedit — the chat front door over the media-edit op library.'),
    _spec('clothes', 'clothes', ('clothes',),
          'nomorals.media_edit.clothes', 'AI clothes changer — a photo + a prompt -> an edited photo back.'),
    _spec('comfy', 'comfy', ('comfy',),
          'nomorals.media_edit.comfy', 'ComfyUI backend for generative image work.'),
    _spec('cv-ops', 'cv_ops', ('cv_ops',),
          'nomorals.media_edit.cv_ops', 'Advanced image ops with multi-backend auto-selection.'),
    _spec('cv-video', 'cv_video', ('cv_video',),
          'nomorals.media_edit.cv_video', 'Frame-level video processing with multi-backend support.'),
    _spec('edittext', 'edittext', ('edittext',),
          'nomorals.media_edit.edittext', 'Text replacement in photos: detect text -> inpaint it out -> render new text.'),
    _spec('faceswap', 'faceswap', ('faceswap',),
          'nomorals.media_edit.faceswap', 'Face swap via INSwapper (insightface ONNX) + GFPGAN restoration.'),
    _spec('faceswap-guard', 'faceswap_guard', ('faceswap',),
          'nomorals.media_edit.faceswap_guard', 'Guarded face swap: consent + identity lock + watermark, local only.'),
    _spec('generate', 'generate', ('generate',),
          'nomorals.media_edit.generate', 'Pluggable generative (AI) image-edit backends for the studio.'),
    _spec('images', 'images', ('images',),
          'nomorals.media_edit.images', 'God-tier image editing engine: Pillow-backed, pure composable ops.'),
    _spec('intent', 'intent', ('intent',),
          'nomorals.media_edit.intent', 'Deterministic natural-language intent parsing for media editing.'),
    _spec('jobs', 'jobs', ('jobs',),
          'nomorals.media_edit.jobs', 'Background job model for media editing — parallel lanes, no starving.'),
    _spec('layers', 'layers', ('layers',),
          'nomorals.media_edit.layers', 'Photoshop-style layer stack for the media editor.'),
    _spec('limits', 'limits', ('limits',),
          'nomorals.media_edit.limits', 'Configurable limits for media_edit — no hard caps.'),
    _spec('models', 'models', ('models',),
          'nomorals.media_edit.models', 'License-aware image model router (build-map #22).'),
    _spec('productclip', 'productclip', ('product',),
          'nomorals.media_edit.productclip', 'Product-clip flow: one product photo → a 6 s vertical promo video.'),
    _spec('productshot', 'productshot', ('product',),
          'nomorals.media_edit.productshot', 'Product-shot pipeline + photo-to-SKU library (business-operator Devon).'),
    _spec('segment', 'segment', ('segment',),
          'nomorals.media_edit.segment', 'Background removal via rembg — the dedicated segmentation module.'),
    _spec('standalone', 'standalone', ('standalone_status',),
          'nomorals.media_edit.standalone', 'Standalone status for media_edit: what this box can actually run.'),
    _spec('studio', 'studio', ('studio',),
          'nomorals.media_edit.studio', 'EditStudio: professional non-destructive media editing sessions.'),
    _spec('transcript-edit', 'transcript_edit', ('transcript_edit',),
          'nomorals.media_edit.transcript_edit', 'Transcript-first video editing ("cut the umms") — the Descript pattern.'),
    _spec('upscale', 'upscale', ('upscale',),
          'nomorals.media_edit.upscale', 'Real super-resolution upscaling: Real-ESRGAN + SUPIR rescue mode.'),
    _spec('video-models', 'video_models', ('models',),
          'nomorals.media_edit.video_models', 'Local text-to-video model router (build-map #26).'),
    _spec('videos', 'videos', ('videos',),
          'nomorals.media_edit.videos', 'ffmpeg-backed video editing engine.'),
    _spec('parity-query', 'query', ('parity_query',),
          'nomorals.media_edit.query.media_edit_query', 'One validated parity surface: catalog counts create nothing, caller ops/instructions tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec("department", "department",
          ("learning", "health_qa", "speed_proof", "parallel_lanes",
           "backend_honesty"),
          "nomorals.media_edit.department.health",
          "Learning ledger, health/QA/speed/parallel proof, "
          "honest backend report."),
)

TOOL_SPEC = {
    "name": "media_edit_department",
    "description": "Media Edit department: status, health, QA, speed, "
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
                                  and m not in ("__init__", "__main__")],
            "specialists": specialist_registry()}


def record_media_edit_outcome(action: str, success: bool, *,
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
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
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



def backend_status(*, probe_generative: bool = True) -> dict[str, Any]:
    """The standalone report, verbatim — engines present/missing
    with the named fix; generative/avatar state as reported by
    their own backend probes, never invented."""
    from .jobs import resolve_job_workers
    from .standalone import media_edit_status
    status = media_edit_status(probe_generative=probe_generative)
    return {"ok": bool(status.get("ok")),
            "core": status.get("core"),
            "engines": status.get("engines"),
            "missing": status.get("missing") or [],
            "smart_crop": status.get("smart_crop"),
            "avatar": status.get("avatar"),
            "generative": status.get("generative"),
            "limits": status.get("limits"),
            "job_workers": resolve_job_workers(),
            "note": status.get("note")}


def _dept_checks(check: Any) -> None:
    from .images import OP_ALLOWLIST, MediaEditError, validate_ops
    from .jobs import JobManager, resolve_job_workers
    from .limits import limits_status

    check("op allowlist broad", len(OP_ALLOWLIST) >= 40,
          str(len(OP_ALLOWLIST)))
    check("valid chain validates",
          validate_ops([{"op": "resize", "width": 100,
                         "height": 50}])[0]["op"] == "resize")
    for bad in ([{"op": "resize", "width": -5, "height": 10}],
                [{"op": "blur", "radius": float("nan")}],
                [{"op": "nope"}]):
        try:
            validate_ops(bad)
            check(f"invalid chain rejected {bad}", False)
        except MediaEditError:
            check(f"invalid chain rejected {bad}", True)
    check("limits default unlimited",
          all(v.get("unlimited", True) or not v.get("set")
              for v in limits_status().values()
              if isinstance(v, dict)))
    check("job workers adaptive >=4, owner pin exact",
          resolve_job_workers() >= 4
          and resolve_job_workers(1) == 1
          and resolve_job_workers(32) == 32)
    mgr = JobManager(workers=4)
    ids = [mgr.submit("image", f"qa-{i}",
                      lambda p, i=i: {"output": str(i)})
           for i in range(8)]
    results = [mgr.wait(j, timeout=10) for j in ids]
    check("parallel jobs all done",
          all(r["status"] == "done" for r in results)
          and mgr.metrics()["terminal"]["done"] >= 8,
          str(mgr.metrics()))


def _dept_workload(i: int) -> int:
    from .images import validate_ops
    total = 0
    for _ in range(300):
        total += len(validate_ops(
            [{"op": "resize", "width": 100 + i, "height": 50},
             {"op": "blur", "radius": 2}]))
    import hashlib
    blob = (f"media-{i}-{total}".encode()) * 4096
    for _ in range(60):
        blob = hashlib.sha256(blob).digest() * 4096
    return total + len(blob)


from ..core.lanes import declare_work_kind as _declare_work_kind

_declare_work_kind(_dept_workload, "cpu")  # picklable, pure CPU
del _declare_work_kind


def demo() -> dict[str, Any]:
    from .images import OP_ALLOWLIST
    from .jobs import resolve_job_workers
    backends = backend_status()
    return {"ok": True, "ops": len(OP_ALLOWLIST),
            "core": backends["core"],
            "missing_engines": backends["missing"],
            "job_workers": resolve_job_workers()}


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
    record_media_edit_outcome(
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
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1,
                                    work_kind="unknown")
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
    record_media_edit_outcome("parallel_proof", ok,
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
    # _dept_workload is module-level picklable CPU work: declare cpu
    # so the proof measures the real off-lane route, not GIL threads.
    executor = PriorityLaneExecutor(workers=8, interactive_reserve=1,
                                    work_kind="cpu")
    try:
        t0 = time.perf_counter()
        futs = [executor.submit(_dept_workload, i) for i in items]
        parallel = [f.result(timeout=30) for f in futs]
        parallel_s = time.perf_counter() - t0
    finally:
        executor.shutdown(wait=True)
    ok = serial == parallel and len(serial) == len(items)
    record_media_edit_outcome("speed_proof", ok,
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


def metrics() -> dict[str, Any]:
    stats = learning_stats()
    return {"department": DEPARTMENT, "learning": stats.get("stats", {}),
            "evolution_targets": len(stats.get("evolution_targets", []))}


def media_edit_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Job lane widths adapt; capabilities never do. Owner pins
    win and are unlimited: ``NM_MEDIA_EDIT_JOB_WORKERS``."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    from .jobs import resolve_job_workers
    return {"workers": resolve_job_workers(), "owner_reserve": 1,
            "capability_invariant": True}


def doctor() -> dict[str, Any]:
    matrix = capability_matrix()
    ok = not matrix["uncovered"] and not matrix["modules_uncovered"]
    return {"ok": ok, "department": DEPARTMENT,
            "uncovered_capabilities": matrix["uncovered"],
            "modules_uncovered": matrix["modules_uncovered"],
            "specialists": len(SPECIALISTS),
            "modules": len(MODULES)}


def run_media_edit_department(action: str = "health",
                              args: str = "",
                              **kwargs: Any) -> dict[str, Any]:
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status,
             "metrics": metrics, "doctor": doctor}
    _act = (action or "health").strip().lower().replace("-", "_")
    if _act not in verbs or kwargs:
        from .query import MEDIA_EDIT_QUERY_ACTIONS, media_edit_query
        if _act in MEDIA_EDIT_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return media_edit_query(_act, **kwargs)
    fn = verbs.get(_act)
    if fn is None:
        return {"ok": False, "department": DEPARTMENT,
                "error_kind": "bad_input",
                "error": "unknown media_edit action",
                "actions": sorted(verbs)}
    return fn()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    data = run_media_edit_department(verb)
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
