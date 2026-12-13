"""Humanized input for Devon's browser (P5).

The highest-leverage mined pattern, and pure Python/CDP — no
engine work. Cubic-Bezier mouse trajectories with overshoot,
Gaussian hitbox jitter, digraph-timing keystrokes, inertial
wheel scrolling — dispatched through CDP's ``Input`` domain,
so every event the page sees is ``isTrusted: true`` (pattern
test T2: 22 mouse events, 11 key events, click — all trusted,
text typed correctly).

Modes (Moltskin's auto dual-mode, per-profile overridable):
``fast`` — direct CDP events, no pacing — on normal pages;
``human`` — full Bezier/digraph pacing — on social, payment,
and login pages, where bot-shaped input is what gets flagged;
``auto`` (default) picks by URL. The profile stores the
override (``auto|fast|human``); ``resolve_input_mode`` is the
pure decision, unit-tested without a browser.

Everything here is timing and geometry — no sleeps are hidden
from the caller: the paced methods sleep between CDP events,
so run them on the tab's owner thread (as ``SharedTab.call``
does), never on a chat thread.
"""

from __future__ import annotations

import math
import random
import time
from typing import Any

__all__ = [
    "HUMAN_URL_HINTS",
    "Humanizer",
    "bezier_path",
    "digraph_delay",
    "fitts_duration",
    "resolve_input_mode",
]

#: URL substrings where ``auto`` mode goes human (social,
#: payment, login). Substring match on the lowercased URL —
#: cheap, honest, overridable per profile.
HUMAN_URL_HINTS = (
    "login",
    "signin",
    "sign-in",
    "signup",
    "sign-up",
    "auth",
    "checkout",
    "payment",
    "pay.",
    "billing",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "linkedin.com",
    "reddit.com",
    "whatsapp",
    "telegram",
    "discord.com",
)

#: Common English digraphs typed faster than average (seconds
#: are drawn per pair at call time; these are the fast set).
_FAST_DIGRAPHS = frozenset(
    {
        "th",
        "he",
        "in",
        "er",
        "an",
        "re",
        "on",
        "at",
        "en",
        "nd",
        "ti",
        "es",
        "or",
        "te",
        "of",
        "ed",
        "is",
        "it",
        "al",
        "ar",
        "st",
        "to",
        "nt",
        "ng",
        "se",
        "ha",
        "as",
        "ou",
        "io",
        "le",
        "ve",
        "co",
        "me",
        "de",
        "hi",
        "ri",
        "ro",
        "ic",
        "ne",
        "ea",
        "ce",
        "li",
        "ll",
        "oo",
    }
)


def bezier_path(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    n: int = 24,
) -> list[tuple[float, float]]:
    """Cubic-Bezier points from ``p0`` to ``p3`` (``n`` steps).

    Pure geometry — the mouse path, before any timing. Control
    points ``p1``/``p2`` bend the path off the straight line;
    callers add overshoot by aiming past the target and
    settling back (see :meth:`Humanizer.move_to`).
    """
    pts: list[tuple[float, float]] = []
    for i in range(max(1, n) + 1):
        t = i / max(1, n)
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def fitts_duration(
    distance: float, target_width: float, *, base_ms: float = 120.0, slope_ms: float = 90.0
) -> float:
    """Fitts's-law movement time in seconds for a mouse move.

    ``MT = base + slope * log2(distance / width + 1)`` — a far
    target takes longer than a near one, and a small target
    takes longer than a big one. A bot moves at a constant
    speed whatever the distance; a human does not.
    """
    width = max(1.0, float(target_width))
    dist = max(0.0, float(distance))
    return (base_ms + slope_ms * math.log2(dist / width + 1.0)) / 1000.0


def digraph_delay(prev: str | None, ch: str, rng: random.Random) -> float:
    """Inter-key delay in seconds for one keystroke.

    Common digraphs are fast (30–70 ms), rare pairs slower
    (70–160 ms) — the shape of real typing, not a metronome.
    Space after a word is a thinking pause, not a keystroke.
    """
    pair = ((prev or "") + ch).lower()
    if ch == " ":
        return rng.uniform(0.12, 0.28)
    if pair in _FAST_DIGRAPHS:
        return rng.uniform(0.03, 0.07)
    return rng.uniform(0.07, 0.16)


def resolve_input_mode(profile_mode: str, url: str) -> str:
    """``fast`` or ``human`` for this page.

    ``profile_mode`` is the profile's override (``auto|fast|
    human``, default ``auto``); ``fast``/``human`` win
    outright, ``auto`` goes human on social/payment/login
    URLs and fast everywhere else. Unknown values fall back
    to ``auto`` — a typo in a profile never silently pins a
    mode.
    """
    mode = (profile_mode or "auto").strip().lower()
    if mode in ("fast", "human"):
        return mode
    haystack = (url or "").lower()
    return "human" if any(h in haystack for h in HUMAN_URL_HINTS) else "fast"


