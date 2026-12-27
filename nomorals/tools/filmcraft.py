"""FilmCraft + EffectCraft tools — the brain's handles on the
video-editor and motion-compositor organs.

Two tools, action-dispatched, over :mod:`nomorals.media.film` and
:mod:`nomorals.media.effects`; the organs own the timeline, the
compositor and the render — this module is only the surface.

``filmcraft`` — action=create makes a project
(name=, width=, height=, fps=); action=list lists projects;
action=show shows one (name=); action=add_clip adds a clip
(name=, track=, source=, at=, duration=, kind=, start=, gain= —
the track is created when missing); action=insert ripple-inserts
one; action=split splits a clip (clip=, at=); action=trim trims
(clip=, edge=in|out, delta=, ripple=); action=lift /
action=extract / action=ripple_delete remove a clip (clip=);
action=transition joins two adjacent clips (from=, to=, kind=,
duration=); action=title adds a title (track=, text=, at=,
duration=); action=caption adds a caption clip (track=, words=
JSON list of {text, start, end}); action=marker adds a named
marker (time=, label=); action=grade grades a clip (clip=,
lift=, gamma=, gain=, saturation=); action=duck sets the bed
ducking (duck_gain=); action=render renders the finished video
(name=, out=, narration_wav=, bed_wav=, profile=); action=delete
drops a project (name=).

``effectcraft`` — action=create makes a composition
(name=, width=, height=, fps=, duration=); action=list lists
compositions; action=show shows one (name=); action=add_layer
adds a layer (name=, kind=solid|text|image|shape, color=,
text=, image_path=, size=, blend=, opacity=); action=keyframe
animates a layer property (name=, layer= index, property=,
time=, value=, easing=); action=expression drives a property
from a safe expression (name=, layer=, property=, expr=);
action=effect applies a raster effect to a layer (name=, layer=,
effect=, params= JSON); action=camera sets the composition's 3D
camera (name=, position=, rotation=, fov_y=); action=render
renders the composition (name=, out=, audio=); action=list_effects
lists every effect with a real implementation; action=delete drops
a composition (name=).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..core.policy import Capability
from ..media.edit_engine.keyframes import list_easings
from ..media.effects import effects as fx_effects
from ..media.effects.camera import Camera3D
from ..media.effects.composition import (
    BLEND_MODES,
    LAYER_KINDS,
    Composition,
    Layer,
    render_composition,
    render_composition_video,
)
from ..media.effects.keyframes import PropertyTrack
from ..media.effects.store import CompositionStore, effects_path
from ..media.film.project import (
    CLIP_KINDS,
    TRANSITION_ALIGNS,
    TRANSITION_KINDS,
    FilmError,
    FilmProject,
)
from ..media.film.render import export_srt, render_project
from ..media.film.store import FilmStore, film_path

__all__ = ["register", "filmcraft_query",
           "format_filmcraft_query", "FILMCRAFT_QUERY_ACTIONS"]


def parse_filmcraft_request(
        text: str, known: list[str]
        ) -> tuple[str, str] | None:
    """Natural phrasing -> (verb, ref) for the film editor, or None.

    Matches only when the text says "film" and names a known film
    project (``show`` / ``render``), or asks for the project list
    with the words "film project" — a bare "edit this video" is not
    a match, so the hook never steals a video-generation question,
    and VOD wording ("analyze this match video") never matches
    either (the VOD film study owns that phrasing).
    """
    low = (text or "").lower()
    if "film" not in low:
        return None
    for name in known:
        if name and name.lower() in low:
            if ("render" in low or "export" in low
                    or "finish" in low):
                return ("render", name)
            return ("show", name)
    if "film project" in low and (
            "list" in low or "projects" in low):
        return ("list", "")
    return None


def parse_effect_request(
        text: str, known: list[str]
        ) -> tuple[str, str] | None:
    """Natural phrasing -> (verb, ref) for the compositor, or None.

    Matches only when the text says "effect", "composition" or
    "motion" and names a known composition (``show`` / ``render``),
    asks what effects exist, or asks for the composition list — a
    bare "great effects" with nothing to act on is not a match, so
    the hook never steals an unrelated question.
    """
    low = (text or "").lower()
    if ("effect" not in low and "composition" not in low
            and "motion" not in low):
        return None
    for name in known:
        if name and name.lower() in low:
            if "render" in low or "export" in low:
                return ("render", name)
            return ("show", name)
    if ("what effects" in low or "list effects" in low
            or "show effects" in low):
        return ("effects", "")
    if "list" in low and ("composition" in low or "effect" in low):
        return ("list", "")
    return None


def _film_store(context: Any) -> FilmStore:
    settings = getattr(context, "settings", None)
    return FilmStore(film_path(settings))


def _film_workdir(context: Any, name: str) -> Path:
    settings = getattr(context, "settings", None)
    root = film_path(settings).parent / "work" / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def _comp_store(context: Any) -> CompositionStore:
    settings = getattr(context, "settings", None)
    return CompositionStore(effects_path(settings))


def _comp_workdir(context: Any, name: str) -> Path:
    settings = getattr(context, "settings", None)
    root = effects_path(settings).parent / "work" / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def _json_arg(value: Any, what: str) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(str(value))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} must be JSON: {exc}") from exc


def _num(value: Any, what: str, default: float | None = None) -> float:
    if value is None or value == "":
        if default is None:
            raise ValueError(f"{what} is required")
        return default
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a number, got {value!r}")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{what} must be a number, got {value!r}") from exc
    if not math.isfinite(out):
        raise ValueError(f"{what} must be finite, got {value!r}")
    return out


def _bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"expected true/false, got {value!r}")


def _project_summary(proj: FilmProject) -> dict[str, Any]:
    return {"name": proj.name, "width": proj.width,
            "height": proj.height, "fps": proj.fps,
            "duration": proj.duration,
            "tracks": [{"id": t.id, "kind": t.kind, "name": t.name,
                        "clips": len(t.items),
                        "sync_locked": t.sync_locked}
                       for t in proj.tracks],
            "transitions": len(proj.transitions),
            "markers": [{"time": m.time, "name": m.name}
                        for m in proj.markers],
            "content_hash": proj.content_hash()}


def _composition_summary(comp: Composition) -> dict[str, Any]:
    return {"width": comp.width, "height": comp.height,
            "fps": comp.fps, "duration": comp.duration,
            "layers": [{"kind": layer.kind, "blend": layer.blend,
                        "effects": [e["name"] for e in layer.effects]}
                       for layer in comp.layers],
            "camera": comp.camera.to_dict() if comp.camera else None}


def register(registry: Any) -> None:
    """Attach the ``filmcraft`` and ``effectcraft`` tools."""
    context = registry.context

    @registry.register(
        "filmcraft",
        description=(
            "Devon's own non-linear video editor (FilmCraft port): "
            "multi-track timeline, Premiere edit algebra, transitions, "
            "titles, captions, colour grade, audio ducking, loudness, "
            "and a render queue that produces finished videos of any "
            "length. action=create makes a project (name=, width=, "
            "height=, fps=); action=list lists projects; action=show "
            "shows one (name=); action=add_clip adds a clip (name=, "
            "track=, source=, at=, duration=); action=insert "
            "ripple-inserts one; action=split splits a clip (clip=, "
            "at=); action=trim trims (clip=, edge=in|out, delta=); "
            "action=lift / extract / ripple_delete remove a clip "
            "(clip=); action=transition joins adjacent clips "
            "(from=, to=, kind=, duration=); action=title adds a "
            "title (track=, text=, at=, duration=); action=caption "
            "adds a caption clip (track=, words= JSON); action=marker "
            "adds a named marker (time=, label=); action=grade grades "
            "a clip (clip=, lift=, gamma=, gain=, saturation=); "
            "action=duck sets bed ducking (duck_gain=); action=render "
            "renders the finished video (name=, out=, narration_wav=, "
            "bed_wav=); action=delete drops a project (name=)."
        ),
        capability=Capability.MEDIA,
    )
    def filmcraft_tool(
        action: str = "list",
        name: str = "",
        track: str = "",
        source: str = "",
        at: Any = None,
        duration: Any = None,
        kind: str = "",
        start: Any = None,
        gain: Any = None,
        clip: str = "",
        edge: str = "out",
        delta: Any = None,
        ripple: Any = None,
        from_id: str = "",
        to_id: str = "",
        text: str = "",
        words: Any = None,
        time: Any = None,
        label: str = "",
        lift: Any = None,
        gamma: Any = None,
        saturation: Any = None,
        duck_gain: Any = None,
        out: str = "",
        narration_wav: str = "",
        bed_wav: str = "",
        profile: str = "workstation",
        allow_full_res: Any = None,
        width: Any = None,
        height: Any = None,
        fps: Any = None,
    ) -> dict[str, Any]:
        store = _film_store(context)
        action = (action or "list").strip().lower()
        name = name.strip() if isinstance(name, str) else name
        try:
            if action == "list":
                return {"ok": True,
                        "projects": [_project_summary(store.load(n))
                                     for n in store.list_names()]}
            if action == "create":
                if not name:
                    return {"ok": False,
                            "error": "give a project name: "
                                     "action=create name=demo"}
                if name in store.list_names():
                    return {"ok": False,
                            "error": f"project {name!r} already exists"}
                proj = FilmProject(
                    name,
                    width=int(_num(width, "width", 1920)),
                    height=int(_num(height, "height", 1080)),
                    fps=_num(fps, "fps", 24.0))
                store.save(proj)
                return {"ok": True, "project": _project_summary(proj)}
            if action == "show":
                return {"ok": True,
                        "project": _project_summary(store.load(name))}
            if action == "delete":
                if store.delete(name):
                    return {"ok": True, "deleted": name}
                return {"ok": False, "error": f"no project {name!r}"}
            if action in ("add_clip", "insert"):
                proj = store.load(name)
                if not track.strip():
                    return {"ok": False,
                            "error": "give a track name: track=V1"}
                if not source:
                    return {"ok": False,
                            "error": "give a source path: source=clip.mp4"}
                try:
                    tr = proj.find_track(track.strip())
                except FilmError:
                    # create the track: audio when the source is
                    # audio (or kind says so), video otherwise
                    track_kind = "audio" if (
                        kind == "audio"
                        or Path(source).suffix.lower() in
                        (".wav", ".mp3", ".flac", ".ogg", ".m4a",
                         ".aac", ".opus")) else "video"
                    tr = proj.add_track(track_kind, track.strip())
                fn = proj.insert_clip if action == "insert" \
                    else proj.add_clip
                made = fn(tr, source, at=_num(at, "at"),
                          duration=_num(duration, "duration"),
                          start=_num(start, "start", 0.0),
                          kind=kind or None,
                          gain=_num(gain, "gain", 1.0))
                store.save(proj)
                return {"ok": True, "clip": made.to_dict(),
                        "project": _project_summary(proj)}
            if action == "split":
                proj = store.load(name)
                first, second = proj.split_clip(
                    clip, at_time=_num(at, "at"))
                store.save(proj)
                return {"ok": True, "first": first.to_dict(),
                        "second": second.to_dict()}
            if action == "trim":
                proj = store.load(name)
                made = proj.trim_clip(clip, edge,
                                      _num(delta, "delta"),
                                      ripple=_bool(ripple))
                store.save(proj)
                return {"ok": True, "clip": made.to_dict()}
            if action in ("lift", "extract", "ripple_delete"):
                proj = store.load(name)
                fn = {"lift": proj.lift, "extract": proj.extract,
                      "ripple_delete": proj.ripple_delete}[action]
                removed = fn(clip)
                store.save(proj)
                return {"ok": True, "removed": removed.to_dict()}
            if action == "transition":
                proj = store.load(name)
                tr = proj.add_transition(
                    from_id, to_id, kind or "cross_dissolve",
                    _num(duration, "duration"))
                store.save(proj)
                return {"ok": True, "transition": tr.to_dict()}
            if action == "title":
                proj = store.load(name)
                try:
                    tr = proj.find_track(track.strip())
                except FilmError:
                    tr = proj.add_track("title", track.strip())
                made = proj.add_title(tr, text, at=_num(at, "at"),
                                      duration=_num(duration, "duration"))
                store.save(proj)
                return {"ok": True, "clip": made.to_dict()}
            if action == "caption":
                proj = store.load(name)
                parsed = _json_arg(words, "words")
                if not isinstance(parsed, list) or not parsed:
                    return {"ok": False,
                            "error": "words must be a JSON list of "
                                     "{text, start, end}"}
                try:
                    tr = proj.find_track(track.strip())
                except FilmError:
                    tr = proj.add_track("caption", track.strip())
                made = proj.add_caption(tr, parsed)
                store.save(proj)
                return {"ok": True, "clip": made.to_dict()}
            if action == "marker":
                proj = store.load(name)
                made = proj.add_marker(_num(time, "time"),
                                       label or "marker")
                store.save(proj)
                return {"ok": True, "marker": made.to_dict()}
            if action == "grade":
                proj = store.load(name)
                made = proj.grade_clip(
                    clip,
                    lift=_num_or_none(lift),
                    gamma=_num_or_none(gamma),
                    gain=_num_or_none(gain),
                    saturation=_num_or_none(saturation))
                store.save(proj)
                return {"ok": True, "clip": made.to_dict()}
            if action == "duck":
                proj = store.load(name)
                proj.set_ducking(enabled=True,
                                 duck_gain=_num(duck_gain, "duck_gain",
                                               0.25))
                store.save(proj)
                return {"ok": True, "ducking": proj.ducking}
            if action == "render":
                proj = store.load(name)
                if not out:
                    return {"ok": False,
                            "error": "give an output path: "
                                     "action=render out=film.mp4"}
                return render_project(
                    proj, out, workdir=_film_workdir(context, name),
                    narration_wav=narration_wav or None,
                    bed_wav=bed_wav or None,
                    profile=profile or "workstation",
                    allow_full_res=_bool(allow_full_res))
            return {"ok": False,
                    "error": f"unknown filmcraft action {action!r}"}
        except (FilmError, ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "effectcraft",
        description=(
            "Devon's own motion graphics compositor (EffectCraft "
            "port): compositions, layers, keyframes, raster effects, "
            "safe value expressions, and a 3D plate camera. "
            "action=create makes a composition (name=, width=, "
            "height=, fps=, duration=); action=list lists "
            "compositions; action=show shows one (name=); "
            "action=add_layer adds a layer (name=, kind=solid|text|"
            "image|shape, color=, text=, image_path=, size=, blend=, "
            "opacity=); action=keyframe animates a layer property "
            "(name=, layer= index, property=, time=, value=, "
            "easing=); action=expression drives a property from a "
            "safe expression (name=, layer=, property=, expr=); "
            "action=effect applies a raster effect to a layer "
            "(name=, layer=, effect=, params= JSON); action=camera "
            "sets the composition's 3D camera (name=, position=, "
            "rotation=, fov_y=); action=render renders the "
            "composition (name=, out=, audio=); action=list_effects "
            "lists every effect with a real implementation; "
            "action=delete drops a composition (name=); "
            "action=import_aep probes an After Effects .aep/.aepx/.ffx "
            "project (image_path= or name= path) and reports recovered "
            "composition/item names — probe only, no fake conversion."
        ),
        capability=Capability.MEDIA,
    )
    def effectcraft_tool(
        action: str = "list_effects",
        name: str = "",
        layer: Any = None,
        kind: str = "",
        color: Any = None,
        text: str = "",
        image_path: str = "",
        size: Any = None,
        blend: str = "normal",
        opacity: Any = None,
        property: str = "",
        time: Any = None,
        value: Any = None,
        easing: str = "smooth",
        expr: str = "",
        effect: str = "",
        params: Any = None,
        position: Any = None,
        rotation: Any = None,
        fov_y: Any = None,
        out: str = "",
        audio: str = "",
        width: Any = None,
        height: Any = None,
        fps: Any = None,
        duration: Any = None,
    ) -> dict[str, Any]:
        store = _comp_store(context)
        action = (action or "list_effects").strip().lower()
        name = name.strip() if isinstance(name, str) else name
        try:
            if action == "import_aep":
                from ..media.effects.aep import AepError, probe_file

                target = image_path or name
                if not target:
                    return {"ok": False,
                            "error": "import_aep needs image_path=<.aep file>"}
                try:
                    probe = probe_file(target)
                except AepError as exc:
                    return {"ok": False, "error": str(exc)}
                return {"ok": True, "kind": probe.kind,
                        "path": probe.path,
                        "file_size": probe.file_size,
                        "chunk_count": probe.chunk_count,
                        "names": list(probe.names),
                        "items": list(getattr(probe, "items", ()) or ()),
                        "note": "probe/recovery only — compositions are "
                                "named, not converted"}
            if action == "list_effects":
                return {"ok": True, "effects": [
                    {"name": n, "params": fx_effects.effect_params(n)}
                    for n in fx_effects.list_effects()]}
            if action == "list":
                return {"ok": True,
                        "compositions": [
                            {"name": n,
                             **_composition_summary(store.load(n))}
                            for n in store.list_names()]}
            if action == "create":
                if not name:
                    return {"ok": False,
                            "error": "give a composition name: "
                                     "action=create name=comp1"}
                if name in store.list_names():
                    return {"ok": False,
                            "error": f"composition {name!r} already exists"}
                comp = Composition(
                    width=int(_num(width, "width", 1920)),
                    height=int(_num(height, "height", 1080)),
                    fps=_num(fps, "fps", 24.0),
                    duration=_num(duration, "duration", 1.0))
                store.save(name, comp)
                return {"ok": True, "name": name,
                        "composition": _composition_summary(comp)}
            if action == "show":
                comp = store.load(name)
                return {"ok": True, "name": name,
                        "composition": _composition_summary(comp)}
            if action == "delete":
                if store.delete(name):
                    return {"ok": True, "deleted": name}
                return {"ok": False, "error": f"no composition {name!r}"}
            if action == "add_layer":
                comp = store.load(name)
                layer_obj = _layer_from_args(
                    kind=kind or "solid", color=color, text=text,
                    image_path=image_path, size=size, blend=blend,
                    opacity=opacity)
                comp.add_layer(layer_obj)
                store.save(name, comp)
                return {"ok": True, "name": name,
                        "layers": len(comp.layers)}
            if action in ("keyframe", "expression", "effect"):
                comp = store.load(name)
                layer_obj = _layer_at(comp, layer)
                if action == "keyframe":
                    _set_keyframe(layer_obj, property,
                                  _num(time, "time"),
                                  _num(value, "value"),
                                  easing or "smooth")
                elif action == "expression":
                    _set_expression(layer_obj, property, expr)
                else:
                    params_dict = dict(_json_arg(params, "params") or {})
                    # validate now, not at render time: apply the
                    # effect to a 1x1 image with these params
                    from PIL import Image as _Image
                    fx_effects.apply_effect(
                        effect, _Image.new("RGB", (1, 1)), params_dict)
                    layer_obj.effects.append({
                        "name": effect, "params": params_dict})
                store.save(name, comp)
                return {"ok": True, "name": name, "action": action}
            if action == "camera":
                comp = store.load(name)
                pos = _json_arg(position, "position") or (0.0, 0.0, 500.0)
                rot = _json_arg(rotation, "rotation") or (0.0, 0.0, 0.0)
                comp.camera = Camera3D(
                    position=tuple(float(v) for v in pos),
                    rotation=tuple(float(v) for v in rot),
                    fov_y=_num(fov_y, "fov_y", 40.0))
                store.save(name, comp)
                return {"ok": True, "name": name,
                        "camera": comp.camera.to_dict()}
            if action == "render":
                comp = store.load(name)
                if not out:
                    return {"ok": False,
                            "error": "give an output path: "
                                     "action=render out=comp.mp4"}
                report = render_composition_video(
                    comp, out, workdir=_comp_workdir(context, name),
                    audio=audio or None)
                return report
            return {"ok": False,
                    "error": f"unknown effectcraft action {action!r}"}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}


def _num_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return _num(value, "value")


def _strict_int(value: Any, what: str) -> int:
    """An integer with no silent truncation: bools, NaN/inf and
    fractional floats are refused, integral values pass."""
    if isinstance(value, bool):
        raise ValueError(f"{what} must be an integer, got {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        raise ValueError(f"{what} must be an integer, got {value!r}")
    if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        return int(value.strip())
    raise ValueError(f"{what} must be an integer, got {value!r}")


def _layer_at(comp: Composition, index: Any) -> Layer:
    if index is None or index == "":
        raise ValueError("give a layer index: layer=0")
    i = _strict_int(index, "layer")
    if not 0 <= i < len(comp.layers):
        raise ValueError(
            f"layer {i} out of range (composition has "
            f"{len(comp.layers)} layer(s))")
    return comp.layers[i]


def _layer_from_args(*, kind: str, color: Any, text: str,
                     image_path: str, size: Any, blend: str,
                     opacity: Any) -> Layer:
    rgb = (0, 0, 0)
    if color is not None and color != "":
        parsed = _json_arg(color, "color")
        if isinstance(parsed, (list, tuple)) and len(parsed) == 3:
            rgb = tuple(_strict_int(c, "color channel")
                        for c in parsed)
            if any(c < 0 or c > 255 for c in rgb):
                raise ValueError("color channels must be 0..255")
        else:
            raise ValueError("color must be [r, g, b]")
    layer_size = None
    if size is not None and size != "":
        parsed = _json_arg(size, "size")
        if isinstance(parsed, (list, tuple)) and len(parsed) == 2:
            layer_size = (_strict_int(parsed[0], "size width"),
                          _strict_int(parsed[1], "size height"))
            if layer_size[0] <= 0 or layer_size[1] <= 0:
                raise ValueError("size must be positive")
        else:
            raise ValueError("size must be [width, height]")
    op: float | PropertyTrack = 1.0
    if opacity is not None and opacity != "":
        op = _num(opacity, "opacity")
        if not 0.0 <= op <= 1.0:
            raise ValueError("opacity must be in [0, 1]")
    return Layer(kind=kind, color=rgb, text=text,
                 image_path=image_path or None, size=layer_size,
                 blend=blend or "normal", opacity=op)


def _set_keyframe(layer_obj: Layer, prop: str, t: float, value: float,
                  easing: str) -> None:
    if prop == "opacity":
        track = layer_obj.opacity
        if not isinstance(track, PropertyTrack):
            track = PropertyTrack("opacity")
            layer_obj.opacity = track
        track.add(t, value, easing)
        return
    track = layer_obj.transform.get(prop)
    if not isinstance(track, PropertyTrack):
        track = PropertyTrack(prop)
        layer_obj.transform[prop] = track
    track.add(t, value, easing)


def _set_expression(layer_obj: Layer, prop: str, expr: str) -> None:
    if not expr.strip():
        raise ValueError("give an expression: expr='time * 10'")
    if prop == "opacity":
        track = layer_obj.opacity
        if not isinstance(track, PropertyTrack):
            track = PropertyTrack("opacity")
            layer_obj.opacity = track
        track.set_expression(expr)
        return
    track = layer_obj.transform.get(prop)
    if not isinstance(track, PropertyTrack):
        track = PropertyTrack(prop)
        layer_obj.transform[prop] = track
    track.set_expression(expr)


# ── Wave 169: composed parity query ───────────────────────────────
# One query surface over the same film timeline + compositor organs
# the brain tools route to — no second editor. Reads page rows;
# writes delegate exactly and save only on success. Validation is
# complete before any store/file is touched; with home, media and
# outputs confine to <home>/workspace and the project/composition
# stores live under <home> exactly as the tools' stores do.

FILMCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "projects", "show", "tracks",
    "clips", "transitions", "markers", "validate", "effects",
    "compositions", "comp_show", "layers", "probe_aep",
    "create", "add_clip", "insert", "split", "trim", "lift",
    "extract", "ripple_delete", "transition", "title", "caption",
    "marker", "grade", "duck", "export_srt", "render", "delete",
    "comp_create", "comp_add_layer", "comp_keyframe",
    "comp_expression", "comp_effect", "comp_camera",
    "comp_preview", "comp_render", "comp_delete",
)
_FQ_READS = FILMCRAFT_QUERY_ACTIONS[:15]
_FQ_WRITES = FILMCRAFT_QUERY_ACTIONS[15:]
_FQ_PROVENANCE = (
    "local film timeline organ (nomorals.media.film: multi-track "
    "edit algebra, transitions, titles, captions, grade, ducking, "
    "render queue) + motion compositor organ "
    "(nomorals.media.effects: compositions, layers, keyframes, "
    "expressions, raster effects, 3D camera, .aep probe), "
    "offline; stores under home, media confined to the workspace")
_FQ_PROPERTIES = ("opacity", "position_x", "position_y", "scale",
                  "rotation")
_FQ_OUT_EXTS = {"export_srt": (".srt",), "render": (".mp4",),
                "comp_preview": (".png",), "comp_render": (".mp4",)}


def _fq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _FQ_PROVENANCE}


def _fq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _fq_catalogue():
    detail = {
        "status": "organs + actions named, nothing touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "projects": "paged film projects in the store",
        "show": "one film project: canvas, tracks, duration",
        "tracks": "paged tracks of a project",
        "clips": "paged clips (track filter optional)",
        "transitions": "paged transitions of a project",
        "markers": "paged markers of a project",
        "validate": "structural problems, paged ([] = clean)",
        "effects": "paged raster effects (effect filter optional)",
        "compositions": "paged compositions in the store",
        "comp_show": "one composition: canvas, layers, camera",
        "layers": "paged layers of a composition",
        "probe_aep": "probe a workspace .aep/.aepx/.ffx, names only",
        "create": "make a film project (name, width, height, fps)",
        "add_clip": "add a clip (track, source, at, duration)",
        "insert": "ripple-insert a clip, later clips shift",
        "split": "split a clip at a timeline time",
        "trim": "trim a clip edge by a delta (ripple optional)",
        "lift": "remove a clip, leaving a gap",
        "extract": "remove a clip and close its track's gap",
        "ripple_delete": "remove a clip, sync-locked tracks close too",
        "transition": "join two adjacent clips (kind, duration)",
        "title": "add a title clip (track, text, at, duration)",
        "caption": "add a caption clip from timed words",
        "marker": "add a named marker (time, label)",
        "grade": "grade a clip (lift/gamma/gain/saturation)",
        "duck": "set bed ducking (duck_gain)",
        "export_srt": "write the captions as a workspace .srt",
        "render": "render the project to a workspace .mp4",
        "delete": "drop a film project",
        "comp_create": "make a composition (name, canvas, duration)",
        "comp_add_layer": "add a solid/text/image/shape/html layer",
        "comp_keyframe": "keyframe a layer property at a time",
        "comp_expression": "drive a layer property by expression",
        "comp_effect": "apply a raster effect to a layer",
        "comp_camera": "set the composition 3D camera",
        "comp_preview": "render one frame to a workspace .png",
        "comp_render": "render the composition to a workspace .mp4",
        "comp_delete": "drop a composition",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _FQ_WRITES}
            for n in FILMCRAFT_QUERY_ACTIONS]


def _fq_resolve(raw, workspace, field):
    """Confine ``raw`` to the workspace without touching the disk."""
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace / path
    path = path.resolve()
    if workspace not in path.parents:
        raise ValueError(f"{field} escapes the workspace: {raw!r}")
    return path


def _fq_vec(value, what, count):
    parsed = _json_arg(value, what)
    if not isinstance(parsed, (list, tuple)) \
            or len(parsed) != count:
        raise ValueError(f"{what} must be a list of {count} numbers")
    return tuple(_num(v, what) for v in parsed)


def _fq_color(value):
    parsed = _json_arg(value, "color")
    if not isinstance(parsed, (list, tuple)) or len(parsed) != 3:
        raise ValueError("color must be [r, g, b]")
    rgb = tuple(_strict_int(c, "color channel") for c in parsed)
    if any(c < 0 or c > 255 for c in rgb):
        raise ValueError("color channels must be 0..255")
    return rgb


def _fq_words(value):
    parsed = _json_arg(value, "words")
    if not isinstance(parsed, list) or not parsed:
        raise ValueError(
            "words must be a list of {text, start, end}")
    words = []
    for row in parsed:
        if not isinstance(row, dict) \
                or not str(row.get("text") or "").strip():
            raise ValueError(
                "each caption word needs text, start and end")
        start = _num(row.get("start"), "word start")
        end = _num(row.get("end"), "word end")
        if start < 0 or end <= start:
            raise ValueError(
                "caption word needs 0 <= start < end")
        words.append({"text": str(row["text"]), "start": start,
                      "end": end})
    return words


def filmcraft_query(action="status", *, home="", name="", track="",
                    source="", at=None, duration=None, kind="",
                    start=None, gain=None, speed=None, clip="",
                    edge="", delta=None, ripple=None, from_id="",
                    to_id="", align="", text="", words=None,
                    time=None, label="", lift=None, gamma=None,
                    saturation=None, duck_gain=None, enabled=None,
                    out="", narration_wav="", bed_wav="",
                    profile="", allow_full_res=None, width=None,
                    height=None, fps=None, layer=None, color=None,
                    image_path="", size=None, blend="",
                    opacity=None, font_size=None, shape="",
                    html="", property="", value=None, easing="",
                    expr="", effect="", params=None, position=None,
                    rotation=None, fov_y=None, audio="",
                    limit=20, offset=0):
    """Composed filmcraft surface; validation before any touch."""
    if not isinstance(action, str):
        return _fq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in FILMCRAFT_QUERY_ACTIONS:
        return _fq_err(
            f"unknown filmcraft action {action!r} — one of "
            f"{', '.join(FILMCRAFT_QUERY_ACTIONS)}", action=action)
    try:
        v = _fq_validate(locals())
    except ValueError as exc:
        return _fq_err(str(exc), action=action)
    base = {"ok": True, "action": action,
            "actions": list(FILMCRAFT_QUERY_ACTIONS),
            "post_only": list(_FQ_WRITES),
            "provenance": _FQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "note": (
            "film: projects/show/tracks/clips/transitions/markers/"
            "validate read paged; create/add_clip/insert/split/trim/"
            "lift/extract/ripple_delete/transition/title/caption/"
            "marker/grade/duck/export_srt/render/delete write. "
            "compositor: compositions/comp_show/layers/effects/"
            "probe_aep read; comp_create/comp_add_layer/"
            "comp_keyframe/comp_expression/comp_effect/comp_camera/"
            "comp_preview/comp_render/comp_delete write. Media and "
            "outputs live in the workspace.")}
    if action == "actions":
        cat = _fq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_fq_page(cat, limit, offset)}
    if action == "effects":
        names = fx_effects.list_effects()
        if v["effect"]:
            names = [n for n in names if n == v["effect"]]
        rows = [{"name": n, "params": fx_effects.effect_params(n)}
                for n in names]
        return {**base, "effects": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}
    try:
        return _fq_run(action, v, base, limit, offset)
    except _FqRefused as exc:
        return _fq_err(str(exc), kind=exc.kind, action=action)


class _FqRefused(Exception):
    def __init__(self, message, kind="refused"):
        super().__init__(message)
        self.kind = kind


def _fq_validate(a):
    """Every static check, before a store or file is touched.
    Returns the validated value dict the runner consumes."""
    action = a["action"]
    for nm in ("limit", "offset"):
        if isinstance(a[nm], bool) or not isinstance(a[nm], int):
            raise ValueError(f"{nm} must be an integer")
    if a["limit"] < 1 or a["offset"] < 0:
        raise ValueError("limit must be >= 1 and offset >= 0")
    v = {}
    for nm in ("home", "name", "track", "source", "kind", "clip",
               "edge", "from_id", "to_id", "align", "text", "label",
               "out", "narration_wav", "bed_wav", "profile",
               "image_path", "blend", "shape", "html", "property",
               "easing", "expr", "effect", "audio"):
        raw = a[nm]
        if raw is not None and not isinstance(raw, str):
            raise ValueError(f"{nm} must be a string")
        v[nm] = (raw or "").strip() if nm != "text" else (raw or "")
    v["kind"] = v["kind"].lower()
    v["edge"] = v["edge"].lower() or "out"
    v["align"] = v["align"].lower() or "center"
    v["blend"] = v["blend"].lower() or "normal"
    v["easing"] = v["easing"].lower() or "smooth"
    v["property"] = v["property"].lower()
    v["effect"] = v["effect"].lower()
    home = Path(v["home"]).expanduser() if v["home"] \
        else Path.home() / ".nomorals"
    v["home_path"] = home
    workspace = (home / "workspace").resolve()
    v["workspace"] = workspace

    name_needed = action not in (
        "status", "home", "actions", "projects", "effects",
        "compositions", "probe_aep")
    if name_needed:
        if not v["name"]:
            raise ValueError(f"{action} needs name=<project>")
        if any(c in v["name"] for c in "/\\\0") \
                or v["name"] in (".", ".."):
            raise ValueError(f"bad project name {v['name']!r}")

    # Numbers: any supplied field must be honest, then per-action
    # presence and range.
    for nm in ("width", "height", "font_size", "layer"):
        v[nm] = None if a[nm] is None else _strict_int(a[nm], nm)
    for nm in ("fps", "duration", "at", "start", "gain", "speed",
               "delta", "time", "lift", "gamma", "saturation",
               "duck_gain", "opacity", "fov_y", "value"):
        v[nm] = None if a[nm] is None else _num(a[nm], nm)
    for nm in ("width", "height", "font_size"):
        if v[nm] is not None and v[nm] <= 0:
            raise ValueError(f"{nm} must be > 0")
    if v["layer"] is not None and v["layer"] < 0:
        raise ValueError("layer must be >= 0")
    for nm in ("fps", "duration", "speed"):
        if v[nm] is not None and v[nm] <= 0:
            raise ValueError(f"{nm} must be > 0")
    for nm in ("at", "start", "time"):
        if v[nm] is not None and v[nm] < 0:
            raise ValueError(f"{nm} must be >= 0")
    if v["gamma"] is not None and v["gamma"] <= 0:
        raise ValueError("gamma must be > 0")
    if v["opacity"] is not None and not 0.0 <= v["opacity"] <= 1.0:
        raise ValueError("opacity must be in [0, 1]")
    if v["fov_y"] is not None and not 0.0 < v["fov_y"] < 180.0:
        raise ValueError("fov_y must be in (0, 180)")
    v["ripple"] = _bool(a["ripple"])
    v["allow_full_res"] = _bool(a["allow_full_res"])
    v["enabled"] = _bool(a["enabled"], True)

    def need(*fields):
        for nm in fields:
            if v[nm] is None or v[nm] == "":
                raise ValueError(f"{action} needs {nm}=<value>")

    if action in ("create", "comp_create"):
        v["width"] = v["width"] or 1920
        v["height"] = v["height"] or 1080
        v["fps"] = v["fps"] or 24.0
        if action == "comp_create":
            v["duration"] = v["duration"] or 1.0
    if action in ("add_clip", "insert"):
        need("track", "source", "at", "duration")
        if v["kind"] and v["kind"] not in CLIP_KINDS:
            raise ValueError(
                f"kind must be one of {CLIP_KINDS}, "
                f"got {v['kind']!r}")
        v["start"] = v["start"] or 0.0
        v["gain"] = 1.0 if v["gain"] is None else v["gain"]
        v["speed"] = v["speed"] or 1.0
        if v["kind"] not in ("composition", "solid", "title",
                             "caption"):
            v["source_path"] = str(_fq_resolve(
                v["source"], workspace, "source"))
    if action == "split":
        need("clip", "at")
    if action == "trim":
        need("clip", "delta")
        if v["edge"] not in ("in", "out"):
            raise ValueError("edge must be 'in' or 'out'")
    if action in ("lift", "extract", "ripple_delete"):
        need("clip")
    if action == "transition":
        need("from_id", "to_id", "duration")
        if v["from_id"] == v["to_id"]:
            raise ValueError(
                "a transition joins two different clips")
        v["kind"] = v["kind"] or "cross_dissolve"
        if v["kind"] not in TRANSITION_KINDS:
            raise ValueError(
                f"transition kind must be one of "
                f"{TRANSITION_KINDS}, got {v['kind']!r}")
        if v["align"] not in TRANSITION_ALIGNS:
            raise ValueError(
                f"align must be one of {TRANSITION_ALIGNS}")
    if action == "title":
        need("track", "at", "duration")
        if not v["text"].strip():
            raise ValueError("title needs text=<words>")
        v["font_size"] = v["font_size"] or 48
        v["color"] = _fq_color(a["color"]) \
            if a["color"] is not None else (255, 255, 255)
    if action == "caption":
        need("track")
        v["words"] = _fq_words(a["words"])
    if action == "marker":
        need("time")
        if a["color"] is not None \
                and not isinstance(a["color"], str):
            raise ValueError("marker color must be a colour name")
        v["marker_color"] = (a["color"] or "yellow") \
            if isinstance(a["color"], str) else "yellow"
        v["marker_kind"] = v["kind"] or "comment"
    if action == "grade":
        need("clip")
        if all(v[nm] is None for nm in
               ("lift", "gamma", "gain", "saturation")):
            raise ValueError(
                "grade needs at least one of lift, gamma, gain, "
                "saturation")
    if action == "duck":
        v["duck_gain"] = 0.25 if v["duck_gain"] is None \
            else v["duck_gain"]
    if action in _FQ_OUT_EXTS:
        need("out")
        exts = _FQ_OUT_EXTS[action]
        if not v["out"].lower().endswith(exts):
            raise ValueError(
                f"out must end in {' or '.join(exts)}")
        v["out_path"] = _fq_resolve(v["out"], workspace, "out")
    if action == "render":
        for nm in ("narration_wav", "bed_wav"):
            if v[nm]:
                v[nm + "_path"] = str(_fq_resolve(
                    v[nm], workspace, nm))
        v["profile"] = v["profile"] or "workstation"
    if action == "comp_render" and v["audio"]:
        v["audio_path"] = str(_fq_resolve(
            v["audio"], workspace, "audio"))
    if action == "comp_preview":
        v["time"] = v["time"] or 0.0
    if action == "probe_aep":
        need("source")
        if not v["source"].lower().endswith(
                (".aep", ".aepx", ".ffx")):
            raise ValueError(
                "source must end in .aep, .aepx or .ffx")
        v["source_path"] = _fq_resolve(
            v["source"], workspace, "source")
    if action == "effects" and v["effect"] \
            and v["effect"] not in fx_effects.list_effects():
        raise ValueError(f"unknown effect {v['effect']!r}")
    if action == "comp_add_layer":
        v["kind"] = v["kind"] or "solid"
        if v["kind"] not in LAYER_KINDS:
            raise ValueError(
                f"layer kind must be one of {LAYER_KINDS}, "
                f"got {v['kind']!r}")
        if v["blend"] not in BLEND_MODES:
            raise ValueError(
                f"blend must be one of {BLEND_MODES}")
        if v["kind"] == "image":
            raw = v["image_path"] or v["source"]
            if not raw:
                raise ValueError(
                    "an image layer needs image_path=<workspace "
                    "image>")
            v["image_path"] = str(_fq_resolve(
                raw, workspace, "image_path"))
        if v["kind"] == "text" and not v["text"].strip():
            raise ValueError("a text layer needs text=<words>")
        if v["kind"] == "html" and not (v["html"] or v["text"]):
            raise ValueError("an html layer needs html=<page>")
        v["color"] = _fq_color(a["color"]) \
            if a["color"] is not None else (0, 0, 0)
        if a["size"] is not None:
            size = _fq_vec(a["size"], "size", 2)
            v["size"] = tuple(_strict_int(s, "size") for s in size)
            if v["size"][0] <= 0 or v["size"][1] <= 0:
                raise ValueError("size must be positive")
        else:
            v["size"] = None
        v["opacity"] = 1.0 if v["opacity"] is None else v["opacity"]
        v["font_size"] = v["font_size"] or 48
    if action in ("comp_keyframe", "comp_expression",
                  "comp_effect"):
        need("layer")
    if action in ("comp_keyframe", "comp_expression"):
        if v["property"] not in _FQ_PROPERTIES:
            raise ValueError(
                f"property must be one of {_FQ_PROPERTIES}, "
                f"got {v['property']!r}")
    if action == "comp_keyframe":
        need("time", "value")
        if v["easing"] not in list_easings():
            raise ValueError(
                f"easing must be one of {tuple(list_easings())}")
    if action == "comp_expression":
        if not v["expr"]:
            raise ValueError("comp_expression needs expr=<formula>")
        from ..media.effects import expressions
        try:
            expressions.validate(v["expr"])
        except Exception as exc:  # noqa: BLE001 - named refusal
            raise ValueError(f"bad expression: {exc}") from exc
    if action == "comp_effect":
        need("effect")
        if v["effect"] not in fx_effects.list_effects():
            raise ValueError(f"unknown effect {v['effect']!r}")
        parsed = _json_arg(a["params"], "params") or {}
        if not isinstance(parsed, dict):
            raise ValueError("params must be a JSON object")
        v["params"] = parsed
        from PIL import Image as _Image
        try:
            fx_effects.apply_effect(
                v["effect"], _Image.new("RGB", (1, 1)), dict(parsed))
        except Exception as exc:  # noqa: BLE001 - validate now
            raise ValueError(
                f"bad {v['effect']} params: {exc}") from exc
    if action == "comp_camera":
        v["position"] = _fq_vec(a["position"], "position", 3) \
            if a["position"] is not None else (0.0, 0.0, 500.0)
        v["rotation"] = _fq_vec(a["rotation"], "rotation", 3) \
            if a["rotation"] is not None else (0.0, 0.0, 0.0)
        v["fov_y"] = 40.0 if v["fov_y"] is None else v["fov_y"]
    return v


def _fq_stores(v, *, create=False):
    """(film store, comp store); reads never create the roots."""
    settings = SimpleNamespace(home_path=v["home_path"])
    film_root = film_path(settings)
    comp_root = effects_path(settings)
    if not create and not film_root.is_dir() \
            and not comp_root.is_dir():
        return None, None
    film = FilmStore(film_root) if create or film_root.is_dir() \
        else None
    comp = CompositionStore(comp_root) \
        if create or comp_root.is_dir() else None
    return film, comp


def _fq_load_film(v):
    store, _comp = _fq_stores(v)
    if store is None:
        raise _FqRefused(f"no film project {v['name']!r}",
                         kind="not_found")
    try:
        return store, store.load(v["name"])
    except KeyError:
        raise _FqRefused(f"no film project {v['name']!r}",
                         kind="not_found") from None
    except ValueError as exc:
        raise _FqRefused(str(exc), kind="upstream") from exc


def _fq_load_comp(v):
    _film, store = _fq_stores(v)
    if store is None:
        raise _FqRefused(f"no composition {v['name']!r}",
                         kind="not_found")
    try:
        return store, store.load(v["name"])
    except KeyError:
        raise _FqRefused(f"no composition {v['name']!r}",
                         kind="not_found") from None
    except ValueError as exc:
        raise _FqRefused(str(exc), kind="upstream") from exc


def _fq_organ(fn):
    """Run an organ mutation; its refusal is named, never saved."""
    try:
        return fn()
    except FilmError as exc:
        msg = str(exc)
        kind = "not_found" if msg.startswith(
            ("no clip", "no track")) else "refused"
        raise _FqRefused(msg, kind=kind) from exc
    except ValueError as exc:
        msg = str(exc)
        kind = "not_found" if "out of range" in msg else "refused"
        raise _FqRefused(msg, kind=kind) from exc


def _fq_track_for(proj, name, kind):
    try:
        return proj.find_track(name)
    except FilmError:
        return proj.add_track(kind, name)


def _fq_run(action, v, base, limit, offset):
    name = v["name"]
    # ── film reads ──────────────────────────────────────────────
    if action == "projects":
        store, _c = _fq_stores(v)
        rows = []
        if store is not None:
            for stem in store.list_names():
                try:
                    rows.append(_project_summary(store.load(stem)))
                except (KeyError, ValueError):
                    continue
        return {**base, "projects": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}
    if action == "compositions":
        _f, store = _fq_stores(v)
        rows = []
        if store is not None:
            for stem in store.list_names():
                try:
                    rows.append({"name": stem, **_composition_summary(
                        store.load(stem))})
                except (KeyError, ValueError):
                    continue
        return {**base, "compositions": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}
    if action == "probe_aep":
        from ..media.effects.aep import AepError, probe_file
        if not v["source_path"].is_file():
            raise _FqRefused(f"no such file: {v['source']!r}",
                             kind="not_found")
        try:
            probe = probe_file(v["source_path"])
        except AepError as exc:
            raise _FqRefused(str(exc), kind="bad_input") from exc
        names = list(probe.names)
        return {**base, "kind": probe.kind, "path": probe.path,
                "file_size": probe.file_size,
                "chunk_count": probe.chunk_count,
                "names": names[offset:offset + limit],
                "items": list(probe.items),
                "note": "probe/recovery only — compositions are "
                        "named, not converted",
                **_fq_page(names, limit, offset)}
    if action in ("show", "tracks", "clips", "transitions",
                  "markers", "validate"):
        _store, proj = _fq_load_film(v)
        if action == "show":
            return {**base, "project": _project_summary(proj)}
        if action == "tracks":
            rows = [{"id": t.id, "kind": t.kind, "name": t.name,
                     "clips": len(t.items), "locked": t.locked,
                     "sync_locked": t.sync_locked,
                     "muted": t.muted} for t in proj.tracks]
            return {**base, "tracks": rows[offset:offset + limit],
                    **_fq_page(rows, limit, offset)}
        if action == "clips":
            tracks = proj.tracks
            if v["track"]:
                tracks = [_fq_organ(
                    lambda: proj.find_track(v["track"]))]
            rows = [{**c.to_dict(), "track": t.name,
                     "track_kind": t.kind}
                    for t in tracks for c in t.items]
            return {**base, "clips": rows[offset:offset + limit],
                    **_fq_page(rows, limit, offset)}
        if action == "transitions":
            rows = [t.to_dict() for t in proj.transitions]
            return {**base,
                    "transitions": rows[offset:offset + limit],
                    **_fq_page(rows, limit, offset)}
        if action == "markers":
            rows = [m.to_dict() for m in proj.markers]
            return {**base, "markers": rows[offset:offset + limit],
                    **_fq_page(rows, limit, offset)}
        problems = proj.validate()
        return {**base, "valid": not problems,
                "problems": problems[offset:offset + limit],
                **_fq_page(problems, limit, offset)}
    if action in ("comp_show", "layers"):
        _store, comp = _fq_load_comp(v)
        if action == "comp_show":
            return {**base, "name": name,
                    "composition": _composition_summary(comp)}
        rows = [{"index": i, **layer.to_dict()}
                for i, layer in enumerate(comp.layers)]
        return {**base, "layers": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}

    # ── film writes ─────────────────────────────────────────────
    if action == "create":
        store, _c = _fq_stores(v, create=True)
        if store._file(name).exists():
            raise _FqRefused(f"project {name!r} already exists")
        proj = FilmProject(name, width=v["width"],
                           height=v["height"], fps=v["fps"])
        store.save(proj)
        return {**base, "project": _project_summary(proj)}
    if action == "comp_create":
        _f, store = _fq_stores(v, create=True)
        if store._file(name).exists():
            raise _FqRefused(f"composition {name!r} already exists")
        comp = Composition(width=v["width"], height=v["height"],
                           fps=v["fps"], duration=v["duration"])
        store.save(name, comp)
        return {**base, "name": name,
                "composition": _composition_summary(comp)}
    if action == "delete":
        store, _proj = _fq_load_film(v)
        store.delete(name)
        return {**base, "deleted": name}
    if action == "comp_delete":
        store, _comp = _fq_load_comp(v)
        store.delete(name)
        return {**base, "deleted": name}

    if action in ("add_clip", "insert", "split", "trim", "lift",
                  "extract", "ripple_delete", "transition",
                  "title", "caption", "marker", "grade", "duck",
                  "export_srt", "render"):
        store, proj = _fq_load_film(v)
        if action in ("add_clip", "insert"):
            source = v.get("source_path") or v["source"]
            audio_exts = (".wav", ".mp3", ".flac", ".ogg", ".m4a",
                          ".aac", ".opus")
            track_kind = {"audio": "audio", "title": "title",
                          "caption": "caption",
                          "composition": "composition"}.get(
                              v["kind"],
                              "audio" if Path(source).suffix.lower()
                              in audio_exts else "video")
            tr = _fq_track_for(proj, v["track"], track_kind)
            fn = proj.insert_clip if action == "insert" \
                else proj.add_clip
            made = _fq_organ(lambda: fn(
                tr, source, at=v["at"], duration=v["duration"],
                start=v["start"], kind=v["kind"] or None,
                gain=v["gain"], **({"speed": v["speed"]}
                                   if action == "add_clip"
                                   else {})))
            store.save(proj)
            return {**base, "clip": made.to_dict(),
                    "project": _project_summary(proj)}
        if action == "split":
            first, second = _fq_organ(lambda: proj.split_clip(
                v["clip"], at_time=v["at"]))
            store.save(proj)
            return {**base, "first": first.to_dict(),
                    "second": second.to_dict()}
        if action == "trim":
            made = _fq_organ(lambda: proj.trim_clip(
                v["clip"], v["edge"], v["delta"],
                ripple=v["ripple"]))
            store.save(proj)
            return {**base, "clip": made.to_dict()}
        if action in ("lift", "extract", "ripple_delete"):
            fn = {"lift": proj.lift, "extract": proj.extract,
                  "ripple_delete": proj.ripple_delete}[action]
            removed = _fq_organ(lambda: fn(v["clip"]))
            store.save(proj)
            return {**base, "removed": removed.to_dict(),
                    "project": _project_summary(proj)}
        if action == "transition":
            made = _fq_organ(lambda: proj.add_transition(
                v["from_id"], v["to_id"], v["kind"], v["duration"],
                align=v["align"]))
            store.save(proj)
            return {**base, "transition": made.to_dict()}
        if action == "title":
            tr = _fq_track_for(proj, v["track"], "title")
            made = _fq_organ(lambda: proj.add_title(
                tr, v["text"], at=v["at"], duration=v["duration"],
                font_size=v["font_size"], color=v["color"]))
            store.save(proj)
            return {**base, "clip": made.to_dict()}
        if action == "caption":
            tr = _fq_track_for(proj, v["track"], "caption")
            made = _fq_organ(lambda: proj.add_caption(
                tr, v["words"]))
            store.save(proj)
            return {**base, "clip": made.to_dict()}
        if action == "marker":
            made = proj.add_marker(
                v["time"], v["label"] or "marker",
                color=v["marker_color"], kind=v["marker_kind"])
            store.save(proj)
            return {**base, "marker": made.to_dict()}
        if action == "grade":
            made = _fq_organ(lambda: proj.grade_clip(
                v["clip"], lift=v["lift"], gamma=v["gamma"],
                gain=v["gain"], saturation=v["saturation"]))
            store.save(proj)
            return {**base, "clip": made.to_dict()}
        if action == "duck":
            proj.set_ducking(enabled=v["enabled"],
                             duck_gain=v["duck_gain"])
            store.save(proj)
            return {**base, "ducking": proj.ducking}
        if action == "export_srt":
            out_path = export_srt(proj, v["out_path"])
            text = out_path.read_text(encoding="utf-8")
            return {**base, "out": str(out_path), "srt": text,
                    "size": out_path.stat().st_size}
        # render
        _f, comp_store = _fq_stores(v, create=True)
        workdir = film_path(SimpleNamespace(
            home_path=v["home_path"])).parent / "work" / name
        report = render_project(
            proj, v["out_path"], workdir=workdir,
            narration_wav=v.get("narration_wav_path"),
            bed_wav=v.get("bed_wav_path"), profile=v["profile"],
            allow_full_res=v["allow_full_res"],
            comp_store=comp_store)
        if not report.get("ok"):
            msg = str(report.get("error") or "render failed")
            kind = "not_found" if "not found" in msg else "upstream"
            raise _FqRefused(msg, kind=kind)
        return {**base, **report, "out": str(v["out_path"]),
                "size": v["out_path"].stat().st_size}

    # ── compositor writes ───────────────────────────────────────
    store, comp = _fq_load_comp(v)
    if action == "comp_add_layer":
        layer = _fq_organ(lambda: Layer(
            kind=v["kind"], color=v["color"], text=v["text"],
            font_size=v["font_size"],
            image_path=v["image_path"] or None, shape=v["shape"]
            or "rect", html=v["html"] or (v["text"]
                                          if v["kind"] == "html"
                                          else ""),
            size=v["size"], blend=v["blend"],
            opacity=v["opacity"]))
        comp.add_layer(layer)
        store.save(name, comp)
        return {**base, "name": name,
                "index": len(comp.layers) - 1,
                "layers": len(comp.layers),
                "layer": layer.to_dict()}
    if action in ("comp_keyframe", "comp_expression",
                  "comp_effect"):
        layer = _fq_organ(lambda: _layer_at(comp, v["layer"]))
        if action == "comp_keyframe":
            _fq_organ(lambda: _set_keyframe(
                layer, v["property"], v["time"], v["value"],
                v["easing"]))
        elif action == "comp_expression":
            _fq_organ(lambda: _set_expression(
                layer, v["property"], v["expr"]))
        else:
            layer.effects.append({"name": v["effect"],
                                  "params": v["params"]})
        store.save(name, comp)
        return {**base, "name": name, "layer": v["layer"]}
    if action == "comp_camera":
        comp.camera = Camera3D(position=v["position"],
                               rotation=v["rotation"],
                               fov_y=v["fov_y"])
        store.save(name, comp)
        return {**base, "name": name,
                "camera": comp.camera.to_dict()}
    if action == "comp_preview":
        if v["time"] > comp.duration:
            raise _FqRefused(
                f"preview time {v['time']}s is past the "
                f"composition duration {comp.duration}s",
                kind="bad_input")
        try:
            frame = render_composition(comp, v["time"])
        except FileNotFoundError as exc:
            raise _FqRefused(str(exc), kind="not_found") from exc
        except Exception as exc:  # noqa: BLE001 - named, not faked
            raise _FqRefused(f"preview failed: {exc}",
                             kind="upstream") from exc
        v["out_path"].parent.mkdir(parents=True, exist_ok=True)
        frame.convert("RGBA").save(v["out_path"], format="PNG")
        return {**base, "name": name, "out": str(v["out_path"]),
                "time": v["time"],
                "size": v["out_path"].stat().st_size}
    if action == "comp_render":
        workdir = effects_path(SimpleNamespace(
            home_path=v["home_path"])).parent / "work" / name
        try:
            report = render_composition_video(
                comp, v["out_path"], workdir=workdir,
                audio=v.get("audio_path"))
        except FileNotFoundError as exc:
            raise _FqRefused(str(exc), kind="not_found") from exc
        except Exception as exc:  # noqa: BLE001 - named, not faked
            raise _FqRefused(f"comp render failed: {exc}",
                             kind="upstream") from exc
        return {**base, **report, "name": name,
                "out": str(v["out_path"]),
                "size": v["out_path"].stat().st_size}
    raise _FqRefused(f"unhandled filmcraft action {action!r}",
                     kind="bad_input")  # pragma: no cover


def format_filmcraft_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Filmcraft: no result."
    if not out.get("ok"):
        return f"Filmcraft: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action in ("status", "home"):
        return ("Filmcraft timeline + compositor — projects/show/"
                "tracks/clips/validate and compositions/layers/"
                "effects read paged; create/add_clip/insert/split/"
                "trim/transition/title/caption/grade/render and "
                "comp layers/keyframes/effects/camera/preview write.")
    if action == "show":
        proj = out.get("project") or {}
        return (f"Film {proj.get('name')}: {proj.get('width')}x"
                f"{proj.get('height')} @ {proj.get('fps')}fps, "
                f"{proj.get('duration')}s, "
                f"{len(proj.get('tracks') or [])} track(s).")
    if action == "comp_show":
        comp = out.get("composition") or {}
        return (f"Composition {out.get('name')}: "
                f"{comp.get('width')}x{comp.get('height')} @ "
                f"{comp.get('fps')}fps, {comp.get('duration')}s, "
                f"{len(comp.get('layers') or [])} layer(s).")
    if action == "render":
        return (f"Rendered {out.get('project')} to "
                f"{out.get('out') or out.get('path')} "
                f"({out.get('duration')}s).")
    if action == "comp_render":
        return (f"Rendered composition {out.get('name')} to "
                f"{out.get('out')} ({out.get('frames')} frames).")
    if action == "comp_preview":
        return (f"Preview frame at {out.get('time')}s saved to "
                f"{out.get('out')}.")
    if action == "export_srt":
        return f"Captions written to {out.get('out')}."
    if action == "validate":
        if out.get("valid"):
            return "Film validates clean — no problems."
        return (f"Film has {out.get('total')} problem(s): "
                + "; ".join(out.get("problems") or []))
    if action in ("clips", "tracks", "transitions", "markers",
                  "projects", "compositions", "layers", "effects",
                  "actions"):
        return (f"Filmcraft {action}: {out.get('count')} of "
                f"{out.get('total')} shown.")
    if action in _FQ_WRITES:
        return f"Filmcraft {action}: done."
    return f"Filmcraft {action}: done."
