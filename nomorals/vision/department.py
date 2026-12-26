"""The vision department: a complete corporation, one system.

Vision used to be a pile of good modules — native eyes, a seer, a
screenshot chain, fusion, a critique bridge — with no department
around them: no durable state, no metrics, no learning loop, no
parallel pipeline, no standalone proof, and one capability quietly
designed down for Termux. This module is the department that turns
those modules into a Hollywood/Google/Apple-grade operation:

- **Specialist registry** — named sub-departments (intake, native
  eyes, document/OCR, grounding, model seer, capture, fusion/
  critique, QA, learning/evolution, operations), each declaring its
  capabilities, backend strategy chain and entry point. The registry
  is the department's org chart and dispatch table.
- **Pipeline** — :class:`VisionPipeline` runs work on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): independent
  images in parallel, per-key FIFO ordering (one conversation/session
  never overlaps itself), a reserved owner-interactive lane that
  background batches can never starve, aging so background work is
  delayed under load but never starved forever, and backpressure
  instead of unbounded queues. No serial queue anywhere.
- **State** — durable store (:mod:`nomorals.vision.store`): outcome
  ledger, analysis cache, backend stats, schema + migration,
  automatic recovery.
- **Learning/evolution** — every success AND failure recorded
  (:mod:`nomorals.vision.learning`, local ledger + shared
  department-learning contract when present); strategy chains adapt
  their ordering from that evidence.
- **Recovery/supervision** — per-backend circuit breakers, retry with
  backoff on transient failures, fallback chains, stage timeouts,
  health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/latency metrics, cache stats, audit ledger, status.
- **Profile-aware sizing, capability invariants** — lane widths and
  timeouts come from the runtime tune
  (``core/profile.py`` + ``core/runtune.py`` sizing envelope) and
  adapt to the machine; the capability set is identical on every
  profile kind — Termux included. Scheduling adapts, capability
  never does; the owner can override any width without limit
  (``NM_VISION_WORKERS``, ``NM_VISION_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.vision.department
  doctor|capabilities|analyze FILE|stats|self-test|demo|speed-proof``
  (also runnable as a plain script path) exercises the whole
  department on synthetic images with no network, no key, no model.

Truly free posture: nothing here filters, gates or moralises what
the owner looks at; control mechanisms exist for owner sovereignty,
reliability and anti-hijack (untrusted-image-text marking lives in
the seer), never for content gatekeeping.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.vision"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "PROFILE_KINDS",
    "Specialist",
    "SPECIALISTS",
    "specialist_registry",
    "capability_matrix",
    "vision_sizing",
    "CircuitBreaker",
    "VisionPipeline",
    "get_pipeline",
    "analyze_many",
    "department_status",
    "doctor",
    "synthetic_image",
    "self_test",
    "speed_proof",
    "demo",
    "main",
]

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its install hint); a capability is never deleted
#: because the machine is small.
CAPABILITIES = (
    "metadata", "exif_forensics", "colors", "quality", "hashes",
    "pixel_compare", "template_locate", "face_detect", "qr_decode",
    "ocr", "document_layout", "screen_marks", "describe",
    "read_text", "locate", "extract", "screen_reader",
    "capture_screen", "capture_browser", "fusion", "critique",
    "batch_pipeline", "learning", "metrics", "doctor",
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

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


#: The org chart. Every capability in CAPABILITIES is owned by
#: exactly the specialists listed here; the QA self-test verifies it.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "intake", "intake",
        ("metadata", "extract"),
        ("header-parse", "pillow"),
        "nomorals.vision.native.header_metadata",
        "Image intake: format/dimension/sha256 from headers, size "
        "guards, source resolution, dedup by content hash."),
    Specialist(
        "native-eyes", "native",
        ("exif_forensics", "colors", "quality", "hashes",
         "pixel_compare"),
        ("pillow", "numpy"),
        "nomorals.vision.native.analyze",
        "Model-free eyes: EXIF forensics, palette, sharpness/entropy, "
        "perceptual hashes, deterministic pixel diff — parallel "
        "specialist stages, cache-backed."),
    Specialist(
        "document-ocr", "document",
        ("ocr", "document_layout", "read_text"),
        ("tesseract", "vision-model"),
        "nomorals.vision.native.ocr_text",
        "Verbatim transcription and document layout (blocks/lines/"
        "words + coordinates), native-first with model fallback."),
    Specialist(
        "grounding", "grounding",
        ("template_locate", "face_detect", "qr_decode",
         "screen_marks", "locate"),
        ("numpy-ncc", "opencv-haar", "pyzbar", "opencv-qr",
         "vision-model"),
        "nomorals.vision.native.template_locate",
        "Where things are: template matching, face detection, QR/"
        "barcode decode, Set-of-Mark screen parsing, word locate."),
    Specialist(
        "model-seer", "model",
        ("describe", "screen_reader"),
        ("router-vision", "local-gguf"),
        "nomorals.vision.seer.Seer",
        "Vision model as sensor: describe/Q&A/screen-reading, retry "
        "with backoff, local-model fallback, untrusted-text marking."),
    Specialist(
        "capture", "capture",
        ("capture_screen", "capture_browser"),
        ("browser-session", "headless-chromium", "headless-firefox",
         "termux-screenshot", "mss", "screencapture", "imagegrab",
         "grim", "scrot", "maim"),
        "nomorals.vision.screenshot.capture_screenshot",
        "Screenshot acquisition on every host — browser session, "
        "headless browser binaries, Termux/Android screen capture, "
        "desktop strategy chain. Same capability on every profile."),
    Specialist(
        "fusion-critique", "fusion",
        ("fusion", "critique"),
        ("native-facts", "vision-model"),
        "nomorals.vision.fusion.fuse_image_text",
        "Joint image+text reasoning with claim grounding, and the "
        "critique bridge turning sensor readings into verdicts."),
    Specialist(
        "pipeline", "operations",
        ("batch_pipeline",),
        ("priority-lanes",),
        "nomorals.vision.department.VisionPipeline",
        "Parallel batch pipeline: per-key FIFO, reserved owner lane, "
        "aging, backpressure, dedup cache, stage timeouts."),
    Specialist(
        "learning-evolution", "learning",
        ("learning", "metrics"),
        ("local-ledger", "department-learning"),
        "nomorals.vision.learning.record_vision_outcome",
        "Outcome ledger (success and failure), failure digest, "
        "backend-order adaptation, metrics/observability."),
    Specialist(
        "quality-assurance", "qa",
        ("doctor",),
        ("self-test", "speed-proof"),
        "nomorals.vision.department.doctor",
        "Doctor/health, synthetic-image self-test, speed/starvation "
        "proof — demonstrably operable standalone."),
    Specialist(
        "parity-query", "operations",
        ("batch_pipeline",),
        ("validated-query",),
        "nomorals.vision.query.vision_query",
        "One validated parity surface: catalog/scoped reads + "
        "writes, endpoint/CLI/brain/plain-words delegation."),
)


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability ownership map."""
    owners: dict[str, list[str]] = {}
    for spec in SPECIALISTS:
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": "vision",
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
    }


