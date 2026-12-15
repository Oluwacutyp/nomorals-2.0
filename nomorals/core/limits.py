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
    "trim_inplace",
    "display_max_chars",
    "clip_display",
    "CapSpec",
    "register_cap",
    "cap_value",
    "caps_status",
    "registered_caps",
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
