"""World-rendering scene kernel: deterministic scene organ.

The full scene part, not a single-function cage: one declared scene
spec (entities, materials, lights, camera, physics) is normalised,
measured, lit, viewed, simulated, render-planned, validated and
receipt-verified by named actions over the same kernel state.

Honesty posture: everything here is a deterministic local simulation
over a caller-declared spec. It is labelled simulation, never
observation: ``live`` is always False, ``observation`` is always
False, and a fixture scene stays fixture. A render plan is a plan
(draw order, passes, budgets), not a rendered frame; a physics step
is arithmetic on declared velocities, not a sensor reading. Caps
refuse by name instead of clamping, and secret-bearing input is
refused without echo.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

__all__ = ["register", "scene_kernel", "normalise_scene",
           "entity_report", "lighting_report", "camera_report",
           "physics_simulate", "render_plan", "validate_scene",
           "verify_receipt"]

MAX_ENTITIES = 500
MAX_LIGHTS = 64
MAX_PHYSICS_ENTITIES = 200
MAX_STEPS = 1000
MAX_TEXT = 20000

_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
    re.IGNORECASE)
_KINDS = ("mesh", "sprite", "volume", "particle", "terrain",
          "character", "prop", "emitter", "trigger", "portal")
_TRIANGLES = {"mesh": 1200, "sprite": 2, "volume": 0, "particle": 2,
              "terrain": 8192, "character": 8000, "prop": 600,
              "emitter": 0, "trigger": 12, "portal": 2}


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()


def _parse(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, str):
        return json.loads(value)
    return value


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg,
            "live": False, "fixture": False, "observation": False,
            "simulation": True}


def _vec(value: Any, default: tuple) -> list[float] | None:
    if value is None:
        return [float(v) for v in default]
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v):
            return None
        out.append(float(v))
    return out


def _num(value: Any, default: float) -> float | None:
    if value is None:
        return float(default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        return None
    return float(value)


def _dist(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _load(scene: Any) -> tuple[dict[str, Any] | None, dict | None]:
    """Parse + normalise a scene spec; (scene, error) exactly one set."""
    try:
        raw = _parse(scene, {})
    except (ValueError, TypeError):
        return None, _err("bad_input", "scene must be a JSON object")
    if not isinstance(raw, dict):
        return None, _err("bad_input", "scene must be an object")
    if _SECRET.search(json.dumps(raw, ensure_ascii=False)):
        return None, _err("refused",
                          "secret-bearing input refused, not echoed")
    entities_raw = raw.get("entities") or []
    lights_raw = raw.get("lights") or []
    if not isinstance(entities_raw, list) \
            or not isinstance(lights_raw, list):
        return None, _err("bad_input", "entities/lights must be lists")
    if len(entities_raw) > MAX_ENTITIES:
        return None, _err("refused",
                          f"entities cap exceeded: "
                          f"{len(entities_raw)} > {MAX_ENTITIES}")
    if len(lights_raw) > MAX_LIGHTS:
        return None, _err("refused",
                          f"lights cap exceeded: "
                          f"{len(lights_raw)} > {MAX_LIGHTS}")
    entities = []
    for i, row in enumerate(entities_raw):
        if not isinstance(row, dict):
            return None, _err("bad_input",
                              f"entity {i} must be an object")
        pos = _vec(row.get("position"), (0, 0, 0))
        scale = _vec(row.get("scale"), (1, 1, 1))
        vel = _vec(row.get("velocity"), (0, 0, 0))
        mass = _num(row.get("mass"), 1.0)
        opacity = _num(row.get("opacity"), 1.0)
        if pos is None or scale is None or vel is None \
                or mass is None or opacity is None:
            return None, _err(
                "bad_input",
                f"entity {i} position/scale/velocity must be finite "
                "3-vectors, mass/opacity finite numbers")
        kind = str(row.get("kind") or "mesh").strip().lower()
        entities.append({
            "id": str(row.get("id") or f"entity-{i}")[:200],
            "kind": kind if kind in _KINDS else "mesh",
            "kind_declared": kind,
            "position": pos, "scale": scale, "velocity": vel,
            "mass": mass, "opacity": opacity,
            "material": str(row.get("material") or "")[:200],
            "color": str(row.get("color") or "")[:64],
            "static": bool(row.get("static", False)),
        })
    lights = []
    for i, row in enumerate(lights_raw):
        if not isinstance(row, dict):
            return None, _err("bad_input", f"light {i} must be object")
        pos = _vec(row.get("position"), (0, 10, 0))
        direction = _vec(row.get("direction"), (0, -1, 0))
        intensity = _num(row.get("intensity"), 1.0)
        if pos is None or direction is None or intensity is None:
            return None, _err("bad_input",
                              f"light {i} position/direction/intensity "
                              "must be finite")
        lights.append({
            "id": str(row.get("id") or f"light-{i}")[:200],
            "kind": str(row.get("kind") or "point").strip().lower(),
            "position": pos, "direction": direction,
            "intensity": intensity,
            "color": str(row.get("color") or "")[:64],
            "casts_shadow": bool(row.get("casts_shadow", False)),
        })
    cam_raw = raw.get("camera") or {}
    phys_raw = raw.get("physics") or {}
    if not isinstance(cam_raw, dict) or not isinstance(phys_raw, dict):
        return None, _err("bad_input", "camera/physics must be objects")
    cam_pos = _vec(cam_raw.get("position"), (0, 2, 10))
    cam_tgt = _vec(cam_raw.get("target"), (0, 0, 0))
    fov = _num(cam_raw.get("fov_degrees"), 60.0)
    near = _num(cam_raw.get("near"), 0.1)
    far = _num(cam_raw.get("far"), 1000.0)
    gravity = _vec(phys_raw.get("gravity"), (0, -9.81, 0))
    dt = _num(phys_raw.get("dt"), 1.0 / 60.0)
    if cam_pos is None or cam_tgt is None or fov is None \
            or near is None or far is None or gravity is None \
            or dt is None:
        return None, _err("bad_input",
                          "camera/physics fields must be finite")
    source = str(raw.get("source") or "declared").strip().lower()
    scene_out = {
        "name": str(raw.get("name") or "unnamed-scene")[:MAX_TEXT],
        "source": source if source in ("declared", "fixture")
        else "declared",
        "fixture": source == "fixture" or bool(raw.get("fixture")),
        "entities": entities, "lights": lights,
        "camera": {"position": cam_pos, "target": cam_tgt,
                   "fov_degrees": fov, "near": near, "far": far},
        "physics": {"gravity": gravity, "dt": dt},
    }
    scene_out["scene_hash"] = _hash(
        {k: v for k, v in scene_out.items() if k != "scene_hash"})
    return scene_out, None


def _receipt(kind: str, scene: dict, body: dict) -> dict[str, Any]:
    receipt = {"kind": kind, "scene_name": scene["name"],
               "scene_hash": scene["scene_hash"],
               "simulation": True, "observation": False,
               "live": False, "fixture": scene["fixture"],
               "fixture_counts_as_live": False, **body}
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": kind, **receipt}


def _bounds(entities: list[dict]) -> dict[str, Any]:
    if not entities:
        return {"min": None, "max": None, "centroid": None,
                "extent": None}
    lo = [min(e["position"][i] - abs(e["scale"][i]) / 2
              for e in entities) for i in range(3)]
    hi = [max(e["position"][i] + abs(e["scale"][i]) / 2
              for e in entities) for i in range(3)]
    centroid = [sum(e["position"][i] for e in entities)
                / len(entities) for i in range(3)]
    return {"min": lo, "max": hi, "centroid": centroid,
            "extent": [hi[i] - lo[i] for i in range(3)]}


def normalise_scene(scene: Any = None) -> dict[str, Any]:
    """Scene action: normalised spec, bounds, census by kind/material."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    by_kind: dict[str, int] = {}
    by_material: dict[str, int] = {}
    for e in loaded["entities"]:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
        key = e["material"] or "(none)"
        by_material[key] = by_material.get(key, 0) + 1
    return _receipt("scene", loaded, {
        "entities": len(loaded["entities"]),
        "lights": len(loaded["lights"]),
        "by_kind": dict(sorted(by_kind.items())),
        "by_material": dict(sorted(by_material.items())),
        "bounds": _bounds(loaded["entities"]),
        "camera": loaded["camera"], "physics": loaded["physics"],
        "normalised": loaded,
    })


