"""The software 3D rung (§1.5e, engine 3 of 2 — the headless one).

Devon's own software rasterizer (``nomorals.visuals.raster3d``)
as a :class:`~.scene3d.SceneRenderer`: a ``Scene3D`` document
plus a frame range become ``f_%04d.png`` frames, one per
requested frame, through the same deterministic frame function
the brain's render → perceive → understand loop uses. No GPU,
no Blender binary, no network — the always-works tier, and the
honest fallback when the native rungs are not there.

The mapping is the capabilities declaration, stated plainly:

* Primitive meshes map 1:1 — cube→box, sphere, plane, cylinder,
  cone. Explicit meshes are skipped with a note (the rasterizer
  only draws primitives); a scene of only explicit meshes
  renders its background and says so.
* Materials map colour + roughness/metalness (phong shininess
  becomes roughness; flat becomes unlit white shading). Opacity
  < 1 is noted, not rendered — the rasterizer is opaque.
* Lights map ambient/directional/point. Spot lights are skipped
  with a note (the motion spec has no spot kind).
* Animation is baked, never re-derived: each frame is rendered
  from ``scene_state_at``'s evaluated world matrices, so the
  rung cannot diverge from the document on animation math.
* The camera aims at the origin in the rasterizer (the
  OrbitControls default). A camera whose forward direction is
  not origin-aimed is noted per render, and the position + fov
  are still honoured.
* Deterministic: ``deterministic=True`` — the same document +
  frame set gives byte-identical frames.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .scene3d import (
    RendererCapabilities,
    RendererProbe,
    Scene3D,
    Scene3DError,
    get_renderer,
    register_renderer,
    registered_renderers,
    scene_state_at,
)

__all__ = [
    "RENDERER_NAME",
    "SoftwareSceneRenderer",
    "register_software_renderer",
    "scene3d_to_motion_spec",
]

RENDERER_NAME = "software3d"

#: Scene3D primitive → motion-spec object type.
_PRIMITIVE_MAP = {
    "cube": "box",
    "sphere": "sphere",
    "plane": "plane",
    "cylinder": "cylinder",
    "cone": "cone",
}


def _rgb_to_hex(rgb: Sequence[float]) -> str:
    clamped = [max(0.0, min(1.0, float(c))) for c in rgb[:3]]
    r, g, b = (int(round(c * 255)) for c in clamped)
    return f"#{r:02X}{g:02X}{b:02X}"


def _euler_xyz_from_matrix(m: Sequence[float]) -> tuple[float, float, float]:
    """Row-major rotation 3x3 → Euler XYZ (radians).

    The inverse of the rasterizer's ``R = Rx * Ry * Rz``: with
    ``R[0][2] = sin(y)``, ``x = atan2(-R[1][2], R[2][2])`` and
    ``z = atan2(-R[0][1], R[0][0])``. Near gimbal lock
    (|sin y| ~ 1) the x/z split is degenerate — x takes the
    remaining angle, z is 0.
    """
    r00, r01, r02 = m[0], m[1], m[2]
    r10, r11, r12 = m[4], m[5], m[6]
    r22 = m[10]
    sy = max(-1.0, min(1.0, r02))
    y = math.asin(sy)
    if abs(sy) < 0.9999:
        x = math.atan2(-r12, r22)
        z = math.atan2(-r01, r00)
    else:
        x = math.atan2(r10, r11)
        z = 0.0
    return (x, y, z)


def scene3d_to_motion_spec(scene: Scene3D, frame: int) -> dict[str, Any]:
    """A ``Scene3D`` document at ``frame`` → a motion scene spec.

    Pure data: the evaluated frame state (world matrices,
    materials, camera) becomes the rasterizer's spec, plus the
    ``notes`` list naming every approximation or skip. Raises
    :class:`Scene3DError` when the document has no renderable
    mesh or light at all — a background-only frame is a refusal
    at the ``render_frames`` layer, not here, so callers can
    still inspect the conversion.
    """
    state = scene_state_at(scene, frame)
    notes: list[str] = []
    camera = state.camera
    cam_pos = [float(v) for v in camera["position"]]
    # The rasterizer aims at the origin; say so when the camera
    # does not.
    wm = camera["world_matrix"]
    forward = (-float(wm[2]), -float(wm[6]), -float(wm[10]))
    flen = math.sqrt(sum(c * c for c in forward))
    if flen > 0:
        forward = tuple(c / flen for c in forward)
        aim = tuple(-c for c in cam_pos)
        alen = math.sqrt(sum(c * c for c in aim))
        if alen > 0:
            aim = tuple(c / alen for c in aim)
            dot = sum(a * b for a, b in zip(forward, aim, strict=True))
            if dot < math.cos(math.radians(5)):
                notes.append(
                    "camera does not aim at the origin — the "
                    "rasterizer aims at the origin, so the framing "
                    "differs from a camera-true render")
    background = _rgb_to_hex(state.background)
    objects: list[dict[str, Any]] = []
    lights: list[dict[str, Any]] = []
    for name, entry in state.nodes.items():
        if not entry.get("visible", True):
            continue
        if entry.get("kind") == "light" and entry.get("light"):
            light = entry["light"]
            kind = str(light.get("kind", "point"))
            if kind not in ("ambient", "directional", "point"):
                notes.append(f"light {name!r} ({kind}) skipped — "
                             "the software rung has no spot lights")
                continue
            out: dict[str, Any] = {
                "type": kind,
                "color": _rgb_to_hex(light.get("color", (1, 1, 1))),
                "intensity": float(light.get("intensity", 1.0)),
            }
            if kind in ("directional", "point"):
                out["position"] = [float(v) for v in
                                   entry.get("world_position", (0, 0, 0))]
            if kind == "point":
                out["distance"] = 0
            lights.append(out)
            continue
        if entry.get("kind") != "mesh" or not entry.get("mesh"):
            continue
        mesh = entry["mesh"]
        if mesh.get("kind") != "primitive":
            notes.append(f"mesh {name!r} skipped — explicit meshes "
                         "are not drawn by the software rung")
            continue
        primitive = str(mesh.get("primitive", "cube"))
        if primitive not in _PRIMITIVE_MAP:
            notes.append(f"mesh {name!r} skipped — unknown primitive "
                         f"{primitive!r}")
            continue
        matrix = entry["world_matrix"]
        # Scale is the column lengths of the rotation part.
        scales = [math.sqrt(matrix[c] ** 2 + matrix[4 + c] ** 2
                            + matrix[8 + c] ** 2)
                  for c in range(3)]
        rot = [matrix[i] for i in (0, 1, 2, 4, 5, 6, 8, 9, 10)]
        # De-scale the rotation part before extracting Euler angles.
        unit = []
        for r in range(3):
            for c in range(3):
                unit.append(rot[r * 3 + c] / scales[c]
                            if scales[c] else rot[r * 3 + c])
        rotation = _euler_xyz_from_matrix(
            [unit[0], unit[1], unit[2], 0.0,
             unit[3], unit[4], unit[5], 0.0,
             unit[6], unit[7], unit[8], 0.0,
             0.0, 0.0, 0.0, 1.0])
        params = dict(mesh.get("params") or {})
        size = _primitive_size(primitive, params, scales, name, notes)
        material = entry.get("material") or {}
        color = _rgb_to_hex(material.get("color", (1, 1, 1)))
        roughness = 0.6
        metalness = 0.1
        if material.get("kind") == "phong":
            shininess = float(material.get("shininess", 32.0))
            roughness = max(0.0, min(1.0, 1.0 - shininess / 128.0))
        if material.get("kind") == "flat":
            roughness = 1.0
        opacity = float(material.get("opacity", 1.0))
        if opacity < 1.0:
            notes.append(f"mesh {name!r} has opacity {opacity} — "
                         "the rasterizer is opaque, rendered solid")
        objects.append({
            "type": _PRIMITIVE_MAP[primitive],
            "size": size,
            "position": [float(v) for v in
                         entry.get("world_position", (0, 0, 0))],
            "rotation": [float(v) for v in rotation],
            "color": color,
            "roughness": roughness,
            "metalness": metalness,
            "spin": False,
        })
    if not lights:
        notes.append("no lights in the scene — the validator's "
                     "default ambient + directional apply")
    return {
        "camera": {"position": cam_pos, "fov": float(camera["fov"])},
        "background": background,
        "objects": objects,
        "lights": lights,
        "notes": notes,
    }


def _primitive_size(primitive: str, params: dict[str, Any],
                    scales: list[float], name: str,
                    notes: list[str]) -> Any:
    """Mesh params + node scale → the motion spec's ``size``."""
    if primitive == "cube":
        size = float(params.get("size", 1.0))
        return [size * scales[0], size * scales[1], size * scales[2]]
    if primitive == "sphere":
        radius = float(params.get("radius", params.get("size", 1.0)))
        return radius * (sum(scales) / 3.0)
    if primitive == "plane":
        width = float(params.get("width", params.get("size", 1.0)))
        height = float(params.get("height", params.get("size", 1.0)))
        return [width * scales[0], height * scales[1]]
    if primitive == "cylinder":
        radius = float(params.get("radius", params.get("size", 1.0)))
        height = float(params.get("height", params.get("size", 1.0)))
        return [radius * scales[0], height * scales[1]]
    if primitive == "cone":
        radius = float(params.get("radius", params.get("size", 1.0)))
        height = float(params.get("height", params.get("size", 1.0)))
        if abs(radius - height) > 1e-9:
            notes.append(
                f"mesh {name!r} is a cone with radius != height — "
                "the motion spec sizes a cone by one number, so "
                "radius is used for both")
        return radius * (sum(scales) / 3.0)
    return 1.0


