"""Movie characters as AniCraft documents — the motion authority.

Each movie character is a real :class:`AnimationDocument
<nomorals.media.animation.model.AnimationDocument>`: one layer per
moving part with motion tweens (walk-in, walk cycle, breathing,
gestures with the pose peaks, head tilts, listener nods), two mouth
layers with classic shape tweens (closed <-> smile, closed <-> open
<-> surprised), and a camera layer per scene (eased pans). The
document is evaluated per frame through
:func:`evaluate <nomorals.media.animation.eval.evaluate>` into the
compact table the scene page applies.

The document is the source of motion truth; the page is the renderer.
The character art itself stays the anime SVG
(:mod:`nomorals.media.videogen.anime_characters`) — the document
carries motion only (placeholder shapes for the parts, real paths for
the mouths), so the look does not change, only the movement.

The three hand poses are the fallback, never the path: pose markers
still parse in :func:`movie_scenes.parse_movie_script`, and a pose on
a line still drives that line's gesture peak — now as keyframe values
in the document's gesture tween. A character with nothing to say
stands: the document emits the standing keyframes (home x, zero
rotation), which is the standing pose.
"""
from __future__ import annotations

import math
from typing import Any

from ..animation.easing import Easing
from ..animation.eval import evaluate
from ..animation.geom import Path
from ..animation.model import (
    AnimationDocument,
    Element,
    MotionTrack,
)
from .anime_characters import (
    MOUTH_CURVE_CLOSED,
    MOUTH_CURVE_SMILE,
    MOUTH_OPEN_CLOSED,
    MOUTH_OPEN_OPEN,
    MOUTH_OPEN_SURPRISED,
    MOVING_PARTS,
    RIG,
)

#: Frames per walk-cycle step (at the render fps, a step is ~0.3s).
_WALK_STEP_FRAMES = 3.5
#: How far a speaker steps toward the listener mid-line, in page px.
_APPROACH_PX = 48.0
#: Frames a step toward / back from the listener takes.
_APPROACH_FRAMES = 6
#: Mouth flap rate while speaking (open/closed cycles per second).
_FLAP_HZ = 5.0
#: Fraction of each flap cycle the mouth spends open.
_FLAP_OPEN = 0.55
#: Mouth keyframes land on even frames so every shape tween spans at
#: least 2 frames — a 1-frame keyframe never shows an intermediate
#: morph (its local progress is always 0 at its only frame).
_MOUTH_STEP = 2

#: The camera easing: AniCraft quad-in-out. The film layer tracks use
#: the edit engine's ``ease_in_out`` — the identical quadratic curve —
#: so the flat path's baked camera and the film path's keyframed camera
#: agree by construction (the "must match exactly" invariant).
CAMERA_EASING = "quad-in-out"

#: Page size the camera boxes are named in.
_PAGE_W, _PAGE_H = 1280.0, 720.0


def _track(prop: str, keys: list[tuple[int, float, str]]) -> MotionTrack:
    """A MotionTrack from (frame, value, easing-name) keys."""
    return MotionTrack(
        property=prop,
        keys=[(int(f), float(v), Easing.named(e)) for f, v, e in keys])


def _sampled_sine(frames: range, *, period: float, amp: float,
                  phase: float = 0.0) -> list[tuple[int, float, str]]:
    """A sine sampled every 2 frames with sine-in-out easing between
    keys — the organ's easing smooths the samples into a real wave."""
    keys: list[tuple[int, float, str]] = []
    for f in frames:
        if f % 2 == 0:
            keys.append((f, amp * math.sin(2 * math.pi * f / period
                                           + phase), "sine-in-out"))
    return keys


def _slug_of(line: dict[str, Any]) -> str:
    from .movie_scenes import _slug

    return _slug(str(line.get("speaker", "")))


def _walk_keys(f0: int, f1: int) -> dict[str, list[tuple[int, float, str]]]:
    """Leg/arm swing keys over frames [f0, f1] — one walk cycle's worth
    of swing plus the settle to zero after it."""
    period = 2 * _WALK_STEP_FRAMES
    out: dict[str, list[tuple[int, float, str]]] = {}
    for side, phase in (("l", 0.0), ("r", math.pi)):
        out[f"leg-{side}-thigh"] = (
            _sampled_sine(range(f0, f1 + 1), period=period,
                          amp=22.0, phase=phase)
            + [(f1 + 4, 0.0, "quad-in-out")])
        out[f"leg-{side}-shin"] = (
            _sampled_sine(range(f0, f1 + 1), period=period,
                          amp=14.0, phase=phase + math.pi)
            + [(f1 + 4, 0.0, "quad-in-out")])
        out[f"arm-{side}-upper"] = (
            _sampled_sine(range(f0, f1 + 1), period=period,
                          amp=10.0, phase=phase + math.pi)
            + [(f1 + 4, 0.0, "quad-in-out")])
    return out