def entity_report(scene: Any = None) -> dict[str, Any]:
    """Entities action: per-entity measure, duplicates named."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    cam = loaded["camera"]["position"]
    seen: dict[str, int] = {}
    rows = []
    for e in loaded["entities"]:
        seen[e["id"]] = seen.get(e["id"], 0) + 1
        rows.append({
            "id": e["id"], "kind": e["kind"],
            "position": e["position"],
            "distance_from_origin": _dist(e["position"], [0, 0, 0]),
            "distance_from_camera": _dist(e["position"], cam),
            "volume": abs(e["scale"][0] * e["scale"][1]
                          * e["scale"][2]),
            "speed": _dist(e["velocity"], [0, 0, 0]),
            "mass": e["mass"], "static": e["static"],
            "transparent": e["opacity"] < 1.0,
        })
    rows.sort(key=lambda r: (r["distance_from_camera"], r["id"]))
    return _receipt("entities", loaded, {
        "entities": rows, "count": len(rows),
        "duplicate_ids": sorted(k for k, v in seen.items() if v > 1),
        "static_count": sum(1 for e in loaded["entities"]
                            if e["static"]),
        "transparent_count": sum(1 for r in rows if r["transparent"]),
    })


def lighting_report(scene: Any = None) -> dict[str, Any]:
    """Lighting action: inverse-square contribution at the centroid."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    centroid = _bounds(loaded["entities"])["centroid"] or [0, 0, 0]
    rows = []
    for light in loaded["lights"]:
        if light["kind"] == "ambient":
            contribution = light["intensity"]
            distance = None
        elif light["kind"] == "directional":
            contribution = light["intensity"]
            distance = None
        else:
            distance = _dist(light["position"], centroid)
            contribution = light["intensity"] / max(distance, 0.01) ** 2
        rows.append({"id": light["id"], "kind": light["kind"],
                     "intensity": light["intensity"],
                     "distance_to_centroid": distance,
                     "contribution_at_centroid": contribution,
                     "casts_shadow": light["casts_shadow"]})
    rows.sort(key=lambda r: (-r["contribution_at_centroid"], r["id"]))
    total = sum(r["contribution_at_centroid"] for r in rows)
    warnings = []
    if not rows:
        warnings.append("no lights declared: scene renders unlit")
    if total > 10.0:
        warnings.append("centroid illumination > 10: overexposed")
    if any(r["intensity"] < 0 for r in rows):
        warnings.append("negative-intensity light declared")
    return _receipt("lighting", loaded, {
        "lights": rows, "count": len(rows),
        "total_at_centroid": total,
        "dominant": rows[0]["id"] if rows else None,
        "shadow_casters": sum(1 for r in rows if r["casts_shadow"]),
        "warnings": warnings,
    })


