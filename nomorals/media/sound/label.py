"""Label stem mix on the SoundCraft session (all-crafts lane 2).

The label's mix used to be a second session model living in
``media/stem_mix.py``: its own summing loop, its own gain / duck /
high-pass DSP. This module is the one place that turns label mix
data (stems, gains, sections, clips) into a SoundCraft
``SessionDocument`` — the mixing itself is ``MixEngine``'s job, and
the label's mixer is a thin adapter over this builder.

Layout, one stem at a time:
- A stereo stem becomes two mono tracks panned hard L/R. The
  session's sources are mono and the pan law is equal-power, so
  hard-panned pairs carry stereo exactly: pan −1 gives (1, 0),
  pan +1 gives (0, 1) — the left track lands wholly in the left
  channel, the right wholly in the right.
- The static per-stem level (house gain × beat gain) is the track
  gain. A zero level mutes the track instead of writing −inf dB.
- The chorus lift, the section fader ride and the sidechain duck
  arrive as ONE gain automation lane per track, sampled from the
  per-sample gain array the label already computes: a 20 ms grid
  plus explicit section/chorus boundaries, with step pairs
  (t−1, old dB), (t, new dB) so the lane reproduces the piecewise
  array instead of ramping across it. The duck windows are 20 ms
  and grid-aligned, so the duck is reproduced exactly.
- The vocal tracks carry the one-pole high-pass insert — the
  label's rumble filter, as a real insert, not baked into the
  source and not a second DSP path.
- Each rendered clip becomes its own L/R track pair at its start
  time, its gain curve as a dB lane. A "mix"-bus clip (oneshot
  default) is named in the plan so the beat-only render can mute
  it; "beat" clips land in both mixes.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .edit import SessionEditor
from .model import SessionDocument

__all__ = ["build_label_session", "db_lane_from_gain"]

#: dB floor for a lane point — a gain of 0 is silence, and −100 dB
#: sits below one 16-bit LSB, so it renders as silence.
_FLOOR_DB = -100.0
#: lane sampling grid for per-sample gain arrays.
_GRID_S = 0.02


def _to_db(gain: float) -> float:
    if gain <= 0.0:
        return _FLOOR_DB
    return max(_FLOOR_DB, 20.0 * math.log10(float(gain)))


def db_lane_from_gain(gain: np.ndarray, sr: int, *,
                      boundaries: list[int] | None = None,
                      step_s: float = _GRID_S) -> list[tuple[int, float]]:
    """Sample a per-sample linear-gain array into (sample, dB) lane
    points: a ``step_s`` grid plus explicit boundary samples, each
    anchor written as a step pair (t−1, old dB), (t, new dB) so the
    lane steps where the array steps instead of ramping across it.
    The first point is (0, dB(gain[0])); the last is (n−1, dB)."""
    arr = np.asarray(gain, dtype=np.float64).reshape(-1)
    n = len(arr)
    if n == 0:
        return [(0, _FLOOR_DB)]
    step = max(1, int(round(step_s * sr)))
    anchors: set[int] = {0, n - 1}
    anchors.update(range(0, n, step))
    for b in boundaries or []:
        b = int(b)
        if 0 <= b < n:
            anchors.add(b)
    by_sample: dict[int, float] = {}
    for t in sorted(anchors):
        by_sample[t] = _to_db(float(arr[t]))
        if t > 0:
            by_sample[t - 1] = _to_db(float(arr[t - 1]))
    return sorted(by_sample.items())


def _boundaries_from_sections(sections: list[dict[str, Any]],
                              sr: int) -> list[int]:
    bounds: list[int] = []
    for s in sections or []:
        for key in ("start_s", "end_s"):
            try:
                bounds.append(int(float(s.get(key, 0)) * sr))
            except (TypeError, ValueError):
                continue
    return bounds


def build_label_session(
        loaded: dict[str, Any], *, sr: int,
        gains: dict[str, float] | None = None,
        sections: list[dict[str, Any]] | None = None,
        gain_arrays: dict[str, Any] | None = None,
        beat_gain: float = 1.0,
        clips: list[dict[str, Any]] | None = None
) -> tuple[SessionDocument, dict[str, Any]]:
    """Build the session for a label stem mix.

    ``loaded`` maps stem name → stereo float64 array (n, 2) at
    ``sr``. ``gains`` are the resolved per-stem linear levels;
    ``gain_arrays`` (optional) map stem name → per-sample linear
    gain array (chorus lift + fader ride, already ducked where the
    mix ducks) — one lane per track from it. ``clips`` are rendered
    clip dicts: {"name", "stereo", "start_s", "bus", "gain_curve"}.

    Returns (doc, plan); the plan names ``stem_track_ids`` (stem →
    [L, R]), ``vocal_track_ids`` and ``mix_bus_track_ids`` (clip
    tracks the beat-only render mutes, beside the vocals).
    """
    doc = SessionDocument.create(sample_rate=int(sr), title="label-mix")
    ed = SessionEditor(doc)
    gain_arrays = gain_arrays or {}
    boundaries = _boundaries_from_sections(sections or [], sr)
    stem_track_ids: dict[str, list[int]] = {}
    vocal_track_ids: list[int] = []
    mix_bus_track_ids: list[int] = []
    length = 0
    for name, stereo in loaded.items():
        arr = np.asarray(stereo, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 2:
            raise ValueError(
                f"stem {name!r} is not a stereo array {arr.shape}")
        length = max(length, len(arr))
        level = float((gains or {}).get(name, 1.0)) * float(beat_gain)
        lane = None
        if name in gain_arrays:
            lane = db_lane_from_gain(
                np.asarray(gain_arrays[name], dtype=np.float64),
                int(sr), boundaries=boundaries)
        for ch, pan in ((0, -1.0), (1, 1.0)):
            side = "L" if ch == 0 else "R"
            tid = ed.add_track(f"{name} {side}")
            ed.set_track_pan(tid, pan)
            if level <= 0.0:
                ed.mute_track(tid)
                ed.set_track_gain(tid, 0.0)
            else:
                ed.set_track_gain(tid, 20.0 * math.log10(level))
            if name == "vocals":
                ed.insert_plugin(tid, {
                    "kind": "one-pole-highpass",
                    "params": {"alpha": 0.995}})
                vocal_track_ids.append(tid)
            ed.add_clip_samples(tid, f"{name} {side}", arr[:, ch],
                                int(sr))
            if lane is not None:
                ed.add_automation(tid, "gain_db", lane)
            stem_track_ids.setdefault(name, []).append(tid)
    for clip in clips or []:
        arr = np.asarray(clip["stereo"], dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 2:
            raise ValueError(
                f"clip {clip.get('id', '?')!r} is not a stereo array")
        start = max(0, int(float(clip.get("start_s", 0)) * sr))
        bus = str(clip.get("bus") or "beat")
        curve = clip.get("gain_curve") or []
        pts: list[tuple[int, float]] = []
        try:
            ordered = sorted((float(t), float(v)) for t, v in curve)
        except (TypeError, ValueError):
            ordered = []
        if len(ordered) >= 2:
            # the curve is linear between knots in LINEAR gain — a
            # dB lane through the raw knots would ramp in dB space
            # instead (a 0→0.8 fade would sit near silence halfway
            # through). Sample the linear curve on a 20 ms grid, at
            # the knots themselves, and convert each sample to dB.
            times = [t for t, _ in ordered]
            vals = [v for _, v in ordered]
            t0, t1 = times[0], times[-1]
            grid = set(np.arange(t0, t1, _GRID_S).tolist())
            grid.update(times)
            grid.add(t1)
            pts = [(start + int(round(t * sr)),
                    _to_db(float(np.interp(t, times, vals))))
                   for t in sorted(grid)]
        for ch, pan in ((0, -1.0), (1, 1.0)):
            side = "L" if ch == 0 else "R"
            tid = ed.add_track(f"clip {clip.get('id', '?')} {side}")
            ed.set_track_pan(tid, pan)
            if float(beat_gain) <= 0.0:
                ed.mute_track(tid)
            elif float(beat_gain) != 1.0:
                ed.set_track_gain(tid,
                                  20.0 * math.log10(float(beat_gain)))
            cid = ed.add_clip_samples(
                tid, f"clip {clip.get('id', '?')} {side}", arr[:, ch],
                int(sr))
            if start:
                ed.move_clip(cid, start)
            if pts:
                ed.add_automation(tid, "gain_db", pts)
            if bus != "beat":
                mix_bus_track_ids.append(tid)
    plan: dict[str, Any] = {
        "stem_track_ids": stem_track_ids,
        "vocal_track_ids": vocal_track_ids,
        "mix_bus_track_ids": mix_bus_track_ids,
        "length_samples": length,
    }
    return doc, plan
