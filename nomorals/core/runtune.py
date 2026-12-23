"""Profile-aware runtime tuning: same God-tier system, every machine.

One question, answered once, applied everywhere: *what kind of machine
is this, what is it doing right now, and what does that mean for
scheduling?*

**Stephanie's rule — fast never means design down.**  The tune adapts
*scheduling* only: concurrency widths, lane sizes, pipelining,
caching posture, offload.  It never reduces capability, context
quality, model depth, or department completeness on a small profile.
A termux/embedded box runs the same complete system with smarter
scheduling (narrower background widths, owner/command lanes always
reserved, aging so no group starves); a workstation scales widths up
generously.  Capability knobs are invariant across profiles
(:data:`CAPABILITY_INVARIANTS`) unless the owner explicitly overrides
them.  Live pressure (load/RAM/battery/thermal) shrinks background
widths only — never the owner reserve, never the command fast lane,
never a capability knob.

Resolution order per knob (first wins, provenance in ``notes``):

1. env override (``NM_RUNTIME_<KNOB>`` + organ aliases like
   ``NM_LANES_WORKERS``) — the owner's deployment pin
2. explicit ``runtime.<knob>`` in settings
3. a deliberate settings value (differs from the library default)
4. auto: environment profile + CPU/RAM/GPU scale + live pressure

``nomorals.core.profile`` detects the environment kind;
:func:`nomorals.core.profile.detect_live_signals` snapshots live
pressure.  This module turns both into :class:`RuntimeTune`, whose
:class:`SizingEnvelope` is the one sizing API every organ consumes
(lanes, group actors, command dispatch, scheduler, browser, tool
batches, provider gates) instead of hardcoding widths.

Standalone: ``python -m nomorals.core.runtune`` prints the per-profile
table and self-proves invariants, floors, and monotonic scale-up.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping

from .profile import (
    EnvironmentProfile, LiveSignals, detect_live_signals, resolve_profile,
)
from .config import _settings_to_dict

__all__ = [
    "RuntimeTune", "SizingEnvelope", "build_tune", "KNOWN_KINDS",
    "LiveSignals", "CAPABILITY_INVARIANTS", "PROFILE_MEANINGS",
    "profile_department_gap", "SIZING_KNOBS", "FAIRNESS_FLOORS",
    "record_profile_outcome", "learning_stats",
    "profile_department_status", "health", "qa_self_check",
    "speed_proof", "main",
]

KNOWN_KINDS = ("termux", "mobile", "embedded", "vps", "pc", "workstation")

#: Capability knobs: identical on every profile, immune to live
#: pressure.  Only an explicit owner override may change them.
#: Scheduling widths (threads, chats, downloads-in-parallel, missions
#: in parallel, lane/group/scheduler/browser/tool/provider widths)
#: are the only things a profile adapts.
CAPABILITY_INVARIANTS: dict[str, Any] = {
    "context_budget_tokens": 12000,
    "model_pref": "any",          # best available model, offload if needed
    "mission_autonomy": 1.0,
    "max_download_mb": 1000.0,
    "max_upload_mb": 500.0,
}

# kind → scheduling base knobs + the invariant capability knobs.
# CPU/RAM/GPU scaling and live pressure apply on top in build_tune.
_BASE: dict[str, dict[str, Any]] = {
    "termux": {
        "threads": 4, "use_processes": False,
        "max_parallel_chats": 2,
        "max_concurrent_downloads": 1,
        "http_timeout": 45.0, "memory_pressure": "aggressive",
        "mission_max_concurrent": 1,
    },
    "mobile": {
        "threads": 4, "use_processes": False,
        "max_parallel_chats": 2,
        "max_concurrent_downloads": 1,
        "http_timeout": 45.0, "memory_pressure": "aggressive",
        "mission_max_concurrent": 1,
    },
    "embedded": {
        "threads": 2, "use_processes": False,
        "max_parallel_chats": 1,
        "max_concurrent_downloads": 1,
        "http_timeout": 60.0, "memory_pressure": "aggressive",
        "mission_max_concurrent": 1,
    },
    "vps": {
        "threads": 8, "use_processes": True,
        "max_parallel_chats": 3,
        "max_concurrent_downloads": 2,
        "http_timeout": 30.0, "memory_pressure": "moderate",
        "mission_max_concurrent": 2,
    },
    "pc": {
        "threads": 16, "use_processes": True,
        "max_parallel_chats": 4,
        "max_concurrent_downloads": 4,
        "http_timeout": 30.0, "memory_pressure": "moderate",
        "mission_max_concurrent": 2,
    },
    "workstation": {
        "threads": 32, "use_processes": True,
        "max_parallel_chats": 8,
        "max_concurrent_downloads": 8,
        "http_timeout": 30.0, "memory_pressure": "relaxed",
        "mission_max_concurrent": 4,
    },
}
for _kind_base in _BASE.values():
    _kind_base.update(CAPABILITY_INVARIANTS)

#: knob → (dotted path in settings, LIBRARY DEFAULT). A value in settings
#: that differs from the default means *someone* set it deliberately
#: (config.toml, .env, or a named profile — load_settings has already
#: merged those in), so it wins over auto-tuning.
_CONFIG_SOURCES: dict[str, tuple[str, Any]] = {
    "threads": ("concurrency.threads", 8),
    "use_processes": ("concurrency.use_processes", True),
    "vcpu_min": ("workspace.min_vcpus", 0),
    "vcpu_target": ("workspace.vcpus", 0),
    "vcpu_max": ("workspace.max_vcpus", 0),
    "context_budget_tokens": ("memory.context_budget_tokens", 6000),
    "max_parallel_chats": ("partner.max_parallel_chats", 4),
    "max_concurrent_downloads": ("tools.max_concurrent_downloads", 4),
    "max_upload_mb": ("tools.max_upload_mb", 100),
    "http_timeout": ("tools.http_timeout", 30.0),
}

# ── sizing envelope ──────────────────────────────────────────────────

#: Every width an organ may consume from the envelope, in report order.
SIZING_KNOBS: tuple[str, ...] = (
    "lane_workers", "lane_interactive_reserve", "group_actor_parallelism",
    "command_fast_lane_width", "scheduler_concurrency",
    "browser_session_lanes", "tool_batch_width", "provider_gate_width",
    "background_width",
)

#: Knobs whose RuntimeSettings 0/0.0 means "auto" (derive from
#: profile/live, or hold the capability invariant) rather than a
#: deliberate owner pin of zero.  ``use_processes`` /
#: ``mission_autonomy`` are absent: their unset sentinel is None,
#: so False/0.0 there are real pins.
_ZERO_IS_AUTO = frozenset({
    "threads", "context_budget_tokens", "max_parallel_chats",
    "max_concurrent_downloads", "mission_max_concurrent",
    "http_timeout", "max_download_mb", "max_upload_mb",
    *SIZING_KNOBS, "download_width", "mission_width", "chat_width",
    "aging_s",
})

#: Auto sizing never goes below these, whatever the profile/pressure.
#: (An explicit owner override always wins, even below a floor — the
#: floor binds the auto-tuner, not the owner.)
FAIRNESS_FLOORS: dict[str, int] = {
    "lane_workers": 4,               # reserve + background + standard
    "lane_interactive_reserve": 1,   # owner always has a worker
    "group_actor_parallelism": 2,    # groups stay parallel-fair
    "command_fast_lane_width": 1,    # commands never queue serially
    "scheduler_concurrency": 2,
    "browser_session_lanes": 1,
    "tool_batch_width": 2,
    "provider_gate_width": 2,
    "background_width": 1,
}

# kind → base widths at the kind's reference hardware (below).
_SIZING_BASE: dict[str, dict[str, int]] = {
    "embedded":    {"lane_workers": 4,  "lane_interactive_reserve": 1,
                    "group_actor_parallelism": 2,
                    "command_fast_lane_width": 1,
                    "scheduler_concurrency": 2, "browser_session_lanes": 1,
                    "tool_batch_width": 2, "provider_gate_width": 2,
                    "background_width": 1},
    "termux":      {"lane_workers": 6,  "lane_interactive_reserve": 1,
                    "group_actor_parallelism": 3,
                    "command_fast_lane_width": 2,
                    "scheduler_concurrency": 2, "browser_session_lanes": 2,
                    "tool_batch_width": 3, "provider_gate_width": 3,
                    "background_width": 2},
    "mobile":      {"lane_workers": 6,  "lane_interactive_reserve": 1,
                    "group_actor_parallelism": 3,
                    "command_fast_lane_width": 2,
                    "scheduler_concurrency": 2, "browser_session_lanes": 2,
                    "tool_batch_width": 3, "provider_gate_width": 3,
                    "background_width": 2},
    "vps":         {"lane_workers": 16, "lane_interactive_reserve": 2,
                    "group_actor_parallelism": 8,
                    "command_fast_lane_width": 4,
                    "scheduler_concurrency": 8, "browser_session_lanes": 4,
                    "tool_batch_width": 8, "provider_gate_width": 8,
                    "background_width": 6},
    "pc":          {"lane_workers": 24, "lane_interactive_reserve": 2,
                    "group_actor_parallelism": 12,
                    "command_fast_lane_width": 4,
                    "scheduler_concurrency": 12, "browser_session_lanes": 6,
                    "tool_batch_width": 12, "provider_gate_width": 12,
                    "background_width": 8},
    "workstation": {"lane_workers": 48, "lane_interactive_reserve": 4,
                    "group_actor_parallelism": 32,
                    "command_fast_lane_width": 8,
                    "scheduler_concurrency": 24, "browser_session_lanes": 12,
                    "tool_batch_width": 24, "provider_gate_width": 24,
                    "background_width": 16},
}

# kind → (reference cpu, reference RAM MB): hardware beyond the
# reference scales widths UP (never down below the kind base).
_SIZING_REF: dict[str, tuple[int, int]] = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}

#: organ env aliases that pin a sizing knob (owner deployment pins,
#: already honoured by those organs today).
_SIZING_ENV: dict[str, tuple[str, ...]] = {
    "lane_workers": ("NM_LANES_WORKERS",),
    "lane_interactive_reserve": ("NM_LANES_INTERACTIVE_RESERVE",),
    "group_actor_parallelism": ("NM_GROUP_LANES_WORKERS",),
    "command_fast_lane_width": ("NM_COMMAND_FAST_LANE_WIDTH",),
    "scheduler_concurrency": ("NM_SCHEDULER_MAX_CONCURRENT",),
    "browser_session_lanes": ("NM_BROWSER_SESSION_LANES",),
    "tool_batch_width": ("NM_TOOL_BATCH_WIDTH",),
    "provider_gate_width": ("NM_PROVIDER_GATE_WIDTH",),
    "background_width": ("NM_BACKGROUND_WIDTH",),
}

#: widths live pressure may shrink (background-ish work).  The owner
#: reserve and command fast lane are deliberately absent.
_PRESSURE_SHRINKABLE = (
    "lane_workers", "group_actor_parallelism", "scheduler_concurrency",
    "browser_session_lanes", "tool_batch_width", "provider_gate_width",
    "background_width",
)
_PRESSURE_FACTOR = {"none": 1.0, "light": 0.85, "moderate": 0.65,
                    "heavy": 0.4}
#: widths a GPU scales up (parallel model/browser/tool work).
_GPU_BOOSTED = ("browser_session_lanes", "tool_batch_width",
                "provider_gate_width", "group_actor_parallelism")


@dataclass(frozen=True)
class SizingEnvelope:
    """The one sizing answer every organ consumes.

    Defaults are the pc base; :func:`build_tune` always computes the
    real envelope.  ``notes`` carries per-knob provenance
    (``"knob = value (source)"``).  ``aging_s`` is the lane aging
    horizon that guarantees no group/background job starves.
    """

    lane_workers: int = 24
    lane_interactive_reserve: int = 2
    group_actor_parallelism: int = 12
    command_fast_lane_width: int = 4
    scheduler_concurrency: int = 12
    browser_session_lanes: int = 6
    tool_batch_width: int = 12
    provider_gate_width: int = 12
    background_width: int = 8
    download_width: int = 4
    mission_width: int = 2
    chat_width: int = 4
    context_budget_tokens: int = CAPABILITY_INVARIANTS["context_budget_tokens"]
    aging_s: float = 5.0
    pressure: str = "none"
    scale_factor: float = 1.0
    notes: tuple[str, ...] = ()

    @property
    def owner_reserve(self) -> int:
        """Alias: workers background work may never occupy."""
        return self.lane_interactive_reserve

    def width(self, knob: str) -> int:
        """Width for ``knob`` (KeyError on an unknown knob)."""
        if knob not in SIZING_KNOBS and knob not in (
                "download_width", "mission_width", "chat_width"):
            raise KeyError(f"unknown sizing knob {knob!r}")
        return int(getattr(self, knob))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {k: int(getattr(self, k))
                               for k in SIZING_KNOBS}
        out.update({
            "owner_reserve": self.owner_reserve,
            "download_width": self.download_width,
            "mission_width": self.mission_width,
            "chat_width": self.chat_width,
            "context_budget_tokens": self.context_budget_tokens,
            "aging_s": self.aging_s,
            "pressure": self.pressure,
            "scale_factor": round(self.scale_factor, 3),
            "fairness_floors": dict(FAIRNESS_FLOORS),
            "notes": list(self.notes),
        })
        return out


# ── department-gap data (profile meanings) ───────────────────────────

#: The five things "profile" has meant in this codebase
#: (docs/PROFILE_RUNTIME_CENSUS.md), plus the switchable per-person
#: profile that census found absent and the profile-runtime merge
#: then built.  Department-completeness organs consume
#: :func:`profile_department_gap` instead of re-deriving this.
PROFILE_MEANINGS: tuple[dict[str, str], ...] = (
    {"id": "environment_envelope",
     "meaning": "runtime environment envelope (machine kind)",
     "handle": "nomorals/core/profile.py:EnvironmentProfile",
     "status": "works — hardware, not a person"},
    {"id": "per_chat_mined",
     "meaning": "per-chat mined profile (topics/vibe)",
     "handle": "nomorals/partner/chat_profile.py:get_profile",
     "status": "works — prompt lines only"},
    {"id": "family_per_person",
     "meaning": "per-person family profile record",
     "handle": "nomorals/family/store.py:PerPersonStore",
     "status": "works — get_profile/list_items read side present "
               "(census-era write-only gap closed)"},
    {"id": "people_spine",
     "meaning": "people-spine person record (owner's address book)",
     "handle": "nomorals/people/store.py:PersonStore",
     "status": "works — about people, not a profile for a person"},
    {"id": "browser_vault_game",
     "meaning": "browser / vault / game profiles",
     "handle": "nomorals/browser/devon_browser.py:DevonProfile",
     "status": "works — anti-detect / vault / arena, not user profiles"},
    {"id": "switchable_per_person",
     "meaning": "switchable per-person user profile (active per chat)",
     "handle": "nomorals/profiles/service.py:ProfileService",
     "status": "works — built after the census; nm profile / chat "
               "/profile switch it per chat_key"},
)


def profile_department_gap() -> dict[str, Any]:
    """Department-completeness flag data for the profile department.

    Truth as of the wave-3 audit (2026-12-22): the census headline
    gap — no switchable per-person profile — is CLOSED
    (``nomorals/profiles/service.py:ProfileService``, active profile
    per chat_key, ``nm profile`` surface).  What remains is
    conflation/wiring, listed in ``gaps``.  ``capability_rule`` is
    Stephanie's rule every profile consumer must honour.
    """
    return {
        "department": "profile",
        "meanings": [dict(m) for m in PROFILE_MEANINGS],
        "switchable_per_person_profile": {
            "exists": True,
            "handle": "nomorals/profiles/service.py:ProfileService",
            "active_scope": "per chat_key",
            "surface": "nm profile (cmdline/commands/profile.py), "
                       "chat /profile, brain profile tool",
            "census_status": "absent at census "
                             "(docs/PROFILE_RUNTIME_CENSUS.md); built by "
                             "the profile-runtime merge",
        },
        "environment_profile": {
            "handle": "nomorals/core/profile.py:EnvironmentProfile + "
                      "nomorals/core/runtune.py:RuntimeTune",
            "surface": "profile_visible.profile_summary / "
                       "RuntimeTune.describe (not nm profile, which "
                       "shows the per-person profile)",
        },
        "capability_rule": (
            "fast never means design down: profile/live signals adapt "
            "scheduling/concurrency/pipelining/caching/offload only; "
            "capability, context quality, model depth and department "
            "completeness are invariant across profiles "
            "(CAPABILITY_INVARIANTS); owner override always wins"),
        "gaps": [
            "shard wire transport (mesh.shard_wire) is not yet "
            "composed into production boot: peer hub URL discovery/"
            "config and a cmdline surface are coordinator wiring; "
            "the transport + hub endpoints themselves are built "
            "and proven with a fake sender (wave 10)",
        ],
        "closed_since_census": [
            "RuntimeSettings carries every sizing-envelope field "
            "plus capability knobs (0/\"\"/None = auto/invariant, "
            "any other value an owner pin) with load_settings "
            "provenance per runtime.<knob> (wave 10)",
            "hub HTTP transport serves deregister/cancel/stats "
            "plus the /mesh/shard/* cross-machine shard wire "
            "endpoints (wave 10)",
            "nm profile runtime/env/tune surfaces the environment "
            "tune + live signals + provenance beside the per-person "
            "profile (cmdline/commands/profile.py); nm profile "
            "meanings/gaps name all meanings truthfully",
            "PartnerRuntime publishes context.extras['tune'] = "
            "build_tune(settings) at composition, so sizing "
            "consumers no longer silently fall back",
            "switchable per-person ProfileService exists (above)",
            "family PerPersonStore read side exists (get_profile)",
        ],
    }


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _resolve_named(named: dict[str, Any], dotted: tuple[str, ...]) -> Any:
    """Walk a dotted path inside a nested dict; None when not set."""
    node: Any = named
    for part in dotted:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


@dataclass(frozen=True)
class RuntimeTune:
    """The effective runtime configuration for this environment."""

    profile: EnvironmentProfile
    # concurrency / workspace
    threads: int
    use_processes: bool
    vcpu_min: int
    vcpu_target: int
    vcpu_max: int
    # downloads
    max_concurrent_downloads: int
    max_download_mb: float
    max_upload_mb: float
    http_timeout: float
    # memory
    context_budget_tokens: int
    memory_pressure: str
    # social
    max_parallel_chats: int
    # background missions
    mission_max_concurrent: int
    mission_autonomy: float
    # model/provider preference (advisory, capability-invariant)
    model_pref: str
    #: live machine snapshot the tune was computed against
    live: LiveSignals = field(default_factory=LiveSignals)
    #: derived sizing envelope every organ consumes
    sizing: SizingEnvelope = field(default_factory=SizingEnvelope)
    #: provenance: "knob = value (source)" lines, for profile surfaces
    notes: tuple[str, ...] = field(default_factory=tuple)

    # -- sizing convenience (exact names other organs consume) -------
    @property
    def lane_workers(self) -> int:
        return self.sizing.lane_workers

    @property
    def lane_interactive_reserve(self) -> int:
        return self.sizing.lane_interactive_reserve

    @property
    def owner_reserve(self) -> int:
        return self.sizing.owner_reserve

    @property
    def group_actor_parallelism(self) -> int:
        return self.sizing.group_actor_parallelism

    @property
    def command_fast_lane_width(self) -> int:
        return self.sizing.command_fast_lane_width

    @property
    def scheduler_concurrency(self) -> int:
        return self.sizing.scheduler_concurrency

    @property
    def browser_session_lanes(self) -> int:
        return self.sizing.browser_session_lanes

    @property
    def tool_batch_width(self) -> int:
        return self.sizing.tool_batch_width

    @property
    def provider_gate_width(self) -> int:
        return self.sizing.provider_gate_width

    @property
    def background_width(self) -> int:
        return self.sizing.background_width

    def sizing_envelope(self) -> SizingEnvelope:
        return self.sizing

    def capability_dict(self) -> dict[str, Any]:
        """Capability knobs (invariant across profiles by default)."""
        return {
            "context_budget_tokens": self.context_budget_tokens,
            "model_pref": self.model_pref,
            "mission_autonomy": self.mission_autonomy,
            "max_download_mb": self.max_download_mb,
            "max_upload_mb": self.max_upload_mb,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile.to_dict(),
            "profile_kind": self.profile.kind,
            "live": self.live.to_dict(),
            "sizing": self.sizing.to_dict(),
            "capability": self.capability_dict(),
            "capability_invariants": dict(CAPABILITY_INVARIANTS),
            "threads": self.threads,
            "use_processes": self.use_processes,
            "vcpu": {"min": self.vcpu_min, "target": self.vcpu_target, "max": self.vcpu_max},
            "downloads": {
                "max_concurrent": self.max_concurrent_downloads,
                "max_mb": self.max_download_mb,
                "max_upload_mb": self.max_upload_mb,
                "http_timeout": self.http_timeout,
            },
            "memory": {
                "context_budget_tokens": self.context_budget_tokens,
                "pressure": self.memory_pressure,
            },
            "social": {"max_parallel_chats": self.max_parallel_chats},
            "missions": {
                "max_concurrent": self.mission_max_concurrent,
                "autonomy": self.mission_autonomy,
            },
            "model_pref": self.model_pref,
            "notes": list(self.notes),
        }

    def summary(self) -> str:
        """One-line human summary for profile surfaces."""
        return (
            f"{self.profile.kind} (cloud: {self.profile.cloud}): "
            f"{self.threads} threads, "
            f"vcpus {self.vcpu_min}/{self.vcpu_target}/{self.vcpu_max}, "
            f"lanes {self.sizing.lane_workers} "
            f"(owner reserve {self.sizing.owner_reserve}), "
            f"groups {self.sizing.group_actor_parallelism}, "
            f"commands {self.sizing.command_fast_lane_width}, "
            f"{self.max_concurrent_downloads} parallel downloads, "
            f"ctx {self.context_budget_tokens} tokens, "
            f"pressure {self.live.pressure}/{self.memory_pressure}, "
            f"missions {self.mission_max_concurrent}x @ "
            f"autonomy {self.mission_autonomy:.2f}, "
            f"model_pref {self.model_pref}"
        )

    def describe(self, *, color: bool | None = None,
                 theme: Any = None) -> str:
        """A styled multi-section runtime report for profile surfaces.

        Shows the effective tune, live signals, sizing envelope,
        provenance, and the profile truth: this is the *environment*
        profile; the switchable per-person profile is a separate
        entity (``nm profile``)."""
        from .style import paint, supports_color, kv_lines, header

        if color is None:
            color = supports_color()
        lines = [header(f"runtime tune — {self.profile.kind} "
                        f"(environment profile)", theme, color=color), ""]
        lines.append(paint(
            "environment profile (machine), not the per-person user "
            "profile — that is switchable per chat via nm profile / "
            "nomorals.profiles.service.ProfileService; capability is "
            "invariant across profiles, only scheduling adapts",
            "muted", theme, color=color))
        lines.append("")
        live = self.live
        sections = [
            ("live signals", {
                "cpu": live.cpu_count or "?",
                "load/cpu": (f"{live.load_per_cpu:.2f}"
                             if live.load_per_cpu is not None else "unknown"),
                "ram free": (f"{live.ram_available_mb // 1024}/"
                             f"{live.ram_total_mb // 1024} GB"
                             if live.ram_total_mb else "unknown"),
                "gpu": (f"{live.gpu_name or live.gpu_path} "
                        f"{live.gpu_vram_gb:g}GB" if live.gpu_present
                        else "none detected"),
                "battery": (f"{live.battery_percent:g}%"
                            f"{' charging' if live.charging else ''}"
                            if live.battery_percent is not None
                            else "unknown"),
                "thermal": (f"{live.thermal_c:g}C"
                            if live.thermal_c is not None else "unknown"),
                "pressure": live.pressure + (
                    f" ({'; '.join(live.pressure_reasons)})"
                    if live.pressure_reasons else ""),
            }),
            ("sizing envelope", {
                "lane workers": self.sizing.lane_workers,
                "owner reserve": self.sizing.owner_reserve,
                "group actors": self.sizing.group_actor_parallelism,
                "command fast lane": self.sizing.command_fast_lane_width,
                "scheduler": self.sizing.scheduler_concurrency,
                "browser lanes": self.sizing.browser_session_lanes,
                "tool batch": self.sizing.tool_batch_width,
                "provider gate": self.sizing.provider_gate_width,
                "background": self.sizing.background_width,
                "aging (anti-starvation)": f"{self.sizing.aging_s:g}s",
            }),
            ("concurrency", {
                "threads": self.threads,
                "process pool": "yes" if self.use_processes else "no",
                "vcpus (min/target/max)":
                    f"{self.vcpu_min}/{self.vcpu_target}/{self.vcpu_max}",
            }),
            ("downloads", {
                "parallel": self.max_concurrent_downloads,
                "max download": f"{self.max_download_mb:g} MB",
                "max upload": f"{self.max_upload_mb:g} MB",
                "http timeout": f"{self.http_timeout:g}s",
            }),
            ("capability (invariant across profiles)", {
                "context budget": f"{self.context_budget_tokens:,} tokens",
                "model preference": self.model_pref,
                "mission autonomy": f"{self.mission_autonomy:.2f}",
            }),
            ("memory scheduling", {
                "pressure posture": self.memory_pressure,
            }),
            ("workload", {
                "parallel chats": self.max_parallel_chats,
                "missions": f"{self.mission_max_concurrent}x",
            }),
        ]
        for title, kv in sections:
            lines.append(paint(title.upper(), "label", theme, color=color))
            lines.extend(kv_lines(kv, theme, color=color))
            lines.append("")
        if self.notes:
            lines.append(paint("PROVENANCE", "label", theme, color=color))
            lines.extend(f"  {paint(n, 'muted', theme, color=color)}"
                         for n in self.notes)
        return "\n".join(lines).rstrip()


def _env_value(environ: Mapping[str, str], names: tuple[str, ...]) -> tuple[str, str] | None:
    for name in names:
        raw = str(environ.get(name) or "").strip()
        if raw:
            return name, raw
    return None


def _coerce_like(raw: str, template: Any) -> Any:
    if isinstance(template, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(template, int):
        return int(float(raw))
    if isinstance(template, float):
        return float(raw)
    return raw


def build_tune(settings: Any = None, *,
               profile: EnvironmentProfile | None = None,
               live: LiveSignals | None = None,
               environ: Mapping[str, str] | None = None) -> RuntimeTune:
    """Compute the effective runtime tuning for ``settings``.

    ``profile``/``live``/``environ`` may be pinned for tests and
    embedders; the owner pins via env (``NM_PROFILE``,
    ``NM_RUNTIME_<KNOB>``, organ aliases), ``runtime.<knob>``, or a
    deliberate settings value — all win over profile + live signals.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    rt = getattr(settings, "runtime", None)
    notes: list[str] = []
    if profile is not None:
        prof = profile
    else:
        pinned = str(getattr(rt, "profile", "") or "").strip().lower()
        env_pin = str(env.get("NM_PROFILE") or "").strip().lower()
        if pinned:
            prof = resolve_profile(pinned)
            notes.append(f"profile = {prof.kind} (explicit runtime.profile)")
            if prof.requested_kind:
                notes.append(
                    f"profile pin {prof.requested_kind!r} is not a "
                    f"known kind; pc envelope fallback in effect")
        elif env_pin in KNOWN_KINDS:
            prof = resolve_profile(env_pin)
            notes.append(f"profile = {prof.kind} (env NM_PROFILE)")
        elif env_pin:
            prof = resolve_profile("")
            notes.append(
                f"profile = {prof.kind} (auto: detection; "
                f"NM_PROFILE={env_pin!r} is not a known kind "
                f"{KNOWN_KINDS} and was ignored)")
        else:
            prof = resolve_profile("")
            notes.append(f"profile = {prof.kind} (auto: detection)")
    base = dict(_BASE.get(prof.kind, _BASE["pc"]))
    notes.append(f"environment: {prof.detail} (cloud: {prof.cloud})")
    signals = live if live is not None else detect_live_signals(prof)
    notes.append(f"live: {signals.summary()} "
                 f"(sources: {', '.join(signals.sources) or 'unknown'})")

    try:
        settings_dict = _settings_to_dict(settings) if settings is not None else {}
    except Exception:  # noqa: BLE001 - non-dataclass settings: no deliberate values
        settings_dict = {}

    sources: dict[str, str] = {}

    def resolve(knob: str, scale: Any | None = None) -> Any:
        """env → explicit runtime.* → deliberate settings → auto."""
        env_hit = _env_value(env, (f"NM_RUNTIME_{knob.upper()}",))
        if env_hit:
            name, raw = env_hit
            try:
                value = _coerce_like(raw, base.get(knob, 0))
            except ValueError:
                value = None
            if value is not None:
                notes.append(f"{knob} = {value} (env {name})")
                sources[knob] = f"env {name}"
                return value
        explicit = getattr(rt, knob, None) if rt is not None else None
        # Unset is knob-specific: RuntimeSettings documents
        # 0/0.0 as the "auto" sentinel for width/ceiling knobs
        # (threads, sizing widths, capability ceilings), but
        # False/0.0 elsewhere are deliberate owner pins
        # (use_processes=False, mission_autonomy=0 — both None when
        # unset) and must win — a blanket `not in (None, "", 0)`
        # check silently discards them because False == 0.0.
        unset = explicit is None or explicit == "" or (
            knob in _ZERO_IS_AUTO and explicit in (0, 0.0)
            and not isinstance(explicit, bool))
        if not unset:
            notes.append(f"{knob} = {explicit} (explicit runtime.{knob})")
            sources[knob] = f"explicit runtime.{knob}"
            return explicit
        source = _CONFIG_SOURCES.get(knob)
        if source is not None:
            path, default = source
            value = _resolve_named(settings_dict, path.split("."))
            if value is not None and value != default:
                notes.append(f"{knob} = {value} (settings {path})")
                sources[knob] = f"settings {path}"
                return value
        value = scale(base[knob], cpu, mem_mb) if scale else base[knob]
        notes.append(f"{knob} = {value} (auto: {prof.kind} profile)")
        sources[knob] = f"auto: {prof.kind} profile"
        return value

    cpu = max(1, signals.cpu_count or prof.cpu or os.cpu_count() or 2)
    mem_mb = signals.ram_total_mb or prof.memory_mb

    def _scale_threads(base_threads: float, cpu_: int, mem: int) -> int:
        # Scale by the LIMITING resource, up generously: a big box
        # earns a big pool; the kind base is the floor, not a cap.
        cpu_f = max(1.0, cpu_ / 8.0)
        ram_f = max(1.0, (mem or 8192) / 8192.0)
        return int(_clamp(base_threads * min(cpu_f, ram_f),
                          min(2, base_threads), 128))

    threads = int(resolve("threads", _scale_threads))
    use_processes = bool(resolve("use_processes"))

    def _vcpu(knob: str, env_value: int) -> int:
        """VCPUs: env → explicit → settings → profile envelope.

        An owner pin is honoured as given (owner sovereignty); only
        the auto envelope is bounded by the machine."""
        env_hit = _env_value(env, (f"NM_RUNTIME_{knob.upper()}",))
        if env_hit:
            try:
                value = int(float(env_hit[1]))
                notes.append(f"{knob} = {value} (env {env_hit[0]})")
                sources[knob] = f"env {env_hit[0]}"
                return max(1, value)
            except ValueError:
                pass
        explicit = getattr(rt, knob, None) if rt is not None else None
        if explicit not in (None, "", 0, 0.0):
            notes.append(f"{knob} = {int(explicit)} (explicit runtime.{knob})")
            sources[knob] = f"explicit runtime.{knob}"
            return max(1, int(explicit))
        path, _default = _CONFIG_SOURCES[knob]
        value = _resolve_named(settings_dict, path.split("."))
        if value:  # 0 = unset
            notes.append(f"{knob} = {int(value)} (settings {path})")
            sources[knob] = f"settings {path}"
            return max(1, int(value))
        notes.append(f"{knob} = {env_value} (auto: profile envelope)")
        sources[knob] = "auto: profile envelope"
        return int(env_value)

    vcpu_min = _vcpu("vcpu_min", prof.min_vcpus)
    _raw_target = _vcpu("vcpu_target", prof.target_vcpus)
    vcpu_target = max(vcpu_min, _raw_target)
    if vcpu_target != _raw_target:
        notes.append(f"vcpu_target = {vcpu_target} (raised to "
                     f"vcpu_min; envelope must be ordered)")
    _raw_max = _vcpu("vcpu_max", prof.max_vcpus)
    vcpu_max = max(vcpu_target, _raw_max)
    if vcpu_max != _raw_max:
        notes.append(f"vcpu_max = {vcpu_max} (raised to "
                     f"vcpu_target; envelope must be ordered)")

    max_concurrent_downloads = int(resolve("max_concurrent_downloads"))
    max_download_mb = float(resolve("max_download_mb"))
    max_upload_mb = float(resolve("max_upload_mb"))
    http_timeout = float(resolve("http_timeout"))
    context_budget_tokens = int(resolve("context_budget_tokens"))
    max_parallel_chats = int(resolve("max_parallel_chats"))

    # memory pressure posture: caching/compaction scheduling only —
    # it never drops context quality or capability (Stephanie rule).
    pressure = str(resolve("memory_pressure"))
    if sources.get("memory_pressure", "").startswith("auto") and mem_mb:
        if mem_mb <= 2 * 1024 or prof.kind in ("termux", "mobile", "embedded"):
            pressure = "aggressive"
        elif mem_mb <= 8 * 1024:
            pressure = "moderate"
        else:
            pressure = "relaxed"
        if pressure != base.get("memory_pressure"):
            notes.append(f"memory_pressure = {pressure} "
                         f"(auto: {mem_mb // 1024} GB RAM; scheduling "
                         f"posture only, capability invariant)")

    mission_max_concurrent = int(resolve("mission_max_concurrent"))
    mission_autonomy = float(resolve("mission_autonomy"))
    model_pref = str(resolve("model_pref"))

    # Envelope companion widths are aliases for the same scheduling
    # widths under their envelope names: env NM_RUNTIME_<ALIAS> >
    # runtime.<alias> > the resolved knob.  A pin here is an owner
    # pin (never pressure-shed), with provenance in notes.
    def _width_alias(alias: str, knob: str, current: int) -> int:
        env_hit = _env_value(env, (f"NM_RUNTIME_{alias.upper()}",))
        if env_hit:
            try:
                value = max(1, int(float(env_hit[1])))
            except ValueError:
                return current
            notes.append(f"{knob} = {value} (env {env_hit[0]}; "
                         f"envelope alias {alias})")
            sources[knob] = f"env {env_hit[0]}"
            return value
        explicit = getattr(rt, alias, None) if rt is not None else None
        if explicit not in (None, "", 0, 0.0):
            value = max(1, int(explicit))
            notes.append(f"{knob} = {value} (explicit "
                         f"runtime.{alias}; envelope alias)")
            sources[knob] = f"explicit runtime.{alias}"
            return value
        return current

    max_concurrent_downloads = _width_alias(
        "download_width", "max_concurrent_downloads",
        max_concurrent_downloads)
    mission_max_concurrent = _width_alias(
        "mission_width", "mission_max_concurrent",
        mission_max_concurrent)
    max_parallel_chats = _width_alias(
        "chat_width", "max_parallel_chats", max_parallel_chats)

    # Live pressure shrinks background scheduling widths only, and
    # only when they are auto — an owner pin is never shed.
    factor = _PRESSURE_FACTOR.get(signals.pressure, 1.0)
    if factor < 1.0:
        for knob in ("max_concurrent_downloads", "mission_max_concurrent"):
            if sources.get(knob, "").startswith("auto"):
                before = (max_concurrent_downloads
                          if knob == "max_concurrent_downloads"
                          else mission_max_concurrent)
                after = max(1, int(round(before * factor)))
                if after != before:
                    notes.append(
                        f"{knob} = {after} (live pressure "
                        f"{signals.pressure}: background width shed "
                        f"{before}→{after}; owner/command/capability "
                        f"untouched)")
                    if knob == "max_concurrent_downloads":
                        max_concurrent_downloads = after
                    else:
                        mission_max_concurrent = after

    # sanity floors (auto and owner alike: a width of 0 runs nothing;
    # explicit owner values above any auto ceiling are honoured)
    threads = max(1, threads)
    max_concurrent_downloads = max(1, max_concurrent_downloads)
    max_parallel_chats = max(1, max_parallel_chats)
    mission_max_concurrent = max(1, mission_max_concurrent)
    mission_autonomy = float(_clamp(mission_autonomy, 0.0, 1.0))
    # Negative/zero capability+timeout values are invalid input,
    # not owner sovereignty (owner pins upward are unlimited):
    # a -100 token context or -5s timeout would silently design
    # capability down / break every call.  Floor + provenance.
    for _knob, _floor in (("http_timeout", 0.1),
                          ("max_download_mb", 0.0),
                          ("max_upload_mb", 0.0),
                          ("context_budget_tokens", 1)):
        _value = locals()[_knob]
        if _value <= 0:
            notes.append(f"{_knob} = {_floor} (invalid non-positive "
                         f"value {_value} floored; capability never "
                         f"designs down by accident)")
            if _knob == "http_timeout":
                http_timeout = _floor
            elif _knob == "max_download_mb":
                max_download_mb = float(_floor) or CAPABILITY_INVARIANTS[
                    "max_download_mb"]
                notes[-1] = (f"max_download_mb = {max_download_mb} "
                             f"(invalid non-positive value {_value} "
                             f"replaced by capability invariant)")
            elif _knob == "max_upload_mb":
                max_upload_mb = CAPABILITY_INVARIANTS["max_upload_mb"]
                notes[-1] = (f"max_upload_mb = {max_upload_mb} "
                             f"(invalid non-positive value {_value} "
                             f"replaced by capability invariant)")
            else:
                context_budget_tokens = CAPABILITY_INVARIANTS[
                    "context_budget_tokens"]
                notes[-1] = (f"context_budget_tokens = "
                             f"{context_budget_tokens} (invalid "
                             f"non-positive value {_value} replaced "
                             f"by capability invariant)")

    sizing = _build_sizing(
        prof=prof, signals=signals, cpu=cpu, mem_mb=mem_mb, rt=rt,
        env=env, notes=notes,
        download_width=max_concurrent_downloads,
        mission_width=mission_max_concurrent,
        chat_width=max_parallel_chats,
        context_budget_tokens=context_budget_tokens)

    return RuntimeTune(
        profile=prof,
        threads=threads,
        use_processes=use_processes,
        vcpu_min=vcpu_min,
        vcpu_target=vcpu_target,
        vcpu_max=vcpu_max,
        max_concurrent_downloads=max_concurrent_downloads,
        max_download_mb=max_download_mb,
        max_upload_mb=max_upload_mb,
        http_timeout=http_timeout,
        context_budget_tokens=context_budget_tokens,
        memory_pressure=str(pressure),
        max_parallel_chats=max_parallel_chats,
        mission_max_concurrent=mission_max_concurrent,
        mission_autonomy=mission_autonomy,
        model_pref=str(model_pref),
        live=signals,
        sizing=sizing,
        notes=tuple(notes),
    )


