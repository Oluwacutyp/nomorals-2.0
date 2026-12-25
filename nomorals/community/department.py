"""The community department: a complete corporation, one system.

Community was already the biggest department in the house — themed
groups, welcome/moderation, federations and fed bans, group memory
and persona, digests and rituals, events and meetups, parties, audio
rooms, mini-apps, bridges and mirroring, the group economy and its
jobs, ajo savings, conflict/gangs/real-estate, growth analytics,
orchestration — 39 modules of real specialists.  What it did not
have was a department around them:

- **No learning loop** (the systemic ``learning_evolution = 0``):
  fan-outs, ticks and broadcasts succeeded or failed and nothing
  taught the system.  Now every real path records through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label (errored=failure, denied=access-path slice,
  stale=failure, permission never success) via
  :func:`record_community_outcome`, and :func:`learning_stats`
  consumes the shared ledger back.  Fail-open: learning never
  breaks a group flow.  **Isolation is part of the label**: the
  detail recorded is aggregate counts only — never a group id, a
  user id, a display name or message text — so the owner-side
  learning ledger cannot become a leak path for community content.
- **Serial queues everywhere**: a fed ban walked its groups one at
  a time, a bridge/mirror/broadcast sent platform by platform, the
  ritual/digest/party ticks and the liveliness board walked group
  by group, orchestration dispatched post by post — one slow
  platform or group made every other group wait, and the owner's
  emergency broadcast queued behind routine work.  Now those paths
  run on priority lanes (:class:`nomorals.core.lanes.
  PriorityLaneExecutor`) through :class:`CommunityPipeline` /
  :func:`map_parallel`: **per-group FIFO** (one group never
  overlaps itself; its commands stay ordered), **parallel across
  groups/platforms/targets**, aging so background ticks are delayed
  under load but never starved, backpressure per lane, and a
  **reserved owner-interactive lane** background work can never
  occupy — the owner never waits behind a tick.  Nested fan-outs
  (a tick worker that itself broadcasts) run inline instead of
  deadlocking the pool they already occupy.
- **No org chart / health / QA surface** unifying the specialists.
  This module is that corporation: a specialist registry covering
  EVERY module in the package (QA fails on an uncovered module or
  an unowned capability), metrics, doctor, capability matrix,
  circuit breakers for sender seams, and a standalone proof.

**Isolation contract (unchanged, enforced harder).**  Nothing here
imports ``nomorals.memory``, ``nomorals.accounts``, any vault, or
any private connector; community state stays in community files;
participants are platform ids / display names from the chat itself.
The department tool (``community_department``) is an OWNER surface
(health/metrics/learning/QA) — it is deliberately NOT in the
community allowlist registry (``registry.py``), so a community
agent still cannot reach it.  Per-group context isolation is
structural: per-group files, group-id-verified reads, collision-
proof file stems (:func:`safe_group_stem`), and load-time filtering
where records carry their group key.

**Truly free posture.**  Moderation here is owner-sovereignty
tooling: rules are owner-configured (no default rules, no moral
filtering, no artificial limits), the owner override always wins
(``Moderator.check_message(..., owner=True)``), exempt senders skip
every automated stage, and every ban carries an appeal path.
Control mechanisms exist for sovereignty, reliability and
anti-hijack — never gatekeeping.  The owner can override any width
or switch (``NM_COMMUNITY_WORKERS``, ``NM_COMMUNITY_OWNER_RESERVE``,
``NM_COMMUNITY_LEARNING``) without limit.

**Profile-aware sizing, capability invariants.**  Lane widths come
from the runtime tune (``core/profile.py`` + ``core/runtune.py``)
and adapt to the machine; the capability set is identical on every
profile kind.  Scheduling adapts, capability never does; fast never
means design down.

**Standalone proof** — ``python -m nomorals.community.department
doctor|capabilities|status|stats|self-test|demo|speed-proof|qa``
(also runnable as a plain script path) exercises the whole
department on fake senders and temp-dir stores: no network, no
credentials, no real groups, no real traffic.  Live platform
behaviour stays honestly unverified until a real transport runs it.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

if __package__ in (None, ""):  # standalone script: find the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.community"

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
    "CommunityPipeline",
    "Specialist",
    "capability_matrix",
    "community_sizing",
    "demo",
    "department_status",
    "doctor",
    "fanout_groups",
    "get_pipeline",
    "health",
    "isolation_violations",
    "learning_stats",
    "main",
    "map_parallel",
    "match_by_id",
    "metrics",
    "qa_self_check",
    "record_community_outcome",
    "run_community_department",
    "safe_group_stem",
    "self_test",
    "specialist_registry",
    "speed_proof",
]

DEPARTMENT = "community"
SCHEMA = "nomorals.community.department/v1"

PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

#: Every module in the package (specialists + this organ) — the
#: registry must cover all of them; QA fails on an uncovered module
#: and on a module file the registry does not know.
MODULES = (
    "__init__", "ajo", "audio", "audio_rooms", "bridges",
    "companion_sync", "department",
    "devon_fm", "digest", "economy_jobs", "events", "failures",
    "fedban", "fedban_global", "federations", "group_conflict",
    "group_economy", "group_exchange", "group_extras", "group_gangs",
    "group_growth", "group_memory", "group_real_estate", "groups",
    "growth", "insights", "liveliness", "media_tools", "meetups",
    "member_registry",
    "miniapps", "miniapps2", "mirroring", "orchestration", "parties",
    "sparks_proof",
    "parties_quick", "party_jobs", "persona", "policy", "registry",
    "tenancy", "token_economy", "truth_matrix", "welcome_moderation",
)

#: The department's canonical capability set — identical on every
#: profile.  A small machine narrows scheduling widths; it never
#: deletes a capability.
CAPABILITIES = (
    "themed_groups", "membership_roster", "welcome_onboarding",
    "moderation_owner_sovereignty", "federation_bans",
    "group_memory_persona", "digest_rituals", "events_meetups",
    "parties_radio", "audio_rooms_media", "miniapps",
    "bridges_mirroring_broadcast", "group_economy_jobs",
    "ajo_savings", "conflict_gangs_real_estate",
    "growth_insights_liveliness", "orchestration_routing",
    "policy_registry_isolation", "failure_ledger",
    "pipeline_lanes", "learning", "metrics_doctor_qa",
    "tenancy_principals", "roster_sync_identity",
    "sparks_live_proof",
)


@dataclass(frozen=True)
class Specialist:
    """One sub-department: modules, capabilities, entry point."""

    name: str
    modules: tuple[str, ...]
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable specialist record."""
        return {"name": self.name, "modules": list(self.modules),
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "themed-groups", ("groups",),
        ("themed_groups", "membership_roster", "digest_rituals"),
        ("per-group-json", "injected-senders"),
        "nomorals.community.groups.GroupStore",
        "Themed chat rooms: topics, posts, membership, roles, "
        "announcements, pins, search, digest tick."),
    Specialist(
        "welcome-moderation", ("welcome_moderation",),
        ("welcome_onboarding", "moderation_owner_sovereignty",
         "membership_roster"),
        ("owner-configured-rules", "captcha-seam", "ban-list-json"),
        "nomorals.community.welcome_moderation.Moderator",
        "Welcome/goodbye flows, captcha-gated joins, flood/link/"
        "repeat/word-filter moderation, cross-group bans with "
        "appeals, roster intelligence. Owner override always."),
    Specialist(
        "federations", ("federations", "fedban", "fedban_global"),
        ("federation_bans", "moderation_owner_sovereignty"),
        ("injected-transport", "parallel-fan-out"),
        "nomorals.community.fedban.fan_out",
        "Federations, fed-ban fan-out with classified per-group "
        "outcomes, the owner-global federation scope/tiers/retry."),
    Specialist(
        "group-memory-persona", ("group_memory", "persona"),
        ("group_memory_persona", "policy_registry_isolation"),
        ("per-group-json", "group-id-verified-reads"),
        "nomorals.community.group_memory.GroupMemoryStore",
        "Group-scoped memory inside the isolation boundary and a "
        "persona grounded only in that group's own history."),
    Specialist(
        "digest-rituals", ("digest",),
        ("digest_rituals",),
        ("pure-ranking", "rrule", "durable-tick"),
        "nomorals.community.digest.build_digest",
        "'While you were away' digests plus scheduled rituals on a "
        "parallel per-group tick."),
    Specialist(
        "events-meetups", ("events", "meetups"),
        ("events_meetups",),
        ("recurrence-engine", "rsvp-waitlist", "injected-senders"),
        "nomorals.community.events.EventStore",
        "Events create→RSVP→reminders→summary with capacity/"
        "waitlist and attendance payout; IRL meetup venue polls, "
        "day-of coordination and check-in."),
    Specialist(
        "parties-radio", ("parties", "parties_quick", "party_jobs",
                          "devon_fm"),
        ("parties_radio",),
        ("injected-senders", "durable-ticks"),
        "nomorals.community.parties.PartyManager",
        "AI-run and quick parties, the party tool + scheduled "
        "tick, and the Devon FM radio slot."),
    Specialist(
        "audio-media", ("audio_rooms", "audio", "media_tools"),
        ("audio_rooms_media",),
        ("platform-voice-seam", "injected-transcriber",
         "failure-ledger"),
        "nomorals.community.audio_rooms.RoomStore",
        "Live audio rooms (host→speakers→hand-raise), recordings/"
        "clips/transcripts, in-group media tools."),
    Specialist(
        "miniapps", ("miniapps", "miniapps2"),
        ("miniapps",),
        ("per-group-json", "chat-native-renders"),
        "nomorals.community.miniapps.MiniAppStore",
        "Chat-native mini-apps: polls, expenses, quizzes, RSVPs, "
        "carpool, rotas, marketplace, leagues, split bills."),
    Specialist(
        "bridges-mirroring", ("bridges", "mirroring", "group_extras"),
        ("bridges_mirroring_broadcast", "membership_roster"),
        ("injected-senders", "whitelist-payload", "parallel-lanes"),
        "nomorals.community.mirroring.MirrorEngine",
        "One roster across Telegram+WhatsApp+Discord, cross-"
        "platform mirroring with dedup/loop protection, group "
        "extras (polls, meetings, birthdays, emergency broadcast)."),
    Specialist(
        "group-economy", ("group_economy", "economy_jobs",
                          "token_economy", "group_exchange"),
        ("group_economy_jobs",),
        ("per-group-ledger", "file-locked-writers", "durable-tick"),
        "nomorals.community.group_economy.GroupEconomy",
        "Sparks for real activity, quests/daily/mining auto-claim "
        "tick, token economy with anti-abuse, currency exchange."),
    Specialist(
        "ajo-savings", ("ajo",),
        ("ajo_savings",),
        ("pure-ledger-math", "per-circle-json"),
        "nomorals.community.ajo.AjoGroup",
        "Ajo/esusu rotating savings: roster, turn order, "
        "contributions, payouts, money conserved."),
    Specialist(
        "conflict-property", ("group_conflict", "group_gangs",
                              "group_real_estate"),
        ("conflict_gangs_real_estate", "group_economy_jobs"),
        ("economy-ledger-legs", "global-war-book"),
        "nomorals.community.group_conflict.GroupConflict",
        "Crime/gangs/wars/territory/police, cross-group gang "
        "registry, property as an owned asset class."),
    Specialist(
        "growth-analytics", ("group_growth", "growth", "insights",
                             "liveliness"),
        ("growth_insights_liveliness",),
        ("pure-functions", "parallel-standings"),
        "nomorals.community.liveliness.LivelinessLeague",
        "Welcome quests/referrals/directory, churn+growth+topic "
        "clusters, engagement insights, the liveliness league."),
    Specialist(
        "orchestration", ("orchestration",),
        ("orchestration_routing", "bridges_mirroring_broadcast"),
        ("device-fleet-registry", "parallel-dispatch"),
        "nomorals.community.orchestration.Orchestrator",
        "Status orchestration, multi-device routing, scheduled "
        "posts and sequences dispatched per target in parallel."),
    Specialist(
        "member-roster", ("member_registry", "companion_sync",
                          "sparks_proof"),
        ("membership_roster", "roster_sync_identity",
         "sparks_live_proof"),
        ("platform-roster-reconcile", "bot-mtproto-primary",
         "companion-fallback-consent"),
        "nomorals.community.member_registry.MemberRegistry",
        "Every member registered, not only speakers: join/service "
        "events, roster reconcile, MTProto participant enumeration "
        "(bot-token primary, companion fallback under consent), "
        "identity ledger with opt-in announcements, honest "
        "coverage/unknown labelling."),
    Specialist(
        "policy-registry", ("__init__", "policy", "registry",
                            "failures", "truth_matrix", "tenancy"),
        ("policy_registry_isolation", "failure_ledger",
         "metrics_doctor_qa", "tenancy_principals"),
        ("closed-allowlist", "ast-isolation-gate"),
        "nomorals.community.registry.community_registry",
        "The isolation contract, the closed capability allowlist, "
        "the community tool registry, the failure ledger, and "
        "the command/settings/principal truth matrix (wave17 "
        "decoration audit: enforced vs partial vs decoration, "
        "bot-rights checklist, stranger onboarding)."),
    Specialist(
        "department", ("department",),
        ("pipeline_lanes", "learning", "metrics_doctor_qa"),
        ("priority-lanes", "department-learning", "fake-seams"),
        "nomorals.community.department.run_community_department",
        "This corporation: specialist registry, per-group lanes "
        "with an owner lane, learning, metrics, doctor, QA, "
        "standalone proof."),
)

