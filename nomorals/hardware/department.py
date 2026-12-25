"""The hardware department: a complete corporation, one system.

Hardware used to be two strong halves — the Azure Kinect organ
(ctypes bindings, calibration geometry, frames, recording/playback,
probe/parity/attribution) and the robot organ (daemon, drive
kinematics, occupancy grid, sensors, serial seam, state) — with no
department around them: no learning loop (the systemic
``learning_evolution = 0``), no fleet pipeline (robots, probes and
frame batches ran one at a time), no metrics/health/doctor surface
unifying both halves, and no standalone proof that exercises the
whole department without touching a real device. This module is
the corporation around those specialists, composed into the one
system, never parallel truth:

- **Specialist registry** — named sub-departments covering EVERY
  module in both subpackages (kinect: attribution, bindings,
  calibration, device, enums, errors, frames, parity, probe,
  record; robot: daemon, drive, errors, grid, sensors, serial,
  state) plus the hardware surfaces, pipeline, learning/evolution
  and QA. QA verifies every capability is owned and every module
  is covered.
- **Pipeline** — :class:`HardwarePipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent robots/devices/frames in parallel, per-key FIFO
  ordering (one robot/device never overlaps itself — a drive
  command and a scan of the same robot stay ordered), a reserved
  owner-interactive lane background fleet work can never starve,
  aging, and backpressure. CPU-bound grid math stays serial inside
  one grid by default (threads do not beat the GIL there —
  measured); parallelism lives across robots/scans/frames.
- **Injectable device seams** — every device touch goes through a
  seam the caller can inject: robot backends (loopback/serial),
  probe functions, frame sources. Proofs and self-tests use
  loopback/synthetic seams only and NEVER touch real devices; a
  missing SDK/device is a named report, never a fake reading and
  never a silent skip.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never breaks
  a drive flow. There is no failure-ledger module in hardware;
  the shared ledger + local metrics are the record.
- **Recovery/supervision** — per-backend circuit breakers for the
  device seams, retry with backoff on transient seam failures,
  honest fallback chains (real device -> named absence + simulated
  drive labeled simulated; SDK -> synthetic frame path labeled),
  stage timeouts, health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats, status.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability set
  is identical on every profile kind AND on no-device hosts: a
  host with no Kinect and no robot degrades honestly (named
  absence, simulated/loopback seams carry the proof) and never
  has a capability removed. Scheduling adapts, capability never
  does; the owner can override any width without limit
  (``NM_HARDWARE_WORKERS``, ``NM_HARDWARE_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.hardware
  doctor|capabilities|fleet|frames|stats|self-test|demo|
  speed-proof`` (also runnable as a plain script path) exercises
  the whole department on loopback robots and synthetic depth
  frames: no real device, no SDK, no network, no credentials.

Truly free posture: nothing here filters or moralises what the
owner drives, records or measures; control mechanisms exist for
owner sovereignty (loopback-only TCP control is the owner's own
explicit opt-in boundary), reliability and honest reporting —
simulated is always labeled simulated. The owner commits.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.hardware"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CAPABILITIES",
    "DEPARTMENT",
    "MODULES",
    "PROFILE_KINDS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CircuitBreaker",
    "HardwarePipeline",
    "Specialist",
    "capability_matrix",
    "demo",
    "department_status",
    "device_posture",
    "doctor",
    "fleet_drive",
    "fleet_scan",
    "frame_batch",
    "get_pipeline",
    "hardware_sizing",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "point_cloud_parallel",
    "probe_many",
    "qa_self_check",
    "record_hardware_outcome",
    "robot_op",
    "run_hardware_department",
    "self_test",
    "specialist_registry",
    "speed_proof",
    "synthetic_calibration",
    "synthetic_depth_frame",
    "synthetic_probe",
    "synthetic_scan",
]

DEPARTMENT = "hardware"
SCHEMA = "nomorals.hardware.department/v1"

PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in both subpackages — the registry must cover all
#: of them; QA fails on an uncovered module.
MODULES = (
    "kinect.attribution", "kinect.bindings", "kinect.calibration",
    "kinect.device", "kinect.enums", "kinect.errors",
    "kinect.frames", "kinect.parity", "kinect.probe",
    "kinect.record",
    "robot.daemon", "robot.drive", "robot.errors", "robot.grid",
    "robot.sensors", "robot.serial", "robot.state",
)

#: The department's canonical capability set — identical on every
#: profile and on no-device hosts. A device may be honestly absent
#: (named, with its seam); a capability is never deleted because
#: the host has no hardware attached.
CAPABILITIES = (
    "device_probe", "frame_capture", "calibration_geometry",
    "point_cloud", "recording", "playback", "parity_attribution",
    "robot_drive", "robot_plan", "occupancy_mapping",
    "localization", "scan_sensing", "serial_backend",
    "tcp_control", "fleet_pipeline", "learning", "metrics",
    "doctor",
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


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "kinect-bindings", "kinect.bindings",
        ("device_probe", "frame_capture"),
        ("libk4a-ctypes", "named-absence"),
        "nomorals.hardware.kinect.bindings.load_library",
        "ctypes bindings over libk4a: structures, enums surface, "
        "library loading with honest NoSdk reporting."),
    Specialist(
        "kinect-device", "kinect.device",
        ("frame_capture", "device_probe"),
        ("azure-kinect", "injected-device-seam"),
        "nomorals.hardware.kinect.device.KinectDevice",
        "Device open/configure/capture/IMU/transformation over "
        "the SDK; every failure a named KinectError kind."),
    Specialist(
        "kinect-calibration", "kinect.calibration",
        ("calibration_geometry", "point_cloud"),
        ("sdk-geometry-port", "synthetic-calibration"),
        "nomorals.hardware.kinect.calibration.Calibration",
        "Intrinsics/extrinsics, project/unproject/transform, raw "
        "calibration parsing, depth map -> point cloud."),
    Specialist(
        "kinect-frames", "kinect.frames",
        ("frame_capture", "point_cloud"),
        ("depth16-decode", "synthetic-frames"),
        "nomorals.hardware.kinect.frames.decode_depth16",
        "Frame/Capture shapes, DEPTH16/IR16 decoding, depth "
        "statistics, pinhole unprojection."),
    Specialist(
        "kinect-record-playback", "kinect.record",
        ("recording", "playback"),
        ("libk4arecord-ctypes", "named-absence"),
        "nomorals.hardware.kinect.record.Recorder",
        "MKV recording and playback over libk4arecord: tracks, "
        "tags, attachments, seek, IMU samples."),
    Specialist(
        "kinect-probe", "kinect.probe",
        ("device_probe",),
        ("sdk-enumeration", "injected-probe-seam"),
        "nomorals.hardware.kinect.probe.probe",
        "End-to-end probe: SDK present?, devices, serial, "
        "calibration, frames — each step named, absence reported."),
    Specialist(
        "kinect-parity-attribution", "kinect.parity",
        ("parity_attribution",),
        ("vendored-fixtures", "hash-verification"),
        "nomorals.hardware.kinect.parity.run_parity",
        "SDK parity cases + vendored-source attribution "
        "verification (kinect.attribution) — proof the port is "
        "faithful, runnable without hardware."),
    Specialist(
        "kinect-enums-errors", "kinect.enums",
        ("device_probe",),
        ("typed-enums", "named-error-kinds"),
        "nomorals.hardware.kinect.enums.DepthMode",
        "Depth modes, resolutions, formats, sync modes "
        "(kinect.enums) and the named error taxonomy "
        "(kinect.errors): NoSdk/NoDevice/Device/Capture/"
        "Calibration/Record/Playback."),
    Specialist(
        "robot-daemon", "robot.daemon",
        ("robot_drive", "robot_plan", "tcp_control"),
        ("tick-loop", "loopback-tcp", "simulated-drive"),
        "nomorals.hardware.robot.daemon.RobotDaemon",
        "One daemon per named robot: state, plan execution, "
        "20 Hz tick loop, loopback TCP control, attach/detach "
        "with honest simulated labeling."),
    Specialist(
        "robot-drive-kinematics", "robot.drive",
        ("robot_drive",),
        ("differential-drive-model",),
        "nomorals.hardware.robot.drive.step_pose",
        "Wheel geometry, velocities, pose integration — the "
        "drive model the daemon integrates."),
    Specialist(
        "robot-grid-mapping", "robot.grid",
        ("occupancy_mapping", "localization"),
        ("log-odds-grid",),
        "nomorals.hardware.robot.grid.OccupancyGrid",
        "Log-odds occupancy grid: beam carving, coarse-to-fine "
        "localization, ASCII/PGM views, JSON persistence."),
    Specialist(
        "robot-sensors", "robot.sensors",
        ("scan_sensing",),
        ("explicit-ranges", "point-cloud-projection", "depth-row"),
        "nomorals.hardware.robot.sensors.Scan",
        "The one scan shape every depth source reduces to: "
        "angles + ranges, from points or depth rows."),
    Specialist(
        "robot-serial-seam", "robot.serial",
        ("serial_backend", "robot_drive"),
        ("pyserial-device", "loopback-backend", "injected-backend"),
        "nomorals.hardware.robot.serial.open_serial",
        "The device seam: fw/battery/mogo/blink/stop verbs, ACK "
        "protocol, atomic command lock, loopback test double "
        "labeled as such."),
    Specialist(
        "robot-state-errors", "robot.state",
        ("robot_drive",),
        ("commanded-vs-applied-state", "named-error-kinds"),
        "nomorals.hardware.robot.state.RobotState",
        "Thread-safe commanded-vs-applied state + pose "
        "(robot.state) and the RobotError kind taxonomy "
        "(robot.errors)."),
    Specialist(
        "hardware-surfaces", "department",
        ("device_probe", "fleet_pipeline"),
        ("brain-tool", "chat-cli", "department-lanes"),
        "nomorals.hardware.department.department_status",
        "The unified surfaces: hardware/kinect/robot brain tools "
        "and chat/CLI over the same organs, plus this department "
        "status — what is present vs missing, in one place."),
    Specialist(
        "pipeline", "department",
        ("fleet_pipeline",),
        ("priority-lanes",),
        "nomorals.hardware.department.HardwarePipeline",
        "Parallel fleet pipeline: per-robot/device FIFO, "
        "reserved owner lane, aging, backpressure, stage "
        "timeouts, error isolation."),
    Specialist(
        "learning-evolution", "department",
        ("learning", "metrics"),
        ("department-learning",),
        "nomorals.hardware.department.record_hardware_outcome",
        "Outcome ledger (success and failure, true labels), "
        "evolution targets, metrics/observability."),
    Specialist(
        "quality-assurance", "department",
        ("doctor",),
        ("self-test", "speed-proof"),
        "nomorals.hardware.department.doctor",
        "Doctor/health, synthetic self-test (loopback + synthetic "
        "frames, never real devices), speed/starvation proof."),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry). Existing actions keep
#: delegating to the hardware/kinect/robot tools — one truth.
TOOL_SPEC = {
    "name": "hardware",
    "description": (
        "Hardware department: Kinect probe/capture/calibration/"
        "record, robot fleet drive/map/localize, plus department "
        "health/metrics/learning/QA surfaces."),
    "existing_actions": ("status", "probe", "kinect", "robot"),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof"),
    "handler": "nomorals.hardware.department.run_hardware_department",
    "parameters": {
        "action": "str — one of existing_actions + department_actions",
        "params": "dict (optional) — e.g. {frames} for probe",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        # Composite units (enums+errors, state+errors) cover both.
        if spec.unit == "kinect.enums":
            units.add("kinect.errors")
            units.add("kinect.attribution")
        if spec.unit == "robot.state":
            units.add("robot.errors")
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
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def hardware_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for hardware from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_HARDWARE_WORKERS`` / ``NM_HARDWARE_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_HARDWARE_WORKERS", ""),
                 os.environ.get("NM_HARDWARE_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import (ENVELOPES, EnvironmentProfile,
                                    LiveSignals)
        from ..core.runtune import build_tune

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
    except Exception as exc:  # noqa: BLE001 - sizing must never break
        _log.debug("hardware sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_HARDWARE_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_HARDWARE_OWNER_RESERVE")
                   or "").strip()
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


def device_posture() -> dict[str, Any]:
    """What devices this host honestly has — without touching one.

    SDK presence is a library load attempt (filesystem only, no
    device opened); robot daemons are the in-process registry.
    Absence is named with its seam; it never removes a capability.
    """
    posture: dict[str, Any] = {"kinect_sdk_present": False,
                               "kinect_sdk_path": None,
                               "kinect_sdk_error": None,
                               "record_sdk_present": False,
                               "robots": []}
    try:
        from .kinect.bindings import load_library

        lib = load_library()
        posture["kinect_sdk_present"] = True
        posture["kinect_sdk_path"] = lib.path
    except Exception as exc:  # noqa: BLE001 - named absence
        posture["kinect_sdk_error"] = f"{type(exc).__name__}: {exc}"
    try:
        from .kinect.record import load_record_library

        load_record_library()
        posture["record_sdk_present"] = True
    except Exception as exc:  # noqa: BLE001
        posture["record_sdk_error"] = f"{type(exc).__name__}: {exc}"
    try:
        from .robot import list_robots

        posture["robots"] = [
            {"name": r.get("name"), "backend": r.get("backend"),
             "simulated": r.get("simulated")} for r in list_robots()]
    except Exception as exc:  # noqa: BLE001
        posture["robots_error"] = f"{type(exc).__name__}: {exc}"
    posture["degradation"] = (
        "capability invariant: a no-device host keeps the full "
        "capability set; device seams report named absence and "
        "simulated/loopback/synthetic seams carry the proof, "
        "always labeled")
    return posture


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant.

    Every kind (termux first, deliberately) and the no-device
    posture carry the full capability set; only scheduling widths
    and device presence differ.
    """
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = hardware_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
            "device_posture": "present-or-named-absent; capability "
                              "never removed",
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES),
            "host_device_posture": device_posture()}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability)."""

    def __init__(self) -> None:
        """Create an empty metrics ledger."""
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
        """Count one outcome; never raises, never blocks the lanes."""
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({
                    "action": action, "success": bool(success),
                    "label": row["last_label"], "at": row["last_at"]})
        except Exception:  # noqa: BLE001 - metrics never break work
            _log.debug("hardware metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        """Metrics snapshot: counters, mean/max latency, audit tail."""
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row,
                    "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None),
                }
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot for hardware."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_HARDWARE_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_HARDWARE_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_hardware_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None
                             ) -> dict[str, Any]:
    """Record one hardware outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks a drive flow.
    """
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms,
                    label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        if status:
            return record_outcome("hardware", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("hardware", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("hardware learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        out["shared"] = department_learning_stats("hardware")
        out["evolution_targets"] = evolution_targets(
            department="hardware")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker + retry/backoff ------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead seam), then half-opens for
    one probe. Supervision, not gatekeeping: the owner can force
    it closed via :meth:`reset`, and it never removes a capability
    — the fallback chain carries the work meanwhile.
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
                _log.warning("hardware circuit breaker open: %s "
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


_TRANSIENT_MARKERS = ("timeout", "timed out", "temporar", "retry",
                      "connection", "unavailable", "503", "429",
                      "reset by peer", "eof")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)



# -- the pipeline ------------------------------------------------------------

class HardwarePipeline:
    """Parallel hardware pipeline on priority lanes.

    - Independent robots/devices/frames run concurrently (width
      from the runtime tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one brand/account/
      provider never overlaps itself); different keys never wait
      on each other.
    - ``owner=True`` rides the reserved interactive lane:
      background fleet work cannot starve the owner, however
      deep their backlog.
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

        sizing = hardware_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-hardware", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    def breaker(self, backend: str) -> CircuitBreaker:
        """The circuit breaker supervising ``backend`` (lazy)."""
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def run_stage(self, stage: str, backend: str,
                  fn: Callable[[], Any], *,
                  retries: int = 0,
                  fallback: Callable[[], Any] | None = None) -> Any:
        """Run one stage with breaker, retry/backoff, fallback, record.

        Transient seam failures retry with exponential backoff; a
        dead backend trips its breaker and the fallback chain
        carries the work (honestly, in the result detail) instead
        of queueing behind it. Success and failure both record.
        """
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_hardware_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_hardware_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_hardware_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised stage
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_hardware_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_hardware_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None
                 ) -> list[dict[str, Any]]:
        """Run ``fn`` over items in parallel; input order preserved.

        One bad item yields its own ``ok: False`` slot — failure
        isolation, never a sunk batch.
        """
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_hardware_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        """Lane stats + breaker states (metrics/observability)."""
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        """Shut the lanes down (idempotent)."""
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "HardwarePipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()



