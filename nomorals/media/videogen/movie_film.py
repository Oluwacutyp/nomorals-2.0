"""The /movie path on the crafts: a real FilmProject timeline.

The flat HTML movie path rendered one whole-movie page and captured
it frame by frame. This director composes the same movie as a
FilmCraft timeline instead:

- one EffectCraft composition per scene, holding one ``html`` layer
  (the scene page from :func:`movie_scene_page`) with keyframed
  scale/position tracks for the camera — no viewBox math in the page;
- scenes as ``composition`` clips on the video track, joined by
  transitions cycling the film set;
- dialogue as words on the caption track (one caption clip per line);
- the title on the title track;
- a per-set look from the effects catalog (grade + raster effects)
  on every scene clip.

Render goes through :func:`film.render.render_project` (segments via
RenderQueue, audio mix with ducking + loudness normalisation), so a
long movie renders the same way as a short one. No video model
anywhere: characters are code, camera is math, voice is the
narration ladder.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image

from ..effects import list_effects
from ..effects.composition import Composition, Layer
from ..effects.keyframes import PropertyTrack
from ..effects.store import CompositionStore
from ..film.project import FilmProject
from ..film.render import render_project
from .codegen import (
    HtmlFrameSession,
    _contact_sheet,
    _open_frame_service,
)
from .movie_scenes import (
    _SLOT_PAD_S,
    _est_seconds,
    _validate_cast,
    _validate_scene,
    movie_scene_page,
)
from .narration import scene_narration, synthesize_narration
from .pipeline import VideogenError, VideoResult

#: Per-set look: film grade + catalog effects. Every effect name is
#: validated against ``list_effects()`` at build time — a look that
#: names an effect that does not exist is a build error, never a
#: silent skip.
SCENE_LOOKS: dict[str, dict[str, Any]] = {
    "park": {
        "grade": {"lift": 0.0, "gamma": 1.0, "gain": 1.02,
                  "saturation": 1.08},
        "effects": [{"name": "vignette", "params": {"strength": 0.3}}],
    },
    "room": {
        "grade": {"lift": 0.02, "gamma": 0.98, "gain": 1.0,
                  "saturation": 0.95},
        "effects": [{"name": "brightness", "params": {"amount": 1.03}}],
    },
}

#: Scene joins cycle the film transition set, in order.
TRANSITION_CYCLE = ("cross_dissolve", "wipe", "dip_to_black")
TRANSITION_DURATION = 0.5
#: Title lead — the title card is visible ONLY this long, at the
#: open, while the first scene's characters walk in. The first
#: dialogue window starts exactly when the lead ends, so the title
#: is gone before anyone speaks.
TITLE_LEAD = 1.5
_TITLE_FONT_SIZE = 64

#: The scene page's coordinate space (its SVG viewBox) — camera boxes
#: are named in these coords whatever the render size is.
_PAGE_W, _PAGE_H = 1280.0, 720.0


def _normalize_camera_keys(keys: Any, width: int, height: int
                           ) -> list[tuple[float, float, float, float,
                                            float]]:
    """Camera keys -> ``[(offset, x, y, w, h)]`` in page coords.

    Accepts movie_html's 5-tuples ``(offset, x, y, w, h)`` and dicts
    ``{"t"/"offset", "x", "y", "w", "h"}`` (``h`` defaults to the
    frame aspect). A bad box is an error, never a skipped key.
    """
    out: list[tuple[float, float, float, float, float]] = []
    for key in keys or []:
        if isinstance(key, dict):
            off = float(key.get("t", key.get("offset", 0.0)))
            x = float(key.get("x", 0.0))
            y = float(key.get("y", 0.0))
            w = float(key.get("w", _PAGE_W))
            h = float(key.get("h", w * height / width))
        else:
            off, x, y, w, h = (float(v) for v in key)
        if off < 0:
            raise ValueError(
                f"movie camera key needs offset >= 0 — got {key!r}")
        if w <= 0 or h <= 0:
            raise ValueError(
                f"movie camera box needs positive size — got {key!r}")
        out.append((off, x, y, w, h))
    out.sort(key=lambda k: k[0])
    return out


def _camera_tracks(scene: dict[str, Any], width: int, height: int
                   ) -> dict[str, PropertyTrack]:
    """Scene camera keys -> keyframed scale/position tracks.

    The page is a 1280x720 drawing; the layer bitmap is the page at
    canvas size. A camera box (x, y, w, h) in page coords fills the
    canvas at scale 1280/w, offset (-x*W/w, -y*H/h). Eased
    quad-in-out — the track must match the flat path's baked camera
    exactly, and the flat path bakes the AniCraft camera layer with
    quad-in-out (movie_animation.build_camera_table), which is the
    identical quadratic curve as the edit engine's ease_in_out. A
    scene with no keys, or no key at t=0, opens wide.
    """
    keys = _normalize_camera_keys(scene.get("camera") or [], width, height)
    if not keys or keys[0][0] > 0:
        keys = [(0.0, 0.0, 0.0, _PAGE_W, _PAGE_H)] + keys
    tracks = {name: PropertyTrack(name)
              for name in ("scale", "position_x", "position_y")}
    for (off, x, y, w, h) in keys:
        tracks["scale"].add(off, _PAGE_W / w, "ease_in_out")
        tracks["position_x"].add(off, -x * width / w, "ease_in_out")
        tracks["position_y"].add(off, -y * height / h, "ease_in_out")
    return tracks


def _scene_effects(scene: dict[str, Any], set_name: str
                   ) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """A scene's look: the set's grade + catalog effects.

    A scene may carry its own ``effects`` list (the library surface)
    — it replaces the set's effects, and every name is validated
    against the catalog. An unknown effect is an error naming it.
    """
    look = SCENE_LOOKS.get(set_name)
    if look is None:
        raise ValueError(
            f"movie set {set_name!r} has no look — known sets: "
            f"{', '.join(SCENE_LOOKS)}")
    known = set(list_effects())
    effects = scene.get("effects")
    if effects is None:
        effects = look["effects"]
    checked: list[dict[str, Any]] = []
    for eff in effects:
        name = str((eff or {}).get("name", ""))
        if name not in known:
            raise ValueError(
                f"movie effect {name!r} is not in the catalog — "
                f"known: {', '.join(sorted(known))}")
        checked.append({"name": name,
                        "params": dict((eff or {}).get("params") or {})})
    grade = dict(look["grade"])
    return grade, checked


def _movie_slot(scenes: list[dict[str, Any]], names: list[str]) -> float:
    """The movie-wide line slot — the slowest line sizes every line,
    exactly like the flat path, so dialogue windows match."""
    ests = [_est_seconds(line["text"])
            for s in scenes for line in _validate_scene(s, names)]
    if not ests:
        raise ValueError("movie needs at least one dialogue line")
    return max(ests) + _SLOT_PAD_S


def build_movie_project(title: str, characters: list[dict[str, Any]],
                        scenes: list[dict[str, Any]], *,
                        width: int = 1280, height: int = 720,
                        fps: float = 24.0, slot: float | None = None,
                        captions: bool = True) -> dict[str, Any]:
    """Compose a movie as a FilmProject + one composition per scene.

    Returns the build record — ``{"project", "compositions",
    "dialogue", "duration", "slot", "transitions", "effects"}`` —
    where ``compositions`` is keyed by clip source name
    (``"scene-0"`` …), ``dialogue`` carries every line with its
    movie-wide window, and ``transitions``/``effects`` name what the
    timeline actually uses. Raises :class:`ValueError` naming the
    problem for a bad title, cast, scene, camera key, or effect.
    """
    head = (title or "").strip()
    if not head:
        raise ValueError("movie needs a non-empty title")
    if width <= 0 or height <= 0:
        raise ValueError(
            f"movie needs a positive size, got {(width, height)}")
    if fps <= 0:
        raise ValueError(f"movie needs fps > 0, got {fps}")
    names = _validate_cast(characters)
    if not scenes:
        raise ValueError("movie needs at least one scene")
    slot = float(slot) if slot is not None else _movie_slot(scenes, names)
    if slot <= 0:
        raise ValueError(f"movie needs a positive slot — {slot}")

    project = FilmProject(head, width=int(width), height=int(height),
                          fps=float(fps))
    scenes_track = project.add_track("composition", "Scenes")
    titles_track = project.add_track("title", "Titles")
    dialogue_track = (project.add_track("caption", "Dialogue")
                      if captions else None)
    compositions: dict[str, Composition] = {}
    dialogue: list[dict[str, Any]] = []
    at = 0.0
    scene_clips = []
    for j, scene in enumerate(scenes):
        page = movie_scene_page(head, characters, scene, slot=slot,
                                lead=TITLE_LEAD if j == 0 else 0.0)
        comp = Composition(int(width), int(height), fps=float(fps),
                           duration=float(page["duration"]))
        comp.add_layer(Layer(
            kind="html", html=page["html"], html_seek="__devon_seek",
            size=(int(width), int(height)),
            transform=_camera_tracks(scene, int(width), int(height))))
        name = f"scene-{j}"
        compositions[name] = comp
        set_name = str(scene.get("set"))
        grade, effects = _scene_effects(scene, set_name)
        clip = project.add_clip(
            scenes_track, name, at=at, duration=float(page["duration"]),
            kind="composition", grade=grade, effects=effects,
            name=f"{name} ({set_name})")
        scene_clips.append(clip)
        for line in page["dialogue"]:
            dialogue.append({**line, "start": at + line["start"],
                             "end": at + line["end"],
                             "set": set_name})
        project.add_marker(at, f"scene {j + 1}: {set_name}")
        at += float(page["duration"])
    total = at
    for j in range(len(scene_clips) - 1):
        project.add_transition(
            scene_clips[j].id, scene_clips[j + 1].id,
            TRANSITION_CYCLE[j % len(TRANSITION_CYCLE)],
            TRANSITION_DURATION, align="center")
    project.add_title(titles_track, head, at=0.0,
                      duration=min(TITLE_LEAD, total),
                      font_size=_TITLE_FONT_SIZE)
    if dialogue_track is not None:
        for i, line in enumerate(dialogue):
            words = [{"text": w, "start": line["start"],
                      "end": line["end"]}
                     for w in f"{line['speaker']}: {line['text']}".split()]
            project.add_clip(dialogue_track, "", at=line["start"],
                             duration=line["end"] - line["start"],
                             kind="caption", words=words,
                             name=f"line-{i}")
    project.set_ducking(enabled=True, duck_gain=0.25)
    return {
        "project": project,
        "compositions": compositions,
        "dialogue": dialogue,
        "duration": float(total),
        "slot": float(slot),
        "transitions": [tr.kind for tr in project.transitions],
        "effects": {name: [e["name"] for e in clip.effects]
                    for name, clip in zip(compositions, scene_clips,
                                         strict=True)},
    }


def _contact_sheet_from_mp4(mp4: Path, out: Path, *, fps: float = 12.0
                            ) -> Path:
    """Five sampled frames of the rendered MP4 as one QC strip.

    Frames are picked by INDEX (like the flat path's contact sheet:
    frame ``min(n-1, int(frac*n))``), never by seeking to the
    duration — the last video frame sits a frame before the end, and
    seeking to the end yields no frame at all.
    """
    from ..motion_studio._core import ffmpeg_path

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=nb_frames,r_frame_rate",
         "-of", "json", str(mp4)],
        capture_output=True, text=True, timeout=60)
    try:
        info = json.loads(probe.stdout or "{}")
        stream = (info.get("streams") or [{}])[0]
        n_frames = int(stream.get("nb_frames") or 0)
        num, _, den = str(stream.get("r_frame_rate")
                          or "12/1").partition("/")
        rate = float(num) / float(den or 1)
    except (ValueError, IndexError, ZeroDivisionError):
        n_frames, rate = 0, float(fps)
    if n_frames <= 0:
        raise VideogenError(
            f"movie contact sheet failed: no video frames in {mp4}")
    sampled: dict[int, Image.Image] = {}
    for i, frac in enumerate((0.0, 0.25, 0.5, 0.75, 1.0)):
        idx = min(n_frames - 1, int(frac * n_frames))
        t = idx / rate
        frame_path = out.parent / f".contact-frame-{i}.png"
        # Full precision on the seek: a 3-decimal rounding once
        # pushed 8.916667 up to 8.917, past the last frame, and
        # ffmpeg exited 0 with an empty output.
        proc = subprocess.run(
            [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
             "-ss", f"{t:.6f}", "-i", str(mp4), "-frames:v", "1",
             str(frame_path)],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not frame_path.is_file():
            raise VideogenError(
                "movie contact sheet failed at "
                f"t={t:.3f}s: {(proc.stderr or '').strip() or 'no frame'}")
        sampled[i] = Image.open(frame_path).convert("RGB")
        frame_path.unlink(missing_ok=True)
    return _contact_sheet(sampled, out)


def render_movie_film(title: str, characters: list[dict[str, Any]],
                      scenes: list[dict[str, Any]], *,
                      out: str | os.PathLike | None = None,
                      workdir: str | os.PathLike | None = None,
                      size: tuple[int, int] = (640, 360),
                      fps: float = 12.0,
                      narrate: bool = True,
                      captions: bool = True,
                      tts_fn: Any | None = None,
                      browser_session_factory: Any | None = None,
                      profile: str = "workstation") -> VideoResult:
    """Render a movie through the crafts: build the timeline, speak
    it, render it through :func:`film.render.render_project`.

    The narration rung may grow the timeline to fit the voice — when
    it does, the project is rebuilt with the grown slot, so the
    picture stretches to the voice instead of freezing on the last
    frame. Raises :class:`VideogenError` naming the cause for a bad
    script or a failed render — never a silent short file.
    """
    from .codegen import _default_out

    out_path = Path(out) if out is not None else _default_out()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = int(size[0]), int(size[1])
    try:
        build = build_movie_project(title, characters, scenes,
                                    width=width, height=height, fps=fps,
                                    captions=captions)
    except ValueError as exc:
        raise VideogenError(f"movie: {exc}") from exc
    narration: dict[str, Any] = {"status": "off", "backend": "",
                                 "segments": 0, "audio": "", "reason": ""}
    audio: str | None = None
    narration_segments: list[tuple[float, float]] = []
    if narrate:
        segments = scene_narration(
            {"dialogue": build["dialogue"], "duration": build["duration"]},
            duration=build["duration"])
        if not segments:
            narration = {"status": "missing", "backend": "",
                         "segments": 0, "audio": "",
                         "reason": ("nothing to narrate — the movie "
                                    "carries no speakable text")}
        else:
            synth = synthesize_narration(
                segments, duration=build["duration"],
                out_dir=str(out_path.parent),
                name=out_path.stem + ".narration.wav", tts_fn=tts_fn)
            if synth.get("ok"):
                audio = str(synth["path"])
                narration_segments = [
                    (float(s["spoken_start"]), float(s["spoken_end"]))
                    for s in synth.get("segments") or []]
                narration = {"status": "spoken",
                             "backend": str(synth.get("backend") or ""),
                             "segments": len(narration_segments),
                             "audio": audio, "reason": ""}
                final = float(synth["duration"])
                if final > build["duration"] + 1e-6:
                    # The voice outgrew the picture: rebuild with the
                    # grown slot — the voice starts at i*slot' and the
                    # picture's windows move with it. The title lead
                    # is not dialogue time, so it stays out of the
                    # slot math.
                    n_lines = len(build["dialogue"])
                    try:
                        build = build_movie_project(
                            title, characters, scenes,
                            width=width, height=height, fps=fps,
                            slot=(final - TITLE_LEAD) / n_lines,
                            captions=captions)
                    except ValueError as exc:
                        raise VideogenError(f"movie: {exc}") from exc
            else:
                narration = {"status": "missing", "backend": "",
                             "segments": 0, "audio": "",
                             "reason": str(synth.get("reason") or
                                           "narration failed")}
    work = Path(workdir) if workdir is not None else (
        out_path.parent / (out_path.stem + ".film"))
    # A movie render is one-shot: start from a clean workdir. The
    # film RenderQueue resumes "done" segments from its persisted
    # state, so re-rendering into a workdir that already holds a
    # previous project's parts would silently serve its frames —
    # found by the prove, whose second run showed the first run's
    # camera keys. Production out paths are timestamped (fresh
    # workdirs anyway); this makes re-renders to one path correct
    # too.
    if work.exists():
        import shutil

        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    store = CompositionStore(work / "compositions")
    for name, comp in build["compositions"].items():
        store.save(name, comp)
    service = _open_frame_service(browser_session_factory)
    session = HtmlFrameSession(service, size=(width, height),
                               workdir=work)
    try:
        report = render_project(
            build["project"], out_path, workdir=work,
            narration_wav=audio, narration_segments=narration_segments,
            profile=profile, comp_store=store,
            html_frame=session.frame)
    finally:
        session.close()
    if not report.get("ok"):
        raise VideogenError(
            f"movie render failed: {report.get('error') or 'unknown'}")
    caption_record: dict[str, Any]
    if captions:
        # The film render already exported the caption track's SRT
        # beside the MP4 (report["srt"]) — but it groups the track's
        # words, and a movie's words share one window per line, so
        # that grouping degenerates to one cue per word. Rewrite the
        # sidecar as one cue per dialogue line with the line's exact
        # window: that is what the track actually says.
        from .captions import _srt_ts

        srt_text = "\n".join(
            f"{i}\n{_srt_ts(line['start'])} --> "
            f"{_srt_ts(line['end'])}\n"
            f"{line['speaker']}: {line['text']}\n"
            for i, line in enumerate(build["dialogue"], start=1))
        srt_path = Path(str(report.get("srt") or ""))
        srt_path.write_text(srt_text, encoding="utf-8")
        caption_record = {"status": "film",
                          "words": sum(len(line["text"].split()) + 1
                                       for line in build["dialogue"]),
                          "srt": str(srt_path), "reason": ""}
    else:
        caption_record = {"status": "off", "words": [],
                          "reason": "captions disabled"}
    sheet = _contact_sheet_from_mp4(out_path, out_path, fps=fps)
    n_scenes = len(build["compositions"])
    note = (f"film-timeline movie: {n_scenes} scene(s) on the "
            f"FilmProject timeline, transitions "
            f"{', '.join(build['transitions']) or 'none'}, per-scene "
            f"grade + effects "
            f"{', '.join(sorted({e for effs in build['effects'].values() for e in effs}))}, "
            f"dialogue on the caption track — no model, code only; "
            f"contact sheet: {sheet}\n"
            f"   narration: "
            f"{'spoken by ' + narration['backend'] if narration['status'] == 'spoken' else ('silent — ' + (narration.get('reason') or 'no voice') if narration['status'] == 'missing' else 'silent (--silent)')}\n"
            f"   captions: {caption_record['status']}"
            + (f" (SRT: {caption_record['srt']})"
               if caption_record.get("srt") else ""))
    meta: dict[str, Any] = {
        "source": "film",
        "kind": "movie",
        "film": report,
        "frames": int(round(float(report.get("duration", 0.0))
                            * float(report.get("fps", fps)))),
        "fps": float(fps),
        "duration": float(report.get("duration", build["duration"])),
        "contact_sheet": str(sheet),
        "narration": narration,
        "captions": caption_record,
        "transitions": build["transitions"],
        "effects": build["effects"],
        "scenes": n_scenes,
    }
    return VideoResult(path=str(out_path), engine="film", routed="code",
                       note=note, prompt=str(title), meta=meta)