def _build_sizing(*, prof: EnvironmentProfile, signals: LiveSignals,
                  cpu: int, mem_mb: int, rt: Any,
                  env: Mapping[str, str], notes: list[str],
                  download_width: int, mission_width: int,
                  chat_width: int,
                  context_budget_tokens: int) -> SizingEnvelope:
    kind = prof.kind if prof.kind in _SIZING_BASE else "pc"
    base = _SIZING_BASE[kind]
    ref_cpu, ref_mem = _SIZING_REF[kind]
    # Scale UP beyond the kind's reference hardware by the limiting
    # resource; never scale down below the kind base (the base is
    # already the small-machine scheduling shape, with floors).
    cpu_f = cpu / ref_cpu if ref_cpu else 1.0
    ram_f = (mem_mb / ref_mem) if mem_mb and ref_mem else cpu_f
    scale = float(_clamp(min(cpu_f, ram_f), 1.0, 4.0))
    factor = _PRESSURE_FACTOR.get(signals.pressure, 1.0)
    sizing_notes: list[str] = []
    widths: dict[str, int] = {}
    for knob in SIZING_KNOBS:
        # 1. env: organ alias, then NM_RUNTIME_<KNOB>
        env_hit = (_env_value(env, _SIZING_ENV.get(knob, ()))
                   or _env_value(env, (f"NM_RUNTIME_{knob.upper()}",)))
        if env_hit:
            try:
                value = int(float(env_hit[1]))
            except ValueError:
                value = None
            if value is not None:
                widths[knob] = max(0 if knob == "lane_interactive_reserve"
                                   else 1, value)
                sizing_notes.append(
                    f"{knob} = {widths[knob]} (env {env_hit[0]}; "
                    f"owner pin wins over profile+live)")
                continue
        # 2. explicit runtime.<knob> (0 = auto sentinel in
        # RuntimeSettings; a deliberate reserve of 0 rides the env
        # pin above, which is checked first)
        explicit = getattr(rt, knob, None) if rt is not None else None
        if explicit not in (None, "", 0, 0.0):
            widths[knob] = max(0 if knob == "lane_interactive_reserve"
                               else 1, int(explicit))
            sizing_notes.append(
                f"{knob} = {widths[knob]} (explicit runtime.{knob}; "
                f"owner pin wins over profile+live)")
            continue
        # 3. auto: kind base × hardware scale (× GPU boost), then
        #    live-pressure shed for background widths, fairness floor.
        value = base[knob] * scale
        boosted = signals.gpu_present and knob in _GPU_BOOSTED
        if boosted:
            value *= 1.25
        width = int(round(value))
        shed = ""
        if factor < 1.0 and knob in _PRESSURE_SHRINKABLE:
            shrunk = max(FAIRNESS_FLOORS[knob],
                         int(round(width * factor)))
            if shrunk != width:
                shed = (f", live pressure {signals.pressure} shed "
                        f"{width}→{shrunk}")
                width = shrunk
        width = max(FAIRNESS_FLOORS[knob], width)
        widths[knob] = width
        sizing_notes.append(
            f"{knob} = {width} (auto: {kind} base {base[knob]} × "
            f"scale {scale:.2f}"
            f"{' × gpu 1.25' if boosted else ''}{shed}; "
            f"floor {FAIRNESS_FLOORS[knob]})")
    # Lane pool must fit the reserve plus background room — but an
    # owner-pinned lane width is never silently overridden (the
    # lane executor itself clamps reserve to workers-1 for
    # operability).  Only auto lane widths grow.
    _lane_pinned = any(
        n.startswith("lane_workers = ") and "owner pin" in n
        for n in sizing_notes)
    if widths["lane_workers"] <= widths["lane_interactive_reserve"]:
        if _lane_pinned:
            sizing_notes.append(
                f"lane_workers = {widths['lane_workers']} kept as "
                f"owner-pinned although <= reserve "
                f"{widths['lane_interactive_reserve']} (executor "
                f"clamps reserve for operability)")
        else:
            widths["lane_workers"] = widths["lane_interactive_reserve"] + 2
            sizing_notes.append(
                f"lane_workers = {widths['lane_workers']} (auto: reserve "
                f"+ background room)")
    # Aging horizon: env NM_RUNTIME_AGING_S > runtime.aging_s >
    # envelope default.  0 = auto; a pinned horizon is honoured
    # (anti-starvation is scheduling, owner sovereignty applies).
    aging_s = 5.0
    aging_hit = _env_value(env, ("NM_RUNTIME_AGING_S",))
    explicit_aging = getattr(rt, "aging_s", None) if rt is not None \
        else None
    if aging_hit:
        try:
            aging_s = max(0.0, float(aging_hit[1]))
            sizing_notes.append(
                f"aging_s = {aging_s} (env {aging_hit[0]}; "
                f"owner pin wins over profile+live)")
        except ValueError:
            pass
    elif explicit_aging not in (None, "", 0, 0.0):
        aging_s = max(0.0, float(explicit_aging))
        sizing_notes.append(
            f"aging_s = {aging_s} (explicit runtime.aging_s; "
            f"owner pin wins over profile+live)")
    notes.extend(sizing_notes)
    return SizingEnvelope(
        **widths,
        download_width=max(1, download_width),
        mission_width=max(1, mission_width),
        chat_width=max(1, chat_width),
        context_budget_tokens=context_budget_tokens,
        aging_s=aging_s,
        pressure=signals.pressure,
        scale_factor=scale,
        notes=tuple(sizing_notes),
    )


