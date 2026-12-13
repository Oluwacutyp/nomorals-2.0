"""Lyric video — the production-team pipeline.

Performer department — a parametric human figure, drawn in
pure code: two-bone IK arms, spring poses, secondary motion.
"""

from __future__ import annotations

import math
from typing import Any


class PerformerDept:
    """A parametric human figure, drawn in pure code.

    No video model: an articulated singer silhouette — head, torso,
    arms (one holding a mic), legs — whose joints are driven by the
    beat phase and the audio's amplitude: bounce on the downbeat,
    sway between phrases, the mic arm lifting on the chorus.  It
    reads as a performer because the movement is tied to the music,
    not because a model drew a person.

    Research basis (code-video track — ongoing, not rushed):
    David Rosen's GDC 2014 "Animation Bootcamp" (a handful of key
    poses + interpolation driven by movement state, physics-driven
    secondary motion); Rain World's procedural animation (body chain,
    limbs reaching by IK toward targets, always-on idle motion);
    2D two-bone IK (closed-form, law of cosines — Alan Zucconi's
    writeups); spring-based pose interpolation (damped springs toward
    pose targets, squash-and-stretch from velocity); secondary motion
    as lagging chains (Celeste's hair).  Code-engine precedents:
    animeStudio (deterministic 2D engine, rigs with IK, SVG +
    Remotion) and Stickman Video Director (no video model at all —
    layered cutouts + two-bone kinematics + camera at 30fps).
    Implemented here so far: two-bone IK arms (hands reach targets),
    a spring layer (pose changes animate themselves), secondary
    motion (a hair chain that lags the head).  Honest next steps:
    BVH/mocap motion import (real movement data driving the rig),
    lip-sync mouth shapes from the lyric timing, facial expression.
    What this is NOT: photorealism.  It is a stylised, readable
    performer — the figure reads as a singer because the movement is
    tied to the music.  The user's own Kaggle-GPU experiments are
    the primary evidence for how far code-driven human video can go;
    the details of those experiments are an open question to the
    user (see CODE_VIDEO_RESEARCH.md), and this department is built
    to absorb whatever they share (motion data, rigs, renderers).
    """

    @staticmethod
    def ik_2bone(ax: float, ay: float, tx: float, ty: float,
                 l1: float, l2: float, bend: float = 1.0
                 ) -> tuple[float, float]:
        """Elbow of a two-bone limb reaching from (ax, ay) to (tx, ty).

        Closed-form, law of cosines.  ``bend`` picks the elbow side
        (+1 / -1).  A target out of reach clamps to full extension.
        """
        dx, dy = tx - ax, ty - ay
        dist = math.hypot(dx, dy)
        dist = max(1e-6, min(dist, l1 + l2 - 1e-6))
        a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
        h = math.sqrt(max(0.0, l1 * l1 - a * a))
        ux, uy = dx / dist, dy / dist
        ex = ax + ux * a - uy * h * bend
        ey = ay + uy * a + ux * h * bend
        return ex, ey


class _Spring:
    """A damped spring toward a target (pose changes animate)."""

    def __init__(self, value: float = 0.0, *, stiffness: float = 170.0,
                 damping: float = 14.0) -> None:
        self.x = value
        self.v = 0.0
        self.stiffness = stiffness
        self.damping = damping

    def update(self, target: float, dt: float) -> float:
        dt = max(1e-4, min(dt, 0.1))
        a = (self.stiffness * (target - self.x)
             - self.damping * self.v)
        self.v += a * dt
        self.x += self.v * dt
        return self.x


class PerformerState:
    """Per-frame state for the performer: springs + hair chain."""

    def __init__(self) -> None:
        self.last_t: float | None = None
        self.sway = _Spring()
        self.bounce = _Spring(stiffness=220.0, damping=12.0)
        self.arm_lift = _Spring(stiffness=120.0, damping=16.0)
        self.head_tilt = _Spring(stiffness=90.0, damping=12.0)
        self.hair: list[list[float]] = []  # [x, y, vx, vy] per point


