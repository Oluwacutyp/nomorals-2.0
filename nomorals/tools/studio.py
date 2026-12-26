"""Builtin tools for Devon Studio — the real editing studio.

Wires automation (silence/scene/reframe/batch), keyframes, pro color
(LUTs/curves/wheels/auto-grade/shot-match), and the edit engine into
the spine so the brain reaches them from plain language:
"cut the silences out of this video", "reframe this for TikTok",
"grade this like that reference", "add a punch-zoom here".

Native-first: ffmpeg/OpenCV do the work. No fake edits, ever.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.policy import Capability

_log = get_logger(__name__)

STUDIO_DIR = "studio"


def _out_dir(context: Any, kind: str) -> Path:
    base = Path(getattr(context, "workspace", None) or ".")
    d = base / STUDIO_DIR / kind
    d.mkdir(parents=True, exist_ok=True)
    return d



# ── shared validation + run helper (Wave 175) ─────────────────────
# Brain tools and studio_query drive this one helper over the same
# media organs — no second engine. Validation runs before any file
# or ffmpeg touch: garbage direction/aspect/strength/threshold,
# non-finite or out-of-range numerics, unknown look/effect/
# template/op/easing and path-escaping out_names are refused with a
# named reason instead of being silently reinterpreted downstream.

_BATCH_OPS = ("cut_silences", "auto_reframe", "detect_scenes")
_SEGMENTATION = ("auto", "tracked", "per-frame")


def _num(p: dict, name: str) -> float | None:
    v = p.get(name)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(float(v)) else None


def _check_num(p, name, lo=None, hi=None, *, lo_open=False):
    v = _num(p, name)
    if v is None:
        return f"{name} must be a finite number"
    if lo is not None and (v <= lo if lo_open else v < lo):
        return f"{name} must be {'>' if lo_open else '>='} {lo:g}"
    if hi is not None and v > hi:
        return f"{name} must be <= {hi:g}"
    return None


def _check_aspect(aspect: Any) -> str | None:
    if not isinstance(aspect, str):
        return "aspect must be a string like '9:16'"
    parts = aspect.strip().split(":")
    if len(parts) != 2:
        return f"bad aspect {aspect!r}, use W:H"
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError:
        return f"bad aspect {aspect!r}, use W:H"
    if w <= 0 or h <= 0:
        return f"bad aspect {aspect!r}, W and H must be positive"
    return None


def _check_curves(p) -> str | None:
    given = False
    for ch in ("master", "red", "green", "blue"):
        spec = p.get(ch) or ""
        if not isinstance(spec, str):
            return f"{ch} curve must be a string"
        if not spec.strip():
            continue
        given = True
        pts = spec.split()
        if len(pts) < 2:
            return f"{ch} curve needs at least two points"
        for tok in pts:
            xy = tok.split("/")
            if len(xy) != 2:
                return f"bad curve point {tok!r} in {ch}"
            try:
                x, y = float(xy[0]), float(xy[1])
            except ValueError:
                return f"bad curve point {tok!r} in {ch}"
            if not (math.isfinite(x) and math.isfinite(y)
                    and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                return f"curve point {tok!r} in {ch} outside 0..1"
    return None if given else "no curves given"


def _check_out_name(p) -> str | None:
    name = p.get("out_name") or ""
    if not isinstance(name, str):
        return "out_name must be a string"
    if name and ("/" in name or "\\" in name or name in (".", "..")):
        return "out_name must be a plain file name, no directories"
    return None


def _validate_studio(action: str, p: dict) -> str | None:
    """Named refusal or None; pure — touches no file, runs no ffmpeg."""
    def need_path(field="path"):
        v = p.get(field)
        return None if isinstance(v, str) and v.strip() \
            else f"{action} needs {field}="

    if action == "cut_silences":
        return (need_path() or _check_num(p, "noise_db", hi=0.0)
                or _check_num(p, "min_duration", 0.0, lo_open=True)
                or _check_num(p, "padding", 0.0))
    if action in ("detect_scenes", "split_scenes"):
        return (need_path() or _check_num(p, "threshold", 0.0, 1.0)
                or _check_num(p, "min_length", 0.0, lo_open=True))
    if action == "reframe":
        return need_path() or _check_aspect(p.get("aspect", "9:16"))
    if action == "remove_background":
        seg = str(p.get("segmentation") or "auto").strip().lower()
        if seg not in _SEGMENTATION:
            return (f"segmentation must be one of "
                    f"{', '.join(_SEGMENTATION)}")
        for f in ("background", "image", "tier"):
            if p.get(f) is not None and not isinstance(p[f], str):
                return f"{f} must be a string"
        return need_path()
    if action in ("rough_cut", "auto_grade"):
        return need_path()
    if action == "batch":
        paths = p.get("paths")
        if (not isinstance(paths, list) or not paths
                or any(not isinstance(x, str) or not x.strip()
                       for x in paths)):
            return "batch needs a non-empty paths list"
        if p.get("op") not in _BATCH_OPS:
            return (f"unknown batch op {p.get('op')!r}; pick from "
                    f"{list(_BATCH_OPS)}")
        if p.get("op") == "auto_reframe":
            return _check_aspect(p.get("aspect", "9:16"))
        return None
    if action == "grade_lut":
        return (need_path() or need_path("lut")
                or _check_num(p, "strength", 0.0, 1.0))
    if action == "grade_curves":
        return need_path() or _check_curves(p)
    if action == "grade_wheels":
        for ch in ("lift_r", "lift_g", "lift_b"):
            err = _check_num(p, ch)
            if err:
                return err
        for ch in ("gamma_r", "gamma_g", "gamma_b"):
            err = _check_num(p, ch, 0.0, lo_open=True)
            if err:
                return err
        for ch in ("gain_r", "gain_g", "gain_b"):
            err = _check_num(p, ch, 0.0)
            if err:
                return err
        return need_path()
    if action == "match_shot":
        return need_path() or need_path("reference")
    if action == "look":
        from ..media.studio_color import list_looks
        if p.get("look") not in list_looks():
            return f"unknown look; pick from {list_looks()}"
        return need_path()
    if action == "scopes":
        return need_path() or _check_num(p, "at", 0.0)
    if action == "keyframe":
        from ..media.edit_engine.keyframes import list_easings
        for f in ("clip_id", "effect", "param"):
            if not isinstance(p.get(f), str) or not p[f].strip():
                return f"keyframe needs {f}="
        if p.get("easing", "smooth") not in list_easings():
            return (f"unknown easing {p.get('easing')!r}; pick from "
                    f"{list_easings()}")
        keys = p.get("keys")
        if not isinstance(keys, list) or not keys:
            return "keyframe needs a non-empty keys list"
        for k in keys:
            if not isinstance(k, str) or k.count(":") != 1:
                return f"bad key {k!r}; use 'time:value'"
            t, v = k.split(":")
            try:
                t, v = float(t), float(v)
            except ValueError:
                return f"bad key {k!r}; use 'time:value'"
            if not (math.isfinite(t) and math.isfinite(v)) or t < 0:
                return f"bad key {k!r}; time >= 0, finite value"
        return None
    if action == "fade":
        if p.get("direction", "in") not in ("in", "out"):
            return "direction must be 'in' or 'out'"
        if not isinstance(p.get("clip_id"), str) or not p["clip_id"].strip():
            return "fade needs clip_id="
        return (_check_num(p, "start", 0.0)
                or _check_num(p, "duration", 0.0, lo_open=True))
    if action == "zoom_ramp":
        if not isinstance(p.get("clip_id"), str) or not p["clip_id"].strip():
            return "zoom_ramp needs clip_id="
        err = (_check_num(p, "start", 0.0)
               or _check_num(p, "end", 0.0, lo_open=True)
               or _check_num(p, "z0", 0.0, lo_open=True)
               or _check_num(p, "z1", 0.0, lo_open=True))
        if err:
            return err
        if float(p["end"]) <= float(p["start"]):
            return "zoom_ramp end must be after start"
        return None
    if action == "effect_properties":
        if p.get("effect") is not None and not isinstance(p["effect"], str):
            return "effect must be a string"
        return None
    if action == "formats":
        if p.get("format") is not None and not isinstance(p["format"], str):
            return "format must be a string"
        return None
    if action == "timeline_new":
        if p.get("name") is not None and not isinstance(p["name"], str):
            return "name must be a string"
        return None
    if action == "render_timeline":
        if not isinstance(p.get("timeline"), dict) or not p["timeline"]:
            return "render_timeline needs a timeline object"
        return _check_out_name(p)
    if action == "apply_effect":
        from ..media.edit_engine.effects import list_effects
        if p.get("effect") not in list_effects():
            return (f"unknown effect {p.get('effect')!r}; use: "
                    f"{list_effects()}")
        if p.get("params") is not None and not isinstance(p["params"], dict):
            return "params must be an object"
        return need_path() or _check_out_name(p)
    if action == "edit_template":
        name = str(p.get("template") or "").strip()
        if not name:
            return None  # list mode
        from ..media.edit_engine.templates import list_templates
        names = [t["name"] for t in list_templates()]
        if name not in names:
            return f"unknown edit template {name!r}; use: {names}"
        paths = p.get("paths")
        if (not isinstance(paths, list) or not paths
                or any(not isinstance(x, str) or not x.strip()
                       for x in paths)):
            return "studio_edit_template needs clip paths"
        err = _check_num(p, "still_duration", 0.0, lo_open=True)
        if err:
            return err
        beats = p.get("beats")
        if beats is not None:
            if not isinstance(beats, list) or any(
                    isinstance(b, bool)
                    or not isinstance(b, (int, float))
                    or not math.isfinite(float(b)) or float(b) < 0
                    for b in beats):
                return "beats must be finite numbers >= 0"
        words = p.get("words")
        if words is not None:
            if not isinstance(words, list) or any(
                    not isinstance(w, dict) for w in words):
                return "words must be a list of objects"
            for w in words:
                for f in ("start", "end"):
                    if f in w and (isinstance(w[f], bool)
                                   or not isinstance(w[f], (int, float))
                                   or not math.isfinite(float(w[f]))
                                   or float(w[f]) < 0):
                        return f"word {f} must be a finite number >= 0"
        return _check_out_name(p)
    return f"unknown studio action {action!r}"


def _run_studio(context: Any, action: str, **p: Any) -> dict[str, Any]:
    """The one studio run path: validate, then drive the organ."""
    err = _validate_studio(action, p)
    if err:
        return {"ok": False, "reason": err}
    if action == "cut_silences":
        from ..media.studio_automation import cut_silences
        out = _out_dir(context, "automation") / (
            Path(p["path"]).stem + "_nosilence.mp4")
        return cut_silences(p["path"], out=str(out),
                            noise_db=p["noise_db"],
                            min_duration=p["min_duration"],
                            padding=p["padding"])
    if action == "detect_scenes":
        from ..media.studio_automation import detect_scenes
        scenes = detect_scenes(p["path"], threshold=p["threshold"],
                               min_length=p["min_length"])
        return {"ok": True, "scenes": [
            {"index": s.index, "start": s.start, "end": s.end,
             "duration": s.duration} for s in scenes]}
    if action == "split_scenes":
        from ..media.studio_automation import split_video_on_scenes
        return split_video_on_scenes(
            p["path"], out_dir=str(_out_dir(context, "scenes")),
            threshold=p["threshold"], min_length=p["min_length"])
    if action == "reframe":
        from ..media.studio_automation import auto_reframe
        aspect = p.get("aspect", "9:16")
        out = _out_dir(context, "reframed") / (
            Path(p["path"]).stem + f"_{aspect.replace(':', 'x')}.mp4")
        return auto_reframe(p["path"], out=str(out), aspect=aspect)
    if action == "remove_background":
        from ..media.edit_engine.render import render_timeline
        from ..media.edit_engine.timeline import Clip, Timeline, Track
        from ..media.edit_engine.video_four import remove_video_background
        from ..media_edit.videos import video_probe
        path = p["path"]
        if not Path(path).exists():
            from ..media_edit.images import MediaEditError
            raise MediaEditError(f"no such video: {path}")
        info = video_probe(Path(path))
        clip = remove_video_background(
            Clip(path=str(path)), background=p.get("background", ""),
            background_image=p.get("image") or None,
            tier=p.get("tier", "auto"),
            segmentation=p.get("segmentation", "auto"))
        tl = Timeline(
            video=Track(clips=[clip]),
            width=int(info.get("width") or 0) or 1080,
            height=int(info.get("height") or 0) or 1080,
            fps=int(round(float(info.get("fps") or 30))))
        out = _out_dir(context, "renders") / (
            Path(path).stem + ".bg-removed.mp4")
        return render_timeline(tl, out=str(out), keep_clip_audio=True)
    if action == "rough_cut":
        from ..media.studio_automation import rough_cut
        out = _out_dir(context, "roughcuts") / (
            Path(p["path"]).stem + "_rough.mp4")
        return rough_cut(p["path"], out=str(out))
    if action == "batch":
        from ..media.studio_automation import batch_process
        kw: dict[str, Any] = ({"aspect": p.get("aspect", "9:16")}
                              if p["op"] == "auto_reframe" else {})
        return batch_process(p["paths"], op=p["op"],
                             out_dir=str(_out_dir(context, "batch")), **kw)
    if action == "grade_lut":
        from ..media.studio_color import apply_lut
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + "_graded.mp4")
        return apply_lut(p["path"], p["lut"], out=str(out),
                         strength=p["strength"])
    if action == "grade_curves":
        from ..media.studio_color import apply_curves
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + "_curves.mp4")
        return apply_curves(p["path"], master=p.get("master") or None,
                            red=p.get("red") or None,
                            green=p.get("green") or None,
                            blue=p.get("blue") or None, out=str(out))
    if action == "grade_wheels":
        from ..media.studio_color import color_wheels
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + "_wheels.mp4")
        return color_wheels(
            p["path"],
            lift=(p["lift_r"], p["lift_g"], p["lift_b"]),
            gamma=(p["gamma_r"], p["gamma_g"], p["gamma_b"]),
            gain=(p["gain_r"], p["gain_g"], p["gain_b"]),
            out=str(out))
    if action == "auto_grade":
        from ..media.studio_color import auto_grade
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + "_auto.mp4")
        return auto_grade(p["path"], out=str(out))
    if action == "match_shot":
        from ..media.studio_color import match_shot
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + "_matched.mp4")
        return match_shot(p["path"], p["reference"], out=str(out))
    if action == "look":
        from ..media.studio_color import apply_look
        out = _out_dir(context, "graded") / (
            Path(p["path"]).stem + f"_{p['look']}.mp4")
        return apply_look(p["path"], p["look"], out=str(out))
    if action == "scopes":
        from ..media.studio_color import scopes_for_media
        return scopes_for_media(p["path"], at=p["at"])
    if action == "keyframe":
        from ..media.edit_engine.keyframes import (
            KeyframeTrack, track_to_filter)
        track = KeyframeTrack(clip_id=p["clip_id"], effect=p["effect"],
                              param=p["param"])
        for k in p["keys"]:
            t, v = k.split(":")
            track.add(float(t), float(v),
                      easing=p.get("easing", "smooth"))
        return {"ok": True, "track": track.to_dict(),
                "timeline_keyframes": [track.to_dict()],
                "sample_filter": track_to_filter(track, "eq=brightness={v}"),
                "note": "timeline_keyframes rides a Timeline/Document "
                        "into render_timeline/render_document, which "
                        "apply the track in the render; sample_filter "
                        "stays as a template ({v} is the value)"}
    if action == "fade":
        from ..media.edit_engine.keyframes import fade_in, fade_out
        track = (fade_in(p["clip_id"], p["duration"])
                 if p.get("direction", "in") == "in"
                 else fade_out(p["clip_id"], p["start"], p["duration"]))
        return {"ok": True, "track": track.to_dict(),
                "timeline_keyframes": [track.to_dict()],
                "note": "timeline_keyframes rides a Timeline/Document "
                        "into the renderer, which applies the fade "
                        "as alpha over black in the assembly"}
    if action == "zoom_ramp":
        from ..media.edit_engine.keyframes import zoom_ramp
        track = zoom_ramp(p["clip_id"], p["start"], p["end"],
                          z0=p["z0"], z1=p["z1"])
        return {"ok": True, "track": track.to_dict(),
                "timeline_keyframes": [track.to_dict()],
                "note": "timeline_keyframes rides a Timeline/Document "
                        "into the renderer, which applies the ramp "
                        "as a per-frame zoom expression in the "
                        "assembly"}
    if action == "effect_properties":
        from ..media.edit_engine.effects import effect_properties
        data = effect_properties()
        effect = p.get("effect") or ""
        if effect:
            name = effect.strip().lower()
            for section in ("effects", "keyframe_targets"):
                if name in data[section]:
                    return {"ok": True, "effect": name,
                            section: data[section][name]}
            if name in data["deferred"]:
                return {"ok": True, "effect": name,
                        "deferred": data["deferred"][name]}
            return {"ok": False,
                    "reason": f"unknown effect {effect!r}; use: "
                              f"{sorted(data['effects'])}"}
        return {"ok": True, **data}
    if action == "formats":
        from ..media.edit_engine.formats import (
            FormatError, formats_data, resolve_format)
        if p.get("format"):
            try:
                resolved = resolve_format(p["format"])
            except FormatError as exc:
                return {"ok": False, "reason": str(exc)}
            return {"ok": True, "format": resolved.to_dict()}
        return {"ok": True, **formats_data()}
    if action == "timeline_new":
        from ..media.edit_engine.timeline import Timeline, Track
        tl = Timeline(video=Track(kind="video"), text_layers=[],
                      audio_mix=None)
        d = tl.to_dict()
        d["name"] = p.get("name", "untitled")
        return {"ok": True, "timeline": d}
    if action == "render_timeline":
        from ..media.edit_engine.render import render_timeline
        from ..media.edit_engine.timeline import Timeline
        tl = Timeline.from_dict(p["timeline"])
        out = _out_dir(context, "renders") / p.get("out_name",
                                                   "timeline.mp4")
        return render_timeline(tl, out=str(out))
    if action == "apply_effect":
        from ..media.edit_engine.render import apply_effect
        path = Path(p["path"])
        if not path.exists():
            from ..media_edit.images import MediaEditError
            raise MediaEditError(f"no such video: {p['path']}")
        out = _out_dir(context, "renders") / (
            p.get("out_name") or f"{path.stem}.{p['effect']}.mp4")
        return apply_effect(str(path), p["effect"], out=str(out),
                            **(p.get("params") or {}))
    if action == "edit_template":
        from ..media.edit_engine.templates import (
            apply_template, list_templates)
        name = str(p.get("template") or "").strip()
        if not name:
            return {"ok": True, "templates": list_templates()}
        kw: dict[str, Any] = {"still_duration": p["still_duration"]}
        if p.get("beats"):
            kw["beats"] = [float(b) for b in p["beats"]]
        if p.get("words"):
            kw["words"] = list(p["words"])
        out = _out_dir(context, "renders") / (
            p.get("out_name") or f"template_{name}.mp4")
        return apply_template(name, [str(x) for x in p["paths"]],
                              str(out), **kw)
    return {"ok": False, "reason": f"unknown studio action {action!r}"}


def register(registry: Any) -> None:
    """Attach the studio tools to a registry."""
    context = registry.context

    # ── automation ──────────────────────────────────────────────

    @registry.register(
        "studio_cut_silences",
        description=("Remove silent regions from a video/audio file, keeping "
                     "a padding around speech. ('cut the dead air out of this', "
                     "'remove silences'). Returns output path and seconds removed."),
        capability=Capability.FS_WRITE,
    )
    def studio_cut_silences(path: str, *, noise_db: float = -30.0,
                            min_duration: float = 0.5,
                            padding: float = 0.1) -> dict[str, Any]:
        """Auto-cut silences from media."""
        return _run_studio(context, "cut_silences", path=path,
                           noise_db=noise_db, min_duration=min_duration,
                           padding=padding)

    @registry.register(
        "studio_detect_scenes",
        description=("Detect scene cuts in a video, returning a list of scenes "
                     "with start/end/duration. ('find the scenes', 'split this "
                     "into shots')."),
        capability=Capability.FS_READ,
    )
    def studio_detect_scenes(path: str, *, threshold: float = 0.4,
                             min_length: float = 1.0) -> dict[str, Any]:
        """Scene-cut detection."""
        return _run_studio(context, "detect_scenes", path=path,
                           threshold=threshold, min_length=min_length)

    @registry.register(
        "studio_split_scenes",
        description=("Split a video into per-scene files. Returns the list of "
                     "scene files. ('split this video by scene')."),
        capability=Capability.FS_WRITE,
    )
    def studio_split_scenes(path: str, *, threshold: float = 0.4,
                            min_length: float = 1.0) -> dict[str, Any]:
        """Split video on scene cuts."""
        return _run_studio(context, "split_scenes", path=path,
                           threshold=threshold, min_length=min_length)

    @registry.register(
        "studio_reframe",
        description=("Reframe a video to a target aspect ratio (9:16, 1:1, "
                     "16:9), tracking faces/subjects to keep them centered. "
                     "('reframe this for TikTok', 'make this vertical')."),
        capability=Capability.FS_WRITE,
    )
    def studio_reframe(path: str, *, aspect: str = "9:16") -> dict[str, Any]:
        """Subject-tracked auto-reframe."""
        return _run_studio(context, "reframe", path=path, aspect=aspect)

    @registry.register(
        "studio_remove_background",
        description=("Remove the background of a video clip frame by frame — "
                     "the subject stays, the background is replaced by a "
                     "colour (default green) or an image ('put this behind "
                     "her'). The subject mask is resolved once and tracked "
                     "across the clip; the record says whether it tracked, "
                     "partially tracked, held, or fell back to per-frame "
                     "segmentation, and which rung served each. Returns the "
                     "rendered clip plus the effects_applied record."),
        capability=Capability.FS_WRITE,
    )
    def studio_remove_background(path: str, *, background: str = "",
                                 image: str = "", tier: str = "auto",
                                 segmentation: str = "auto") -> dict[str, Any]:
        """Video background removal over the Studio render path."""
        return _run_studio(context, "remove_background", path=path,
                           background=background, image=image,
                           tier=tier, segmentation=segmentation)

    @registry.register(
        "studio_rough_cut",
        description=("Full auto-edit pass: cut silences then list scenes. "
                     "The starting point for an edit. ('rough cut this video', "
                     "'auto-edit this')."),
        capability=Capability.FS_WRITE,
    )
    def studio_rough_cut(path: str) -> dict[str, Any]:
        """Silence cut + scene list in one pass."""
        return _run_studio(context, "rough_cut", path=path)

    @registry.register(
        "studio_automation_batch",
        description=("Apply one automation op (cut_silences, auto_reframe) to "
                     "many files at once. ('cut silences from all of these')."),
        capability=Capability.FS_WRITE,
    )
    def studio_batch(paths: list[str], *, op: str,
                     aspect: str = "9:16") -> dict[str, Any]:
        """Batch automation."""
        return _run_studio(context, "batch", paths=paths, op=op,
                           aspect=aspect)

    @registry.register(
        "studio_grade_lut",
        description=("Apply a 3D .cube LUT to a video. ('grade this with the "
                     "cinematic LUT', 'apply this look'). Options: LUT path, "
                     "strength 0-1."),
        capability=Capability.FS_WRITE,
    )
    def studio_grade_lut(path: str, lut: str, *,
                         strength: float = 1.0) -> dict[str, Any]:
        """3D LUT color grade."""
        return _run_studio(context, "grade_lut", path=path, lut=lut,
                           strength=strength)

    @registry.register(
        "studio_grade_curves",
        description=("RGB curves grade. Points like '0/0 0.5/0.6 1/1' for "
                     "master/red/green/blue. ('lift the shadows', 'S-curve "
                     "this')."),
        capability=Capability.FS_WRITE,
    )
    def studio_grade_curves(path: str, *, master: str = "",
                            red: str = "", green: str = "",
                            blue: str = "") -> dict[str, Any]:
        """Curves color grade."""
        return _run_studio(context, "grade_curves", path=path,
                           master=master, red=red, green=green, blue=blue)

    @registry.register(
        "studio_grade_wheels",
        description=("Lift/gamma/gain color wheels per channel. lift shifts "
                     "shadows, gamma mids, gain highlights. ('warm up the "
                     "highlights', 'cool the shadows')."),
        capability=Capability.FS_WRITE,
    )
    def studio_grade_wheels(path: str, *,
                            lift_r: float = 0.0, lift_g: float = 0.0,
                            lift_b: float = 0.0,
                            gamma_r: float = 1.0, gamma_g: float = 1.0,
                            gamma_b: float = 1.0,
                            gain_r: float = 1.0, gain_g: float = 1.0,
                            gain_b: float = 1.0) -> dict[str, Any]:
        """Color wheels grade."""
        return _run_studio(context, "grade_wheels", path=path,
                           lift_r=lift_r, lift_g=lift_g, lift_b=lift_b,
                           gamma_r=gamma_r, gamma_g=gamma_g,
                           gamma_b=gamma_b, gain_r=gain_r, gain_g=gain_g,
                           gain_b=gain_b)

    @registry.register(
        "studio_auto_grade",
        description=("One-click balance: auto white-balance + exposure "
                     "normalize, measured from the frame. ('fix the colors', "
                     "'auto grade this')."),
        capability=Capability.FS_WRITE,
    )
    def studio_auto_grade(path: str) -> dict[str, Any]:
        """Automatic color balance."""
        return _run_studio(context, "auto_grade", path=path)

    @registry.register(
        "studio_match_shot",
        description=("Match a video's color to a reference video/frame via "
                     "histogram transfer. Two angles, one look. ('match this "
                     "to that look', 'grade like the reference')."),
        capability=Capability.FS_WRITE,
    )
    def studio_match_shot(path: str, reference: str) -> dict[str, Any]:
        """Shot matching."""
        return _run_studio(context, "match_shot", path=path,
                           reference=reference)

    @registry.register(
        "studio_look",
        description=("Apply a named look preset (cinematic, teal_orange, noir, "
                     "vibrant, phonk). Styles live in presets; engines stay "
                     "agnostic. ('make this cinematic')."),
        capability=Capability.FS_WRITE,
    )
    def studio_look(path: str, look: str) -> dict[str, Any]:
        """Named look preset."""
        return _run_studio(context, "look", path=path, look=look)

    @registry.register(
        "studio_scopes",
        description=("Measure a frame's color scopes — histogram, waveform, "
                     "RGB parade, vectorscope plus luma/chroma/clipping "
                     "measurements — computed from real frame data and "
                     "returned as data for QC. ('scope this shot', 'check "
                     "the exposure', 'is this clipping')."),
        capability=Capability.FS_READ,
    )
    def studio_scopes(path: str, *, at: float = 1.0) -> dict[str, Any]:
        """Frame scopes + measurements."""
        return _run_studio(context, "scopes", path=path, at=at)

    @registry.register(
        "studio_keyframe",
        description=("Build a keyframe animation track: animate any numeric "
                     "effect param over time (zoom ramps, opacity fades). "
                     "Keys as 'time:value' pairs, e.g. ['0:1.0','2:1.5'] "
                     "with easing. Returns the track as JSON + ffmpeg filter."),
        capability=Capability.FS_READ,
    )
    def studio_keyframe(clip_id: str, effect: str, param: str,
                        keys: list[str], *,
                        easing: str = "smooth") -> dict[str, Any]:
        """Keyframe track builder."""
        return _run_studio(context, "keyframe", clip_id=clip_id,
                           effect=effect, param=param, keys=keys,
                           easing=easing)

    @registry.register(
        "studio_fade",
        description=("Build a fade in/out keyframe track for a clip. "
                     "('fade this in over 2 seconds')."),
        capability=Capability.FS_READ,
    )
    def studio_fade(clip_id: str, *, direction: str = "in",
                    start: float = 0.0,
                    duration: float = 1.0) -> dict[str, Any]:
        """Fade keyframe builder."""
        return _run_studio(context, "fade", clip_id=clip_id,
                           direction=direction, start=start,
                           duration=duration)

    @registry.register(
        "studio_zoom_ramp",
        description=("Build a punch-zoom keyframe track (1.0 → 1.5 by "
                     "default) between two times. ('zoom into this')."),
        capability=Capability.FS_READ,
    )
    def studio_zoom_ramp(clip_id: str, start: float, end: float, *,
                         z0: float = 1.0, z1: float = 1.5) -> dict[str, Any]:
        """Zoom ramp keyframe builder."""
        return _run_studio(context, "zoom_ramp", clip_id=clip_id,
                           start=start, end=end, z0=z0, z1=z1)

    @registry.register(
        "studio_effect_properties",
        description=("The effect property registry as data: every "
                     "video effect's params with kind, default, range "
                     "and which params keyframes may animate (and "
                     "through which family). Pass an effect name for "
                     "just that effect. Deferred effects are listed "
                     "with their reasons."),
        capability=Capability.FS_READ,
    )
    def studio_effect_properties(effect: str = "") -> dict[str, Any]:
        """Effect property registry (Wave 5)."""
        return _run_studio(context, "effect_properties", effect=effect)

    @registry.register(
        "studio_formats",
        description=("The format registry as data (§1.5b): named video "
                     "formats — canvas, safe areas, caption defaults, "
                     "grade pack, loudness target, design pack — with "
                     "per-parameter provenance. No argument lists the "
                     "formats; pass a format name for its fully "
                     "resolved parameter set. ('what formats are "
                     "there', 'show me the TikTok format')."),
        capability=Capability.FS_READ,
    )
    def studio_formats(format: str = "") -> dict[str, Any]:
        """Format registry (§1.5b)."""
        return _run_studio(context, "formats", format=format)

    @registry.register(
        "studio_timeline_new",
        description=("Create a new edit timeline (multi-track: video, audio, "
                     "text). Returns the timeline as JSON. The foundation "
                     "every edit builds on."),
        capability=Capability.FS_READ,
    )
    def studio_timeline_new(name: str = "untitled") -> dict[str, Any]:
        """New timeline."""
        return _run_studio(context, "timeline_new", name=name)

    @registry.register(
        "studio_render_timeline",
        description=("Render a timeline JSON to a video file. The timeline "
                     "comes from studio_timeline_new plus clip additions."),
        capability=Capability.FS_WRITE,
    )
    def studio_render_timeline(timeline: dict, *,
                               out_name: str = "timeline.mp4") -> dict[str, Any]:
        """Render a timeline."""
        return _run_studio(context, "render_timeline",
                           timeline=timeline, out_name=out_name)

    @registry.register(
        "studio_apply_effect",
        description=("Apply one named video effect to a clip and return "
                     "the rendered file. Effects include the learned "
                     "ones (caption_pop, green_screen, background_blur, "
                     "vhs, pixelate, edge_glow, posterize, hue_cycle, "
                     "drop_flash, freeze_frame) plus the original "
                     "registry — call studio_effect_properties for the "
                     "full list with params. ('add a VHS look to this', "
                     "'green-screen this clip', 'pop captions onto it'). "
                     "Params are passed as a dict, e.g. {\"beats\": [0.5, "
                     "1.0]} for drop_flash or {\"words\": [{\"text\": "
                     "\"Watch\", \"start\": 0.1, \"end\": 0.6}]} for "
                     "caption_pop."),
        capability=Capability.FS_WRITE,
    )
    def studio_apply_effect(path: str, effect: str, *,
                            params: dict | None = None,
                            out_name: str = "") -> dict[str, Any]:
        """Apply one effect to a clip."""
        return _run_studio(context, "apply_effect", path=path,
                           effect=effect, params=params,
                           out_name=out_name)

    @registry.register(
        "studio_edit_template",
        description=("CapCut-style edit templates: named one-tap edit "
                     "recipes (velocity_edit, photo_dump, lyric_video, "
                     "amv, talking_head_cleanup). No template name "
                     "lists them with descriptions and sources; with a "
                     "name and clip paths it builds and renders the "
                     "template. Optional: beats (beat grid in seconds), "
                     "words (timed caption words), still_duration "
                     "(per-item hold for photo_dump). (Not "
                     "studio_template — that is the EditStudio "
                     "project-template tool.)"),
        capability=Capability.FS_WRITE,
    )
    def studio_edit_template(template: str = "", paths: list[str] | None = None,
                        *, beats: list[float] | None = None,
                        words: list[dict] | None = None,
                        still_duration: float = 1.0,
                        out_name: str = "") -> dict[str, Any]:
        """List or apply an edit template."""
        return _run_studio(context, "edit_template", template=template,
                           paths=paths, beats=beats, words=words,
                           still_duration=still_duration,
                           out_name=out_name)


# ── Wave 175: composed parity query ───────────────────────────────
# One query surface over the same studio organ the brain tools
# drive (_run_studio exactly — no second engine/store). Catalogue/
# status/home touch nothing (no studio dir created); catalogues and
# scene lists page; renders/writes are POST-only at the endpoint.
# Validation (unknown action/look/effect/template/aspect/op/easing,
# bool/non-int paging, non-finite/out-of-range numerics, missing
# path) runs before any file/ffmpeg touch. Nothing here imposes a
# moral or artificial limit: ranges are the organs' physical ones.

STUDIO_QUERY_ACTIONS = (
    "status", "home", "actions", "looks", "effects", "formats",
    "templates", "easings", "detect_scenes", "scopes", "keyframe",
    "fade", "zoom_ramp", "timeline_new", "cut_silences",
    "split_scenes", "reframe", "remove_background", "rough_cut",
    "batch", "grade_lut", "grade_curves", "grade_wheels",
    "auto_grade", "match_shot", "look", "render_timeline",
    "apply_effect", "edit_template",
)
_SQ_READS = STUDIO_QUERY_ACTIONS[:14]
_SQ_POST_ONLY = tuple(a for a in STUDIO_QUERY_ACTIONS
                      if a not in _SQ_READS)
_SQ_PROVENANCE = ("local studio organ (nomorals.tools.studio "
                  "_run_studio over studio_automation/studio_color/"
                  "edit_engine, ffmpeg/OpenCV native-first; renders "
                  "land under <workspace>/studio/<kind>)")
_SQ_NUMS = {  # name -> default, mirroring the brain tools
    "noise_db": -30.0, "min_duration": 0.5, "padding": 0.1,
    "threshold": 0.4, "min_length": 1.0, "strength": 1.0, "at": 1.0,
    "start": 0.0, "duration": 1.0, "end": 0.0, "z0": 1.0, "z1": 1.5,
    "still_duration": 1.0, "lift_r": 0.0, "lift_g": 0.0,
    "lift_b": 0.0, "gamma_r": 1.0, "gamma_g": 1.0, "gamma_b": 1.0,
    "gain_r": 1.0, "gain_g": 1.0, "gain_b": 1.0,
}
_SQ_TEXT = ("path", "lut", "reference", "image", "background",
            "tier", "segmentation", "aspect", "op", "look", "effect",
            "param", "clip_id", "easing", "direction", "format",
            "template", "name", "out_name", "master", "red",
            "green", "blue")
_SQ_FILE_FIELDS = {  # action -> fields that must exist on disk
    "detect_scenes": ("path",), "scopes": ("path",),
    "cut_silences": ("path",), "split_scenes": ("path",),
    "reframe": ("path",), "remove_background": ("path",),
    "rough_cut": ("path",), "grade_lut": ("path", "lut"),
    "grade_curves": ("path",), "grade_wheels": ("path",),
    "auto_grade": ("path",), "match_shot": ("path", "reference"),
    "look": ("path",), "apply_effect": ("path",),
}


def _sq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _SQ_PROVENANCE}


def _sq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows),
                  "limit": limit, "offset": offset}


def _sq_catalogue():
    detail = {
        "status": "ffmpeg/backends + catalogue counts, nothing created",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "looks": "paged named look presets",
        "effects": "paged effect registry (effect= for one effect)",
        "formats": "paged format registry (format= resolves one)",
        "templates": "paged edit templates",
        "easings": "paged keyframe easings",
        "detect_scenes": "scene cuts paged (path)",
        "scopes": "frame scopes + measurements (path, at)",
        "keyframe": "keyframe track (clip_id, effect, param, keys)",
        "fade": "fade track (clip_id, direction in|out)",
        "zoom_ramp": "punch-zoom track (clip_id, start, end)",
        "timeline_new": "new empty timeline JSON (name)",
        "cut_silences": "remove silent regions (path) write",
        "split_scenes": "split into per-scene files (path) write",
        "reframe": "subject-tracked reframe (path, aspect) write",
        "remove_background": "video bg removal (path) write",
        "rough_cut": "silence cut + scene list (path) write",
        "batch": "one op over many files (paths, op) write",
        "grade_lut": "3D .cube LUT grade (path, lut, strength) write",
        "grade_curves": "RGB curves grade (path, master/red/…) write",
        "grade_wheels": "lift/gamma/gain wheels (path) write",
        "auto_grade": "one-click balance (path) write",
        "match_shot": "match color to reference (path, reference) write",
        "look": "named look preset (path, look) write",
        "render_timeline": "render timeline JSON write",
        "apply_effect": "one named effect (path, effect) write",
        "edit_template": "edit template render (template, paths) write",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _SQ_POST_ONLY}
            for n in STUDIO_QUERY_ACTIONS]


def _sq_classify(message):
    low = message.lower()
    if "no such" in low or "not a .cube" in low or "not found" in low:
        return "not_found"
    if "ffmpeg not found" in low or "not installed" in low \
            or "need numpy" in low or "pip install" in low:
        return "unavailable"
    if low.startswith(("unknown", "bad ", "no curves", "direction",
                       "segmentation", "batch needs",
                       "studio_edit_template needs")) \
            or "must be" in low or "needs " in low \
            or "outside 0..1" in low:
        return "bad_input"
    return "upstream"


def studio_query(action="status", *, context=None, confine_root=None,
                 paths=None, keys=None, params=None, timeline=None,
                 beats=None, words=None, limit=20, offset=0, **kw):
    """Composed studio surface; validation before touch."""
    if not isinstance(action, str):
        return _sq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in STUDIO_QUERY_ACTIONS:
        return _sq_err(
            f"unknown studio action {action!r} — one of "
            f"{', '.join(STUDIO_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _sq_err(f"{nm} must be an integer", action=action)
    if limit < 1:
        return _sq_err("limit must be >= 1", action=action)
    if offset < 0:
        return _sq_err("offset must be >= 0", action=action)
    unknown = set(kw) - set(_SQ_NUMS) - set(_SQ_TEXT)
    if unknown:
        return _sq_err(f"unknown studio field(s): "
                       f"{', '.join(sorted(unknown))}", action=action)
    p: dict[str, Any] = {}
    for nm, default in _SQ_NUMS.items():
        val = kw.get(nm, default)
        if isinstance(val, bool) or not isinstance(val, (int, float)) \
                or not math.isfinite(float(val)):
            return _sq_err(f"{nm} must be a finite number",
                           action=action)
        p[nm] = float(val)
    for nm in _SQ_TEXT:
        val = kw.get(nm, "")
        if val is not None and not isinstance(val, str):
            return _sq_err(f"{nm} must be a string", action=action)
        p[nm] = (val or "").strip()
    if not p["aspect"]:
        p["aspect"] = "9:16"
    if not p["direction"]:
        p["direction"] = "in"
    if not p["easing"]:
        p["easing"] = "smooth"
    if not p["tier"]:
        p["tier"] = "auto"
    if not p["segmentation"]:
        p["segmentation"] = "auto"
    if not p["name"]:
        p["name"] = "untitled"
    p.update(paths=paths, keys=keys, params=params,
             timeline=timeline, beats=beats, words=words)
    # Per-action validation via the organ's own validator, before
    # any file/ffmpeg touch (catalogue actions validate trivially).
    run_action = {"effects": "effect_properties"}.get(action, action)
    if action not in ("status", "home", "actions", "looks",
                      "templates", "easings"):
        err = _validate_studio(run_action, p)
        if err:
            return _sq_err(err, action=action)
    if action == "formats" and p["format"]:
        from ..media.edit_engine.formats import (
            FormatError, resolve_format)
        try:
            resolve_format(p["format"])
        except FormatError as exc:
            return _sq_err(str(exc), action=action)
    if action == "effects" and p["effect"]:
        from ..media.edit_engine.effects import effect_properties
        data = effect_properties()
        name = p["effect"].strip().lower()
        if not any(name in data[s] for s in
                   ("effects", "keyframe_targets", "deferred")):
            return _sq_err(
                f"unknown effect {p['effect']!r}; use: "
                f"{sorted(data['effects'])}", action=action)

    # Workspace confinement (endpoint): every file field resolves
    # inside confine_root; relative paths anchor there.
    if confine_root:
        root = Path(confine_root).resolve()
        fields = list(_SQ_FILE_FIELDS.get(action, ()))
        if p["image"]:
            fields.append("image")
        for nm in fields:
            raw = Path(p[nm])
            cand = (raw if raw.is_absolute()
                    else root / raw).resolve()
            if cand != root and root not in cand.parents:
                return _sq_err(f"{nm} is outside the workspace",
                               kind="refused", action=action)
            p[nm] = str(cand)
        for nm in ("paths",):
            if isinstance(p.get(nm), list):
                resolved = []
                for raw_s in p[nm]:
                    raw = Path(raw_s)
                    cand = (raw if raw.is_absolute()
                            else root / raw).resolve()
                    if cand != root and root not in cand.parents:
                        return _sq_err(
                            f"{nm} entry is outside the workspace",
                            kind="refused", action=action)
                    resolved.append(str(cand))
                p[nm] = resolved
    # Honest not_found before ffmpeg, after all validation.
    for nm in _SQ_FILE_FIELDS.get(action, ()):
        if not Path(p[nm]).is_file():
            return _sq_err(f"no such file: {p[nm]}",
                           kind="not_found", action=action)
    if action in ("batch", "edit_template"):
        for raw_s in p["paths"] or []:
            if not Path(raw_s).is_file():
                return _sq_err(f"no such file: {raw_s}",
                               kind="not_found", action=action)
    if p["image"] and action == "remove_background" \
            and not Path(p["image"]).is_file():
        return _sq_err(f"no such file: {p['image']}",
                       kind="not_found", action=action)

    base = {"ok": True, "action": action,
            "provenance": _SQ_PROVENANCE,
            "post_only": list(_SQ_POST_ONLY)}
    if action in ("status", "home", "actions", "looks", "effects",
                  "formats", "templates", "easings"):
        from shutil import which

        from ..media.edit_engine.effects import (
            effect_properties, list_effects)
        from ..media.edit_engine.formats import formats_data
        from ..media.edit_engine.keyframes import list_easings
        from ..media.edit_engine.templates import list_templates
        from ..media.studio_color import LOOKS, list_looks
        workspace = str(getattr(context, "workspace", None) or ".")
        out = {**base,
               "ffmpeg": bool(which("ffmpeg")),
               "ffprobe": bool(which("ffprobe")),
               "ready": bool(which("ffmpeg")),
               "workspace": workspace,
               "counts": {"looks": len(list_looks()),
                          "effects": len(list_effects()),
                          "formats": formats_data()["count"],
                          "templates": len(list_templates()),
                          "easings": len(list_easings())},
               "actions": list(STUDIO_QUERY_ACTIONS)}
        if action == "actions":
            page, meta = _sq_page(_sq_catalogue(), limit, offset)
            out.update(catalogue=page, **meta)
        elif action == "looks":
            rows = [{"look": n,
                     "curves": sorted(LOOKS[n].get("curves", {})),
                     "wheels": sorted(LOOKS[n].get("wheels", {}))}
                    for n in list_looks()]
            page, meta = _sq_page(rows, limit, offset)
            out.update(looks=page, **meta)
        elif action == "effects":
            if p["effect"]:
                result = _run_studio(context, "effect_properties",
                                     effect=p["effect"])
                out.update({k: v for k, v in result.items()
                            if k != "ok"})
            else:
                data = effect_properties()
                rows = [{"effect": n, "rung": d["rung"],
                         "params": sorted(d["params"])}
                        for n, d in sorted(data["effects"].items())]
                page, meta = _sq_page(rows, limit, offset)
                out.update(effects=page,
                           deferred=sorted(data["deferred"]), **meta)
        elif action == "formats":
            if p["format"]:
                result = _run_studio(context, "formats",
                                     format=p["format"])
                out.update(format=result["format"])
            else:
                page, meta = _sq_page(formats_data()["formats"],
                                      limit, offset)
                out.update(formats=page, **meta)
        elif action == "templates":
            page, meta = _sq_page(list_templates(), limit, offset)
            out.update(templates=page, **meta)
        elif action == "easings":
            page, meta = _sq_page(
                [{"easing": e} for e in list_easings()], limit, offset)
            out.update(easings=page, **meta)
        return out

    try:
        result = _run_studio(context, run_action, **p)
    except Exception as exc:  # noqa: BLE001 — honest kind, named
        message = str(exc) or exc.__class__.__name__
        return _sq_err(message, kind=_sq_classify(message),
                       action=action)
    if not isinstance(result, dict) or not result.get("ok"):
        message = str((result or {}).get("reason")
                      or "studio failed")
        return _sq_err(message, kind=_sq_classify(message),
                       action=action)
    out = {**base, **{k: v for k, v in result.items() if k != "ok"}}
    if action == "detect_scenes":
        page, meta = _sq_page(result.get("scenes") or [], limit, offset)
        out.update(scenes=page, **meta)
    elif action == "batch":
        page, meta = _sq_page(result.get("results") or [], limit, offset)
        out.update(results=page, **meta)
    return out


def format_studio_query(out):
    """Plain-words studio reply for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        msg = (out or {}).get("error", "studio failed")
        return f"studio: {msg}"
    action = out.get("action", "status")
    lines = [f"studio {action}:"]
    if "catalogue" in out:
        lines += [f"- {r['name']}: {r['detail']}"
                  for r in out["catalogue"]]
    elif action in ("status", "home"):
        c = out.get("counts", {})
        lines.append(
            f"ready={out.get('ready')} ffmpeg={out.get('ffmpeg')} "
            f"looks={c.get('looks')} effects={c.get('effects')} "
            f"formats={c.get('formats')} "
            f"templates={c.get('templates')}")
    elif "looks" in out:
        lines.append(", ".join(r["look"] for r in out["looks"]))
    elif "effects" in out and isinstance(out["effects"], list):
        lines += [f"- {r['effect']} ({r['rung']})"
                  for r in out["effects"]]
    elif "formats" in out and isinstance(out["formats"], list):
        lines += [f"- {r['name']}: {r['label']}"
                  for r in out["formats"]]
    elif "templates" in out:
        lines += [f"- {r['name']}: {r['description']}"
                  for r in out["templates"]]
    elif "easings" in out:
        lines.append(", ".join(r["easing"] for r in out["easings"]))
    elif "scenes" in out and isinstance(out["scenes"], list):
        lines.append(f"{out.get('count')} of {out.get('total')} scenes")
        lines += [f"- scene {s['index']}: {s['start']}–{s['end']}s"
                  for s in out["scenes"][:10]]
    elif "track" in out:
        lines.append(f"track {out['track']}")
    elif "timeline" in out:
        lines.append(f"timeline {out['timeline'].get('name', '')}")
    elif "format" in out:
        lines.append(f"format {out['format']}")
    elif "path" in out:
        lines.append(f"rendered: {out['path']}")
    else:
        for key in ("paths", "results", "effect", "look", "method",
                    "seconds_removed", "segments_removed", "crop",
                    "aspect"):
            if key in out:
                lines.append(f"{key}: {out[key]}")
    if out.get("has_more"):
        lines.append(f"more available (offset "
                     f"{out.get('offset', 0) + out.get('count', 0)})")
    lines.append(f"provenance: {out.get('provenance', '')}")
    return "\n".join(lines)