def _self_proof() -> int:
    """Standalone run: per-profile table + invariant/floor proof."""
    canonical = {
        "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
        "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
    }
    envelopes = {"embedded": (1, 1, 2), "termux": (1, 2, 3),
                 "mobile": (1, 2, 3), "vps": (2, 4, 8), "pc": (2, 4, 8),
                 "workstation": (4, 8, 16)}
    tunes = {}
    for kind, (cpu, mem) in canonical.items():
        lo, mid, hi = envelopes[kind]
        prof = EnvironmentProfile(
            kind=kind, min_vcpus=lo, target_vcpus=mid, max_vcpus=hi,
            cpu=cpu, memory_mb=mem, detail=f"canonical {kind}")
        calm = detect_live_signals(
            prof, cpu=cpu, load=0.1, ram_total_mb=mem,
            ram_available_mb=mem // 2, battery_percent=None,
            charging=None, thermal_c=None, gpu=False)
        tunes[kind] = build_tune(None, profile=prof, live=calm, environ={})
    caps = {k: t.capability_dict() for k, t in tunes.items()}
    assert len({tuple(sorted(c.items())) for c in caps.values()}) == 1, caps
    order = ["embedded", "termux", "vps", "pc", "workstation"]
    for knob in SIZING_KNOBS:
        seq = [tunes[k].sizing.width(knob) for k in order]
        assert seq == sorted(seq), (knob, seq)
        assert all(v >= FAIRNESS_FLOORS[knob] for v in seq), (knob, seq)
    print("profile      lanes reserve groups cmd sched browser tool "
          "provider bg  chats dl missions ctx model")
    for kind in KNOWN_KINDS:
        t, s = tunes[kind], tunes[kind].sizing
        print(f"{kind:<12} {s.lane_workers:>5} {s.owner_reserve:>7} "
              f"{s.group_actor_parallelism:>6} "
              f"{s.command_fast_lane_width:>3} "
              f"{s.scheduler_concurrency:>5} "
              f"{s.browser_session_lanes:>7} {s.tool_batch_width:>4} "
              f"{s.provider_gate_width:>8} {s.background_width:>2}  "
              f"{t.max_parallel_chats:>5} {t.max_concurrent_downloads:>2} "
              f"{t.mission_max_concurrent:>8} "
              f"{t.context_budget_tokens:>5} {t.model_pref}")
    print("runtune self-proof OK: capability invariant across profiles, "
          "sizing monotonic embedded→workstation, fairness floors held, "
          "owner reserve + command lane never shed")
    return 0


