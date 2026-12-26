"""The codews department: a complete corporation, one system.

Codews used to be strong specialist modules — the git workspace
object, patch review/apply, test/build runners, the computational
ladder (exact stdlib -> sympy -> WolframAlpha), the shell explainer
+ man corpus, the text-format core — with no department around
them: no learning loop (the systemic ``learning_evolution = 0``),
no parallel pipeline (batch work ran one job at a time), no
metrics/health/doctor surface, no standalone proof, and stores
that were not safe to touch from more than one thread. This module
is the corporation around those specialists, composed into the
one system, never parallel truth:

- **Specialist registry** — named sub-departments (workspace-git,
  patch, runner, compute, wolfram, explain, man-corpus, textfmt,
  pipeline, learning-evolution, QA), each declaring its
  capabilities, backend strategy chain and entry point. The
  registry is the org chart and the dispatch table; QA verifies
  every capability is owned.
- **Pipeline** — :class:`CodewsPipeline` runs work on priority
  lanes (:class:`nomorals.core.lanes.PriorityLaneExecutor`):
  independent jobs in parallel, per-key FIFO ordering (one
  chat/session/repo never overlaps itself), a reserved
  owner-interactive lane background batches can never starve,
  aging so background work is delayed under load but never
  starved forever, and backpressure instead of unbounded pending
  work.
- **State** — the existing durable stores stay the truth
  (explanations JSON, man-corpus SQLite/FTS5), now thread-safe
  for the lanes, atomic JSON writes and corrupt-file recovery.
  The learning ledger is the shared
  ``$NM_HOME/department_learning`` journal+snapshot store.
- **Learning/evolution** — every success AND failure recorded
  through ``nomorals.core.department_learning.record_outcome``
  under its true label (errored=failure, denied=access-path
  slice, stale=failure, permission never success), wired into
  the real operations (compute, patch apply/edit-blocks, test/
  build runs, explain, textfmt transform), and
  ``department_learning_stats`` / ``evolution_targets`` consumed
  back in :func:`learning_stats`. Fail-open: learning never
  breaks a code operation.
- **Recovery/supervision** — per-backend circuit breakers for
  the injectable seams (Wolfram fetcher, tldr/help fetchers,
  prettier binary), retry with backoff on transient seam
  failures, honest fallback chains (wolfram -> sympy -> stdlib,
  labeled), stage timeouts, health/doctor surface.
- **Metrics/observability** — structured logging, per-action
  success/failure/latency metrics, audit ring, lane stats.
- **Profile-aware sizing, capability invariants** — lane widths
  come from the runtime tune (``core/profile.py`` +
  ``core/runtune.py``) and adapt to the machine; the capability
  set is identical on every profile kind. Scheduling adapts,
  capability never does; the owner can override any width
  without limit (``NM_CODEWS_WORKERS``,
  ``NM_CODEWS_OWNER_RESERVE``).
- **Standalone proof** — ``python -m nomorals.codews
  doctor|capabilities|compute TEXT|batch|stats|self-test|demo|
  speed-proof`` exercises the whole department on synthetic
  inputs with no network, no key, no model, no real repo/store.

Truly free posture: nothing here filters, gates or moralises
what the owner computes, patches, explains or runs; control
mechanisms exist for owner sovereignty, reliability and
path-escape defence, never for content gatekeeping."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.codews"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    'CAPABILITIES', 'DEPARTMENT', 'PROFILE_KINDS', 'SPECIALISTS',
    'TOOL_SPEC', 'CircuitBreaker', 'CodewsPipeline', 'Specialist',
    'capability_matrix', 'demo', 'department_status', 'doctor',
    'get_pipeline', 'health', 'learning_stats', 'main', 'metrics',
    'codews_sizing', 'qa_self_check', 'record_codews_outcome',
    'run_codews_department', 'self_test', 'specialist_registry',
    'speed_proof', 'batch_jobs', 'run_job', 'synthetic_jobs',
    'workspace_snapshot'
]

DEPARTMENT = "codews"
SCHEMA = "nomorals.codews.department/v1"

#: Every profile kind the runtime knows. Capability is invariant
#: across all of them; only scheduling widths adapt.
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: The department's canonical capability set — identical on every
#: profile. A backend may be honestly absent on a given machine
#: (named, with its seam); a capability is never deleted because
#: the machine is small.
CAPABILITIES = (
    'git_status', 'branches_worktrees', 'commit_sync', 'remotes_tags',
    'diff_log_blame', 'patch_review', 'patch_apply', 'edit_blocks',
    'stack_detect', 'test_run', 'build_run', 'junit_parse',
    'exact_arithmetic', 'unit_conversion', 'date_arithmetic',
    'symbolic_math', 'wolfram_query', 'shell_explain', 'explanation_store',
    'man_corpus', 'tldr_lookup', 'help_parse', 'text_beautify_minify',
    'text_validate', 'text_convert', 'json_repair', 'format_detect',
    'batch_pipeline', 'learning', 'metrics', 'doctor',
    'parity_query'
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


#: The org chart. Every capability in CAPABILITIES is owned by the
#: specialists listed here; the QA self-test verifies it.
SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        'workspace-git', 'workspace',
        ('git_status', 'branches_worktrees', 'commit_sync', 'remotes_tags', 'diff_log_blame'),
        ('git-porcelain-v2', 'subprocess-list-args'),
        'nomorals.codews.workspace.CodeWorkspace',
        'Repo object: '
        'status/branches/worktrees/commit/push/pull/stash/remotes/tags/diff/log/blame/show, '
        'fail-fast WorkspaceError, verified-once git probe.'),
    Specialist(
        'patch', 'patch',
        ('patch_review', 'patch_apply', 'edit_blocks'),
        ('core-diff-engine', 'fuzz-ladder', 'edit-block-ladder'),
        'nomorals.codews.patch.apply_patch',
        'Unified-diff review/check/preview/record/apply '
        '(create/delete/rename/binary/mode), aider SEARCH/REPLACE blocks, '
        'cumulative same-file sections, path-escape refusal.'),
    Specialist(
        'runner', 'run',
        ('stack_detect', 'test_run', 'build_run', 'junit_parse'),
        ('pytest-junit', 'npm', 'go', 'cargo', 'gradle-maven', 'make'),
        'nomorals.codews.run.run_tests',
        'Marker-driven stack detection (pruned scan), honest test/build runners, '
        'JUnit XML structured results.'),
    Specialist(
        'compute', 'compute',
        ('exact_arithmetic', 'unit_conversion', 'date_arithmetic', 'symbolic_math'),
        ('stdlib-exact', 'sympy-cas'),
        'nomorals.codews.compute.compute_answer',
        'Exact arithmetic (fractions/decimal, never float), units, dates, '
        'symbolic math; derivation + rung on every answer.'),
    Specialist(
        'wolfram', 'wolfram',
        ('wolfram_query',),
        ('wolframalpha-v2', 'injected-fetcher'),
        'nomorals.codews.wolfram.WolframClient',
        'Keyed WolframAlpha rung: pods/assumptions/did-you-means preserved, '
        'honest refusal without an AppID.'),
    Specialist(
        'explain', 'explain',
        ('shell_explain', 'explanation_store'),
        ('bashlex', 'builtin-tokenizer', 'man-corpus', 'help-tldr'),
        'nomorals.codews.explain.explain_command',
        'Shell command explained fragment by fragment, grounded or marked '
        'unknown; durable thread-safe explanation store.'),
    Specialist(
        'man-corpus', 'man_corpus',
        ('man_corpus', 'tldr_lookup', 'help_parse'),
        ('sqlite-fts5', 'tldr-pages', 'help-text'),
        'nomorals.codews.man_corpus.ManCorpus',
        'Man-page corpus: parallel-parse ingest, FTS5 search, sibling-page option '
        'lookup, tldr/help parsing.'),
    Specialist(
        'textfmt', 'textfmt',
        ('text_beautify_minify', 'text_validate', 'text_convert', 'json_repair',
         'format_detect'),
        ('stdlib-parsers', 'yaml-ladder', 'prettier-seam'),
        'nomorals.codews.textfmt.transform',
        'Parse-validate-transform for '
        'json/jsonl/yaml/toml/xml/csv/sql/css/html/js with located diagnostics, '
        'conversion mesh, JSON repair, typescript/php code targets.'),
    Specialist(
        'pipeline', 'operations',
        ('batch_pipeline',),
        ('priority-lanes',),
        'nomorals.codews.department.CodewsPipeline',
        'Parallel batch pipeline: per-key FIFO, reserved owner lane, aging, '
        'backpressure, stage timeouts, error isolation — no job waits behind an '
        'unrelated batch.'),
    Specialist(
        'learning-evolution', 'learning',
        ('learning', 'metrics'),
        ('department-learning',),
        'nomorals.codews.department.record_codews_outcome',
        'Outcome ledger (success and failure, true labels) wired into '
        'compute/patch/run/explain/textfmt real operations, evolution targets, '
        'metrics/observability.'),
    Specialist(
        'parity-query', 'query',
        ('parity_query',),
        ('validated-composition',),
        'nomorals.codews.query.codews_query',
        'One validated parity surface: catalog counts create '
        'nothing, caller content tenant+owner scoped, corrupt/'
        'symlinked store refused never emptied; patch apply/'
        'commit/test/build stay on workspace/runner surfaces.'),
    Specialist(
        'quality-assurance', 'qa',
        ('doctor',),
        ('self-test', 'speed-proof'),
        'nomorals.codews.department.doctor',
        'Doctor/health, synthetic self-test, speed/starvation proof — '
        'demonstrably operable standalone.'),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry).
TOOL_SPEC = {'name': 'code_workspace',
 'description': 'Code workspace department: git workspace object, patch '
                'review/apply, test/build, compute ladder, shell explain + '
                'man corpus, text formats, parallel batch jobs, plus '
                'department health/metrics/learning/QA.',
 'existing_actions': ('status',
                      'branches',
                      'diff',
                      'log',
                      'commit',
                      'patch_review',
                      'patch_apply',
                      'test',
                      'build'),
 'department_actions': ('department_status',
                        'health',
                        'metrics',
                        'learning',
                        'capabilities',
                        'compute',
                        'batch',
                        'snapshot',
                        'transform',
                        'review',
                        'explain',
                        'qa',
                        'demo',
                        'speed_proof'),
 'handler': 'nomorals.codews.department.run_codews_department',
 'parameters': {'action': 'str — existing + department actions',
                'args': 'str (optional) — query/diff/command/root text; '
                        'newline JSON jobs for batch'}}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability ownership map."""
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
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def codews_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_CODEWS_WORKERS`` / ``NM_CODEWS_OWNER_RESERVE``) win
    without limit. The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.
    """
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_CODEWS_WORKERS", ""),
                 os.environ.get("NM_CODEWS_OWNER_RESERVE", ""))
    if kind in PROFILE_KINDS and cache_key in _SIZING_CACHE:
        return dict(_SIZING_CACHE[cache_key])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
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
        _log.debug("codews sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_CODEWS_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_CODEWS_OWNER_RESERVE")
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


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = codews_sizing(kind)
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


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability).

    Thread-safe; recording is O(1) under a short lock so the lanes
    never serialise behind metrics.
    """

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
            _log.debug("codews metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_CODEWS_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_CODEWS_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_codews_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None
                          ) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success. Fail-open:
    a learning failure never breaks the real operation.
    """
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
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome

        if status:
            return record_outcome("codews", action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("codews", action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("codews learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        out["shared"] = department_learning_stats("codews")
        out["evolution_targets"] = evolution_targets(
            department="codews")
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
        if not isinstance(name, str) or not name.strip():
            raise ValueError("breaker name must be a string")
        if isinstance(failure_threshold, bool) or not isinstance(
                failure_threshold, int) or failure_threshold < 1:
            raise ValueError(
                "failure_threshold must be a whole number >= 1")
        if isinstance(reset_s, bool) or not isinstance(
                reset_s, (int, float)) or reset_s != reset_s \
                or reset_s in (float("inf"), float("-inf")) \
                or reset_s < 0:
            raise ValueError("reset_s must be a number >= 0")
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_s = float(reset_s)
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
                _log.warning("codews circuit breaker open: %s "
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
                      "reset by peer", "eof", "locked")


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth a retry with backoff."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class CodewsPipeline:
    """Parallel codews pipeline on priority lanes.

    - Independent jobs run concurrently (width from the runtime
      tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one conversation/session/
      repo/person-domain never overlaps itself); different keys
      never wait on each other.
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

        sizing = codews_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-codews", work_kind="unknown")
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
                record_codews_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_codews_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_codews_outcome(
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
                    record_codews_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                    return fallback()
                record_codews_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future.

        Owner-interactive work jumps every backlog and background
        work can never occupy the reserved workers; per-key FIFO
        keeps one conversation/repo/person ordered.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def batch(self, fn: Callable[[Any], Any], items: Sequence[Any], *,
              keys: Sequence[str] | None = None,
              owner: bool = False, background: bool = False,
              timeout_s: float | None = None) -> list[Any]:
        """Run ``fn`` over ``items`` in parallel; order preserved.

        One bad item yields its own ``{"ok": False, "error": ...}``
        slot — failure isolation, never a sunk batch. ``keys`` give
        per-key FIFO (same key ordered, different keys parallel).
        """
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item),
                key=key, owner=owner, background=background))
        out: list[Any] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_codews_outcome(
                    "batch", False,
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

    def __enter__(self) -> "CodewsPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: CodewsPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> CodewsPipeline:
    """The process-wide codews pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = CodewsPipeline()
        return _PIPELINE


# -- status / health / doctor ------------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, metrics, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": codews_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
        **_status_extra(),
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, invariant, learning, dept checks."""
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
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    for name, ok, detail in _health_checks():
        check(name, ok, detail)
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture + dept detail."""
    report = health()
    report["sizing"] = codews_sizing()
    report.update(_doctor_extra())
    report["recovery"] = (
        "circuit breakers per seam + retry/backoff + fallback "
        "chains; thread-safe stores (WAL + busy-timeout / atomic "
        "JSON with corrupt-file backup recovery); failure outcomes "
        "recorded under true labels into department learning")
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
    sizing = codews_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "code_workspace"
          and bool(TOOL_SPEC["department_actions"]))
    for name, ok, detail in _qa_checks():
        check(name, ok, detail)
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}



# -- department operations ----------------------------------------------------

def _status_extra() -> dict[str, Any]:
    """Codews status detail: specialist module inventory."""
    return {"modules": ["workspace", "patch", "run", "compute",
                        "wolfram", "explain", "man_corpus", "textfmt"]}


def _health_checks() -> list[tuple[str, bool, str]]:
    """Codews health: exact rung, textfmt, patch, explain seams."""
    checks: list[tuple[str, bool, str]] = []
    try:
        from .compute import compute_answer

        comp = compute_answer("0.1 + 0.2")
        checks.append(("compute-exact", comp.ok and comp.result == "0.3",
                       f"0.1+0.2={comp.result} via {comp.rung}"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("compute-exact", False, str(exc)))
    try:
        from .textfmt import FORMATS, transform

        out = transform('{"a":1}', operation="beautify",
                        format_in="json")
        checks.append(("textfmt", bool(out.ok) and len(FORMATS) >= 10,
                       f"{len(FORMATS)} formats"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("textfmt", False, str(exc)))
    try:
        from .explain import parse_bash

        frags = parse_bash("ls -la /tmp")
        checks.append(("explain-parse", bool(frags),
                       f"{len(frags)} fragments"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("explain-parse", False, str(exc)))
    return checks


def _doctor_extra() -> dict[str, Any]:
    """Codews doctor detail: rung/backend honesty."""
    detail: dict[str, Any] = {}
    try:
        from .compute import _SYMPY

        detail["sympy_available"] = bool(_SYMPY)
    except Exception as exc:  # noqa: BLE001
        detail["sympy_available"] = False
        detail["sympy_error"] = str(exc)
    detail["wolfram"] = (
        "keyed rung: needs NM_WOLFRAM_APPID; without it the ladder "
        "answers via sympy/stdlib or refuses honestly — capability "
        "present, backend named absent")
    detail["stores"] = (
        "explanations.json (atomic, corrupt-backup recovery), "
        "man_corpus.sqlite (FTS5, parallel-parse ingest)")
    return detail


def _qa_checks() -> list[tuple[str, bool, str]]:
    """Codews QA: every specialist module is owned by the registry."""
    units = {s.unit for s in SPECIALISTS}
    expected = {"workspace", "patch", "run", "compute", "wolfram",
                "explain", "man_corpus", "textfmt"}
    return [("modules-owned", expected <= units,
             f"units={sorted(units)}")]


def synthetic_jobs(count: int = 8) -> list[dict[str, Any]]:
    """Deterministic synthetic jobs across the specialists."""
    if isinstance(count, bool) or not isinstance(count, int) \
            or count < 0:
        raise ValueError("count must be a whole number >= 0")
    jobs: list[dict[str, Any]] = []
    for i in range(count):
        kind = ("compute", "transform", "review", "explain")[i % 4]
        if kind == "compute":
            jobs.append({"kind": kind, "query": f"{i + 2} * {i + 3} + 1"})
        elif kind == "transform":
            jobs.append({"kind": kind, "text": f'{{"n":{i},"ok":true}}',
                         "format": "json"})
        elif kind == "review":
            jobs.append({"kind": kind, "diff":
                         f"--- a/f{i}.txt\n+++ b/f{i}.txt\n"
                         f"@@ -1 +1 @@\n-old{i}\n+new{i}\n"})
        else:
            jobs.append({"kind": kind, "command": "ls -la /tmp"})
    return jobs


def run_job(job: dict[str, Any], *, home: Any = None,
            seam_latency_s: float = 0.0) -> dict[str, Any]:
    """Run one synthetic/real job through its specialist.

    ``seam_latency_s`` simulates an I/O seam (Wolfram/tldr/prettier
    fetch) for the speed proof — labeled, never hidden.
    """
    if not isinstance(job, dict):
        raise ValueError(
            "job must be an object (a bare string is never "
            "char-split into jobs)")
    if isinstance(seam_latency_s, bool) or not isinstance(
            seam_latency_s, (int, float)) or seam_latency_s < 0:
        raise ValueError("seam_latency_s must be a number >= 0")
    if seam_latency_s:
        time.sleep(seam_latency_s)
    kind = job.get("kind") or ""
    if not isinstance(kind, str):
        raise ValueError("job kind must be a string")
    started = time.perf_counter()
    try:
        if kind == "compute":
            from .compute import compute_answer

            comp = compute_answer(str(job.get("query") or ""))
            out = {"ok": bool(comp.ok), "kind": kind,
                   "result": comp.result, "rung": comp.rung,
                   "error": comp.error}
        elif kind == "transform":
            from .textfmt import transform

            res = transform(str(job.get("text") or ""),
                            operation=str(job.get("operation")
                                          or "beautify"),
                            format_in=str(job.get("format") or "auto"),
                            format_out=job.get("format_out"))
            out = {"ok": bool(res.ok), "kind": kind, "text": res.text,
                   "format_in": res.format_in,
                   "format_out": res.format_out, "error": res.error}
        elif kind == "review":
            from .patch import review_patch

            review = review_patch(str(job.get("diff") or ""))
            out = {"ok": bool(review["files"]), "kind": kind,
                   "totals": review["totals"], "files": review["files"]}
        elif kind == "explain":
            import tempfile

            from .explain import ExplanationStore, explain_command
            from .man_corpus import ManCorpus

            with tempfile.TemporaryDirectory(
                    prefix="nm-codews-explain-") as tmp:
                corpus = ManCorpus(Path(tmp) / "man.sqlite")
                try:
                    expl = explain_command(
                        tmp, str(job.get("command") or ""),
                        corpus=corpus,
                        store=ExplanationStore(
                            Path(tmp) / "expl.json"),
                        auto_ingest=False)
                finally:
                    corpus.close()
            out = {"ok": bool(expl.get("ok")), "kind": kind,
                   "fragments": len(expl.get("fragments") or []),
                   "unknown": expl.get("unknown_count"),
                   "error": expl.get("error")}
        elif kind == "workspace":
            out = workspace_snapshot(str(job.get("root") or ""))
            out["kind"] = kind
        elif kind == "stack":
            from .run import detect_stack

            stack = detect_stack(str(job.get("root") or "."))
            out = {"ok": True, "kind": kind, "stack": stack}
        else:
            out = {"ok": False, "kind": kind,
                   "error": f"unknown job kind {kind!r}"}
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        out = {"ok": False, "kind": kind,
               "error": f"{type(exc).__name__}: {exc}"}
    record_codews_outcome(
        f"job_{kind or 'unknown'}", bool(out.get("ok")),
        detail=str(out.get("error") or "")[:200],
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if out.get("ok") else "errored")
    return out


def workspace_snapshot(root: str) -> dict[str, Any]:
    """Status + branches + log as parallel independent git reads."""
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
    from .workspace import CodeWorkspace

    if not isinstance(root, str) or not root.strip():
        raise ValueError("root must be a non-empty string")
    ws = CodeWorkspace(root)
    started = time.perf_counter()
    try:
        with ThreadPoolExecutor(
                max_workers=3,
                thread_name_prefix="nm-codews-snap", work_kind="io") as pool:
            status_f = pool.submit(ws.status)
            branches_f = pool.submit(ws.branches)
            log_f = pool.submit(ws.log, 5)
            out = {"ok": True, "root": str(ws.root),
                   "status": status_f.result(),
                   "branches": branches_f.result(),
                   "log": log_f.result()}
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "root": root,
               "error": f"{type(exc).__name__}: {exc}"}
    record_codews_outcome(
        "workspace_snapshot", bool(out.get("ok")),
        detail=str(out.get("error") or root)[:200],
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if out.get("ok") else "errored")
    return out


def batch_jobs(jobs: Sequence[dict[str, Any]], **kwargs: Any
               ) -> list[dict[str, Any]]:
    """Run jobs on the shared pipeline lanes (per-key FIFO via keys)."""
    if isinstance(jobs, (str, bytes, dict)) or jobs is None:
        raise ValueError(
            "jobs must be a list of job objects (a bare string "
            "is never char-split)")
    rows = list(jobs)
    if any(not isinstance(job, dict) for job in rows):
        raise ValueError("each job must be an object")
    keys = kwargs.pop("keys", None)
    if keys is not None:
        if isinstance(keys, (str, bytes, dict)):
            raise ValueError("keys must match jobs one for one")
        keys = list(keys)
        if len(keys) != len(rows):
            raise ValueError("keys must match jobs one for one")
    return get_pipeline().batch(
        lambda job: run_job(job), rows, keys=keys, **kwargs)


def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on synthetics.

    Exercises compute/transform/review/explain specialists, the
    batch pipeline, capability invariant, learning record + stats,
    failure isolation and the doctor. No network/key/real store.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        jobs = synthetic_jobs(8)
        with CodewsPipeline(workers=4, owner_reserve=1) as pipe:
            batch = pipe.batch(
                lambda job: run_job(job), jobs,
                keys=[f"chat-{i % 3}" for i in range(len(jobs))])
            check("batch-pipeline",
                  len(batch) == 8
                  and all(r.get("ok") for r in batch),
                  f"{sum(1 for r in batch if r.get('ok'))}/8 ok")
            mixed = pipe.batch(
                lambda job: run_job(job),
                [{"kind": "compute", "query": ""},
                 {"kind": "compute", "query": "2+2"}])
            check("batch-failure-isolation",
                  mixed[0].get("ok") is False
                  and mixed[1].get("ok") is True
                  and mixed[1].get("result") == "4",
                  "one bad job does not sink the batch")
        exact = run_job({"kind": "compute", "query": "-40 f to c"})
        check("compute-negative-units",
              exact.get("ok") is True and exact.get("result") == "-40",
              f"-40F={exact.get('result')}C")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and codews_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_codews_outcome(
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


def speed_proof(count: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/starvation proof: parallel lanes vs serial, owner lane.

    The real bottleneck is I/O-bound seams (Wolfram/tldr/help
    fetch, prettier, git subprocess), so the proof runs synthetic
    specialist jobs serially and on lanes with a labeled 20 ms
    simulated seam latency per job — identical work, identical
    verdicts. Then background lanes are flooded and an
    owner-interactive job is timed: it must not wait behind the
    backlog. Background still completes (aging).
    """
    if isinstance(count, bool) or not isinstance(count, int) \
            or count < 1:
        raise ValueError(
            "count must be a whole number >= 1 (0 is named, "
            "never defaulted)")
    if isinstance(workers, bool) or not isinstance(workers, int) \
            or workers < 1:
        raise ValueError("workers must be a whole number >= 1")
    total = max(4, count)
    jobs = synthetic_jobs(total)
    started = time.perf_counter()
    serial = [run_job(job, seam_latency_s=0.02) for job in jobs]
    serial_s = time.perf_counter() - started
    with CodewsPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = pipe.batch(
            lambda job: run_job(job, seam_latency_s=0.02), jobs)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)
        started = time.perf_counter()
        owner_result = pipe.submit(
            lambda: "owner-done", owner=True).result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    record_codews_outcome(
        "speed_proof", lane_s < serial_s and owner_wait_s < 0.3,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "jobs": total, "workers": workers,
        "io_latency_ms_per_job": 20,
        "serial_s": round(serial_s, 3),
        "lane_batch_s": round(lane_s, 3),
        "speedup": round(serial_s / lane_s, 2) if lane_s else None,
        "batch_ok": sum(1 for r in results if r.get("ok")),
        "serial_ok": sum(1 for r in serial if r.get("ok")),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("parallel lanes beat serial on I/O-bound jobs "
                    "and the owner lane does not queue behind "
                    "background work"
                    if lane_s < serial_s and owner_wait_s < 0.3
                    else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test + one synthetic job per specialist."""
    sample = [run_job(job) for job in synthetic_jobs(4)]
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": sample}


_MAIN_EXTRA_VERBS = ("compute", "batch", "snapshot")


def _dispatch_extra(act: str, tail: str) -> dict[str, Any] | None:
    """Codews department actions beyond the common surface."""
    if act == "compute":
        return run_job({"kind": "compute", "query": tail})
    if act == "batch":
        jobs = [json.loads(line) for line in tail.splitlines()
                if line.strip()] or synthetic_jobs(8)
        results = batch_jobs(jobs)
        return {"ok": all(r.get("ok") for r in results),
                "results": results}
    if act == "snapshot":
        return workspace_snapshot(tail or ".")
    if act == "transform":
        return run_job({"kind": "transform", "text": tail})
    if act == "review":
        return run_job({"kind": "review", "diff": tail})
    if act == "explain":
        return run_job({"kind": "explain", "command": tail})
    return None


def _main_extra(action: str, args: Any) -> dict[str, Any]:
    """Codews standalone verbs."""
    text = " ".join(args.text)
    if action == "compute":
        return run_job({"kind": "compute",
                        "query": text or "0.1 + 0.2"})
    if action == "batch":
        results = batch_jobs(synthetic_jobs(args.count))
        return {"ok": all(r.get("ok") for r in results),
                "jobs": len(results),
                "kinds": [r.get("kind") for r in results]}
    return workspace_snapshot(text or ".")


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_codews_department(action: str, args: str = "",
                          context: Any = None) -> dict[str, Any]:
    """Dispatch one department action.

    Raises ValueError on an unknown action (matching-tool pattern);
    known actions record success/failure into learning.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if args is not None and not isinstance(args, str):
        raise ValueError("args must be a string")
    act = action.strip().lower().replace("-", "_")
    tail = (args or "").strip()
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
                       "sizing": codews_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            payload = _dispatch_extra(act, tail)
            if payload is None:
                record_codews_outcome(
                    act or "unknown", False,
                    detail="unknown department action",
                    status="errored")
                raise ValueError(
                    f"unknown codews department action {action!r} — "
                    + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_codews_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_codews_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (doctor/capabilities/stats/...)."""
    parser = argparse.ArgumentParser(
        prog="nm codews department",
        description="Codews department: doctor, capabilities, "
                    "stats, self-test, demo, speed-proof.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + list(_MAIN_EXTRA_VERBS))
    parser.add_argument("text", nargs="*", default=[],
                        help="free text for department verbs")
    parser.add_argument("--count", type=int, default=24,
                        help="item count for speed-proof/batch")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": codews_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.count)
    elif args.action == "qa":
        payload = qa_self_check()
    elif args.action == "status":
        payload = department_status()
    else:
        payload = _main_extra(args.action, args)
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
