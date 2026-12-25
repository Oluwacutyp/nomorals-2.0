"""The partner department: a complete corporation, one system.

Partner is the spine every surface rides: brain, runtime loop,
group actors, command lanes, tool loop, reply guard, approvals,
and ~40 runtime specialist mixins (media, games, group, system,
search, reach, meta, provision, expression, chatops, live, …).
The specialists existed; the department around them did not: no
department-learning wiring at all (the systemic
``learning_evolution`` gap — successes taught nothing and failures
only reached a local ledger), the owner lane was a single worker
(one slow owner turn starved every other owner chat/command
behind it), no unified health/metrics/QA/doctor surface, and no
standalone proof that the whole department stands alone.

This module is that corporation, composed into the one system:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package. QA verifies every capability is owned and
  every module on disk is covered; a new module without a
  specialist fails QA loudly instead of drifting unowned.
- **Pipeline** — :class:`PartnerPipeline` on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): per-chat
  FIFO (one conversation never overlaps or reorders itself),
  parallel across chats/groups/platforms, a reserved
  owner-interactive lane background/group work can never starve,
  aging so no group waits forever, backpressure. This is the
  department-level seam; the runtime's group actors / command
  lanes / conversation router remain the serving paths and share
  the same lane discipline.
- **Learning/evolution** — every success AND failure on the
  department paths recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label: errored = failure, denied = access-path slice,
  stale = failure, permission alone is never success (a granted
  approval grades only the access path; the work outcome grades
  itself when it lands). ``learning_stats`` consumes stats +
  evolution targets back. Fail-open: learning never breaks a turn.
- **Recovery/supervision** — failure ledger, brain-gate episodes,
  pump watchdog and group supervision stay where they live; this
  organ surfaces them in one health/doctor verdict and records
  recovery as success (a recovered brain is not a failure — the
  old ledger journaled it through ``record_failure``, which would
  have taught the system that recovery is incompetence).
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile, embedded to workstation. Owner env pins
  (``NM_PARTNER_WORKERS``, ``NM_PARTNER_OWNER_WORKERS``) win
  without limit. Fast never means design down.
- **Standalone proof** — ``python -m nomorals.agents.partner.department
  health|metrics|learning|qa|self-test|demo|speed-proof|fairness|specialists``
  exercises the whole department with injected fakes labelled
  machinery-only: no network, no credentials, no model calls, no
  real traffic.

Truly free posture: nothing here filters, moralises, or gates
what the owner directs the partner to do or say. Gates that exist
in this department (brain competence, reply scaffold, approvals)
judge *how* work was produced and whether the owner authorised
it — owner override is preserved exactly, never minted, widened,
or silently narrowed here.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "partner_sizing",
    "owner_workers", "capability_matrix", "metrics",
    "record_partner_outcome", "learning_stats", "PartnerPipeline",
    "run_parallel", "department_status", "health", "doctor",
    "qa_self_check", "self_test", "speed_proof", "fairness_proof",
    "demo", "run_partner_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "partner"
SCHEMA = "partner-department/1"

#: Every module in the package (QA checks this against disk).
MODULES = (
    "__init__", "approvals", "brain", "brain_dispatch", "brain_gate",
    "button_picks", "chat_documents", "chat_jobs", "chat_links",
    "command_claims", "command_lanes", "department",
    "evolution_binding", "failures",
    "group_actors", "group_runtime", "outcome", "owner_replies",
    "peer_deferral", "reply_claims", "reply_guard", "runtime",
    "runtime_anime", "runtime_build", "runtime_camwall",
    "runtime_chatops", "runtime_cognition", "runtime_env",
    "runtime_expression", "runtime_fonts", "runtime_fun",
    "runtime_games", "runtime_grill", "runtime_group",
    "runtime_hardware_mesh", "runtime_intel", "runtime_live",
    "runtime_makers", "runtime_media", "runtime_memory",
    "runtime_meta", "runtime_mission", "runtime_mocap",
    "runtime_mock_screens", "runtime_plan", "runtime_provision",
    "runtime_reach", "runtime_robot", "runtime_schedule",
    "runtime_search", "runtime_smarthome", "runtime_storage",
    "runtime_system", "runtime_voice", "runtime_wisdom",
    "runtime_workflow", "tool_loop",
)

CAPABILITIES = (
    "brain_cognition", "runtime_loop", "group_runtime",
    "command_lanes", "tool_loop", "reply_integrity",
    "approvals", "presence_outcome", "failure_ledger",
    "chat_jobs", "chat_documents_links", "claims_dedupe",
    "owner_replies", "peer_deferral", "button_picks",
    "media", "games", "group_social", "system_ops", "search",
    "reach", "meta_tour_heal", "provision", "expression",
    "chatops", "live", "memory", "mission_bridge", "schedule",
    "voice", "wisdom", "cognition_surface", "makers", "mocap",
    "hardware_mesh", "robot", "smarthome", "storage", "env",
    "fonts", "fun", "anime", "build", "camwall", "grill",
    "intel", "mock_screens", "plan", "workflow",
    "parallel_pipeline", "learning", "metrics", "doctor",
)

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 4, "termux": 6, "mobile": 6,
                    "vps": 8, "pc": 16, "workstation": 32}
_PROFILE_OWNER = {"embedded": 2, "termux": 2, "mobile": 2,
                  "vps": 3, "pc": 4, "workstation": 8}


@dataclass(frozen=True)
class Specialist:
    """One sub-department of the partner corporation."""

    name: str
    units: tuple[str, ...]
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "units": list(self.units),
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, units, caps, entry, desc):
    return Specialist(name, tuple(units), tuple(caps), entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("brain", ("brain", "brain_dispatch"),
          ("brain_cognition",),
          "nomorals.agents.partner.brain.PartnerBrain",
          "Stateless-per-message cognition: presence, mood, "
          "relationship, responder chain, dispatch."),
    _spec("runtime-loop", ("runtime", "__init__", "outcome"),
          ("runtime_loop", "presence_outcome"),
          "nomorals.agents.partner.runtime.PartnerRuntime",
          "Cross-platform loop: intake, pumps, watchdog, owner "
          "lane, status, composition of every mixin."),
    _spec("group-runtime", ("group_runtime", "group_actors"),
          ("group_runtime",),
          "nomorals.agents.partner.group_runtime.GroupTurnRuntime",
          "Actor-per-group: durable deduped inbox, per-group FIFO, "
          "fairness, supervision, scope-filtered context, outbox."),
    _spec("command-lanes", ("command_lanes", "command_claims"),
          ("command_lanes", "claims_dedupe"),
          "nomorals.agents.partner.command_lanes.CommandLaneDispatcher",
          "Deterministic commands on a fast department, brain "
          "commands fair, owner commands reserved-interactive."),
    _spec("tool-loop", ("tool_loop",), ("tool_loop",),
          "nomorals.agents.partner.tool_loop",
          "Tool calling loop: parallel batches, budgets, recovery."),
    _spec("reply-integrity", ("reply_guard", "reply_claims",
                              "brain_gate"),
          ("reply_integrity",),
          "nomorals.agents.partner.reply_guard",
          "Scaffold guard + competence gate + reply claims: a "
          "degraded brain never impersonates the owner."),
    _spec("approvals", ("approvals", "button_picks"),
          ("approvals", "button_picks"),
          "nomorals.agents.partner.approvals",
          "Proposal approve/deny (CLI + buttons); permission is "
          "an access-path outcome, never success by itself."),
    _spec("failure-ledger", ("failures",), ("failure_ledger",),
          "nomorals.agents.partner.failures.record_failure",
          "Best-effort fallbacks recorded, never vanished; now "
          "also teaches department learning under true labels."),
    _spec("chat-work", ("chat_jobs", "chat_documents", "chat_links",
                        "owner_replies", "peer_deferral"),
          ("chat_jobs", "chat_documents_links", "owner_replies",
           "peer_deferral"),
          "nomorals.agents.partner.chat_jobs",
          "Background chat jobs, documents/links in chat, owner "
          "reply routing, peer deferral."),
    _spec("media", ("runtime_media",), ("media",),
          "nomorals.agents.partner.runtime_media",
          "Media commands: generate, edit, fetch, deliver."),
    _spec("games", ("runtime_games",), ("games",),
          "nomorals.agents.partner.runtime_games",
          "Games department surface in chat."),
    _spec("group-social", ("runtime_group",), ("group_social",),
          "nomorals.agents.partner.runtime_group",
          "Group social surface: roles, moderation, group life."),
    _spec("system-ops", ("runtime_system", "runtime_env",
                         "runtime_storage"),
          ("system_ops", "env", "storage"),
          "nomorals.agents.partner.runtime_system",
          "System/env/storage control surface."),
    _spec("search-reach", ("runtime_search", "runtime_reach"),
          ("search", "reach"),
          "nomorals.agents.partner.runtime_search",
          "Search + reach-out surfaces."),
    _spec("meta", ("runtime_meta",), ("meta_tour_heal",),
          "nomorals.agents.partner.runtime_meta",
          "Tour/heal/house meta surface: probes every command, "
          "diagnoses, conservatively auto-fixes, re-probes."),
    _spec("provision", ("runtime_provision",), ("provision",),
          "nomorals.agents.partner.runtime_provision",
          "Provisioning surface: providers, keys, models."),
    _spec("expression-chatops", ("runtime_expression",
                                 "runtime_chatops"),
          ("expression", "chatops"),
          "nomorals.agents.partner.runtime_expression",
          "Expression + chat-ops surfaces."),
    _spec("live-memory", ("runtime_live", "runtime_memory"),
          ("live", "memory"),
          "nomorals.agents.partner.runtime_live",
          "Live + memory surfaces."),
    _spec("mission-schedule", ("runtime_mission",
                               "runtime_schedule"),
          ("mission_bridge", "schedule"),
          "nomorals.agents.partner.runtime_mission",
          "Mission bridge + schedule surface in chat."),
    _spec("voice-wisdom-cognition",
          ("runtime_voice", "runtime_wisdom", "runtime_cognition"),
          ("voice", "wisdom", "cognition_surface"),
          "nomorals.agents.partner.runtime_voice",
          "Voice, wisdom and cognition surfaces."),
    _spec("makers-hardware",
          ("runtime_makers", "runtime_mocap",
           "runtime_hardware_mesh", "runtime_robot",
           "runtime_smarthome", "runtime_camwall"),
          ("makers", "mocap", "hardware_mesh", "robot",
           "smarthome", "camwall"),
          "nomorals.agents.partner.runtime_makers",
          "Makers, mocap, hardware mesh, robot, smarthome, camwall."),
    _spec("creative", ("runtime_anime", "runtime_fonts",
                       "runtime_fun", "runtime_grill",
                       "runtime_mock_screens"),
          ("anime", "fonts", "fun", "grill", "mock_screens"),
          "nomorals.agents.partner.runtime_anime",
          "Anime, fonts, fun, grill, mock screens."),
    _spec("build-intel-plan",
          ("runtime_build", "runtime_intel", "runtime_plan",
           "runtime_workflow"),
          ("build", "intel", "plan", "workflow"),
          "nomorals.agents.partner.runtime_build",
          "Build, intel, plan and workflow surfaces."),
    _spec("department", ("department", "evolution_binding"),
          ("parallel_pipeline", "learning", "metrics", "doctor"),
          "nomorals.agents.partner.department",
          "This organ: registry, pipeline, learning, health/QA, "
          "standalone proof; evolution_binding is the production "
          "binding of the evolution loop (persistent journal, "
          "velocity, idle cycle)."),
)


def specialist_registry() -> list[dict[str, Any]]:
    """The department roster as plain dicts (surface-ready)."""
    return [s.to_dict() for s in SPECIALISTS]


def capability_matrix(profile: str = "pc") -> dict[str, Any]:
    """Capabilities for a profile — identical on every profile.

    Scheduling width adapts; capability never does. An unknown
    profile name gets the full set too (owner sovereignty: a typo
    must not silently design the department down).
    """
    return {"profile": profile or "pc",
            "capabilities": list(CAPABILITIES),
            "specialists": [s.name for s in SPECIALISTS],
            "capability_invariant": True}


# ── sizing (profile-aware scheduling, capability invariants) ─────

def _env_int(name: str, env: Any = None) -> Optional[int]:
    environ = os.environ if env is None else env
    raw = str(environ.get(name, "") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def partner_sizing(profile: str = "", *, env: Any = None,
                   max_parallel_chats: int = 0) -> dict[str, Any]:
    """Lane widths for the partner department.

    Precedence: owner env pins (unlimited) → explicit chat width →
    profile table → pc default. The owner lane is never a single
    worker by default any more: the owner is one person with many
    surfaces (Telegram groups, WhatsApp groups, DMs, console), and
    one slow owner turn must not starve every other owner command
    behind it. An owner pin of 1 is honoured (sovereignty), it is
    just no longer the architecture's choice.
    """
    kind = (profile or "").strip().lower()
    if kind not in _PROFILE_WORKERS:
        environ = os.environ if env is None else env
        kind = str(environ.get("NM_PROFILE", "") or "").strip().lower()
    if kind not in _PROFILE_WORKERS:
        kind = "pc"
    workers = _env_int("NM_PARTNER_WORKERS", env)
    if workers is None:
        workers = max(_PROFILE_WORKERS[kind],
                      int(max_parallel_chats or 0))
    owner = _env_int("NM_PARTNER_OWNER_WORKERS", env)
    if owner is None:
        owner = _PROFILE_OWNER[kind]
        if max_parallel_chats:
            owner = max(owner, min(8, int(max_parallel_chats)))
    return {"profile": kind, "workers": max(1, workers),
            "owner_workers": max(1, owner),
            "capabilities": list(CAPABILITIES),
            "capability_invariant": True}


def owner_workers(max_parallel_chats: int = 0, *,
                  env: Any = None) -> int:
    """Width of the reserved owner-interactive pool (see sizing)."""
    return int(partner_sizing(
        env=env, max_parallel_chats=max_parallel_chats)["owner_workers"])


# ── learning (true labels, fail-open) ────────────────────────────

def record_partner_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: Optional[float] = None,
                           status: Optional[str] = None) -> dict[str, Any]:
    """Record one partner outcome into department learning.

    True labels: pass ``status="errored"`` for exceptions,
    ``"denied"`` for blocked/held routes (access-path slice),
    ``"stale"`` for abandoned work, ``"permission"`` for a grant
    with no work outcome yet (never success), ``"pending"`` for
    parked work. Fail-open: never raises into a turn.
    """
    try:
        from nomorals.core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, str(action or "partner"),
                              bool(success), detail=detail,
                              latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - learning never breaks a turn
        _log.debug("partner learning record failed", exc_info=True)
        return {"department": DEPARTMENT, "recorded": False}


def learning_stats() -> dict[str, Any]:
    """Department-learning stats + evolution targets, consumed back."""
    try:
        from nomorals.core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(
                    limit=10, department=DEPARTMENT)}
    except Exception as exc:  # noqa: BLE001 - honest unwired receipt
        return {"stats": {"known": False}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


# ── pipeline (per-chat FIFO, owner lane, fairness) ───────────────

class PartnerPipeline:
    """Department pipeline on priority lanes.

    Per-chat FIFO via lane keys, parallel across chats, owner work
    on the reserved interactive lane, slow/background work below
    standard so it can never starve a group or a command. Aging
    (in the lane executor) bounds every wait; backpressure rejects
    honestly instead of queueing without limit.
    """

    def __init__(self, *, workers: Optional[int] = None,
                 owner_reserve: Optional[int] = None,
                 profile: str = "", env: Any = None) -> None:
        from nomorals.core.lanes import PriorityLaneExecutor
        sizing = partner_sizing(profile, env=env)
        self._sizing = sizing
        self._lanes = PriorityLaneExecutor(
            workers if workers is not None else sizing["workers"],
            interactive_reserve=(
                owner_reserve if owner_reserve is not None
                else min(sizing["owner_workers"],
                         max(1, sizing["workers"] - 1))),
            # Partner turns are io-dominant but submit() is a generic
            # door: pool stays honest unknown, callers declare per job.
            work_kind="unknown")
        self._lock = threading.Lock()
        self._submitted = 0
        self._completed = 0
        self._failed = 0

    @property
    def sizing(self) -> dict[str, Any]:
        return dict(self._sizing)

    def submit(self, fn: Callable[..., Any], *args: Any,
               chat_key: str = "", owner: bool = False,
               background: bool = False,
               action: str = "turn", work_kind: str = "",
               **kwargs: Any) -> Future:
        """Queue one unit of partner work; returns a Future.

        Same ``chat_key`` = FIFO serial inside that conversation;
        different keys run in parallel. ``owner=True`` rides the
        reserved interactive lane. Outcomes teach department
        learning under true labels (errored on exception).
        """
        from nomorals.core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        started = time.monotonic()

        def _run() -> Any:
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                with self._lock:
                    self._failed += 1
                record_partner_outcome(
                    action, False, status="errored",
                    detail=f"{type(exc).__name__}: {exc}"[:200],
                    latency_ms=(time.monotonic() - started) * 1000)
                raise
            with self._lock:
                self._completed += 1
            record_partner_outcome(
                action, True,
                latency_ms=(time.monotonic() - started) * 1000)
            return result

        with self._lock:
            self._submitted += 1
        key = f"chat:{chat_key}" if chat_key else None
        # cpu/blocking must submit fn itself: the _run wrapper is a
        # closure, and closures are refused for blocking / cannot
        # cross to a process for cpu.  Metrics ride a done callback
        # on that path; io/unknown keep the wrapper exactly as before.
        from nomorals.core.lanes import normalize_work_kind
        if work_kind and normalize_work_kind(work_kind) in (
                "cpu", "blocking_native"):
            future = self._lanes.submit(
                fn, *args, priority=priority, key=key,
                work_kind=work_kind, **kwargs)

            def _record(done: Future) -> None:
                failed = done.cancelled() or \
                    done.exception() is not None
                with self._lock:
                    if failed:
                        self._failed += 1
                    else:
                        self._completed += 1
                record_partner_outcome(
                    action, not failed,
                    detail="" if not failed else "errored",
                    latency_ms=(time.monotonic() - started) * 1000)
            future.add_done_callback(_record)
            return future
        return self._lanes.submit(
            _run, priority=priority, key=key, work_kind=work_kind)

    def run_many(self, items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """Run item dicts in parallel; results in input order.

        Each item: ``{fn, args?, kwargs?, chat_key?, owner?,
        background?, action?}``. One item's failure is its own
        receipt (``ok: False, error: …``), never the batch's.
        """
        futures = []
        for item in items:
            futures.append(self.submit(
                item["fn"], *(item.get("args") or ()),
                chat_key=str(item.get("chat_key") or ""),
                owner=bool(item.get("owner")),
                background=bool(item.get("background")),
                action=str(item.get("action") or "turn"),
                **(item.get("kwargs") or {})))
        out: list[dict[str, Any]] = []
        for fut in futures:
            try:
                out.append({"ok": True, "result": fut.result()})
            except Exception as exc:  # noqa: BLE001 - per-item receipt
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        with self._lock:
            counts = {"submitted": self._submitted,
                      "completed": self._completed,
                      "failed": self._failed}
        return {**counts, "sizing": dict(self._sizing),
                "lanes": self._lanes.stats()}

    def shutdown(self, wait: bool = True) -> None:
        self._lanes.shutdown(wait=wait)

    def __enter__(self) -> "PartnerPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


def run_parallel(items: Sequence[dict[str, Any]], *,
                 workers: Optional[int] = None) -> list[dict[str, Any]]:
    """One-shot parallel batch on a fresh pipeline (see run_many)."""
    with PartnerPipeline(workers=workers) as pipe:
        return pipe.run_many(items)


# ── metrics / health / doctor ────────────────────────────────────

def metrics() -> dict[str, Any]:
    """Department metrics: roster, sizing, failures, learning."""
    failures: dict[str, Any] = {"known": False}
    try:
        from .failures import (failure_count, group_failures,
                               recent_failures)
        failures = {"known": True, "total": failure_count(),
                    "groups": [{"site": f.site, "exc_type": f.exc_type,
                                "count": n}
                               for f, n in group_failures(
                                   recent_failures(limit=1000))[:20]]}
    except Exception as exc:  # noqa: BLE001
        failures = {"known": False,
                    "error": f"{type(exc).__name__}: {exc}"}
    return {"schema": SCHEMA, "department": DEPARTMENT,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "capabilities": list(CAPABILITIES),
            "sizing": partner_sizing(), "failures": failures,
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    """One verdict: roster complete, sizing sane, learning wired."""
    qa = qa_self_check()
    learn = learning_stats()
    checks = {
        "roster_complete": qa["ok"],
        "owner_lane_not_single": partner_sizing()["owner_workers"] >= 2
        or _env_int("NM_PARTNER_OWNER_WORKERS") is not None,
        "learning_wired": "error" not in learn,
        "capability_invariant": all(
            capability_matrix(p)["capabilities"] == list(CAPABILITIES)
            for p in PROFILE_KINDS),
    }
    return {"schema": SCHEMA, "department": DEPARTMENT,
            "ok": all(checks.values()), "checks": checks,
            "qa": qa, "learning": learn}


def doctor() -> dict[str, Any]:
    """Health + metrics + the next actions when something is off."""
    report = health()
    actions = []
    if not report["checks"]["roster_complete"]:
        actions.append("assign every module/capability a specialist "
                       "(see qa problems)")
    if not report["checks"]["learning_wired"]:
        actions.append("department learning unwired: check "
                       "nomorals.core.department_learning")
    if not report["checks"]["owner_lane_not_single"]:
        actions.append("owner lane is a single worker: widen via "
                       "NM_PARTNER_OWNER_WORKERS")
    return {**report, "metrics": metrics(), "next_actions": actions}


def department_status() -> dict[str, Any]:
    """Compact status for PartnerRuntime.status() (additive key)."""
    try:
        report = health()
        return {"ok": report["ok"], "checks": report["checks"],
                "specialists": len(SPECIALISTS),
                "sizing": partner_sizing(),
                "learning": report["learning"].get("stats", {})}
    except Exception as exc:  # noqa: BLE001 - status never breaks
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ── QA / standalone proof ────────────────────────────────────────

def qa_self_check() -> dict[str, Any]:
    """Roster completeness + label honesty + sizing invariants."""
    problems: list[str] = []
    covered_modules: set[str] = set()
    covered_caps: set[str] = set()
    for spec in SPECIALISTS:
        covered_modules.update(spec.units)
        covered_caps.update(spec.capabilities)
        if not spec.entrypoint or not spec.description:
            problems.append(f"specialist {spec.name} lacks "
                            "entrypoint/description")
    for module in MODULES:
        if module not in covered_modules:
            problems.append(f"module {module} has no specialist")
    for cap in CAPABILITIES:
        if cap not in covered_caps:
            problems.append(f"capability {cap} has no specialist")
    # Disk truth: a module file nobody rostered fails QA.
    try:
        on_disk = {p.stem for p in Path(__file__).parent.glob("*.py")}
        for module in sorted(on_disk - set(MODULES)):
            problems.append(f"module {module} on disk, not in MODULES")
        for module in sorted(set(MODULES) - on_disk):
            problems.append(f"module {module} in MODULES, not on disk")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"disk check failed: {exc}")
    # True-label honesty via the shared classifier.
    try:
        from nomorals.core.department_learning import classify_outcome
        expectations = [
            (classify_outcome(False, status="errored"), "errored"),
            (classify_outcome(False, status="denied"), "denied"),
            (classify_outcome(False, status="stale"), "stale"),
            (classify_outcome(True, status="permission"), "permission"),
        ]
        for got, want in expectations:
            if got != want:
                problems.append(f"label {want} classified as {got}")
        if classify_outcome(True, status="permission") == "success":
            problems.append("permission classified as success")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"label check failed: {exc}")
    # Capability invariant across profiles; owner lane floor.
    for profile in PROFILE_KINDS:
        if capability_matrix(profile)["capabilities"] != list(CAPABILITIES):
            problems.append(f"capabilities differ on {profile}")
        if partner_sizing(profile, env={})["owner_workers"] < 2:
            problems.append(f"owner lane single on {profile}")
    return {"ok": not problems, "problems": problems,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "capabilities": len(CAPABILITIES)}


def speed_proof(*, groups: int = 20, per_group: int = 3,
                slow_s: float = 0.05) -> dict[str, Any]:
    """Saturation proof: owner never waits behind groups/background.

    Saturates the pipeline with slow group turns + background work,
    then measures an owner command's wait, per-chat FIFO order,
    and group fairness (every group completes). Machinery-only
    fakes; no real traffic.
    """
    order: dict[str, list[int]] = {}
    lock = threading.Lock()

    def slow_turn(chat: str, n: int) -> str:
        time.sleep(slow_s)
        with lock:
            order.setdefault(chat, []).append(n)
        return f"{chat}:{n}"

    with PartnerPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.monotonic()
        futures = []
        for g in range(groups):
            for n in range(per_group):
                futures.append(pipe.submit(
                    slow_turn, f"group-{g}", n,
                    chat_key=f"group-{g}", action="proof_group_turn"))
        for i in range(16):
            futures.append(pipe.submit(
                slow_turn, f"bg-{i}", 0, chat_key=f"bg-{i}",
                background=True, action="proof_background"))
        owner_started = time.monotonic()
        owner_result = pipe.submit(
            lambda: "owner-ok", chat_key="owner", owner=True,
            action="proof_owner_command").result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        results = [f.result(timeout=30) for f in futures]
        elapsed = time.monotonic() - started
        stats = pipe.stats()
    serial = (groups * per_group + 16) * slow_s
    fifo_ok = all(order.get(f"group-{g}") == list(range(per_group))
                  for g in range(groups))
    return {"ok": owner_result == "owner-ok" and fifo_ok
            and len(results) == groups * per_group + 16,
            "groups": groups, "per_group": per_group,
            "elapsed_s": round(elapsed, 3),
            "serial_s": round(serial, 3),
            "speedup": round(serial / elapsed, 2) if elapsed else None,
            "owner_wait_s": round(owner_wait, 4),
            "per_chat_fifo": fifo_ok,
            "all_groups_completed": fifo_ok,
            "stats": stats}


def fairness_proof(*, groups: int = 12) -> dict[str, Any]:
    """One noisy group cannot starve the others or the owner."""
    done: dict[str, int] = {}
    lock = threading.Lock()

    def turn(chat: str) -> None:
        time.sleep(0.02)
        with lock:
            done[chat] = done.get(chat, 0) + 1

    with PartnerPipeline(workers=6, owner_reserve=2) as pipe:
        futures = [pipe.submit(turn, "noisy", chat_key="noisy",
                               action="proof_noisy")
                   for _ in range(30)]
        for g in range(groups):
            futures.append(pipe.submit(
                turn, f"group-{g}", chat_key=f"group-{g}",
                action="proof_group_turn"))
        owner_started = time.monotonic()
        pipe.submit(lambda: None, chat_key="owner", owner=True,
                    action="proof_owner_command").result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        for fut in futures:
            fut.result(timeout=30)
    quiet_done = all(done.get(f"group-{g}") == 1 for g in range(groups))
    return {"ok": quiet_done and done.get("noisy") == 30,
            "noisy_completed": done.get("noisy", 0),
            "quiet_groups_completed": quiet_done,
            "owner_wait_s": round(owner_wait, 4)}


def demo() -> dict[str, Any]:
    """Machinery-only demo: parallel batch with one failure, labels."""
    items = [
        {"fn": lambda: "group-a reply", "chat_key": "a",
         "action": "demo_turn"},
        {"fn": lambda: "group-b reply", "chat_key": "b",
         "action": "demo_turn"},
        {"fn": lambda: (_ for _ in ()).throw(RuntimeError("boom")),
         "chat_key": "c", "action": "demo_turn"},
        {"fn": lambda: "owner reply", "chat_key": "owner",
         "owner": True, "action": "demo_owner"},
    ]
    results = run_parallel(items, workers=4)
    record_partner_outcome("demo_denied", False, status="denied",
                           detail="route held by brain gate")
    record_partner_outcome("demo_permission", True,
                           status="permission",
                           detail="approval granted, work not run yet")
    return {"machinery_only": True, "results": [
                {"ok": r["ok"],
                 "result": r.get("result"), "error": r.get("error")}
                for r in results],
            "learning": learning_stats()}


def self_test() -> dict[str, Any]:
    """Full standalone self-proof; ok only if every check passes."""
    qa = qa_self_check()
    speed = speed_proof(groups=12, per_group=2, slow_s=0.03)
    fairness = fairness_proof(groups=8)
    demo_result = demo()
    checks = {
        "qa": qa["ok"],
        "speed_owner_lane": speed["ok"] and speed["owner_wait_s"] < 0.5,
        "fairness": fairness["ok"],
        "demo_failure_isolated": (
            [r["ok"] for r in demo_result["results"]]
            == [True, True, False, True]),
        "health": health()["ok"],
    }
    return {"ok": all(checks.values()), "checks": checks, "qa": qa,
            "speed": {k: speed[k] for k in (
                "elapsed_s", "serial_s", "speedup", "owner_wait_s",
                "per_chat_fifo")},
            "fairness": fairness}


#: Surface spec for the coordinator (registry/CLI wiring is theirs;
#: this department does not edit the registry or cmdline dispatch).
TOOL_SPEC = {
    "name": "partner_department",
    "description": "Partner department studio: roster, health, "
                   "metrics, learning stats/evolution targets, QA, "
                   "speed/fairness proof. Advises; never gates owner.",
    "actions": ["health", "metrics", "learning", "qa", "doctor",
                "specialists", "self-test", "speed-proof",
                "fairness", "demo"],
    "entrypoint": "nomorals.agents.partner.department."
                  "run_partner_department",
    "cli": "nm partner department <action>  (proposed; coordinator "
           "wires cmdline) — standalone today: python -m "
           "nomorals.agents.partner.department <action>",
    "env": ["NM_PARTNER_WORKERS", "NM_PARTNER_OWNER_WORKERS"],
}


def run_partner_department(action: str = "health") -> dict[str, Any]:
    """Dispatch one department action (tool/CLI surface seam)."""
    actions: dict[str, Callable[[], dict[str, Any]]] = {
        "health": health, "metrics": metrics,
        "learning": learning_stats, "qa": qa_self_check,
        "doctor": doctor, "self-test": self_test, "demo": demo,
        "speed-proof": speed_proof, "fairness": fairness_proof,
        "specialists": lambda: {"specialists": specialist_registry()},
    }
    fn = actions.get(str(action or "health").strip().lower())
    if fn is None:
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": sorted(actions)}
    result = fn()
    record_partner_outcome(f"department_{action}",
                           bool(result.get("ok", True)),
                           status=None if result.get("ok", True)
                           else "errored")
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone entry: ``python -m nomorals.agents.partner.department``."""
    parser = argparse.ArgumentParser(
        prog="partner-department",
        description="Partner department studio (standalone proof).")
    parser.add_argument("action", nargs="?", default="self-test",
                        choices=["health", "metrics", "learning", "qa",
                                 "doctor", "specialists", "self-test",
                                 "demo", "speed-proof", "fairness"])
    args = parser.parse_args(argv)
    result = run_partner_department(args.action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