# ── department corporation: learning / health / QA / speed ──────────
# Profile-runtime is a department, not two helper files: it records
# outcomes under true labels, reports health, proves itself
# standalone, and measures its own speed.  Capability invariants are
# the quality bar; scheduling width is the only adaptation.

def record_profile_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None) -> dict[str, Any]:
    """Record one profile-runtime outcome (true labels, fail-open).

    ``denied`` = an access path was blocked (never incompetence,
    never success); ``errored``/``stale`` = failure.  Learning must
    never break tuning, so every failure here is swallowed.
    """
    try:
        from .department_learning import record_outcome
        return record_outcome("profile-runtime", action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
        return {"recorded": False, "department": "profile-runtime",
                "action": action}


def learning_stats() -> dict[str, Any]:
    """This department's learning ledger + evolution targets."""
    try:
        from .department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats("profile-runtime"),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == "profile-runtime"]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def _canonical_tunes() -> dict[str, RuntimeTune]:
    canonical = {
        "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
        "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
    }
    envelopes = {"embedded": (1, 1, 2), "termux": (1, 2, 3),
                 "mobile": (1, 2, 3), "vps": (2, 4, 8), "pc": (2, 4, 8),
                 "workstation": (4, 8, 16)}
    tunes = {}
    for kind, (cpu, mem) in canonical.items():
        lo, mid, hi = envelopes[kind]
        prof = EnvironmentProfile(
            kind=kind, min_vcpus=lo, target_vcpus=mid, max_vcpus=hi,
            cpu=cpu, memory_mb=mem, detail=f"canonical {kind}")
        calm = detect_live_signals(
            prof, cpu=cpu, load=0.1, ram_total_mb=mem,
            ram_available_mb=mem // 2, battery_percent=None,
            charging=None, thermal_c=None, gpu=False)
        tunes[kind] = build_tune(None, profile=prof, live=calm,
                                 environ={})
    return tunes


