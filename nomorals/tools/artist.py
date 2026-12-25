"""Artist-IDE tool — Devon's own ArtCraft port (storytold/artcraft,
dual MIT/Apache-2.0), owner-only.

Build the scene before generating: layers, 3D staging with depth +
camera, posed characters with identity references, one consistent
location across shots — then generate through her own rungs (imggen
Studio, videogen chain, motion studio, talking-head). No paid
service, no per-clip billing, no limits.

Actions (all return ``{"ok": bool, ...}`` dicts, never raise):
create / show / list / delete — scene CRUD;
character — add a character (name=, ref_image=, lora=, pose=);
layer — add a 2D layer (kind=image|text|shape|solid);
pose — pose a character (name=, pose=, joints=);
camera — place the scene camera (fov=, x=, y=, z=);
location — set the consistent location (name=, backdrop=);
shot — add a shot (name=, prompt=, mode=t2v|i2v|motion|talk,
duration_s=, lines=, character=);
stage — stage a 3D item (name=, image=, depth=, x=, y=, character=);
compose — render the staged frame;
generate — generate an image from the scene (prompt=, mode=text|img2img|auto);
edit — img2img / inpaint an image (image=, prompt=, mask=);
cutout — remove the background of an image (image=);
upscale — upscale an image (image=, scale=);
video — cut the scene's shots into one video (backend=, narrate=);
status — which rungs this host can actually run, each wall named.

Wave 120 composes the same organ as ``artist_query`` /
``format_artist_query`` for phone parity (TG/WA plain words +
GET/POST /v1/devon/artist): status/home is the no-store catalogue,
capabilities is the legacy status rung probe, list/show page with
count/total/has_more, every other action above runs over the same
store/engine with validation before either is touched and honest
bad_input/not_found/upstream kinds. Provenance (ArtCraft upstream +
licence, generation rung) is preserved, never faked.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..media.artist.generate import ArtistEngine
from ..media.artist.scene import (
    LAYER_KINDS,
    LICENCE,
    SHAPE_KINDS,
    SHOT_MODES,
    UPSTREAM,
    ArtistError,
    Scene,
)
from ..media.artist.store import ArtistStore, artist_dir, artist_path
from ..core.policy import Capability

__all__ = ["register", "parse_artist_request", "artist_query",
           "format_artist_query"]


def parse_artist_request(
        text: str, known: list[tuple[str, str]]
        ) -> tuple[str, str] | None:
    """Natural phrasing -> (verb, ref) for the artist studio, or None.

    Matches only when the text says "artist", "scene" or "stage"
    and names a known scene by id or title (``show`` / ``compose`` /
    ``video``), or asks for the scene list — a bare "stage a scene"
    with no scene to act on is not a match, so the hook never steals
    an unrelated question (and "scene" here never steals the Clicky
    /scene organ's phrasing: that organ's commands name points and
    tags, never a known scene title).
    """
    low = (text or "").lower()
    if ("artist" not in low and "scene" not in low
            and "stage" not in low):
        return None
    for ident, title in known:
        for name in (title, ident):
            if name and name.lower() in low:
                if "video" in low or "cut" in low:
                    return ("video", ident)
                if "compose" in low or "preview" in low:
                    return ("compose", ident)
                return ("show", ident)
    if "list" in low and ("artist" in low or "scene" in low):
        return ("list", "")
    return None


def _store(context: Any) -> ArtistStore:
    settings = getattr(context, "settings", None)
    return ArtistStore(artist_path(settings))


def _engine(context: Any) -> ArtistEngine:
    settings = getattr(context, "settings", None)
    return ArtistEngine(_store(context), home=artist_dir(settings))


def _get(store: ArtistStore, scene_id: str) -> Scene | None:
    if not scene_id:
        return None
    return store.get(scene_id)


def _missing(scene_id: str) -> dict[str, Any]:
    return {"ok": False, "error": f"no scene with id {scene_id!r}"}


_QUERY_ACTIONS = ("status", "home", "capabilities", "create", "list",
                  "show", "delete", "character", "layer", "pose",
                  "camera", "location", "shot", "stage", "compose",
                  "generate", "edit", "cutout", "upscale", "video")
_ID_ACTIONS = ("show", "delete", "character", "layer", "pose",
               "camera", "location", "shot", "stage", "compose",
               "generate", "edit", "cutout", "upscale", "video")
_ENGINE_ACTIONS = ("capabilities", "compose", "generate", "edit",
                   "cutout", "upscale", "video")


def _page(rows, limit, offset):
    chunk = rows[offset:offset + limit]
    return {"rows": chunk, "count": len(chunk), "total": len(rows),
            "has_more": offset + len(chunk) < len(rows),
            "limit": limit, "offset": offset}


def artist_query(action="status", *, id="", title="", width=0,
                 height=0, kind="", name="", path="", text="",
                 color="", opacity=1.0, x=0.0, y=0.0, shape="",
                 font_size=0, pose="", joints=None, fov=0.0, z=0.0,
                 backdrop="", notes="", prompt="", mode="",
                 duration_s=0.0, lines="", character="", depth=1.0,
                 scale=0.0, image="", mask="", backend="",
                 narrate=False, strength=0.6, seed=0, ref_image="",
                 lora="", limit=10, offset=0, home=None, context=None,
                 store=None, engine=None):
    """Composed artist surface over the scene store + engine — same
    scenes, same rungs, same honesty: a missing scene/rung is named,
    a render is never faked. Validation before any store/engine
    touch; status/home touch nothing; capabilities probes rungs."""
    import math as _math
    import re as _re
    action = (action or "status").lower().strip()
    id, title, name = (id or "").strip(), (title or "").strip(), \
        (name or "").strip()
    kind, mode = (kind or "").strip().lower(), (mode or "").strip().lower()
    base = {"ok": True, "action": action,
            "source": "Devon artist IDE (scene store + own rungs)",
            "upstream": UPSTREAM, "licence": LICENCE,
            "advisory": "build the scene before generating; "
                        "generation runs through Devon's own rungs, "
                        "a missing rung is named, never faked"}
    def bad(msg):
        return {**base, "ok": False, "error_kind": "bad_input",
                "error": msg}
    def fail(kind_, msg):
        return {**base, "ok": False, "error_kind": kind_,
                "error": msg}
    if action not in _QUERY_ACTIONS:
        return bad(f"unknown artist action {action!r} — "
                   + " | ".join(_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        return bad("limit must be an integer 1-100")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return bad("offset must be a non-negative integer")
    for label, value in (("width", width), ("height", height),
                         ("font_size", font_size), ("seed", seed)):
        if isinstance(value, bool) or not isinstance(value, int):
            return bad(f"{label} must be an integer")
    for label, value in (("opacity", opacity), ("x", x), ("y", y),
                         ("fov", fov), ("z", z),
                         ("duration_s", duration_s), ("depth", depth),
                         ("scale", scale), ("strength", strength)):
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not _math.isfinite(float(value)):
            return bad(f"{label} must be a finite number")
    if joints is not None and (not isinstance(joints, dict) or any(
            isinstance(v, bool) or not isinstance(v, (int, float))
            or not _math.isfinite(float(v))
            for v in joints.values())):
        return bad("joints must map joint names to finite angles")
    if not isinstance(narrate, bool):
        return bad("narrate must be true or false")
    if action == "create":
        if not title:
            return bad("give a title: action=create title=...")
        for label, value in (("width", width), ("height", height)):
            if value and (value < 16 or value % 2):
                return bad(f"scene {label} must be even and >= 16, "
                           f"got {value}")
    if action in _ID_ACTIONS and not id:
        return bad(f"artist {action} needs id=<scene id>")
    if action == "character" and not name:
        return bad("give a character name: action=character name=...")
    if action in ("character", "stage") and scale and scale <= 0:
        return bad("scale must be positive")
    if action == "layer":
        if kind and kind not in LAYER_KINDS:
            return bad(f"unknown layer kind {kind!r} — one of "
                       + ", ".join(LAYER_KINDS))
        if not 0.0 <= opacity <= 1.0:
            return bad(f"layer opacity must be 0..1, got {opacity}")
        if color and not _re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            return bad("layer colour must be #RRGGBB")
        if shape and shape not in SHAPE_KINDS:
            return bad(f"layer shape must be one of "
                       + ", ".join(SHAPE_KINDS))
        if kind == "image" and not path:
            return bad("image layer needs path=")
        if kind == "text" and not text:
            return bad("text layer needs text=")
        if font_size < 0:
            return bad("font_size must be positive")
    if action == "pose" and (not name or not pose):
        return bad("give a character and pose: "
                   "action=pose name=... pose=...")
    if action == "camera" and fov and not 20.0 <= fov <= 120.0:
        return bad(f"camera fov must be 20..120 degrees, got {fov}")
    if action == "stage":
        if not name:
            return bad("give a staged item name: action=stage name=...")
        if depth < 0:
            return bad(f"staged item depth must be >= 0, got {depth}")
    if action == "shot":
        if not name:
            return bad("give a shot name: action=shot name=...")
        if not prompt:
            return bad(f"shot {name!r} needs prompt=")
        if mode and mode not in SHOT_MODES:
            return bad(f"shot mode must be one of "
                       + ", ".join(SHOT_MODES))
        if duration_s < 0:
            return bad("shot duration_s must be positive")
        if mode == "talk" and not lines:
            return bad(f"talk shot {name!r} needs lines=")
    if action == "generate" and mode and mode not in (
            "auto", "text", "img2img"):
        return bad(f"unknown generate mode {mode!r} — one of auto, "
                   "text, img2img")
    if action == "edit" and (not image or not prompt):
        return bad("artist edit needs image= and prompt=")
    if action in ("cutout", "upscale") and not image:
        return bad(f"artist {action} needs image=")
    if action == "upscale" and scale and scale <= 0:
        return bad("upscale scale must be positive")
    if action in ("status", "home"):
        return {**base, "actions": list(_QUERY_ACTIONS),
                "layer_kinds": list(LAYER_KINDS),
                "shot_modes": list(SHOT_MODES)}
    try:
        if store is None and engine is not None:
            store = getattr(engine, "store", None)
        if store is None:
            if home:
                store = ArtistStore(
                    Path(home) / "artist" / "scenes.json")
            elif context is not None:
                store = _store(context)
            else:
                store = ArtistStore(artist_path(None))
        if action in _ENGINE_ACTIONS and engine is None:
            engine_home = (Path(home) / "artist" if home
                           else artist_dir(getattr(
                               context, "settings", None))
                           if context is not None else None)
            engine = ArtistEngine(store, home=engine_home)
        if action == "capabilities":
            return {**base, "capabilities":
                    engine.capability_report()}
        if action == "create":
            kwargs: dict[str, Any] = {}
            if width:
                kwargs["width"] = width
            if height:
                kwargs["height"] = height
            scene = Scene(title=title, **kwargs)
            store.save(scene)
            return {**base, "id": scene.id, "title": scene.title,
                    "width": scene.width, "height": scene.height}
        if action == "list":
            return {**base, "scenes": _page(store.list(), limit,
                                            offset)}
        if action == "delete":
            if store.delete(id):
                return {**base, "id": id, "deleted": True}
            return fail("not_found", _missing(id)["error"])
        if action in _ENGINE_ACTIONS:
            out = {
                "compose": lambda: engine.compose_preview(id),
                "generate": lambda: engine.generate_image(
                    id, prompt=prompt, mode=mode or "auto",
                    seed=seed, strength=strength),
                "edit": lambda: engine.edit_image(
                    id, image, prompt, mask=mask or None,
                    strength=strength),
                "cutout": lambda: engine.cutout(id, image),
                "upscale": lambda: engine.upscale(
                    id, image, scale=scale or 2.0),
                "video": lambda: engine.video(
                    id, backend=backend or "auto", narrate=narrate),
            }[action]()
            out = {**base, **out, "action": action}
            if not out.get("ok"):
                msg = str(out.get("error") or "artist rung failed")
                kind_ = ("not_found" if msg.startswith(
                             ("no scene", "no such image",
                              "no such mask"))
                         else "bad_input" if any(s in msg for s in (
                             "prompt is required", "unknown generate",
                             "scale must be positive", "has no shots"))
                         else "upstream")
                out.update(error_kind=kind_, error=msg)
            return out
        scene = _get(store, id)
        if scene is None:
            return fail("not_found", _missing(id)["error"])
        if action == "show":
            data = scene.to_dict()
            return {**base, "scene": data, "collections": {
                key: _page(data[key], limit, offset)
                for key in ("layers", "characters", "staging",
                            "shots")}}
        if action == "character":
            char_kw: dict[str, Any] = {"x": x, "y": y}
            if ref_image:
                char_kw["ref_image"] = ref_image
            if lora:
                char_kw["lora"] = lora
            if pose:
                char_kw["pose"] = pose
            if scale:
                char_kw["scale"] = scale
            obj = scene.add_character(name, **char_kw)
            store.save(scene)
            return {**base, "id": scene.id,
                    "character": obj.to_dict()}
        if action == "layer":
            layer_kw: dict[str, Any] = {"x": x, "y": y,
                                        "opacity": opacity}
            if path:
                layer_kw["path"] = path
            if text:
                layer_kw["text"] = text
            if color:
                layer_kw["color"] = color
            if shape:
                layer_kw["shape"] = shape
            if font_size:
                layer_kw["font_size"] = font_size
            obj = scene.add_layer(kind=kind or "solid", name=name,
                                  **layer_kw)
            store.save(scene)
            return {**base, "id": scene.id, "layer": obj.to_dict()}
        if action == "pose":
            obj = scene.pose_character(name, pose, joints=joints)
            store.save(scene)
            return {**base, "id": scene.id,
                    "character": obj.to_dict()}
        if action == "camera":
            camera_kw: dict[str, Any] = {"x": x, "y": y, "z": z}
            if fov:
                camera_kw["fov"] = fov
            obj = scene.set_camera(**camera_kw)
            store.save(scene)
            return {**base, "id": scene.id, "camera": obj.to_dict()}
        if action == "location":
            obj = scene.set_location(name or "Untitled",
                                     backdrop=backdrop, notes=notes)
            store.save(scene)
            return {**base, "id": scene.id,
                    "location": obj.to_dict()}
        if action == "stage":
            obj = scene.stage_item(name, image=image, depth=depth,
                                   x=x, y=y, character=character)
            if scale:
                obj.scale = scale
                obj.validate()
            store.save(scene)
            return {**base, "id": scene.id, "item": obj.to_dict()}
        # shot
        shot_kw: dict[str, Any] = {}
        if mode:
            shot_kw["mode"] = mode
        if duration_s:
            shot_kw["duration_s"] = duration_s
        if lines:
            shot_kw["lines"] = lines
        if character:
            shot_kw["character"] = character
        if image:
            shot_kw["image"] = image
        obj = scene.add_shot(name, prompt=prompt, **shot_kw)
        store.save(scene)
        return {**base, "id": scene.id, "shot": obj.to_dict()}
    except ArtistError as exc:
        msg = str(exc)
        kind_ = ("not_found" if msg.startswith(
                     ("no scene", "no character", "no layer",
                      "no shot")) else "bad_input")
        return fail(kind_, msg)
    except Exception as exc:  # noqa: BLE001 - named upstream
        return fail("upstream", str(exc)[:400])


def format_artist_query(out):
    """Plain-words rendering for TG/WA parity."""
    if out.get("action") in ("status", "home") and out.get("actions"):
        return ("Artist: " + " | ".join(out["actions"])
                + f"\n{out['advisory']}")
    if not out.get("ok"):
        return str(out.get("error") or "artist failed")
    if out.get("action") == "list":
        page = out.get("scenes") or {}
        rows = page.get("rows") or []
        head = (f"artist scenes ({page.get('count')} of "
                f"{page.get('total')}):")
        return "\n".join([head, *(f"{r.get('id')} {r.get('title')}"
                                  for r in rows)])
    if out.get("action") == "show":
        scene = out.get("scene") or {}
        return (f"{scene.get('title')} ({scene.get('id')}) "
                f"{scene.get('width')}x{scene.get('height')}, "
                f"{len(scene.get('layers') or [])} layer(s), "
                f"{len(scene.get('characters') or [])} character(s), "
                f"{len(scene.get('shots') or [])} shot(s) "
                f"[{scene.get('upstream')}, {scene.get('licence')}]")
    if out.get("capabilities"):
        return "artist rungs: " + ", ".join(
            f"{k}={'ready' if v.get('available') else 'named wall'}"
            for k, v in out["capabilities"].items()
            if isinstance(v, dict) and "available" in v)
    if out.get("path"):
        rung = f" via {out['rung']}" if out.get("rung") else ""
        return f"artist {out.get('action')}: {out['path']}{rung}"
    if out.get("deleted"):
        return f"deleted scene {out.get('id')}"
    if out.get("title"):
        return (f"scene {out.get('id')} {out['title']} "
                f"{out.get('width')}x{out.get('height')}")
    return f"artist {out.get('action')} ok on scene {out.get('id')}"


def register(registry: Any) -> None:
    """Attach the ``artist`` tool."""
    context = registry.context

    @registry.register(
        "artist",
        description=(
            "Artist IDE (ArtCraft port): build the scene before "
            "generating — 2D layers, 3D staging with depth + camera, "
            "posed characters, one consistent location — then generate "
            "through Devon's own image/video rungs. action=create "
            "starts a scene (title=); action=show/list/delete manage "
            "scenes (id=); action=layer adds a 2D layer; action=character "
            "adds a character (name=, ref_image=, lora=, pose=); action=pose "
            "poses a character; action=camera places the camera; "
            "action=location sets the location; action=shot adds a "
            "shot; action=stage stages a 3D item; action=compose "
            "renders the staged frame; action=generate generates an "
            "image (prompt=, mode=text|img2img|auto); action=edit "
            "edits an image (image=, prompt=, mask=); action=cutout "
            "removes a background (image=); action=upscale upscales "
            "(image=, scale=); action=video cuts the shots into one "
            "video (backend=, narrate=); action=status reports which "
            "rungs this host can run. No paid service, no limits."
        ),
        capability=Capability.MEDIA,
    )
    def artist_tool(
        action: str = "list",
        id: str = "",
        title: str = "",
        width: int = 0,
        height: int = 0,
        kind: str = "",
        name: str = "",
        path: str = "",
        text: str = "",
        color: str = "",
        opacity: float = 1.0,
        x: float = 0.0,
        y: float = 0.0,
        shape: str = "",
        font_size: int = 0,
        pose: str = "",
        joints: dict[str, float] | None = None,
        fov: float = 0.0,
        z: float = 0.0,
        backdrop: str = "",
        notes: str = "",
        prompt: str = "",
        mode: str = "",
        duration_s: float = 0.0,
        lines: str = "",
        character: str = "",
        depth: float = 1.0,
        scale: float = 0.0,
        image: str = "",
        mask: str = "",
        backend: str = "",
        narrate: bool = False,
        strength: float = 0.6,
        seed: int = 0,
        ref_image: str = "",
        lora: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        verb = (action or "list").strip().lower()
        # Brain-tool status probes the rungs (legacy); query
        # status/home is the no-store catalogue.
        out = artist_query(
            "capabilities" if verb == "status" else verb, id=id,
            title=title, width=width, height=height, kind=kind,
            name=name, path=path, text=text, color=color,
            opacity=opacity, x=x, y=y, shape=shape,
            font_size=font_size, pose=pose, joints=joints, fov=fov,
            z=z, backdrop=backdrop, notes=notes, prompt=prompt,
            mode=mode, duration_s=duration_s, lines=lines,
            character=character, depth=depth, scale=scale,
            image=image, mask=mask, backend=backend,
            narrate=narrate, strength=strength, seed=seed,
            ref_image=ref_image, lora=lora, limit=limit,
            offset=offset, context=context)
        if verb == "list" and isinstance(out.get("scenes"), dict):
            page = out["scenes"]
            out = {**out, "scenes": page["rows"],
                   "count": page["count"], "total": page["total"],
                   "has_more": page["has_more"]}
        if verb == "status":
            out = {**out, "action": "status"}
        return out
