"""3D explanatory diagrams as motion-studio frames.

The headless 3D rasterizer (``nomorals.visuals.raster3d``) as a
motion-studio frame function — the same shape as
``explainers.frame_image`` so the lyric-video pipeline, cover
video, and any project that sequences explainer frames can use a
3D diagram as a shot: ``frame_image_3d(design, size, t)`` is the
pure frame function, ``render_3d_still`` writes the PNG.

A design is a 3D scene spec — either a visuals ``kind='scene'``
spec or a bare motion-rungs scene spec (``camera`` /
``background`` / ``objects`` / ``lights``). ``t`` is the fixed
spin time in seconds, so a sequence of frames at increasing ``t``
is a deterministic turntable. Particles are skipped by the
rasterizer and named in the record, never faked.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

__all__ = ["frame_image_3d", "render_3d_still", "validate_3d_design"]


def validate_3d_design(design: Any) -> dict[str, Any]:
    """A 3D diagram design → the validated visuals scene spec."""
    from ...visuals.raster3d import Raster3DError
    from ...visuals.spec import SceneSpecError, validate_scene_spec

    if not isinstance(design, dict):
        raise Raster3DError("3D diagram design must be a dict")
    if design.get("kind") == "scene":
        try:
            validated = validate_scene_spec(design)
        except SceneSpecError as exc:
            raise Raster3DError(f"3D diagram design: {exc}") from None
    elif "objects" in design:
        wrapped = {"kind": "scene",
                   "title": str(design.get("title", "")),
                   "camera": design.get("camera") or {},
                   "background": design.get("background", "#101018"),
                   "objects": design.get("objects") or []}
        try:
            validated = validate_scene_spec(wrapped)
        except SceneSpecError as exc:
            raise Raster3DError(f"3D diagram design: {exc}") from None
    else:
        raise Raster3DError(
            "3D diagram design needs 'objects' (a bare scene spec) or "
            "kind='scene'")
    # The visuals validator drops particles (it has no particle
    # rung); keep them so the rasterizer can name the skip instead
    # of silently losing the fountain.
    if design.get("particles") is not None:
        validated["particles"] = design["particles"]
    return validated


def frame_image_3d(design: dict[str, Any],
                   size: tuple[int, int],
                   t: float = 0.0, duration: float = 1.0, *,
                   segments: int | None = None):
    """One 3D diagram frame as a PIL image — the pure frame function.

    ``t``/``duration`` mirror ``explainers.frame_image``: ``t``
    is the spin time in seconds, so a sequence over ``t`` turns
    the diagram. Deterministic for a fixed ``t``.
    """
    from ...visuals.raster3d import render_scene_image

    spec = validate_3d_design(design)
    _ = duration  # the still has no build steps; t carries the motion
    result = render_scene_image(spec, size, t=float(t),
                                segments=segments)
    return result["image"]


def render_3d_still(design: dict[str, Any],
                    out: str | os.PathLike, *,
                    size: tuple[int, int] = (1280, 720),
                    t: float = 0.0) -> dict[str, Any]:
    """Render one 3D diagram to ``out`` (PNG); return the record.

    The record carries the path, the size, the per-object
    projected boxes (what the render actually shows), the rung's
    notes, and ``deterministic: True``.
    """
    from ...visuals.raster3d import render_scene_png

    spec = validate_3d_design(design)
    target = Path(out)
    record = render_scene_png(spec, str(target), size, t=float(t))
    record["design_title"] = spec.get("title", "")
    return record
