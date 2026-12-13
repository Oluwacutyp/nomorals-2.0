"""Lyric video — the production-team pipeline.

Shader department — the GLSL plasma field, evaluated two
ways: as real GLSL, and with numpy for the Python pipe.
"""

from __future__ import annotations

from pathlib import Path


class ShaderDept:
    """GLSL-driven visuals, evaluated two ways.

    The shader source lives at
    ``nomorals/music/renderers/shaders/neon_plasma.glsl`` — a real
    GLSL fragment shader that runs as-is in any GLSL runtime
    (Shadertoy, glslViewer, a GPU notebook).  Here, :meth:`background`
    evaluates the SAME equations with numpy (vectorised, low-res then
    upscaled), so the visual is identical in both worlds: one visual,
    two languages, no video model.
    """

    @staticmethod
    def glsl_path() -> str:
        return str(Path(__file__).resolve().parent.parent
                   / "renderers" / "shaders" / "neon_plasma.glsl")

    @staticmethod
    def glsl_source() -> str:
        return Path(ShaderDept.glsl_path()).read_text(encoding="utf-8")

    @staticmethod
    def background(t: float, w: int, h: int, amplitude: float = 0.5,
                   colors: tuple[str, str] = ("#0b0014", "#ff2e88")):
        """The plasma field at time ``t`` (PIL Image)."""
        import numpy as np
        from PIL import Image

        def _hex(c: str) -> tuple[float, float, float]:
            c = c.lstrip("#")
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))

        sw, sh = max(2, w // 4), max(2, h // 4)
        ys, xs = np.mgrid[0:sh, 0:sw].astype(np.float32)
        uvx = xs / sw
        uvy = ys / sh
        px = (uvx - 0.5) * (w / h)
        py = uvy - 0.5
        tt = t * 0.35
        wv = (np.sin(px * 3.0 + tt) + np.sin(py * 4.0 - tt * 1.3)
              + np.sin((px + py) * 5.0 + tt * 0.7))
        field = 0.5 + 0.5 * np.sin(wv)
        field = np.clip(field * (0.85 + 0.45 * amplitude), 0.0, 1.0)
        c0 = np.array(_hex(colors[0]), dtype=np.float32)
        c1 = np.array(_hex(colors[1]), dtype=np.float32)
        col = c0[None, None, :] * (1 - uvy[..., None]) \
            + c1[None, None, :] * uvy[..., None]
        col = col * (1 - field[..., None] * 0.55) \
            + c1[None, None, :] * (field[..., None] * 0.55)
        base = Image.fromarray(np.clip(col, 0, 255).astype(np.uint8))
        return base.resize((w, h), Image.LANCZOS)
