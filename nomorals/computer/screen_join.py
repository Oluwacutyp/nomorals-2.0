"""The Clicky screen-driving join: screenshot → overlay → [POINT] →
gated click.

This is the glue the join doc (``docs/CLICKY_SCREEN_JOIN.md``)
specified and nothing else built: it translates a board annotation
(normalized 0..1, on a named screen) into a ``computer act click``
at frame pixels, behind the computer organ's existing gates — and
verifies the click against a fresh perception afterwards. A click
with no verification is a fire-and-forget the organ does not offer.

The three steps:

1. :func:`screenshot_to_overlay` — ``perceive()``'s frame becomes an
   overlay spec: the screenshot as the overlay's ``background``
   (the PNG rung composites over it), the window titles/geometry
   pre-placed as ``[RECT]`` annotations, the pointer as a cursor.
2. Overlay → ``[POINT]`` — no new code: Devon answers with
   ``[POINT]`` tags (``scene_interact`` ``tag`` parses them onto the
   board) or the brain composes one from the window geometry it
   already has.
3. :func:`click_point` — the deliberate actuation verb. Normalized
   coordinates × frame size, the screen number from the tag mapped
   to the session's display; a click outside the frame bounds
   refuses, it never clamps silently. Gates, all inherited from the
   computer organ: the owner takeover / sticky stop, the degraded
   brain (observe-only), and the profile with no desktop facility —
   each refuses in words and nothing moves. App launch for the loop
   goes through the installed-apps surface
   (:func:`open_app`: discover → launch → perceive), never a raw
   ``computer act launch`` with a guessed binary.

Every click is journaled with the machine summary
(:func:`nomorals.core.profile_visible.profile_visible_line`), the
display, the session, the target coordinates, the label, and what
verification showed — so a click can be traced to the box it
happened on.

Explicitly not here: element detection / OCR / accessibility trees
(a separate build), "Hey Clicky" as a wake word (it never existed),
and DOM/browser navigation (a separate round owns it).
"""

from __future__ import annotations

import time
from typing import Any

from . import loop as _loop
from .sessions import GateRefused, SessionError

__all__ = [
    "click_point",
    "drive_click",
    "open_app",
    "screenshot_to_overlay",
]

#: The screen a session drives: one display per session, and the
#: tag vocabulary's screen 1 is that display. Any other screen
#: number refuses in words — there is no second display to map it to.
SESSION_SCREEN = 1


# ------------------------------------------------------------------ helpers

def _machine_line() -> str:
    try:
        from ..core.profile_visible import profile_visible_line

        return str(profile_visible_line())
    except Exception:  # noqa: BLE001 — the audit names the box best-effort
        return ""


def _refuse(service: Any, session_id: str, error: str,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "refused": True,
                           "error": error, "verified": False,
                           "verification": "refused before any click"}
    if extra:
        out.update(extra)
    try:
        manager = getattr(service, "manager", None)
        if manager is not None:
            manager.journal("screen_click_refused",
                            str(session_id or ""), error=error)
    except Exception:  # noqa: BLE001 — the refusal is the answer
        pass
    return out


def _expectation(expect: Any, px: int, py: int) -> list[Any]:
    """The verification checks for a click, as expectation objects.

    ``expect`` is None/``""``/``"pixels"`` (the default: the pointer
    is at the target AND the screen visibly changed), ``"pointer"``
    (the pointer alone), ``"window:<substr>"`` (a window matching
    the substring exists afterwards), ``"title:<title>"`` (a window
    with exactly that title exists), or an expectation object with
    ``describe``/``check`` of its own.
    """
    if expect is None or expect == "" or expect == "pixels":
        return [_loop.PointerAt(px, py), _loop.PixelsChanged()]
    if isinstance(expect, str):
        if expect == "pointer":
            return [_loop.PointerAt(px, py)]
        if expect.startswith("window:"):
            return [_loop.PointerAt(px, py),
                    _loop.WindowPresent(expect[len("window:"):])]
        if expect.startswith("title:"):
            return [_loop.PointerAt(px, py),
                    _loop.TitleIs(expect[len("title:"):])]
        raise ValueError(
            "screen join click expect must be 'pixels', 'pointer', "
            f"'window:<substr>' or 'title:<title>', got {expect!r}")
    if hasattr(expect, "describe") and hasattr(expect, "check"):
        return [_loop.PointerAt(px, py), expect]
    raise ValueError(
        "screen join click expect must be a string or an expectation "
        f"object, got {type(expect).__name__}")


