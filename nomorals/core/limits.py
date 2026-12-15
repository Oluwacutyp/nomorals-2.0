"""Shared cap/limit resolution for the core subsystem (caps round).

One convention everywhere in ``nomorals.core``:

* A limit of ``0`` (or negative) means **unlimited** — never
  "keep nothing", never "deny everything".
* Limits are read from the environment **at call time** via
  :func:`env_limit` / :func:`env_float`, so an owner knob takes
  effect without a restart and tests can flip it with monkeypatch.
* Where a cap silently dropped data, the default is unlimited
  (``0``). Protective bounds (retry counts, display widths, egress
  budgets) keep a finite default but accept ``0`` = unlimited as an
  explicit opt-in.

Stdlib only, imports nothing from ``nomorals`` — safe to import from
any core module without an import cycle.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any, MutableSequence, Sequence, TypeVar

__all__ = [
    "env_limit",
    "env_float",
    "is_unlimited",
    "tail",
    "take",
    "trim_inplace",
    "display_max_chars",
    "clip_display",
    "CapSpec",
    "register_cap",
    "cap_value",
    "caps_status",
    "registered_caps",
    "CORE_CAPS",
]

T = TypeVar("T")


def env_limit(name: str, default: int = 0) -> int:
    """Integer limit from env ``name``, read fresh on every call.

    Unset or unparsable → ``default``. A parsed value ``<= 0``
    normalizes to ``0`` = unlimited.
    """
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return int(default)
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return int(default)
    return value if value > 0 else 0


def env_float(name: str, default: float = 0.0) -> float:
    """Float limit/TTL from env ``name``, read fresh on every call.

    Unset or unparsable → ``default``. A parsed value ``<= 0``
    normalizes to ``0.0`` (unlimited / no expiry, per call site).
    """
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return float(default)
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return float(default)
    return value if value > 0 else 0.0


def is_unlimited(limit: int | float | None) -> bool:
    """True when ``limit`` is the unlimited sentinel (None or <= 0)."""
    return limit is None or limit <= 0


def tail(items: Sequence[T], limit: int) -> list[T]:
    """Last ``limit`` items; all of them when ``limit`` is unlimited.

    Guards the classic ``items[-0:]`` bug (which returns everything
    by accident, undocumented): here ``0`` = all is the contract.
    """
    if is_unlimited(limit):
        return list(items)
    return list(items[-int(limit):])


def take(items: Sequence[T], limit: int) -> list[T]:
    """First ``limit`` items; all of them when ``limit`` is unlimited.

    The ``[:0]`` counterpart of :func:`tail`: a plain ``items[:limit]``
    slice silently returns nothing when the limit is ``0``, so every
    first-N enforcement site converted by the cap sweep (slice 23)
    goes through here instead of slicing directly.
    """
    if is_unlimited(limit):
        return list(items)
    return list(items[:int(limit)])


def trim_inplace(items: MutableSequence[Any], limit: int) -> None:
    """Drop oldest entries so ``items`` holds at most ``limit``.

    No-op when ``limit`` is unlimited (``<= 0``).
    """
    if is_unlimited(limit):
        return
    over = len(items) - int(limit)
    if over > 0:
        del items[:over]


def display_max_chars(default: int = 0) -> int:
    """Shared display-truncation width (``NM_CORE_DISPLAY_MAX_CHARS``).

    ``0`` = unlimited (no clipping). Call sites that historically
    clipped at a finite width pass it as ``default`` so behaviour is
    unchanged until the owner sets the knob; setting it to ``0``
    explicitly removes the clip everywhere it is applied.
    """
    return env_limit("NM_CORE_DISPLAY_MAX_CHARS", default)


def clip_display(text: str, default: int = 0) -> str:
    """Clip ``text`` to the display width, with an explicit marker.

    Never a silent cut: a clipped string ends with
    ``… (+N more chars)``. Unlimited width returns ``text`` whole.
    """
    limit = display_max_chars(default)
    if is_unlimited(limit) or len(text) <= limit:
        return text
    return text[:limit] + f"… (+{len(text) - limit} more chars)"


# ── cap registry (hard-cap sweep) ──────────────────────────────────────

@dataclass(frozen=True)
class CapSpec:
    """One user-configurable cap.

    ``env_key`` is the ``NM_<AREA>_*`` knob; ``default`` is today's
    behaviour (the value the code shipped with before the sweep);
    ``protective`` marks a bound that genuinely guards against
    unbounded resource exhaustion (decode/parse bytes, element
    counts, solver work) — it keeps its finite default but is still
    configurable and settable to ``0`` = unlimited. ``module`` is
    the module that owns the cap, filled in from the caller's frame.
    """

    env_key: str
    default: int | float
    area: str
    what: str
    protective: bool = False
    module: str = ""


#: env_key → CapSpec, in first-registration order. Populated by
#: :func:`register_cap` calls at the definition site of each converted
#: cap; a cap only shows up in :func:`caps_status` once its owning
#: module has been imported.
_CAP_REGISTRY: dict[str, CapSpec] = {}


def _caller_module() -> str:
    try:
        frame = sys._getframe(2)
        return str(frame.f_globals.get("__name__", ""))
    except Exception:  # noqa: BLE001 - best-effort introspection
        return ""


def register_cap(env_key: str, default: int | float, *, area: str,
                 what: str, protective: bool = False) -> int | float:
    """Resolve a cap from the environment and register it.

    Returns the live value: the env knob when set, else ``default``.
    ``0`` (or negative) in the env means unlimited — the return is
    ``0`` / ``0.0`` and enforcement sites must treat that as "no
    bound" (see :func:`tail`, :func:`trim_inplace`, or an explicit
    ``if cap and ...`` guard). Float defaults resolve via
    :func:`env_float`, int defaults via :func:`env_limit`.

    Registering the same ``env_key`` twice with a different default,
    area or description is a programming error and raises — the
    registry is the single source of truth for the caps-status view,
    so two owners may not disagree about one knob.
    """
    spec = CapSpec(env_key=env_key, default=default, area=area, what=what,
                   protective=protective, module=_caller_module())
    existing = _CAP_REGISTRY.get(env_key)
    if existing is not None:
        if (existing.default != spec.default or existing.area != spec.area
                or existing.what != spec.what
                or existing.protective != spec.protective):
            raise ValueError(
                f"cap {env_key} registered twice with different specs: "
                f"{existing!r} vs {spec!r}")
        return cap_value(env_key, default)
    _CAP_REGISTRY[env_key] = spec
    return cap_value(env_key, default)


def cap_value(env_key: str, default: int | float) -> int | float:
    """Live value of a cap knob without registering it.

    Same resolution as :func:`register_cap` (env wins, ``0`` =
    unlimited, unparsable falls back to ``default``). Prefer
    :func:`register_cap` at definition sites so the knob shows up in
    the caps-status view; use this only where registration is handled
    elsewhere (e.g. a config object that owns the knob).
    """
    if isinstance(default, float):
        return env_float(env_key, default)
    return env_limit(env_key, int(default))


def registered_caps() -> list[CapSpec]:
    """Registered caps, in first-registration order."""
    return list(_CAP_REGISTRY.values())


# ── core caps table (caps sweep slice 19) ────────────────────────────
# Every ``NM_CORE_*`` knob that was already env-driven at its call
# site via ``env_limit`` / ``env_float`` (verified defaults below)
# but invisible to the caps-status view. Registration only — call
# sites keep their own resolution, so behaviour is unchanged. The
# table is the single source of truth for the registry default;
# each entry's default was read off the call site it names.
#
# Deliberately NOT here (see docs/CAPS_SWEEP_SLICE19.md):
# - ``NM_CORE_DISPLAY_MAX_CHARS`` — no single default (call sites
#   pass 300 / 500 / 0); ``NM_CORE_BARCODE_MAX_CANDIDATES`` — two
#   per-call defaults (1000 EAN / 5000 C128); ``NM_CORE_BARCODE_MAX_C``
#   — no code reads it at all (stale _ENV_MAP entry only);
# - ``NM_CORE_EGRESS_MAX_REDIRECTS`` — 0 means "no redirects", not
#   unlimited, so the registry contract would lie (slice-13 finance
#   precedent); the knob stays env-configurable as-is.
CORE_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_CORE_ANTIVIRUS_MAX_FILES", 0,
     "most files scanned in one directory scan", False),
    ("NM_CORE_BARCODE_MAX_C128_ENUM", 200_000,
     "most Code-128 hole combinations enumerated", True),
    ("NM_CORE_BARCODE_MAX_EAN_ENUM", 1_000_000,
     "most EAN hole combinations enumerated", True),
    ("NM_CORE_BARCODE_MAX_HOLES", 3,
     "most holes allowed in a Code-128 template", True),
    ("NM_CORE_DEGRADATION_TRANSITIONS_KEPT", 0,
     "degradation-ladder rung changes kept in history", False),
    ("NM_CORE_EGRESS_MAX_BYTES", 10_000_000,
     "most bytes one egress token may fetch", True),
    ("NM_CORE_EGRESS_MAX_REQUESTS", 100,
     "most requests one egress token may make", True),
    ("NM_CORE_ERROR_INTELLIGENCE_BREADCRUMBS_KEPT", 0,
     "error-intelligence breadcrumbs kept in the ring", False),
    ("NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS", 0,
     "most learned error groups kept", False),
    ("NM_CORE_EVENTS_DEAD_LETTER", 0,
     "most dead-lettered bus events kept", False),
    ("NM_CORE_EVENTS_HISTORY", 0,
     "most bus events kept in history", False),
    ("NM_CORE_EVENTS_JOURNAL_BYTES", 0,
     "most bytes in the bus journal", False),
    ("NM_CORE_EVENTS_MAX_QUEUE", 0,
     "most events queued on the bus", False),
    ("NM_CORE_FAILURES_MAX_ENTRIES", 0,
     "most failure-ledger entries kept per subsystem", False),
    ("NM_CORE_GRANTS_MAX_EVENTS", 0,
     "most grant events kept in the persisted grant registry", False),
    ("NM_CORE_GRANTS_MAX_LIVE", 0,
     "most live grant objects kept for in-process revocation", False),
    ("NM_CORE_INFERENCE_BILLS_KEPT", 0,
     "most inference bills kept", False),
    ("NM_CORE_INFLIGHT_EVENTS_KEPT", 0,
     "most inflight events kept", False),
    ("NM_CORE_JOBS_MAX_MISSED_HEARTBEATS", 5,
     "missed heartbeats before a job is presumed dead", False),
    ("NM_CORE_JOBS_TERMINAL_TTL_S", 1800.0,
     "seconds before terminal jobs are swept from the registry", False),
    ("NM_CORE_OBSERVABILITY_HISTOGRAM_WINDOW", 0,
     "most recent observations kept per histogram", False),
    ("NM_CORE_OBSERVABILITY_MAX_TRACES", 0,
     "most root spans retained by the tracer", False),
    ("NM_CORE_OPERATIONS_MAX_SLOTS", 0,
     "most open operation slots", False),
    ("NM_CORE_OPERATIONS_TTL_S", 600.0,
     "seconds before an open operation slot expires", False),
    ("NM_CORE_OWN_PROCESSES_MAX_ENDED_ROWS", 0,
     "most ended own-process rows kept", False),
    ("NM_CORE_OWN_PROCESSES_MAX_EVENTS", 0,
     "most own-process events kept", False),
    ("NM_CORE_PDF_MAX_PAGES", 0,
     "most PDF pages read in one call", False),
    ("NM_CORE_POLICY_AUDIT_LIMIT", 0,
     "most policy audit entries listed", False),
    ("NM_CORE_PROGRESS_EVENTS_KEPT", 0,
     "most progress events kept in memory per tracker", False),
    ("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE", 3,
     "most attempts allowed per progress source", False),
    ("NM_CORE_SHUTDOWN_HOOK_TIMEOUT_S", 10.0,
     "seconds before one shutdown hook is cut off", False),
    ("NM_CORE_TOOL_RENDER_MAX_DEPTH", 4,
     "deepest nesting rendered for a tool result", False),
    ("NM_CORE_TOOL_RENDER_MAX_FALLBACK_CHARS", 1000,
     "most chars in the tool-render fallback string", False),
    ("NM_CORE_TOOL_RENDER_MAX_ITEMS", 40,
     "most items rendered from a tool-result list", False),
    ("NM_CORE_TOOL_RENDER_MAX_LINES", 60,
     "most lines rendered for a tool result", False),
    ("NM_CORE_TOOL_RENDER_MAX_LINE_CHARS", 500,
     "most chars per rendered tool-result line", False),
    ("NM_CORE_TRUST_MAX_HOSTS", 0,
     "most trusted hosts kept", False),
)

for _env_key, _default, _what, _protective in CORE_CAPS:
    register_cap(_env_key, _default, area="core", what=_what,
                 protective=_protective)
del _env_key, _default, _what, _protective


def caps_status() -> dict[str, Any]:
    """Honest caps report for status surfaces.

    Every registered cap with its live value (re-read from the
    environment at call time, so a knob changed after import still
    shows current), its default, whether it is currently unlimited,
    and whether its finite default is protective. ``count`` /
    ``unlimited_count`` / ``protective_count`` summarise the set;
    a caller that wants the *whole* inventory (including caps whose
    modules were never imported) must import the owner modules first
    — see ``CAP_OWNER_MODULES`` in ``nomorals.tools.core_surfaces``.
    """
    entries: list[dict[str, Any]] = []
    for spec in _CAP_REGISTRY.values():
        current = cap_value(spec.env_key, spec.default)
        entries.append({
            "env_key": spec.env_key,
            "area": spec.area,
            "module": spec.module,
            "what": spec.what,
            "default": spec.default,
            "current": current,
            "unlimited": is_unlimited(current),
            "at_default": current == spec.default,
            "protective": spec.protective,
        })
    return {
        "count": len(entries),
        "unlimited_count": sum(1 for e in entries if e["unlimited"]),
        "protective_count": sum(1 for e in entries if e["protective"]),
        "caps": entries,
    }