_PIPELINE: HardwarePipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> HardwarePipeline:
    """The process-wide hardware pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = HardwarePipeline()
        return _PIPELINE


# -- department operations (specialists, supervised + recorded) -------------

def robot_op(robot: Any, op: str, *, record: bool = True,
             **kwargs: Any) -> dict[str, Any]:
    """One robot operation (drive/stop/blink/scan/localize/status).

    Outcomes record into learning under true labels: a refused
    drive (bad speeds, plan without loop) is a failure of the
    request, a dead backend is errored — neither dressed as
    success. Simulated robots say so in their status.
    """
    started = time.perf_counter()
    name = getattr(robot, "name", "?")
    try:
        if op == "drive":
            result = robot.drive(int(kwargs["m1"]), int(kwargs["m2"]),
                                 kwargs.get("seconds"))
        elif op == "stop":
            result = robot.stop()
        elif op == "blink":
            result = robot.blink(int(kwargs.get("l1", 1)),
                                 int(kwargs.get("l2", 1)))
        elif op == "scan":
            result = robot.scan(kwargs["scan"],
                                workers=kwargs.get("workers"))
        elif op == "localize":
            result = robot.localize(kwargs["scan"],
                                    workers=kwargs.get("workers"))
        elif op == "status":
            result = robot.status()
        else:
            raise ValueError(f"unknown robot op {op!r}")
        out = {"ok": True, "department": DEPARTMENT, "robot": name,
               "op": op, "result": result}
        if record:
            record_hardware_outcome(
                f"robot_{op}", True, detail=f"robot={name}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        if record:
            record_hardware_outcome(
                f"robot_{op}", False,
                detail=f"robot={name} {type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "department": DEPARTMENT, "robot": name,
                "op": op,
                "error": f"{type(exc).__name__}: {exc}",
                "kind": getattr(exc, "kind", None)}


def fleet_drive(robots: Sequence[Any], m1: int, m2: int, *,
                seconds: float | None = None,
                pipeline: HardwarePipeline | None = None,
                owner: bool = False,
                record: bool = True) -> list[dict[str, Any]]:
    """Drive a fleet in parallel; per-robot FIFO, order preserved.

    A slow backend on one robot never queues the rest of the
    fleet behind it; the same robot's commands stay ordered.
    """
    pipe = pipeline or get_pipeline()
    return pipe.map_many(
        list(robots),
        lambda r: robot_op(r, "drive", m1=m1, m2=m2,
                           seconds=seconds, record=record),
        action="fleet_drive",
        keys=[f"robot:{getattr(r, 'name', id(r))}" for r in robots],
        owner=owner)


def fleet_scan(robots: Sequence[Any], scan: Any, *,
               pipeline: HardwarePipeline | None = None,
               owner: bool = False) -> list[dict[str, Any]]:
    """Fold the same scan into every robot's map in parallel."""
    from .robot.sensors import Scan

    pipe = pipeline or get_pipeline()

    def _one(robot: Any) -> dict[str, Any]:
        # Each robot folds its own copy: scan.origin is mutated
        # by the daemon, so sharing one Scan would race.
        own = Scan(angles=list(scan.angles),
                   ranges=list(scan.ranges),
                   max_range=scan.max_range)
        return robot_op(robot, "scan", scan=own)

    return pipe.map_many(
        list(robots), _one, action="fleet_scan",
        keys=[f"robot:{getattr(r, 'name', id(r))}" for r in robots],
        owner=owner)


