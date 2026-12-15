"""Compositions — EffectCraft's composition/layer model, real impl.

A :class:`Composition` is a stack of :class:`Layer`\\ s (solid,
text, image, shape) composited bottom-to-top at time ``t``:
keyframed transforms (position/scale/rotation/opacity via
:class:`~.keyframes.PropertyTrack` or plain numbers), blend modes,
per-layer raster effects, and an optional 3D camera that views the
whole frame through :func:`~.camera.apply_camera`.

Frames are rendered with PIL/numpy only — no JS, no browser — and
:class:`render_composition_video` streams them through the
motion-studio ``render_sequence`` seam, so a composition of any
length renders without holding every frame in memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from ...core.limits import register_cap
from ..motion_studio._core import find_font, render_sequence
from . import effects as fx_effects
from .camera import Camera3D, apply_camera
from .keyframes import PropertyTrack

__all__ = [
    "Composition",
    "CompositionError",
    "Layer",
    "flatten_rgba",
    "render_composition",
    "render_composition_video",
]

BLEND_MODES = ("normal", "multiply", "screen", "overlay", "add")
LAYER_KINDS = ("solid", "text", "image", "shape", "html")

#: The seek function an ``html`` layer's page is expected to define:
#: ``__devon_seek(t)`` moves the page to its state at ``t`` seconds.
#: The default seek is tolerant — a page without the hook renders its
#: static state — so a plain HTML page is a valid layer; a caller
#: that needs the seek to run (the movie director) names the hook
#: directly and fails loudly when it is missing.
DEFAULT_HTML_SEEK_JS = ("(t) => { if (window.__devon_seek) "
                        "window.__devon_seek(t); }")

#: An ``html`` layer's source is capped like the videogen code path —
#: a whole page, not a video file smuggled into a composition.
#: ``NM_MEDIA_EFFECTS_COMPOSITION_HTML_MAX_BYTES``; 0 = unlimited.
_HTML_MAX_BYTES = register_cap(
    "NM_MEDIA_EFFECTS_COMPOSITION_HTML_MAX_BYTES", 2_000_000,
    area="media",
    what="most bytes in one composition html layer", protective=True)


class CompositionError(ValueError):
    """A composition document or render problem, named plainly."""


def _value(track_or_float: float | PropertyTrack, t: float) -> float:
    if isinstance(track_or_float, PropertyTrack):
        return float(track_or_float.sample(t))
    return float(track_or_float)


def _serialise_effect(effect: dict[str, Any]) -> dict[str, Any]:
    """An effect for ``to_dict``: track-valued params become
    ``{"track": ...}`` so the document stays JSON-safe."""
    out = dict(effect)
    params = effect.get("params") or {}
    out["params"] = {
        k: ({"track": v.to_dict()} if isinstance(v, PropertyTrack) else v)
        for k, v in params.items()}
    return out


def _restore_effect(effect: dict[str, Any]) -> dict[str, Any]:
    """An effect from ``from_dict``: ``{"track": ...}`` params become
    :class:`PropertyTrack` objects again."""
    out = dict(effect)
    params = effect.get("params") or {}
    out["params"] = {
        k: (PropertyTrack.from_dict(v["track"])
            if isinstance(v, dict) and "track" in v else v)
        for k, v in params.items()}
    return out


def _resolve_effect_params(params: dict[str, Any], t: float) -> dict[str, Any]:
    """Effect params at time ``t``: track values are sampled, every
    other value (numbers, colours, names, paths, points, rects)
    passes through untouched."""
    return {k: (float(v.sample(t)) if isinstance(v, PropertyTrack) else v)
            for k, v in params.items()}


def flatten_rgba(img: Image.Image,
                 background: tuple[int, int, int] = (0, 0, 0)) -> Image.Image:
    """Composite an RGBA image over an opaque ``background`` and
    return RGB. ``render_composition`` returns RGBA — a keyed layer is
    transparent where the screen was — and the composition's
    ``background`` is the flatten backdrop: the video frame, the film
    clip and the camera all see the flattened frame, never the
    transparent canvas."""
    if img.mode != "RGBA":
        return img.convert("RGB")
    base = Image.new("RGBA", img.size, (*background, 255))
    base.alpha_composite(img)
    return base.convert("RGB")


@dataclass
class Layer:
    """One layer of a composition.

    ``transform`` keys: ``position_x``, ``position_y`` (canvas
    pixels; default centres the layer), ``scale`` (default 1.0),
    ``rotation`` (degrees, default 0). Each value is a plain number
    or a :class:`~.keyframes.PropertyTrack`. ``opacity`` is a number
    or a track too. ``effects`` is a list of ``{"name": ..., "params":
    {...}}`` raster effects, applied bottom-to-top in order; an
    effect parameter may itself be a :class:`PropertyTrack`, sampled
    at the frame time — so a keyer's tolerance can open over a shot.

    An ``html`` layer carries a whole HTML page in ``html`` (inline,
    no network): the page is rendered in a browser tab at the layer's
    size and its ``__devon_seek(t)`` function — named by
    ``html_seek`` — moves it to time ``t``. The browser is never
    imported here: rendering an ``html`` layer needs an ``html_frame``
    callable passed to :func:`render_composition`, which turns
    ``(html, seek_js, t, width, height)`` into a PIL image.
    """

    kind: str = "solid"
    color: tuple[int, int, int] = (0, 0, 0)
    text: str = ""
    font_size: int = 48
    image_path: str | None = None
    shape: str = "rect"
    html: str = ""
    html_seek: str = ""
    size: tuple[int, int] | None = None
    transform: dict[str, float | PropertyTrack] = field(default_factory=dict)
    opacity: float | PropertyTrack = 1.0
    blend: str = "normal"
    effects: list[dict[str, Any]] = field(default_factory=list)
    visible: bool = True

    def __post_init__(self) -> None:
        if self.kind not in LAYER_KINDS:
            raise CompositionError(
                f"layer kind must be one of {LAYER_KINDS}, got {self.kind!r}")
        if self.blend not in BLEND_MODES:
            raise CompositionError(
                f"blend mode must be one of {BLEND_MODES}, got {self.blend!r}")
        if len(self.color) != 3 or any(
                not isinstance(c, int) or c < 0 or c > 255 for c in self.color):
            raise CompositionError(
                f"layer color must be (r, g, b) 0..255, got {self.color!r}")
        if self.kind == "image" and not self.image_path:
            raise CompositionError("an image layer needs image_path")
        if self.kind == "text" and not self.text:
            raise CompositionError("a text layer needs text")
        if self.kind == "html":
            if not self.html:
                raise CompositionError("an html layer needs html")
            if (_HTML_MAX_BYTES
                    and len(self.html.encode("utf-8")) > _HTML_MAX_BYTES):
                raise CompositionError(
                    f"html layer exceeds {_HTML_MAX_BYTES} bytes")
        if self.size is not None and (self.size[0] <= 0 or self.size[1] <= 0):
            raise CompositionError(f"layer size must be positive, got {self.size!r}")
        for key in self.transform:
            if key not in ("position_x", "position_y", "scale", "rotation"):
                raise CompositionError(
                    f"unknown transform key {key!r} — position_x, "
                    f"position_y, scale, rotation")
        for effect in self.effects:
            if effect.get("name") not in fx_effects.list_effects():
                raise CompositionError(
                    f"unknown layer effect {effect.get('name')!r}")

    # -- serialisation -------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        def _serialise(value: float | PropertyTrack) -> Any:
            if isinstance(value, PropertyTrack):
                return {"track": value.to_dict()}
            return value

        return {
            "kind": self.kind,
            "color": list(self.color),
            "text": self.text,
            "font_size": self.font_size,
            "image_path": self.image_path,
            "shape": self.shape,
            "html": self.html,
            "html_seek": self.html_seek,
            "size": list(self.size) if self.size else None,
            "transform": {k: _serialise(v)
                          for k, v in self.transform.items()},
            "opacity": _serialise(self.opacity),
            "blend": self.blend,
            "effects": [_serialise_effect(e) for e in self.effects],
            "visible": self.visible,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Layer:
        def _restore(value: Any) -> float | PropertyTrack:
            if isinstance(value, dict) and "track" in value:
                return PropertyTrack.from_dict(value["track"])
            return float(value)

        return cls(
            kind=str(data.get("kind", "solid")),
            color=tuple(data.get("color", (0, 0, 0))),
            text=str(data.get("text", "")),
            font_size=int(data.get("font_size", 48)),
            image_path=data.get("image_path"),
            shape=str(data.get("shape", "rect")),
            html=str(data.get("html", "")),
            html_seek=str(data.get("html_seek", "")),
            size=tuple(data["size"]) if data.get("size") else None,
            transform={k: _restore(v)
                       for k, v in (data.get("transform") or {}).items()},
            opacity=_restore(data.get("opacity", 1.0)),
            blend=str(data.get("blend", "normal")),
            effects=[_restore_effect(e) for e in (data.get("effects") or [])],
            visible=bool(data.get("visible", True)),
        )


@dataclass
class Composition:
    """A motion-graphics composition: a canvas, a layer stack, a
    duration, an optional 3D camera."""

    width: int
    height: int
    fps: float = 24.0
    duration: float = 1.0
    background: tuple[int, int, int] = (0, 0, 0)
    layers: list[Layer] = field(default_factory=list)
    camera: Camera3D | None = None

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise CompositionError("composition canvas must be positive")
        if self.fps <= 0:
            raise CompositionError("composition fps must be > 0")
        if self.duration <= 0:
            raise CompositionError("composition duration must be > 0")
        if self.camera is not None and not isinstance(self.camera, Camera3D):
            self.camera = Camera3D.from_dict(dict(self.camera))

    def add_layer(self, layer: Layer) -> Layer:
        self.layers.append(layer)
        return layer

    @property
    def n_frames(self) -> int:
        return max(1, int(round(self.duration * self.fps)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width, "height": self.height,
            "fps": self.fps, "duration": self.duration,
            "background": list(self.background),
            "layers": [layer.to_dict() for layer in self.layers],
            "camera": self.camera.to_dict() if self.camera else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Composition:
        return cls(
            width=int(data["width"]), height=int(data["height"]),
            fps=float(data.get("fps", 24.0)),
            duration=float(data.get("duration", 1.0)),
            background=tuple(data.get("background", (0, 0, 0))),
            layers=[Layer.from_dict(item)
                    for item in data.get("layers") or []],
            camera=Camera3D.from_dict(data["camera"])
            if data.get("camera") else None,
        )


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def _render_layer_bitmap(layer: Layer, comp: Composition,
                         t: float, html_frame=None) -> Image.Image:
    """The layer's own pixels at its own size (before transform).

    ``html_frame`` is the browser-backed frame source for ``html``
    layers: a callable ``(html, seek_js, t, width, height) -> PIL
    image``. Without one, an ``html`` layer is an error naming the
    missing source — never a blank frame.
    """
    size = layer.size or (comp.width, comp.height)
    if layer.kind == "html":
        if html_frame is None:
            raise CompositionError(
                "an html layer needs an html_frame callable — pass one to "
                "render_composition; the effects compositor never opens a "
                "browser itself")
        frame = html_frame(layer.html,
                           layer.html_seek or DEFAULT_HTML_SEEK_JS,
                           t, size[0], size[1])
        if not isinstance(frame, Image.Image):
            raise CompositionError(
                "html_frame must return a PIL image, got "
                f"{type(frame).__name__}")
        if frame.size != size:
            frame = frame.resize(size, Image.BICUBIC)
        return frame.convert("RGBA")
    if layer.kind == "solid":
        return Image.new("RGBA", size, (*layer.color, 255))
    if layer.kind == "shape":
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        if layer.shape == "ellipse":
            draw.ellipse([0, 0, size[0] - 1, size[1] - 1],
                         fill=(*layer.color, 255))
        else:
            draw.rectangle([0, 0, size[0] - 1, size[1] - 1],
                           fill=(*layer.color, 255))
        return img
    if layer.kind == "text":
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = find_font(layer.font_size)
        draw.text((size[0] / 2, size[1] / 2), layer.text,
                  font=font, fill=(*layer.color, 255), anchor="mm")
        return img
    if layer.kind == "image":
        src = Image.open(str(layer.image_path)).convert("RGBA")
        # cover-fit: fill the layer box, centre-cropped
        scale = max(size[0] / src.size[0], size[1] / src.size[1])
        fitted = src.resize((max(1, int(src.size[0] * scale)),
                             max(1, int(src.size[1] * scale))),
                            Image.BICUBIC)
        left = (fitted.size[0] - size[0]) // 2
        top = (fitted.size[1] - size[1]) // 2
        return fitted.crop((left, top, left + size[0], top + size[1]))
    raise CompositionError(f"cannot render layer kind {layer.kind!r}")


def _blend(base: np.ndarray, layer: np.ndarray, mode: str) -> np.ndarray:
    """Blend RGB arrays (0..255 floats) under ``mode``."""
    if mode == "multiply":
        return base * layer / 255.0
    if mode == "screen":
        return 255.0 - (255.0 - base) * (255.0 - layer) / 255.0
    if mode == "overlay":
        low = 2.0 * base * layer / 255.0
        high = 255.0 - 2.0 * (255.0 - base) * (255.0 - layer) / 255.0
        return np.where(base < 128, low, high)
    if mode == "add":
        return np.clip(base + layer, 0, 255)
    return layer


def render_composition(comp: Composition, t: float,
                       *, html_frame=None) -> Image.Image:
    """The composition's frame at time ``t`` (seconds), RGBA.

    The canvas starts transparent: a keyed layer is transparent
    where the screen was, and the composition's ``background`` is
    only the flatten backdrop (see :func:`flatten_rgba`), not a
    layer. Effect parameters that are :class:`PropertyTrack` objects
    are sampled at ``t``.

    ``html_frame`` is the browser-backed frame source for ``html``
    layers (see :func:`_render_layer_bitmap`); compositions without
    one render exactly as before.
    """
    canvas = Image.new("RGBA", (comp.width, comp.height), (0, 0, 0, 0))
    for layer in comp.layers:
        if not layer.visible:
            continue
        bitmap = _render_layer_bitmap(layer, comp, t,
                                      html_frame=html_frame)
        scale = _value(layer.transform.get("scale", 1.0), t)
        if scale != 1.0:
            bitmap = bitmap.resize(
                (max(1, int(bitmap.size[0] * scale)),
                 max(1, int(bitmap.size[1] * scale))), Image.BICUBIC)
        rotation = _value(layer.transform.get("rotation", 0.0), t)
        if rotation:
            bitmap = bitmap.rotate(rotation, resample=Image.BICUBIC,
                                   expand=False)
        for effect in layer.effects:
            params = _resolve_effect_params(effect.get("params") or {}, t)
            result = fx_effects.apply_effect(effect["name"], bitmap, params)
            # RGB effects come back RGB; RGBA effects (the keyers)
            # keep the matte — the canvas stays RGBA either way.
            bitmap = result if result.mode == "RGBA" \
                else result.convert("RGBA")
        opacity = _value(layer.opacity, t)
        if not 0.0 <= opacity <= 1.0:
            raise CompositionError(
                f"layer opacity {opacity} out of range [0, 1]")
        if opacity < 1.0:
            alpha = np.asarray(bitmap.split()[3], dtype=np.float64)
            alpha = np.clip(alpha * opacity, 0, 255).astype(np.uint8)
            bitmap.putalpha(Image.fromarray(alpha, mode="L"))
        px = _value(layer.transform.get(
            "position_x", (comp.width - bitmap.size[0]) / 2.0), t)
        py = _value(layer.transform.get(
            "position_y", (comp.height - bitmap.size[1]) / 2.0), t)
        x0, y0 = int(round(px)), int(round(py))
        if layer.blend == "normal":
            canvas.alpha_composite(bitmap, (x0, y0))
            continue
        # non-normal blends work on the overlapped region
        x1, y1 = x0 + bitmap.size[0], y0 + bitmap.size[1]
        cx0, cy0 = max(0, x0), max(0, y0)
        cx1, cy1 = min(comp.width, x1), min(comp.height, y1)
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        region = np.asarray(
            canvas.crop((cx0, cy0, cx1, cy1)).convert("RGB"),
            dtype=np.float64)
        over = np.asarray(
            bitmap.crop((cx0 - x0, cy0 - y0, cx1 - x0, cy1 - y0)),
            dtype=np.float64)
        blended = _blend(region, over[:, :, :3], layer.blend)
        alpha = over[:, :, 3:4] / 255.0
        merged = region * (1 - alpha) + blended * alpha
        patch = Image.fromarray(
            np.clip(merged, 0, 255).astype(np.uint8), mode="RGB")
        canvas.paste(patch, (cx0, cy0))
    out = canvas
    if comp.camera is not None:
        # The camera works on a flat RGB plate: flatten over the
        # background, warp, and return RGBA (the warp flattens).
        out = apply_camera(flatten_rgba(out, comp.background),
                           comp.camera,
                           background=comp.background).convert("RGBA")
    return out


def render_composition_video(comp: Composition, out: str | Path, *,
                             workdir: str | Path | None = None,
                             audio: str | Path | None = None,
                             html_frame=None) -> dict[str, Any]:
    """Render the whole composition to an MP4 via the motion-studio
    frame pipe. Returns a report dict; raises CompositionError only
    for a bad document — an encode failure raises the pipe's own
    error with ffmpeg's stderr attached."""
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if workdir is not None:
        Path(workdir).mkdir(parents=True, exist_ok=True)
    n = comp.n_frames
    render_sequence(n, comp.width, comp.height, comp.fps, out_path,
                    lambda i, t: np.asarray(flatten_rgba(
                        render_composition(comp, t, html_frame=html_frame),
                        comp.background)),
                    audio=audio)
    return {"ok": True, "path": str(out_path), "frames": n,
            "duration": comp.duration, "fps": comp.fps,
            "width": comp.width, "height": comp.height}
