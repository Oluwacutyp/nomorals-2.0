"""World-rendering kernel: Devon's deterministic scene/physics/render organ.

PR #42's ``living_world`` is a persistent society simulation (climate,
resources, morale, journal). This kernel is the missing layer under
every world Devon renders: an entity/component scene contract, a
fixed-timestep physics integrator, material/light/camera contracts,
and three render backends (JSON frame, ASCII raster, SVG) that all
read the same simulated state. Stateless and deterministic: the same
scene + seed + steps replay to the identical frame hash, so a render
is a receipt, not a screenshot claim.

Contracts
---------
Scene      {name, seed, bounds{width,height}, gravity[x,y], drag,
            time{dt}, entities[], lights[], camera{},
            orbit_well{x,y,mu}?, pendulum_anchor{x,y}?}
            Force laws are first-class validated contract fields:
            they are range-checked, unknown keys refuse named, and
            they are inside scene_hash, so the receipt commits to
            everything that determined the frame. orbit_well pulls
            kind=planet entities; pendulum_anchor rods kind=bob.
Entity     {id, kind, transform{x,y,z,rotation,scale},
            velocity[vx,vy], body{shape:circle|box|none, radius,
            width, height, mass, restitution, friction, static},
            material{color, opacity, emissive, glyph}}
Light      {id, kind:ambient|directional|point, color, intensity,
            direction[x,y] | position[x,y], radius}
Camera     {x, y, zoom, rotation, width, height, background}

Physics is semi-implicit Euler at the scene's fixed dt with
impulse collision response (circle-circle, circle-box, box-box),
positional depenetration, restitution, tangential friction, drag,
bounds bounce and a sleep threshold. Rendering shades each entity
by ambient + directional + point diffuse terms over its material
color, depth-sorts by z, and projects through the camera.

Actions: describe | validate | simulate | render | replay | ask.
Plain words build procedural scenes from a seed: "render a bouncing
ball scene", "make a solar system seed 7", "render a city skyline
at night", "simulate rain over a skyline for 120 steps as ascii".
Caps refuse named, never clamp: entities/lights/steps, serialized
scene size, unknown or mistyped fields at every object level, and a
work budget (dynamic collision pair-steps) so no in-cap scene can
turn one synchronous call into an unbounded loop. Collision
candidates come from a spatial-hash broadphase, sorted before
resolution so the trajectory stays deterministic. Proof level is
named on every
receipt: local-deterministic-simulation, never observation.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from typing import Any

__all__ = ["world_render", "register", "ACTIONS", "ENGINE_VERSION",
           "build_preset", "simulate_scene", "render_frame"]

ENGINE_VERSION = "world-kernel/1"
ACTIONS = ("describe", "validate", "simulate", "render", "replay", "ask")
MAX_ENTITIES = 256
MAX_LIGHTS = 32
MAX_STEPS = 1000
MAX_SCENE_CHARS = 200_000
MAX_WORK_PAIRS = 8_000_000
MAX_ASK_CHARS = 2_000
SHAPES = ("circle", "box", "none")
LIGHT_KINDS = ("ambient", "directional", "point")
FORMATS = ("json", "ascii", "svg")
PRESETS = ("bouncing", "orbit", "skyline", "rain", "pendulum", "garden")
_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _unknown(label: str, raw: dict, allowed: set) -> dict | None:
    extra = sorted((k for k in raw if k not in allowed), key=repr)
    if extra:
        return _bad(f"{label} has unknown field(s): "
                    f"{', '.join(repr(k) for k in extra)}")
    return None


def _part(label: str, raw: dict, key: str) -> dict:
    """A nested contract object: absent means defaults, present
    must be an object — never coerced from [], "" or null."""
    if key not in raw:
        return {}
    part = raw[key]
    if not isinstance(part, dict):
        return _bad(f"{label} must be an object")
    return part


def _num(name: str, value: Any, lo: float, hi: float,
         default: float | None = None) -> float | dict:
    if value is None:
        if default is None:
            return _bad(f"{name} is required")
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _bad(f"{name} must be a number, got {value!r}")
    out = float(value)
    if not math.isfinite(out) or not lo <= out <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return out


def _vec(name: str, value: Any, default: tuple[float, float],
         lo: float = -1e5, hi: float = 1e5) -> list[float] | dict:
    if value is None:
        return [default[0], default[1]]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return _bad(f"{name} must be [x, y]")
    x = _num(f"{name}[0]", value[0], lo, hi)
    if isinstance(x, dict):
        return x
    y = _num(f"{name}[1]", value[1], lo, hi)
    if isinstance(y, dict):
        return y
    return [x, y]


def _color(name: str, value: Any, default: str) -> str | dict:
    if value is None:
        return default
    if not isinstance(value, str) or not _COLOR_RE.match(value):
        return _bad(f"{name} must be a #rrggbb color, got {value!r}")
    return value.lower()


def _entity(raw: Any, idx: int) -> dict[str, Any] | dict:
    if not isinstance(raw, dict):
        return _bad(f"entities[{idx}] must be an object")
    bad = _unknown(f"entities[{idx}]", raw,
                   {"id", "kind", "transform", "velocity", "body",
                    "material"})
    if bad:
        return bad
    eid = raw["id"] if "id" in raw else f"e{idx}"
    if not isinstance(eid, str) or not _ID_RE.match(eid):
        return _bad(f"entities[{idx}].id is not a plain id")
    kind = raw["kind"] if "kind" in raw else "body"
    if not isinstance(kind, str) or not _ID_RE.match(kind):
        return _bad(f"entities[{idx}].kind is not a plain name")
    parts = {}
    for label, allowed in (
            ("transform", {"x", "y", "z", "rotation", "scale"}),
            ("body", {"shape", "radius", "width", "height", "mass",
                      "restitution", "friction", "static"}),
            ("material", {"color", "opacity", "emissive", "glyph"})):
        part = _part(f"entities[{idx}].{label}", raw, label)
        if part.get("ok") is False:
            return part
        bad = _unknown(f"entities[{idx}].{label}", part, allowed)
        if bad:
            return bad
        parts[label] = part
    tr, body, mat = parts["transform"], parts["body"], parts["material"]
    shape = body["shape"] if "shape" in body else "circle"
    if shape not in SHAPES:
        return _bad(f"entities[{idx}].body.shape must be one of {SHAPES}")
    fields: dict[str, Any] = {"id": eid, "kind": kind}
    specs = [
        ("x", tr.get("x"), -1e5, 1e5, 0.0), ("y", tr.get("y"), -1e5, 1e5, 0.0),
        ("z", tr.get("z"), -1000.0, 1000.0, 0.0),
        ("rotation", tr.get("rotation"), -3600.0, 3600.0, 0.0),
        ("scale", tr.get("scale"), 0.01, 100.0, 1.0),
        ("radius", body.get("radius"), 0.1, 5000.0, 10.0),
        ("width", body.get("width"), 0.1, 10000.0, 20.0),
        ("height", body.get("height"), 0.1, 10000.0, 20.0),
        ("mass", body.get("mass"), 0.001, 1e6, 1.0),
        ("restitution", body.get("restitution"), 0.0, 1.0, 0.6),
        ("friction", body.get("friction"), 0.0, 1.0, 0.1),
        ("opacity", mat.get("opacity"), 0.0, 1.0, 1.0),
        ("emissive", mat.get("emissive"), 0.0, 1.0, 0.0),
    ]
    for name, value, lo, hi, default in specs:
        got = _num(f"entities[{idx}].{name}", value, lo, hi, default)
        if isinstance(got, dict):
            return got
        fields[name] = got
    vel = _vec(f"entities[{idx}].velocity", raw.get("velocity"),
               (0.0, 0.0), -1e4, 1e4)
    if isinstance(vel, dict):
        return vel
    color = _color(f"entities[{idx}].material.color",
                   mat.get("color"), "#7fd4ff")
    if isinstance(color, dict):
        return color
    glyph = mat["glyph"] if "glyph" in mat else \
        ("o" if shape == "circle" else "#")
    if not isinstance(glyph, str) or len(glyph) != 1 or glyph.isspace():
        return _bad(f"entities[{idx}].material.glyph must be one character")
    static = body.get("static", False)
    if not isinstance(static, bool):
        return _bad(f"entities[{idx}].body.static must be a boolean")
    fields.update({"vx": vel[0], "vy": vel[1], "shape": shape,
                   "static": static, "color": color, "glyph": glyph})
    return fields


def _light(raw: Any, idx: int) -> dict[str, Any] | dict:
    if not isinstance(raw, dict):
        return _bad(f"lights[{idx}] must be an object")
    bad = _unknown(f"lights[{idx}]", raw,
                   {"id", "kind", "intensity", "color", "direction",
                    "position", "radius"})
    if bad:
        return bad
    kind = raw["kind"] if "kind" in raw else "ambient"
    if kind not in LIGHT_KINDS:
        return _bad(f"lights[{idx}].kind must be one of {LIGHT_KINDS}")
    intensity = _num(f"lights[{idx}].intensity", raw.get("intensity"),
                     0.0, 4.0, 0.5)
    if isinstance(intensity, dict):
        return intensity
    color = _color(f"lights[{idx}].color", raw.get("color"), "#ffffff")
    if isinstance(color, dict):
        return color
    direction = _vec(f"lights[{idx}].direction", raw.get("direction"),
                     (0.0, -1.0), -100.0, 100.0)
    if isinstance(direction, dict):
        return direction
    position = _vec(f"lights[{idx}].position", raw.get("position"),
                    (0.0, 0.0))
    if isinstance(position, dict):
        return position
    radius = _num(f"lights[{idx}].radius", raw.get("radius"),
                  1.0, 1e5, 400.0)
    if isinstance(radius, dict):
        return radius
    lid = raw["id"] if "id" in raw else f"light{idx}"
    if not isinstance(lid, str) or not _ID_RE.match(lid):
        return _bad(f"lights[{idx}].id is not a plain id")
    return {"id": lid, "kind": kind, "intensity": intensity,
            "color": color, "direction": direction,
            "position": position, "radius": radius}


def validate_scene(raw: Any) -> dict[str, Any]:
    """Normalize a scene spec or refuse named. Never clamps."""
    if isinstance(raw, str):
        if len(raw) > MAX_SCENE_CHARS:
            return _bad(f"scene JSON exceeds {MAX_SCENE_CHARS} chars")
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            return _bad(f"scene is not valid JSON: {exc}")
    if not isinstance(raw, dict):
        return _bad("scene must be a JSON object")
    try:
        serialized = json.dumps(raw)
    except (TypeError, ValueError, RecursionError):
        return _bad("scene must be JSON-serializable")
    if len(serialized) > MAX_SCENE_CHARS:
        return _bad(f"scene JSON exceeds {MAX_SCENE_CHARS} chars")
    bad = _unknown("scene", raw,
                   {"name", "seed", "bounds", "gravity", "drag",
                    "time", "entities", "lights", "camera",
                    "orbit_well", "pendulum_anchor"})
    if bad:
        return bad
    name = raw["name"] if "name" in raw else "scene"
    if not isinstance(name, str) or not _ID_RE.match(name):
        return _bad("scene.name is not a plain id")
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int) \
            or not -2**31 <= seed < 2**31:
        return _bad("scene.seed must be a 32-bit integer")
    parts = {}
    for label, allowed in (
            ("bounds", {"width", "height"}), ("time", {"dt"}),
            ("camera", {"x", "y", "zoom", "rotation", "width",
                        "height", "background"})):
        part = _part(f"scene.{label}", raw, label)
        if part.get("ok") is False:
            return part
        bad = _unknown(f"scene.{label}", part, allowed)
        if bad:
            return bad
        parts[label] = part
    bounds, camera, time_cfg = (parts["bounds"], parts["camera"],
                                parts["time"])
    width = _num("bounds.width", bounds.get("width"), 10.0, 100000.0, 800.0)
    height = _num("bounds.height", bounds.get("height"),
                  10.0, 100000.0, 600.0)
    gravity = _vec("gravity", raw.get("gravity"), (0.0, 900.0),
                   -1e4, 1e4)
    drag = _num("drag", raw.get("drag"), 0.0, 10.0, 0.0)
    dt = _num("time.dt", time_cfg.get("dt"), 1 / 480, 0.25, 1 / 60)
    for got in (width, height, gravity, drag, dt):
        if isinstance(got, dict):
            return got
    cam: dict[str, Any] = {}
    for field, lo, hi, default in (
            ("x", -1e5, 1e5, width / 2), ("y", -1e5, 1e5, height / 2),
            ("zoom", 0.01, 100.0, 1.0),
            ("rotation", -360.0, 360.0, 0.0),
            ("width", 16.0, 4096.0, width),
            ("height", 16.0, 4096.0, height)):
        got = _num(f"camera.{field}", camera.get(field), lo, hi, default)
        if isinstance(got, dict):
            return got
        cam[field] = got
    bg = _color("camera.background", camera.get("background"), "#0b1020")
    if isinstance(bg, dict):
        return bg
    cam["background"] = bg
    raw_entities = raw["entities"] if "entities" in raw else []
    raw_lights = raw["lights"] if "lights" in raw else None
    if not isinstance(raw_entities, list):
        return _bad("scene.entities must be a list")
    if len(raw_entities) > MAX_ENTITIES:
        return _bad(f"scene.entities accepts at most {MAX_ENTITIES}")
    if raw_lights is None:
        raw_lights = [{"kind": "ambient", "intensity": 0.45},
                      {"kind": "directional", "intensity": 0.8,
                       "direction": [0.4, -1.0]}]
    if not isinstance(raw_lights, list):
        return _bad("scene.lights must be a list")
    if len(raw_lights) > MAX_LIGHTS:
        return _bad(f"scene.lights accepts at most {MAX_LIGHTS}")
    entities, seen = [], set()
    for idx, item in enumerate(raw_entities):
        ent = _entity(item, idx)
        if isinstance(ent, dict) and ent.get("ok") is False:
            return ent
        if ent["id"] in seen:
            return _bad(f"duplicate entity id {ent['id']!r}")
        seen.add(ent["id"])
        entities.append(ent)
    lights, seen_lights = [], set()
    for idx, item in enumerate(raw_lights):
        light = _light(item, idx)
        if isinstance(light, dict) and light.get("ok") is False:
            return light
        if light["id"] in seen_lights:
            return _bad(f"duplicate light id {light['id']!r}")
        seen_lights.add(light["id"])
        lights.append(light)
    laws: dict[str, Any] = {}
    for key, fields in (("orbit_well", (("x", -1e5, 1e5),
                                         ("y", -1e5, 1e5),
                                         ("mu", 0.0, 1e10))),
                        ("pendulum_anchor", (("x", -1e5, 1e5),
                                              ("y", -1e5, 1e5)))):
        if key not in raw:
            continue
        law = _part(f"scene.{key}", raw, key)
        if law.get("ok") is False:
            return law
        bad = _unknown(f"scene.{key}", law,
                       {field for field, _lo, _hi in fields})
        if bad:
            return bad
        checked_law: dict[str, Any] = {}
        for field, lo, hi in fields:
            got = _num(f"{key}.{field}", law.get(field), lo, hi)
            if isinstance(got, dict):
                return got
            checked_law[field] = got
        laws[key] = checked_law
    scene = {"name": name, "seed": seed,
             "bounds": {"width": width, "height": height},
             "gravity": gravity, "drag": drag, "time": {"dt": dt},
             "camera": cam, "entities": entities, "lights": lights,
             **laws}
    scene["scene_hash"] = _hash({k: v for k, v in scene.items()})
    return {"ok": True, "scene": scene}


def _hash(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True,
                      separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def _half(ent: dict[str, Any]) -> tuple[float, float]:
    if ent["shape"] == "circle":
        r = ent["radius"] * ent["scale"]
        return r, r
    return (ent["width"] * ent["scale"] / 2,
            ent["height"] * ent["scale"] / 2)


def _collide(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Impulse response for one pair; True when contact happened."""
    if a["shape"] == "none" or b["shape"] == "none":
        return False
    if a["static"] and b["static"]:
        return False
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    if a["shape"] == "circle" and b["shape"] == "circle":
        ra, rb = _half(a)[0], _half(b)[0]
        dist = math.hypot(dx, dy)
        if dist >= ra + rb:
            return False
        nx, ny = (dx / dist, dy / dist) if dist > 1e-9 else (1.0, 0.0)
        depth = ra + rb - dist
    elif a["shape"] == "box" and b["shape"] == "box":
        hax, hay = _half(a)
        hbx, hby = _half(b)
        ox, oy = hax + hbx - abs(dx), hay + hby - abs(dy)
        if ox <= 0 or oy <= 0:
            return False
        if ox < oy:
            nx, ny, depth = (1.0 if dx >= 0 else -1.0), 0.0, ox
        else:
            nx, ny, depth = 0.0, (1.0 if dy >= 0 else -1.0), oy
    else:
        circle, box = (a, b) if a["shape"] == "circle" else (b, a)
        sign = 1.0 if circle is b else -1.0
        hbx, hby = _half(box)
        cx = max(box["x"] - hbx, min(circle["x"], box["x"] + hbx))
        cy = max(box["y"] - hby, min(circle["y"], box["y"] + hby))
        ddx, ddy = circle["x"] - cx, circle["y"] - cy
        dist = math.hypot(ddx, ddy)
        radius = _half(circle)[0]
        if dist >= radius:
            return False
        if dist > 1e-9:
            nx, ny = sign * ddx / dist, sign * ddy / dist
            depth = radius - dist
        else:  # center inside the box: push out the shallow axis
            ox = hbx - abs(circle["x"] - box["x"])
            oy = hby - abs(circle["y"] - box["y"])
            if ox < oy:
                nx = sign * (1.0 if circle["x"] >= box["x"] else -1.0)
                ny, depth = 0.0, ox + radius
            else:
                nx = 0.0
                ny = sign * (1.0 if circle["y"] >= box["y"] else -1.0)
                depth = oy + radius
    ima = 0.0 if a["static"] else 1.0 / a["mass"]
    imb = 0.0 if b["static"] else 1.0 / b["mass"]
    total = ima + imb
    if total <= 0:
        return False
    a["x"] -= nx * depth * ima / total
    a["y"] -= ny * depth * ima / total
    b["x"] += nx * depth * imb / total
    b["y"] += ny * depth * imb / total
    rvx, rvy = b["vx"] - a["vx"], b["vy"] - a["vy"]
    vn = rvx * nx + rvy * ny
    if vn < 0:
        rest = min(a["restitution"], b["restitution"])
        jimp = -(1.0 + rest) * vn / total
        a["vx"] -= jimp * ima * nx
        a["vy"] -= jimp * ima * ny
        b["vx"] += jimp * imb * nx
        b["vy"] += jimp * imb * ny
        tx, ty = -ny, nx
        vt = rvx * tx + rvy * ty
        mu = math.sqrt(a["friction"] * b["friction"])
        jt = max(-mu * jimp, min(mu * jimp, -vt / total))
        a["vx"] -= jt * ima * tx
        a["vy"] -= jt * ima * ty
        b["vx"] += jt * imb * tx
        b["vy"] += jt * imb * ty
    return True


