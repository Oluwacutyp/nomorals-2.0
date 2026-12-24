"""Input synthesis: mouse, keyboard, touch, gamepad, pen, voice —
one action vocabulary for every device, translated to whatever
the host natively speaks.

Capability invariant in the action space too: a click planned for
a laptop becomes a touch tap on a phone, a swipe becomes a drag
on a desktop, a gamepad stick becomes touch-zone pressure or
WASD. The plan never dies because the hardware differs; the
route changes. Execution passes the owner gate before every
action and re-checks the stop generation between batch actions,
so an owner stop lands *between* actions, never after a queue
drains.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from .devices import Device, DeviceKind
from .errors import ActionError
from .sovereignty import OwnerGate, Scope

__all__ = [
    "Action", "Click", "Move", "Drag", "Scroll", "TypeText",
    "KeyPress", "TouchTap", "Swipe", "Pinch", "GamepadInput",
    "Wait", "parse_chord", "smooth_path", "typing_plan",
    "swipe_points", "translate_action", "InputExecutor",
    "KEY_ALIASES",
]

KEY_ALIASES = {
    "esc": "escape", "return": "enter", "del": "delete",
    "pgup": "pageup", "pgdn": "pagedown", "cmd": "meta",
    "command": "meta", "win": "meta", "super": "meta",
    "ctl": "ctrl", "control": "ctrl", "opt": "alt",
    "spacebar": "space", " ": "space",
}
_MODIFIERS = {"ctrl", "alt", "shift", "meta"}


def parse_chord(chord: str) -> tuple[tuple[str, ...], str]:
    """``ctrl+shift+t`` → (('ctrl','shift'), 't'). Validates."""
    parts = [p.strip().lower() for p in chord.split("+") if p.strip()]
    if not parts:
        raise ActionError(f"empty chord {chord!r}")
    parts = [KEY_ALIASES.get(p, p) for p in parts]
    mods, key = parts[:-1], parts[-1]
    for m in mods:
        if m not in _MODIFIERS:
            raise ActionError(
                f"{m!r} is not a modifier in chord {chord!r}",
                remedy=f"modifiers: {sorted(_MODIFIERS)}")
    if key in _MODIFIERS:
        raise ActionError(f"chord {chord!r} has no main key")
    return (tuple(mods), key)


@dataclass
class Action:
    kind: str = "action"

    def validate(self) -> None:
        pass

    def to_dict(self) -> dict[str, Any]:
        d = {"kind": self.kind}
        for k, v in vars(self).items():
            if k != "kind":
                d[k] = v
        return d


def _check_point(x: int, y: int) -> None:
    if x < 0 or y < 0:
        raise ActionError(f"negative point ({x},{y})")


@dataclass
class Click(Action):
    x: int = 0
    y: int = 0
    button: str = "left"
    clicks: int = 1
    kind: str = field(default="click", init=False)

    def validate(self) -> None:
        _check_point(self.x, self.y)
        if self.button not in ("left", "right", "middle"):
            raise ActionError(f"bad button {self.button!r}")
        if not 1 <= self.clicks <= 3:
            raise ActionError("clicks must be 1..3")


@dataclass
class Move(Action):
    x: int = 0
    y: int = 0
    kind: str = field(default="move", init=False)

    def validate(self) -> None:
        _check_point(self.x, self.y)


@dataclass
class Drag(Action):
    x1: int = 0
    y1: int = 0
    x2: int = 0
    y2: int = 0
    duration_ms: int = 300
    kind: str = field(default="drag", init=False)

    def validate(self) -> None:
        _check_point(self.x1, self.y1)
        _check_point(self.x2, self.y2)


@dataclass
class Scroll(Action):
    x: int = 0
    y: int = 0
    dx: int = 0
    dy: int = 0
    kind: str = field(default="scroll", init=False)

    def validate(self) -> None:
        _check_point(self.x, self.y)
        if self.dx == 0 and self.dy == 0:
            raise ActionError("scroll needs a delta")


@dataclass
class TypeText(Action):
    text: str = ""
    kind: str = field(default="type", init=False)

    def validate(self) -> None:
        if not self.text:
            raise ActionError("type needs text")


@dataclass
class KeyPress(Action):
    chord: str = ""
    kind: str = field(default="key", init=False)

    def validate(self) -> None:
        parse_chord(self.chord)


@dataclass
class TouchTap(Action):
    x: int = 0
    y: int = 0
    fingers: int = 1
    long_press_ms: int = 0
    kind: str = field(default="touch_tap", init=False)

    def validate(self) -> None:
        _check_point(self.x, self.y)
        if not 1 <= self.fingers <= 5:
            raise ActionError("fingers must be 1..5")


@dataclass
class Swipe(Action):
    x1: int = 0
    y1: int = 0
    x2: int = 0
    y2: int = 0
    duration_ms: int = 250
    kind: str = field(default="swipe", init=False)

    def validate(self) -> None:
        _check_point(self.x1, self.y1)
        _check_point(self.x2, self.y2)


@dataclass
class Pinch(Action):
    x: int = 0
    y: int = 0
    scale: float = 1.0       # >1 zoom in, <1 zoom out
    kind: str = field(default="pinch", init=False)

    def validate(self) -> None:
        _check_point(self.x, self.y)
        if not 0.1 <= self.scale <= 10:
            raise ActionError("pinch scale out of range")


@dataclass
class GamepadInput(Action):
    button: str = ""                  # a/b/x/y/lb/rb/start/select/…
    stick: str = ""                   # left/right
    stick_x: float = 0.0              # -1..1
    stick_y: float = 0.0
    trigger: str = ""                 # lt/rt
    trigger_value: float = 0.0        # 0..1
    hold_ms: int = 80
    kind: str = field(default="gamepad", init=False)

    def validate(self) -> None:
        if not (self.button or self.stick or self.trigger):
            raise ActionError("gamepad input needs button/stick/trigger")
        for v in (self.stick_x, self.stick_y):
            if not -1 <= v <= 1:
                raise ActionError("stick axes must be -1..1")
        if not 0 <= self.trigger_value <= 1:
            raise ActionError("trigger value must be 0..1")


@dataclass
class Wait(Action):
    ms: int = 100
    kind: str = field(default="wait", init=False)

    def validate(self) -> None:
        if not 0 <= self.ms <= 60000:
            raise ActionError("wait out of range")


_TOUCH_KINDS = {DeviceKind.PHONE, DeviceKind.TABLET, DeviceKind.WATCH}
_POINTER_KINDS = {DeviceKind.LAPTOP, DeviceKind.WORKSTATION,
                  DeviceKind.DESKTOP, DeviceKind.VM, DeviceKind.SERVER,
                  DeviceKind.EMBEDDED}


def translate_action(action: Action, device: Device) -> Action:
    """Same intent, host-native route. Never refuses for hardware."""
    k = device.kind
    if isinstance(action, Click) and k in _TOUCH_KINDS:
        return TouchTap(action.x, action.y,
                        long_press_ms=500 if action.button == "right"
                        else 0)
    if isinstance(action, TouchTap) and k in _POINTER_KINDS:
        return Click(action.x, action.y,
                     button="right" if action.long_press_ms >= 400
                     else "left")
    if isinstance(action, Swipe) and k in _POINTER_KINDS:
        return Drag(action.x1, action.y1, action.x2, action.y2,
                    action.duration_ms)
    if isinstance(action, Drag) and k in _TOUCH_KINDS:
        return Swipe(action.x1, action.y1, action.x2, action.y2,
                     action.duration_ms)
    if isinstance(action, Pinch) and k in _POINTER_KINDS:
        # ctrl+scroll is the desktop zoom idiom
        return Scroll(action.x, action.y, 0,
                      -5 if action.scale > 1 else 5)
    if isinstance(action, GamepadInput) and k in _TOUCH_KINDS:
        w = device.primary_display.width
        h = device.primary_display.height
        if action.stick:
            # virtual stick zone, lower-left quadrant
            return TouchTap(int(w * (0.2 + 0.1 * action.stick_x)),
                            int(h * (0.8 + 0.05 * action.stick_y)))
        return TouchTap(int(w * 0.85), int(h * 0.75))  # button zone
    if isinstance(action, GamepadInput) and k in _POINTER_KINDS:
        key = {"a": "space", "b": "escape", "x": "e", "y": "r",
               "start": "enter", "select": "tab"}.get(action.button)
        if action.stick:
            if abs(action.stick_x) > abs(action.stick_y):
                key = "d" if action.stick_x > 0 else "a"
            else:
                key = "s" if action.stick_y > 0 else "w"
        return KeyPress(key or "space")
    return action


def smooth_path(x1: int, y1: int, x2: int, y2: int, *,
                steps: int = 12, seed: int = 0) -> list[tuple[int, int]]:
    """Eased pointer path (apps/games that read velocity see a
    plausible hand, not a teleport). Deterministic per seed."""
    rng = random.Random(seed)
    dist = math.hypot(x2 - x1, y2 - y1)
    steps = max(2, min(steps, int(dist // 8) + 2))
    # slight perpendicular bow, like a real hand arc
    bow = min(24.0, dist * 0.06) * rng.choice([-1, 1])
    nx, ny = (-(y2 - y1) / dist, (x2 - x1) / dist) if dist else (0, 0)
    pts = []
    for i in range(steps + 1):
        t = i / steps
        ease = t * t * (3 - 2 * t)          # smoothstep
        arc = math.sin(t * math.pi) * bow
        pts.append((round(x1 + (x2 - x1) * ease + nx * arc),
                    round(y1 + (y2 - y1) * ease + ny * arc)))
    pts[-1] = (x2, y2)
    return pts


def typing_plan(text: str, *, wpm: int = 90,
                seed: int = 0) -> list[dict[str, Any]]:
    """Per-character timing plan; paste-route for long text."""
    if len(text) > 400:
        return [{"route": "paste", "text": text, "delay_ms": 0}]
    rng = random.Random(seed)
    base = 60000 / max(10, wpm * 5)
    return [{"route": "key", "char": ch,
             "delay_ms": round(base * rng.uniform(0.55, 1.6))}
            for ch in text]


def swipe_points(x1: int, y1: int, x2: int, y2: int, *,
                 steps: int = 10) -> list[tuple[int, int]]:
    return [(round(x1 + (x2 - x1) * i / steps),
             round(y1 + (y2 - y1) * i / steps))
            for i in range(steps + 1)]


class InputExecutor:
    """Gate-checked action execution over a bound driver."""

    def __init__(self, gate: OwnerGate) -> None:
        self.gate = gate
        self.receipts: list[dict[str, Any]] = []

    def execute(self, device: Device, driver: Any, action: Action, *,
                scope: Scope = Scope.CONTROL) -> dict[str, Any]:
        self.gate.check(device.id, scope)
        action.validate()
        native = translate_action(action, device)
        t0 = time.perf_counter()
        result = driver.perform(native)
        receipt = {
            "device_id": device.id, "action": action.to_dict(),
            "native_action": native.to_dict(),
            "translated": native.kind != action.kind,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
            "result": result if isinstance(result, dict) else
            {"ok": bool(result)},
            "generation": self.gate.generation,
        }
        self.receipts.append(receipt)
        return receipt

    def execute_batch(self, device: Device, driver: Any,
                      actions: Sequence[Action], *,
                      scope: Scope = Scope.CONTROL) -> list[dict]:
        """Batch with the stop generation re-checked between every
        action — owner stop aborts the remainder, receipts show
        exactly how far it got."""
        generation = self.gate.generation
        out = []
        for action in actions:
            self.gate.assert_live(generation)
            out.append(self.execute(device, driver, action,
                                    scope=scope))
        return out