def camera_report(scene: Any = None) -> dict[str, Any]:
    """Camera action: view vector, frustum visibility, culled named."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    cam = loaded["camera"]
    view = [cam["target"][i] - cam["position"][i] for i in range(3)]
    view_len = _dist(view, [0, 0, 0])
    if view_len == 0:
        return _err("bad_input",
                    "camera position and target must differ")
    view_unit = [v / view_len for v in view]
    half = math.radians(cam["fov_degrees"]) / 2
    visible, culled = [], []
    for e in loaded["entities"]:
        rel = [e["position"][i] - cam["position"][i] for i in range(3)]
        distance = _dist(rel, [0, 0, 0])
        if distance == 0:
            culled.append({"id": e["id"], "reason": "at_camera"})
            continue
        cosang = sum(rel[i] * view_unit[i] for i in range(3)) / distance
        angle = math.acos(max(-1.0, min(1.0, cosang)))
        if distance < cam["near"]:
            culled.append({"id": e["id"], "reason": "inside_near"})
        elif distance > cam["far"]:
            culled.append({"id": e["id"], "reason": "beyond_far"})
        elif angle > half:
            culled.append({"id": e["id"], "reason": "outside_fov"})
        else:
            visible.append({"id": e["id"], "distance": distance,
                            "angle_degrees": math.degrees(angle)})
    visible.sort(key=lambda r: (r["distance"], r["id"]))
    return _receipt("camera", loaded, {
        "position": cam["position"], "target": cam["target"],
        "view_direction": view_unit,
        "distance_to_target": view_len,
        "fov_degrees": cam["fov_degrees"],
        "near": cam["near"], "far": cam["far"],
        "visible": visible, "culled": culled,
        "visible_count": len(visible), "culled_count": len(culled),
    })


def physics_simulate(scene: Any = None,
                     steps: Any = None) -> dict[str, Any]:
    """Physics action: deterministic semi-implicit Euler simulation.

    Labelled simulation, not observation: declared velocities and
    gravity are integrated exactly the same way on every call.
    """
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    try:
        n_steps = int(steps) if steps not in (None, "") else 60
    except (TypeError, ValueError):
        return _err("bad_input", "steps must be an integer")
    if n_steps < 0 or n_steps > MAX_STEPS:
        return _err("refused",
                    f"steps cap exceeded: {n_steps} > {MAX_STEPS}")
    dynamic = [e for e in loaded["entities"] if not e["static"]]
    if len(dynamic) > MAX_PHYSICS_ENTITIES:
        return _err("refused",
                    f"physics entities cap exceeded: "
                    f"{len(dynamic)} > {MAX_PHYSICS_ENTITIES}")
    gravity = loaded["physics"]["gravity"]
    dt = loaded["physics"]["dt"]
    if dt <= 0:
        return _err("bad_input", "physics dt must be > 0")
    state = [{"id": e["id"], "position": list(e["position"]),
              "velocity": list(e["velocity"]), "mass": e["mass"]}
             for e in dynamic]
    for _ in range(n_steps):
        for body in state:
            for i in range(3):
                body["velocity"][i] += gravity[i] * dt
                body["position"][i] += body["velocity"][i] * dt
    kinetic = sum(0.5 * b["mass"] * _dist(b["velocity"], [0, 0, 0]) ** 2
                  for b in state)
    return _receipt("physics", loaded, {
        "steps": n_steps, "dt": dt, "gravity": gravity,
        "simulated_seconds": n_steps * dt,
        "dynamic_bodies": len(state),
        "static_bodies": len(loaded["entities"]) - len(state),
        "final_state": state, "kinetic_energy": kinetic,
        "deterministic": True,
    })


def render_plan(scene: Any = None,
                triangle_budget: Any = None) -> dict[str, Any]:
    """Render-plan action: passes, draw order, budget. A plan only."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    cam = camera_report(loaded)
    if not cam.get("ok"):
        return cam
    by_id = {e["id"]: e for e in loaded["entities"]}
    opaque, transparent = [], []
    triangles = 0
    for row in cam["visible"]:
        e = by_id[row["id"]]
        tris = _TRIANGLES.get(e["kind"], 0)
        triangles += tris
        entry = {"id": e["id"], "kind": e["kind"],
                 "material": e["material"] or "(none)",
                 "distance": row["distance"],
                 "triangles_estimate": tris}
        (transparent if e["opacity"] < 1.0 else opaque).append(entry)
    opaque.sort(key=lambda r: (r["distance"], r["id"]))
    transparent.sort(key=lambda r: (-r["distance"], r["id"]))
    try:
        budget = int(triangle_budget) \
            if triangle_budget not in (None, "") else None
    except (TypeError, ValueError):
        return _err("bad_input", "triangle_budget must be integer")
    passes = []
    if any(light["casts_shadow"] for light in loaded["lights"]):
        passes.append("shadow")
    passes += ["opaque", "transparent", "post"]
    return _receipt("render_plan", loaded, {
        "passes": passes,
        "draw_order": [r["id"] for r in opaque + transparent],
        "opaque": opaque, "transparent": transparent,
        "culled": cam["culled"],
        "draw_calls_estimate": len(opaque) + len(transparent),
        "triangles_estimate": triangles,
        "triangle_budget": budget,
        "within_budget": (triangles <= budget)
        if budget is not None else None,
        "rendered": False,
        "note": "plan only: no frame was rendered",
    })