# -- profile-aware sizing (capability invariant) --------------------------


_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

#: Reference (cpu, RAM MB) per profile kind for honest kind sizing.
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def vision_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for vision from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_VISION_WORKERS`` / ``NM_VISION_OWNER_RESERVE``) win without
    limit. The capability set returned alongside is the invariant —
    the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    # Cached per kind + owner pins: sizing is consulted on hot paths
    # (every analyze) and must never become the slow queue itself.
    cache_key = (kind, os.environ.get("NM_VISION_WORKERS", ""),
                 os.environ.get("NM_VISION_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import (ENVELOPES, EnvironmentProfile,
                                    LiveSignals)
        from ..core.runtune import build_tune

        if kind in PROFILE_KINDS:
            # Reference hardware per kind: sizing for the kind
            # itself, not for whatever machine runs this probe
            # (a workstation probing "embedded" must see embedded
            # widths — and embedded still gets every capability).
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
    except Exception as exc:  # noqa: BLE001 - sizing must never break
        _log.debug("vision sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                   "tool_batch_width": 8, "background_width": 4,
                   "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_VISION_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_VISION_OWNER_RESERVE") or "").strip()
    if env_reserve:
        try:
            reserve = max(0, int(env_reserve))
        except ValueError:
            pass
    result = {
        "profile_kind": kind,
        "workers": workers,
        "owner_reserve": reserve,
        "batch_width": int(sizing.get("tool_batch_width") or workers),
        "background_width": int(sizing.get("background_width") or 2),
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability never "
                "does — identical capability set on every profile, "
                "owner override unlimited",
    }
    if kind in PROFILE_KINDS:
        _SIZING_CACHE[cache_key] = dict(result)
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant.

    Every kind (termux first, deliberately) carries the full
    capability set; only the scheduling widths differ. If this ever
    shows a missing capability on a small profile, that is a
    design-down bug, and the self-test fails on it.
    """
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = vision_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES)}


# -- recovery: circuit breaker ---------------------------------------------


class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead backend), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force it
    closed via :meth:`reset`, and it never removes a capability —
    the fallback chain carries the work meanwhile.
    """

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
        """Create a breaker for backend ``name``."""
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_s = max(0.0, float(reset_s))
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._state = "closed"

    def allow(self) -> bool:
        """True when a call may proceed (closed or half-open probe)."""
        with self._lock:
            if self._state == "open":
                if time.monotonic() - self._opened_at >= self.reset_s:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        """Close the breaker and clear the failure streak."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        """Count a failure; open the breaker at the threshold."""
        with self._lock:
            self._failures += 1
            if (self._state == "half-open"
                    or self._failures >= self.failure_threshold):
                self._state = "open"
                self._opened_at = time.monotonic()
                _log.warning("vision circuit breaker open: %s "
                             "(%d consecutive failures)",
                             self.name, self._failures)

    def reset(self) -> None:
        """Owner override: force the breaker closed immediately."""
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def status(self) -> dict[str, Any]:
        """Breaker status for the doctor/metrics surface."""
        with self._lock:
            return {"backend": self.name, "state": self._state,
                    "consecutive_failures": self._failures,
                    "failure_threshold": self.failure_threshold,
                    "reset_s": self.reset_s}


# -- the pipeline ------------------------------------------------------------


class VisionPipeline:
    """Parallel vision pipeline on priority lanes.

    - Independent images run concurrently (width from the runtime
      tune); identical images dedup through the analysis cache.
    - ``key`` gives per-key FIFO ordering (one conversation/session
      never overlaps itself); different keys never wait on each other.
    - ``owner=True`` rides the reserved interactive lane: background
      batches cannot starve the owner, however deep their backlog.
    - Aging + backpressure come from the lane executor; stage
      timeouts, retry/backoff and circuit breakers are supervised
      here. Every outcome feeds the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = vision_sizing(profile_kind)
        self.sizing = sizing
        self.workers = workers if workers is not None else sizing["workers"]
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-vision", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    # -- supervision ------------------------------------------------------

    def breaker(self, backend: str) -> CircuitBreaker:
        """The circuit breaker supervising ``backend`` (lazy)."""
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def _run_stage(self, stage: str, backend: str,
                   fn: Callable[[], Any], *,
                   retries: int = 0) -> Any:
        """Run one stage with breaker, retry/backoff, outcome record."""
        from .learning import record_vision_outcome

        breaker = self.breaker(backend)
        attempt = 0
        while True:
            if not breaker.allow():
                record_vision_outcome(
                    stage, False, backend=backend,
                    detail="circuit breaker open; fallback carries")
                raise RuntimeError(
                    f"vision backend {backend} circuit open")
            started = time.perf_counter()
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - recorded, re-raised
                latency = (time.perf_counter() - started) * 1000.0
                breaker.record_failure()
                record_vision_outcome(
                    stage, False, backend=backend, latency_ms=latency,
                    detail=f"{type(exc).__name__}: {exc}"[:300])
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    delay = min(2.0, 0.25 * (2 ** (attempt - 1)))
                    _log.warning("vision stage %s transient failure "
                                 "(%s); retry %d in %.2fs",
                                 stage, exc, attempt, delay)
                    time.sleep(delay)
                    continue
                raise
            latency = (time.perf_counter() - started) * 1000.0
            breaker.record_success()
            record_vision_outcome(stage, True, backend=backend,
                                  latency_ms=latency)
            return result

    # -- work --------------------------------------------------------------

    def analyze_one(self, data: bytes, *, profile_kind: str = "",
                    use_cache: bool = True,
                    parallel: bool = True) -> dict[str, Any]:
        """Native-analyze one image (cache → parallel specialists).

        ``parallel=False`` is for batch work: the batch lanes supply
        the parallelism, and nested stage pools would only thrash.
        One level of parallelism at a time, sized by the tune.
        """
        from . import native
        from .store import get_store

        sha = hashlib.sha256(data).hexdigest()
        if use_cache:
            cached = get_store().cache_get(sha)
            if cached is not None:
                return {**cached, "cached": True, "sha256": sha}
        report = self._run_stage(
            "pipeline.analyze", "native",
            lambda: native.analyze(data, profile_kind=profile_kind,
                                   parallel=parallel))
        if use_cache:
            get_store().cache_put(sha, report)
        return {**report, "cached": False, "sha256": sha}

    def analyze_many(self, images: Sequence[bytes], *,
                     keys: Sequence[str | None] | None = None,
                     owner: bool = False,
                     profile_kind: str = "",
                     timeout_s: float | None = None
                     ) -> list[dict[str, Any]]:
        """Analyze a batch in parallel; results in input order.

        Per-key FIFO when ``keys`` given; ``owner=True`` rides the
        reserved interactive lane. A failing image yields an
        ``{"ok": False, ...}`` entry — one bad image never sinks the
        batch (failure isolation), and its failure is recorded.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE

        # Non-owner work rides BACKGROUND: the lane reserve only
        # binds background, so this is what guarantees the owner
        # lane a free worker however deep the batch backlog is.
        # Aging keeps background from starving in return.
        priority = INTERACTIVE if owner else BACKGROUND
        futures = []
        for index, data in enumerate(images):
            key = keys[index] if keys and index < len(keys) else None
            futures.append(self._lanes.submit(
                self._analyze_guarded, data, profile_kind,
                priority=priority, key=key))
        timeout = timeout_s if timeout_s is not None else (
            self.stage_timeout_s * max(1, len(images)))
        results: list[dict[str, Any]] = []
        for future in futures:
            try:
                results.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - timeout/backpressure
                results.append({"ok": False,
                                "error": f"{type(exc).__name__}: {exc}"})
        return results

    def _analyze_guarded(self, data: bytes,
                         profile_kind: str) -> dict[str, Any]:
        """analyze_one with failure isolation for batch work."""
        try:
            return {"ok": True,
                    **self.analyze_one(data, profile_kind=profile_kind,
                                       parallel=False)}
        except Exception as exc:  # noqa: BLE001 - isolated per image
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "sha256": hashlib.sha256(data).hexdigest()}

    def describe_many(self, images: Sequence[bytes], question: str = "",
                      *, describe_fn: Callable[[bytes, str], str] | None = None,
                      keys: Sequence[str | None] | None = None,
                      owner: bool = False) -> list[dict[str, Any]]:
        """Describe a batch in parallel (model seer or injected fn).

        Model calls are the slow lane of vision; running a batch
        serially is exactly the queue this department exists to kill.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE

        if describe_fn is None:
            from .seer import see_bytes

            describe_fn = see_bytes
        priority = INTERACTIVE if owner else BACKGROUND

        def _one(data: bytes) -> dict[str, Any]:
            """Describe one image with failure isolation."""
            try:
                text = self._run_stage(
                    "pipeline.describe", "model-seer",
                    lambda: describe_fn(data, question), retries=2)
                return {"ok": True, "description": text,
                        "sha256": hashlib.sha256(data).hexdigest()}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False,
                        "error": f"{type(exc).__name__}: {exc}",
                        "sha256": hashlib.sha256(data).hexdigest()}

        futures = [
            self._lanes.submit(
                _one, data, priority=priority,
                key=keys[i] if keys and i < len(keys) else None)
            for i, data in enumerate(images)
        ]
        return [f.result(timeout=self.stage_timeout_s
                         * max(1, len(images))) for f in futures]

    def submit(self, fn: Callable[..., Any], *args: Any,
               owner: bool = False, key: str | None = None,
               **kwargs: Any) -> Any:
        """Submit arbitrary vision work to the lanes (returns Future).

        Non-owner work is BACKGROUND priority so the reserved owner
        lane always has a worker; aging prevents starvation.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE

        return self._lanes.submit(
            fn, *args, priority=INTERACTIVE if owner else BACKGROUND,
            key=key, **kwargs)

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker status + sizing (metrics surface)."""
        return {"sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "circuit_breakers": [b.status()
                                     for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown(wait=True)

    def __enter__(self) -> "VisionPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


def _is_transient(exc: Exception) -> bool:
    """True for retry-worthy failures (timeouts, 429/5xx, drops)."""
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in msg for marker in (
        "429", "rate limit", "timeout", "timed out", "temporarily",
        "connection", "network", "unreachable", "502", "503", "504",
        "service unavailable", "bad gateway"))