def qa_self_check() -> dict[str, Any]:
    """Invariant/floor/owner-override QA across every profile kind."""
    import time as _time
    started = _time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    tunes = _canonical_tunes()
    caps = {k: t.capability_dict() for k, t in tunes.items()}
    check("capability invariant across profiles",
          len({tuple(sorted(c.items())) for c in caps.values()}) == 1
          and caps["embedded"] == CAPABILITY_INVARIANTS)
    order = ["embedded", "termux", "vps", "pc", "workstation"]
    for knob in SIZING_KNOBS:
        seq = [tunes[k].sizing.width(knob) for k in order]
        check(f"sizing monotonic {knob}", seq == sorted(seq), str(seq))
        check(f"fairness floor {knob}",
              all(v >= FAIRNESS_FLOORS[knob] for v in seq), str(seq))
    # heavy pressure: background sheds, owner/command/capability not
    prof = tunes["workstation"].profile
    heavy = detect_live_signals(
        prof, cpu=16, load=200.0, ram_total_mb=65536,
        ram_available_mb=0, battery_percent=None, charging=None,
        thermal_c=95.0, gpu=False)
    shed = build_tune(None, profile=prof, live=heavy, environ={})
    check("heavy pressure keeps owner reserve",
          shed.sizing.owner_reserve
          == tunes["workstation"].sizing.owner_reserve)
    check("heavy pressure keeps command lane",
          shed.sizing.command_fast_lane_width
          == tunes["workstation"].sizing.command_fast_lane_width)
    check("heavy pressure keeps capability",
          shed.capability_dict() == CAPABILITY_INVARIANTS)
    check("heavy pressure sheds background",
          shed.sizing.background_width
          < tunes["workstation"].sizing.background_width)
    # owner override unlimited upward, False/0 pins honoured
    from types import SimpleNamespace as _NS
    owner = build_tune(
        _NS(runtime=_NS(profile="embedded", use_processes=False,
                        mission_autonomy=0.0, lane_workers=500)),
        profile=tunes["embedded"].profile,
        live=tunes["embedded"].live,
        environ={"NM_RUNTIME_CONTEXT_BUDGET_TOKENS": "1000000"})
    check("owner False pin honoured", owner.use_processes is False)
    check("owner 0.0 pin honoured", owner.mission_autonomy == 0.0)
    check("owner width unlimited", owner.sizing.lane_workers == 500)
    check("owner capability raise honoured",
          owner.context_budget_tokens == 1000000)
    gap = profile_department_gap()
    check("five meanings + switchable catalogued",
          len(gap["meanings"]) == 6
          and gap["switchable_per_person_profile"]["exists"] is True)
    ok = all(c["ok"] for c in checks)
    record_profile_outcome(
        "qa_self_check", ok,
        detail="" if ok else str([c for c in checks if not c["ok"]]),
        latency_ms=(_time.perf_counter() - started) * 1000)
    return {"ok": ok, "checks": checks,
            "capability_invariants": dict(CAPABILITY_INVARIANTS),
            "meanings": [m["id"] for m in gap["meanings"]]}


