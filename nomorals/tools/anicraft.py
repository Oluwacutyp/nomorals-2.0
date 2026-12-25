"""AniCraft: design, play and publish 2D vector animations (AniCraft
port of storytold/anicraft — an open-source clean-room 2D animation
editor in Rust).

A thin surface over :mod:`nomorals.media.animation` — the organ owns
the ``.acraft`` codec, the document model, the Penner easings, the
timeline evaluator, the PIL renderer, the publish formats and the
preset library; the tool only routes arguments and shapes the reply.
Pure local work, stdlib + numpy + PIL, no upload, no retention.
Writes output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.animation import (
    AiClient,
    AnimationDocument,
    AnimationEditor,
    AnimationError,
    ConsentLedger,
    Easing,
    Element,
    Role,
    build_preset,
    evaluate,
    list_presets,
    publish,
    render_frame,
    search_presets,
)
from ..media.animation import run_parity as run_animation_parity
from ..media.animation import (
    verify_attribution as verify_animation_attribution,
)
from ..media.animation.xfl import export_xfl, import_xfl

__all__ = ["register", "anicraft_query",
           "format_anicraft_query", "ANICRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "tween", "set", "play",
            "render", "publish", "library", "preset", "suggest",
            "import", "export", "parity", "attribution")

_LEDGER = ConsentLedger()


def _load(sources: list[str]) -> tuple[AnimationDocument, Path]:
    if not sources:
        raise ValueError("anicraft needs a source file")
    path = Path(sources[0])
    if not path.is_file():
        raise ValueError(f"anicraft source not found: {path}")
    try:
        return AnimationDocument.parse(path.read_bytes()), path
    except AnimationError as exc:
        raise ValueError(str(exc)) from exc


def _save(doc: AnimationDocument, sources: list[str],
          output: str) -> Path:
    target = Path(output) if output else Path(sources[0])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(doc.to_bytes())
    return target


def _parse_params(params: dict | None) -> dict:
    return dict(params or {})


def _anicraft_run(action: str = "inspect",
                  sources: list[str] | None = None,
                  output: str = "", kind: str = "",
                  node: str = "", nodes: str | list[str] | None = None,
                  x: float = 0.0, y: float = 0.0,
                  value: Any = None, command: str = "",
                  params: dict | None = None,
                  title: str = "") -> dict[str, Any]:
    """Exact organ the brain tool runs; query delegates here."""
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown anicraft action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if action == "parity":
        result = run_animation_parity()
        result.setdefault("ok", not result.get("failed"))
        result["reply"] = (
            f"anicraft parity: {result['passed']} passed, "
            f"{result['failed']} failed.")
        return result
    if action == "attribution":
        result = verify_animation_attribution()
        result.setdefault("ok", not result.get("failed"))
        result["reply"] = (
            f"anicraft attribution: {result['verified']} verified, "
            f"{result['failed']} failed, {result['skipped']} skipped, "
            f"{result['noted']} noted.")
        return result
    if action == "library":
        query = str(value or "")
        presets = search_presets(query) if query else list_presets()
        return {"presets": presets,
                "reply": f"{len(presets)} presets"
                         + (f" matching {query!r}." if query else ".")}
    if action == "preset":
        preset_id = str(value or "")
        if not preset_id:
            raise ValueError("anicraft preset needs value=<id>")
        if not output:
            raise ValueError("anicraft preset needs output=<path>")
        doc = build_preset(preset_id)
        target = _save(doc, sources, output)
        return {"preset": preset_id,
                "frames": doc.scenes[0].timeline.frame_count(),
                "output": str(target),
                "reply": f"built preset {preset_id} at {target}."}
    if action == "create":
        if not output:
            raise ValueError("anicraft create needs output=<path>")
        doc = AnimationDocument.create(title or "Untitled")
        target = _save(doc, sources, output)
        return {"output": str(target),
                "reply": f"created blank animation at {target}."}
    if action == "suggest":
        prompt = str(value or "")
        if not prompt:
            raise ValueError("anicraft suggest needs value=<prompt>")
        client = AiClient.standard("anicraft")
        role = Role.suggest_motion()
        status = client.status(role)
        if not status["available"]:
            return {"available": False, "reason": status["reason"],
                    "reply": f"motion suggestion unavailable: "
                             f"{status['reason']}"}
        plan = client.plan(role, {"prompt": prompt})
        job = client.start(plan, _LEDGER)
        snap = job.poll()
        result = snap.get("result", {})
        return {"suggestion": result, "reply": (
            f"suggested {result.get('preset')} with "
            f"{result.get('easing')} easing "
            f"({result.get('note', '')})")}
    if action == "import":
        if not sources:
            raise ValueError("anicraft import needs sources=[path.xfl]")
        if not output:
            raise ValueError("anicraft import needs output=<path>")
        try:
            doc = import_xfl(sources[0])
        except AnimationError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        skipped = getattr(doc, "_xfl_skipped", [])
        return {"output": str(target), "skipped": skipped,
                "reply": f"imported {sources[0]} as {target}"
                         + (f" ({len(skipped)} elements skipped)."
                            if skipped else ".")}
    doc, path = _load(sources)
    editor = AnimationEditor(doc)
    if action == "inspect":
        scene = doc.scenes[0]
        layers = [{"name": ly.name, "kind": ly.kind,
                   "keyframes": len(ly.keyframes)}
                  for ly in scene.timeline.layers]
        return {"title": doc.name, "fps": doc.fps,
                "scenes": [s.name for s in doc.scenes],
                "symbols": [s.name for s in doc.symbols],
                "layers": layers,
                "frames": scene.timeline.frame_count(),
                "reply": (f"{path}: animation {doc.name!r}, "
                          f"{len(scene.timeline.layers)} layers, "
                          f"{scene.timeline.frame_count()} frames.")}
    if action == "add":
        p = _parse_params(params)
        if kind in ("layer", ""):
            layer = editor.add_layer(str(value or "Layer"),
                                     kind=p.get("layer_kind", "normal"))
            _save(doc, sources, output)
            return {"layer_id": layer.id, "layer": layer.name,
                    "reply": f"added layer {layer.name!r}."}
        layer_id = int(node)
        if kind == "keyframe":
            kf = editor.add_keyframe(layer_id, int(x),
                                     int(p.get("duration", 12)),
                                     label=str(value or ""))
            _save(doc, sources, output)
            return {"start": kf.start, "duration": kf.duration,
                    "reply": f"added keyframe at {kf.start}."}
        if kind in ("rect", "ellipse", "text"):
            layer = doc.scene().timeline.layer_by_id(layer_id)
            kf = layer.keyframes[0] if layer.keyframes else \
                layer.add_keyframe(0, 12)
            if kind == "rect":
                el = Element.rect(x, y, float(p.get("w", 40.0)),
                                  float(p.get("h", 40.0)),
                                  fill=str(p.get("fill", "#000000")))
            elif kind == "ellipse":
                el = Element.ellipse(x, y, float(p.get("rx", 20.0)),
                                     float(p.get("ry", 20.0)),
                                     fill=str(p.get("fill", "#000000")))
            else:
                el = Element.text(str(value or ""), x, y,
                                  font_size=float(
                                      p.get("font_size", 24.0)))
            kf.add_element(el)
            _save(doc, sources, output)
            return {"element_id": el.id, "kind": kind,
                    "reply": f"added {kind} element {el.id}."}
        raise ValueError(f"anicraft add needs kind=<layer|keyframe|"
                         f"rect|ellipse|text>, got {kind!r}")
    if action == "tween":
        layer_id = int(node)
        start = int(value) if value is not None else 0
        layer = doc.scene().timeline.layer_by_id(layer_id)
        kf = next((k for k in layer.keyframes if k.start == start),
                  None)
        if kf is None:
            raise ValueError(
                f"no keyframe starting at {start} on layer "
                f"{layer.name!r}")
        easing = Easing.named(command or "linear")
        kf.tween_to(layer.keyframes[-1], easing=easing,
                    kind=kind or "classic")
        _save(doc, sources, output)
        return {"easing": easing.key(), "kind": kind or "classic",
                "reply": f"tweened keyframe {start} with "
                         f"{easing.label()}."}
    if action == "set":
        layer_id = int(node)
        layer = doc.scene().timeline.layer_by_id(layer_id)
        if kind == "opacity":
            layer.opacity = max(0.0, min(1.0, float(value)))
        elif kind == "visible":
            layer.visible = bool(value)
        elif kind == "ease":
            start = int(_parse_params(params).get("start", 0))
            editor.set_ease(layer_id, start,
                            Easing.named(str(value or "linear")))
        else:
            raise ValueError(
                "anicraft set needs kind=<ease|opacity|visible>")
        _save(doc, sources, output)
        return {"layer": layer.name,
                "reply": f"set {kind} on layer {layer.name!r}."}
    if action == "play":
        frame = int(value) if value is not None else 0
        dl = evaluate(doc, frame)
        return {"frame": frame, "items": len(dl.items),
                "notes": dl.notes,
                "reply": f"frame {frame}: {len(dl.items)} items."}
    if action == "render":
        p = _parse_params(params)
        frame = int(value) if value is not None else 0
        if not output:
            raise ValueError("anicraft render needs output=<path>")
        img, report = render_frame(doc, frame,
                                   onion=int(p.get("onion", 0)))
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        img.save(output)
        return {"output": output, "frame": frame,
                "unrendered": report["unrendered"],
                "reply": f"rendered frame {frame} to {output}."}
    if action == "publish":
        if not output:
            raise ValueError("anicraft publish needs output=<path>")
        p = _parse_params(params)
        report = publish(doc, kind or "gif", output,
                         start=int(p.get("start", 0)),
                         end=p.get("end"))
        return {"format": kind or "gif",
                "paths": report["paths"],
                "frame_count": report["frame_count"],
                "reply": (f"published {kind or 'gif'}: "
                          f"{report['frame_count']} frames to "
                          f"{report['paths'][0]}.")}
    if action == "export":
        if not output:
            raise ValueError("anicraft export needs output=<path.xfl>")
        target = export_xfl(doc, output)
        return {"output": str(target),
                "reply": f"exported XFL to {target}."}
    raise ValueError(f"unhandled anicraft action {action!r}")


def register(registry: Any) -> None:
    """Attach the anicraft family to a registry."""
    @registry.register(
        "anicraft",
        description=(
            "Design, play and publish 2D vector animations, local and "
            "uncapped — inspect animations, timelines and layers; add "
            "layers, keyframes and shapes (rect, ellipse, path, text, "
            "symbol instances); tween with the 27 Penner easings "
            "(Quad/Cubic/Quart/Quint/Sine/Back/Circ/Bounce/Elastic "
            "in/out/in-out, Classic slider, cubic Bezier, custom and "
            "sampled curves) plus per-group eases, shape tweens and "
            "motion paths; play the timeline to real frames; render "
            "frames with onion skinning; publish GIF, APNG, WebP, MP4, "
            "PNG sequences, sprite sheets, SVG and HTML; use the preset "
            "library (walk-cycle, bounce, fade-in, slide-in, pulse, "
            "typewriter); ask the local AI for a motion suggestion; "
            "import/export Adobe Animate XFL. AniCraft actions: "
            "inspect=<read the animation, sources=[path]>; create=<blank "
            "animation, output=<path>, title=<t>>; add=<add a layer, "
            "keyframe or shape, kind=<layer|keyframe|rect|ellipse|text>, "
            "node=<layer id>, x=<n>, y=<n>, value=<text|label>, "
            "params=<dict>>; tween=<tween a keyframe, node=<layer id>, "
            "value=<start frame>, kind=<classic|shape>, command=<easing "
            "name>>; set=<set an ease or a layer property, node=<layer "
            "id>, kind=<ease|opacity|visible>, value=<v>>; play=<evaluate "
            "a frame, value=<frame>>; render=<render frames to PNG, "
            "output=<path>, value=<frame>, params=<{onion: n}>>; publish=<"
            "publish a format, output=<path>, kind=<gif|mp4|pngseq|"
            "spritesheet|svg|png|html|webp|apng>, params=<{start, end}>>; "
            "library=<list/search presets, value=<query>>; preset=<build "
            "a preset animation, value=<id>, output=<path>>; suggest=<ask "
            "the local AI for a motion plan, value=<prompt>>; import=<"
            "import an XFL folder, sources=[path.xfl], output=<path>>; "
            "export=<export an XFL folder, sources=[path], output=<path."
            "xfl>>; parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. action=<"
            "inspect|create|add|tween|set|play|render|publish|library|"
            "preset|suggest|import|export|parity|attribution>; sources=<"
            "list of .acraft paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def anicraft_tool(action: str = "inspect",
                      sources: list[str] | None = None,
                      output: str = "", kind: str = "",
                      node: str = "", nodes: str | list[str] | None = None,
                      x: float = 0.0, y: float = 0.0,
                      value: Any = None, command: str = "",
                      params: dict | None = None,
                      title: str = "",
                      ) -> dict[str, Any]:
        return _anicraft_run(action=action, sources=sources,
                             output=output, kind=kind, node=node,
                             nodes=nodes, x=x, y=y, value=value,
                             command=command, params=params,
                             title=title)


# --- Wave 164: composed parity query -------------------------------------
# Same organ the brain tool runs (.acraft codec + timeline evaluator +
# PIL renderer + publish formats + preset library), composed into a
# paged, validated query + plain-words format so TG/WA/endpoint share
# one surface. No second animation editor, no second document store.

ANICRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "formats", "presets",
    "easings", "inspect", "layers", "scenes", "symbols", "library",
    "parity", "attribution", "create", "add", "tween", "set",
    "play", "render", "publish", "preset", "suggest", "import",
    "export",
)
_AC_CATALOGUE = (
    ("status", "actions/kinds/formats/presets named, no file touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("kinds", "paged add/tween/set kind catalogue"),
    ("formats", "paged publish-format catalogue"),
    ("presets", "paged preset-library catalogue"),
    ("easings", "paged Penner easing catalogue"),
    ("inspect", "animation inventory: layers/scenes/symbols/frames"),
    ("layers", "paged layers from an animation"),
    ("scenes", "paged scene names from an animation"),
    ("symbols", "paged symbol names from an animation"),
    ("library", "paged preset search"),
    ("parity", "machine-checked parity TOML"),
    ("attribution", "verify SHA-256 attribution DB"),
    ("create", "blank .acraft animation (write)"),
    ("add", "add layer/keyframe/rect/ellipse/text (write)"),
    ("tween", "tween a keyframe with an easing (write)"),
    ("set", "set ease/opacity/visible on a layer (write)"),
    ("play", "evaluate one frame: item count + notes"),
    ("render", "render one frame to PNG (write)"),
    ("publish", "publish gif/mp4/pngseq/spritesheet/svg/png/"
     "html/webp/apng (write)"),
    ("preset", "build a preset animation (write)"),
    ("suggest", "local-AI motion suggestion, honest unavailable"),
    ("import", "import an Adobe Animate XFL folder (write)"),
    ("export", "export an XFL folder (write)"),
)
_AC_KINDS = (
    ("add:layer", "add a layer"), ("add:keyframe", "add a keyframe"),
    ("add:rect", "add a rectangle"), ("add:ellipse", "add an ellipse"),
    ("add:text", "add text"), ("tween:classic", "classic tween"),
    ("tween:shape", "shape tween"), ("set:ease", "set layer ease"),
    ("set:opacity", "set layer opacity"),
    ("set:visible", "set layer visibility"),
)
_AC_FORMATS = (
    ("gif", "animated GIF"), ("mp4", "MP4 video"),
    ("pngseq", "PNG sequence"), ("spritesheet", "sprite sheet"),
    ("svg", "SVG"), ("png", "PNG"), ("html", "HTML player"),
    ("webp", "animated WebP"), ("apng", "animated PNG"),
)
_AC_ADD_KINDS = ("layer", "keyframe", "rect", "ellipse", "text")
_AC_PATH_ACTIONS = ("inspect", "layers", "scenes", "symbols", "add",
                    "tween", "set", "play", "render", "publish",
                    "import", "export")
_AC_WRITE_ACTIONS = ("create", "render", "publish", "preset",
                     "import", "export")
_AC_PROVENANCE = ("local .acraft organ: document model, Penner "
                  "easings, timeline evaluator, PIL renderer, "
                  "publish formats, preset library; frames/items "
                  "as evaluated, never invented")


def _ac_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _AC_PROVENANCE}


def _ac_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def anicraft_query(action="status", *, home="", path="", output="",
                   title="", kind="", value="", command="", node=0,
                   frame=0, x=0.0, y=0.0, amount=0.0, flag=True,
                   params=None, limit=20, offset=0, runner=None):
    """Composed anicraft surface; validation before any touch.

    ``home`` confines path/output to ``<home>/workspace`` (endpoint
    passes NM_HOME). ``runner(kwargs)`` injectable; default delegates
    to the exact brain-tool organ.
    """
    import math
    import os
    if not isinstance(action, str):
        return _ac_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in ANICRAFT_QUERY_ACTIONS:
        return _ac_err(
            f"unknown anicraft action {action!r} — one of "
            f"{', '.join(ANICRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("node", node), ("frame", frame)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _ac_err(f"{nm} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _ac_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if node < 0 or frame < 0:
        return _ac_err("node/frame must be >= 0", action=action)
    for nm, val in (("x", x), ("y", y), ("amount", amount)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _ac_err(f"{nm} must be a finite number",
                           action=action)
    if not isinstance(flag, bool):
        return _ac_err("flag must be a boolean", action=action)
    if params is not None and not isinstance(params, dict):
        return _ac_err("params must be an object", action=action)
    texts = {}
    for nm, val in (("home", home), ("path", path),
                    ("output", output), ("title", title),
                    ("kind", kind), ("value", value),
                    ("command", command)):
        if val is not None and not isinstance(val, str):
            return _ac_err(f"{nm} must be a string", action=action)
        texts[nm] = (val or "").strip()
    kind = texts["kind"].lower()
    if action == "add" and kind and kind not in _AC_ADD_KINDS:
        return _ac_err(f"add kind must be one of {_AC_ADD_KINDS}",
                       action=action)
    if action == "tween" and kind and kind not in ("classic", "shape"):
        return _ac_err("tween kind must be classic or shape",
                       action=action)
    if action == "set" and kind not in ("ease", "opacity", "visible"):
        return _ac_err("set kind must be ease, opacity or visible",
                       action=action)
    if action == "publish" and kind and kind not in dict(_AC_FORMATS):
        return _ac_err(
            f"publish kind must be one of {tuple(dict(_AC_FORMATS))}",
            action=action)
    if action in _AC_PATH_ACTIONS and not texts["path"]:
        return _ac_err(f"{action} needs a .acraft path",
                       action=action)
    if action in _AC_WRITE_ACTIONS and not texts["output"]:
        return _ac_err(f"{action} needs an output path",
                       action=action)
    if action in ("add", "tween", "set") and not (
            action == "add" and kind in ("", "layer")) and not node:
        return _ac_err(f"{action} needs a layer node id",
                       action=action)
    if action == "set" and kind == "opacity" \
            and not 0.0 <= amount <= 1.0:
        return _ac_err("opacity amount must be 0..1", action=action)
    if action == "preset":
        if not texts["value"]:
            return _ac_err("preset needs a preset id in value",
                           action=action)
        if texts["value"] not in list_presets():
            return _ac_err(
                f"unknown preset {texts['value']!r} — one of "
                f"{list_presets()}", action=action)
    if action == "suggest" and not texts["value"]:
        return _ac_err("suggest needs a prompt in value",
                       action=action)
    for easing_name in ((texts["command"],) if action == "tween"
                        else (texts["value"],)
                        if action == "set" and kind == "ease"
                        else ()):
        try:
            Easing.named(easing_name or "linear")
        except Exception:  # noqa: BLE001 - named bad_input
            return _ac_err(f"unknown easing {easing_name!r}",
                           action=action)
    if texts["home"]:
        base = os.path.realpath(
            os.path.join(texts["home"], "workspace"))
        for nm in ("path", "output"):
            raw = texts[nm]
            if not raw:
                continue
            cand = raw if os.path.isabs(raw) else os.path.join(
                base, raw)
            cand = os.path.realpath(cand)
            if cand != base and not cand.startswith(base + os.sep):
                return _ac_err(f"{nm} path escapes the workspace",
                               action=action)
            texts[nm] = cand
    base_out = {"ok": True, "action": action,
                "provenance": _AC_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(ANICRAFT_QUERY_ACTIONS),
                "kinds": [n for n, _ in _AC_KINDS],
                "formats": [n for n, _ in _AC_FORMATS],
                "presets": list_presets(),
                "note": "inspect/play read a .acraft; "
                        "create/add/tween/set/render/publish write."}
    if action in ("actions", "kinds", "formats", "presets",
                  "easings"):
        if action == "presets":
            rows = [{"name": n, "detail": "preset animation"}
                    for n in list_presets()]
        elif action == "easings":
            from ..media.animation import list_easings
            rows = [{"name": n, "detail": "Penner easing"}
                    for n in list_easings()]
        else:
            src = {"actions": _AC_CATALOGUE, "kinds": _AC_KINDS,
                   "formats": _AC_FORMATS}[action]
            rows = [{"name": n, "detail": d} for n, d in src]
        page, meta = _ac_page(rows, limit, offset)
        return {**base_out, "catalogue": page, **meta}
    run = runner or (lambda kw: _anicraft_run(**kw))
    organ_action = "inspect" if action in ("layers", "scenes",
                                            "symbols") else action
    organ_value: Any = texts["value"]
    if action in ("play", "render", "tween"):
        organ_value = frame
    elif action == "set" and kind == "opacity":
        organ_value = float(amount)
    elif action == "set" and kind == "visible":
        organ_value = flag
    kw = {"action": organ_action,
          "sources": [texts["path"]] if texts["path"] else [],
          "output": texts["output"], "kind": kind,
          "node": str(node) if node else "", "nodes": None,
          "x": float(frame) if action == "add"
          and kind == "keyframe" else float(x),
          "y": float(y), "value": organ_value,
          "command": texts["command"], "params": params,
          "title": texts["title"]}
    try:
        res = run(kw)
    except FileNotFoundError as exc:
        return _ac_err(f"anicraft {action}: {exc}",
                       kind="not_found", action=action)
    except ValueError as exc:
        msg = str(exc)
        return _ac_err(msg,
                       kind="not_found" if "not found" in msg
                       else "bad_input", action=action)
    except Exception as exc:  # noqa: BLE001 - honest mapping
        msg = str(exc)
        kind_err = "not_found" if "no layer" in msg \
            or "not found" in msg else \
            "bad_input" if "unknown" in msg else "upstream"
        return _ac_err(f"anicraft {action} failed: {exc}",
                       kind=kind_err, action=action)
    if not isinstance(res, dict):
        return _ac_err(f"anicraft {action} returned no result",
                       kind="upstream", action=action)
    if res.get("available") is False:
        return _ac_err(str(res.get("reply")
                           or "anicraft suggest unavailable"),
                       kind="unavailable", action=action)
    if action in ("layers", "scenes", "symbols", "library"):
        key = "presets" if action == "library" else action
        rows = [{"name": str(r.get("name", r)) if isinstance(r, dict)
                 else str(r),
                 **(r if isinstance(r, dict) else {})}
                for r in res.get(key) or []]
        page, meta = _ac_page(rows, limit, offset)
        return {**base_out, "items": page, **meta,
                "title": res.get("title", ""),
                "text": str(res.get("reply") or "")}
    if not res.get("ok", True):
        return _ac_err(str(res.get("reply")
                           or f"anicraft {action} failed"),
                       kind="upstream", action=action)
    return {**base_out,
            **{k: v for k, v in res.items() if k != "reply"},
            "text": str(res.get("reply") or "")}


def format_anicraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"AniCraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("AniCraft: " + ", ".join(out["actions"])
                + ". Formats: " + ", ".join(out["formats"])
                + ". Presets: " + ", ".join(out["presets"])
                + ". " + out["note"])
    if action in ("actions", "kinds", "formats", "presets",
                  "easings"):
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action in ("layers", "scenes", "symbols", "library"):
        return "\n".join(r["name"] for r in out["items"]) \
            or f"No {action} on this page."
    return out.get("text") or f"AniCraft {action}: ok"