def _mouth_state(lines: list[dict[str, Any]], slug: str, t: float,
                 lead: float) -> tuple[str, float, str, float]:
    """(curve path, curve opacity, open path, open opacity) at time t.

    Mirrors the scene page's speaking/expression logic: the speaker's
    mouth flaps while speaking, otherwise the line's expression shows
    (smile on the curve, surprised on the open lens, anything else
    closed). The open lens is a shape tween, not an opacity pop — its
    path morphs; opacity only cross-fades the two mouth elements.
    """
    line = None
    for ln in lines:
        if float(ln["start"]) <= t < float(ln["end"]):
            line = ln
            break
    mine = line is not None and _slug_of(line) == slug
    speaking = bool(mine and line is not None
                    and t < float(line["start"]) + float(line["speak"]))
    if speaking and line is not None:
        flap = (((t - float(line["start"])) * _FLAP_HZ) % 1.0 < _FLAP_OPEN)
        if flap:
            return (MOUTH_CURVE_CLOSED, 0.0, MOUTH_OPEN_OPEN, 1.0)
        return (MOUTH_CURVE_CLOSED, 1.0, MOUTH_OPEN_CLOSED, 0.0)
    expr = str(line.get("expression", "neutral")) if mine and line else "neutral"
    if expr == "smile":
        return (MOUTH_CURVE_SMILE, 1.0, MOUTH_OPEN_CLOSED, 0.0)
    if expr == "surprised":
        return (MOUTH_CURVE_CLOSED, 0.0, MOUTH_OPEN_SURPRISED, 1.0)
    return (MOUTH_CURVE_CLOSED, 1.0, MOUTH_OPEN_CLOSED, 0.0)


def _path_d(points: list[list[tuple[float, float]]],
            closed: bool) -> str:
    """Flattened contours back to an SVG path ``d`` (polyline)."""
    parts: list[str] = []
    for contour in points:
        if not contour:
            continue
        seq = " ".join(f"{x:.1f},{y:.1f}" for x, y in contour)
        parts.append(f"M{seq}" + (" Z" if closed else ""))
    return " ".join(parts)


