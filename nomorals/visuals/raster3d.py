"""Headless 3D rasterizer — the software rung that draws 3D scenes
inside the code, with no visible window, no GPU, no network.

A ``scene`` spec (the motion-rungs schema — camera, background,
objects, lights) becomes a real PNG through pure Python + Pillow:
perspective projection, triangle meshes, flat Lambert + Blinn-Phong
shading, a per-pixel z-buffer. The same spec, the same size, the
same ``t`` always yields byte-identical pixels — the deterministic
rung the brain's render → perceive → understand loop runs on.

What it is not: a three.js replacement. Particles are skipped
(the record says so — they are never faked as static dots), and
there is no texture, shadow map, or post-processing. For the
fidelity rung — the real three.js page screenshotted in headless
Chromium — see :mod:`.chromium3d`.
"""

from __future__ import annotations

import math
from array import array
from typing import Any

from .limits import env_int

__all__ = [
    "Raster3DError",
    "default_3d_spec",
    "render_scene_image",
    "render_scene_png",
]

#: Default sphere tessellation (segments around, rings top-bottom).
#: The software rung is pure Python, so this is the quality/speed
#: dial — overridable per call and via ``NM_VISUALS_3D_SEGMENTS``.
_DEFAULT_SEGMENTS = 24

#: Radial segments for cylinders / torus rings.
_RADIAL_SEGMENTS = 24


class Raster3DError(ValueError):
    """The software 3D rung refused — the message names the reason."""


def _segments() -> int:
    return max(4, env_int("NM_VISUALS_3D_SEGMENTS", _DEFAULT_SEGMENTS))


def _max_pixels() -> int:
    """0 = unlimited (the no-caps default); a caller opts into a cap."""
    return max(0, env_int("NM_VISUALS_3D_MAX_PIXELS", 0))


# ── small vector math (tuples, no numpy — this rung is stdlib-only
#    apart from Pillow, so it runs on every profile) ──────────────────


def _add(a: tuple[float, float, float],
         b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: tuple[float, float, float],
         b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a: tuple[float, float, float],
           s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a: tuple[float, float, float],
         b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: tuple[float, float, float],
           b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(a: tuple[float, float, float]) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _norm(a: tuple[float, float, float]) -> tuple[float, float, float]:
    size = _length(a)
    if size == 0:
        return (0.0, 0.0, 0.0)
    return (a[0] / size, a[1] / size, a[2] / size)


def _rot_x(angle: float) -> tuple[tuple[float, float, float], ...]:
    c, s = math.cos(angle), math.sin(angle)
    return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))


def _rot_y(angle: float) -> tuple[tuple[float, float, float], ...]:
    c, s = math.cos(angle), math.sin(angle)
    return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))


def _rot_z(angle: float) -> tuple[tuple[float, float, float], ...]:
    c, s = math.cos(angle), math.sin(angle)
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def _mat_mul(a: tuple[tuple[float, float, float], ...],
             b: tuple[tuple[float, float, float], ...]
             ) -> tuple[tuple[float, float, float], ...]:
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3))


def _mat_vec(m: tuple[tuple[float, float, float], ...],
             v: tuple[float, float, float]) -> tuple[float, float, float]:
    return (m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
            m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
            m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2])


def _euler_xyz(rx: float, ry: float, rz: float):
    """three.js default Euler order ('XYZ'): R = Rx * Ry * Rz."""
    return _mat_mul(_rot_x(rx), _mat_mul(_rot_y(ry), _rot_z(rz)))


def _hex_rgb(value: str) -> tuple[int, int, int]:
    text = (value or "#ffffff").lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _hex_rgb_f(value: str) -> tuple[float, float, float]:
    r, g, b = _hex_rgb(value)
    return (r / 255.0, g / 255.0, b / 255.0)


# ── triangle meshes ──────────────────────────────────────────────────

# A mesh is a list of triangles; each triangle is three vertices in
# object space. Normals are computed per face at shade time (flat
# shading), so meshes carry positions only.