def validate_scene(scene: Any = None) -> dict[str, Any]:
    """Validate action: every defect named, nothing silently skipped."""
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    errors, warnings = [], []
    seen: dict[str, int] = {}
    for e in loaded["entities"]:
        seen[e["id"]] = seen.get(e["id"], 0) + 1
        if e["kind_declared"] not in _KINDS:
            warnings.append(f"entity {e['id']}: unknown kind "
                            f"{e['kind_declared']!r} treated as mesh")
        if not e["material"]:
            warnings.append(f"entity {e['id']}: no material declared")
        if any(s <= 0 for s in e["scale"]):
            errors.append(f"entity {e['id']}: scale must be > 0")
        if e["mass"] < 0:
            errors.append(f"entity {e['id']}: mass must be >= 0")
        if not 0.0 <= e["opacity"] <= 1.0:
            errors.append(f"entity {e['id']}: opacity outside 0..1")
    for dup, count in sorted(seen.items()):
        if count > 1:
            errors.append(f"duplicate entity id {dup!r} x{count}")
    cam = loaded["camera"]
    if not 0 < cam["fov_degrees"] < 180:
        errors.append("camera fov_degrees must be in (0, 180)")
    if cam["near"] <= 0 or cam["near"] >= cam["far"]:
        errors.append("camera near must be > 0 and < far")
    if cam["position"] == cam["target"]:
        errors.append("camera position equals target")
    if not loaded["lights"]:
        warnings.append("no lights declared")
    for light in loaded["lights"]:
        if light["intensity"] < 0:
            errors.append(f"light {light['id']}: negative intensity")
    return _receipt("validate", loaded, {
        "valid": not errors, "errors": errors, "warnings": warnings,
        "error_count": len(errors), "warning_count": len(warnings),
        "silent_skips": 0,
    })


