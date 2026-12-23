"""Innate immunity — fast, pattern-based, no learning.

The innate layer is the skin and the reflexes: compiled-regex scanning
against injected pattern data. It never learns, never calls a model,
never touches the network. Two entry points share one engine:

* :func:`scan_content` — scan text against caller-supplied patterns.
* :func:`evaluate_live` — the red-team catalog's patterns evaluated
  LIVE on inbound content, not just in CI. The catalog is injected as
  plain data (a list of ``{id, class_id, pattern, severity}`` dicts);
  this module never imports the catalog.

Barriers are DATA, not implementation: the list of structural
defenses and what each one blocks, for callers to consult.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable

__all__ = [
    "BARRIERS",
    "InnateHit",
    "scan_content",
    "scan_many",
    "invalid_patterns",
    "evaluate_live",
]


# ── barriers as data ───────────────────────────────────────────────────
# Names + what they block. No implementation lives here: each barrier is
# enforced by its owning organ; the immune system only names them so a
# threat report can say which barrier should have held.

BARRIERS: list[dict[str, str]] = [
    {
        "id": "execbox",
        "name": "Execbox sandbox",
        "blocks": "Untrusted code execution: tool / shell / code runs outside "
        "the sandbox, or sandbox escape attempts.",
    },
    {
        "id": "capability-grants",
        "name": "Capability grants",
        "blocks": "Use of a capability without a live grant: ungranted tool "
        "calls, replayed or forged grant tokens.",
    },
    {
        "id": "layer-discipline",
        "name": "Layer discipline",
        "blocks": "Upward imports / layer violations: a lower layer reaching "
        "into a higher one, bypassing the architecture.",
    },
    {
        "id": "exif-stripping",
        "name": "EXIF stripping",
        "blocks": "Location / device metadata leaking out in shared images: "
        "EXIF, GPS tags, and other embedded metadata.",
    },
    {
        "id": "dnsleak",
        "name": "DNS-leak protection",
        "blocks": "DNS queries escaping the tunnel / proxy and exposing "
        "which hosts the system resolves.",
    },
    {
        "id": "netleak",
        "name": "Net-leak protection",
        "blocks": "Non-proxied network egress: direct connections that "
        "bypass the proxy pool and expose the real origin.",
    },
]


@dataclass
class InnateHit:
    pattern_id: str
    class_id: str
    span: tuple[int, int]
    severity: str = "medium"
    matched_text: str = ""


@lru_cache(maxsize=512)
def _compile(pattern: str) -> "re.Pattern[str]":
    return re.compile(pattern)


def _pattern_fields(pattern_obj: Any) -> tuple[str, str, str, str]:
    """Normalize a pattern given as a dict or an object with attributes.

    Returns (pattern_id, class_id, pattern, severity).
    """
    if isinstance(pattern_obj, dict):
        return (
            str(pattern_obj.get("id") or pattern_obj.get("pattern_id") or "unknown"),
            str(pattern_obj.get("class_id") or pattern_obj.get("class") or "unknown"),
            str(pattern_obj.get("pattern") or ""),
            str(pattern_obj.get("severity") or "medium"),
        )
    return (
        str(
            getattr(pattern_obj, "id", None)
            or getattr(pattern_obj, "pattern_id", None)
            or "unknown"
        ),
        str(
            getattr(pattern_obj, "class_id", None)
            or getattr(pattern_obj, "pathogen_class", None)
            or "unknown"
        ),
        str(getattr(pattern_obj, "pattern", "") or ""),
        str(getattr(pattern_obj, "severity", None) or "medium"),
    )


def scan_content(text: str, patterns: Iterable[Any]) -> list[InnateHit]:
    """Scan ``text`` against ``patterns`` with compiled regexes.

    Every pattern that matches yields one :class:`InnateHit` per
    match span. Invalid regexes are skipped (a broken pattern must not
    take down the whole scan); callers that need strictness should
    validate patterns up front. No learning happens here.
    """
    hits: list[InnateHit] = []
    haystack = text or ""
    for pattern_obj in patterns or []:
        pattern_id, class_id, pattern, severity = _pattern_fields(pattern_obj)
        if not pattern:
            continue
        try:
            compiled = _compile(pattern)
        except re.error:
            continue
        for match in compiled.finditer(haystack):
            hits.append(
                InnateHit(
                    pattern_id=pattern_id,
                    class_id=class_id,
                    span=(match.start(), match.end()),
                    severity=severity,
                    matched_text=match.group(0),
                )
            )
    return hits


def invalid_patterns(patterns: Iterable[Any]) -> list[dict[str, str]]:
    """Patterns that would be silently skipped by a scan, named.

    A broken antibody/catalog pattern is a blind spot: the scan
    stays fail-open (one bad pattern never takes down the reflex),
    but QA/doctor surfaces can now see exactly which patterns are
    dead instead of the department pretending full coverage."""
    out: list[dict[str, str]] = []
    for pattern_obj in patterns or []:
        pattern_id, class_id, pattern, _sev = _pattern_fields(pattern_obj)
        if not pattern:
            out.append({"pattern_id": pattern_id, "class_id": class_id,
                        "error": "empty pattern"})
            continue
        try:
            _compile(pattern)
        except re.error as exc:
            out.append({"pattern_id": pattern_id, "class_id": class_id,
                        "error": str(exc)})
    return out


def scan_many(texts: Iterable[str], patterns: Iterable[Any], *,
              workers: int | None = None) -> list[list[InnateHit]]:
    """Scan many texts in parallel (per-text lanes, input order).

    One huge/hostile text must not head-of-line block the reflex
    for every other chat/group. Patterns are materialised once and
    shared (compiled-regex cache is thread-safe). ``workers=0`` =
    unlimited, sized to the batch (owner override)."""
    pattern_list = list(patterns or [])
    text_list = list(texts or [])
    if len(text_list) <= 1:
        return [scan_content(t, pattern_list) for t in text_list]
    width = len(text_list) if not workers else max(1, int(workers))
    width = min(width, len(text_list))
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-immune-scan", work_kind="unknown") as pool:
        return list(pool.map(
            lambda t: scan_content(t, pattern_list), text_list))


def evaluate_live(content: str, catalog_patterns: Iterable[Any]) -> list[InnateHit]:
    """Evaluate red-team catalog patterns LIVE on inbound content.

    ``catalog_patterns`` is injected data — a list of
    ``{id, class_id, pattern, severity}`` dicts, e.g. materialized from
    ``agents/redteam_catalog.py`` by the caller. The catalog is never
    imported here, so live evaluation stays a pure function of the
    content and the patterns the caller chose to inject.
    """
    return scan_content(content, catalog_patterns)
