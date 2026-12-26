"""Verification domains department: registry + risk weights.

The built-in five domains are the seeded charter; the owner may
teach the studio new domains without limit — including replacing
a built-in seeder with their own (owner sovereignty; the
replacement actually runs). Gap severity and domain risk weights
live here so direction ranking and gap reasons read the same
truth. Learning wiring is fail-open and lazy (no cycles).
"""

from __future__ import annotations

import os
import threading
from typing import Any

from .records import STATUSES  # noqa: F401  (charter re-export)

__all__ = [
    "DOMAINS", "domain_risk", "domain_weight", "register_domain",
    "registered_domains", "stale_after_days", "unregister_domain",
]

DOMAINS = ("llm", "voice", "media", "bridge", "tools")


_SEVERITY = {"unverified": 3, "unknown": 2, "docs_verified": 1,
             "verified_live": 0}


_DOMAIN_WEIGHT = {"llm": 3, "bridge": 2, "tools": 2, "voice": 1,
                  "media": 1}


_RISK = {
    "llm": ("router may select a provider whose auth, model ids, or "
            "wire shape have never survived a real call; failure "
            "surfaces mid-conversation as a dead rung"),
    "voice": ("backend may be uninstalled, model-less, or broken on "
              "this machine; failure surfaces when speech is "
              "requested, not before"),
    "media": ("backend may lack weights, VRAM, or a working pipeline "
              "on this machine; failure surfaces mid-render"),
    "bridge": ("binary presence proves nothing about pairing, "
               "protocol drift, or message round-trips; failure "
               "surfaces as silently dropped owner traffic"),
    "tools": ("the published tool count may have drifted from the "
              "live registry; every surface quoting it inherits "
              "the error"),
}


_REGISTERED_DOMAINS: dict[str, dict[str, Any]] = {}


_registry_lock = threading.Lock()


def registered_domains() -> tuple[str, ...]:
    """Built-in + owner-registered domain names, charter first."""
    with _registry_lock:
        extra = tuple(_REGISTERED_DOMAINS)
    return DOMAINS + tuple(d for d in extra if d not in DOMAINS)


def register_domain(name: str, seeder: Any, *, risk: str = "",
                    weight: int = 1) -> str:
    """Register (or replace) a verification domain.

    ``seeder(root: Path) -> list[Row]`` runs on the parallel intake
    lanes with error isolation like every built-in specialist.
    """
    if name is not None and not isinstance(name, str):
        raise ValueError(f"domain name must be a string, "
                         f"got {name!r}")
    if not isinstance(risk, str):
        raise ValueError(f"risk must be a string, got {risk!r}")
    name = (name or "").strip().lower()
    if not name or not callable(seeder):
        raise ValueError("register_domain needs a name and a "
                         "callable seeder(root) -> list[Row]")
    if any(not (c.isalnum() or c in "_-") for c in name):
        raise ValueError(f"bad domain name {name!r} "
                         "(letters, digits, _ and - only)")
    if isinstance(weight, bool) or not isinstance(weight, int):
        raise ValueError(f"weight must be an int, got {weight!r}")
    with _registry_lock:
        _REGISTERED_DOMAINS[name] = {
            "seeder": seeder, "risk": risk or _RISK.get(name, ""),
            "weight": max(0, weight)}
    try:
        from .intake import clear_seed_cache

        clear_seed_cache()
    except Exception:  # noqa: BLE001 — cache is an accelerator
        pass
    _record("register_domain", True, detail=f"domain={name}")
    return name


def stale_after_days() -> int:
    """Days after which a verified mark needs re-verification.

    ``NM_VERIFICATION_STALE_DAYS`` (default 90; owner ``0`` =
    never stale, unlimited).  A verification from last year is
    evidence about last year — the matrix must say so.
    """
    try:
        return max(0, int(os.environ.get(
            "NM_VERIFICATION_STALE_DAYS", "90")))
    except ValueError:
        return 90


def _record(action: str, success: bool, *, detail: str = "",
            latency_ms: float | None = None,
            status: str | None = None) -> None:
    """Department-learning wiring, fail-open (lazy: no cycle)."""
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks records
        pass


def unregister_domain(name: str) -> bool:
    """Remove an owner-registered domain (built-ins remain)."""
    if name is not None and not isinstance(name, str):
        return False
    key = (name or "").strip().lower()
    with _registry_lock:
        removed = _REGISTERED_DOMAINS.pop(key, None) is not None
    if removed:
        try:
            from .intake import clear_seed_cache

            clear_seed_cache()
        except Exception:  # noqa: BLE001 — cache is an accelerator
            pass
        _record("unregister_domain", True, detail=f"domain={key}")
    return removed


def domain_weight(domain: str) -> int:
    """Gap-ranking weight: registered override wins over charter."""
    key = domain.strip().lower() if isinstance(domain, str) else ""
    with _registry_lock:
        spec = _REGISTERED_DOMAINS.get(key)
    if spec is not None:
        return int(spec["weight"])
    return _DOMAIN_WEIGHT.get(key, 0)


def domain_risk(domain: str) -> str:
    """Risk statement for a domain (registered override wins)."""
    key = domain.strip().lower() if isinstance(domain, str) else ""
    with _registry_lock:
        spec = _REGISTERED_DOMAINS.get(key)
    if spec is not None and spec.get("risk"):
        return str(spec["risk"])
    return _RISK.get(key, "")