def verify_receipt(receipt: Any = None) -> dict[str, Any]:
    """Verify action: re-derive hash; fixture-as-live is critical."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "receipt with receipt_hash required")
    rec = dict(rec)
    claimed = rec.pop("receipt_hash")
    body = {k: v for k, v in rec.items() if k not in ("ok", "action")}
    critical = []
    if _hash(body) != claimed:
        critical.append("receipt_hash_mismatch")
    if rec.get("live"):
        critical.append("simulation_claimed_live")
    if rec.get("observation"):
        critical.append("simulation_claimed_observation")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("rendered"):
        critical.append("plan_claimed_rendered")
    return {"ok": True, "action": "verify", "valid": not critical,
            "critical": critical, "live": False, "fixture": False,
            "observation": False, "simulation": True}


_ACTIONS = ("status", "scene", "entities", "lighting", "camera",
            "physics", "render_plan", "validate", "verify")


def scene_kernel(action: str = "status", query: str = "",
                 scene: Any = None, steps: Any = None,
                 triangle_budget: Any = None,
                 receipt: Any = None) -> dict[str, Any]:
    act = (action or "status").strip().lower().replace("-", "_")
    q = (query or "").strip().lower()
    if act == "status" and q:
        if "light" in q:
            act = "lighting"
        elif "camera" in q or "visible" in q or "frustum" in q:
            act = "camera"
        elif "physic" in q or "gravity" in q or "simulate" in q:
            act = "physics"
        elif "render" in q or "draw" in q:
            act = "render_plan"
        elif "valid" in q or "check the scene" in q:
            act = "validate"
        elif "entit" in q or "objects in" in q:
            act = "entities"
        elif "scene" in q or "world" in q:
            act = "scene"
    if act == "status":
        return {"ok": True, "action": "status", "organ": "scene_kernel",
                "actions": list(_ACTIONS),
                "caps": {"entities": MAX_ENTITIES,
                         "lights": MAX_LIGHTS,
                         "physics_entities": MAX_PHYSICS_ENTITIES,
                         "steps": MAX_STEPS},
                "simulation": True, "observation": False,
                "live": False, "fixture": False}
    if act == "scene":
        return normalise_scene(scene)
    if act == "entities":
        return entity_report(scene)
    if act == "lighting":
        return lighting_report(scene)
    if act == "camera":
        return camera_report(scene)
    if act == "physics":
        return physics_simulate(scene, steps)
    if act == "render_plan":
        return render_plan(scene, triangle_budget)
    if act == "validate":
        return validate_scene(scene)
    if act == "verify":
        return verify_receipt(receipt)
    return _err("bad_input", f"unknown action {act!r}; "
                             f"use {'|'.join(_ACTIONS)}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "scene_kernel",
        description=(
            "World-rendering scene kernel: one declared scene spec "
            "(entities/materials/lights/camera/physics) normalised, "
            "measured, lit (inverse-square at centroid), viewed "
            "(frustum visibility, culled named by reason), "
            "physics-simulated deterministically, render-planned "
            "(passes, back-to-front transparent draw order, triangle "
            "budget; a plan, never a rendered frame), validated "
            "with every defect named, receipts hash-verified. "
            "Deterministic local simulation labelled simulation, "
            "never observation; fixture scenes stay fixture, live "
            "always False. Caps refuse by name, secret-bearing "
            "input refused without echo. Plain words: 'render plan "
            "for this scene', 'camera visibility', 'simulate "
            "physics', 'scene lighting', 'validate the scene'. "
            "Actions: status, scene, entities, lighting, camera, "
            "physics, render_plan, validate, verify."),
        capability=Capability.VERIFY_RUN,
        action_capabilities={name: Capability.VERIFY_RUN
                             for name in _ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["scene.spec", "scene.camera", "scene.physics"],
            "outputs": ["scene.receipt", "scene.render-plan",
                        "scene.simulation-state"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "true", "surfaces": ["brain", "http"]}},
        parameters={
            "action": "str — status|scene|entities|lighting|camera|"
                      "physics|render_plan|validate|verify",
            "query": "str — plain words",
            "scene": "JSON {name, source: declared|fixture, "
                     "entities:[{id,kind,position,scale,velocity,"
                     "mass,material,opacity,static}], "
                     "lights:[{id,kind,position,intensity,"
                     "casts_shadow}], camera:{position,target,"
                     "fov_degrees,near,far}, "
                     "physics:{gravity,dt}}",
            "steps": "int — physics steps (cap 1000)",
            "triangle_budget": "int — render-plan budget",
            "receipt": "JSON receipt for verify",
        },
        examples=["render plan for this scene",
                  "simulate physics for the world",
                  "validate the scene"],
    )
    def scene_kernel_tool(action: str = "status", query: str = "",
                          scene: str = "", steps: str = "",
                          triangle_budget: str = "",
                          receipt: str = "") -> dict[str, Any]:
        return scene_kernel(action=action, query=query, scene=scene,
                            steps=steps or None,
                            triangle_budget=triangle_budget or None,
                            receipt=receipt)
