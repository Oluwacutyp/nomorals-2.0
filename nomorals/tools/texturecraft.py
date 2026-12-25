"""TextureCraft: open, read, edit, paint, tile and render real
.tcraft texture projects — plus procedural generation, mipmaps,
normal-map derivation and UV padding (TextureCraft port of
storytold/texturecraft — an open-source 3D texture painter).

A thin surface over :mod:`nomorals.media.textures` — the organ owns
the tile model, the noise, the blend modes, the patterns, the
compositor, the brush engine, the mipmaps, the normal derivation and
the .tcraft codec; the tool only routes arguments and shapes the
reply. Pure local work, stdlib + numpy + PIL only, no upload, no
retention. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.textures import TextureDocument, run_parity, verify_attribution
from ..media.textures.blend import BlendMode
from ..media.textures.compose import composite
from ..media.textures.edit import TextureEditor
from ..media.textures.errors import TextureError
from ..media.textures.filters import SUPPORTED_FILTERS
from ..media.textures.mipmaps import mipmap_chain
from ..media.textures.model import Channel
from ..media.textures.patterns import ProceduralKind
from ..media.textures.render import save_preview

__all__ = ["register", "texturecraft_query",
           "format_texturecraft_query",
           "TEXTURECRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "paint", "fill", "pattern",
            "blend", "compose", "render", "mipmap", "normal", "dilate",
            "filter", "resize", "undo", "parity", "attribution")
_LAYER_KINDS = ("paint", "fill", "group", "instance")
_FILL_KINDS = ("uniform", "procedural")


def register(registry: Any) -> None:
    """Attach the texturecraft family to a registry."""
    @registry.register(
        "texturecraft",
        description=(
            "Open, read, edit, paint, tile and render real .tcraft "
            "texture projects, local and uncapped — inspect texture "
            "sets, layers and tiles; create blank textures; add paint, "
            "fill, group and instance layers; paint strokes and fills; "
            "generate procedural textures (clouds, bricks, wood, "
            "voronoi and 19 more, seeded and deterministic); blend "
            "layers with the 32 W3C blend modes; composite channels; "
            "render PNG previews at any mipmap level; build mipmap "
            "chains and sample them (nearest/bilinear/trilinear); "
            "derive normal maps from height with real Sobel gradients; "
            "pad UV seams by BFS dilation. Edits preserve the "
            "untouched tiles byte-for-byte. TextureCraft actions "
            "(sparse 64x64 COW tiles + procedural patterns + layer "
            "compositor): inspect=<read the project inventory, "
            "path=<.tcraft>>; create=<blank texture, out=<path>, "
            "title=<t>, width=<px>, height=<px>>; add=<add a layer, "
            "kind=<paint|fill|group|instance>, name=<n>, set=<set>, "
            "fill=<uniform|procedural>, pattern=<pattern>, seed=<n>>; "
            "paint=<paint a stroke or rectangle, layer=<id>, "
            "channel=<base_color|...>, path=<\"x,y;x,y\">, "
            "color=<\"r,g,b,a\">, size=<px>>; fill=<fill a layer, "
            "layer=<id>, channel=<c>, color=<\"r,g,b,a\">>; pattern=<fill "
            "a layer with a procedural pattern, layer=<id>, "
            "channel=<c>, pattern=<kind>, seed=<n>, scale=<n>>; blend="
            "<set a layer's blend mode/opacity, layer=<id>, "
            "channel=<c>, mode=<multiply|...>, opacity=<0-1>>; compose="
            "<composite a channel in memory, path=<.tcraft>, set=<set>, "
            "channel=<c>>; render=<render a PNG preview, "
            "path=<.tcraft>, set=<set>, channel=<c>, out=<png>, "
            "level=<mip>>; mipmap=<build the mipmap chain, "
            "path=<.tcraft>, set=<set>, channel=<c>>; normal=<derive a "
            "normal map from height, path=<.tcraft>, set=<set>, "
            "strength=<n>, out=<.tcraft>>; dilate=<pad UV seams, "
            "path=<.tcraft>, set=<set>, channel=<c>, max_dist=<n>>; "
            "filter=<apply a filter to a layer, layer=<id>, "
            "channel=<c>, kind=<blur|invert|levels|...>>; resize=<resize "
            "a set, set=<set>, width=<px>, height=<px>>; undo=<undo the "
            "last edit>; parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. action="
            "<inspect|create|add|paint|fill|pattern|blend|compose|"
            "render|mipmap|normal|dilate|filter|resize|undo|parity|"
            "attribution>; path=<.tcraft path>; out=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def texturecraft_tool(action: str = "inspect",
                         path: str = "", out: str = "",
                         title: str = "", width: int = 128,
                         height: int = 128, set: str = "Body",
                         kind: str = "paint", name: str = "",
                         layer: int = 0, channel: str = "base_color",
                         fill: str = "", pattern: str = "",
                         seed: int = 1, scale: float = 4.0,
                         mode: str = "normal", opacity: float = 1.0,
                         color: str = "", path_points: str = "",
                         size: float = 16.0, level: int = 0,
                         max_dist: int = 8, strength: float = 1.0,
                         value: float = 0.0,
                         ) -> dict[str, Any]:
        return _texturecraft_run(
            action=action, path=path, out=out, title=title,
            width=width, height=height, set_name=set, kind=kind,
            name=name, layer=layer, channel=channel, fill=fill,
            pattern=pattern, seed=seed, scale=scale, mode=mode,
            opacity=opacity, color=color, path_points=path_points,
            size=size, level=level, max_dist=max_dist,
            strength=strength, value=value)


def _texturecraft_run(action="inspect", path="", out="", title="",
                      width=128, height=128, set_name="Body",
                      kind="paint", name="", layer=0,
                      channel="base_color", fill="", pattern="",
                      seed=1, scale=4.0, mode="normal", opacity=1.0,
                      color="", path_points="", size=16.0, level=0,
                      max_dist=8, strength=1.0, value=0.0):
    """Shared organ runner: brain tool + composed query, exactly.

    Edits save to ``out`` when named, else back to ``path`` — a
    named output never mutates the source silently. Validation
    runs before any file is opened or written.
    """
    if not isinstance(action, str):
        raise ValueError("texturecraft action must be a string")
    action = (action or "inspect").strip().lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown texturecraft action {action!r}; use "
                         f"one of {', '.join(_ACTIONS)}")
    _validate_run(action, width=width, height=height, kind=kind,
                  layer=layer, channel=channel, fill=fill,
                  pattern=pattern, seed=seed, scale=scale, mode=mode,
                  opacity=opacity, color=color,
                  path_points=path_points, size=size, level=level,
                  max_dist=max_dist, strength=strength, value=value)
    # Canonicalise labels: organ lookups key on canonical values, so
    # storing a raw label ("Base Color", "Multiply") would silently
    # miss in the compositor.
    _ch = Channel.parse(channel or "")
    if _ch is not None:
        channel = _ch.value
    _pat = ProceduralKind.parse(pattern or "")
    if _pat is not None:
        pattern = _pat.value
    _mode = BlendMode.parse(mode or "")
    if _mode is not None:
        mode = _mode.value
    kind = (kind or "").strip().lower()
    if action == "parity":
        result = run_parity()
        failed_ids = list(result["failed"])
        return {"ok": not failed_ids, "passed": result["passed"],
                "failed": len(failed_ids),
                "failed_ids": failed_ids,
                "passed_ids": list(result.get("passed_ids") or []),
                "reply": f"texturecraft parity: {result['passed']} "
                         f"passed, {len(failed_ids)} failed"
                         + (f" ({', '.join(failed_ids)})" if failed_ids
                            else "") + "."}
    if action == "attribution":
        result = verify_attribution()
        return {"ok": not result["failed"], "verified": result["verified"],
                "failed": len(result["failed"]),
                "skipped": len(result["skipped"]),
                "failed_items": result["failed"],
                "skipped_items": result["skipped"],
                "reply": f"texturecraft attribution: "
                         f"{result['verified']} verified, "
                         f"{len(result['failed'])} failed, "
                         f"{len(result['skipped'])} skipped."}
    if action == "create":
        if not out:
            raise ValueError("create needs out=<path>")
        doc = TextureDocument.create_blank(title or "Untitled",
                                           width, height)
        _save_doc(doc, out)
        return {"ok": True, "path": out, "title": doc.title,
                "width": width, "height": height,
                "reply": f"created blank texture {width}x{height} "
                         f"at {out}."}
    if not path:
        raise ValueError(f"{action} needs path=<.tcraft>")
    doc = TextureDocument.open(path)
    target = out or path
    if action == "inspect":
        return {"ok": True, **doc.inspect(),
                "reply": f"{doc.title}: {len(doc.sets)} set(s), "
                         f"{sum(len(s.layers) for s in doc.sets)} "
                         f"layer(s)."}
    ed = TextureEditor(doc)
    if action == "add":
        fill_def = None
        if kind == "fill":
            if fill == "uniform":
                fill_def = {"kind": "uniform",
                            "color": _parse_color(color, (65535, 65535,
                                                         65535, 65535))}
            elif fill == "procedural":
                fill_def = {"kind": "procedural", "pattern": pattern,
                            "seed": seed, "scale": scale}
            else:
                raise ValueError(
                    "add a fill layer with fill=<uniform|procedural>")
        layer_id = ed.add_layer(set_name, name or "Layer", kind=kind,
                                fill=fill_def)
        _save_doc(doc, target)
        return {"ok": True, "layer_id": layer_id, "output": target,
                "reply": f"added {kind} layer {layer_id} "
                         f"({name or 'Layer'}) to {set_name}."}
    if action in ("paint", "fill", "pattern", "blend", "filter"):
        if layer <= 0:
            raise ValueError(f"{action} needs layer=<id>")
        if action == "paint":
            color_vals = _parse_color(
                color, (65535, 65535, 65535, 65535))
            if path_points:
                pts = _parse_points(path_points)
                ed.paint_stroke(layer, channel, pts, color_vals,
                                size=size)
            else:
                # Fill the layer's own set, not the first set: a
                # smaller first set would silently paint partially.
                _tset = next(
                    (s for s in doc.sets
                     if any(lay.id == layer for lay in s.layers)),
                    None)
                ed.paint_rect(layer, channel, 0, 0,
                              _tset.width if _tset else doc.width,
                              _tset.height if _tset else doc.height,
                              color_vals)
        elif action == "fill":
            ed.fill_layer(layer, channel,
                          _parse_color(color, (65535, 65535, 65535, 65535)))
        elif action == "pattern":
            ed.pattern_fill(layer, channel, pattern, seed=seed,
                            scale=scale)
        elif action == "blend":
            ed.set_blend(set_name, layer, channel, mode, opacity=opacity)
        elif action == "filter":
            ed.apply_filter_to_layer(set_name, layer, channel,
                                     (kind, value))
        _save_doc(doc, target)
        return {"ok": True, "layer_id": layer, "output": target,
                "reply": f"{action} applied to layer {layer} "
                         f"({channel})."}
    if action == "compose":
        img = composite(doc, set_name, channel)
        return {"ok": True, "channel": channel,
                "allocated_tiles": img.allocated_count(),
                "width": img.width, "height": img.height,
                "reply": f"composited {channel} in {set_name}: "
                         f"{img.allocated_count()} allocated tile(s)."}
    if action == "render":
        if not out:
            raise ValueError("render needs out=<png path>")
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        report = save_preview(doc, set_name, channel, out, level=level)
        return {"ok": True, **report, "output": target,
                "reply": f"rendered {channel} at mip level {level} "
                         f"to {out} ({report['width']}x"
                         f"{report['height']})."}
    if action == "mipmap":
        img = composite(doc, set_name, channel)
        chain = mipmap_chain(img)
        return {"ok": True, "channel": channel,
                "levels": len(chain),
                "sizes": [[c.width, c.height] for c in chain],
                "reply": f"mipmap chain for {channel}: "
                         f"{len(chain)} levels, "
                         f"{chain[0].width}x{chain[0].height} down to "
                         f"{chain[-1].width}x{chain[-1].height}."}
    if action == "normal":
        report = ed.derive_normal(set_name, strength=strength)
        _save_doc(doc, target)
        return {"ok": True, **report, "output": target,
                "reply": f"derived a normal map from height "
                         f"(layer {report['layer_id']})."}
    if action == "dilate":
        report = ed.dilate_channel(set_name, channel, max_dist=max_dist)
        _save_doc(doc, target)
        return {"ok": True, **report, "output": target,
                "reply": f"padded {report['padded_texels']} texel(s) "
                         f"in {channel} (layer "
                         f"{report['layer_id']})."}
    if action == "resize":
        ed.resize(set_name, width, height)
        _save_doc(doc, target)
        return {"ok": True, "width": width, "height": height,
                    "output": target,
                "reply": f"resized {set_name} to {width}x{height}."}
    if action == "undo":
        done = ed.undo()
        if done:
            _save_doc(doc, target)
        return {"ok": done, "undone": done,
                    "output": target if done else "",
                "reply": "undid the last edit."
                         if done else "nothing to undo."}
    raise ValueError(f"unhandled texturecraft action {action!r}")


def _save_doc(doc, target):
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    doc.save(target)


def _validate_run(action, *, width, height, kind, layer, channel,
                  fill, pattern, seed, scale, mode, opacity, color,
                  path_points, size, level, max_dist, strength,
                  value):
    """Root-fix validation before any file touch (shared runner).

    Previously garbage colour/points, bool/float layer ids and
    dimensions, and unknown channels (silently composited as a
    1-component scalar) reached the organ or faked a result.
    """
    for nm, val in (("width", width), ("height", height),
                    ("layer", layer), ("seed", seed),
                    ("level", level), ("max_dist", max_dist)):
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError(f"texturecraft {nm} must be an integer")
    for nm, val in (("scale", scale), ("opacity", opacity),
                    ("size", size), ("strength", strength),
                    ("value", value)):
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            raise ValueError(
                f"texturecraft {nm} must be a finite number")
    if not 0.0 <= opacity <= 1.0:
        raise ValueError("texturecraft opacity must be 0..1")
    if action in ("create", "resize") and (width <= 0 or height <= 0):
        raise ValueError("texturecraft width/height must be positive")
    if action in ("paint", "fill", "pattern", "blend", "filter") \
            and layer <= 0:
        raise ValueError(f"texturecraft {action} needs layer=<id>")
    if action == "paint" and size <= 0:
        raise ValueError("texturecraft size must be positive")
    if action == "render" and level < 0:
        raise ValueError("texturecraft level must be >= 0")
    if action == "dilate" and max_dist < 1:
        raise ValueError("texturecraft max_dist must be >= 1")
    if action in ("paint", "fill", "pattern", "blend", "filter",
                  "compose", "render", "mipmap", "dilate") \
            and Channel.parse(channel or "") is None:
        raise ValueError(f"unknown texturecraft channel {channel!r}")
    if action == "add":
        if kind not in _LAYER_KINDS:
            raise ValueError(
                f"unknown texturecraft layer kind {kind!r}; use "
                f"one of {', '.join(_LAYER_KINDS)}")
        if fill and fill not in _FILL_KINDS:
            raise ValueError(
                f"unknown texturecraft fill {fill!r}; use "
                f"one of {', '.join(_FILL_KINDS)}")
        if kind == "fill" and fill not in _FILL_KINDS:
            raise ValueError(
                "add a fill layer with fill=<uniform|procedural>")
        if fill == "procedural":
            if ProceduralKind.parse(pattern or "") is None:
                raise ValueError(
                    f"unknown texturecraft pattern {pattern!r}")
            if scale <= 0:
                raise ValueError("texturecraft scale must be positive")
        if fill == "uniform" and color:
            _parse_color(color, (65535, 65535, 65535, 65535))
    if action == "pattern":
        if ProceduralKind.parse(pattern or "") is None:
            raise ValueError(
                f"unknown texturecraft pattern {pattern!r}")
        if scale <= 0:
            raise ValueError("texturecraft scale must be positive")
    if action == "blend" and BlendMode.parse(mode or "") is None:
        raise ValueError(f"unknown texturecraft blend mode {mode!r}")
    if action == "filter" and (kind or "").lower() \
            not in SUPPORTED_FILTERS:
        raise ValueError(
            f"unknown texturecraft filter {kind!r}; use one of "
            f"{', '.join(SUPPORTED_FILTERS)}")
    if action in ("paint", "fill") and color:
        _parse_color(color, (65535, 65535, 65535, 65535))
    if action == "paint" and path_points:
        _parse_points(path_points)


def _parse_color(text: str, default: tuple[int, ...]) -> list[int]:
    """Parse ``r,g,b[,a]`` u16 components; garbage is named, never
    silently padded with 0, wrapped ``& 0xFFFF`` or defaulted."""
    if not text:
        return list(default)
    parts = text.split(",")
    if len(parts) not in (3, 4) or any(p.strip() == "" for p in parts):
        raise ValueError(
            f"texturecraft color must be r,g,b[,a] u16 values: {text!r}")
    vals = []
    for part in parts:
        try:
            val = int(part.strip(), 10)
        except ValueError:
            raise ValueError(
                f"texturecraft color component {part.strip()!r} "
                "is not an integer") from None
        if not 0 <= val <= 65535:
            raise ValueError(
                f"texturecraft color component {val} out of 0..65535")
        vals.append(val)
    return vals


def _parse_points(text: str) -> list[tuple[float, float]]:
    """Parse ``x,y;x,y`` stroke points; finite pairs only."""
    pts: list[tuple[float, float]] = []
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        pair = chunk.split(",")
        if len(pair) != 2:
            raise ValueError(
                f"texturecraft point must be x,y: {chunk!r}")
        try:
            x, y = float(pair[0]), float(pair[1])
        except ValueError:
            raise ValueError(
                f"texturecraft point must be numeric x,y: "
                f"{chunk!r}") from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(
                f"texturecraft point must be finite: {chunk!r}")
        pts.append((x, y))
    if not pts:
        raise ValueError("texturecraft stroke path is empty")
    return pts


# ── Wave 172: composed parity query ───────────────────────────────
# One query surface over the same texture organ the brain tool
# routes to (shared _texturecraft_run for every organ action;
# catalogue/inspect/sets/layers rows shaped from organ data) — no
# second store/codec. Reads page rows; writes delegate exactly and
# save to the named output, never mutating the source unless the
# output named is the source itself. With home, paths confine to
# <home>/workspace. Caps stay owner-configured (0 = unlimited);
# nothing here imposes a moral or artificial limit.

TEXTURECRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "patterns", "blend_modes",
    "channels", "filters", "inspect", "sets", "layers",
    "create", "add", "paint", "fill", "pattern", "blend",
    "compose", "render", "mipmap", "normal", "dilate", "filter",
    "resize", "undo", "parity", "attribution",
)
_TQ_READS = ("status", "home", "actions", "patterns",
             "blend_modes", "channels", "filters", "inspect",
             "sets", "layers", "compose", "mipmap", "parity",
             "attribution")
_TQ_WRITES = ("create", "add", "paint", "fill", "pattern",
              "blend", "render", "normal", "dilate", "filter",
              "resize", "undo")
_TQ_PROVENANCE = ("local texture organ "
                  "(nomorals.media.textures, .tcraft package + "
                  "sparse 64x64 COW tiles + 23 procedural "
                  "patterns + 32 W3C blend modes + layer "
                  "compositor + brush engine + mipmaps + normal "
                  "derivation + BFS dilation, offline, stdlib + "
                  "numpy + PIL); untouched tiles round-trip "
                  "byte-for-byte")
_FILTER_DETAIL = {
    "blur": "box blur, value=<radius>",
    "sharpen": "unsharp sharpen, value=<amount>",
    "invert": "invert every texel",
    "threshold": "threshold at value=<0..1 level>",
    "clamp": "clamp texels from value=<low> up",
    "posterize": "posterize to value=<levels>",
    "levels": "levels remap from value=<in_low>",
}


def _tq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _TQ_PROVENANCE}


def _tq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _tq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "patterns": "paged 23 procedural patterns",
        "blend_modes": "paged 32 W3C blend modes",
        "channels": "paged 21 texture channels",
        "filters": "paged layer filters",
        "inspect": "project inventory: sets/layers/fidelity",
        "sets": "paged texture sets in a .tcraft",
        "layers": "paged layers (set=<name> filters)",
        "create": "blank texture at output (.tcraft)",
        "add": "add paint/fill/group/instance layer, saved",
        "paint": "paint stroke/rect on a layer, saved",
        "fill": "fill a paint layer with a colour, saved",
        "pattern": "fill a layer with a pattern, saved",
        "blend": "set layer blend mode/opacity, saved",
        "compose": "composite a channel in memory (read)",
        "render": "PNG preview at output, mip level=<n>",
        "mipmap": "mipmap chain sizes for a channel (read)",
        "normal": "derive normal map from height, saved",
        "dilate": "pad UV seams by BFS dilation, saved",
        "filter": "apply a filter to a layer, saved",
        "resize": "resize a texture set, saved",
        "undo": "undo the last in-session edit, saved; a "
                "freshly opened project honestly has none",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _TQ_WRITES}
            for n in TEXTURECRAFT_QUERY_ACTIONS]


def _tq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser()
                     / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _tq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def _tq_organ_err(exc, action):
    """Map an organ refusal honestly; never fake a result."""
    if isinstance(exc, TextureError):
        kind = {"not_found": "not_found"}.get(
            str(exc.kind),
            "bad_input" if str(exc.kind) in (
                "invalid_argument", "bad_file", "bad_format",
                "unsupported", "too_large")
            else "upstream")
        return _tq_err(str(exc), kind=kind, action=action)
    if isinstance(exc, FileNotFoundError):
        return _tq_err(str(exc), kind="not_found", action=action)
    if isinstance(exc, ValueError):
        text = str(exc)
        for prefix, kind in (("not_found:", "not_found"),
                             ("invalid_argument:", "bad_input"),
                             ("bad_format:", "bad_input"),
                             ("bad_file:", "bad_input"),
                             ("unsupported:", "bad_input"),
                             ("too_large:", "bad_input")):
            if text.startswith(prefix):
                return _tq_err(text, kind=kind, action=action)
        return _tq_err(text, action=action)
    return _tq_err(f"{action} failed: {exc}", kind="upstream",
                   action=action)


def texturecraft_query(action="status", *, home="", source="",
                       output="", title="", width=128, height=128,
                       set_name="", kind="", name="", layer=0,
                       channel="base_color", fill="", pattern="",
                       seed=1, scale=4.0, mode="normal",
                       opacity=1.0, color="", points="",
                       size=16.0, level=0, max_dist=8,
                       strength=1.0, value=0.0,
                       limit=20, offset=0):
    """Composed texturecraft surface; validation before touch."""
    if not isinstance(action, str):
        return _tq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in TEXTURECRAFT_QUERY_ACTIONS:
        return _tq_err(
            f"unknown texturecraft action {action!r} — one of "
            f"{', '.join(TEXTURECRAFT_QUERY_ACTIONS)}",
            action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("width", width), ("height", height),
                    ("layer", layer), ("seed", seed),
                    ("level", level), ("max_dist", max_dist)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _tq_err(f"{nm} must be an integer",
                           action=action)
    if limit < 1:
        return _tq_err("limit must be >= 1", action=action)
    if offset < 0:
        return _tq_err("offset must be >= 0", action=action)
    for nm, val in (("scale", scale), ("opacity", opacity),
                    ("size", size), ("strength", strength),
                    ("value", value)):
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _tq_err(f"{nm} must be a finite number",
                           action=action)
    if not 0.0 <= opacity <= 1.0:
        return _tq_err("opacity must be 0..1", action=action)
    for nm, val in (("home", home), ("source", source),
                    ("output", output), ("title", title),
                    ("set_name", set_name), ("kind", kind),
                    ("name", name), ("channel", channel),
                    ("fill", fill), ("pattern", pattern),
                    ("mode", mode), ("color", color),
                    ("points", points)):
        if val is not None and not isinstance(val, str):
            return _tq_err(f"{nm} must be a string", action=action)
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip(); title = title or ""
    set_name = (set_name or "").strip()
    kind = (kind or "").strip().lower(); name = name or ""
    channel = (channel or "base_color").strip()
    fill = (fill or "").strip().lower()
    pattern = (pattern or "").strip()
    mode = (mode or "normal").strip()
    color = (color or "").strip(); points = (points or "").strip()

    # Catalogue validation: unknown kind/pattern/mode/channel/
    # filter named before any file is touched.
    if Channel.parse(channel) is None:
        return _tq_err(
            f"unknown channel {channel!r} — one of "
            f"{', '.join(c.value for c in Channel.all())}",
            action=action)
    if BlendMode.parse(mode) is None:
        return _tq_err(
            f"unknown blend mode {mode!r} — one of "
            f"{', '.join(m.value for m in BlendMode.all())}",
            action=action)
    if pattern and ProceduralKind.parse(pattern) is None:
        return _tq_err(
            f"unknown pattern {pattern!r} — one of "
            f"{', '.join(p.value for p in ProceduralKind.all())}",
            action=action)
    if fill and fill not in _FILL_KINDS:
        return _tq_err(
            f"unknown fill {fill!r} — one of "
            f"{', '.join(_FILL_KINDS)}", action=action)
    if action == "add":
        kind = kind or "paint"
        if kind not in _LAYER_KINDS:
            return _tq_err(
                f"unknown layer kind {kind!r} — one of "
                f"{', '.join(_LAYER_KINDS)}", action=action)
        if kind == "fill" and fill not in _FILL_KINDS:
            return _tq_err(
                "add a fill layer needs "
                "fill=<uniform|procedural>", action=action)
        if fill == "procedural" and not pattern:
            return _tq_err(
                "add a procedural fill needs pattern=<kind>",
                action=action)
    if action == "filter" and kind not in SUPPORTED_FILTERS:
        return _tq_err(
            f"filter needs kind=<filter> — one of "
            f"{', '.join(SUPPORTED_FILTERS)}", action=action)
    if action == "pattern" and not pattern:
        return _tq_err("pattern needs pattern=<kind>",
                       action=action)
    if action in ("pattern",) or fill == "procedural":
        if scale <= 0:
            return _tq_err("scale must be positive", action=action)
    if action in ("paint", "fill", "pattern", "blend", "filter") \
            and layer <= 0:
        return _tq_err(f"{action} needs layer=<id>", action=action)
    if action in ("create", "resize") \
            and (width <= 0 or height <= 0):
        return _tq_err("width/height must be positive",
                       action=action)
    if action == "paint" and size <= 0:
        return _tq_err("size must be positive", action=action)
    if action == "render" and level < 0:
        return _tq_err("level must be >= 0", action=action)
    if action == "dilate" and max_dist < 1:
        return _tq_err("max_dist must be >= 1", action=action)
    if color:
        try:
            _parse_color(color, (65535, 65535, 65535, 65535))
        except ValueError as exc:
            return _tq_err(str(exc), action=action)
    if points:
        try:
            _parse_points(points)
        except ValueError as exc:
            return _tq_err(str(exc), action=action)

    needs_source = action in (
        "inspect", "sets", "layers", "add", "paint", "fill",
        "pattern", "blend", "compose", "render", "mipmap",
        "normal", "dilate", "filter", "resize", "undo")
    if needs_source and not source:
        return _tq_err(f"{action} needs source=<path>",
                       action=action)
    if source and not source.lower().endswith(".tcraft"):
        return _tq_err("source must end in .tcraft",
                       action=action)
    needs_output = action in _TQ_WRITES
    if needs_output and not output:
        return _tq_err(f"{action} needs output=<path>",
                       action=action)
    if output:
        want = ".png" if action == "render" else ".tcraft"
        if not output.lower().endswith(want):
            return _tq_err(f"output must end in {want}",
                           action=action)

    base = {"ok": True, "action": action,
            "actions": list(TEXTURECRAFT_QUERY_ACTIONS),
            "post_only": list(_TQ_WRITES),
            "provenance": _TQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base,
                "patterns": len(ProceduralKind.all()),
                "blend_modes": len(BlendMode.all()),
                "channels": [c.value for c in Channel.all()],
                "filters": list(SUPPORTED_FILTERS),
                "layer_kinds": list(_LAYER_KINDS),
                "note": ("give a workspace .tcraft: inspect/"
                         "sets/layers/compose/mipmap read it "
                         "paged; add/paint/fill/pattern/blend/"
                         "normal/dilate/filter/resize write the "
                         "named output (source untouched unless "
                         "output is the source); render makes a "
                         "PNG preview; create starts a blank "
                         "texture")}
    if action == "actions":
        cat = _tq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_tq_page(cat, limit, offset)}
    if action == "patterns":
        rows = [{"id": p.value, "label": p.label()}
                for p in ProceduralKind.all()]
        return {**base, "patterns": rows[offset:offset + limit],
                **_tq_page(rows, limit, offset)}
    if action == "blend_modes":
        rows = [{"id": m.value, "label": m.label(),
                 "short": m.short(),
                 "non_separable": m.is_non_separable()}
                for m in BlendMode.all()]
        return {**base,
                "blend_modes": rows[offset:offset + limit],
                **_tq_page(rows, limit, offset)}
    if action == "channels":
        rows = [{"channel": c.value, "kind": c.kind().value,
                 "components": c.components(),
                 "default_value": c.default_value()}
                for c in Channel.all()]
        return {**base, "channels": rows[offset:offset + limit],
                **_tq_page(rows, limit, offset)}
    if action == "filters":
        rows = [{"id": f, "detail": _FILTER_DETAIL[f]}
                for f in SUPPORTED_FILTERS]
        return {**base, "filters": rows[offset:offset + limit],
                **_tq_page(rows, limit, offset)}

    src_path = out_path = None
    if source:
        src_path, err = _tq_resolve(source, home, field="source",
                                    action=action)
        if err:
            return err
    if output:
        out_path, err = _tq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if needs_source and not src_path.is_file():
        return _tq_err(f"no such texture project: {source!r}",
                       kind="not_found", action=action)

    run_set = set_name or "Body"
    if action in ("inspect", "sets", "layers"):
        try:
            result = _texturecraft_run(
                action="inspect", path=str(src_path))
        except Exception as exc:  # noqa: BLE001 - named honestly
            return _tq_organ_err(exc, action)
        sets = result.get("sets") or []
        if action == "inspect":
            return {**base, "source": str(src_path),
                    "title": result.get("title"),
                    "sets": [{"name": s["name"],
                              "width": s["width"],
                              "height": s["height"],
                              "channels": s["channels"],
                              "layers": len(s["layers"])}
                             for s in sets],
                    "set_count": len(sets),
                    "layer_count": sum(len(s["layers"])
                                       for s in sets),
                    "width": sets[0]["width"] if sets else 0,
                    "height": sets[0]["height"] if sets else 0,
                    "fidelity": result.get("fidelity"),
                    "bytes": src_path.stat().st_size,
                    "reply": result.get("reply")}
        if action == "sets":
            rows = [{"name": s["name"], "width": s["width"],
                     "height": s["height"],
                     "channels": s["channels"],
                     "layers": len(s["layers"])} for s in sets]
            return {**base, "sets": rows[offset:offset + limit],
                    **_tq_page(rows, limit, offset)}
        if set_name and set_name not in [s["name"] for s in sets]:
            return _tq_err(f"no texture set {set_name!r}",
                           kind="not_found", action=action)
        rows = [{"set": s["name"], "id": lay["id"],
                 "name": lay["name"], "kind": lay["kind"],
                 "visible": lay["visible"],
                 "channels": lay["channels"],
                 "fill": lay["fill"],
                 "allocated_tiles": lay["allocated_tiles"]}
                for s in sets
                if not set_name or s["name"] == set_name
                for lay in s["layers"]]
        return {**base, "layers": rows[offset:offset + limit],
                **_tq_page(rows, limit, offset)}

    if action in ("parity", "attribution"):
        try:
            result = _texturecraft_run(action=action)
        except Exception as exc:  # noqa: BLE001 - named
            return _tq_organ_err(exc, action)
        if action == "parity":
            rows = ([{"id": i, "ok": True}
                     for i in result.get("passed_ids") or []]
                    + [{"id": i, "ok": False}
                       for i in result.get("failed_ids") or []])
            return {**base, "passed": result.get("passed"),
                    "failed": result.get("failed"),
                    "cases": rows[offset:offset + limit],
                    "reply": result.get("reply"),
                    **_tq_page(rows, limit, offset)}
        rows = ([{**e, "status": "failed"}
                 for e in result.get("failed_items") or []]
                + [{**e, "status": "skipped"}
                   for e in result.get("skipped_items") or []])
        return {**base, "verified": result.get("verified"),
                "failed": result.get("failed"),
                "skipped": result.get("skipped"),
                "entries": rows[offset:offset + limit],
                "reply": result.get("reply"),
                **_tq_page(rows, limit, offset)}

    try:
        result = _texturecraft_run(
            action=action,
            path=str(src_path) if src_path else "",
            out=str(out_path) if out_path else "",
            title=title, width=width, height=height,
            set_name=run_set,
            kind=kind or "paint", name=name, layer=layer,
            channel=channel, fill=fill, pattern=pattern,
            seed=seed, scale=float(scale), mode=mode,
            opacity=float(opacity), color=color,
            path_points=points, size=float(size), level=level,
            max_dist=max_dist, strength=float(strength),
            value=float(value))
    except Exception as exc:  # noqa: BLE001 - organ refusal named
        return _tq_organ_err(exc, action)
    if action == "undo" and not result.get("undone"):
        # A freshly opened project has no in-session undo stack;
        # say so, write nothing, never fake an undo.
        return {**base, **result, "ok": False,
                "error": "nothing to undo in this session",
                "error_kind": "not_found"}
    return {**base, **result, "ok": True}


def format_texturecraft_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Texturecraft: no result."
    if not out.get("ok"):
        return f"Texturecraft: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action in ("status", "home"):
        return ("Texturecraft texture organ — inspect/sets/"
                "layers/compose/mipmap read a .tcraft paged; "
                "add/paint/fill/pattern/blend/normal/dilate/"
                "filter/resize write a named output (source "
                "untouched); render makes a PNG preview; "
                f"{out.get('patterns')} patterns, "
                f"{out.get('blend_modes')} blend modes, "
                f"{len(out.get('channels') or [])} channels.")
    if action == "inspect":
        return (f"Texture {out.get('title')!r}: "
                f"{out.get('set_count')} set(s), "
                f"{out.get('layer_count')} layer(s), "
                f"{out.get('width')}x{out.get('height')}.")
    if action == "actions":
        rows = out.get("catalogue") or []
        return "\n".join(
            f"{r['name']}: {r['detail']}"
            for r in rows) or "No actions."
    if action == "patterns":
        rows = out.get("patterns") or []
        return "\n".join(
            f"{r['id']}: {r['label']}"
            for r in rows) or "No patterns."
    if action == "blend_modes":
        rows = out.get("blend_modes") or []
        return "\n".join(
            f"{r['id']}: {r['label']}"
            for r in rows) or "No blend modes."
    if action == "channels":
        rows = out.get("channels") or []
        return "\n".join(
            f"{r['channel']} ({r['kind']}, "
            f"{r['components']} component(s))"
            for r in rows) or "No channels."
    if action == "filters":
        rows = out.get("filters") or []
        return "\n".join(
            f"{r['id']}: {r['detail']}"
            for r in rows) or "No filters."
    if action == "sets":
        rows = out.get("sets") or []
        return "\n".join(
            f"{r['name']}: {r['width']}x{r['height']}, "
            f"{r['layers']} layer(s), channels: "
            f"{', '.join(r['channels'])}"
            for r in rows) or "No texture sets."
    if action == "layers":
        rows = out.get("layers") or []
        return "\n".join(
            f"{r['id']}: {r['name']} ({r['kind']}) in {r['set']}"
            for r in rows) or "No layers."
    if out.get("reply"):
        return str(out["reply"])
    return f"Texturecraft {action}: done."