class SoftwareSceneRenderer:
    """The headless software rung behind the scene3d registry."""

    name = RENDERER_NAME

    def capabilities(self) -> RendererCapabilities:
        # The declaration must use the registry's vocabulary:
        # node/mesh kinds by their SceneNode/Mesh kind names and
        # animated props by bare prop name (scene_requirements
        # strips the track scope). Omitting node_kinds/mesh_kinds
        # (or scoping the props) makes capability_gaps refuse
        # every real scene at resolve time even though
        # render_frames handles it.
        return RendererCapabilities(
            # format3d too: the format seam resolves a rung for the
            # camera3d canvas and steers the spec as data — this
            # rung renders that canvas with no download, so it is
            # the offline serving rung when rust/blender are absent.
            surfaces=("scene3d", "format3d"),
            node_kinds=("group", "mesh", "light"),
            mesh_kinds=("primitive",),
            primitives=tuple(sorted(_PRIMITIVE_MAP)),
            material_kinds=("flat", "lambert", "phong"),
            light_kinds=("ambient", "directional", "point"),
            animated_props=("position", "rotation", "scale",
                            "intensity", "fov", "color"),
            deterministic=True,
            notes=("pure-Python rasterizer: no GPU, no Blender, no "
                   "network; explicit meshes and spot lights are "
                   "skipped with a note; the camera aims at the "
                   "origin"))

    def probe(self) -> RendererProbe:
        try:
            import PIL  # noqa: F401
        except ImportError:
            return RendererProbe(
                available=False,
                reason="software3d needs Pillow (PIL not installed)")
        return RendererProbe(available=True, reason="")

    def present_probe(self) -> RendererProbe:
        """Already-present check: probing never provisions, so the
        present probe is the probe."""
        return self.probe()

    def render_frames(self, scene: Scene3D, *,
                      frames: Sequence[int],
                      workdir: str | os.PathLike) -> dict[str, Any]:
        from ...visuals.raster3d import render_scene_png

        frame_list = sorted({int(f) for f in frames})
        if not frame_list:
            raise Scene3DError("software3d rung: no frames requested")
        probe = self.probe()
        if not probe.available:
            raise Scene3DError(
                f"software3d rung unavailable: {probe.reason}")
        out = Path(workdir)
        out.mkdir(parents=True, exist_ok=True)
        frames_dir = out / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        width = int(scene.output.get("width", 1280))
        height = int(scene.output.get("height", 720))
        all_notes: list[str] = []
        rendered: list[int] = []
        for frame in frame_list:
            converted = scene3d_to_motion_spec(scene, frame)
            all_notes.extend(converted.pop("notes"))
            objects = converted["objects"]
            if not objects:
                raise Scene3DError(
                    "software3d rung: frame "
                    f"{frame} has no renderable primitive mesh "
                    "(explicit meshes are skipped — see notes)")
            record = render_scene_png(
                converted, str(frames_dir / f"f_{frame:04d}.png"),
                size=(width, height))
            all_notes.extend(record.get("notes", []))
            rendered.append(frame)
        seen: list[str] = []
        for note in all_notes:
            if note not in seen:
                seen.append(note)
        return {
            "renderer": self.name,
            "scene_hash": scene.doc_hash or scene.compute_hash(),
            "frames": rendered,
            "frames_dir": str(frames_dir),
            "pattern": "f_%04d.png",
            "width": width,
            "height": height,
            "framerate": scene.output.get("fps", 30),
            "deterministic": True,
            "notes": seen,
        }


def register_software_renderer(
        renderer: SoftwareSceneRenderer | None = None
        ) -> SoftwareSceneRenderer:
    """Register the software rung (idempotent — engines register at
    import/wiring time; a second registration of the same rung is
    the same rung)."""
    renderer = renderer or SoftwareSceneRenderer()
    if renderer.name in registered_renderers():
        existing = get_renderer(renderer.name)
        assert isinstance(existing, SoftwareSceneRenderer)
        return existing
    register_renderer(renderer)
    return renderer


# engines register at their own import/wiring time (the registry
# docstring's contract): importing this module makes the rung
# resolvable; its probe decides availability per host.
register_software_renderer()
