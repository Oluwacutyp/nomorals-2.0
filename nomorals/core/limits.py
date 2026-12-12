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
from typing import Any, MutableSequence, Sequence, TypeVar

__all__ = [
    "env_limit",
    "env_float",
    "is_unlimited",
    "tail",
    "trim_inplace",
    "display_max_chars",
    "clip_display",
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