def _mesh_box(size: list[float]) -> list[tuple]:
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    v = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
         (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
    faces = [(0, 2, 1), (0, 3, 2),      # -z
             (4, 5, 6), (4, 6, 7),      # +z
             (0, 1, 5), (0, 5, 4),      # -y
             (3, 7, 6), (3, 6, 2),      # +y
             (0, 4, 7), (0, 7, 3),      # -x
             (1, 2, 6), (1, 6, 5)]      # +x
    return [(v[a], v[b], v[c]) for a, b, c in faces]


def _mesh_plane(size: list[float]) -> list[tuple]:
    hx, hy = size[0] / 2, size[1] / 2
    v = [(-hx, -hy, 0.0), (hx, -hy, 0.0),
         (hx, hy, 0.0), (-hx, hy, 0.0)]
    return [(v[0], v[1], v[2]), (v[0], v[2], v[3])]


def _mesh_sphere(radius: float, segments: int) -> list[tuple]:
    rings = max(4, segments // 2)
    tris: list[tuple] = []
    grid: list[list[tuple[float, float, float]]] = []
    for j in range(rings + 1):
        phi = math.pi * j / rings
        row = []
        for i in range(segments + 1):
            theta = 2.0 * math.pi * i / segments
            row.append((radius * math.sin(phi) * math.cos(theta),
                        radius * math.cos(phi),
                        radius * math.sin(phi) * math.sin(theta)))
        grid.append(row)
    for j in range(rings):
        for i in range(segments):
            a, b = grid[j][i], grid[j][i + 1]
            c, d = grid[j + 1][i], grid[j + 1][i + 1]
            if j > 0:
                tris.append((a, d, b))
            if j < rings - 1:
                tris.append((a, c, d))
    return tris


def _mesh_cylinder(radius: float, height: float,
                   segments: int) -> list[tuple]:
    half = height / 2
    tris: list[tuple] = []
    top = (0.0, half, 0.0)
    bottom = (0.0, -half, 0.0)
    ring_t: list[tuple[float, float, float]] = []
    ring_b: list[tuple[float, float, float]] = []
    for i in range(segments + 1):
        theta = 2.0 * math.pi * i / segments
        x, z = radius * math.cos(theta), radius * math.sin(theta)
        ring_t.append((x, half, z))
        ring_b.append((x, -half, z))
    for i in range(segments):
        a, b = ring_t[i], ring_t[i + 1]
        c, d = ring_b[i], ring_b[i + 1]
        tris.append((a, b, d))
        tris.append((a, d, c))
        tris.append((top, a, b))
        tris.append((bottom, d, c))
    return tris


def _mesh_cone(radius: float, height: float,
               segments: int) -> list[tuple]:
    half = height / 2
    apex = (0.0, half, 0.0)
    bottom = (0.0, -half, 0.0)
    tris: list[tuple] = []
    ring: list[tuple[float, float, float]] = []
    for i in range(segments + 1):
        theta = 2.0 * math.pi * i / segments
        ring.append((radius * math.cos(theta), -half,
                     radius * math.sin(theta)))
    for i in range(segments):
        tris.append((apex, ring[i + 1], ring[i]))
        tris.append((bottom, ring[i], ring[i + 1]))
    return tris


def _mesh_torus(radius: float, tube: float, segments: int) -> list[tuple]:
    rings = segments
    sides = max(6, segments // 2)
    tris: list[tuple] = []
    grid: list[list[tuple[float, float, float]]] = []
    for i in range(rings + 1):
        u = 2.0 * math.pi * i / rings
        row = []
        for j in range(sides + 1):
            v = 2.0 * math.pi * j / sides
            row.append(((radius + tube * math.cos(v)) * math.cos(u),
                        tube * math.sin(v),
                        (radius + tube * math.cos(v)) * math.sin(u)))
        grid.append(row)
    for i in range(rings):
        for j in range(sides):
            a, b = grid[i][j], grid[i][j + 1]
            c, d = grid[i + 1][j], grid[i + 1][j + 1]
            tris.append((a, b, d))
            tris.append((a, d, c))
    return tris


def _mesh_for(obj: dict[str, Any], segments: int) -> list[tuple]:
    kind = obj["type"]
    size = obj["size"]
    if kind == "box":
        return _mesh_box(size)
    if kind == "sphere":
        return _mesh_sphere(float(size), segments)
    if kind == "plane":
        return _mesh_plane(size)
    if kind == "cylinder":
        # The motion spec sizes a cylinder [radius, height]; the
        # live three.js builder misreads it (see motion_rungs —
        # fixed alongside this rung), the rasterizer reads it right.
        return _mesh_cylinder(float(size[0]), float(size[1]), segments)
    if kind == "torus":
        return _mesh_torus(float(size[0]), float(size[1]), segments)
    if kind == "cone":
        radius, height = (size, size) if isinstance(size, (int, float)) \
            else (float(size[0]), float(size[1]))
        return _mesh_cone(radius, height, segments)
    raise Raster3DError(f"software 3D: no mesh for type {kind!r}")


# ── lights ───────────────────────────────────────────────────────────


def _light_contrib(light: dict[str, Any],
                   point: tuple[float, float, float],
                   normal: tuple[float, float, float],
                   view_dir: tuple[float, float, float],
                   base: tuple[float, float, float],
                   roughness: float,
                   metalness: float) -> tuple[float, float, float]:
    """Lambert diffuse + Blinn-Phong specular from one light.

    Returns the light's RGB contribution (0..1 per channel) for a
    surface point with the given normal, base colour, roughness
    and metalness. Directional lights shine from their position
    toward the origin; point lights fall off with distance when a
    distance is set. ``roughness`` maps to shininess 8..128.
    """
    kind = light["type"]
    color = _hex_rgb_f(light["color"])
    intensity = float(light["intensity"])
    if kind == "ambient":
        return (color[0] * intensity * base[0],
                color[1] * intensity * base[1],
                color[2] * intensity * base[2])
    if kind == "directional":
        direction = _norm(_scale(
            tuple(light["position"]), -1.0))
    elif kind == "point":
        to_light = _sub(tuple(light["position"]), point)
        distance = _length(to_light)
        if distance == 0:
            return (0.0, 0.0, 0.0)
        direction = _scale(to_light, 1.0 / distance)
        limit = float(light.get("distance") or 0)
        if limit > 0 and distance > limit:
            return (0.0, 0.0, 0.0)
        # Physical falloff, the three.js punctual shape: intensity
        # is candela, so it falls as 1/d^2 (never amplified closer
        # than 1 unit). The old 1/(1+(d/limit)^2) shape made a
        # nearby point light flood the whole scene.
        intensity *= 1.0 / max(1.0, distance * distance)
    else:  # pragma: no cover - the validator only yields these kinds
        return (0.0, 0.0, 0.0)
    diffuse = max(0.0, _dot(normal, direction))
    if diffuse <= 0.0:
        return (0.0, 0.0, 0.0)
    half = _norm(_add(direction, view_dir))
    shininess = 8.0 + (1.0 - min(1.0, max(0.0, roughness))) * 120.0
    spec = max(0.0, _dot(normal, half)) ** shininess
    # Metal darkens the diffuse lobe and strengthens the specular.
    diffuse_scale = 1.0 - 0.7 * metalness
    spec_scale = 0.08 + 0.9 * metalness
    return (color[0] * intensity * diffuse * diffuse_scale * base[0]
            + color[0] * intensity * spec * spec_scale,
            color[1] * intensity * diffuse * diffuse_scale * base[1]
            + color[1] * intensity * spec * spec_scale,
            color[2] * intensity * diffuse * diffuse_scale * base[2]
            + color[2] * intensity * spec * spec_scale)


# ── the render ───────────────────────────────────────────────────────


def default_3d_spec() -> dict[str, Any]:
    """The demo scene — the same gold box over a dark plane the
    motion rungs use, minus the particle fountain (the software
    rung skips particles and says so)."""
    from ..media.motion_rungs import default_scene_spec

    spec = default_scene_spec()
    spec["particles"] = None
    return spec


def _validate(spec: Any) -> dict[str, Any]:
    from ..media.motion_rungs import validate_scene_spec

    try:
        valid = validate_scene_spec(spec)
    except ValueError as exc:
        raise Raster3DError(f"software 3D: {exc}") from None
    if not valid.get("objects"):
        raise Raster3DError(
            "software 3D: scene spec needs a non-empty 'objects' list")
    return valid


def render_scene_image(spec: dict[str, Any],
                       size: tuple[int, int] = (1280, 720), *,
                       t: float = 0.0,
                       segments: int | None = None
                       ) -> dict[str, Any]:
    """A validated 3D scene spec → a PIL image + the facts about it.

    Returns ``{"image", "objects", "notes", "deterministic"}``.
    ``objects`` is one entry per spec object, in spec order, with
    its projected screen box in pixels and 0..1, its mean camera
    depth, and whether any pixel of it was actually drawn — the
    ground truth the understand loop reasons from, not the spec.
    ``notes`` names what the rung skipped (particles) or assumed.
    Deterministic: same spec + size + ``t`` → identical pixels.
    """
    from PIL import Image

    valid = _validate(spec)
    width, height = int(size[0]), int(size[1])
    if width <= 0 or height <= 0:
        raise Raster3DError(
            f"software 3D: size must be positive, got {size!r}")
    cap = _max_pixels()
    if cap and width * height > cap:
        raise Raster3DError(
            f"software 3D: {width}x{height} is over the "
            f"NM_VISUALS_3D_MAX_PIXELS cap ({cap}) — raise the knob "
            f"or pass a smaller size (0 = unlimited)")
    segments = max(4, segments if segments is not None else _segments())
    notes: list[str] = []
    if valid.get("particles"):
        notes.append("particles skipped: the software rung has no "
                     "particle system — the scene renders without "
                     "its fountain")

    bg = _hex_rgb(valid["background"])
    image = Image.new("RGB", (width, height), bg)
    pixels = image.load()
    depth = array("f", [float("inf")] * (width * height))

    # Camera: positioned where the spec says, looking at the origin
    # (the OrbitControls default the three.js page shares), up +Y.
    cam_pos = tuple(float(v) for v in valid["camera"]["position"])
    fov = math.radians(float(valid["camera"]["fov"]))
    focal = (height / 2.0) / math.tan(fov / 2.0)
    forward = _norm(_scale(cam_pos, -1.0))
    right = _norm(_cross(forward, (0.0, 1.0, 0.0)))
    if _length(right) == 0.0:  # camera straight overhead
        right = (1.0, 0.0, 0.0)
    up = _cross(right, forward)
    near = 0.1

    def to_camera(p: tuple[float, float, float]
                  ) -> tuple[float, float, float]:
        rel = _sub(p, cam_pos)
        return (_dot(rel, right), _dot(rel, up), _dot(rel, forward))

    lights = valid["lights"]
    objects_out: list[dict[str, Any]] = []

    for index, obj in enumerate(valid["objects"]):
        spin = obj.get("spin") or {}
        rot = tuple(float(v) for v in obj["rotation"])
        if isinstance(spin, dict):
            rot = (rot[0] + float(spin.get("x", 0)) * t,
                   rot[1] + float(spin.get("y", 0)) * t,
                   rot[2] + float(spin.get("z", 0)) * t)
        matrix = _euler_xyz(rot[0], rot[1], rot[2])
        origin = tuple(float(v) for v in obj["position"])
        base = _hex_rgb_f(obj["color"])
        roughness = float(obj.get("roughness", 0.6))
        metalness = float(obj.get("metalness", 0.1))
        mesh = _mesh_for(obj, segments)
        box = [width, height, -1, -1]  # minx, miny, maxx, maxy (px)
        drawn = 0
        depth_sum = 0.0
        for tri in mesh:
            world = [_add(_mat_vec(matrix, v), origin) for v in tri]
            # Face normal in world space (flat shading).
            edge1 = _sub(world[1], world[0])
            edge2 = _sub(world[2], world[0])
            normal = _norm(_cross(edge1, edge2))
            if _length(normal) == 0.0:
                continue
            # Back-face cull against the camera: a face whose normal
            # points away from the camera cannot be seen.
            cam_to_face = _sub(world[0], cam_pos)
            if _dot(normal, cam_to_face) >= 0:
                continue
            # Clip against the near plane in camera space.
            cam = [to_camera(p) for p in world]
            clipped = _clip_near(cam, near)
            if not clipped:
                continue
            # Shade once per face: the light at the face centroid.
            centroid = tuple(sum(p[i] for p in world) / 3.0
                             for i in range(3))
            view_dir = _norm(_sub(cam_pos, centroid))
            shade = (0.0, 0.0, 0.0)
            for light in lights:
                contrib = _light_contrib(
                    light, centroid, normal, view_dir, base,
                    roughness, metalness)
                shade = (shade[0] + contrib[0], shade[1] + contrib[1],
                         shade[2] + contrib[2])
            # Exposure tonemap (1 - exp(-c)): the motion-rungs
            # default lights sum past 1.0 on a lit face, and a
            # hard clamp turns a gold box white. The tonemap keeps
            # the hue and stays deterministic.
            colour = tuple(
                max(0, min(255, int(round(
                    (1.0 - math.exp(-c)) * 255))))
                for c in shade)
            for a, b, c in _fan(clipped):
                d, ds = _raster_triangle(
                    image, pixels, depth, width, height, focal,
                    (a, b, c), colour, box)
                drawn += d
                depth_sum += ds
        mean_depth = (depth_sum / drawn) if drawn else 0.0
        objects_out.append({
            "index": index,
            "type": obj["type"],
            "color": obj["color"],
            "position": list(obj["position"]),
            "size": obj["size"],
            "visible": drawn > 0,
            "pixels": drawn,
            "mean_depth": round(mean_depth, 3),
            "box_px": ([int(box[0]), int(box[1]),
                        int(box[2]), int(box[3])]
                       if drawn else None),
            "box": ([round(box[0] / width, 3), round(box[1] / height, 3),
                     round(box[2] / width, 3),
                     round(box[3] / height, 3)]
                    if drawn else None),
        })
    return {"image": image, "objects": objects_out, "notes": notes,
            "deterministic": True}


def _clip_near(poly: list[tuple[float, float, float]],
               near: float) -> list[tuple[float, float, float]]:
    """Sutherland–Hodgman clip of one polygon against z >= near."""
    if not poly:
        return []
    out: list[tuple[float, float, float]] = []
    count = len(poly)
    for i in range(count):
        cur = poly[i]
        prev = poly[i - 1]
        cur_in = cur[2] >= near
        prev_in = prev[2] >= near
        if cur_in != prev_in:
            t = (near - prev[2]) / (cur[2] - prev[2])
            out.append(tuple(prev[k] + t * (cur[k] - prev[k])
                             for k in range(3)))
        if cur_in:
            out.append(cur)
    return out


def _fan(poly: list[tuple[float, float, float]]
         ) -> list[tuple[tuple[float, float, float], ...]]:
    """A clipped polygon → triangles fanning from vertex 0."""
    return [(poly[0], poly[i], poly[i + 1])
            for i in range(1, len(poly) - 1)]


def _raster_triangle(image: Any, pixels: Any, depth: Any,
                     width: int, height: int, focal: float,
                     tri: tuple[tuple[float, float, float], ...],
                     colour: tuple[int, int, int],
                     box: list[float]) -> tuple[int, float]:
    """Draw one camera-space triangle; return (pixels, depth-sum).

    Barycentric edge functions with perspective-correct depth
    (1/z interpolated, depth compared in camera z). ``box``
    accumulates the object's drawn screen box.
    """
    projected: list[tuple[float, float, float]] = []
    for x, y, z in tri:
        projected.append((width / 2.0 + focal * x / z,
                          height / 2.0 - focal * y / z, z))
    (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = projected
    area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
    if area == 0:
        return 0, 0.0
    min_x = max(0, int(math.floor(min(x0, x1, x2))))
    max_x = min(width - 1, int(math.ceil(max(x0, x1, x2))))
    min_y = max(0, int(math.floor(min(y0, y1, y2))))
    max_y = min(height - 1, int(math.ceil(max(y0, y1, y2))))
    if min_x > max_x or min_y > max_y:
        return 0, 0.0
    inv_z0, inv_z1, inv_z2 = 1.0 / z0, 1.0 / z1, 1.0 / z2
    drawn = 0
    depth_sum = 0.0
    for py in range(min_y, max_y + 1):
        for px in range(min_x, max_x + 1):
            # Barycentric weights at the pixel centre.
            cx, cy = px + 0.5, py + 0.5
            w0 = ((x1 - cx) * (y2 - cy) - (y1 - cy) * (x2 - cx)) / area
            w1 = ((x2 - cx) * (y0 - cy) - (y2 - cy) * (x0 - cx)) / area
            w2 = 1.0 - w0 - w1
            if w0 < 0 or w1 < 0 or w2 < 0:
                continue
            inv_z = w0 * inv_z0 + w1 * inv_z1 + w2 * inv_z2
            z = 1.0 / inv_z
            idx = py * width + px
            if z >= depth[idx]:
                continue
            depth[idx] = z
            pixels[px, py] = colour
            drawn += 1
            if px < box[0]:
                box[0] = px
            if py < box[1]:
                box[1] = py
            if px > box[2]:
                box[2] = px
            if py > box[3]:
                box[3] = py
            depth_sum += z
    return drawn, depth_sum


def render_scene_png(spec: dict[str, Any], path: str,
                     size: tuple[int, int] = (1280, 720), *,
                     t: float = 0.0,
                     segments: int | None = None) -> dict[str, Any]:
    """A 3D scene spec → a PNG file at ``path``; return the record.

    The record carries the path, the size, the per-object projected
    boxes (what the render actually shows), the rung's notes, and
    ``deterministic: True`` — re-rendering the same spec gives the
    same bytes.
    """
    from pathlib import Path

    result = render_scene_image(spec, size, t=t, segments=segments)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    result["image"].save(target, format="PNG")
    return {
        "engine": "software",
        "path": str(target),
        "size": [int(size[0]), int(size[1])],
        "objects": result["objects"],
        "notes": result["notes"],
        "deterministic": True,
    }
