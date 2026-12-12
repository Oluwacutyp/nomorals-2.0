"""Planning caps — every bound in this package, user-configurable.

Census #20 (base 4f0beb8): ``nomorals/planning`` carried hard,
non-configurable bounds — a 50,000-iteration Monte-Carlo clamp, a
200-step refusal, and a 200-entry failure ring. The standing rule is
that any limit that remains must be user-configurable with unlimited
as the default, so every bound here reads an env var and ``0`` (or
unset) means unlimited. A caller that passes an explicit value still
decides its own run — these bounds only cap what a caller leaves
open-ended.

* ``NM_PLANNING_MAX_MC_ITERATIONS`` — Monte-Carlo iteration clamp
  (default 0 = no clamp; the per-call default stays
  ``_DEFAULT_MC_ITERATIONS`` = 10,000 when the caller passes nothing).
* ``NM_PLANNING_MAX_MC_STEPS`` — max steps per Monte-Carlo run
  (default 0 = unlimited; was a hard 200-step refusal).
* ``NM_PLANNING_MAX_FAILURES`` — failure-ledger ring size
  (default 0 = unlimited; was a hard 200-entry ring).
* ``NM_PLANNING_MAX_LIST`` — list rendering cap for the planning
  service / tool / CLI (default 0 = unlimited; truncation, when a
  cap is set, is always reported, never silent).

Stdlib only; safe to import from any layer in the package.
"""

from __future__ import annotations

import os

__all__ = [
    "mc_max_iterations",
    "mc_max_steps",
    "max_failures",
    "max_list",
    "cap_list",
]


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default)."""
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def mc_max_iterations() -> int:
    """Monte-Carlo iteration clamp; 0 = no clamp."""
    return _env_cap("NM_PLANNING_MAX_MC_ITERATIONS")


def mc_max_steps() -> int:
    """Max steps per Monte-Carlo run; 0 = unlimited."""
    return _env_cap("NM_PLANNING_MAX_MC_STEPS")


def max_failures() -> int:
    """Failure-ledger ring size; 0 = unlimited."""
    return _env_cap("NM_PLANNING_MAX_FAILURES")


def max_list() -> int:
    """List rendering cap for planning surfaces; 0 = unlimited."""
    return _env_cap("NM_PLANNING_MAX_LIST")


def cap_list(rows: list, cap: int | None = None) -> tuple[list, bool]:
    """Apply the list cap; returns (rows, truncated?)."""
    limit = max_list() if cap is None else max(0, int(cap or 0))
    if limit and len(rows) > limit:
        return rows[:limit], True
    return rows, False