def _performer_draw_impl(base: Any, t: float, w: int, h: int, *,
                         amplitude: float, beat_phase: float,
                         color: str, opacity: int,
                         state: PerformerState | None) -> Any:
    from PIL import Image, ImageDraw

    st = state or PerformerState()
    dt = 1.0 / 24.0 if st.last_t is None else max(0.0, t - st.last_t)
    st.last_t = t
    cx = w * 0.5
    floor_y = h * 0.86
    unit = h / 100.0
    # Targets from the music; springs make the motion continuous.
    bounce_t = amplitude * 1.6 * unit * max(
        0.0, math.sin(beat_phase * math.pi))
    sway_t = math.sin(t * 0.6) * 2.0 * unit
    lift_t = 0.35 + 0.65 * amplitude
    tilt_t = math.sin(t * 0.45) * 0.12
    bounce = st.bounce.update(bounce_t, dt)
    sway = st.sway.update(sway_t, dt)
    lift = st.arm_lift.update(lift_t, dt)
    tilt = st.head_tilt.update(tilt_t, dt)
    hip_y = floor_y - 34 * unit + bounce
    shoulder_x = cx + sway
    shoulder_y = hip_y - 26 * unit
    head_cy = shoulder_y - 11 * unit
    head_cx = shoulder_x + tilt * 4 * unit
    head_r = 7.5 * unit
    upper = 13 * unit
    fore = 12 * unit
    # Mic hand target: at the mouth, lifting with the music.
    hand_x = head_cx + 8 * unit
    hand_y = head_cy + 2 * unit - lift * 3 * unit
    elbow_x, elbow_y = PerformerDept.ik_2bone(
        shoulder_x, shoulder_y, hand_x, hand_y, upper, fore, bend=1.0)
    # Free hand target: swings low, wide on the downbeat.
    free_tx = shoulder_x - 18 * unit - amplitude * 4 * unit
    free_ty = shoulder_y + 20 * unit + math.sin(t * 1.3) * 3 * unit
    free_elbow_x, free_elbow_y = PerformerDept.ik_2bone(
        shoulder_x, shoulder_y, free_tx, free_ty, upper, fore, bend=-1.0)
    # Secondary motion: hair chain lags the head (5 points, each
    # chasing the one before it with a spring).
    if not st.hair:
        st.hair = [[head_cx - head_r * 0.8,
                    head_cy - head_r + i * 2.2 * unit, 0.0, 0.0]
                   for i in range(5)]
    else:
        prev_x, prev_y = head_cx, head_cy - head_r
        for i, pt in enumerate(st.hair):
            rest_x = prev_x - head_r * 0.35
            rest_y = prev_y + 2.4 * unit
            # Chase with lag: the further down the chain, the slower.
            k = 60.0 / (1.0 + i * 0.9)
            pt[2] += (rest_x - pt[0]) * k * dt - pt[2] * 6.0 * dt
            pt[3] += (rest_y - pt[1]) * k * dt - pt[3] * 6.0 * dt
            pt[0] += pt[2] * dt
            pt[1] += pt[3] * dt
            prev_x, prev_y = pt[0], pt[1]
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    lw = max(3, int(2.2 * unit))
    col = color + f"{opacity:02x}"
    # legs
    d.line([(cx, hip_y), (cx - 8 * unit + sway * 0.5, floor_y)],
           fill=col, width=lw)
    d.line([(cx, hip_y), (cx + 8 * unit + sway * 0.5, floor_y)],
           fill=col, width=lw)
    # torso
    d.line([(cx, hip_y), (shoulder_x, shoulder_y)], fill=col, width=lw)
    # mic arm (IK): shoulder -> elbow -> hand
    d.line([(shoulder_x, shoulder_y), (elbow_x, elbow_y)], fill=col,
           width=lw)
    d.line([(elbow_x, elbow_y), (hand_x, hand_y)], fill=col, width=lw)
    # free arm (IK)
    d.line([(shoulder_x, shoulder_y),
            (free_elbow_x, free_elbow_y)], fill=col, width=lw)
    d.line([(free_elbow_x, free_elbow_y), (free_tx, free_ty)], fill=col,
           width=lw)
    # hair chain (secondary motion)
    if len(st.hair) >= 2:
        d.line([(p[0], p[1]) for p in st.hair], fill=col,
               width=max(2, lw // 2), joint="curve")
    # head + mic
    d.ellipse([head_cx - head_r, head_cy - head_r,
               head_cx + head_r, head_cy + head_r], fill=col)
    d.ellipse([hand_x - 1.6 * unit, hand_y - 1.6 * unit,
               hand_x + 1.6 * unit, hand_y + 1.6 * unit],
              fill=col)
    base_rgba = base.convert("RGBA")
    base_rgba.alpha_composite(overlay)
    return base_rgba.convert("RGB")


# Attach the implementation as PerformerDept.draw (defined after the
# class so the helper above can reference PerformerDept.ik_2bone).
def _performer_draw(base: Any, t: float, w: int, h: int, *,
                    amplitude: float = 0.5, beat_phase: float = 0.0,
                    color: str = "#ffffff", opacity: int = 220,
                    state: PerformerState | None = None) -> Any:
    return _performer_draw_impl(base, t, w, h, amplitude=amplitude,
                                beat_phase=beat_phase, color=color,
                                opacity=opacity, state=state)


PerformerDept.draw = staticmethod(_performer_draw)  # type: ignore[attr-defined]


# ── rendering department ─────────────────────────────────────────────