def _check_all(checks: list[Any], before: Any,
               after: Any) -> tuple[bool, str]:
    """Every check against before/after; the joined verdict + detail."""
    details: list[str] = []
    all_ok = True
    for check in checks:
        ok, detail = check.check(before, after)
        details.append(f"{check.describe()}: {detail}")
        all_ok = all_ok and bool(ok)
    return all_ok, "; ".join(details)


def _perception_of(seen: dict[str, Any], session_id: str) -> Any:
    """A service.perceive() dict back into a loop.Perception."""
    import base64
    from pathlib import Path

    png = b""
    frame_path = str(seen.get("frame_path") or "")
    if frame_path:
        try:
            png = Path(frame_path).read_bytes()
        except OSError:
            png = b""
    if not png and seen.get("frame_hash"):
        # No bytes to diff against — the hash still proves identity.
        pass
    return _loop.Perception(
        session_id=session_id, ts=time.time(),
        width=int(seen.get("width") or 0),
        height=int(seen.get("height") or 0),
        png=png, frame_path=frame_path,
        frame_hash=str(seen.get("frame_hash") or ""),
        windows=list(seen.get("windows") or []),
        focused_id=int(seen.get("focused_id") or 0),
        pointer={"x": int((seen.get("pointer") or {}).get("x") or 0),
                 "y": int((seen.get("pointer") or {}).get("y") or 0)})


# ------------------------------------------------------------------- step 1

def screenshot_to_overlay(service: Any,
                          session_id: str = "") -> dict[str, Any]:
    """Perceive, then render the frame as an annotated overlay PNG.

    The screenshot becomes the overlay spec's ``background`` and the
    window titles/geometry from ``perceive()`` are pre-placed as
    ``[RECT]`` annotations (centred, sized to the window), with the
    pointer as a cursor annotation. Returns the overlay path, the
    frame path, the spec, and the perception — the board Devon
    answers with ``[POINT]`` tags against.
    """
    seen = service.perceive(session_id)
    if not seen.get("ok"):
        return {"ok": False, "error": str(seen.get("error") or
                                          "perceive failed")}
    width = int(seen.get("width") or 0)
    height = int(seen.get("height") or 0)
    frame_path = str(seen.get("frame_path") or "")
    if width <= 0 or height <= 0 or not frame_path:
        return {"ok": False,
                "error": "perceive returned no usable frame "
                         f"({width}x{height}, frame {frame_path!r})"}
    annotations: list[dict[str, Any]] = []
    for win in seen.get("windows") or []:
        try:
            wx, wy = int(win.get("x")), int(win.get("y"))
            ww, wh = int(win.get("width")), int(win.get("height"))
        except (TypeError, ValueError):
            continue
        if ww <= 0 or wh <= 0:
            continue
        annotations.append({
            "kind": "rect",
            "x": (wx + ww / 2) / width,
            "y": (wy + wh / 2) / height,
            "w": ww / width,
            "h": wh / height,
            "text": str(win.get("title") or ""),
        })
    pointer = seen.get("pointer") or {}
    annotations.append({
        "kind": "cursor",
        "x": (int(pointer.get("x") or 0)) / width,
        "y": (int(pointer.get("y") or 0)) / height,
        "text": "pointer",
    })
    spec = {
        "kind": "overlay",
        "title": f"desktop {seen.get('session') or ''} "
                 f"{width}x{height}",
        "background": frame_path,
        "annotations": annotations,
    }
    from ..visuals.render import render_png

    manager = getattr(service, "manager", None)
    if manager is not None:
        out_dir = manager.root / "frames" / str(seen.get("session") or "")
    else:
        from ..visuals.render import default_output_dir

        out_dir = default_output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay_path = out_dir / f"overlay-{time.time_ns()}.png"
    rendered = render_png(spec, overlay_path, size=(width, height))
    return {"ok": True, "session": seen.get("session") or "",
            "width": width, "height": height,
            "frame_path": frame_path, "overlay_path": rendered,
            "spec": spec,
            "windows": seen.get("windows") or [],
            "focused_id": seen.get("focused_id") or 0,
            "pointer": pointer}


# ------------------------------------------------------------------- step 3

