"""Product-clip flow: one product photo → a 6 s vertical promo video.

A composition over the edit engine, not a new renderer — the census
found ``productshot.py`` stills-only and no video product-clip path
anywhere, so this is the genuinely-absent piece, built from pieces
that already exist:

* still → video: :func:`edit_engine.render_vertical` (looped still);
* motion: the ``ken_burns`` slow zoom (the product-reveal push);
* animated name / price: :class:`edit_engine.text.TextLayer` burns
  (name slides in, price pops in and stays to the end — the clip
  ends on the price, per the T4 brief shape);
* canvas: the ``tiktok_short`` vertical format (1080×1920, 30 fps).

The photo itself is the caller's (a product shot, e.g. from
:func:`productshot.product_shot`); this module never re-grades it —
grading belongs to the stills pipeline, not the clip flow.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..media.edit_engine import apply_effect, render_vertical
from ..media.edit_engine.text import TextLayer, burn_text_layers
from .videos import MediaEditError, video_probe

__all__ = ["product_clip", "DEFAULT_CLIP_DURATION"]

#: The T4 brief shape: a 6-second promo.
DEFAULT_CLIP_DURATION = 6.0

#: Default text timing (seconds, clip-relative): the name slides in
#: early and leaves before the price lands; the price pops in and
#: holds to the very end — the clip ends on the price.
NAME_START = 0.5
NAME_END = 3.2
PRICE_START = 3.0


def product_clip(photo: str | os.PathLike[str], *, name: str,
                 price: str,
                 out: str | os.PathLike[str] | None = None,
                 duration: float = DEFAULT_CLIP_DURATION,
                 width: int = 1080, height: int = 1920, fps: int = 30,
                 zoom: float = 1.25,
                 name_style: str = "hormozi",
                 price_style: str = "mrbeast",
                 name_animate: str = "slide",
                 price_animate: str = "outline-pop",
                 workdir: str | os.PathLike[str] | None = None,
                 suffix: str = "productclip") -> dict[str, Any]:
    """One product photo → a vertical promo clip.

    ``photo``: the product image (any format ffmpeg reads).
    ``name`` / ``price``: the animated callouts (``price`` is text —
    pass ``"$49.99"``, not a number, so currency formatting stays
    the caller's). ``duration``: clip length (default 6 s).
    ``zoom``: the ken_burns end-zoom of the slow push.

    Returns ``{"input", "output", "bytes", "seconds", "duration",
    "width", "height", "fps", "name", "price", "layers"}``.
    Raises MediaEditError on a missing photo or empty name/price.
    """
    p = Path(photo)
    if not p.exists():
        raise MediaEditError(f"no such product photo: {photo}")
    if not (name or "").strip():
        raise MediaEditError("product_clip needs a product name")
    if not (price or "").strip():
        raise MediaEditError("product_clip needs a price")
    if duration <= 0:
        raise MediaEditError("product_clip duration must be > 0")
    tmp = Path(workdir) if workdir else p.parent
    tmp.mkdir(parents=True, exist_ok=True)

    # 1. still → video (looped still, vertical canvas).
    base = render_vertical(
        p, out=tmp / f"{p.stem}.clip-base.mp4",
        fps=fps, width=width, height=height,
        still_duration=float(duration), suffix="clip-base")
    # 2. slow push — the product-reveal zoom.
    moving = apply_effect(
        base["output"], "ken_burns",
        out=tmp / f"{p.stem}.clip-zoom.mp4",
        zoom=float(zoom), direction="in", fps=fps)
    # 3. animated callouts: name slides in, price pops in and holds
    #    to the end (the clip ends on the price).
    layers = [
        TextLayer(text=name, start=NAME_START,
                  end=min(NAME_END, float(duration) - 0.5),
                  position="top", size=96, style=name_style,
                  animate=name_animate),
        TextLayer(text=price, start=PRICE_START, end=float(duration),
                  position="bottom", size=110, style=price_style,
                  animate=price_animate),
    ]
    burned = burn_text_layers(
        moving["output"], layers, width=width, height=height,
        out=out, suffix=suffix, workdir=tmp)
    info = video_probe(burned["output"])
    return {"input": str(p), "output": str(burned["output"]),
            "bytes": Path(burned["output"]).stat().st_size,
            "seconds": float(info.get("duration") or 0.0),
            "duration": round(float(info.get("duration") or 0.0), 3),
            "width": info.get("width"), "height": info.get("height"),
            "fps": fps, "name": name, "price": price,
            "layers": len(layers)}