def build_character_document(
        slug: str, *, lines: list[dict[str, Any]], fps: float,
        duration: float, lead: float, home_x: float, enter_from: str,
        facing: str, other_x: float | None = None) -> AnimationDocument:
    """One character as an AniCraft document.

    ``lines`` are the scene's dialogue (scene-local windows, lead
    included); ``enter_from`` is "left" / "right" / "none" — with a
    lead the character walks in from that side during the title,
    arriving at ``home_x`` as the first line starts. ``other_x`` is
    the listener's home x — the speaker steps toward it mid-line.
    """
    fps = float(fps)
    n_frames = int(round(float(duration) * fps)) + 1
    lead_f = int(round(float(lead) * fps))
    inner = "arm-r" if facing == "right" else "arm-l"
    tilt = 4.0 if facing == "right" else -4.0
    doc = AnimationDocument.create(f"movie-{slug}", width=1280,
                                   height=720, fps=fps)
    scene = doc.scene()
    my_lines = [ln for ln in lines if _slug_of(ln) == slug]
    other_lines = [ln for ln in lines if _slug_of(ln) != slug]

    # --- root x: walk-in during the lead, then stand at home, stepping
    # toward the listener through each speaking line. ---
    if enter_from in ("left", "right") and lead_f > 0:
        start_x = -80.0 if enter_from == "left" else 1360.0
        x_keys: list[tuple[int, float, str]] = [
            (0, start_x, "quad-out"), (lead_f, home_x, "quad-out")]
    else:
        x_keys = [(0, home_x, "linear")]
    approach: float | None = None
    if other_x is not None:
        step = max(-_APPROACH_PX, min(_APPROACH_PX, other_x - home_x))
        if abs(step) > 1.0:
            approach = home_x + step
    if approach is not None:
        for ln in my_lines:
            s0 = int(round(float(ln["start"]) * fps))
            s1 = int(round((float(ln["start"]) + float(ln["speak"])) * fps))
            s1 = max(s1, s0 + 4)
            out_f = min(s1 + _APPROACH_FRAMES, n_frames - 1)
            x_keys += [(s0, home_x, "quad-in-out"),
                       (min(s0 + _APPROACH_FRAMES, s1), approach,
                        "quad-in-out"),
                       (s1, approach, "quad-in-out"),
                       (out_f, home_x, "quad-in-out")]
    x_track = _track("x", x_keys)
    # Root y: walk bounce during the lead, breathing after.
    y_keys: list[tuple[int, float, str]] = []
    if lead_f > 0:
        y_keys += _sampled_sine(range(0, lead_f + 1),
                                 period=2 * _WALK_STEP_FRAMES, amp=-3.0)
    breathe = _sampled_sine(range(lead_f, n_frames),
                            period=30.0, amp=-1.5,
                            phase=-2 * math.pi * lead_f / 30.0)
    y_keys += breathe
    if not y_keys:
        y_keys = [(0, 0.0, "linear")]
    y_track = _track("y", y_keys)

    # --- per-part rotation keys. ---
    rot_keys: dict[str, list[tuple[int, float, str]]] = {
        part: [(0, 0.0, "linear")] for part in MOVING_PARTS}
    # Walk cycle during the lead: thighs swing opposite, shins
    # counter, arms counter-swing. After arrival everything settles.
    if lead_f > 0:
        for part, keys in _walk_keys(0, lead_f).items():
            rot_keys[part] = list(keys)
    # Walk cycle while stepping toward the listener: the same swing
    # over each approach transit, so the legs cycle mid-take too.
    # The gesturing (inner) arm is exempt — it is already on its
    # gesture keys through the transit, and a swing key on the same
    # frames would make it jump a full swing in one frame when the
    # gesture releases.
    if approach is not None:
        for ln in my_lines:
            s0 = int(round(float(ln["start"]) * fps))
            s1 = int(round((float(ln["start"]) + float(ln["speak"])) * fps))
            s1 = max(s1, s0 + 4)
            for a, b in ((s0, min(s0 + _APPROACH_FRAMES, s1)),
                         (s1, min(s1 + _APPROACH_FRAMES, n_frames - 1))):
                for part, keys in _walk_keys(a, b).items():
                    if part == f"{inner}-upper":
                        continue
                    rot_keys[part] += keys
    # Breathing: torso + head micro-motion for the whole take.
    rot_keys["torso"] = _sampled_sine(range(0, n_frames), period=30.0,
                                      amp=0.8, phase=0.0)
    head_keys: list[tuple[int, float, str]] = _sampled_sine(
        range(0, n_frames), period=30.0, amp=0.6, phase=1.0)
    # Gestures: the speaker's inner arm raises toward the listener
    # through their line; the listener nods at the line's middle.
    # A (pointing) pose points; a (thinking) pose brings the hand
    # to the chin; anything else gets an open-palm raise. The
    # gesture list keeps the walk swing (frames < lead) and adds
    # the speaking gestures after it.
    walk_upper = rot_keys.get(f"{inner}-upper", [(0, 0.0, "linear")])
    gesture_keys: list[tuple[int, float, str]] = list(walk_upper)
    fore_keys: list[tuple[int, float, str]] = [(0, 0.0, "linear")]
    for ln in my_lines:
        s0 = int(round(float(ln["start"]) * fps))
        s1 = int(round((float(ln["start"]) + float(ln["speak"])) * fps))
        s1 = max(s1, s0 + 4)
        pose = str(ln.get("pose") or "standing")
        peak = -52.0 if pose == "pointing" else -38.0
        gesture_keys += [(s0, 0.0, "back-out"),
                         (min(s0 + 4, s1), peak, "back-out"),
                         (s1, peak, "quad-in-out"),
                         (min(s1 + 5, n_frames - 1), 0.0, "quad-in-out")]
        fore_peak = -95.0 if pose == "thinking" else -18.0
        fore_keys += [(s0, 0.0, "back-out"),
                      (min(s0 + 4, s1), fore_peak, "back-out"),
                      (s1, fore_peak, "quad-in-out"),
                      (min(s1 + 5, n_frames - 1), 0.0, "quad-in-out")]
        head_keys += [(s0, 0.0, "quad-in-out"),
                      (min(s0 + 4, s1), tilt, "quad-in-out"),
                      (s1, tilt, "quad-in-out"),
                      (min(s1 + 5, n_frames - 1), 0.0, "quad-in-out")]
    rot_keys[f"{inner}-upper"] = gesture_keys
    rot_keys[f"{inner}-fore"] = fore_keys
    for ln in other_lines:
        mid = int(round((float(ln["start"])
                         + float(ln["speak"]) / 2) * fps))
        head_keys += [(max(0, mid - 3), 0.0, "quad-in-out"),
                      (mid, tilt * 0.75, "quad-in-out"),
                      (min(mid + 3, n_frames - 1), 0.0, "quad-in-out")]
    rot_keys["head"] = sorted(head_keys)

    # --- layers: root + one per moving part, each a motion tween. ---
    # The element is a placeholder shape — the document carries motion
    # only; the SVG is the picture. A shape (not a group) so the
    # evaluation yields a display item to read the motion back from.
    def _motion_layer(name: str, tracks: list[MotionTrack]):
        layer = scene.timeline.add_layer(name)
        el = Element.rect(0, 0, 1, 1)
        kf0 = layer.add_keyframe(0, n_frames)
        kf0.add_element(el)
        kf1 = layer.add_keyframe(n_frames, 1)
        kf1.add_element(el.clone())
        kf0.tween_motion(kf1, tracks=tracks)
        return layer

    _motion_layer("root", [x_track, y_track])
    for part in MOVING_PARTS:
        _motion_layer(part, [_track("rotation", rot_keys[part])])

    # --- mouth layers: classic shape tweens. ---
    # State changes land on even frames so every tween spans at least
    # 2 frames and the morph shows. The curve morphs closed <-> smile;
    # the open lens morphs closed <-> open <-> surprised; the tongue
    # rides the open lens (same keyframes, opacity with it).
    states: list[tuple[int, tuple[str, float, str, float]]] = []
    f = 0
    while f < n_frames:
        state = _mouth_state(lines, slug, f / fps, lead)
        if not states or states[-1][1] != state:
            states.append((f, state))
        f += _MOUTH_STEP
    if states[-1][0] != n_frames:
        states.append((n_frames, states[-1][1]))

    def _mouth_layer(name: str, paths: list[str], opacities: list[float],
                     *, fill: str, stroke: str | None,
                     tongue: bool = False):
        # One element per layer, cloned into every keyframe: the clone
        # keeps the id, so the evaluation reads the same display item
        # back at every frame. Only its path and opacity change.
        layer = scene.timeline.add_layer(name)
        base = Element.path(paths[0], fill=fill, stroke=stroke,
                            stroke_width=2.8)
        base_tongue = (Element.ellipse(0.0, -15.5, 3.0, 2.2,
                                       fill="#c25a5a")
                       if tongue else None)
        prev = None
        for i, (start, _state) in enumerate(states):
            end = states[i + 1][0] if i + 1 < len(states) else n_frames
            kf = layer.add_keyframe(start, max(1, end - start))
            el = base.clone()
            el.path = Path.from_svg(paths[i])
            el.transform.opacity = opacities[i]
            kf.add_element(el)
            if base_tongue is not None:
                tg = base_tongue.clone()
                tg.transform.opacity = opacities[i]
                kf.add_element(tg)
            if prev is not None:
                prev.tween_to(kf, easing=Easing.named("sine-in-out"),
                              kind="shape")
            prev = kf
        return layer

    curve_paths = [s[0] for _, s in states]
    curve_ops = [s[1] for _, s in states]
    open_paths = [s[2] for _, s in states]
    open_ops = [s[3] for _, s in states]
    _mouth_layer("mouth-curve", curve_paths, curve_ops,
                 fill="#000000", stroke="#5a2d20")
    _mouth_layer("mouth-open", open_paths, open_ops,
                 fill="#7a1f1f", stroke=None, tongue=True)
    return doc


