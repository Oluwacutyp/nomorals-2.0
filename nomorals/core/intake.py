"""Shared intake limits guard (wave 62, poison_input).

One guard for every untrusted intake shape: byte size AND nesting
depth, checked BEFORE a parser recurses over the payload.  The
depth scan is iterative and string-aware, so the guard itself
cannot be crashed by the nesting it refuses (``json.loads`` on a
100k-deep array dies with RecursionError; this scan just counts).

Limits are per-source profiles, owner-tunable at call time:
``NM_CORE_INTAKE_MAX_BYTES`` / ``NM_CORE_INTAKE_MAX_DEPTH`` override
every profile (``0`` = unlimited, the core caps convention — the
owner is never caged by a protective default).  The decoder
profile keeps bytes unlimited by default: its decompression
ceiling is the owner's own knob (core.decoder), and streamed file
analysis must not gain a fixed door; its nesting depth is bounded
like every other intake.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .limits import register_cap

__all__ = [
    "IntakeLimits", "IntakeRefused", "IntakeVerdict",
    "check_intake", "guard_intake", "measure_depth",
]

register_cap("NM_CORE_INTAKE_MAX_BYTES", 0, area="core",
             what="owner override: most bytes one untrusted intake "
                  "may carry (0 = per-source profile)")
register_cap("NM_CORE_INTAKE_MAX_DEPTH", 0, area="core",
             what="owner override: deepest nesting one untrusted "
                  "intake may carry (0 = per-source profile)")


class IntakeRefused(ValueError):
    """An intake exceeded its byte/depth limits; refused whole,
    before parsing.  Carries the verdict for honest naming."""

    def __init__(self, verdict: "IntakeVerdict") -> None:
        self.verdict = verdict
        super().__init__(verdict.reason)


@dataclass(frozen=True)
class IntakeLimits:
    max_bytes: int = 16_000_000   # 0 = unlimited
    max_depth: int = 128          # 0 = unlimited
    max_nodes: int = 0            # parsed-structure node cap, 0 = off

    @classmethod
    def for_source(cls, source: str) -> "IntakeLimits":
        profiles = {
            # Decoder: bytes governed by the owner's decompression
            # ceiling + staging reserve, never a fixed door.
            "decoder": cls(max_bytes=0, max_depth=512),
            "json": cls(max_bytes=16_000_000, max_depth=128),
            "http_json": cls(max_bytes=16_000_000, max_depth=128),
            "model_json": cls(max_bytes=4_000_000, max_depth=128),
        }
        base = profiles.get(str(source or ""), cls())
        return cls(
            max_bytes=_owner_override("NM_CORE_INTAKE_MAX_BYTES",
                                      base.max_bytes),
            max_depth=_owner_override("NM_CORE_INTAKE_MAX_DEPTH",
                                      base.max_depth),
            max_nodes=base.max_nodes)


def _owner_override(name: str, profile_value: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return profile_value
    try:
        value = int(raw)
    except ValueError:
        return profile_value
    return max(0, value)  # explicit 0 = unlimited


@dataclass(frozen=True)
class IntakeVerdict:
    ok: bool
    source: str
    size_bytes: int
    depth: int
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "source": self.source,
                "size_bytes": self.size_bytes, "depth": self.depth,
                "reason": self.reason}


def measure_depth(data: Any) -> int:
    """Nesting depth, iteratively.  Text/bytes: bracket depth
    outside strings (JSON-shaped poison).  Parsed structures:
    container depth.  Scalars: 0."""
    if isinstance(data, (str, bytes, bytearray)):
        text = data.decode("utf-8", "ignore") \
            if isinstance(data, (bytes, bytearray)) else data
        depth = peak = 0
        in_str = escape = False
        for ch in text:
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch in "[{":
                depth += 1
                peak = max(peak, depth)
            elif ch in "]}":
                depth = max(0, depth - 1)
        return peak
    if isinstance(data, (dict, list, tuple, set)):
        peak = 0
        stack: list[tuple[Any, int]] = [(data, 1)]
        seen: set[int] = set()
        while stack:
            node, d = stack.pop()
            peak = max(peak, d)
            if id(node) in seen:
                continue
            seen.add(id(node))
            children = node.values() if isinstance(node, dict) else node
            for child in children:
                if isinstance(child, (dict, list, tuple, set)):
                    stack.append((child, d + 1))
        return peak
    return 0


def _size_bytes(data: Any) -> int:
    if isinstance(data, (bytes, bytearray)):
        return len(data)
    if isinstance(data, str):
        return len(data.encode("utf-8", "ignore"))
    return 0


def check_intake(data: Any, *, source: str = "json",
                 limits: IntakeLimits | None = None) -> IntakeVerdict:
    """Verdict without raising: size first (cheap), then depth."""
    lim = limits or IntakeLimits.for_source(source)
    size = _size_bytes(data)
    if lim.max_bytes and size > lim.max_bytes:
        return IntakeVerdict(
            False, source, size, 0,
            f"intake refused ({source}): {size} bytes over "
            f"{lim.max_bytes}-byte limit")
    depth = measure_depth(data)
    if lim.max_depth and depth > lim.max_depth:
        return IntakeVerdict(
            False, source, size, depth,
            f"intake refused ({source}): nesting depth {depth} "
            f"over {lim.max_depth} limit")
    return IntakeVerdict(True, source, size, depth)


def guard_intake(data: Any, *, source: str = "json",
                 limits: IntakeLimits | None = None) -> IntakeVerdict:
    """Check and raise :class:`IntakeRefused` on refusal."""
    verdict = check_intake(data, source=source, limits=limits)
    if not verdict.ok:
        raise IntakeRefused(verdict)
    return verdict
