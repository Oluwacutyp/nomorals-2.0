"""Config for the universal learning substrate (:mod:`nomorals.learning`).

Every limit is user-configurable with **unlimited as the default**:
``0`` means no cap — the substrate never silently stops learning
because a number ran out.  A cap, when the owner sets one, is a
budget, not a correctness condition: hitting it ends the current
pass with a plain report, never with a claimed skill that was not
verified.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "default_registry_path",
    "learn_config",
]

#: Default tick cadence for the open-ended learning pass.
#: ``NM_LEARN_TICK_SPEC`` — same spec language as every durable job
#: (``every 1h``, ``every 30m``, cron …).  Empty disables the tick.
DEFAULT_TICK_SPEC = "every 1h"

#: 0 = unlimited (the default): how many search results a research
#: pass keeps per area.  ``NM_LEARN_MAX_SOURCES``.
DEFAULT_MAX_SOURCES = 0

#: 0 = unlimited (the default): how many extracted techniques one
#: learn pass attempts to implement + verify.
#: ``NM_LEARN_MAX_TECHNIQUES``.
DEFAULT_MAX_TECHNIQUES = 0


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if str(value) != raw.lstrip("+") or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def learn_config() -> dict:
    """Current learning config, from env, with unlimited defaults."""
    return {
        "tick_spec": (os.environ.get("NM_LEARN_TICK_SPEC")
                      or DEFAULT_TICK_SPEC),
        "max_sources": _int_env("NM_LEARN_MAX_SOURCES",
                                DEFAULT_MAX_SOURCES),
        "max_techniques": _int_env("NM_LEARN_MAX_TECHNIQUES",
                                   DEFAULT_MAX_TECHNIQUES),
    }


def default_registry_path() -> str:
    """Standalone registry file, beside the distillation stores.

    Honours ``NM_HOME`` (the one-system home seam every other store
    uses): an isolated/test/standalone run must never write into the
    owner's real ``~/.nomorals`` just because no DB was injected.
    """
    home = (os.environ.get("NM_HOME") or "").strip() or \
        (os.environ.get("NOMORALS_HOME") or "").strip()
    base = Path(home).expanduser() if home else Path.home() / ".nomorals"
    return str(base / "data" / "learning.db")