class Humanizer:
    """Humanized input over one page's CDP session.

    ``page`` is duck-typed: a Playwright page (``context.
    new_cdp_session(page)`` is used) or a test double with a
    ``cdp_send(method, params)`` hook. ``rng`` is injectable
    for deterministic tests. All dispatched events are
    ``isTrusted`` because they travel through CDP's ``Input``
    domain, not through synthetic JS events.
    """

    def __init__(self, page: Any, *, rng: random.Random | None = None) -> None:
        self._page = page
        self._rng = rng or random.Random()
        self._cdp: Any = None
        self._pos: tuple[float, float] = (0.0, 0.0)

    # -- transport ------------------------------------------------------
    def _session(self) -> Any:
        if self._cdp is None:
            context = getattr(self._page, "context", None)
            maker = getattr(context, "new_cdp_session", None)
            if callable(maker):
                self._cdp = maker(self._page)
            else:  # test double / pre-opened session
                self._cdp = getattr(self._page, "cdp_session", None)
        return self._cdp

    def _send(self, method: str, params: dict[str, Any]) -> None:
        session = self._session()
        send = getattr(session, "send", None)
        if callable(send):
            send(method, params)
            return
        alt = getattr(self._page, "cdp_send", None)
        if callable(alt):
            alt(method, params)
            return
        raise RuntimeError(f"humanizer: no CDP transport for {method}")

    # -- mouse ------------------------------------------------------------
    def move_to(
        self, x: float, y: float, *, target_width: float = 40.0, human: bool = True
    ) -> list[tuple[float, float]]:
        """Move the mouse to ``(x, y)``; returns the path taken.

        Human mode: a Bezier path with control points jittered
        off the straight line, an overshoot past the target
        (2–6 px) that settles back, Fitts-timed steps of 8–22
        ms, and Gaussian hitbox jitter on the landing point.
        Fast mode: a short straight path, no pacing.
        """
        tx = x + (self._rng.gauss(0, 1.5) if human else 0.0)
        ty = y + (self._rng.gauss(0, 1.5) if human else 0.0)
        start = self._pos
        dist = math.hypot(tx - start[0], ty - start[1])
        if not human or dist < 2:
            path = [(tx, ty)]
            self._send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": tx, "y": ty})
            self._pos = (tx, ty)
            return path
        # Control points: bend off the line, then overshoot.
        mx, my = (start[0] + tx) / 2, (start[1] + ty) / 2
        jx, jy = self._rng.uniform(-40, 40), self._rng.uniform(-30, 30)
        over = self._rng.uniform(2, 6)
        angle = math.atan2(ty - start[1], tx - start[0])
        ox, oy = (tx + math.cos(angle) * over, ty + math.sin(angle) * over)
        total = fitts_duration(dist, target_width)
        steps = max(8, min(40, int(total / 0.016)))
        path = bezier_path(start, (mx + jx, my + jy), (mx - jx, my - jy), (ox, oy), n=steps)
        path.append((tx, ty))  # settle back from the overshoot
        step_s = total / max(1, len(path))
        for px, py in path:
            self._send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": px, "y": py})
            time.sleep(max(0.008, min(0.022, step_s * self._rng.uniform(0.7, 1.3))))
        self._pos = (tx, ty)
        return path

    def click(self, x: float, y: float, *, human: bool = True) -> None:
        """Move to ``(x, y)`` and click (press + release)."""
        self.move_to(x, y, human=human)
        self._send(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
        if human:
            time.sleep(self._rng.uniform(0.04, 0.12))
        self._send(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        )

    # -- keyboard ---------------------------------------------------------
    def type_text(self, text: str, *, human: bool = True) -> list[float]:
        """Type ``text`` into the focused element (CDP key
        events); returns the per-key delays used.

        Human mode paces by digraph; fast mode sends keys back
        to back. The caller focuses the field first (click it,
        or the page already has focus).
        """
        delays: list[float] = []
        prev: str | None = None
        key_press = getattr(self._page, "keyboard", None)
        for ch in text or "":
            delay = digraph_delay(prev, ch, self._rng) if human else 0.0
            delays.append(round(delay, 3))
            if delay:
                time.sleep(delay)
            if key_press is not None and hasattr(key_press, "press"):
                key_press.press(ch)
            else:
                self._send("Input.dispatchKeyEvent", {"type": "keyDown", "key": ch, "text": ch})
                self._send("Input.dispatchKeyEvent", {"type": "keyUp", "key": ch})
            prev = ch
        return delays

    # -- wheel ------------------------------------------------------------
    def scroll(self, delta_y: float, *, human: bool = True) -> list[float]:
        """Scroll by ``delta_y`` px with inertial decay.

        Human mode: the wheel coasts — big steps first, then
        smaller ones, the way a flicked wheel decays — instead
        of one uniform jump. Fast mode: a single event.
        """
        if not human:
            self._send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseWheel",
                    "x": self._pos[0],
                    "y": self._pos[1],
                    "deltaX": 0,
                    "deltaY": delta_y,
                },
            )
            return [delta_y]
        remaining = float(delta_y)
        steps: list[float] = []
        while abs(remaining) > 1:
            step = remaining * self._rng.uniform(0.35, 0.55)
            steps.append(round(step, 1))
            self._send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseWheel",
                    "x": self._pos[0],
                    "y": self._pos[1],
                    "deltaX": 0,
                    "deltaY": step,
                },
            )
            remaining -= step
            time.sleep(self._rng.uniform(0.016, 0.05))
        return steps
