"""Beat-grid cutting — cut clips to the music's own beat grid.

The gap this closes (comparison census §4.2 / T3): the beat grid
itself already existed — :class:`TimingDept.beat_times` and the
spectral-flux :func:`audio.detect_onsets` — but no engine rung cut
clips *to* it. :func:`assemble_segments` accepted an arbitrary
``cut_points`` grid, and :class:`EditSpec` even spelled it ``beats``,
yet nothing measured a grid from an audio file, chose which beats
become cuts, and handed that plan to the assembler. This module is
that rung: measure → plan → assemble, with the plan's geometry
proven against the QA measurer, not assumed.

**The geometry that matters.** An overlap transition (``dissolve``,
``fade``, …) folds with ``xfade`` at ``offset = boundary - td``: the
blend occupies ``[boundary - td, boundary]`` in *output* time, and
the picture has fully changed at the *end* of the blend — which is
what :func:`qa_measure.measure_beat_sync` sees as the visual-change
event (its diff series spikes at the blend end, not the midpoint;
measured on the T3 fixtures, probes ``probe_a/b/c``,
``probe_td{100,150}``, ``probe_fix{100,150,250,500}``). Chained
folds shift each later boundary by one more ``td`` in output time,
so a plan that puts nominal boundaries *on* the beats drifts
``-k·td`` late by boundary ``k`` (measured: offsets 0.025 → 0.369
across five beats at td=0.1). The plan therefore puts nominal
boundary ``k`` at ``beat_k + k·td`` — each dissolve *ends* on its
beat, the new picture fully in on the beat — and the plan total is
``duration_s + n·td`` so the folded output is exactly ``duration_s``.
Hard cuts (``td = 0``) need no shift: nominal boundary = beat.

Measured on the T3 fixtures (1080×1920 @ 30 fps, beats
``[0.975, 1.974, 2.972, 3.971, 4.969]`` from the spectral-flux grid):

* hard cut: median offset 0.028 s, matched 1.0;
* dissolve td=0.10 / 0.15, ending on the beat: median 0.072 s,
  matched 1.0 — the QA bar (median ≤ 0.15 s, matched ≥ 0.8) with
  margin;
* dissolve td=0.25, ending on the beat: median 0.072 s, matched
  0.8 — passes, exactly at the bar;
* dissolve td=0.50: unmeasured — the blend is so gradual no visual
  peak clears the threshold. Long dissolves trade measurability
  away; the QA reports that honestly instead of passing it.

**Defaults are the measured-good ones**: ``dissolve`` at 0.15 s
(the fast CapCut-style crossfade). Every limit is user-configurable
with unlimited as the default: ``max_segments=None`` means no cap
(``NM_BEAT_CUT_MAX_SEGMENTS=0`` is the same); ``min_segment_s``
(default 0.5 s, ``NM_BEAT_CUT_MIN_SEGMENT_S``) is a quality floor,
not a cap — a beat that cannot open a segment that long is skipped,
never squeezed in.

**Honesty.** :func:`beat_grid` returns ``[]`` when nothing is
detected (steady tone, silence, undecodable file) — never a fake
grid. :func:`cut_to_beats` raises :class:`MediaEditError` on that
grid by default; the caller must explicitly opt into
``on_no_beats="even"`` for evenly-spaced fallback cuts, and the
fallback is recorded in the returned report.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ...media_edit.videos import MediaEditError
from .audio import detect_onsets
from .failures import record_failure
from .render import assemble_segments, plan_from_cut_points
from .timeline import Clip, Transition
from .transitions import is_overlap, validate_transition

__all__ = [
    "beat_grid",
    "snap_to_beat",
    "plan_beat_cuts",
    "beat_cut_segments",
    "cut_to_beats",
    "DEFAULT_MIN_SEGMENT_S",
    "DEFAULT_TRANSITION_DURATION_S",
    "DEFAULT_METHOD",
]

#: Shortest segment a kept beat may open (s). Beats closer than
#: this to the previous kept beat (or to an edge) are skipped.
DEFAULT_MIN_SEGMENT_S = 0.5

#: Default overlap-transition length (s) for beat cuts — the fast
#: CapCut-style crossfade. Measured-good at 0.10–0.15 s; 0.25 s
#: passes at the bar; 0.50 s is unmeasurable (see module docstring).
DEFAULT_TRANSITION_DURATION_S = 0.15

#: Default grid measurement: fine spectral-flux onsets (~12 ms grid).
#: ``"envelope"`` is the coarser 0.1 s RMS peak-pick.
DEFAULT_METHOD = "onsets"

#: Beat-grid methods :func:`beat_grid` understands.
BEAT_GRID_METHODS = ("onsets", "envelope")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _env_max_segments() -> int | None:
    """``NM_BEAT_CUT_MAX_SEGMENTS``: 0 (or unset) = unlimited."""
    try:
        value = int(os.environ.get("NM_BEAT_CUT_MAX_SEGMENTS", "") or 0)
    except (TypeError, ValueError):
        return None
    return None if value <= 0 else value


def _default_min_segment_s() -> float:
    return max(0.0, _env_float("NM_BEAT_CUT_MIN_SEGMENT_S",
                               DEFAULT_MIN_SEGMENT_S))


def _default_transition_duration_s() -> float:
    return max(0.0, _env_float("NM_BEAT_CUT_TRANSITION_S",
                               DEFAULT_TRANSITION_DURATION_S))


def _default_method() -> str:
    method = str(os.environ.get("NM_BEAT_CUT_METHOD", "")
                 or DEFAULT_METHOD).strip().lower()
    return method if method in BEAT_GRID_METHODS else DEFAULT_METHOD


def beat_grid(audio_path: str | os.PathLike[str], *,
              method: str | None = None,
              min_gap_s: float = 0.15) -> list[float]:
    """Beat/onset times measured from an audio file.

    ``method="onsets"`` (default): spectral-flux onsets from
    :func:`audio.detect_onsets` — the fine grid (~12 ms). ``"envelope"``:
    :class:`TimingDept.beat_times` peak-pick over the 0.1 s RMS
    envelope — the coarser grid the lyric pipeline already used.
    Returns ``[]`` when nothing is detected or the file cannot be
    decoded — the caller treats that as "no grid measured", never as
    a silent beat grid.
    """
    method = (str(method or _default_method()).strip().lower()
              or DEFAULT_METHOD)
    if method not in BEAT_GRID_METHODS:
        raise MediaEditError(
            f"unknown beat-grid method {method!r}; use: "
            f"{list(BEAT_GRID_METHODS)}")
    path = str(audio_path)
    if not Path(path).is_file():
        return []
    if method == "envelope":
        from ...music.lyric_video.timing import TimingDept

        envelope, _dur = TimingDept.amplitude_envelope(path)
        return TimingDept.beat_times(envelope)
    return [float(t) for t in detect_onsets(path, min_gap_s=min_gap_s)]


def snap_to_beat(t: float, beats: list[float], *,
                 tolerance_s: float = 0.15) -> tuple[float, bool]:
    """Snap ``t`` to the nearest beat within ``tolerance_s``.

    Returns ``(time, snapped)`` — the original ``t`` and ``False``
    when no beat is close enough, so an arbitrary cut time (chapter
    mark, silence gap) stays where it was instead of jumping to a
    distant beat.
    """
    t = float(t)
    beats = sorted(float(b) for b in (beats or []))
    if not beats:
        return t, False
    nearest = min(beats, key=lambda b: abs(b - t))
    if abs(nearest - t) <= float(tolerance_s):
        return nearest, True
    return t, False


def plan_beat_cuts(beats: list[float], *, duration_s: float,
                   min_segment_s: float | None = None,
                   max_segments: int | None = None,
                   every: int = 1,
                   transition_duration_s: float | None = None
                   ) -> list[float]:
    """Nominal cut points that put each cut's visual change on a beat.

    Returns ``[0.0, S_1, …, S_n, duration_s + n·td]`` where ``td`` is
    ``transition_duration_s`` and ``S_k = beat_k + k·td``: with an
    overlap transition the blend occupies ``[boundary - td,
    boundary]`` in output time and the picture has fully changed at
    the blend end, so the nominal boundary sits ``k·td`` *after* its
    beat to cancel the fold's ``-k·td`` drift (see module docstring).
    For a hard cut (``td = 0``) the nominal boundary is the beat.

    Beat choice, in order: keep every ``every``-th beat of the raw
    grid (``every=1`` = all beats — cut on every beat; ``every=2`` =
    every other beat, the downbeat feel); drop beats that cannot
    open a segment of at least ``min_segment_s`` (too close to the
    previous kept beat, to 0, or to the end); cap the segment count
    at ``max_segments`` (``None`` = unlimited, the default).
    Raises :class:`MediaEditError` when no beat survives — a program
    with no cut is not a beat cut.
    """
    duration = float(duration_s)
    if duration <= 0:
        raise MediaEditError("plan_beat_cuts needs duration_s > 0")
    min_seg = (_default_min_segment_s() if min_segment_s is None
               else max(0.0, float(min_segment_s)))
    td = (_default_transition_duration_s()
          if transition_duration_s is None
          else max(0.0, float(transition_duration_s)))
    every = int(every)
    if every < 1:
        raise MediaEditError(f"plan_beat_cuts needs every >= 1, got {every}")
    if max_segments is None:
        max_segments = _env_max_segments()
    if max_segments is not None and int(max_segments) < 2:
        raise MediaEditError(
            f"plan_beat_cuts needs max_segments >= 2 (a cut needs two "
            f"segments), got {max_segments}")
    raw = sorted(float(b) for b in (beats or []))
    stepped = raw[::every] if every > 1 else raw
    kept: list[float] = []
    last = 0.0
    for beat in stepped:
        if beat < min_seg:
            continue  # too close to the start to open a segment
        if beat > duration - min_seg:
            continue  # too close to the end to leave a tail segment
        if beat - last < min_seg:
            continue  # too close to the previous kept beat
        kept.append(round(beat, 3))
        last = beat
    if max_segments is not None:
        kept = kept[:int(max_segments) - 1]
    if not kept:
        raise MediaEditError(
            f"no usable beats in {len(raw)} measured beats over "
            f"{duration:.2f} s (min_segment_s={min_seg}) — nothing "
            f"to cut to")
    n = len(kept)
    points = [0.0]
    points.extend(round(beat + k * td, 3)
                  for k, beat in enumerate(kept))
    points.append(round(duration + n * td, 3))
    return points


def beat_cut_segments(n_clips: int, beats: list[float], *,
                      duration_s: float, fps: int = 30,
                      min_segment_s: float | None = None,
                      max_segments: int | None = None,
                      every: int = 1,
                      transition_duration_s: float | None = None
                      ) -> list[tuple[int, float]]:
    """Round-robin ``[(clip_idx, play_seconds), …]`` over a beat grid.

    :func:`plan_beat_cuts` for the cut points, then
    :func:`render.plan_from_cut_points` for the frame-quantized plan
    (segment durations are exact frame differences, so the plan total
    is the frame sum exactly). Clips cycle in order; a clip reused
    past its length wraps, as the assembler documents.
    """
    if int(n_clips) < 1:
        raise MediaEditError("beat_cut_segments needs at least one clip")
    points = plan_beat_cuts(beats, duration_s=duration_s,
                            min_segment_s=min_segment_s,
                            max_segments=max_segments, every=every,
                            transition_duration_s=transition_duration_s)
    return plan_from_cut_points(int(n_clips), points, fps)


def cut_to_beats(clips: list[Clip], audio_path: str | os.PathLike[str],
                 *, duration_s: float | None = None,
                 out: str | os.PathLike[str] | None = None,
                 transition: str = "dissolve",
                 transition_duration_s: float | None = None,
                 method: str | None = None,
                 min_gap_s: float = 0.15,
                 min_segment_s: float | None = None,
                 max_segments: int | None = None,
                 every: int = 1,
                 on_no_beats: str = "raise",
                 fps: int = 30, width: int = 1080, height: int = 1920,
                 seed: int = 0, crf: int | None = None,
                 preset: str | None = None, profile: str | None = None,
                 keep_audio: bool = False,
                 suffix: str = "beatcut",
                 workdir: str | os.PathLike[str] | None = None,
                 progress_cb: Any = None) -> dict[str, Any]:
    """Cut ``clips`` to the beat grid measured from ``audio_path``.

    Measures the grid (:func:`beat_grid`), plans the cuts
    (:func:`plan_beat_cuts`), assembles
    (:func:`render.assemble_segments`) with one ``transition`` per
    boundary at ``transition_duration_s`` (default 0.15 s dissolve,
    ending on each beat). ``duration_s`` defaults to the audio's own
    duration. Returns the assemble report plus the beat-cut record:
    ``beat_grid_s`` (full measured grid), ``cut_beats_s`` (the beats
    the cuts land on), ``cut_points_s`` (nominal plan boundaries),
    ``segments`` (the frame-quantized plan), ``method``,
    ``transition``, ``transition_duration_s`` and ``fallback``
    (``None`` normally).

    ``on_no_beats``: ``"raise"`` (default) refuses honestly when no
    grid is measured; ``"even"`` falls back to evenly-spaced cuts
    (one segment per clip, round-robin) and records
    ``fallback="even"`` — the caller asked for it, so it is not
    silent.
    """
    if not clips:
        raise MediaEditError("cut_to_beats needs at least one clip")
    kind = validate_transition(transition)
    if on_no_beats not in ("raise", "even"):
        raise MediaEditError(
            f"on_no_beats must be 'raise' or 'even', got {on_no_beats!r}")
    # Only overlap transitions fold time away (xfade); a hard cut,
    # flash, dip or glitch_cut assembles on the concat path, so its
    # plan needs no td shift — passing one would stretch the program.
    if not is_overlap(kind):
        td = 0.0
    else:
        td = (_default_transition_duration_s()
              if transition_duration_s is None
              else max(0.0, float(transition_duration_s)))
    grid = beat_grid(audio_path, method=method, min_gap_s=min_gap_s)
    duration = duration_s
    if duration is None:
        from ...music.lyric_video.timing import TimingDept

        _env, duration = TimingDept.amplitude_envelope(str(audio_path))
        duration = float(duration or 0.0)
    duration = float(duration)
    if duration <= 0:
        raise MediaEditError(
            f"cut_to_beats needs a positive duration_s (audio "
            f"{audio_path!r} measured {duration:.2f} s)")
    fallback: str | None = None
    if not grid:
        if on_no_beats != "even":
            raise MediaEditError(
                f"no beats detected in {audio_path!r} — refusing to "
                f"cut to a beat grid that was not measured "
                f"(on_no_beats='even' opts into evenly-spaced cuts)")
        fallback = "even"
        n_seg = max(2, len(clips))
        grid = [round(duration * i / n_seg, 3)
                for i in range(1, n_seg)]
    envelope_grid: list[float] = []
    try:
        from ...music.lyric_video.timing import TimingDept

        env, _dur = TimingDept.amplitude_envelope(str(audio_path))
        envelope_grid = TimingDept.beat_times(env)
    except Exception as exc:  # noqa: BLE001 - beat grid falls back to even cuts
        record_failure("beat_cut.plan:envelope", exc)
        envelope_grid = []
    points = plan_beat_cuts(grid, duration_s=duration,
                            min_segment_s=min_segment_s,
                            max_segments=max_segments, every=every,
                            transition_duration_s=td)
    cut_beats = [round(p - k * td, 3) for k, p in enumerate(points[1:-1])]
    segments = plan_from_cut_points(len(clips), points, fps)
    n_boundaries = max(len(segments) - 1, 0)
    transitions = [Transition(kind=kind, duration=td)] * n_boundaries
    report = assemble_segments(
        list(clips), segments=segments, transitions=transitions,
        out=out, fps=fps, width=width, height=height, seed=seed,
        crf=crf, preset=preset, profile=profile, keep_audio=keep_audio,
        suffix=suffix, workdir=workdir, progress_cb=progress_cb)
    report.update({
        "beat_grid_s": [round(float(b), 3) for b in grid],
        "envelope_beat_grid_s": [round(float(b), 3)
                                 for b in envelope_grid],
        "cut_beats_s": cut_beats,
        "cut_points_s": [round(float(p), 3) for p in points],
        "segments_plan": [(int(ci), round(float(d), 3))
                          for ci, d in segments],
        "method": (str(method or _default_method()).strip().lower()
                   or DEFAULT_METHOD),
        "transition": kind,
        "transition_duration_s": td,
        "fallback": fallback,
        "rung": "edit_engine.beat_cut.cut_to_beats",
    })
    return report