def evaluate_character_document(doc: AnimationDocument,
                                n_frames: int) -> dict[str, Any]:
    """A document evaluated per frame -> the compact motion table the
    scene page applies: ``{"base", "root", "rot", "mouth"}`` — one
    entry per frame, root in page coords, rotations in degrees about
    each part's joint, mouth as per-frame path ``d`` + opacities.
    """
    scene = doc.scene()
    layers = {ly.name: ly for ly in scene.timeline.layers}

    def _el_id(layer_name: str, index: int = 0) -> int:
        layer = layers[layer_name]
        return layer.keyframes[0].elements[index].id

    ids = {"root": _el_id("root")}
    ids.update({part: _el_id(part) for part in MOVING_PARTS})
    curve_id = _el_id("mouth-curve")
    open_id = _el_id("mouth-open")
    table: dict[str, Any] = {
        "base": {part: [tx, ty] for part, (tx, ty) in RIG.items()},
        "root": [],
        "rot": {p: [] for p in MOVING_PARTS},
        "mouth": [],
    }
    for f in range(n_frames):
        dl = evaluate(doc, f)
        by_el = {it.element: it for it in dl.items}
        root = by_el[ids["root"]].transform
        table["root"].append([round(root.x, 1),
                             round(560.0 + root.y, 1)])
        for part in MOVING_PARTS:
            table["rot"][part].append(
                round(by_el[ids[part]].transform.rotation, 1))
        curve = by_el[curve_id]
        open_m = by_el[open_id]
        table["mouth"].append({
            "curve": _path_d(curve.points, closed=False),
            "curve_op": round(curve.opacity, 2),
            "open": _path_d(open_m.points, closed=True),
            "open_op": round(open_m.opacity, 2),
        })
    return table


