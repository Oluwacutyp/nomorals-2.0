"""Env-configurable limits for security (census #16, no-caps rule).

Every cap-class truncation that used to live as a literal in this
package (evidence/sample/list/text slices, audit file/history
ceilings, HackerOne page caps) reads an ``NM_SECURITY_*`` env var at
call time:

* unset / ``0`` / negative / unparsable -> the knob's documented
  default. For pure caps (how much evidence is shown, how many
  files a repo audit walks, how much scanned text is kept) that
  default is **unlimited** (``0``).
* a positive value is the finite cap the owner chose.

A few limits are protective rather than caps on the owner — the
third-party evidence sample (proof, not extraction), the audit-web
request budget (politeness / scope sanity), the verdict content
ceiling (memory), the bughunter memory rotation size. Those keep a
finite named default (documented per knob below) and are still
fully env-configurable; setting them to ``0`` disables the
protection (unlimited) where that is meaningful.

Knobs:
    NM_SECURITY_EVIDENCE_ITEMS_MAX  list truncations in evidence /
                                    verdict / dossier / report
                                    rendering; 0/unset = unlimited.
    NM_SECURITY_EVIDENCE_TEXT_MAX   text excerpts kept in evidence
                                    packs and reports; 0/unset =
                                    unlimited.
    NM_SECURITY_SCAN_TEXT_MAX       body-text window scanned for
                                    markers/secrets; 0/unset =
                                    whole body.
    NM_SECURITY_SAMPLE_MAX          third-party audit sample rows;
                                    unset = 5 protective (proof,
                                    not extraction); 0 = unlimited.
    NM_SECURITY_OWN_SAMPLE_MAX      own-asset audit sample rows;
                                    unset = 1000 protective;
                                    0 = unlimited.
    NM_SECURITY_AUDIT_MAX_FILES     repo-audit file walk; 0/unset =
                                    unlimited.
    NM_SECURITY_AUDIT_MAX_FILE_BYTES repo-audit per-file ceiling;
                                    0/unset = unlimited.
    NM_SECURITY_AUDIT_HISTORY_COMMITS git-history walk depth;
                                    0/unset = unlimited.
    NM_SECURITY_AUDIT_HISTORY_BYTES per-commit diff window;
                                    0/unset = unlimited.
    NM_SECURITY_AUDIT_DEPS_MAX      dependencies sent to the
                                    advisory feed; 0/unset = all.
    NM_SECURITY_AUDIT_WEB_MAX_REQUESTS exposure-scan request
                                    budget; unset = 80 protective;
                                    0 = unlimited.
    NM_SECURITY_VERDICT_MAX_CONTENT_BYTES verdict fetch/read
                                    ceiling; unset = 64 MiB
                                    protective; 0 = unlimited.
    NM_SECURITY_VERDICT_TEXT_SCAN_BYTES verdict pattern-battery
                                    text window; 0/unset = whole
                                    content.
    NM_SECURITY_HACKERONE_MAX_LIMIT HackerOne result cap;
                                    0/unset = unlimited (the
                                    per-call limit still applies).
    NM_SECURITY_HACKERONE_MAX_PAGES HackerOne pagination walk;
                                    0/unset = until exhausted.
    NM_SECURITY_BUGHUNTER_MEMORY_MAX_BYTES bughunter JSONL
                                    rotation; unset = 10 MiB
                                    protective; 0 = never rotate.

Per-probe Governor budgets (scope.py) are deliberately NOT here:
they are the scope contract itself — set per probe by the caller
(max_total / max_per_host / max_seconds), named at each call site,
and a probe with no scope refuses before any budget matters.
Parameterised result limits (planner ``limit=``, seed-source
``limit=``, race/graphql ``count=``) likewise stay parameters.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import Any, TypeVar

__all__ = ["env_int", "cap_seq", "cap_text", "knob_status", "KNOBS",
           "sample_cap", "own_sample_cap"]

#: (env name, default-when-unset description, protective?)
KNOBS: tuple[tuple[str, str, bool], ...] = (
    ("NM_SECURITY_EVIDENCE_ITEMS_MAX", "unlimited", False),
    ("NM_SECURITY_EVIDENCE_TEXT_MAX", "unlimited", False),
    ("NM_SECURITY_SCAN_TEXT_MAX", "unlimited", False),
    ("NM_SECURITY_SAMPLE_MAX", "5 protective", True),
    ("NM_SECURITY_OWN_SAMPLE_MAX", "1000 protective", True),
    ("NM_SECURITY_AUDIT_MAX_FILES", "unlimited", False),
    ("NM_SECURITY_AUDIT_MAX_FILE_BYTES", "unlimited", False),
    ("NM_SECURITY_AUDIT_HISTORY_COMMITS", "unlimited", False),
    ("NM_SECURITY_AUDIT_HISTORY_BYTES", "unlimited", False),
    ("NM_SECURITY_AUDIT_DEPS_MAX", "unlimited", False),
    ("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", "80 protective", True),
    ("NM_SECURITY_VERDICT_MAX_CONTENT_BYTES", "67108864 protective",
     True),
    ("NM_SECURITY_VERDICT_TEXT_SCAN_BYTES", "unlimited", False),
    ("NM_SECURITY_HACKERONE_MAX_LIMIT", "unlimited", False),
    ("NM_SECURITY_HACKERONE_MAX_PAGES", "unlimited", False),
    ("NM_SECURITY_BUGHUNTER_MEMORY_MAX_BYTES", "10485760 protective",
     True),
)

_DEFAULTS: dict[str, int] = {
    "NM_SECURITY_SAMPLE_MAX": 5,
    "NM_SECURITY_OWN_SAMPLE_MAX": 1000,
    "NM_SECURITY_AUDIT_WEB_MAX_REQUESTS": 80,
    "NM_SECURITY_VERDICT_MAX_CONTENT_BYTES": 64 * 1024 * 1024,
    "NM_SECURITY_BUGHUNTER_MEMORY_MAX_BYTES": 10 * 1024 * 1024,
}


def env_int(name: str, default: int | None = None) -> int:
    """Int knob: unset/unparsable -> ``default`` (the knob's named
    default when ``default`` is None); an explicit value wins,
    including ``0`` = unlimited/disabled. Negative reads as 0."""
    if default is None:
        default = _DEFAULTS.get(name, 0)
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


T = TypeVar("T")


def cap_seq(items: Iterable[T],
            knob: str = "NM_SECURITY_EVIDENCE_ITEMS_MAX") -> list[T]:
    """``items`` as a list, truncated only if the knob is finite."""
    out = list(items)
    cap = env_int(knob)
    return out[:cap] if cap else out


def cap_text(text: Any,
             knob: str = "NM_SECURITY_EVIDENCE_TEXT_MAX") -> str:
    """``text`` as str, truncated only if the knob is finite."""
    out = str(text or "")
    cap = env_int(knob)
    return out[:cap] if cap else out


def sample_cap() -> int:
    """Third-party audit sample cap (0 = unlimited)."""
    return env_int("NM_SECURITY_SAMPLE_MAX")


def own_sample_cap() -> int:
    """Own-asset audit sample cap (0 = unlimited)."""
    return env_int("NM_SECURITY_OWN_SAMPLE_MAX")


def knob_status() -> dict[str, dict[str, Any]]:
    """{knob: {value, default, effective, protective}}.

    ``value`` is the raw env string ('' when unset) — every knob
    here is a limit, never a credential, so showing it is safe.
    ``effective`` is the resolved int (0 = unlimited).
    """
    return {
        name: {"value": (os.environ.get(name) or "").strip(),
               "default": default,
               "effective": env_int(name),
               "protective": protective}
        for name, default, protective in KNOBS
    }


# ── caps registry (hard-cap sweep, slice 20) ─────────────────────────
# Every knob in KNOBS above, registered so ``/core caps`` lists it.
# Registration only — the resolvers (env_int / cap_seq / cap_text /
# sample_cap / own_sample_cap) keep their own env reads, so behaviour
# is unchanged. Defaults come from _DEFAULTS (0 = unlimited where
# the knob has no named finite default); protective flags come from
# KNOBS. The 0 semantics were verified per key against the
# enforcement points in docs/CAPS_SWEEP_SLICE20.md.
_SECURITY_CAP_WHAT: dict[str, str] = {
    "NM_SECURITY_EVIDENCE_ITEMS_MAX":
        "most items in an evidence list rendering",
    "NM_SECURITY_EVIDENCE_TEXT_MAX":
        "most chars of an evidence text excerpt",
    "NM_SECURITY_SCAN_TEXT_MAX":
        "most chars of body text scanned for markers/secrets",
    "NM_SECURITY_SAMPLE_MAX":
        "most third-party audit sample rows (proof, not extraction)",
    "NM_SECURITY_OWN_SAMPLE_MAX":
        "most own-asset audit sample rows",
    "NM_SECURITY_AUDIT_MAX_FILES":
        "most files a repo audit walks",
    "NM_SECURITY_AUDIT_MAX_FILE_BYTES":
        "largest file a repo audit reads, bytes",
    "NM_SECURITY_AUDIT_HISTORY_COMMITS":
        "most git-history commits a repo audit walks",
    "NM_SECURITY_AUDIT_HISTORY_BYTES":
        "largest per-commit diff window, bytes",
    "NM_SECURITY_AUDIT_DEPS_MAX":
        "most dependencies sent to the advisory feed",
    "NM_SECURITY_AUDIT_WEB_MAX_REQUESTS":
        "most requests one exposure scan may make",
    "NM_SECURITY_VERDICT_MAX_CONTENT_BYTES":
        "largest verdict fetch/read, bytes",
    "NM_SECURITY_VERDICT_TEXT_SCAN_BYTES":
        "most bytes of verdict content pattern-scanned",
    "NM_SECURITY_HACKERONE_MAX_LIMIT":
        "most HackerOne results kept per call",
    "NM_SECURITY_HACKERONE_MAX_PAGES":
        "most HackerOne pages walked (0 = until exhausted)",
    "NM_SECURITY_BUGHUNTER_MEMORY_MAX_BYTES":
        "largest bughunter memory file before rotation, bytes",
}

from ..core.limits import register_cap as _register_cap

for _name, _default_desc, _protective in KNOBS:
    _register_cap(_name, _DEFAULTS.get(_name, 0), area="security",
                  what=_SECURITY_CAP_WHAT[_name],
                  protective=_protective)
del _name, _default_desc, _protective, _register_cap
