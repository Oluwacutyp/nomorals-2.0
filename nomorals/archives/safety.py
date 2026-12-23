"""Archives safety department: member-name gate + audit.

The traversal gate every extraction path shares: absolute paths,
drive prefixes, ``..`` escapes (backslashes treated as
separators on every host), NUL bytes and empty names are named
and refused/skipped, never followed. The audit specialist
pre-flights a whole member list — duplicates, unsafe names,
risk summary — before a byte is written.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from ..core.limits import register_cap

__all__ = [
    "_MAX_EXTRACT_BYTES", "_MAX_EXTRACT_FILES", "_MAX_LIST",
    "_MAX_NEST_DEPTH", "audit_members", "is_safe_member_name",
    "validate_archive_members", "within_root",
]

#: Most entries one ``list()`` call returns. Registered cap
#: (slice 31); 0 = list every member.
_MAX_LIST = register_cap(
    "NM_ARCHIVE_MAX_LIST", 500, area="archives",
    what="most entries one archive listing returns (0 = unlimited)")
_MAX_EXTRACT_FILES = 0  # 0 = unlimited (env NM_ARCHIVE_MAX_EXTRACT_FILES opts in)
_MAX_EXTRACT_BYTES = 0  # 0 = unlimited (env NM_ARCHIVE_MAX_EXTRACT_MB opts in)
#: how many levels of archive-inside-archive extraction opens before
#: it stops and reports the rest unopened (budgets still apply at
#: every level, cumulatively). Registered cap (slice 31); a zip-bomb
#: guard, so the default stays finite — 0 removes the depth guard
#: by owner choice.
_MAX_NEST_DEPTH = register_cap(
    "NM_ARCHIVE_MAX_NEST_DEPTH", 3, area="archives",
    what="deepest archive-in-archive nesting extraction opens (0 = unlimited)",
    protective=True)

def is_safe_member_name(name: str) -> tuple[bool, str]:
    """Validate one archive member name before extraction.

    Returns ``(True, "")`` when safe, ``(False, reason)`` when the
    member must never be written: absolute paths, drive prefixes,
    ``..`` escapes, NUL bytes, empty names, and — for the pre-flight
    check — symlink-style trickery is caught by the extractor itself;
    this gate covers the name layer.
    """
    if not name:
        return False, "empty member name"
    if "\x00" in name:
        return False, "NUL byte in member name"
    if name.startswith(("/", "\\")):
        return False, f"absolute path: {name!r}"
    if len(name) >= 2 and name[1] == ":" and name[0].isalpha():
        return False, f"drive-prefixed path: {name!r}"
    parts = name.replace("\\", "/").split("/")
    if ".." in parts:
        return False, f"path traversal: {name!r}"
    return True, ""


def validate_archive_members(names: list[str]) -> dict[str, Any]:
    """Pre-flight check for a member-name list. Returns
    ``{"safe": [...], "unsafe": [{"name", "reason"}]}`` — the caller
    refuses the whole archive when ``unsafe`` is non-empty."""
    safe: list[str] = []
    unsafe: list[dict[str, str]] = []
    for name in names:
        ok, reason = is_safe_member_name(name)
        if ok:
            safe.append(name)
        else:
            unsafe.append({"name": name, "reason": reason})
    return {"safe": safe, "unsafe": unsafe, "total": len(names)}


def within_root(root: Path, target: Path) -> bool:
    """Whether ``target`` resolves inside ``root`` (symlink-aware)."""
    resolved = (target if target.is_absolute()
                else root / target).resolve()
    try:
        resolved.relative_to(root.resolve())
        return True
    except ValueError:
        return False


def audit_members(names: Iterable[str]) -> dict[str, Any]:
    """Pre-flight audit of a member-name list.

    Reports unsafe names with reasons, duplicate names (later
    copies would overwrite earlier ones), and a risk verdict:
    ``ok`` only when every member is safe and unique.
    """
    seq = [str(n) for n in names]
    verdict = validate_archive_members(seq)
    seen: set[str] = set()
    duplicates: list[str] = []
    for name in seq:
        normalized = name.replace("\\", "/")
        if normalized in seen and name not in duplicates:
            duplicates.append(name)
        seen.add(normalized)
    return {"ok": not verdict["unsafe"] and not duplicates,
            "total": len(seq), "safe": verdict["safe"],
            "unsafe": verdict["unsafe"],
            "duplicates": duplicates,
            "risk": ("hostile" if verdict["unsafe"]
                     else "duplicate-overwrite" if duplicates
                     else "clean")}