def _camera_value(layer, frame: int) -> dict[str, float] | None:
    """A camera layer's eased value at ``frame`` — the same math as
    :func:`eval._camera_at <nomorals.media.animation.eval._camera_at>`
    (local progress through the keyframe's tween easing, lerped to the
    next keyframe); the conformance test pins the two equal.
    """
    kf = layer.keyframe_at(frame)
    if kf is None:
        if layer.keyframes and frame >= layer.keyframes[-1].end():
            return dict(layer.keyframes[-1].camera or {})
        return None
    if kf.camera is None:
        return None
    idx = layer.keyframes.index(kf)
    if kf.tween is None or idx + 1 >= len(layer.keyframes):
        return dict(kf.camera)
    nxt = layer.keyframes[idx + 1]
    if nxt.camera is None:
        return dict(kf.camera)
    local = (frame - kf.start) / max(1, kf.duration)
    eased = kf.tween.easing.apply(local)
    return {k: v + (nxt.camera.get(k, v) - v) * eased
            for k, v in kf.camera.items()}


def build_camera_table(keys: list[tuple[float, float, float, float, float]],
                       *, duration: float, fps: float
                       ) -> list[list[float]]:
    """Camera keys -> per-frame ``[x, y, w, h]`` boxes, eased.

    ``keys`` are ``(offset, x, y, w, h)`` in page coords at absolute
    times. The keys live in a real camera layer of an AniCraft
    document (tweened with :data:`CAMERA_EASING`); the boxes are the
    layer evaluated per frame. A scene with no keys, or no key at
    t=0, opens wide.
    """
    fps = float(fps)
    n_frames = int(round(float(duration) * fps)) + 1
    doc = AnimationDocument.create("movie-camera", width=1280,
                                   height=720, fps=fps)
    layer = doc.scene().timeline.add_layer("camera", kind="camera")
    norm = sorted((float(t), float(x), float(y), float(w), float(h))
                  for t, x, y, w, h in (keys or []))
    if not norm or norm[0][0] > 0:
        norm = [(0.0, 0.0, 0.0, _PAGE_W, _PAGE_H)] + norm
    prev = None
    for i, (t, x, y, w, h) in enumerate(norm):
        start = int(round(t * fps))
        end = (int(round(norm[i + 1][0] * fps)) if i + 1 < len(norm)
               else n_frames)
        kf = layer.add_keyframe(start, max(1, end - start))
        # The zoom carries w (the page aspect gives h back); h rides
        # along so a non-aspect key still boxes exactly what was
        # asked, the way the old linear camAt did.
        kf.camera = {"x": x, "y": y, "zoom": _PAGE_W / w, "h": h}
        if prev is not None:
            prev.tween_to(kf, easing=Easing.named(CAMERA_EASING))
        prev = kf
    table: list[list[float]] = []
    for f in range(n_frames):
        value = _camera_value(layer, f)
        if value is None:
            table.append([0.0, 0.0, _PAGE_W, _PAGE_H])
            continue
        zoom = value.get("zoom", 1.0) or 1.0
        table.append([round(value.get("x", 0.0), 1),
                      round(value.get("y", 0.0), 1),
                      round(_PAGE_W / zoom, 1),
                      round(value.get("h", _PAGE_H / zoom), 1)])
    return table