def click_point(service: Any, session_id: str = "",
                x: float = 0.0, y: float = 0.0, screen: int = 1,
                label: str = "", expect: Any = None,
                button: str = "left", clicks: int = 1
                ) -> dict[str, Any]:
    """The deliberate actuation verb: click at normalized (x, y).

    ``x``/``y`` are 0..1 in the frame Devon saw; ``screen`` is the
    tag's screen number (1 = this session's display). The click
    fires only with every gate open — profile with a desktop
    facility, session open, owner not taken over / not stopped, brain
    fully healthy — and is verified against a fresh perception
    afterwards. A refusal, an out-of-bounds coordinate, or an
    out-of-range screen says so in words and nothing moves.
    """
    base = {"session": session_id, "screen": int(screen or 1),
            "x": float(x), "y": float(y), "label": label or ""}
    # Profile gate: no desktop facility, no click — in words.
    try:
        avail = service.availability()
    except Exception as exc:  # noqa: BLE001 — availability must answer
        return _refuse(service, session_id,
                       f"could not check whether this host can serve "
                       f"a desktop: {exc}", base)
    if not avail.get("available"):
        return _refuse(service, session_id,
                       str(avail.get("reason") or
                           "this profile has no desktop facility"), base)
    # Screen mapping: one display per session.
    if int(screen or 1) != SESSION_SCREEN:
        return _refuse(
            service, session_id,
            f"screen {int(screen)} does not exist here — this session "
            f"drives a single display (screen 1, "
            f"{avail.get('profile', '')} profile)", base)
    # Bounds: refuse, never clamp silently.
    try:
        fx, fy = float(x), float(y)
    except (TypeError, ValueError):
        return _refuse(service, session_id,
                       f"click coordinates must be numbers, "
                       f"got x={x!r} y={y!r}", base)
    if not 0.0 <= fx <= 1.0 or not 0.0 <= fy <= 1.0:
        return _refuse(
            service, session_id,
            f"click at ({fx}, {fy}) is outside the frame (0..1) — "
            "refusing rather than clamping to an edge", base)
    # Session + control gates (takeover / sticky stop / brain).
    try:
        rec = service.manager.resolve(session_id)
    except AttributeError:
        return _refuse(service, session_id,
                       "this service has no session manager", base)
    if rec is None:
        return _refuse(service, session_id,
                       "no desktop session exists yet — open one first",
                       base)
    reasons = service.manager.gate_reasons(rec)
    if reasons:
        return _refuse(service, session_id, "; ".join(reasons),
                       {**base, "session": rec.id, "gate": reasons})
    # Fresh frame: normalized × frame size → frame pixels.
    before_seen = service.perceive(rec.id)
    if not before_seen.get("ok"):
        return _refuse(service, session_id,
                       f"could not perceive before the click: "
                       f"{before_seen.get('error')}", base)
    width = int(before_seen.get("width") or 0)
    height = int(before_seen.get("height") or 0)
    if width <= 0 or height <= 0:
        return _refuse(service, session_id,
                       "perceive returned no frame size", base)
    px = int(round(fx * width))
    py = int(round(fy * height))
    # The frame's last pixel is inside; a coordinate rounding onto
    # the far edge still lands on the screen.
    px = min(px, width - 1)
    py = min(py, height - 1)
    try:
        checks = _expectation(expect, px, py)
    except ValueError as exc:
        return _refuse(service, session_id, str(exc), base)
    before = _perception_of(before_seen, rec.id)
    try:
        result = service.manager.act(
            rec, "mouse_click",
            {"x": px, "y": py, "button": button or "left",
             "clicks": max(1, int(clicks or 1))})
    except GateRefused as refused:
        return _refuse(service, session_id, str(refused),
                       {**base, "session": rec.id,
                        "gate": refused.reasons})
    except (SessionError, Exception) as exc:  # noqa: BLE001 — reported
        return {"ok": False, "refused": False,
                "error": f"the click failed at the driver: "
                         f"{type(exc).__name__}: {exc}",
                "verified": False,
                "verification": "no click happened",
                **base, "session": rec.id}
    time.sleep(_loop.SETTLE_SECONDS)
    after_seen = service.perceive(rec.id)
    if not after_seen.get("ok"):
        verified, verification = False, (
            "clicked, but the verification perception failed: "
            f"{after_seen.get('error')}")
    else:
        after = _perception_of(after_seen, rec.id)
        verified, verification = _check_all(checks, before, after)
    audit = {
        "machine": _machine_line(),
        "display": rec.display,
        "session": rec.id,
        "screen": int(screen or 1),
        "x": fx, "y": fy, "px": px, "py": py,
        "label": label or "",
        "button": button or "left", "clicks": max(1, int(clicks or 1)),
        "driver": result,
        "verified": verified,
        "verification": verification,
        "before_frame": before.frame_path,
        "after_frame": (after_seen.get("frame_path") or ""
                        if after_seen.get("ok") else ""),
    }
    try:
        service.manager.journal("screen_click", rec.id, **audit)
    except Exception:  # noqa: BLE001 — the click already happened
        pass
    return {"ok": True, "session": rec.id, "display": rec.display,
            "screen": int(screen or 1), "x": fx, "y": fy,
            "px": px, "py": py, "label": label or "",
            "result": result, "verified": verified,
            "verification": verification,
            "before_frame": before.frame_path,
            "after_frame": audit["after_frame"],
            "audit": audit}