_pipeline: VisionPipeline | None = None
_pipeline_lock = threading.Lock()


def get_pipeline() -> VisionPipeline:
    """Process-wide department pipeline (lazy, tune-sized)."""
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None or _pipeline._closed:
            _pipeline = VisionPipeline()
        return _pipeline


def analyze_many(images: Sequence[bytes], **kwargs: Any
                 ) -> list[dict[str, Any]]:
    """Batch-analyze via the shared pipeline (see VisionPipeline)."""
    return get_pipeline().analyze_many(images, **kwargs)


# -- status / doctor ---------------------------------------------------------


def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, store, learning."""
    from .learning import vision_learning_stats
    from .store import get_store

    status: dict[str, Any] = {
        "department": "vision",
        "registry": specialist_registry(),
        "sizing": vision_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "store": get_store().health(),
        "metrics": get_store().metrics(),
        "learning": vision_learning_stats(),
    }
    try:
        from . import native

        status["native_capabilities"] = native.capabilities()
    except Exception as exc:  # noqa: BLE001
        status["native_capabilities"] = {"error": str(exc)}
    try:
        from .screenshot import capture_capabilities

        status["capture"] = capture_capabilities()
    except Exception as exc:  # noqa: BLE001
        status["capture"] = {"error": str(exc)}
    return status


def doctor() -> dict[str, Any]:
    """Department doctor: health checks with honest verdicts.

    Checks the store, capability invariant (Termux included),
    specialist coverage, native backends, capture chain and the
    learning loop. ``ok`` is False only when something the
    department itself owns is broken — a missing optional backend
    (tesseract, OpenCV) is reported with its install hint, not
    counted as department failure.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        """Record one doctor check verdict."""
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    registry = specialist_registry()
    check("specialist-coverage", not registry["unowned_capabilities"],
          f"{len(SPECIALISTS)} specialists own "
          f"{len(CAPABILITIES)} capabilities")
    matrix = capability_matrix()
    check("capability-invariant", matrix["capability_invariant_holds"],
          "identical capability set on "
          + ", ".join(PROFILE_KINDS))
    termux = matrix["profiles"]["termux"]
    check("termux-full-capability",
          termux["capabilities"] == list(CAPABILITIES),
          f"termux workers={termux['workers']} "
          f"owner_reserve={termux['owner_reserve']} (scheduling "
          "adapts, capability does not)")
    from .store import get_store

    health = get_store().health()
    check("store", health["status"] == "ok",
          f"durable={health['durable']} schema="
          f"{health['schema_version']} recovery={health['recovery']}")
    from .learning import vision_learning_stats

    learning = vision_learning_stats()
    check("learning-loop", "local" in learning,
          f"shared contract available="
          f"{learning.get('shared_available')}; local ledger "
          f"outcomes={(learning.get('local') or {}).get('outcomes_total')}")
    try:
        from . import native

        caps = native.capabilities()
        backends = caps.get("backends") or {}
        check("native-backends", bool(backends.get("pillow")),
              f"backends={backends}")
    except Exception as exc:  # noqa: BLE001
        check("native-backends", False, str(exc))
    try:
        from .screenshot import capture_capabilities

        capture = capture_capabilities()
        check("capture-chain", bool(capture.get("strategy_chain")),
              f"chain={capture.get('strategy_chain')} "
              f"available={capture.get('available_backends')}")
    except Exception as exc:  # noqa: BLE001
        check("capture-chain", False, str(exc))
    return {"department": "vision",
            "ok": all(c["ok"] for c in checks),
            "checks": checks,
            "sizing": vision_sizing()}