def _candidate_pairs(ents: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Spatial-hash broadphase: only AABB-overlapping solid pairs
    reach the impulse solver. Oversized entities ride a big list
    checked against every solid. Pairs are sorted, so resolution
    order — and therefore the trajectory — is deterministic and
    matches the old all-pairs i<j order for candidate pairs."""
    solid = [i for i, e in enumerate(ents) if e["shape"] != "none"]
    cell = 64.0
    grid: dict[tuple[int, int], list[int]] = {}
    big: list[int] = []
    for i in solid:
        ent = ents[i]
        hx, hy = _half(ent)
        x0 = int((ent["x"] - hx) // cell)
        x1 = int((ent["x"] + hx) // cell)
        y0 = int((ent["y"] - hy) // cell)
        y1 = int((ent["y"] + hy) // cell)
        if x1 - x0 > 8 or y1 - y0 > 8:
            big.append(i)
            continue
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                grid.setdefault((cx, cy), []).append(i)
    pairs: set[tuple[int, int]] = set()
    for members in grid.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                pairs.add((i, j) if i < j else (j, i))
    for i in big:
        for j in solid:
            if i != j:
                pairs.add((i, j) if i < j else (j, i))
    return sorted(pair for pair in pairs
                  if not (ents[pair[0]]["static"]
                          and ents[pair[1]]["static"]))


def _work_pairs(scene: dict[str, Any], steps: int) -> int:
    """Worst-case dynamic collision pair-steps for the budget cap:
    every solid pair with at least one dynamic body, per step.
    The broadphase usually checks far fewer; the budget bounds
    the stacked worst case the broadphase cannot shrink."""
    solid = [e for e in scene["entities"] if e["shape"] != "none"]
    dynamic = sum(1 for e in solid if not e["static"])
    static = len(solid) - dynamic
    pairs = dynamic * (dynamic - 1) // 2 + dynamic * static
    return pairs * steps


def simulate_scene(scene: dict[str, Any], steps: int) -> dict[str, Any]:
    """Fixed-timestep deterministic simulation; returns final state."""
    dt = scene["time"]["dt"]
    gx, gy = scene["gravity"]
    drag = scene["drag"]
    width, height = scene["bounds"]["width"], scene["bounds"]["height"]
    ents = [dict(e) for e in scene["entities"]]
    contacts = 0
    for _ in range(steps):
        damp = max(0.0, 1.0 - drag * dt)
        for ent in ents:
            if ent["static"]:
                continue
            ent["vx"] = (ent["vx"] + gx * dt) * damp
            ent["vy"] = (ent["vy"] + gy * dt) * damp
            ent["x"] += ent["vx"] * dt
            ent["y"] += ent["vy"] * dt
            ent["rotation"] = (ent["rotation"]
                               + ent["vx"] * dt * 0.5) % 360.0
            if ent["shape"] == "none":
                # Field entities (rain, sparks) wrap, never bounce.
                ent["x"] %= width
                ent["y"] %= height
                continue
            hx, hy = _half(ent)
            if ent["x"] < hx:
                ent["x"] = hx
                ent["vx"] = abs(ent["vx"]) * ent["restitution"]
            elif ent["x"] > width - hx:
                ent["x"] = width - hx
                ent["vx"] = -abs(ent["vx"]) * ent["restitution"]
            if ent["y"] < hy:
                ent["y"] = hy
                ent["vy"] = abs(ent["vy"]) * ent["restitution"]
            elif ent["y"] > height - hy:
                ent["y"] = height - hy
                ent["vy"] = -abs(ent["vy"]) * ent["restitution"]
                ent["vx"] *= (1.0 - ent["friction"])
            if abs(ent["vx"]) < 0.5 and abs(ent["vy"]) < 0.5 \
                    and ent["y"] >= height - hy - 0.5:
                ent["vx"] = ent["vy"] = 0.0
        for i, j in _candidate_pairs(ents):
            if _collide(ents[i], ents[j]):
                contacts += 1
    frame = []
    for ent in ents:
        frame.append({
            "id": ent["id"], "kind": ent["kind"],
            "x": round(ent["x"], 4), "y": round(ent["y"], 4),
            "z": ent["z"], "rotation": round(ent["rotation"], 4),
            "vx": round(ent["vx"], 4), "vy": round(ent["vy"], 4),
            "shape": ent["shape"], "radius": ent["radius"],
            "width": ent["width"], "height": ent["height"],
            "scale": ent["scale"], "static": ent["static"],
            "color": ent["color"], "opacity": ent["opacity"],
            "emissive": ent["emissive"], "glyph": ent["glyph"],
        })
    return {"entities": frame, "steps": steps, "dt": dt,
            "sim_time": round(steps * dt, 6), "contacts": contacts}


def _shade(color: str, factors: tuple[float, float, float]) -> str:
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    out = [max(0, min(255, round(c * f))) for c, f in zip(rgb, factors)]
    return "#" + "".join(f"{c:02x}" for c in out)


def _light_rgb(ent: dict[str, Any],
               lights: list[dict[str, Any]]) -> tuple[float, float, float]:
    """Per-channel diffuse: light color tints, emissive is white.
    Directional weight is the dot of the entity's surface normal
    (rotation - 90 degrees; up at rest) with the direction toward
    the light, so both direction components matter once rotated."""
    channels = [ent["emissive"]] * 3
    theta = math.radians(ent["rotation"] - 90.0)
    nx, ny = math.cos(theta), math.sin(theta)
    for light in lights:
        if light["kind"] == "ambient":
            weight = 1.0
        elif light["kind"] == "directional":
            dx, dy = light["direction"]
            norm = math.hypot(dx, dy)
            weight = max(0.0, (nx * dx + ny * dy) / norm) if norm else 0.0
        else:
            px, py = light["position"]
            dist = math.hypot(ent["x"] - px, ent["y"] - py)
            weight = max(0.0, 1.0 - dist / light["radius"])
        gain = light["intensity"] * weight
        for idx in range(3):
            channels[idx] += gain * int(
                light["color"][1 + idx * 2:3 + idx * 2], 16) / 255.0
    clamped = [max(0.05, min(1.6, c)) for c in channels]
    return clamped[0], clamped[1], clamped[2]


def _project(ent: dict[str, Any],
             cam: dict[str, Any]) -> tuple[float, float]:
    dx, dy = ent["x"] - cam["x"], ent["y"] - cam["y"]
    theta = math.radians(cam["rotation"])
    rx = dx * math.cos(theta) - dy * math.sin(theta)
    ry = dx * math.sin(theta) + dy * math.cos(theta)
    return (cam["width"] / 2 + rx * cam["zoom"],
            cam["height"] / 2 + ry * cam["zoom"])


def render_frame(scene: dict[str, Any], state: dict[str, Any],
                 fmt: str, cols: int = 72, rows: int = 24) -> Any:
    cam = scene["camera"]
    ordered = sorted(state["entities"], key=lambda e: e["z"])
    if fmt == "json":
        return {"camera": cam, "entities": [
            {**e, "screen": [round(v, 3) for v in _project(e, cam)],
             "shaded": _shade(e["color"],
                              _light_rgb(e, scene["lights"]))}
            for e in ordered]}
    if fmt == "ascii":
        grid = [[" "] * cols for _ in range(rows)]
        for ent in ordered:
            sx, sy = _project(ent, cam)
            cx = int(sx / cam["width"] * cols)
            cy = int(sy / cam["height"] * rows)
            if ent["shape"] == "none":
                span_x = span_y = 1
            else:
                hx, hy = _half(ent)
                span_x = max(1, round(hx * 2 * cam["zoom"]
                                      / cam["width"] * cols))
                span_y = max(1, round(hy * 2 * cam["zoom"]
                                      / cam["height"] * rows))
            # Clip to the grid before looping: span is contract-
            # legal at astronomical sizes, the grid is not.
            x_lo = max(0, cx - span_x // 2)
            x_hi = min(cols, cx + span_x // 2 + 1)
            y_lo = max(0, cy - span_y // 2)
            y_hi = min(rows, cy + span_y // 2 + 1)
            for yy in range(y_lo, y_hi):
                for xx in range(x_lo, x_hi):
                    grid[yy][xx] = ent["glyph"]
        return "\n".join("".join(row).rstrip() for row in grid)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{cam["width"]:.0f}" height="{cam["height"]:.0f}" '
        f'viewBox="0 0 {cam["width"]:.0f} {cam["height"]:.0f}">',
        f'<rect width="100%" height="100%" fill="{cam["background"]}"/>',
    ]
    for ent in ordered:
        sx, sy = _project(ent, cam)
        fill = _shade(ent["color"], _light_rgb(ent, scene["lights"]))
        hx, hy = _half(ent)
        hx, hy = hx * cam["zoom"], hy * cam["zoom"]
        common = (f'fill="{fill}" fill-opacity="{ent["opacity"]}" '
                  f'data-id="{ent["id"]}" data-kind="{ent["kind"]}"')
        if ent["shape"] == "none":
            # Field entity (rain, sparks): a velocity streak point,
            # never a filled body with a drop shadow.
            tx = sx - ent["vx"] * cam["zoom"] * 0.02
            ty = sy - ent["vy"] * cam["zoom"] * 0.02
            parts.append(
                f'<line x1="{tx:.2f}" y1="{ty:.2f}" x2="{sx:.2f}" '
                f'y2="{sy:.2f}" stroke="{fill}" '
                f'stroke-opacity="{ent["opacity"]}" stroke-width="2" '
                f'data-id="{ent["id"]}" data-kind="{ent["kind"]}"/>')
        elif ent["shape"] == "box":
            parts.append(
                f'<rect x="{sx - hx:.2f}" y="{sy - hy:.2f}" '
                f'width="{hx * 2:.2f}" height="{hy * 2:.2f}" {common} '
                f'transform="rotate({ent["rotation"]:.2f} '
                f'{sx:.2f} {sy:.2f})"/>')
        else:
            parts.append(
                f'<ellipse cx="{sx:.2f}" cy="{sy + hy:.2f}" '
                f'rx="{hx:.2f}" ry="{max(1.0, hy * 0.25):.2f}" '
                f'fill="#000000" fill-opacity="0.25"/>')
            parts.append(
                f'<circle cx="{sx:.2f}" cy="{sy:.2f}" r="{hx:.2f}" '
                f'{common}/>')
    parts.append("</svg>")
    return "\n".join(parts)


def build_preset(preset: str, seed: int) -> dict[str, Any]:
    """Procedural scenes: same preset + seed, same world, every time."""
    rng = random.Random(f"{preset}:{seed}")
    palette = ["#7fd4ff", "#ffd47f", "#ff8fb2", "#9dff8f", "#c49dff",
               "#ffb27f", "#8fffe3"]
    base: dict[str, Any] = {
        "name": f"{preset}-{seed}", "seed": seed,
        "bounds": {"width": 800, "height": 600},
        "gravity": [0, 900], "drag": 0.02, "time": {"dt": 1 / 60},
        "camera": {"background": "#0b1020"},
        "entities": [], "lights": [
            {"kind": "ambient", "intensity": 0.4},
            {"kind": "directional", "intensity": 0.8,
             "direction": [0.4, -1]}],
    }
    ents = base["entities"]
    if preset == "bouncing":
        ents.append({"id": "floor", "kind": "ground",
                     "transform": {"x": 400, "y": 580},
                     "body": {"shape": "box", "width": 800, "height": 40,
                              "static": True, "restitution": 0.8},
                     "material": {"color": "#33415e", "glyph": "="}})
        for i in range(14):
            ents.append({
                "id": f"ball{i}", "kind": "ball",
                "transform": {"x": rng.uniform(60, 740),
                              "y": rng.uniform(40, 320), "z": i},
                "velocity": [rng.uniform(-220, 220),
                             rng.uniform(-60, 60)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(10, 30),
                         "mass": rng.uniform(0.5, 3),
                         "restitution": rng.uniform(0.55, 0.92),
                         "friction": 0.08},
                "material": {"color": rng.choice(palette),
                             "glyph": "o"}})
    elif preset == "orbit":
        base["gravity"] = [0, 0]
        base["drag"] = 0
        base["camera"]["background"] = "#05070f"
        ents.append({"id": "star", "kind": "star",
                     "transform": {"x": 400, "y": 300},
                     "body": {"shape": "circle", "radius": 34,
                              "static": True},
                     "material": {"color": "#ffd47f", "emissive": 1,
                                  "glyph": "*"}})
        base["lights"] = [{"kind": "ambient", "intensity": 0.25},
                          {"kind": "point", "intensity": 1.1,
                           "position": [400, 300], "radius": 700}]
        for i in range(6):
            dist = 80 + i * 34
            angle = rng.uniform(0, math.tau)
            speed = 2600 / math.sqrt(dist)
            ents.append({
                "id": f"planet{i}", "kind": "planet",
                "transform": {"x": 400 + dist * math.cos(angle),
                              "y": 300 + dist * math.sin(angle)},
                "velocity": [-speed * math.sin(angle),
                             speed * math.cos(angle)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(6, 15),
                         "restitution": 0.4},
                "material": {"color": rng.choice(palette),
                             "glyph": "o"}})
        # Central gravity is applied by the orbit preset's own law:
        # encoded as negative drag-free drift is wrong, so planets
        # carry a gravity well via scene gravity toward center is
        # not expressible; the kernel's orbit law lives in simulate
        # through kind=planet + star. See _orbit_step note in docs.
        base["orbit_well"] = {"x": 400, "y": 300, "mu": 2600 ** 2}
    elif preset == "skyline":
        base["gravity"] = [0, 0]
        base["camera"]["background"] = "#0a0e24"
        ents.append({"id": "moon", "kind": "moon",
                     "transform": {"x": 680, "y": 90, "z": -10},
                     "body": {"shape": "circle", "radius": 30,
                              "static": True},
                     "material": {"color": "#f4f1de", "emissive": 0.9,
                                  "glyph": "C"}})
        x = 10.0
        i = 0
        while x < 780:
            w = rng.uniform(36, 84)
            h = rng.uniform(90, 380)
            ents.append({
                "id": f"tower{i}", "kind": "building",
                "transform": {"x": x + w / 2, "y": 600 - h / 2},
                "body": {"shape": "box", "width": w, "height": h,
                         "static": True},
                "material": {"color": rng.choice(
                    ["#1c2547", "#232f5c", "#182040"]),
                    "glyph": "#"}})
            for wy in range(int(600 - h + 14), 586, 26):
                for wx in range(int(x + 8), int(x + w - 6), 16):
                    if rng.random() < 0.38 and len(ents) < 190:
                        ents.append({
                            "id": f"win{i}-{wx}-{wy}", "kind": "window",
                            "transform": {"x": wx, "y": wy, "z": 5},
                            "body": {"shape": "box", "width": 6,
                                     "height": 8, "static": True},
                            "material": {"color": "#ffd47f",
                                         "emissive": 0.85,
                                         "glyph": "."}})
            x += w + rng.uniform(2, 10)
            i += 1
    elif preset == "rain":
        sky = build_preset("skyline", seed)
        base["entities"] = sky["entities"]
        ents = base["entities"]
        base["camera"] = sky["camera"]
        for i in range(40):
            ents.append({
                "id": f"drop{i}", "kind": "rain",
                "transform": {"x": rng.uniform(0, 800),
                              "y": rng.uniform(0, 600), "z": 9},
                "velocity": [rng.uniform(-40, -10),
                             rng.uniform(420, 640)],
                "body": {"shape": "none"},
                "material": {"color": "#9fd8ff", "opacity": 0.7,
                             "glyph": "|"}})
    elif preset == "pendulum":
        ents.append({"id": "anchor", "kind": "anchor",
                     "transform": {"x": 400, "y": 60},
                     "body": {"shape": "box", "width": 120, "height": 14,
                              "static": True},
                     "material": {"color": "#33415e", "glyph": "="}})
        for i in range(7):
            length = 180 + i * 42
            angle = rng.uniform(0.5, 0.9)
            ents.append({
                "id": f"bob{i}", "kind": "bob",
                "transform": {"x": 400 + length * math.sin(angle),
                              "y": 60 + length * math.cos(angle)},
                "body": {"shape": "circle", "radius": 16,
                         "restitution": 0.9},
                "material": {"color": palette[i % len(palette)],
                             "glyph": "o"}})
        base["pendulum_anchor"] = {"x": 400, "y": 60}
    elif preset == "garden":
        base["gravity"] = [0, 0]
        base["camera"]["background"] = "#0d2016"
        for i in range(60):
            ents.append({
                "id": f"bloom{i}", "kind": "flower",
                "transform": {"x": rng.uniform(20, 780),
                              "y": rng.uniform(180, 580),
                              "z": rng.uniform(0, 5)},
                "velocity": [rng.uniform(-8, 8), rng.uniform(-4, 4)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(4, 14),
                         "restitution": 0.3},
                "material": {"color": rng.choice(palette),
                             "emissive": 0.25, "glyph": "*"}})
        base["lights"].append({"kind": "point", "intensity": 0.9,
                               "position": [400, 120], "radius": 650})
    return base


def _simulate_with_laws(scene: dict[str, Any],
                        steps: int) -> dict[str, Any]:
    laws = {key: scene[key] for key in ("orbit_well", "pendulum_anchor")
            if key in scene}
    if not laws:
        return simulate_scene(scene, steps)
    # Step one frame at a time, injecting preset forces as velocity
    # deltas between kernel steps. Deterministic: same inputs, same
    # trajectory, because every delta is a pure function of state.
    current = {k: v for k, v in scene.items()
               if k not in ("orbit_well", "pendulum_anchor")}
    state = simulate_scene(current, 0)
    dt = scene["time"]["dt"]
    total_contacts = 0
    by_id = {e["id"]: e for e in current["entities"]}
    for _ in range(steps):
        for ent in current["entities"]:
            if ent["static"]:
                continue
            if "orbit_well" in laws and ent["kind"] == "planet":
                well = laws["orbit_well"]
                dx, dy = well["x"] - ent["x"], well["y"] - ent["y"]
                dist = max(20.0, math.hypot(dx, dy))
                accel = well["mu"] / (dist * dist)
                ent["vx"] += accel * dx / dist * dt
                ent["vy"] += accel * dy / dist * dt
            if "pendulum_anchor" in laws and ent["kind"] == "bob":
                anchor = laws["pendulum_anchor"]
                dx, dy = ent["x"] - anchor["x"], ent["y"] - anchor["y"]
                length = math.hypot(dx, dy) or 1.0
                # Constraint projection happens after the step via
                # position correction below; here gravity already
                # acts through the scene contract.
                ent["_rod"] = length
        state = simulate_scene(current, 1)
        total_contacts += state["contacts"]
        for frame_ent in state["entities"]:
            src = by_id[frame_ent["id"]]
            src["x"], src["y"] = frame_ent["x"], frame_ent["y"]
            src["vx"], src["vy"] = frame_ent["vx"], frame_ent["vy"]
            src["rotation"] = frame_ent["rotation"]
            if "pendulum_anchor" in laws and src["kind"] == "bob":
                anchor = laws["pendulum_anchor"]
                dx, dy = src["x"] - anchor["x"], src["y"] - anchor["y"]
                dist = math.hypot(dx, dy) or 1.0
                rod = src.get("_rod", dist)
                src["x"] = anchor["x"] + dx / dist * rod
                src["y"] = anchor["y"] + dy / dist * rod
                radial = (src["vx"] * dx + src["vy"] * dy) / dist
                src["vx"] -= radial * dx / dist
                src["vy"] -= radial * dy / dist
    state["steps"] = steps
    state["sim_time"] = round(steps * dt, 6)
    state["contacts"] = total_contacts
    # Re-read final positions after constraint projection.
    final = simulate_scene(current, 0)
    state["entities"] = final["entities"]
    return state


def parse_ask(text: str) -> dict[str, Any]:
    if not isinstance(text, str):
        return _bad("ask text must be a string")
    t = " ".join(text.strip().split())
    if not t:
        return _bad("ask text must not be empty")
    if len(t) > MAX_ASK_CHARS:
        return _bad(f"ask text exceeds {MAX_ASK_CHARS} chars")
    low = t.lower()
    if low in ("describe world kernel", "world kernel contracts",
               "what can world render do"):
        return {"action": "describe"}
    preset = None
    for pattern, name in (
            (r"bouncing|balls?", "bouncing"),
            (r"solar|orbit|planets?", "orbit"),
            (r"skyline|city|cities", "skyline"),
            (r"rain", "rain"), (r"pendulum", "pendulum"),
            (r"garden|flowers?", "garden")):
        if re.search(rf"\b(?:{pattern})\b", low):
            preset = name
            break
    if preset is None:
        return _bad("could not parse plain words; name a world: "
                    "bouncing balls, solar system, city skyline, "
                    "rain, pendulum, garden — optionally 'seed N', "
                    "'for N steps', 'as ascii|svg|json'")
    seed_match = re.search(r"\bseed\s+(-?\d+)\b", low)
    if seed_match and len(seed_match.group(1).lstrip("-")) > 10:
        return _bad("seed must be a 32-bit integer")
    steps_match = re.search(r"\b(\d+)\s+steps?\b", low)
    if steps_match and len(steps_match.group(1)) > 7:
        return _bad(f"steps must be 0..{MAX_STEPS}")
    fmt = "svg"
    for candidate in FORMATS:
        if re.search(rf"\bas\s+{candidate}\b", low):
            fmt = candidate
    action = "simulate" if re.search(r"\bsimulate\b", low) else "render"
    return {"action": action, "preset": preset,
            "seed": int(seed_match.group(1)) if seed_match else 0,
            "steps": int(steps_match.group(1)) if steps_match else 120,
            "format": fmt}


def _receipt(scene: dict[str, Any], state: dict[str, Any],
             fmt: str) -> dict[str, Any]:
    return {
        "engine": ENGINE_VERSION,
        "scene": scene["name"], "seed": scene["seed"],
        "scene_hash": scene["scene_hash"],
        "frame_hash": _hash({"scene": scene["scene_hash"],
                             "steps": state["steps"],
                             "entities": state["entities"]}),
        "steps": state["steps"], "dt": state["dt"],
        "sim_time": state["sim_time"], "contacts": state["contacts"],
        "entities": len(state["entities"]),
        "work_pairs": _work_pairs(scene, state["steps"]),
        "work_budget": MAX_WORK_PAIRS,
        "lights": len(scene["lights"]), "format": fmt,
        "proof": "local-deterministic-simulation",
        "provenance": {"organ": "world_render",
                       "deterministic": True,
                       "replay": "same scene+seed+steps -> same "
                                 "frame_hash"},
    }


def world_render(action: str = "describe", scene: Any = None,
                 preset: str = "", seed: int = 0, steps: int = 120,
                 format: str = "svg", text: str = "",
                 expected_frame_hash: str = "",
                 cols: int = 72, rows: int = 24) -> dict[str, Any]:
    if action == "ask":
        parsed = parse_ask(text)
        if parsed.get("ok") is False:
            return parsed
        return world_render(**{**parsed, "cols": cols, "rows": rows})
    if action not in ACTIONS:
        return _bad(f"action must be one of {ACTIONS}, got {action!r}")
    if action == "describe":
        return {"ok": True, "engine": ENGINE_VERSION,
                "actions": list(ACTIONS), "presets": list(PRESETS),
                "formats": list(FORMATS), "shapes": list(SHAPES),
                "light_kinds": list(LIGHT_KINDS),
                "caps": {"entities": MAX_ENTITIES,
                         "lights": MAX_LIGHTS, "steps": MAX_STEPS,
                         "scene_chars": MAX_SCENE_CHARS,
                         "work_pairs": MAX_WORK_PAIRS,
                         "ask_chars": MAX_ASK_CHARS},
                "contracts": {
                    "scene": "name, seed, bounds, gravity, drag, "
                             "time.dt, entities, lights, camera, "
                             "orbit_well{x,y,mu}, "
                             "pendulum_anchor{x,y} (validated, "
                             "inside scene_hash; unknown fields "
                             "refuse named)",
                    "entity": "id, kind, transform, velocity, body, "
                              "material",
                    "physics": "fixed-dt semi-implicit Euler, impulse "
                               "collisions circle/box, restitution, "
                               "friction, drag, bounds, sleep",
                    "render": "json frame | ascii raster | svg, "
                              "camera projection, z-sort, diffuse "
                              "ambient+directional+point per-channel "
                             "color shading",
                },
                "proof": "local-deterministic-simulation"}
    if isinstance(seed, bool) or not isinstance(seed, int) \
            or not -2**31 <= seed < 2**31:
        return _bad("seed must be a 32-bit integer")
    if isinstance(steps, bool) or not isinstance(steps, int) \
            or not 0 <= steps <= MAX_STEPS:
        return _bad(f"steps must be 0..{MAX_STEPS}, got {steps!r}")
    if format not in FORMATS:
        return _bad(f"format must be one of {FORMATS}, got {format!r}")
    for label, value, lo, hi in (("cols", cols, 16, 200),
                                 ("rows", rows, 6, 80)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or not lo <= value <= hi:
            return _bad(f"{label} must be {lo}..{hi}, got {value!r}")
    raw_scene: Any = scene
    if preset:
        if preset not in PRESETS:
            return _bad(f"preset must be one of {PRESETS}")
        if scene is not None:
            return _bad("pass preset or scene, not both")
        raw_scene = build_preset(preset, seed)
    if raw_scene is None:
        return _bad("scene or preset is required for this action")
    checked = validate_scene(raw_scene)
    if checked.get("ok") is False:
        return checked
    norm = checked["scene"]
    if action == "validate":
        return {"ok": True, "scene_hash": norm["scene_hash"],
                "name": norm["name"], "seed": norm["seed"],
                "entities": len(norm["entities"]),
                "lights": len(norm["lights"]),
                "laws": sorted(key for key in
                               ("orbit_well", "pendulum_anchor")
                               if key in norm),
                "bounds": norm["bounds"], "camera": norm["camera"],
                "proof": "local-deterministic-simulation"}
    work = _work_pairs(norm, steps)
    if work > MAX_WORK_PAIRS:
        return _bad(f"work budget exceeded: {work:,} dynamic "
                    f"collision pair-steps > {MAX_WORK_PAIRS:,} "
                    f"(entities x steps); reduce entities or steps")
    state = _simulate_with_laws(norm, steps)
    receipt = _receipt(norm, state, format)
    out: dict[str, Any] = {"ok": True, "receipt": receipt}
    if action == "simulate":
        out["state"] = state
    elif action == "render":
        out["render"] = render_frame(norm, state, format, cols, rows)
        out["format"] = format
    elif action == "replay":
        if not expected_frame_hash:
            return _bad("replay requires expected_frame_hash")
        out["replay_match"] = \
            expected_frame_hash == receipt["frame_hash"]
        out["expected_frame_hash"] = expected_frame_hash
    return out


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "world_render",
        description=(
            "World-rendering kernel: deterministic entity/component "
            "scenes with fixed-timestep physics (gravity, impulse "
            "collisions, restitution, friction), material/light/"
            "camera contracts, and JSON/ASCII/SVG renders with "
            "hash receipts and replay. Plain words: 'render a "
            "bouncing ball scene', 'make a solar system seed 7', "
            "'render a city skyline at night as ascii', 'simulate "
            "rain for 120 steps'. Actions: describe|validate|"
            "simulate|render|replay|ask. Local deterministic "
            "simulation, never observation."),
        capability=Capability.MEDIA,
        action_capabilities={
            "describe": Capability.MEM_READ,
            "validate": Capability.MEDIA,
            "simulate": Capability.MEDIA,
            "render": Capability.MEDIA,
            "replay": Capability.MEDIA,
            "ask": Capability.MEDIA,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["world.scene", "world.seed", "render.format"],
            "outputs": ["world.frame", "render.svg", "render.ascii",
                        "world.receipt"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — describe|validate|simulate|render|"
                      "replay|ask",
            "scene": "str — scene JSON (entities/lights/camera/"
                     "bounds/gravity/time)",
            "preset": "str — bouncing|orbit|skyline|rain|pendulum|"
                      "garden",
            "seed": "int — procedural seed",
            "steps": "int — fixed-dt steps 0..1000",
            "format": "str — json|ascii|svg",
            "text": "str — plain words for ask",
            "expected_frame_hash": "str — replay check hash",
            "cols": "int — ascii columns 16..200",
            "rows": "int — ascii rows 6..80",
        },
        examples=["render a bouncing ball scene",
                  "make a solar system seed 7",
                  "render a city skyline at night as ascii"],
    )
    def world_render_tool(
            action: str = "describe", scene: str = "",
            preset: str = "", seed: int = 0, steps: int = 120,
            format: str = "svg", text: str = "",
            expected_frame_hash: str = "",
            cols: int = 72, rows: int = 24) -> dict[str, Any]:
        return world_render(
            action=action, scene=scene or None, preset=preset,
            seed=seed, steps=steps, format=format, text=text,
            expected_frame_hash=expected_frame_hash,
            cols=cols, rows=rows)
