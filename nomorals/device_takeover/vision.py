"""Screen vision abstraction: how Devon sees any device.

Three perception routes, fused — never one fragile route:

1. **Semantic tree** (UIA / AX / AT-SPI / UIAutomator): exact
   elements, roles, values, actions. Preferred wherever it exists.
2. **Pixels + OCR + detector** (injected legs): screenshot frames
   grounded by a vision model / OCR when no tree exists (games,
   canvas apps, remote frames).
3. **Stream diffing**: frame-to-frame change detection so Devon
   waits for stability, notices dialogs, and verifies actions by
   what actually changed — not by hoping.

Coordinates are normalised 0–1000 for the brain and mapped to
device pixels through display offset, DPI scale and rotation, so
the same plan works on a 4K workstation, a rotated phone and a
virtual server display. Secure elements (password fields) are
redacted in every description that leaves this module.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from .devices import Device, Display, Sizing
from .errors import AmbiguousGroundingError, GroundingError

__all__ = [
    "Rect", "Element", "TextBlock", "Frame", "CoordinateMapper",
    "find_elements", "ground", "describe_frame", "FrameDiff",
    "diff_frames", "wait_for_stable", "VisionPipeline",
    "frame_plan", "redact_element",
]


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.width // 2, self.y + self.height // 2)

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)

    def contains(self, px: int, py: int) -> bool:
        return (self.x <= px < self.x + self.width
                and self.y <= py < self.y + self.height)

    def iou(self, other: "Rect") -> float:
        x0, y0 = max(self.x, other.x), max(self.y, other.y)
        x1 = min(self.x + self.width, other.x + other.width)
        y1 = min(self.y + self.height, other.y + other.height)
        inter = max(0, x1 - x0) * max(0, y1 - y0)
        union = self.area + other.area - inter
        return inter / union if union else 0.0

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "width": self.width,
                "height": self.height}


@dataclass
class Element:
    """One perceivable UI element, from any route."""

    id: str
    role: str                    # button/textfield/link/listitem/…
    name: str = ""
    bounds: Rect = field(default_factory=lambda: Rect(0, 0, 0, 0))
    value: str = ""
    app: str = ""
    enabled: bool = True
    focused: bool = False
    secure: bool = False         # password / secret field
    actions: tuple[str, ...] = ()   # invoke/set_value/toggle/…
    source: str = "semantic"     # semantic|ocr|detector|game

    def to_dict(self, *, redact: bool = True) -> dict[str, Any]:
        return {"id": self.id, "role": self.role, "name": self.name,
                "bounds": self.bounds.to_dict(),
                "value": "•••" if (redact and self.secure) else self.value,
                "app": self.app, "enabled": self.enabled,
                "focused": self.focused, "secure": self.secure,
                "actions": list(self.actions), "source": self.source}


def redact_element(el: Element) -> Element:
    if not el.secure:
        return el
    return Element(id=el.id, role=el.role, name=el.name,
                   bounds=el.bounds, value="•••", app=el.app,
                   enabled=el.enabled, focused=el.focused, secure=True,
                   actions=el.actions, source=el.source)


@dataclass(frozen=True)
class TextBlock:
    text: str
    bounds: Rect
    confidence: float = 1.0


@dataclass
class Frame:
    device_id: str
    width: int
    height: int
    elements: tuple[Element, ...] = ()
    text_blocks: tuple[TextBlock, ...] = ()
    display_id: str = "main"
    source: str = "semantic"     # semantic|screenshot|stream|game
    sequence: int = 0
    ts: float = field(default_factory=time.time)
    image_ref: str = ""          # opaque handle, never raw bytes here
    foreground_app: str = ""

    @property
    def fingerprint(self) -> str:
        """Stable hash of perceivable state (secure values excluded)."""
        parts = [self.foreground_app]
        for el in self.elements:
            parts.append(f"{el.id}|{el.role}|{el.name}|"
                         f"{'' if el.secure else el.value}|"
                         f"{el.bounds.x},{el.bounds.y},"
                         f"{el.bounds.width}x{el.bounds.height}|"
                         f"{el.enabled}|{el.focused}")
        for tb in self.text_blocks:
            parts.append(f"text:{tb.text}")
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]

    def element(self, element_id: str) -> Optional[Element]:
        for el in self.elements:
            if el.id == element_id:
                return el
        return None

    def to_dict(self) -> dict[str, Any]:
        return {"device_id": self.device_id, "width": self.width,
                "height": self.height, "display_id": self.display_id,
                "source": self.source, "sequence": self.sequence,
                "foreground_app": self.foreground_app,
                "fingerprint": self.fingerprint,
                "elements": [el.to_dict() for el in self.elements],
                "text": [tb.text for tb in self.text_blocks]}


class CoordinateMapper:
    """Normalised 0–1000 brain coordinates ⇄ device pixels,
    through multi-monitor offset, DPI scale and rotation."""

    def __init__(self, display: Display) -> None:
        self.display = display

    def to_device(self, nx: float, ny: float) -> tuple[int, int]:
        """Normalised (0–1000) point on the display → device px."""
        if not (0 <= nx <= 1000 and 0 <= ny <= 1000):
            raise ValueError(f"normalised point out of range: {nx},{ny}")
        d = self.display
        w, h = d.effective_size
        px, py = nx / 1000.0 * w, ny / 1000.0 * h
        # undo rotation into the panel's native orientation
        if d.rotation == 90:
            px, py = py, d.height - px
        elif d.rotation == 180:
            px, py = d.width - px, d.height - py
        elif d.rotation == 270:
            px, py = d.width - py, px
        return (round(px * d.scale) + d.offset_x,
                round(py * d.scale) + d.offset_y)

    def to_normalised(self, px: int, py: int) -> tuple[float, float]:
        d = self.display
        x = (px - d.offset_x) / d.scale
        y = (py - d.offset_y) / d.scale
        if d.rotation == 90:
            x, y = d.height - y, x
        elif d.rotation == 180:
            x, y = d.width - x, d.height - y
        elif d.rotation == 270:
            x, y = y, d.width - x
        w, h = d.effective_size
        return (x / w * 1000.0, y / h * 1000.0)

    def element_center_normalised(self, el: Element
                                  ) -> tuple[float, float]:
        cx, cy = el.bounds.center
        return self.to_normalised(cx, cy)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def find_elements(frame: Frame, *, role: str = "", name: str = "",
                  text: str = "", app: str = "",
                  enabled_only: bool = False) -> list[Element]:
    """Semantic query over a frame. Name/text match is
    case-insensitive substring; exact matches sort first."""
    out: list[Element] = []
    for el in frame.elements:
        if role and el.role.lower() != role.lower():
            continue
        if app and _norm(el.app) != _norm(app):
            continue
        if enabled_only and not el.enabled:
            continue
        if name and _norm(name) not in _norm(el.name):
            continue
        if text and _norm(text) not in _norm(el.name) \
                and _norm(text) not in _norm(el.value):
            continue
        out.append(el)
    if name:
        out.sort(key=lambda e: (_norm(e.name) != _norm(name),
                                len(e.name)))
    return out


def ground(frame: Frame, description: str, *,
           detector: Optional[Callable[[Frame, str],
                                       Optional[tuple[int, int]]]] = None,
           ) -> dict[str, Any]:
    """Ground a human description ("the Save button") to a target.

    Ladder: exact semantic name → substring semantic → OCR text →
    injected vision detector. Ambiguity is named with candidates,
    never silently guessed; absence is a typed failure.
    """
    desc = _norm(description)
    # strip leading articles / trailing role words for matching
    core = re.sub(r"^(the|a|an)\s+", "", desc)
    core = re.sub(r"\s+(button|field|link|icon|menu|tab|box)$", "", core)
    exact = [e for e in frame.elements if _norm(e.name) == core]
    if len(exact) == 1:
        el = exact[0]
        return {"kind": "element", "element": el,
                "point": el.bounds.center, "route": "semantic_exact"}
    if len(exact) > 1:
        raise AmbiguousGroundingError(
            f"{description!r} matches {len(exact)} elements",
            candidates=[e.id for e in exact],
            remedy="qualify by app/role or pick a candidate id")
    partial = [e for e in frame.elements
               if core and core in _norm(e.name) and e.enabled]
    if len(partial) == 1:
        el = partial[0]
        return {"kind": "element", "element": el,
                "point": el.bounds.center, "route": "semantic_partial"}
    if len(partial) > 1:
        # prefer actionable roles; still ambiguous if tied
        actionable = [e for e in partial if e.actions]
        if len(actionable) == 1:
            el = actionable[0]
            return {"kind": "element", "element": el,
                    "point": el.bounds.center,
                    "route": "semantic_actionable"}
        raise AmbiguousGroundingError(
            f"{description!r} matches {len(partial)} elements",
            candidates=[e.id for e in partial],
            remedy="qualify by app/role or pick a candidate id")
    for tb in frame.text_blocks:
        if core and core in _norm(tb.text):
            return {"kind": "text", "element": None,
                    "point": tb.bounds.center, "route": "ocr"}
    if detector is not None:
        point = detector(frame, description)
        if point is not None:
            return {"kind": "point", "element": None,
                    "point": tuple(point), "route": "detector"}
    raise GroundingError(
        f"could not ground {description!r} on {frame.device_id!r} "
        f"({len(frame.elements)} elements perceived)",
        remedy="re-capture, scroll, or bind a vision detector leg")


def describe_frame(frame: Frame, *, max_elements: int = 120) -> str:
    """Compact, redacted screen description for the brain."""
    lines = [f"[{frame.device_id}] app={frame.foreground_app or '?'} "
             f"{frame.width}x{frame.height} src={frame.source} "
             f"seq={frame.sequence} fp={frame.fingerprint}"]
    for el in frame.elements[:max_elements]:
        val = "•••" if el.secure else el.value
        bits = [el.role, repr(el.name)]
        if val:
            bits.append(f"value={val!r}")
        if el.focused:
            bits.append("focused")
        if not el.enabled:
            bits.append("disabled")
        if el.actions:
            bits.append("actions=" + ",".join(el.actions))
        cx, cy = el.bounds.center
        bits.append(f"@({cx},{cy})")
        lines.append("  " + " ".join(bits))
    if len(frame.elements) > max_elements:
        lines.append(f"  … {len(frame.elements) - max_elements} more")
    for tb in frame.text_blocks[:40]:
        lines.append(f"  text {tb.text!r}")
    return "\n".join(lines)


@dataclass
class FrameDiff:
    appeared: list[str]
    disappeared: list[str]
    changed: list[str]
    text_changed: bool
    app_changed: bool

    @property
    def stable(self) -> bool:
        return not (self.appeared or self.disappeared or self.changed
                    or self.text_changed or self.app_changed)

    def to_dict(self) -> dict[str, Any]:
        return {"appeared": self.appeared,
                "disappeared": self.disappeared,
                "changed": self.changed,
                "text_changed": self.text_changed,
                "app_changed": self.app_changed, "stable": self.stable}


def diff_frames(before: Frame, after: Frame) -> FrameDiff:
    b = {e.id: e for e in before.elements}
    a = {e.id: e for e in after.elements}
    changed = []
    for eid in sorted(set(b) & set(a)):
        x, y = b[eid], a[eid]
        if (x.name, x.value, x.bounds, x.enabled, x.focused) != \
                (y.name, y.value, y.bounds, y.enabled, y.focused):
            changed.append(eid)
    return FrameDiff(
        appeared=sorted(set(a) - set(b)),
        disappeared=sorted(set(b) - set(a)),
        changed=changed,
        text_changed=[t.text for t in before.text_blocks]
        != [t.text for t in after.text_blocks],
        app_changed=before.foreground_app != after.foreground_app)


def wait_for_stable(capture: Callable[[], Frame], *,
                    max_frames: int = 20,
                    sleep: Callable[[float], None] = lambda s: None,
                    interval_s: float = 0.05) -> dict[str, Any]:
    """Capture until two consecutive frames agree (UI settled) or
    the frame budget runs out — reported honestly either way."""
    prev = capture()
    for i in range(1, max_frames + 1):
        sleep(interval_s)
        cur = capture()
        diff = diff_frames(prev, cur)
        if diff.stable:
            return {"stable": True, "frames": i + 1, "frame": cur,
                    "diff": diff.to_dict()}
        prev = cur
    return {"stable": False, "frames": max_frames + 1, "frame": prev,
            "diff": diff_frames(prev, prev).to_dict()}


def frame_plan(device: Device, sizing: Sizing) -> dict[str, Any]:
    """How frames are sized/streamed for this device+profile.
    Width/fps adapt; perceivability never drops."""
    d = device.primary_display
    w, h = d.effective_size
    scale = min(1.0, sizing.frame_max_width / max(1, w))
    return {"device_id": device.id, "native": [w, h],
            "brain_width": round(w * scale),
            "brain_height": round(h * scale),
            "fps": sizing.frame_fps,
            "budget_ms": sizing.perception_budget_ms,
            "virtual_display": d.virtual}


class VisionPipeline:
    """Capture → enrich (OCR/detector legs) → redact → describe.

    Legs are injected callables; unbound legs are simply absent
    routes, and grounding falls to the routes that exist.
    """

    def __init__(self, *, ocr: Optional[Callable[[Frame],
                                                  Sequence[TextBlock]]] = None,
                 detector: Optional[Callable] = None) -> None:
        self.ocr = ocr
        self.detector = detector
        self._sequence = 0

    def enrich(self, frame: Frame) -> Frame:
        self._sequence += 1
        frame.sequence = self._sequence
        if self.ocr is not None and not frame.text_blocks:
            frame.text_blocks = tuple(self.ocr(frame))
        import copy as _copy
        frame.elements = tuple(redact_element(_copy.deepcopy(e))
                               for e in frame.elements)
        return frame

    def ground(self, frame: Frame, description: str) -> dict[str, Any]:
        return ground(frame, description, detector=self.detector)