# -- synthetic fixtures, self-test, speed proof, demo ------------------------


def synthetic_image(seed: int = 0, size: tuple[int, int] = (320, 240)
                    ) -> bytes:
    """Deterministic synthetic PNG (scene + shapes + text-like bars).

    No fixtures, no network: the department proves itself on images
    it manufactures. Falls back to a hand-written PNG encoder when
    Pillow is absent, so the proof runs on any host.
    """
    try:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", size,
                        (20 + seed * 7 % 60, 30, 90 + seed * 11 % 80))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 40, 180, 120], fill=(30, 144, 255))
        draw.ellipse([200, 60, 290, 150], fill=(255, 200, 40))
        for row in range(5):
            y = 160 + row * 14
            draw.rectangle([40, y, 40 + 120 + (seed * 13 + row * 29) % 140,
                            y + 7], fill=(240, 240, 240))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except ImportError:
        return _minimal_png(size, seed)


def _minimal_png(size: tuple[int, int], seed: int) -> bytes:
    """Hand-written solid PNG (stdlib zlib) — Pillow-free fallback."""
    import struct
    import zlib

    width, height = size
    raw = b"".join(
        b"\x00" + bytes((seed % 256, 80, 160)) * width
        for _ in range(height))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        """One PNG chunk with CRC."""
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload)
                              & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises intake, native analyze (parallel stages), cache dedup,
    batch pipeline, capability invariant, learning record + stats,
    and the doctor. Returns per-check verdicts; never raises.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    try:
        from . import native

        img = synthetic_image(1)
        meta = native.header_metadata(img)
        check("intake-metadata",
              meta.get("format") == "png" and meta.get("width") == 320,
              str({k: meta.get(k) for k in ("format", "width",
                                            "height")}))
        with VisionPipeline(workers=4, owner_reserve=1) as pipe:
            report = pipe.analyze_one(img)
            check("native-analyze",
                  bool((report.get("colors") or {}).get("available", True))
                  and bool(report.get("hashes")),
                  f"cached={report.get('cached')}")
            again = pipe.analyze_one(img)
            check("cache-dedup", again.get("cached") is True,
                  "second sight of same image is a cache hit")
            batch = pipe.analyze_many(
                [synthetic_image(i) for i in range(8)],
                keys=[f"chat-{i % 3}" for i in range(8)])
            check("batch-pipeline",
                  len(batch) == 8 and all(r.get("ok") for r in batch),
                  f"{sum(1 for r in batch if r.get('ok'))}/8 ok")
            bad = pipe.analyze_many([b"not an image", synthetic_image(9)])
            check("failure-isolation",
                  bad[0].get("ok") is False and bad[1].get("ok") is True,
                  "one bad image does not sink the batch")
        matrix = capability_matrix()
        check("capability-invariant",
              matrix["capability_invariant_holds"]
              and matrix["profiles"]["termux"]["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        from .learning import record_vision_outcome, vision_learning_stats

        landed = record_vision_outcome("self_test", True,
                                       detail="standalone proof")
        stats = vision_learning_stats()
        check("learning-loop",
              bool(landed.get("local") or landed.get("shared"))
              and (stats.get("local") or {}).get("outcomes_total", 0) > 0,
              f"shared_available={stats.get('shared_available')}")
        doc = doctor()
        check("doctor", doc["ok"],
              "; ".join(c["check"] for c in doc["checks"] if not c["ok"])
              or "all checks ok")
    except Exception as exc:  # noqa: BLE001 - QA reports, never crashes
        check("self-test-completed", False,
              f"{type(exc).__name__}: {exc}")
    return {"department": "vision", "standalone": True,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(images: int = 24, *, workers: int = 8) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    1. Serial baseline: analyze ``images`` synthetics one by one
       (cache bypassed via unique seeds).
    2. Lane batch: same count, fresh seeds, parallel pipeline.
    3. Owner lane under saturation: flood background lanes with slow
       work, then time an owner-interactive job — it must not wait
       behind the backlog.
    """
    from . import native

    count = max(4, int(images))
    serial_images = [synthetic_image(1000 + i, size=(800, 600))
                     for i in range(count)]
    started = time.perf_counter()
    for data in serial_images:
        native.analyze(data)
    serial_s = time.perf_counter() - started

    lane_images = [synthetic_image(2000 + i, size=(800, 600))
                   for i in range(count)]
    with VisionPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = pipe.analyze_many(lane_images)
        lane_s = time.perf_counter() - started
        # Saturate background, then measure the owner lane.
        blockers = [pipe.submit(lambda: time.sleep(0.6), owner=False)
                    for _ in range(workers * 2)]
        time.sleep(0.05)  # let background occupy its lanes
        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    return {
        "images": count, "workers": workers,
        "serial_s": round(serial_s, 3), "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial and the owner lane "
                    "does not queue behind background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture, not capability, "
                         "is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one analyzed synthetic image."""
    from . import native

    report = native.analyze(synthetic_image(7))
    return {"doctor_ok": doctor()["ok"],
            "self_test": self_test(),
            "sample_analysis": {
                "metadata": report.get("metadata"),
                "colors": (report.get("colors") or {}).get("dominant"),
                "hashes": report.get("hashes"),
                "faces_available": (report.get("faces") or {}).get(
                    "available"),
                "qr_available": (report.get("qr") or {}).get("available"),
            }}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/analyze/…)."""
    parser = argparse.ArgumentParser(
        prog="nm vision department",
        description="Vision department: doctor, capabilities, "
                    "analyze, stats, self-test, demo, speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "analyze", "stats",
                 "self-test", "demo", "speed-proof", "status"])
    parser.add_argument("file", nargs="?", default="",
                        help="image file for analyze")
    parser.add_argument("--images", type=int, default=24,
                        help="image count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": vision_sizing()}
    elif args.action == "analyze":
        if not args.file:
            parser.error("analyze needs an image file")
        data = Path(args.file).read_bytes()
        with VisionPipeline() as pipe:
            payload = pipe.analyze_one(data)
    elif args.action == "stats":
        from .learning import vision_learning_stats
        from .store import get_store

        payload = {"metrics": get_store().metrics(),
                   "learning": vision_learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.images)
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