# ------------------------------------------------------------- app launch

def open_app(service: Any, name: str, session_id: str = "",
             extra_args: list[str] | None = None) -> dict[str, Any]:
    """Discover → launch → perceive: open an installed app by name.

    The launch goes through the installed-apps surface (the
    system-profile inventory + the computer organ's launch verb),
    never a raw launch with a guessed binary: an app the inventory
    does not know is an honest "no installed app matches" instead of
    a guessed path. Returns the launch result plus a perception of
    the desktop afterwards.
    """
    from ..system_profile.apps import AppAccess
    from ..tools.installed_apps import installed_apps_sync

    if not str(name or "").strip():
        return {"ok": False, "error": "open_app needs an app name"}
    found = installed_apps_sync("search", query=name)
    if not found.get("ok"):
        return {"ok": False,
                "error": f"could not search installed apps: "
                         f"{found.get('error')}"}
    if not found.get("count"):
        return {"ok": False,
                "error": f"no installed app matches {name!r} — try "
                         "installed_apps search first"}
    # The launch goes through the SAME service (same session manager)
    # as the rest of the loop — not the tool's default service.
    launched = AppAccess(computer_service=service).launch(
        name, extra_args=list(extra_args or []), session=session_id)
    if not launched.get("ok"):
        return {"ok": False, "error": str(launched.get("error") or
                                          "launch failed"),
                "candidates": launched.get("candidates")}
    sid = str(launched.get("session") or session_id or "")
    time.sleep(1.0)
    seen = service.perceive(sid)
    if not seen.get("ok"):
        return {"ok": True, "app": name, "session": sid,
                "launched": launched,
                "warning": "launched, but the desktop could not be "
                           f"perceived afterwards: {seen.get('error')}"}
    return {"ok": True, "app": name, "session": sid,
            "launched": launched, "windows": seen.get("windows") or [],
            "width": seen.get("width"), "height": seen.get("height"),
            "frame_path": seen.get("frame_path"),
            "summary": seen.get("summary")}


# ------------------------------------------------------------- the full loop

def drive_click(service: Any, x: float = 0.0, y: float = 0.0,
                label: str = "", screen: int = 1,
                expect: Any = None, app: str = "",
                session_id: str = "", extra_args: list[str] | None = None
                ) -> dict[str, Any]:
    """The whole loop in one call: open app → overlay → click → verify.

    ``app`` is optional — when given, the app is discovered and
    launched through the installed-apps surface first and the click
    lands on the desktop it opened. The overlay step runs before the
    click so the caller (and the audit) has the annotated frame the
    coordinates were read from.
    """
    sid = session_id
    opened: dict[str, Any] | None = None
    if app:
        opened = open_app(service, app, session_id=sid,
                          extra_args=extra_args)
        if not opened.get("ok"):
            return {"ok": False, "refused": False,
                    "error": str(opened.get("error") or
                                 "could not open the app"),
                    "opened": opened}
        sid = str(opened.get("session") or sid)
    overlay = screenshot_to_overlay(service, sid)
    if not overlay.get("ok"):
        return {"ok": False, "refused": False,
                "error": str(overlay.get("error") or
                             "could not render the overlay"),
                "opened": opened, "overlay": overlay}
    clicked = click_point(service, overlay.get("session") or sid,
                          x=x, y=y, screen=screen, label=label,
                          expect=expect)
    return {"ok": bool(clicked.get("ok")),
            "refused": bool(clicked.get("refused")),
            "error": clicked.get("error"),
            "opened": opened, "overlay": overlay, "click": clicked,
            "verified": bool(clicked.get("verified")),
            "verification": clicked.get("verification")}