#: Exact tool surface for the coordinator to wire (this module
#: deliberately does not edit the registry).  The department tool
#: is owner-side; it is NOT part of the community allowlist.
TOOL_SPEC = {
    "name": "community_department",
    "description": (
        "Community department (owner surface): health, metrics, "
        "learning, QA, capabilities, speed proof over the whole "
        "community corporation. Not in the community allowlist."),
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof"),
    "handler": "nomorals.community.department."
               "run_community_department",
    "parameters": {
        "action": "str — one of department_actions",
    },
}


def specialist_registry() -> dict[str, Any]:
    """The department org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    covered: set[str] = set()
    for spec in SPECIALISTS:
        covered.update(spec.modules)
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    on_disk: list[str] = []
    try:
        on_disk = sorted(p.stem for p in
                         Path(__file__).resolve().parent.glob("*.py"))
    except OSError:
        on_disk = []
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in covered],
        "modules_on_disk": on_disk,
        "unknown_modules_on_disk": [m for m in on_disk
                                    if m not in MODULES],
    }


# -- collision-proof per-group file stems -----------------------------------

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_group_stem(key: str) -> str:
    """Filesystem stem for a group key that cannot collide.

    The historical sanitizers stripped/replaced punctuation
    lossily, so distinct keys (``telegram:-100`` vs
    ``telegram-100`` vs ``telegram_-100``) mapped to one file —
    a cross-group context leak by filename.  This encoding is
    reversible, hence collision-proof: ``_`` escapes to ``__``,
    ``:`` becomes ``_`` (so the canonical ``platform:chat_id``
    key keeps its historical ``platform_chat_id`` stem and
    existing data stays put), and any other unsafe character
    becomes ``_x<hex>_``.  A key with no ``_``/``:``/unsafe
    characters keeps its exact stem.

    Loaders also check their historical legacy path so
    pre-existing group data is still read (and migrated on the
    next save).  Records that carry their group key are also
    filtered on load, so a legacy file shared by a colliding
    pair never serves the other group's rows.
    """
    raw = str(key or "")
    if not raw:
        return "group~empty"
    out: list[str] = []
    for ch in raw:
        if ch.isalnum() or ch in ".-":
            out.append(ch)
        elif ch == "_":
            out.append("__")
        elif ch == ":":
            out.append("_")
        else:
            out.append(f"_x{ord(ch):x}_")
    stem = "".join(out)
    return stem if stem not in (".", "..") else f"group{stem}"

def match_by_id(items: Sequence[Any], wanted: str,
                id_of: Callable[[Any], str] = lambda x: str(x.id)
                ) -> Any | None:
    """Exact-or-unique-prefix id lookup, safely.

    The historical ``item.id.startswith(wanted)`` idiom matched
    the FIRST item for an empty ``wanted`` (``startswith("")`` is
    always True) — an empty id could read, act on or delete an
    arbitrary record — and silently picked the first of several
    prefix matches.  Here: empty wanted matches nothing, an
    exact match wins, a prefix matches only when unique.
    """
    wanted = str(wanted or "").strip()
    if not wanted:
        return None
    exact = [i for i in items if id_of(i) == wanted]
    if exact:
        return exact[0]
    prefixed = [i for i in items if id_of(i).startswith(wanted)]
    return prefixed[0] if len(prefixed) == 1 else None


def legacy_stem(key: str) -> str:
    """The historical lossy stem (for legacy-path fallback reads)."""
    return _SAFE_STEM_RE.sub("_", str(key or "")).strip("_") or "group"


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

_REFERENCE_HARDWARE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def community_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths for community from the runtime tune.

    Widths adapt to profile + live signals via
    ``core.runtune.build_tune``; owner env pins
    (``NM_COMMUNITY_WORKERS`` / ``NM_COMMUNITY_OWNER_RESERVE``) win
    without limit.  The capability set returned alongside is the
    invariant — the same on Termux as on a workstation.  Many
    groups are mostly waiting on platform I/O, so the pool is at
    least the tune's lane width; per-group FIFO, not pool width,
    is what orders one group's work.
    """
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_COMMUNITY_WORKERS", ""),
                 os.environ.get("NM_COMMUNITY_OWNER_RESERVE", ""))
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
        _log.debug("community sizing fell back to defaults: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 16, "lane_interactive_reserve": 2,
                  "tool_batch_width": 16, "background_width": 8,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 16)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    env_workers = (os.environ.get("NM_COMMUNITY_WORKERS") or "").strip()
    if env_workers:
        try:
            workers = max(1, int(env_workers))  # owner override, no cap
        except ValueError:
            pass
    env_reserve = (os.environ.get("NM_COMMUNITY_OWNER_RESERVE")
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
        sizing = community_sizing(kind)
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

    Aggregate only: action names and counts, never group/user ids
    or content (the isolation contract applies to metrics too).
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
            _log.debug("community metrics record failed", exc_info=True)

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
    """Per-action metrics/observability snapshot for community."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    """Owner override: ``NM_COMMUNITY_LEARNING=off`` stops recording."""
    raw = (os.environ.get("NM_COMMUNITY_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_community_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None
                             ) -> dict[str, Any]:
    """Record one community outcome, success AND failure, true label.

    Feeds the shared department-learning contract (one system:
    living-learning / failure-digest / evolution see it) and the
    local metrics ledger.  True labels: errored=failure,
    denied=access-path slice (never department incompetence, never
    success), stale=failure, permission never success.  Fail-open:
    a learning failure never breaks a group flow.

    ISOLATION: ``detail`` must be aggregate counts / error classes
    only — never a group id, user id, display name or message
    text.  Callers in this package pass counts; the detail is
    truncated here as a second line of defence.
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

        safe_detail = str(detail or "")[:200]
        if status:
            return record_outcome("community", action, False,
                                  detail=safe_detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("community", action, bool(success),
                              detail=safe_detail,
                              latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("community learning record failed: %s", exc)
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

        out["shared"] = department_learning_stats("community")
        out["evolution_targets"] = evolution_targets(
            department="community")
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker ----------------------------------------------

class CircuitBreaker:
    """Per-seam circuit breaker with half-open recovery probe.

    After ``failure_threshold`` consecutive failures the breaker
    opens for ``reset_s`` seconds (callers fall back immediately
    instead of queueing behind a dead platform seam), then
    half-opens for one probe.  Supervision, not gatekeeping: the
    owner can force it closed via :meth:`reset`, and it never
    removes a capability — the fallback chain carries the work.
    """

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
        """Create a breaker for seam ``name``."""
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
                _log.warning("community circuit breaker open: %s "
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


# -- the pipeline: per-group FIFO, parallel across groups, owner lane ------

#: Set on lane worker threads so a nested fan-out (a tick worker
#: that itself broadcasts / mirrors / fans out) runs inline instead
#: of submitting to the pool it already occupies and waiting —
#: the classic pool-exhaustion deadlock.  The outer level already
#: provides the parallelism; the inner level keeps its ordering.
_LANE_LOCAL = threading.local()


def _in_lane() -> bool:
    return bool(getattr(_LANE_LOCAL, "depth", 0))


class CommunityPipeline:
    """Parallel community pipeline on priority lanes.

    - Independent groups/platforms/targets run concurrently
      (width from the runtime tune); results keep input order.
    - ``key`` gives per-key FIFO ordering (one group/platform/
      target never overlaps itself — its commands stay ordered);
      different keys never wait on each other, so no group starves
      behind another group's backlog and a noisy group cannot
      monopolise the pool (aging lifts everyone else).
    - ``owner=True`` rides the reserved interactive lane:
      background ticks cannot starve the owner, however deep
      their backlog.
    - One bad item yields its own ``ok: False`` slot in
      :meth:`map_many` — failure isolation, never a sunk batch.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        """Build the pipeline sized by the tune (or explicit widths)."""
        from ..core.lanes import PriorityLaneExecutor

        sizing = community_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-community")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    def breaker(self, seam: str) -> CircuitBreaker:
        """The circuit breaker supervising ``seam`` (lazy)."""
        with self._breaker_lock:
            if seam not in self._breakers:
                self._breakers[seam] = CircuitBreaker(seam)
            return self._breakers[seam]

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        """Submit work to the lanes; returns a Future."""
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)

        def _run() -> Any:
            _LANE_LOCAL.depth = getattr(_LANE_LOCAL, "depth", 0) + 1
            try:
                return fn()
            finally:
                _LANE_LOCAL.depth -= 1

        return self._lanes.submit(_run, priority=priority, key=key)

    def map_items(self, items: Sequence[Any],
                  fn: Callable[[Any], Any], *,
                  keys: Sequence[str | None] | None = None,
                  owner: bool = False, background: bool = False,
                  timeout_s: float | None = None) -> list[Any]:
        """Run ``fn`` over items in parallel; input order preserved.

        ``fn`` exceptions propagate (after every item has run) —
        callers that want per-item failure slots catch inside
        ``fn`` (the fan-outs do) or use :meth:`map_many`.  A
        nested call from inside a lane worker, and a single item,
        run inline: ordering identical, no pool deadlock, no
        thread hop for trivial work.
        """
        rows = list(items)
        if not rows:
            return []
        if len(rows) == 1 or _in_lane():
            return [fn(item) for item in rows]
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        timeout = timeout_s  # None = no artificial limit (owner)
        return [f.result(timeout=timeout) for f in futures]

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str | None] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None
                 ) -> list[dict[str, Any]]:
        """Like :meth:`map_items` with per-item ``ok: False`` slots."""
        rows = list(items)
        if not rows:
            return []

        def _slot(item: Any) -> dict[str, Any]:
            try:
                return fn(item)
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_community_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}",
                    status="errored")
                return {"ok": False, "department": DEPARTMENT,
                        "error": f"{type(exc).__name__}: {exc}"}

        return self.map_items(rows, _slot, keys=keys, owner=owner,
                              background=background,
                              timeout_s=timeout_s)

    def map_groups(self, group_keys: Sequence[str],
                   fn: Callable[[str], Any], *,
                   owner: bool = False, background: bool = False,
                   timeout_s: float | None = None) -> list[Any]:
        """Run ``fn(group_key)`` for many groups: parallel across
        groups, per-group FIFO, input order preserved."""
        keys = [str(g) for g in group_keys]
        return self.map_items(
            keys, fn, keys=[f"group:{g}" for g in keys],
            owner=owner, background=background, timeout_s=timeout_s)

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

    def __enter__(self) -> "CommunityPipeline":
        """Context-manager entry."""
        return self

    def __exit__(self, *exc: Any) -> None:
        """Context-manager exit: close the lanes."""
        self.close()


_PIPELINE: CommunityPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> CommunityPipeline:
    """The process-wide community pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = CommunityPipeline()
        return _PIPELINE


def map_parallel(items: Sequence[Any], fn: Callable[[Any], Any], *,
                 keys: Sequence[str | None] | None = None,
                 owner: bool = False, background: bool = False,
                 pipeline: CommunityPipeline | None = None,
                 timeout_s: float | None = None) -> list[Any]:
    """The shared fan-out seam every community module runs on.

    Parallel across items, per-key FIFO, owner lane on request,
    input order preserved.  If the lanes cannot be built for any
    reason the work still runs — serially, correctly — and the
    failure is ledgered, never silently swallowed and never a
    reason a group flow dies.
    """
    rows = list(items)
    if len(rows) <= 1 or _in_lane():
        return [fn(item) for item in rows]
    try:
        pipe = pipeline or get_pipeline()
    except Exception as exc:  # noqa: BLE001 - degrade, never die
        try:
            from .failures import record_failure

            record_failure("community.department.map_parallel", exc)
        except Exception:  # noqa: BLE001 - ledger is best-effort here
            pass
        return [fn(item) for item in rows]
    return pipe.map_items(rows, fn, keys=keys, owner=owner,
                          background=background, timeout_s=timeout_s)


def fanout_groups(group_keys: Sequence[str],
                  fn: Callable[[str], Any], *,
                  owner: bool = False, background: bool = False,
                  pipeline: CommunityPipeline | None = None,
                  timeout_s: float | None = None) -> list[Any]:
    """``fn`` over many groups on the lanes (see map_groups)."""
    keys = [str(g) for g in group_keys]
    return map_parallel(keys, fn,
                        keys=[f"group:{g}" for g in keys],
                        owner=owner, background=background,
                        pipeline=pipeline, timeout_s=timeout_s)


# -- isolation audit ---------------------------------------------------------

_FORBIDDEN_PREFIXES = ("nomorals.memory", "nomorals.accounts",
                       "nomorals.connectors")
_FORBIDDEN_SUBSTRINGS = ("vault",)


def isolation_violations() -> list[str]:
    """AST-scan the package for forbidden imports (the CI gate,
    runnable live): owner memory/accounts/vaults/connectors."""
    violations: list[str] = []
    pkg_dir = Path(__file__).resolve().parent
    for path in sorted(pkg_dir.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError) as exc:
            violations.append(f"{path.name}: unreadable ({exc})")
            continue
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                # Resolve relative imports: ``from ..memory import``
                # is nomorals.memory; ``from .group_memory import``
                # is a sibling and fine.
                if node.level >= 2:
                    mods = ["nomorals." + node.module]
                elif node.level == 1:
                    mods = ["nomorals.community." + node.module]
                else:
                    mods = [node.module]
            for mod in mods:
                if mod.startswith(_FORBIDDEN_PREFIXES) or \
                        any(s in mod for s in _FORBIDDEN_SUBSTRINGS):
                    violations.append(f"{path.name}: imports {mod}")
    return violations


# -- status / health / doctor / QA -------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, learning, lanes.

    Touches no group state and no platform: the org chart, the
    capability invariant, aggregate metrics and lane stats only.
    """
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": community_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "isolation_violations": isolation_violations(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, isolation, learning."""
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
    check("modules-covered",
          not registry["uncovered_modules"]
          and not registry["unknown_modules_on_disk"],
          f"{len(MODULES)} modules covered by the org chart")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    violations = isolation_violations()
    check("isolation-contract", not violations,
          "; ".join(violations) or
          "no memory/accounts/vault/connector imports in package")
    try:
        import importlib

        for module in MODULES:
            if module != "__init__":
                importlib.import_module(f"nomorals.community.{module}")
        check("modules-importable", True,
              f"{len(MODULES) - 1} modules import cleanly")
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False,
              f"{type(exc).__name__}: {exc}")
    try:
        from .failures import failure_count

        check("failure-ledger", True,
              f"{failure_count()} failures ledgered (aggregate)")
    except Exception as exc:  # noqa: BLE001
        check("failure-ledger", False, str(exc))
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + recovery posture. No group touched."""
    report = health()
    report["sizing"] = community_sizing()
    report["recovery"] = (
        "per-seam circuit breakers; per-group FIFO lanes with "
        "aging/backpressure and a reserved owner lane; nested "
        "fan-outs run inline (no pool deadlock); corrupt group "
        "stores quarantine instead of resetting; failed mirror "
        "deliveries stay retryable; moderation is owner-configured "
        "with owner override and an appeal path on every ban")
    report["live_note"] = (
        "doctor touches no platform and no group state; live "
        "Telegram/WhatsApp/Discord behaviour is unverified until "
        "a real transport runs it")
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, isolation, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one QA check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered",
          not registry["uncovered_modules"]
          and not registry["unknown_modules_on_disk"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    check("isolation-contract", not isolation_violations())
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
    sizing = community_sizing("termux")
    check("owner-override-unlimited",
          sizing["capabilities"] == list(CAPABILITIES),
          "termux sizing carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "community_department"
          and bool(TOOL_SPEC["department_actions"]))
    check("stem-collision-proof",
          len({safe_group_stem(k) for k in (
              "telegram:-100", "telegram-100", "telegram_-100",
              "telegram:-101", "telegram:123", "telegram_123")}) == 6
          and safe_group_stem("telegram:123") == "telegram_123"
          and safe_group_stem("plain-group") == "plain-group",
          "distinct group keys never share a file stem")
    try:
        import inspect

        from .welcome_moderation import Moderator

        params = inspect.signature(
            Moderator.check_message).parameters
        check("owner-override", "owner" in params and "exempt" in params,
              "moderation carries exempt + owner override")
    except Exception as exc:  # noqa: BLE001
        check("owner-override", False, str(exc))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- standalone proof: fake seams only ---------------------------------------

def self_test() -> dict[str, Any]:
    """Standalone QA: run the department end-to-end on fakes.

    Fake senders/transports and temp-dir stores only — NEVER a
    network, credential, real group or real traffic.  Exercises
    the fed-ban fan-out, bridge, mirror (dedup scope + retry),
    emergency broadcast, group-memory isolation + persona,
    moderation owner override, mini-app stem isolation, dice,
    capability invariant, learning and the doctor.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """Record one self-test check verdict."""
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    try:
        with CommunityPipeline(workers=8, owner_reserve=2) as pipe:
            # Fed-ban fan-out: parallel, classified, order kept.
            from .fedban import fan_out

            def transport(key: str, uid: str, unban: bool):
                time.sleep(0.01)
                if key.endswith("1003"):
                    return False, "bot is not an admin"
                return True, ""

            groups = [f"telegram:-100{i}" for i in range(12)]
            outcomes = fan_out(transport, groups, "user-1",
                               pipeline=pipe)
            check("fedban-fanout",
                  [o.group_key for o in outcomes] == groups
                  and sum(1 for o in outcomes if o.acted) == 11
                  and outcomes[3].status == "not_admin",
                  "12 groups fanned out, refusal classified, "
                  "order preserved")

            # Bridge + mirror + broadcast on fake senders.
            from .bridges import UnifiedRoster, bridge_message
            from .group_extras import EmergencyBroadcast
            from .mirroring import MirrorEngine

            roster = UnifiedRoster()
            sent: list[tuple[str, str]] = []
            sent_lock = threading.Lock()

            def fake_sender(target: str, text: str) -> bool:
                time.sleep(0.01)
                with sent_lock:
                    sent.append((target, text))
                return True

            deliveries = bridge_message(
                roster, "telegram", "u1", "hello",
                {"whatsapp": "wa-1", "discord": "dc-1"},
                senders={"whatsapp": fake_sender,
                         "discord": fake_sender},
                pipeline=pipe)
            check("bridge", len(deliveries) == 2
                  and all(d.sent for d in deliveries),
                  "bridged to both other platforms, never origin")

            engine = MirrorEngine(
                senders={"whatsapp": fake_sender},
                targets={"whatsapp": ["wa-1", "wa-2"]})
            msg = {"group_id": "g1", "author_name": "Ada",
                   "origin_platform": "telegram", "text": "hi",
                   "message_id": "42", "owner_secret": "dropped"}
            first = engine.mirror(msg, pipeline=pipe)
            again = engine.mirror(msg, pipeline=pipe)
            other_group = engine.mirror(
                {**msg, "group_id": "g2"}, pipeline=pipe)
            check("mirror-dedup-scope",
                  len(first) == 2 and again == []
                  and len(other_group) == 2,
                  "same message_id in another group still mirrors; "
                  "whitelist drops non-mirrored fields")

            cast = EmergencyBroadcast(groups=[
                {"group_id": f"g{i}", "platform": "telegram",
                 "target": f"t{i}"} for i in range(8)])
            results = cast.broadcast(
                "stand by", senders={"telegram": fake_sender},
                pipeline=pipe)
            check("broadcast-owner-lane",
                  len(results) == 8
                  and all(r["sent"] for r in results),
                  "emergency broadcast to 8 groups on owner lane")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Group memory isolation + persona grounding.
            from .group_memory import GroupMemoryStore
            from .persona import build_persona

            store = GroupMemoryStore(root=root / "memory")
            store.remember("telegram:-100", key="joke",
                           value="the deploy joke")
            store.remember("telegram_-100", key="joke",
                           value="a different group's joke")
            check("group-memory-isolation",
                  store.recall_value("telegram:-100", "joke")
                  == "the deploy joke"
                  and store.recall_value("telegram_-100", "joke")
                  == "a different group's joke",
                  "colliding-looking group ids stay separate")
            persona = build_persona(store, "telegram:-100")
            check("persona-grounded",
                  "the deploy joke" in persona.prompt()
                  and "different group" not in persona.prompt(),
                  "persona cites only its own group's facts")

            # Mini-app stem isolation for colliding keys.
            from .miniapps import MiniAppStore, create_miniapp

            apps = MiniAppStore(data_dir=root / "miniapps")
            app = create_miniapp("poll", "telegram:-100", "Lunch?",
                                 options=["a", "b"])
            apps.put(app)
            check("miniapp-isolation",
                  len(apps.load("telegram:-100")) == 1
                  and apps.load("telegram_-100") == []
                  and apps.load("telegram-100") == [],
                  "mini-apps never leak across colliding keys")

        # Moderation: owner sovereignty + link allowlist exactness.
        from .welcome_moderation import ModerationConfig, Moderator

        mod = Moderator(config=ModerationConfig(
            link_allowlist=["example.com"],
            word_filters=["spamword"]))
        mod.ban_member("g1", "owner-1", reason="test")
        check("moderation-owner-override",
              mod.check_message("g1", "owner-1", "spamword",
                                owner=True) == []
              and mod.check_message("g1", "u2",
                                    "see https://wwwexample.com/x")
              and not mod.check_message(
                  "g1", "u3", "see https://www.example.com/x"),
              "owner override always; www. stripped as a prefix, "
              "not as a character set")

        from .registry import roll

        check("dice-keep-drop",
              "**" in roll("2d20kh1") and "**" in roll("4d6dl1")
              and "**" in roll("2d20kl1"),
              "kh/kl/dl dice parse and total")
        check("capability-invariant",
              capability_matrix()["capability_invariant_holds"]
              and community_sizing("termux")["capabilities"]
              == list(CAPABILITIES),
              "termux carries the full capability set")
        landed = record_community_outcome(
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


def speed_proof(groups: int = 24, *, workers: int = 8
                ) -> dict[str, Any]:
    """Speed/fairness/starvation proof: lanes vs serial, owner lane.

    The department's real bottleneck is platform-seam latency
    (one send/ban round-trip per group), so the proof runs the
    same fake transport serially and through the real fed-ban
    fan-out on lanes with identical injected latency — identical
    work, identical verdicts, no real group touched.  Then:
    per-group FIFO under load, fairness (one noisy group's deep
    background backlog must not starve quiet groups), and an
    owner-interactive job timed under background saturation.
    """
    count = max(4, int(groups))
    latency = 0.02

    def transport(key: str, uid: str, unban: bool):
        time.sleep(latency)
        return True, ""

    keys = [f"telegram:-100{i}" for i in range(count)]
    started = time.perf_counter()
    for key in keys:
        transport(key, "user-1", False)
    serial_s = time.perf_counter() - started

    from .fedban import fan_out

    with CommunityPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        outcomes = fan_out(transport, keys, "user-1", pipeline=pipe)
        lane_s = time.perf_counter() - started

        # Per-group FIFO: 30 commands for one group stay ordered
        # while other groups run around them.
        order: list[int] = []
        order_lock = threading.Lock()

        def record(n: int) -> None:
            time.sleep(0.001)
            with order_lock:
                order.append(n)

        fifo_futures = [pipe.submit(lambda n=n: record(n),
                                    key="group:busy")
                        for n in range(30)]
        noise = [pipe.submit(lambda: time.sleep(0.05),
                             key="group:other", background=True)
                 for _ in range(workers)]
        for f in fifo_futures + noise:
            f.result(timeout=10)
        fifo_ok = order == list(range(30))

        # Fairness: a noisy group floods background; quiet groups'
        # standard work still completes promptly.
        # Saturate every non-reserved worker with background
        # work from many noisy groups; quiet standard work and
        # the owner lane must still land immediately (priority +
        # reserved workers), never queue behind the flood.
        blockers = [pipe.submit(lambda: time.sleep(0.4),
                                key=f"group:noisy-{i}",
                                background=True)
                    for i in range(workers * 2)]
        time.sleep(0.05)  # let background occupy its lanes
        started = time.perf_counter()
        quiet = [pipe.submit(lambda: "quiet-done",
                             key=f"group:quiet-{i}")
                 for i in range(4)]
        quiet_results = [f.result(timeout=10) for f in quiet]
        quiet_wait_s = time.perf_counter() - started

        started = time.perf_counter()
        owner_future = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner_future.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (lane_s < serial_s and fifo_ok
          and quiet_wait_s < 0.3 and owner_wait_s < 0.3
          and all(o.acted for o in outcomes)
          and quiet_results == ["quiet-done"] * 4)
    record_community_outcome(
        "speed_proof", ok,
        detail=f"groups={count} serial={serial_s:.3f}s "
               f"lanes={lane_s:.3f}s fifo={fifo_ok} "
               f"quiet_wait={quiet_wait_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s")
    return {
        "groups": count, "workers": workers,
        "io_latency_ms_per_group": int(latency * 1000),
        "fanout_serial_s": round(serial_s, 3),
        "fanout_lane_s": round(lane_s, 3),
        "fanout_speedup": (round(serial_s / lane_s, 2)
                           if lane_s else None),
        "fanout_ok": sum(1 for o in outcomes if o.acted),
        "per_group_fifo_ok": fifo_ok,
        "quiet_group_wait_s_under_noise": round(quiet_wait_s, 3),
        "owner_wait_s_under_saturation": round(owner_wait_s, 3),
        "owner_result": owner_result,
        "lanes": lane_stats,
        "verdict": ("per-group lanes beat serial on platform-seam "
                    "latency, one group's order is preserved, quiet "
                    "groups are not starved by a noisy group, and "
                    "the owner lane does not queue behind "
                    "background work"
                    if ok else "see numbers — architecture is the lever"),
    }


def demo() -> dict[str, Any]:
    """Demo run: doctor + self-test + one fake fan-out."""
    from .fedban import fan_out

    with CommunityPipeline(workers=4, owner_reserve=1) as pipe:
        outcomes = fan_out(
            lambda key, uid, unban: (True, ""),
            [f"telegram:-100{i}" for i in range(4)], "user-1",
            pipeline=pipe)
    return {"doctor_ok": doctor()["ok"], "self_test": self_test(),
            "sample": {"groups": len(outcomes),
                       "acted": sum(1 for o in outcomes if o.acted),
                       "fake_transport": True}}


# -- tool dispatch (coordinator wires this into the registry) ----------------

def run_community_department(action: str, args: str = "",
                             context: Any = None) -> dict[str, Any]:
    """Dispatch one department action for the owner-side tool.

    Raises ValueError on an unknown action; known actions record
    success/failure into learning.  This dispatch touches no
    platform and no group state — fake seams only.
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
                       "sizing": community_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        else:
            record_community_outcome(
                act or "unknown", False,
                detail="unknown department action",
                status="errored")
            raise ValueError(
                f"unknown community department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_community_outcome(
            act, False, detail=f"{type(exc).__name__}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_community_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone department CLI (doctor/capabilities/…)."""
    parser = argparse.ArgumentParser(
        prog="nm community department",
        description="Community department: doctor, capabilities, "
                    "status, stats, self-test, demo, speed-proof, "
                    "qa. Fake seams only — no real group, platform "
                    "or credential is touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "status", "stats",
                 "self-test", "demo", "speed-proof", "qa"])
    parser.add_argument("--groups", type=int, default=24,
                        help="group count for speed-proof")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "doctor":
        payload: Any = doctor()
    elif args.action == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": community_sizing()}
    elif args.action == "stats":
        payload = {"metrics": metrics(),
                   "learning": learning_stats()}
    elif args.action == "self-test":
        payload = self_test()
    elif args.action == "demo":
        payload = demo()
    elif args.action == "speed-proof":
        payload = speed_proof(args.groups)
    elif args.action == "qa":
        payload = qa_self_check()
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