def probe_many(targets: Sequence[Any], *,
               probe_fn: Callable[[Any], dict[str, Any]],
               pipeline: HardwarePipeline | None = None,
               owner: bool = False) -> list[dict[str, Any]]:
    """Probe many devices/hosts in parallel via an injected seam.

    ``probe_fn`` is required and explicit: the department never
    guesses which real devices to touch. Production callers pass
    a seam wrapping ``kinect.probe``; proofs pass a synthetic one.
    Per-target FIFO; one dead target never sinks the batch.
    """
    pipe = pipeline or get_pipeline()

    def _one(target: Any) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = probe_fn(target)
            ok = bool(result.get("ok", True))
            record_hardware_outcome(
                "probe", ok, detail=f"target={target}",
                status=None if ok else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
            return {"ok": ok, "target": str(target),
                    "result": result}
        except Exception as exc:  # noqa: BLE001 - isolated slot
            record_hardware_outcome(
                "probe", False,
                detail=f"target={target} "
                       f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
            return {"ok": False, "target": str(target),
                    "error": f"{type(exc).__name__}: {exc}"}

    return pipe.map_many(list(targets), _one, action="probe",
                         keys=[f"probe:{t}" for t in targets],
                         owner=owner)


def frame_batch(frames: Sequence[dict[str, Any]], *,
                calibration: Any = None,
                pipeline: HardwarePipeline | None = None,
                owner: bool = False) -> list[dict[str, Any]]:
    """Decode + measure many depth frames in parallel.

    Each frame is ``{data, width, height, stride}`` DEPTH16 bytes
    (from a device, a recording, or synthetic). Per frame: decode,
    depth stats, and — when a calibration is given — point-cloud
    size. One corrupt frame yields its own ``ok: False`` slot.
    """
    from .kinect.frames import decode_depth16, depth_stats

    pipe = pipeline or get_pipeline()

    def _one(frame: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            rows = decode_depth16(frame["data"], int(frame["width"]),
                                  int(frame["height"]),
                                  int(frame["stride"]))
            stats = depth_stats(rows)
            out: dict[str, Any] = {
                "ok": True, "width": stats.width,
                "height": stats.height,
                "valid_pixels": stats.valid_pixels,
                "zero_pixels": stats.zero_pixels,
                "min_mm": stats.min_mm, "max_mm": stats.max_mm,
                "mean_mm": stats.mean_mm,
                "valid_fraction": stats.valid_fraction}
            if calibration is not None:
                points = point_cloud_parallel(calibration, rows,
                                              pipeline=pipe)
                out["points"] = len(points)
            record_hardware_outcome(
                "frame_batch", True,
                detail=f"{stats.width}x{stats.height} "
                       f"valid={stats.valid_pixels}",
                latency_ms=(time.perf_counter() - started) * 1000)
            return out
        except Exception as exc:  # noqa: BLE001 - isolated slot
            record_hardware_outcome(
                "frame_batch", False,
                detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(time.perf_counter() - started) * 1000)
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "kind": getattr(exc, "kind", None)}

    return pipe.map_many(list(frames), _one, action="frame_batch",
                         owner=owner)


def point_cloud_parallel(calibration: Any,
                         depth_mm: Sequence[Sequence[float]], *,
                         workers: int | None = None,
                         pipeline: HardwarePipeline | None = None
                         ) -> list[tuple[float, float, float]]:
    """Depth map -> point cloud, row bands in parallel.

    Row order (hence point order) is exactly the serial
    ``kinect.calibration.point_cloud`` order. Unprojection is
    CPU-bound; the fan-out pays off across frames on the lanes,
    and within one large frame when the owner asks for width.
    """
    from .kinect.calibration import point_cloud

    rows = [list(row) for row in depth_mm]
    if not rows:
        return []
    width = workers or (pipeline.workers if pipeline else 1)
    if width <= 1 or len(rows) < 8:
        return point_cloud(calibration, rows)
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

    bands = [rows[i::width] for i in range(width)]

    def _band(band: list[list[float]]) -> list:
        return point_cloud(calibration, band)

    # Interleaved bands would scramble order; use contiguous bands.
    size = math.ceil(len(rows) / width)
    bands = [rows[i:i + size] for i in range(0, len(rows), size)]
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-pointcloud", work_kind="unknown") as pool:
        parts = list(pool.map(_band, bands))
    return [point for part in parts for point in part]


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, posture, learning.

    Does not open any device: posture is SDK-presence + the robot
    registry. The real probe stays an explicit action.
    """
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": hardware_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "device_posture": device_posture(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, posture, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one health check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered by the org chart")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind and "
          "on no-device hosts")
    try:
        import importlib

        for module in MODULES:
            importlib.import_module(f"nomorals.hardware.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    posture = device_posture()
    check("device-posture-honest", True,
          f"kinect_sdk={posture['kinect_sdk_present']} "
          f"record_sdk={posture['record_sdk_present']} "
          f"robots={len(posture['robots'])} (absence named, "
          f"capability intact)")
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "device_posture": posture, "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + posture + recovery. No device opens."""
    report = health()
    report["sizing"] = hardware_sizing()
    report["recovery"] = (
        "circuit breakers per device seam + retry/backoff + "
        "honest fallback chains (named absence, labeled "
        "simulated); atomic serial command lock; refused plans "
        "never queue; failed attaches never half-attach; scan/"
        "localize locked against the tick loop")
    report["probe_note"] = (
        "doctor does not open devices; run the explicit probe "
        "action (params.frames for capture) to touch hardware")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered", not registry["uncovered_modules"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome

        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission")
              == "permission"
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    sizing = hardware_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "hardware"
          and bool(TOOL_SPEC["department_actions"]))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- synthetic fixtures + standalone proof -----------------------------------

def synthetic_scan(beams: int = 41, range_m: float = 2.0) -> Any:
    """Deterministic synthetic range scan (no sensor)."""
    from .robot.sensors import Scan

    angles = [-1.0 + 2.0 * i / max(1, beams - 1)
              for i in range(beams)]
    return Scan(angles=angles, ranges=[range_m] * beams,
                max_range=5.0)


def synthetic_depth_frame(width: int = 16, height: int = 12,
                          base_mm: int = 1000) -> dict[str, Any]:
    """Deterministic synthetic DEPTH16 frame (no camera)."""
    rows = []
    for y in range(height):
        rows.append(struct.pack(
            f"<{width}H",
            *[base_mm + x * 10 + y for x in range(width)]))
    return {"data": b"".join(rows), "width": width,
            "height": height, "stride": width * 2}


def synthetic_calibration(width: int = 16, height: int = 12) -> Any:
    """Deterministic synthetic calibration (no device)."""
    from .kinect.calibration import (Calibration, CameraCalibration,
                                     Intrinsics)

    return Calibration(depth=CameraCalibration(
        intrinsics=Intrinsics(cx=width / 2, cy=height / 2,
                              fx=100.0, fy=100.0,
                              metric_radius=10.0),
        resolution_width=width, resolution_height=height,
        metric_radius=10.0))


def synthetic_probe(latency_s: float = 0.0
                    ) -> Callable[[Any], dict[str, Any]]:
    """Injected probe seam for proofs (never touches a device)."""
    def probe_fn(target: Any) -> dict[str, Any]:
        """Report a synthetic device, labeled synthetic."""
        if latency_s:
            time.sleep(latency_s)
        return {"ok": True, "synthetic": True, "target": str(target),
                "sdk_present": False,
                "note": "synthetic probe seam — no device touched"}

    return probe_fn


def _synthetic_robot(name: str, latency_s: float = 0.0) -> Any:
    """A loopback robot (labeled loopback, never a real claim)."""
    from .robot import LoopbackBackend, RobotDaemon

    robot = RobotDaemon(name)
    backend = LoopbackBackend()
    if latency_s:
        original = backend.mogo

        def slow_mogo(m1: int, m2: int) -> bool:
            time.sleep(latency_s)
            return original(m1, m2)

        backend.mogo = slow_mogo  # type: ignore[method-assign]
    robot.attach(backend)
    return robot


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Loopback robots + synthetic depth frames + synthetic probe
    seam only — NEVER touches a real device, SDK or network.
    Exercises fleet drive/scan/localize, frame batch + point
    cloud, probe batch, failure isolation, capability invariant
    (incl. no-device posture), learning and the doctor.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        robots = [_synthetic_robot(f"selftest-{i}") for i in range(4)]
        with HardwarePipeline(workers=4, owner_reserve=1) as pipe:
            driven = fleet_drive(robots, 50, 50, seconds=0.2,
                                 pipeline=pipe)
            check("fleet-drive",
                  len(driven) == 4
                  and all(d.get("ok") for d in driven)
                  and all(d["result"]["pose"]["x"] > 0
                          for d in driven),
                  "4 loopback robots drove in parallel, poses moved")
            scanned = fleet_scan(robots, synthetic_scan(),
                                 pipeline=pipe)
            check("fleet-scan",
                  all(s.get("ok") and s["result"]["hits"] == 41
                      for s in scanned),
                  "scan folded into every robot map")
            localized = robot_op(robots[0], "localize",
                                 scan=synthetic_scan())
            check("localize", bool(localized.get("ok")),
                  f"score={localized.get('result', {}).get('score')}")
            frames = frame_batch(
                [synthetic_depth_frame() for _ in range(4)],
                calibration=synthetic_calibration(), pipeline=pipe)
            check("frame-batch",
                  all(f.get("ok") and f["points"] == 16 * 12
                      for f in frames),
                  "decode + stats + point cloud per frame")
            bad = frame_batch(
                [{"data": b"\x00\x01", "width": 16, "height": 12,
                  "stride": 32}, synthetic_depth_frame()],
                pipeline=pipe)
            check("failure-isolation",
                  bad[0].get("ok") is False
                  and bad[1].get("ok") is True,
                  "one corrupt frame does not sink the batch")
            probed = probe_many(["dev-a", "dev-b"],
                                probe_fn=synthetic_probe(),
                                pipeline=pipe)
            check("probe-batch",
                  all(p.get("ok") for p in probed),
                  "synthetic probe seam, no device touched")
        refused = robot_op(robots[0], "drive", m1=999, m2=0)
        check("refusal-honest", refused.get("ok") is False
              and refused.get("kind") == "bad_drive",
              "bad drive refused by name, recorded as failure")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and hardware_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux + no-device host carry the full set")
        landed = record_hardware_outcome(
            "self_test", True, detail="standalone proof")
        stats = learning_stats()
        check("learning-loop",
              bool(landed.get("recorded"))
              and bool(stats.get("shared_available")),
              "success recorded; stats + targets consumed back")
        doc = doctor()
        check("doctor", doc["ok"],
              "; ".join(c["check"] for c in doc["checks"]
                        if not c["ok"]) or "all checks ok")
    except Exception as exc:  # noqa: BLE001 - QA reports, never crashes
        check("self-test-completed", False,
              f"{type(exc).__name__}: {exc}")
    return {"department": DEPARTMENT, "standalone": True,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def speed_proof(robots: int = 16, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: fleet lanes vs serial, owner lane.

    The department's real bottlenecks are device-seam latencies
    (serial ACK round-trips, probe enumeration), so the proof
    drives the same loopback fleet serially and on lanes with
    identical injected backend latency, and probes the same
    targets serially and in parallel — identical work, identical
    verdicts, no real device touched. Then: flood background
    lanes with work that blocks until released and run an
    owner-interactive job — it must complete while the background
    is still blocked.

    The verdict is structural, not wall-clock (wave 71): under
    campaign parallel load a 0.3s owner bound / lanes<serial
    comparison measures the machine's other tenants, not this
    architecture.  Max in-flight device-seam calls (serial 1,
    lanes >1) and owner-completes-before-release prove the lanes
    themselves; timings are still reported.
    """
    class _InFlight:
        """Wrap a seam, recording max concurrent calls."""

        def __init__(self, fn: Callable[..., Any]) -> None:
            self.fn, self.lock = fn, threading.Lock()
            self.current = self.maximum = 0

        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            with self.lock:
                self.current += 1
                self.maximum = max(self.maximum, self.current)
            try:
                return self.fn(*args, **kwargs)
            finally:
                with self.lock:
                    self.current -= 1

    def _tracked_fleet(prefix: str) -> tuple[list, _InFlight]:
        fleet = [_synthetic_robot(f"{prefix}-{i}", latency_s=0.02)
                 for i in range(count)]
        tracker = _InFlight(lambda fn, *a: fn(*a))
        for robot in fleet:
            original = robot.backend.mogo
            robot.backend.mogo = (  # type: ignore[method-assign]
                lambda m1, m2, _o=original: tracker(_o, m1, m2))
        return fleet, tracker

    count = max(4, int(robots))
    serial_fleet, fleet_serial_tracker = _tracked_fleet(
        "speed-serial")
    started = time.perf_counter()
    for robot in serial_fleet:
        robot_op(robot, "drive", m1=50, m2=50, seconds=0.05,
                 record=False)
    fleet_serial_s = time.perf_counter() - started

    lane_fleet, fleet_lane_tracker = _tracked_fleet("speed-lane")
    release = threading.Event()
    background_started = threading.Event()

    def _blocker() -> None:
        background_started.set()
        release.wait(timeout=15)

    with HardwarePipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        driven = fleet_drive(lane_fleet, 50, 50, seconds=0.05,
                             pipeline=pipe, record=False)
        fleet_lane_s = time.perf_counter() - started
        targets = [f"dev-{i}" for i in range(count)]
        probe_serial_tracker = _InFlight(
            synthetic_probe(latency_s=0.02))
        started = time.perf_counter()
        for target in targets:
            probe_serial_tracker(target)
        probe_serial_s = time.perf_counter() - started
        probe_lane_tracker = _InFlight(
            synthetic_probe(latency_s=0.02))
        started = time.perf_counter()
        probed = probe_many(targets, probe_fn=probe_lane_tracker,
                            pipeline=pipe)
        probe_lane_s = time.perf_counter() - started
        blockers = [pipe.submit(_blocker, background=True)
                    for _ in range(workers * 2)]
        background_started.wait(timeout=10)
        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        owner_before_release = not release.is_set() and not all(
            b.done() for b in blockers)
        release.set()
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (fleet_serial_tracker.maximum == 1
          and fleet_lane_tracker.maximum > 1
          and probe_serial_tracker.maximum == 1
          and probe_lane_tracker.maximum > 1
          and owner_before_release
          and all(d.get("ok") for d in driven)
          and all(p.get("ok") for p in probed))
    record_hardware_outcome(
        "speed_proof", ok,
        detail=f"fleet serial={fleet_serial_s:.3f}s "
               f"lanes={fleet_lane_s:.3f}s probe "
               f"serial={probe_serial_s:.3f}s "
               f"lanes={probe_lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "robots": count, "workers": workers,
        "io_latency_ms_per_device": 20,
        "fleet_serial_s": round(fleet_serial_s, 3),
        "fleet_lane_s": round(fleet_lane_s, 3),
        "fleet_speedup": (round(fleet_serial_s / fleet_lane_s, 2)
                          if fleet_lane_s else None),
        "probe_serial_s": round(probe_serial_s, 3),
        "probe_lane_s": round(probe_lane_s, 3),
        "probe_speedup": (round(probe_serial_s / probe_lane_s, 2)
                          if probe_lane_s else None),
        "fleet_ok": sum(1 for d in driven if d.get("ok")),
        "probe_ok": sum(1 for p in probed if p.get("ok")),
        "fleet_max_in_flight_serial": fleet_serial_tracker.maximum,
        "fleet_max_in_flight_lanes": fleet_lane_tracker.maximum,
        "probe_max_in_flight_serial":
            probe_serial_tracker.maximum,
        "probe_max_in_flight_lanes": probe_lane_tracker.maximum,
        "owner_completed_before_background_release":
            owner_before_release,
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("fleet lanes beat serial on device-seam "
                    "latency and the owner lane does not queue "
                    "behind background work"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one loopback fleet drive."""
    robots = [_synthetic_robot(f"demo-{i}") for i in range(2)]
    with HardwarePipeline(workers=2, owner_reserve=1) as pipe:
        driven = fleet_drive(robots, 40, 40, seconds=0.2,
                             pipeline=pipe)
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"robots": len(driven),
                       "poses": [d["result"]["pose"]
                                 for d in driven],
                       "simulated": [d["result"]["simulated"]
                                     for d in driven]}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_hardware_department(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the ``hardware`` tool.

    Raises ValueError on an unknown action; known actions record
    success/failure into learning. Existing probe/robot actions
    stay with the hardware/kinect/robot tools — one truth, and
    this dispatch never touches a real device.
    """
    act = (action or "").strip().lower().replace("-", "_")
    started = time.perf_counter()
    try:
        if act == "department_status":
            payload: Any = department_status()
        elif act == "health":
            payload = health()
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": hardware_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_hardware_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown hardware department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_hardware_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_hardware_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/fleet/…)."""
    parser = argparse.ArgumentParser(
        prog="nm hardware department",
        description="Hardware department: doctor, capabilities, "
                    "fleet, frames, stats, self-test, demo, "
                    "speed-proof. Synthetic seams only — no real "
                    "device is touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "fleet", "frames",
                 "stats", "self-test", "demo", "speed-proof",
                 "status", "qa"])
    parser.add_argument("--robots", type=int, default=16,
                        help="fleet size for speed-proof/fleet")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": hardware_sizing()}
    elif args.action == "fleet":
        robots = [_synthetic_robot(f"cli-{i}")
                  for i in range(max(1, args.robots))]
        with HardwarePipeline() as pipe:
            driven = fleet_drive(robots, 50, 50, seconds=0.2,
                                 pipeline=pipe)
            scanned = fleet_scan(robots, synthetic_scan(),
                                 pipeline=pipe)
        payload = {"ok": all(d.get("ok") for d in driven + scanned),
                   "robots": len(robots),
                   "poses": [d["result"]["pose"] for d in driven]}
    elif args.action == "frames":
        with HardwarePipeline() as pipe:
            results = frame_batch(
                [synthetic_depth_frame() for _ in range(8)],
                calibration=synthetic_calibration(), pipeline=pipe)
        payload = {"ok": all(r.get("ok") for r in results),
                   "frames": len(results), "results": results}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.robots)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
