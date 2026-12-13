"""Lyric video — the production-team pipeline.

Lighting department — palettes, gradients, beat-reactive
pulse, cover-art glow.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .shader import ShaderDept

LIGHTING_PALETTES: dict[str, tuple[str, str]] = {
    "neon": ("#0b0014", "#ff2e88"),
    "midnight": ("#020617", "#38bdf8"),
    "sunset": ("#1a0500", "#ff7a18"),
    "forest": ("#02120a", "#34d399"),
    "mono": ("#000000", "#e5e5e5"),
}


@dataclass
class LightingDesign:
    name: str
    colors: tuple[str, str]
    mode: str = "gradient"  # gradient | pulse | cover
    beat_reactive: bool = True
    cover_image: str = ""


class LightingDept:
    """Lighting design: palette + mode + beat-reactive pulse."""

    @staticmethod
    def design(name: str = "neon", *, cover_image: str = "",
               mode: str = "gradient") -> LightingDesign:
        if name == "shader":
            return LightingDesign(name="shader",
                                  colors=LIGHTING_PALETTES["neon"],
                                  mode="shader", cover_image=cover_image)
        colors = LIGHTING_PALETTES.get(name, LIGHTING_PALETTES["neon"])
        return LightingDesign(name=name, colors=colors, mode=mode,
                              cover_image=cover_image)

    @staticmethod
    def background(design: LightingDesign, t: float, w: int, h: int,
                   amplitude: float = 0.5):
        """The background frame at time ``t`` (PIL Image)."""
        if design.mode == "shader":
            return ShaderDept.background(t, w, h, amplitude,
                                         colors=design.colors)
        import numpy as np
        from PIL import Image, ImageFilter

        def _hex(c: str) -> tuple[int, int, int]:
            c = c.lstrip("#")
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

        c0 = np.array(_hex(design.colors[0]), dtype=np.float32)
        c1 = np.array(_hex(design.colors[1]), dtype=np.float32)
        if design.mode == "cover" and design.cover_image:
            try:
                from PIL import Image as _Im
                im = _Im.open(design.cover_image).convert("RGB")
                s = max(w / im.width, h / im.height)
                im = im.resize((int(im.width * s) + 1,
                                int(im.height * s) + 1), _Im.LANCZOS)
                zoom = 1.0 + 0.05 * math.sin(t * 0.3)
                cw, ch = int(w * zoom), int(h * zoom)
                bg = im.resize((cw, ch), _Im.LANCZOS).filter(
                    ImageFilter.GaussianBlur(22))
                bg = bg.crop(((cw - w) // 2, (ch - h) // 2,
                              (cw + w) // 2, (ch + h) // 2))
                dark = _Im.new("RGB", (w, h), (0, 0, 0))
                return _Im.blend(bg, dark, 0.55)
            except Exception:
                pass
        k = 0.5 + 0.5 * math.sin(t * 0.35)
        if design.mode == "pulse" and design.beat_reactive:
            k = max(0.0, min(1.0, k + amplitude * 0.35))
        ys = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        arr = c0[None, None, :] * (1 - ys) + c1[None, None, :] * ys
        arr = arr * (0.92 + 0.08 * k)
        base = Image.fromarray(np.clip(
            np.repeat(arr, w, axis=1), 0, 255).astype(np.uint8))
        if design.mode == "pulse":
            glow = Image.new("RGB", (w, h),
                             tuple(int(v) for v in _hex(design.colors[1])))
            base = Image.blend(base, glow, 0.12 * amplitude)
        return base