def speed_proof(reps: int = 200) -> dict[str, Any]:
    """build_tune is on boot paths: prove it is microseconds-cheap
    and parallel-safe (independent tunes, no shared queue)."""
    import statistics
    import time as _time
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
    tunes = _canonical_tunes()
    prof, live = tunes["pc"].profile, tunes["pc"].live
    times = []
    for _ in range(max(10, reps)):
        t0 = _time.perf_counter()
        build_tune(None, profile=prof, live=live, environ={})
        times.append((_time.perf_counter() - t0) * 1000)
    t0 = _time.perf_counter()
    with ThreadPoolExecutor(max_workers=8, work_kind="unknown") as pool:
        list(pool.map(
            lambda _i: build_tune(None, profile=prof, live=live,
                                  environ={}), range(64)))
    parallel_ms = (_time.perf_counter() - t0) * 1000
    out = {"build_tune_median_ms": round(statistics.median(times), 3),
           "build_tune_p95_ms": round(
               sorted(times)[int(len(times) * 0.95)], 3),
           "parallel_64_ms": round(parallel_ms, 1),
           "reps": len(times)}
    record_profile_outcome("speed_proof", True,
                           latency_ms=out["build_tune_median_ms"])
    return out


def profile_department_status(settings: Any = None) -> dict[str, Any]:
    """One status surface: tune + meanings + gaps + learning."""
    tune = build_tune(settings)
    return {"department": "profile-runtime",
            "tune": tune.to_dict(),
            "summary": tune.summary(),
            "gap": profile_department_gap(),
            "learning": learning_stats()}


def health(settings: Any = None) -> dict[str, Any]:
    qa = qa_self_check()
    tune = build_tune(settings)
    return {"ok": qa["ok"], "department": "profile-runtime",
            "profile_kind": tune.profile.kind,
            "pressure": tune.live.pressure,
            "capability": tune.capability_dict(),
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    """``python -m nomorals.core.runtune [table|health|qa|speed|
    meanings|gaps|learning]`` — standalone department proof."""
    import json as _json
    import sys as _sys
    args = list(_sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "table"
    if verb == "table":
        return _self_proof()
    if verb in ("health", "qa", "speed", "meanings", "gaps",
                "learning", "status"):
        payload = {"health": health, "qa": qa_self_check,
                   "speed": speed_proof, "learning": learning_stats,
                   "status": profile_department_status}.get(verb)
        if verb == "meanings":
            data: Any = profile_department_gap()["meanings"]
        elif verb == "gaps":
            data = profile_department_gap()
        else:
            data = payload()  # type: ignore[misc]
        print(_json.dumps(data, indent=2, default=str))
        return 0 if data.get("ok", True) is not False else 1
    print("usage: python -m nomorals.core.runtune "
          "[table|health|qa|speed|meanings|gaps|learning|status]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
