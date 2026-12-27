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
           "verify_receipt", "audit_scene", "audit_verify",
           "audit_delivery", "audit_delivery_verify",
           "audit_watch", "audit_watch_verify",
           "audit_watch_delivery",
           "audit_watch_delivery_verify"]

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
            "kind_declared": str(row.get("kind_declared")
                                 or kind).strip().lower(),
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


# --- Scene audit successor (stacked on the scene kernel) ---
# Audit re-derives validate/lighting/camera/render_plan over the
# same declared spec and seals the findings under one receipt.
# Receipt-only: sends, schedules and persists nothing. The hash
# is unkeyed SHA-256: consistency, not authenticity; audit_verify
# therefore re-derives findings from the embedded normalised
# scene + sealed policy instead of trusting the hash alone.

_AUDIT_FINDING_CODES = (
    "validation_error", "validation_warning",
    "duplicate_entity_ids", "no_lights", "overexposed",
    "negative_light", "culled_entities", "culled_over_limit",
    "over_triangle_budget", "fixture_scene_not_live",
    "empty_scene", "camera_degenerate", "transparent_entities")
_AUDIT_EVENTS = ("baseline", "no_change", "scene_changed",
                 "new_finding", "finding_resolved",
                 "verdict_changed")
_POLICY_KEYS = ("triangle_budget", "max_culled", "require_lights",
                "max_total_light", "fail_on_warning")


def _secret_bearing(value: Any) -> bool:
    try:
        return bool(_SECRET.search(
            json.dumps(value, ensure_ascii=False)))
    except (TypeError, ValueError):
        return True


def _seal_policy(policy: Any,
                 triangle_budget: Any = None) -> tuple:
    """Strict policy seal; (policy, error) exactly one set."""
    try:
        raw = _parse(policy, {})
    except (ValueError, TypeError):
        return None, _err("bad_input", "policy must be JSON object")
    if not isinstance(raw, dict):
        return None, _err("bad_input", "policy must be an object")
    if _secret_bearing(raw):
        return None, _err("refused",
                          "secret-bearing policy refused, not echoed")
    unknown = sorted(set(raw) - set(_POLICY_KEYS))
    if unknown:
        return None, _err("bad_input",
                          f"unknown policy keys: {unknown}")
    sealed: dict[str, Any] = {
        "triangle_budget": None, "max_culled": None,
        "require_lights": True, "max_total_light": 10.0,
        "fail_on_warning": False}
    for key in ("require_lights", "fail_on_warning"):
        if key in raw:
            if not isinstance(raw[key], bool):
                return None, _err(
                    "bad_input", f"policy {key} must be strict bool")
            sealed[key] = raw[key]
    for key in ("triangle_budget", "max_culled"):
        if raw.get(key) is not None:
            value = raw[key]
            if isinstance(value, bool) \
                    or not isinstance(value, int) or value < 0:
                return None, _err(
                    "bad_input",
                    f"policy {key} must be int >= 0 or null")
            sealed[key] = value
    if raw.get("max_total_light") is not None:
        value = raw["max_total_light"]
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            return None, _err(
                "bad_input",
                "policy max_total_light must be finite >= 0")
        sealed["max_total_light"] = float(value)
    if triangle_budget not in (None, ""):
        try:
            budget = int(triangle_budget) \
                if not isinstance(triangle_budget, bool) else -1
        except (TypeError, ValueError):
            return None, _err("bad_input",
                              "triangle_budget must be integer")
        if budget < 0 or (isinstance(triangle_budget, float)
                          and not triangle_budget.is_integer()):
            return None, _err("bad_input",
                              "triangle_budget must be int >= 0")
        sealed["triangle_budget"] = budget
    return sealed, None


def _strict_scene_bools(scene: Any) -> dict | None:
    try:
        raw = _parse(scene, {})
    except (ValueError, TypeError):
        return None  # _load names the parse failure
    if not isinstance(raw, dict):
        return None
    checks = [("fixture", raw.get("fixture"))]
    for row in raw.get("entities") or []:
        if isinstance(row, dict):
            checks.append(("entity.static", row.get("static")))
    for row in raw.get("lights") or []:
        if isinstance(row, dict):
            checks.append(("light.casts_shadow",
                           row.get("casts_shadow")))
    for name, value in checks:
        if value is not None and not isinstance(value, bool):
            return _err("bad_input",
                        f"{name} must be strict bool, "
                        "not a truthy stand-in")
    return None


def _previous_snapshot(previous: Any) -> tuple:
    """Hash-verified previous audit snapshot; (snap, error)."""
    if previous in (None, ""):
        return None, None
    try:
        rec = _parse(previous, {})
    except (ValueError, TypeError):
        return None, _err("bad_input",
                          "previous must be JSON object")
    if not isinstance(rec, dict) or rec.get("kind") != "audit" \
            or "receipt_hash" not in rec:
        return None, _err(
            "bad_input",
            "previous must be an audit receipt with receipt_hash")
    if _secret_bearing(rec):
        return None, _err(
            "refused",
            "secret-bearing previous refused, not echoed")
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation"):
        if field in rec and not isinstance(rec[field], bool):
            return None, _err(
                "refused",
                f"previous {field} must be strict bool")
    if rec.get("live") or rec.get("observation") \
            or rec.get("rendered") \
            or rec.get("fixture_counts_as_live"):
        return None, _err(
            "refused",
            "previous audit claimed live/rendered/observation; "
            "an audit is simulation, never a frame or a fix")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        return None, _err(
            "refused",
            "previous audit receipt_hash mismatch; "
            "unkeyed hash is consistency, not authenticity")
    findings = rec.get("findings")
    if not isinstance(findings, list) or any(
            not isinstance(f, dict)
            or f.get("code") not in _AUDIT_FINDING_CODES
            or f.get("severity") not in ("error", "warning", "info")
            or not isinstance(f.get("detail"), str)
            for f in findings):
        return None, _err("bad_input",
                          "previous findings malformed")
    return {"receipt_hash": rec["receipt_hash"],
            "scene_hash": rec.get("scene_hash"),
            "verdict": rec.get("verdict"),
            "findings": findings}, None


def _audit_core(loaded: dict, policy: dict,
                previous: dict | None) -> dict[str, Any]:
    findings: list[dict[str, str]] = []

    def add(code: str, severity: str, detail: str) -> None:
        entry = {"code": code, "severity": severity,
                 "detail": detail[:400]}
        if entry not in findings:  # dedupe, deterministic
            findings.append(entry)

    validation = validate_scene(loaded)
    lighting = lighting_report(loaded)
    camera = camera_report(loaded)
    plan = render_plan(loaded, policy["triangle_budget"]) \
        if camera.get("ok") else camera
    entities = entity_report(loaded)
    for detail in validation.get("errors", []):
        add("validation_error", "error", detail)
    for detail in validation.get("warnings", []):
        if not detail.startswith("no lights"):
            add("validation_warning", "warning", detail)
    if entities.get("duplicate_ids"):
        add("duplicate_entity_ids", "error",
            "duplicate ids: "
            + ",".join(entities["duplicate_ids"][:20]))
    if not loaded["lights"]:
        add("no_lights",
            "error" if policy["require_lights"] else "warning",
            "no lights declared: scene renders unlit")
    if lighting.get("total_at_centroid", 0) \
            > policy["max_total_light"]:
        add("overexposed", "warning",
            f"centroid illumination "
            f"{lighting['total_at_centroid']:.6g} > "
            f"{policy['max_total_light']:.6g}")
    for light in loaded["lights"]:
        if light["intensity"] < 0:
            add("negative_light", "error",
                f"light {light['id']}: negative intensity")
    if not loaded["entities"]:
        add("empty_scene", "warning", "no entities declared")
    if loaded["fixture"]:
        add("fixture_scene_not_live", "info",
            "fixture scene: audit evidence, never live")
    if entities.get("transparent_count"):
        add("transparent_entities", "info",
            f"{entities['transparent_count']} transparent "
            "entities draw back-to-front")
    if not camera.get("ok"):
        add("camera_degenerate", "error",
            str(camera.get("error") or "camera unusable"))
    else:
        culled = camera["culled_count"]
        if culled:
            reasons: dict[str, int] = {}
            for row in camera["culled"]:
                reasons[row["reason"]] = \
                    reasons.get(row["reason"], 0) + 1
            detail = f"{culled} culled " + ",".join(
                f"{k}={v}" for k, v in sorted(reasons.items()))
            if policy["max_culled"] is not None \
                    and culled > policy["max_culled"]:
                add("culled_over_limit", "error", detail)
            else:
                add("culled_entities", "info", detail)
        if plan.get("within_budget") is False:
            add("over_triangle_budget", "error",
                f"triangles estimate "
                f"{plan['triangles_estimate']} > budget "
                f"{policy['triangle_budget']}")
    findings.sort(key=lambda f: (f["code"], f["severity"],
                                 f["detail"]))
    counts = {sev: sum(1 for f in findings
                        if f["severity"] == sev)
              for sev in ("error", "warning", "info")}
    verdict = "fail" if counts["error"] or (
        policy["fail_on_warning"] and counts["warning"]) \
        else "warn" if counts["warning"] else "pass"
    events: list[dict[str, str]] = []
    if previous is None:
        events.append({"event": "baseline"})
    else:
        if previous.get("scene_hash") != loaded["scene_hash"]:
            events.append({"event": "scene_changed"})
        before = {(f["code"], f["detail"])
                  for f in previous["findings"]}
        after = {(f["code"], f["detail"]) for f in findings}
        for code, detail in sorted(after - before):
            events.append({"event": "new_finding", "code": code,
                           "detail": detail})
        for code, detail in sorted(before - after):
            events.append({"event": "finding_resolved",
                           "code": code, "detail": detail})
        if previous.get("verdict") != verdict:
            events.append({"event": "verdict_changed",
                           "detail": f"{previous.get('verdict')}"
                                     f"->{verdict}"})
        if not events:
            events.append({"event": "no_change"})
    sub = {}
    for name, report in (("validate", validation),
                         ("lighting", lighting),
                         ("camera", camera),
                         ("render_plan", plan),
                         ("entities", entities)):
        sub[name] = report.get("receipt_hash")
    return {
        "verdict": verdict, "findings": findings,
        "finding_counts": counts,
        "finding_codes": list(_AUDIT_FINDING_CODES),
        "events": events, "event_vocabulary": list(_AUDIT_EVENTS),
        "policy": policy, "policy_hash": _hash(policy),
        "audited_scene": loaded,
        "previous": previous,
        "previous_receipt_hash": (previous or {}).get(
            "receipt_hash"),
        "sub_receipt_hashes": sub,
        "rendered": False, "external_send": False,
        "persisted": False, "ack_is_fix": False,
        "hash_kind": "unkeyed_sha256_consistency_"
                     "not_authenticity",
        "note": "receipt-only audit over a declared spec; "
                "no frame rendered, nothing sent or stored, "
                "a pass is not a live observation",
    }


def audit_scene(scene: Any = None, policy: Any = None,
                previous: Any = None,
                triangle_budget: Any = None) -> dict[str, Any]:
    """Audit action: sealed-policy findings + delta vs previous."""
    strict_error = _strict_scene_bools(scene)
    if strict_error:
        return strict_error
    loaded, error = _load(scene)
    if error:
        return error
    assert loaded is not None
    sealed, error = _seal_policy(policy, triangle_budget)
    if error:
        return error
    snapshot, error = _previous_snapshot(previous)
    if error:
        return error
    return _receipt("audit", loaded,
                    _audit_core(loaded, sealed, snapshot))


def audit_verify(receipt: Any = None) -> dict[str, Any]:
    """Audit-verify: re-derive findings; rehashed forgery fails."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input",
                    "audit receipt with receipt_hash required")
    if _secret_bearing(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical: list[str] = []
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix"):
        if field in rec and not isinstance(rec[field], bool):
            critical.append(f"non_bool_{field}")
    if rec.get("live"):
        critical.append("simulation_claimed_live")
    if rec.get("observation"):
        critical.append("simulation_claimed_observation")
    if rec.get("rendered"):
        critical.append("audit_claimed_rendered")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("external_send"):
        critical.append("audit_claimed_external_send")
    if rec.get("kind") != "audit":
        critical.append("not_an_audit_receipt")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    # Re-derive from embedded scene + sealed policy + previous
    # snapshot: dropping a finding and rehashing still fails.
    sealed, policy_error = _seal_policy(rec.get("policy"))
    loaded, load_error = _load(rec.get("audited_scene"))
    if policy_error or load_error or loaded is None:
        critical.append("underivable_embedded_scene_or_policy")
    else:
        if loaded["scene_hash"] != rec.get("scene_hash"):
            critical.append("scene_hash_mismatch")
        previous = rec.get("previous")
        if previous is not None and (
                not isinstance(previous, dict)
                or not isinstance(previous.get("findings"), list)):
            critical.append("previous_snapshot_malformed")
            previous = None
        derived = _audit_core(loaded, sealed, previous)
        for field in ("verdict", "findings", "finding_counts",
                      "events", "policy_hash",
                      "sub_receipt_hashes",
                      "previous_receipt_hash"):
            if derived[field] != rec.get(field):
                critical.append(f"{field}_mismatch")
    return {"ok": True, "action": "audit_verify",
            "valid": not critical,
            "critical": sorted(set(critical)),
            "live": False, "fixture": False,
            "observation": False, "simulation": True,
            "rendered": False,
            "hash_kind": "unkeyed_sha256_consistency_"
                         "not_authenticity"}



# --- Scene audit delivery successor (stacked on the audit) ---
# Delivery hands a hash-verified audit receipt to a host-injected
# sender callable and nothing else: the registry tool and the HTTP
# endpoint expose no sender, so on those surfaces delivery is
# sealed and sends nothing. Recipients are masked before they
# reach the receipt or the sender payload (the host maps the
# recipient fingerprint to a real destination), duplicates are
# suppressed by a caller-owned previous delivery receipt, and an
# acknowledgement is never a fix: findings stay unresolved and
# the verdict is unchanged by delivery. A fixture audit is not
# delivered as live evidence; it needs an explicit strict-bool
# allow_fixture, and even then it stays labelled fixture.

_DELIVERY_CHANNELS = ("log", "email", "chat", "webhook", "sms",
                      "in_app")
_DELIVERY_STATUSES = ("sealed_no_sender", "dry_run",
                      "blocked_fixture_not_live",
                      "duplicate_suppressed", "sent",
                      "sent_acknowledged", "sent_unacknowledged",
                      "sender_rejected", "sender_error")
_ENVELOPE_KEYS = ("recipients", "channel", "dry_run",
                  "allow_fixture", "require_ack", "min_severity")
_SEVERITY_RANK = {"info": 0, "warning": 1, "error": 2}
MAX_RECIPIENTS = 50
MAX_MESSAGE_FINDINGS = 20


def _mask_recipient(value: str) -> str:
    text = value.strip()
    if "@" in text:
        local, _, domain = text.partition("@")
        head = local[:1] or "*"
        return f"{head}***@{domain.lower()}"
    digits = [c for c in text if c.isdigit()]
    if len(digits) >= 7 and all(
            c.isdigit() or c in "+-() " for c in text):
        prefix = "+" if text.startswith("+") else ""
        return f"{prefix}***{''.join(digits[-4:])}"
    if len(text) <= 2:
        return "***"
    return f"{text[0]}***{text[-1]}"


def _seal_envelope(envelope: Any) -> tuple:
    """Strict envelope seal; (sealed, error) exactly one set."""
    try:
        raw = _parse(envelope, {})
    except (ValueError, TypeError):
        return None, _err("bad_input",
                          "envelope must be JSON object")
    if not isinstance(raw, dict):
        return None, _err("bad_input", "envelope must be object")
    if _secret_bearing(raw):
        return None, _err(
            "refused",
            "secret-bearing envelope refused, not echoed")
    unknown = sorted(set(raw) - set(_ENVELOPE_KEYS))
    if unknown:
        return None, _err("bad_input",
                          f"unknown envelope keys: {unknown}")
    recipients = raw.get("recipients")
    if not isinstance(recipients, list) or not recipients:
        return None, _err(
            "bad_input",
            "envelope recipients must be a non-empty list")
    if len(recipients) > MAX_RECIPIENTS:
        return None, _err(
            "refused",
            f"recipients cap exceeded: "
            f"{len(recipients)} > {MAX_RECIPIENTS}")
    normalised: list[str] = []
    for row in recipients:
        if not isinstance(row, str) or not row.strip() \
                or len(row.strip()) > 200 \
                or any(ord(c) < 32 for c in row):
            return None, _err(
                "bad_input",
                "each recipient must be a string of 1..200 "
                "chars without control characters")
        normalised.append(row.strip().lower())
    unique = sorted(set(normalised))
    sealed: dict[str, Any] = {
        "channel": "log", "dry_run": False,
        "allow_fixture": False, "require_ack": False,
        "min_severity": "info",
        "recipients_masked": sorted(
            _mask_recipient(r) for r in unique),
        "recipient_fingerprints": sorted(
            _hash(r)[:16] for r in unique),
        "recipient_count": len(unique),
        "duplicates_suppressed": len(normalised) - len(unique),
    }
    channel = raw.get("channel", "log")
    if channel not in _DELIVERY_CHANNELS:
        return None, _err(
            "bad_input",
            f"envelope channel must be one of "
            f"{'|'.join(_DELIVERY_CHANNELS)}")
    sealed["channel"] = channel
    for key in ("dry_run", "allow_fixture", "require_ack"):
        if key in raw:
            if not isinstance(raw[key], bool):
                return None, _err(
                    "bad_input",
                    f"envelope {key} must be strict bool, "
                    "not a truthy stand-in")
            sealed[key] = raw[key]
    if raw.get("min_severity", "info") not in _SEVERITY_RANK:
        return None, _err(
            "bad_input",
            "envelope min_severity must be info|warning|error")
    sealed["min_severity"] = raw.get("min_severity", "info")
    return sealed, None


def _delivery_message(audit: dict, sealed: dict) -> dict:
    floor = _SEVERITY_RANK[sealed["min_severity"]]
    chosen = [f for f in audit.get("findings", [])
              if _SEVERITY_RANK.get(f.get("severity"), 0) >= floor]
    shown = chosen[:MAX_MESSAGE_FINDINGS]
    counts = audit.get("finding_counts", {})
    subject = (f"[scene audit] {audit.get('scene_name')} "
               f"verdict={audit.get('verdict')} "
               f"errors={counts.get('error', 0)} "
               f"warnings={counts.get('warning', 0)} "
               f"info={counts.get('info', 0)}")
    lines = [subject,
             f"scene_hash={audit.get('scene_hash')}",
             f"audit_receipt_hash={audit.get('receipt_hash')}",
             f"fixture={audit.get('fixture')} live=False "
             "rendered=False simulation=True",
             "acknowledgement is not a fix; delivery resolves "
             "no findings"]
    lines += [f"- {f['severity']} {f['code']}: {f['detail']}"
              for f in shown]
    if len(chosen) > len(shown):
        lines.append(f"- ... {len(chosen) - len(shown)} more "
                     "findings truncated")
    body = "\n".join(lines)
    return {"subject": subject, "body": body,
            "findings_included": len(shown),
            "findings_truncated": len(chosen) - len(shown),
            "message_hash": _hash({"subject": subject,
                                   "body": body})}


def _audit_for_delivery(receipt: Any, scene: Any, policy: Any,
                        previous: Any,
                        triangle_budget: Any) -> tuple:
    """Hash-verified audit; (audit, error) exactly one set."""
    if receipt not in (None, ""):
        try:
            rec = _parse(receipt, {})
        except (ValueError, TypeError):
            return None, _err("bad_input",
                              "receipt must be JSON object")
        if not isinstance(rec, dict):
            return None, _err("bad_input",
                              "receipt must be an object")
        verdict = audit_verify(rec)
        if not verdict.get("ok") or not verdict.get("valid"):
            codes = verdict.get("critical") or [
                verdict.get("error_kind", "invalid")]
            return None, _err(
                "refused",
                "audit receipt failed verification, delivery "
                f"refused: {sorted(codes)}; unkeyed hash is "
                "consistency, not authenticity")
        return rec, None
    audit = audit_scene(scene, policy=policy, previous=previous,
                        triangle_budget=triangle_budget)
    if not audit.get("ok"):
        return None, audit
    return audit, None


def _previous_delivery_snapshot(previous: Any) -> tuple:
    """Hash-verified previous delivery; (snap, error)."""
    if previous in (None, ""):
        return None, None
    try:
        rec = _parse(previous, {})
    except (ValueError, TypeError):
        return None, _err(
            "bad_input", "previous_delivery must be JSON object")
    if not isinstance(rec, dict) \
            or rec.get("kind") != "audit_delivery" \
            or "receipt_hash" not in rec \
            or not isinstance(rec.get("dedupe_key"), str):
        return None, _err(
            "bad_input",
            "previous_delivery must be an audit_delivery "
            "receipt with receipt_hash and dedupe_key")
    if _secret_bearing(rec):
        return None, _err(
            "refused",
            "secret-bearing previous_delivery refused, "
            "not echoed")
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix"):
        if field in rec and not isinstance(rec[field], bool):
            return None, _err(
                "refused",
                f"previous_delivery {field} must be strict bool")
    if rec.get("live") or rec.get("observation") \
            or rec.get("rendered") or rec.get("ack_is_fix") \
            or rec.get("fixture_counts_as_live"):
        return None, _err(
            "refused",
            "previous_delivery claimed live/rendered or "
            "ack-as-fix; an ack is never a fix")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        return None, _err(
            "refused",
            "previous_delivery receipt_hash mismatch; "
            "unkeyed hash is consistency, not authenticity")
    return {"receipt_hash": rec["receipt_hash"],
            "dedupe_key": rec["dedupe_key"],
            "status": rec.get("status")}, None


def audit_delivery(receipt: Any = None, scene: Any = None,
                   policy: Any = None, previous: Any = None,
                   triangle_budget: Any = None,
                   envelope: Any = None,
                   previous_delivery: Any = None,
                   sender: Any = None) -> dict[str, Any]:
    """Audit-delivery: injected sender only, ack is not a fix."""
    sealed, error = _seal_envelope(envelope)
    if error:
        return error
    audit, error = _audit_for_delivery(
        receipt, scene, policy, previous, triangle_budget)
    if error:
        return error
    assert audit is not None and sealed is not None
    snapshot, error = _previous_delivery_snapshot(
        previous_delivery)
    if error:
        return error
    if sender is not None and not callable(sender):
        return _err("bad_input",
                    "sender must be a host-injected callable; "
                    "it is never accepted over HTTP or the "
                    "registry tool surface")
    dedupe_key = _hash({
        "audit_receipt_hash": audit["receipt_hash"],
        "recipients_masked": sealed["recipients_masked"],
        "recipient_fingerprints":
            sealed["recipient_fingerprints"],
        "channel": sealed["channel"],
        "min_severity": sealed["min_severity"]})
    message = _delivery_message(audit, sealed)
    outcome: dict[str, Any] = {
        "sender_called": False, "sender_accepted": False,
        "acknowledged": False, "ack_malformed": False,
        "message_id": None, "sender_claims_rejected": [],
        "sender_error_kind": None}
    duplicate = bool(snapshot
                     and snapshot["dedupe_key"] == dedupe_key)
    if duplicate:
        status = "duplicate_suppressed"
    elif audit.get("fixture") and not sealed["allow_fixture"]:
        status = "blocked_fixture_not_live"
    elif sealed["dry_run"]:
        status = "dry_run"
    elif sender is None:
        status = "sealed_no_sender"
    else:
        payload = {
            "channel": sealed["channel"],
            "recipients_masked": sealed["recipients_masked"],
            "recipient_fingerprints":
                sealed["recipient_fingerprints"],
            "subject": message["subject"],
            "body": message["body"],
            "dedupe_key": dedupe_key,
            "audit_receipt_hash": audit["receipt_hash"],
            "verdict": audit.get("verdict"),
            "fixture": bool(audit.get("fixture")),
            "live": False, "rendered": False,
            "ack_is_fix": False}
        outcome["sender_called"] = True
        try:
            result = sender(payload)
        except Exception as exc:  # kind only, never echo text
            outcome["sender_error_kind"] = type(exc).__name__
            status = "sender_error"
        else:
            status = _sender_outcome(result, outcome,
                                     sealed["require_ack"])
    external_send = bool(outcome["sender_called"]
                         and outcome["sender_accepted"])
    unresolved = len(audit.get("findings", []))
    body = {
        "kind": "audit_delivery",
        "scene_name": audit.get("scene_name"),
        "scene_hash": audit.get("scene_hash"),
        "simulation": True, "observation": False,
        "live": False, "fixture": bool(audit.get("fixture")),
        "fixture_counts_as_live": False,
        "verdict": audit.get("verdict"),
        "finding_counts": audit.get("finding_counts"),
        "audit_receipt_hash": audit["receipt_hash"],
        "audit": audit, "envelope": sealed,
        "dedupe_key": dedupe_key,
        "duplicate_of": snapshot["receipt_hash"]
        if duplicate else None,
        "message": message, "status": status,
        "status_vocabulary": list(_DELIVERY_STATUSES),
        "sender_outcome": outcome,
        "external_send": external_send,
        "persisted": False, "rendered": False,
        "ack_is_fix": False,
        "findings_resolved_by_delivery": 0,
        "unresolved_finding_count": unresolved,
        "hash_kind": "unkeyed_sha256_consistency_"
                     "not_authenticity",
        "note": "delivery only via a host-injected sender; "
                "recipients masked, ack is not a fix, "
                "fixture stays fixture, nothing persisted",
    }
    body["receipt_hash"] = _hash(body)
    return {"ok": True, "action": "audit_delivery", **body}


def _sender_outcome(result: Any, outcome: dict,
                    require_ack: bool) -> str:
    """Fold a sender return into outcome; return the status."""
    if isinstance(result, bool):
        outcome["sender_accepted"] = result
    elif isinstance(result, dict):
        if _secret_bearing(result):
            outcome["sender_claims_rejected"].append(
                "secret_bearing_sender_result")
            return "sender_rejected"
        accepted = result.get("accepted", True)
        if not isinstance(accepted, bool):
            outcome["sender_claims_rejected"].append(
                "non_bool_accepted")
            accepted = False
        outcome["sender_accepted"] = accepted
        for field in ("acknowledged", "ack"):
            if field in result:
                if not isinstance(result[field], bool):
                    outcome["ack_malformed"] = True
                    outcome["sender_claims_rejected"].append(
                        f"non_bool_{field}")
                elif result[field]:
                    outcome["acknowledged"] = True
        message_id = result.get("message_id")
        if message_id is not None:
            if isinstance(message_id, str) \
                    and len(message_id) <= 200:
                outcome["message_id"] = message_id
            else:
                outcome["sender_claims_rejected"].append(
                    "malformed_message_id")
        for field in ("fixed", "live", "rendered",
                      "observation", "ack_is_fix"):
            if result.get(field):
                outcome["sender_claims_rejected"].append(
                    f"sender_claimed_{field}")
    else:
        outcome["sender_claims_rejected"].append(
            "malformed_sender_result")
    outcome["sender_claims_rejected"] = sorted(
        set(outcome["sender_claims_rejected"]))
    if not outcome["sender_accepted"]:
        outcome["acknowledged"] = False
        return "sender_rejected"
    if outcome["acknowledged"]:
        return "sent_acknowledged"
    if require_ack or outcome["ack_malformed"]:
        return "sent_unacknowledged"
    return "sent"


def audit_delivery_verify(receipt: Any = None) -> dict[str, Any]:
    """Delivery-verify: re-derive message/dedupe/status rules."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err(
            "bad_input",
            "audit_delivery receipt with receipt_hash required")
    if _secret_bearing(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical: list[str] = []
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix"):
        if field in rec and not isinstance(rec[field], bool):
            critical.append(f"non_bool_{field}")
    if rec.get("live"):
        critical.append("simulation_claimed_live")
    if rec.get("observation"):
        critical.append("simulation_claimed_observation")
    if rec.get("rendered"):
        critical.append("delivery_claimed_rendered")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("ack_is_fix"):
        critical.append("ack_claimed_as_fix")
    if rec.get("persisted"):
        critical.append("delivery_claimed_persisted")
    if rec.get("kind") != "audit_delivery":
        critical.append("not_an_audit_delivery_receipt")
    if rec.get("status") not in _DELIVERY_STATUSES:
        critical.append("unknown_delivery_status")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    audit = rec.get("audit")
    sealed = rec.get("envelope")
    outcome = rec.get("sender_outcome")
    if not isinstance(audit, dict) \
            or not isinstance(sealed, dict) \
            or not isinstance(outcome, dict):
        critical.append("underivable_embedded_audit_or_envelope")
    else:
        verdict = audit_verify(audit)
        if not verdict.get("valid"):
            critical.append("embedded_audit_invalid")
        if audit.get("receipt_hash") \
                != rec.get("audit_receipt_hash"):
            critical.append("audit_receipt_hash_mismatch")
        if bool(audit.get("fixture")) != bool(rec.get("fixture")):
            critical.append("fixture_mismatch")
        if audit.get("verdict") != rec.get("verdict"):
            critical.append("verdict_mismatch")
        for field in ("dry_run", "allow_fixture", "require_ack"):
            if not isinstance(sealed.get(field), bool):
                critical.append(f"non_bool_envelope_{field}")
        if sealed.get("channel") not in _DELIVERY_CHANNELS:
            critical.append("unknown_channel")
        if sealed.get("min_severity") not in _SEVERITY_RANK:
            critical.append("unknown_min_severity")
        masked = sealed.get("recipients_masked")
        prints = sealed.get("recipient_fingerprints")
        if not isinstance(masked, list) \
                or masked != sorted(set(masked)) \
                or not isinstance(prints, list) \
                or len(prints) != len(masked or []) \
                or sealed.get("recipient_count") != len(masked):
            critical.append("recipients_not_masked_deduped")
        else:
            derived_key = _hash({
                "audit_receipt_hash":
                    rec.get("audit_receipt_hash"),
                "recipients_masked": masked,
                "recipient_fingerprints": prints,
                "channel": sealed.get("channel"),
                "min_severity": sealed.get("min_severity")})
            if derived_key != rec.get("dedupe_key"):
                critical.append("dedupe_key_mismatch")
        if _delivery_message(audit, sealed) != rec.get("message"):
            critical.append("message_mismatch")
        unresolved = len(audit.get("findings", []))
        if rec.get("unresolved_finding_count") != unresolved \
                or rec.get("findings_resolved_by_delivery") != 0:
            critical.append("ack_resolved_findings_claim")
        critical += _delivery_status_critical(rec, sealed,
                                              outcome)
    return {"ok": True, "action": "audit_delivery_verify",
            "valid": not critical,
            "critical": sorted(set(critical)),
            "live": False, "fixture": False,
            "observation": False, "simulation": True,
            "rendered": False, "ack_is_fix": False,
            "sender_outcome_caller_reported": True,
            "hash_kind": "unkeyed_sha256_consistency_"
                         "not_authenticity"}


def _delivery_status_critical(rec: dict, sealed: dict,
                              outcome: dict) -> list[str]:
    critical: list[str] = []
    for field in ("sender_called", "sender_accepted",
                  "acknowledged", "ack_malformed"):
        if not isinstance(outcome.get(field), bool):
            critical.append(f"non_bool_sender_{field}")
    called = outcome.get("sender_called") is True
    accepted = outcome.get("sender_accepted") is True
    acked = outcome.get("acknowledged") is True
    status = rec.get("status")
    if bool(rec.get("external_send")) != (called and accepted):
        critical.append("external_send_mismatch")
    if acked and not (called and accepted):
        critical.append("ack_without_accepted_send")
    if rec.get("duplicate_of"):
        expected = {"duplicate_suppressed"}
        if called:
            critical.append("duplicate_still_sent")
    elif rec.get("fixture") \
            and sealed.get("allow_fixture") is not True:
        expected = {"blocked_fixture_not_live"}
        if called:
            critical.append("fixture_sent_without_allowance")
    elif sealed.get("dry_run") is True:
        expected = {"dry_run"}
        if called:
            critical.append("dry_run_still_sent")
    elif not called:
        expected = {"sealed_no_sender"}
    elif not accepted:
        expected = {"sender_rejected", "sender_error"}
    elif acked:
        expected = {"sent_acknowledged"}
    elif sealed.get("require_ack") is True \
            or outcome.get("ack_malformed") is True:
        expected = {"sent_unacknowledged"}
    else:
        expected = {"sent", "sent_unacknowledged"}
    if status not in expected:
        critical.append("status_mismatch")
    return critical


# --- Scene audit-watch successor (stacked on audit delivery) ---
# Watch is longitudinal, delivery is transport, audit is one
# snapshot: watch compares a hash-verified current audit (and an
# optional hash-verified delivery of that same audit) against a
# caller-owned previous watch receipt at a caller tick, and seals
# drift / escalation / staleness. It sends, schedules, persists
# and fixes nothing: an ack never suppresses escalation while
# errors persist, a finding absent from a later audit is only
# "cleared_in_audit" (watch resolved nothing), fixture stays
# fixture, and the tick is caller arithmetic, not observation.

_WATCH_EVENTS = ("baseline", "no_change", "scene_changed",
                 "verdict_improved", "verdict_worsened",
                 "new_error_finding", "new_finding",
                 "finding_cleared_in_audit",
                 "unresolved_error_persisting",
                 "delivery_status_changed", "delivery_regressed",
                 "delivery_acknowledged_errors_persist",
                 "stale_gap", "fixture_persisting")
_WATCH_STATUSES = ("baseline", "steady", "improved", "attention",
                   "escalation_required", "stale", "fixture_only")
_WATCH_POLICY_KEYS = ("escalate_on_new_error",
                      "escalate_on_verdict_worsen",
                      "require_delivery", "require_delivery_ack",
                      "allow_fixture", "stale_after_ticks",
                      "max_unresolved_errors")
_VERDICT_RANK = {"pass": 0, "warn": 1, "fail": 2}
_SENT_STATUSES = ("sent", "sent_acknowledged",
                  "sent_unacknowledged")
MAX_TICK = 10 ** 12


def _seal_watch_policy(policy: Any) -> tuple:
    """Strict watch-policy seal; (policy, error) exactly one set."""
    try:
        raw = _parse(policy, {})
    except (ValueError, TypeError):
        return None, _err("bad_input",
                          "watch_policy must be JSON object")
    if not isinstance(raw, dict):
        return None, _err("bad_input",
                          "watch_policy must be an object")
    if _secret_bearing(raw):
        return None, _err(
            "refused",
            "secret-bearing watch_policy refused, not echoed")
    unknown = sorted(set(raw) - set(_WATCH_POLICY_KEYS))
    if unknown:
        return None, _err("bad_input",
                          f"unknown watch_policy keys: {unknown}")
    sealed: dict[str, Any] = {
        "escalate_on_new_error": True,
        "escalate_on_verdict_worsen": True,
        "require_delivery": False,
        "require_delivery_ack": False,
        "allow_fixture": False,
        "stale_after_ticks": 10,
        "max_unresolved_errors": None}
    for key in _WATCH_POLICY_KEYS[:5]:
        if key in raw:
            if not isinstance(raw[key], bool):
                return None, _err(
                    "bad_input",
                    f"watch_policy {key} must be strict bool, "
                    "not a truthy stand-in")
            sealed[key] = raw[key]
    if raw.get("stale_after_ticks") is not None:
        value = raw["stale_after_ticks"]
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= MAX_TICK:
            return None, _err(
                "bad_input",
                "watch_policy stale_after_ticks must be "
                "int in 1..10^12")
        sealed["stale_after_ticks"] = value
    if raw.get("max_unresolved_errors") is not None:
        value = raw["max_unresolved_errors"]
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0:
            return None, _err(
                "bad_input",
                "watch_policy max_unresolved_errors must be "
                "int >= 0 or null")
        sealed["max_unresolved_errors"] = value
    return sealed, None


def _parse_tick(tick: Any, previous: dict | None) -> tuple:
    """Caller tick; (tick, source, error). Never a wall clock."""
    if tick in (None, ""):
        if previous is None:
            return 0, "derived_baseline", None
        return previous["tick"] + 1, "derived_next", None
    value = tick
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= MAX_TICK:
        return None, None, _err(
            "bad_input", "tick must be int in 0..10^12")
    if previous is not None and value <= previous["tick"]:
        return None, None, _err(
            "refused",
            "tick must strictly increase over previous_watch; "
            "a watch chain never runs backwards")
    return value, "caller", None


def _finding_keys(findings: Any) -> list:
    return sorted([f["code"], f["severity"], f["detail"]]
                  for f in findings)


def _previous_watch_snapshot(previous: Any) -> tuple:
    """Hash-verified previous watch; (snapshot, error)."""
    if previous in (None, ""):
        return None, None
    try:
        rec = _parse(previous, {})
    except (ValueError, TypeError):
        return None, _err("bad_input",
                          "previous_watch must be JSON object")
    if not isinstance(rec, dict) \
            or rec.get("kind") != "audit_watch" \
            or "receipt_hash" not in rec:
        return None, _err(
            "bad_input",
            "previous_watch must be an audit_watch receipt "
            "with receipt_hash")
    if _secret_bearing(rec):
        return None, _err(
            "refused",
            "secret-bearing previous_watch refused, not echoed")
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix",
                  "watch_is_fix", "escalation_required",
                  "attention_required"):
        if field in rec and not isinstance(rec[field], bool):
            return None, _err(
                "refused",
                f"previous_watch {field} must be strict bool")
    if rec.get("live") or rec.get("observation") \
            or rec.get("rendered") or rec.get("ack_is_fix") \
            or rec.get("watch_is_fix") \
            or rec.get("external_send") \
            or rec.get("fixture_counts_as_live"):
        return None, _err(
            "refused",
            "previous_watch claimed live/rendered/sent or "
            "ack/watch-as-fix; watch is simulation and "
            "resolves nothing")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        return None, _err(
            "refused",
            "previous_watch receipt_hash mismatch; unkeyed "
            "hash is consistency, not authenticity")
    tick = rec.get("tick")
    keys = rec.get("finding_keys")
    if isinstance(tick, bool) or not isinstance(tick, int) \
            or rec.get("verdict") not in _VERDICT_RANK \
            or rec.get("status") not in _WATCH_STATUSES \
            or not isinstance(keys, list) or any(
                not isinstance(k, list) or len(k) != 3
                or k[0] not in _AUDIT_FINDING_CODES
                or k[1] not in ("error", "warning", "info")
                or not isinstance(k[2], str) for k in keys):
        return None, _err("bad_input",
                          "previous_watch snapshot malformed")
    return {"receipt_hash": rec["receipt_hash"], "tick": tick,
            "scene_hash": rec.get("scene_hash"),
            "verdict": rec["verdict"], "status": rec["status"],
            "finding_keys": sorted(keys),
            "fixture": bool(rec.get("fixture")),
            "delivery_status": rec.get("delivery_status")}, None


def _delivery_for_watch(delivery: Any, audit: dict) -> tuple:
    """Verified delivery of this audit; (delivery|None, error)."""
    if delivery in (None, ""):
        return None, None
    try:
        rec = _parse(delivery, {})
    except (ValueError, TypeError):
        return None, _err("bad_input",
                          "delivery must be JSON object")
    if not isinstance(rec, dict):
        return None, _err("bad_input", "delivery must be object")
    if _secret_bearing(rec):
        return None, _err(
            "refused",
            "secret-bearing delivery refused, not echoed")
    verdict = audit_delivery_verify(rec)
    if not verdict.get("ok") or not verdict.get("valid"):
        codes = verdict.get("critical") or [
            verdict.get("error_kind", "invalid")]
        return None, _err(
            "refused",
            "delivery receipt failed verification, watch "
            f"refused: {sorted(codes)}")
    if rec.get("audit_receipt_hash") != audit.get("receipt_hash"):
        return None, _err(
            "refused",
            "delivery is for a different audit receipt; "
            "watch refuses to pair mismatched evidence")
    return rec, None


def _watch_core(audit: dict, delivery: dict | None,
                policy: dict, tick: int, tick_source: str,
                previous: dict | None) -> dict[str, Any]:
    findings = audit.get("findings", [])
    keys = _finding_keys(findings)
    counts = audit.get("finding_counts", {})
    errors = counts.get("error", 0)
    verdict = audit.get("verdict")
    fixture = bool(audit.get("fixture"))
    delivery_status = delivery.get("status") if delivery else None
    acked = delivery_status == "sent_acknowledged"
    events: list[dict[str, str]] = []
    escalation: list[str] = []
    attention: list[str] = []

    def event(name: str, detail: str = "") -> None:
        entry = {"event": name}
        if detail:
            entry["detail"] = detail[:400]
        if entry not in events:
            events.append(entry)

    gap = None
    if previous is None:
        event("baseline")
    else:
        gap = tick - previous["tick"]
        if gap > policy["stale_after_ticks"]:
            event("stale_gap",
                  f"tick gap {gap} > "
                  f"{policy['stale_after_ticks']}")
            attention.append("stale_gap")
        if previous.get("scene_hash") != audit.get("scene_hash"):
            event("scene_changed")
        before = {tuple(k) for k in previous["finding_keys"]}
        after = {tuple(k) for k in keys}
        for code, severity, detail in sorted(after - before):
            if severity == "error":
                event("new_error_finding", f"{code}: {detail}")
                if policy["escalate_on_new_error"]:
                    escalation.append("new_error_finding")
                else:
                    attention.append("new_error_finding")
            else:
                event("new_finding", f"{code}: {detail}")
                attention.append("new_finding")
        for code, severity, detail in sorted(before - after):
            event("finding_cleared_in_audit",
                  f"{code}: {detail}")
        persisting = sorted(
            k for k in (before & after) if k[1] == "error")
        if persisting:
            event("unresolved_error_persisting",
                  ",".join(sorted({k[0] for k in persisting})))
            attention.append("unresolved_error_persisting")
        rank_delta = (_VERDICT_RANK.get(verdict, 0)
                      - _VERDICT_RANK[previous["verdict"]])
        if rank_delta > 0:
            event("verdict_worsened",
                  f"{previous['verdict']}->{verdict}")
            if policy["escalate_on_verdict_worsen"]:
                escalation.append("verdict_worsened")
            else:
                attention.append("verdict_worsened")
        elif rank_delta < 0:
            event("verdict_improved",
                  f"{previous['verdict']}->{verdict}")
        if previous.get("delivery_status") != delivery_status:
            event("delivery_status_changed",
                  f"{previous.get('delivery_status')}"
                  f"->{delivery_status}")
            if previous.get("delivery_status") in _SENT_STATUSES \
                    and delivery_status not in _SENT_STATUSES:
                event("delivery_regressed")
                attention.append("delivery_regressed")
        if fixture and previous.get("fixture"):
            event("fixture_persisting")
    if acked and errors:
        # An ack records receipt; it never clears escalation.
        event("delivery_acknowledged_errors_persist")
        attention.append("ack_is_not_a_fix")
    if policy["max_unresolved_errors"] is not None \
            and errors > policy["max_unresolved_errors"]:
        escalation.append("unresolved_errors_over_limit")
    if policy["require_delivery"] \
            and delivery_status not in _SENT_STATUSES:
        escalation.append("delivery_not_sent")
    if policy["require_delivery_ack"] and not acked:
        escalation.append("delivery_not_acknowledged")
    if fixture and not policy["allow_fixture"]:
        attention.append("fixture_not_live")
    if not events or {e["event"] for e in events} == {
            "fixture_persisting"}:
        event("no_change")
    escalation = sorted(set(escalation))
    attention = sorted(set(attention))
    stale = any(e["event"] == "stale_gap" for e in events)
    improved = any(e["event"] in ("verdict_improved",
                                  "finding_cleared_in_audit")
                   for e in events)
    worsened = any(e["event"] in ("verdict_worsened",
                                  "new_error_finding",
                                  "delivery_regressed")
                   for e in events)
    if escalation:
        status = "escalation_required"
    elif stale:
        status = "stale"
    elif fixture and not policy["allow_fixture"]:
        status = "fixture_only"
    elif previous is None:
        status = "baseline"
    elif worsened or attention:
        status = "attention"
    elif improved:
        status = "improved"
    else:
        status = "steady"
    return {
        "kind": "audit_watch",
        "scene_name": audit.get("scene_name"),
        "scene_hash": audit.get("scene_hash"),
        "simulation": True, "observation": False,
        "live": False, "fixture": fixture,
        "fixture_counts_as_live": False,
        "tick": tick, "tick_source": tick_source,
        "tick_is_wall_clock": False,
        "previous_tick": previous["tick"] if previous else None,
        "tick_gap": gap,
        "verdict": verdict, "finding_counts": counts,
        "finding_keys": keys,
        "unresolved_finding_count": len(findings),
        "unresolved_error_count": errors,
        "audit_receipt_hash": audit.get("receipt_hash"),
        "audit": audit, "delivery": delivery,
        "delivery_status": delivery_status,
        "delivery_external_send": bool(
            delivery and delivery.get("external_send")),
        "delivery_outcome_caller_reported": delivery is not None,
        "watch_policy": policy,
        "watch_policy_hash": _hash(policy),
        "previous_watch": previous,
        "previous_watch_receipt_hash": (previous or {}).get(
            "receipt_hash"),
        "events": events,
        "event_vocabulary": list(_WATCH_EVENTS),
        "status": status,
        "status_vocabulary": list(_WATCH_STATUSES),
        "escalation_required": bool(escalation),
        "escalation_reasons": escalation,
        "attention_required": bool(
            escalation or attention or status in (
                "attention", "stale", "fixture_only")),
        "attention_reasons": attention,
        "external_send": False, "persisted": False,
        "rendered": False, "ack_is_fix": False,
        "watch_is_fix": False,
        "findings_resolved_by_watch": 0,
        "hash_kind": "unkeyed_sha256_consistency_"
                     "not_authenticity",
        "note": "receipt-only longitudinal watch over a "
                "declared spec; sends/schedules/persists/"
                "fixes nothing, ack is not a fix, a finding "
                "cleared in a later audit was resolved by "
                "watch in no case, fixture stays fixture, "
                "tick is caller arithmetic not observation",
    }


def audit_watch(receipt: Any = None, scene: Any = None,
                policy: Any = None, previous: Any = None,
                triangle_budget: Any = None,
                delivery: Any = None, watch_policy: Any = None,
                previous_watch: Any = None,
                tick: Any = None) -> dict[str, Any]:
    """Audit-watch: drift/escalation vs previous watch receipt."""
    sealed, error = _seal_watch_policy(watch_policy)
    if error:
        return error
    audit, error = _audit_for_delivery(
        receipt, scene, policy, previous, triangle_budget)
    if error:
        return error
    assert audit is not None and sealed is not None
    delivered, error = _delivery_for_watch(delivery, audit)
    if error:
        return error
    snapshot, error = _previous_watch_snapshot(previous_watch)
    if error:
        return error
    tick_value, tick_source, error = _parse_tick(tick, snapshot)
    if error:
        return error
    body = _watch_core(audit, delivered, sealed, tick_value,
                       tick_source, snapshot)
    body["receipt_hash"] = _hash(body)
    return {"ok": True, "action": "audit_watch", **body}


def audit_watch_verify(receipt: Any = None) -> dict[str, Any]:
    """Watch-verify: re-derive drift/escalation; forgery fails."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input",
                    "audit_watch receipt with receipt_hash "
                    "required")
    if _secret_bearing(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical: list[str] = []
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix",
                  "watch_is_fix", "escalation_required",
                  "attention_required", "tick_is_wall_clock",
                  "delivery_external_send"):
        if field in rec and not isinstance(rec[field], bool):
            critical.append(f"non_bool_{field}")
    if rec.get("live"):
        critical.append("simulation_claimed_live")
    if rec.get("observation"):
        critical.append("simulation_claimed_observation")
    if rec.get("rendered"):
        critical.append("watch_claimed_rendered")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("ack_is_fix"):
        critical.append("ack_claimed_as_fix")
    if rec.get("watch_is_fix"):
        critical.append("watch_claimed_as_fix")
    if rec.get("external_send"):
        critical.append("watch_claimed_external_send")
    if rec.get("persisted"):
        critical.append("watch_claimed_persisted")
    if rec.get("tick_is_wall_clock"):
        critical.append("tick_claimed_wall_clock_observation")
    if rec.get("kind") != "audit_watch":
        critical.append("not_an_audit_watch_receipt")
    if rec.get("status") not in _WATCH_STATUSES:
        critical.append("unknown_watch_status")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    audit = rec.get("audit")
    sealed, policy_error = _seal_watch_policy(
        rec.get("watch_policy"))
    previous = rec.get("previous_watch")
    if previous is not None and (
            not isinstance(previous, dict)
            or not isinstance(previous.get("finding_keys"), list)
            or isinstance(previous.get("tick"), bool)
            or not isinstance(previous.get("tick"), int)
            or previous.get("verdict") not in _VERDICT_RANK):
        critical.append("previous_watch_snapshot_malformed")
        previous = None
    if not isinstance(audit, dict) or policy_error:
        critical.append("underivable_embedded_audit_or_policy")
    else:
        if not audit_verify(audit).get("valid"):
            critical.append("embedded_audit_invalid")
        delivered, delivery_error = _delivery_for_watch(
            rec.get("delivery"), audit)
        if delivery_error:
            critical.append("embedded_delivery_invalid")
            delivered = None
        tick = rec.get("tick")
        if isinstance(tick, bool) or not isinstance(tick, int):
            critical.append("tick_malformed")
        else:
            derived = _watch_core(
                audit, delivered, sealed, tick,
                rec.get("tick_source"), previous)
            for field in ("scene_hash", "fixture", "tick_gap",
                          "previous_tick", "verdict",
                          "finding_counts", "finding_keys",
                          "unresolved_finding_count",
                          "unresolved_error_count",
                          "audit_receipt_hash",
                          "delivery_status",
                          "delivery_external_send",
                          "watch_policy_hash",
                          "previous_watch_receipt_hash",
                          "events", "status",
                          "escalation_required",
                          "escalation_reasons",
                          "attention_required",
                          "attention_reasons",
                          "findings_resolved_by_watch"):
                if derived[field] != rec.get(field):
                    critical.append(f"{field}_mismatch")
    return {"ok": True, "action": "audit_watch_verify",
            "valid": not critical,
            "critical": sorted(set(critical)),
            "live": False, "fixture": False,
            "observation": False, "simulation": True,
            "rendered": False, "ack_is_fix": False,
            "watch_is_fix": False,
            "delivery_outcome_caller_reported": True,
            "hash_kind": "unkeyed_sha256_consistency_"
                         "not_authenticity"}



# --- Scene audit-watch-delivery successor (stacked on watch) ---
# Watch seals longitudinal escalation but sends nothing; this layer
# transports a hash-verified watch receipt (status/events/reasons,
# not just audit findings) through the same sealed envelope and
# host-injected sender discipline as audit delivery. Threshold
# suppression, duplicate suppression and acknowledgement are all
# transport outcomes only: none clears escalation, resolves a
# finding, or turns simulation/fixture into observation/live.

_WATCH_DELIVERY_STATUSES = _DELIVERY_STATUSES + (
    "suppressed_below_threshold",)
_WATCH_DELIVER_ON = ("escalation_only",
                     "attention_or_escalation", "always")
_WATCH_DELIVERY_POLICY_KEYS = ("deliver_on", "include_events",
                               "max_events")
MAX_WATCH_EVENTS = 50


def _seal_watch_delivery_policy(policy: Any) -> tuple:
    """Strict watch-delivery policy; (policy, error) one set."""
    try:
        raw = _parse(policy, {})
    except (ValueError, TypeError):
        return None, _err(
            "bad_input",
            "watch_delivery_policy must be JSON object")
    if not isinstance(raw, dict):
        return None, _err(
            "bad_input", "watch_delivery_policy must be object")
    if _secret_bearing(raw):
        return None, _err(
            "refused", "secret-bearing watch_delivery_policy "
            "refused, not echoed")
    unknown = sorted(set(raw) - set(_WATCH_DELIVERY_POLICY_KEYS))
    if unknown:
        return None, _err(
            "bad_input",
            f"unknown watch_delivery_policy keys: {unknown}")
    sealed: dict[str, Any] = {
        "deliver_on": "attention_or_escalation",
        "include_events": True, "max_events": 20}
    if raw.get("deliver_on", sealed["deliver_on"]) \
            not in _WATCH_DELIVER_ON:
        return None, _err(
            "bad_input", "watch_delivery_policy deliver_on "
            f"must be {'|'.join(_WATCH_DELIVER_ON)}")
    sealed["deliver_on"] = raw.get(
        "deliver_on", sealed["deliver_on"])
    if "include_events" in raw:
        if not isinstance(raw["include_events"], bool):
            return None, _err(
                "bad_input", "watch_delivery_policy "
                "include_events must be strict bool, not a "
                "truthy stand-in")
        sealed["include_events"] = raw["include_events"]
    if raw.get("max_events") is not None:
        value = raw["max_events"]
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= MAX_WATCH_EVENTS:
            return None, _err(
                "bad_input", "watch_delivery_policy max_events "
                f"must be int in 1..{MAX_WATCH_EVENTS}")
        sealed["max_events"] = value
    return sealed, None


def _watch_meets_threshold(watch: dict, policy: dict) -> bool:
    if policy["deliver_on"] == "always":
        return True
    if watch.get("escalation_required") is True:
        return True
    if policy["deliver_on"] == "escalation_only":
        return False
    return bool(watch.get("attention_required") is True
                or watch.get("status") in (
                    "attention", "stale", "fixture_only",
                    "escalation_required"))


def _watch_delivery_message(watch: dict, sealed: dict,
                            policy: dict) -> dict:
    counts = watch.get("finding_counts", {})
    subject = (f"[scene audit watch] {watch.get('scene_name')} "
               f"status={watch.get('status')} "
               f"tick={watch.get('tick')} "
               f"verdict={watch.get('verdict')} "
               f"errors={counts.get('error', 0)} "
               f"escalation={watch.get('escalation_required')}")
    lines = [subject,
             f"scene_hash={watch.get('scene_hash')}",
             f"watch_receipt_hash={watch.get('receipt_hash')}",
             f"audit_receipt_hash="
             f"{watch.get('audit_receipt_hash')}",
             "escalation_reasons="
             + ",".join(watch.get("escalation_reasons", [])),
             "attention_reasons="
             + ",".join(watch.get("attention_reasons", [])),
             f"fixture={watch.get('fixture')} live=False "
             "rendered=False simulation=True "
             "tick_is_wall_clock=False",
             "acknowledgement, suppression and delivery are "
             "not a fix; escalation is not cleared and no "
             "findings are resolved by delivery"]
    events = watch.get("events", []) \
        if policy["include_events"] else []
    shown = events[:policy["max_events"]]
    lines += [f"- {e.get('event')}"
              + (f": {e['detail']}" if e.get("detail") else "")
              for e in shown]
    if len(events) > len(shown):
        lines.append(f"- ... {len(events) - len(shown)} more "
                     "events truncated")
    body = "\n".join(lines)
    return {"subject": subject, "body": body,
            "events_included": len(shown),
            "events_truncated": len(events) - len(shown),
            "message_hash": _hash({"subject": subject,
                                   "body": body})}


def _watch_for_delivery(watch: Any, receipt: Any, scene: Any,
                        policy: Any, previous: Any,
                        triangle_budget: Any, delivery: Any,
                        watch_policy: Any, previous_watch: Any,
                        tick: Any) -> tuple:
    """Hash-verified watch; (watch, error) exactly one set."""
    if watch not in (None, ""):
        try:
            rec = _parse(watch, {})
        except (ValueError, TypeError):
            return None, _err("bad_input",
                              "watch must be JSON object")
        if not isinstance(rec, dict):
            return None, _err("bad_input",
                              "watch must be an object")
        verdict = audit_watch_verify(rec)
        if not verdict.get("ok") or not verdict.get("valid"):
            codes = verdict.get("critical") or [
                verdict.get("error_kind", "invalid")]
            return None, _err(
                "refused", "watch receipt failed verification, "
                f"delivery refused: {sorted(codes)}; unkeyed "
                "hash is consistency, not authenticity")
        return rec, None
    built = audit_watch(
        receipt=receipt, scene=scene, policy=policy,
        previous=previous, triangle_budget=triangle_budget,
        delivery=delivery, watch_policy=watch_policy,
        previous_watch=previous_watch, tick=tick)
    if not built.get("ok"):
        return None, built
    return built, None


def _previous_watch_delivery_snapshot(previous: Any) -> tuple:
    """Hash-verified previous watch delivery; (snap, error)."""
    if previous in (None, ""):
        return None, None
    try:
        rec = _parse(previous, {})
    except (ValueError, TypeError):
        return None, _err(
            "bad_input",
            "previous_watch_delivery must be JSON object")
    if not isinstance(rec, dict) \
            or rec.get("kind") != "audit_watch_delivery" \
            or "receipt_hash" not in rec \
            or not isinstance(rec.get("dedupe_key"), str):
        return None, _err(
            "bad_input", "previous_watch_delivery must be an "
            "audit_watch_delivery receipt with receipt_hash "
            "and dedupe_key")
    if _secret_bearing(rec):
        return None, _err(
            "refused", "secret-bearing previous_watch_delivery "
            "refused, not echoed")
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix",
                  "escalation_cleared_by_delivery",
                  "suppression_is_fix"):
        if field in rec and not isinstance(rec[field], bool):
            return None, _err(
                "refused", f"previous_watch_delivery {field} "
                "must be strict bool")
    if rec.get("live") or rec.get("observation") \
            or rec.get("rendered") or rec.get("ack_is_fix") \
            or rec.get("fixture_counts_as_live") \
            or rec.get("escalation_cleared_by_delivery") \
            or rec.get("suppression_is_fix"):
        return None, _err(
            "refused", "previous_watch_delivery claimed "
            "live/rendered or ack/suppression-as-fix; "
            "transport resolves nothing")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        return None, _err(
            "refused", "previous_watch_delivery receipt_hash "
            "mismatch; unkeyed hash is consistency, not "
            "authenticity")
    return {"receipt_hash": rec["receipt_hash"],
            "dedupe_key": rec["dedupe_key"],
            "status": rec.get("status")}, None


def _watch_delivery_dedupe(watch: dict, sealed: dict,
                           policy: dict) -> str:
    return _hash({
        "watch_receipt_hash": watch.get("receipt_hash"),
        "recipients_masked": sealed.get("recipients_masked"),
        "recipient_fingerprints":
            sealed.get("recipient_fingerprints"),
        "channel": sealed.get("channel"),
        "min_severity": sealed.get("min_severity"),
        "deliver_on": policy.get("deliver_on")})


def audit_watch_delivery(
        watch: Any = None, receipt: Any = None,
        scene: Any = None, policy: Any = None,
        previous: Any = None, triangle_budget: Any = None,
        delivery: Any = None, watch_policy: Any = None,
        previous_watch: Any = None, tick: Any = None,
        envelope: Any = None, watch_delivery_policy: Any = None,
        previous_watch_delivery: Any = None,
        sender: Any = None) -> dict[str, Any]:
    """Watch-delivery: injected sender only, ack is not a fix."""
    sealed, error = _seal_envelope(envelope)
    if error:
        return error
    wd_policy, error = _seal_watch_delivery_policy(
        watch_delivery_policy)
    if error:
        return error
    verified, error = _watch_for_delivery(
        watch, receipt, scene, policy, previous,
        triangle_budget, delivery, watch_policy,
        previous_watch, tick)
    if error:
        return error
    assert verified is not None and sealed is not None \
        and wd_policy is not None
    snapshot, error = _previous_watch_delivery_snapshot(
        previous_watch_delivery)
    if error:
        return error
    if sender is not None and not callable(sender):
        return _err("bad_input",
                    "sender must be a host-injected callable; "
                    "it is never accepted over HTTP or the "
                    "registry tool surface")
    dedupe_key = _watch_delivery_dedupe(
        verified, sealed, wd_policy)
    message = _watch_delivery_message(verified, sealed, wd_policy)
    meets = _watch_meets_threshold(verified, wd_policy)
    outcome: dict[str, Any] = {
        "sender_called": False, "sender_accepted": False,
        "acknowledged": False, "ack_malformed": False,
        "message_id": None, "sender_claims_rejected": [],
        "sender_error_kind": None}
    duplicate = bool(snapshot
                     and snapshot["dedupe_key"] == dedupe_key)
    if not meets:
        status = "suppressed_below_threshold"
    elif duplicate:
        status = "duplicate_suppressed"
    elif verified.get("fixture") and not sealed["allow_fixture"]:
        status = "blocked_fixture_not_live"
    elif sealed["dry_run"]:
        status = "dry_run"
    elif sender is None:
        status = "sealed_no_sender"
    else:
        payload = {
            "channel": sealed["channel"],
            "recipients_masked": sealed["recipients_masked"],
            "recipient_fingerprints":
                sealed["recipient_fingerprints"],
            "subject": message["subject"],
            "body": message["body"],
            "dedupe_key": dedupe_key,
            "watch_receipt_hash": verified["receipt_hash"],
            "audit_receipt_hash":
                verified.get("audit_receipt_hash"),
            "watch_status": verified.get("status"),
            "tick": verified.get("tick"),
            "escalation_required":
                bool(verified.get("escalation_required")),
            "escalation_reasons":
                verified.get("escalation_reasons", []),
            "fixture": bool(verified.get("fixture")),
            "live": False, "rendered": False,
            "ack_is_fix": False,
            "escalation_cleared_by_delivery": False}
        outcome["sender_called"] = True
        try:
            result = sender(payload)
        except Exception as exc:  # kind only, never echo text
            outcome["sender_error_kind"] = type(exc).__name__
            status = "sender_error"
        else:
            status = _sender_outcome(
                result, outcome, sealed["require_ack"])
    external_send = bool(outcome["sender_called"]
                         and outcome["sender_accepted"])
    body = {
        "kind": "audit_watch_delivery",
        "scene_name": verified.get("scene_name"),
        "scene_hash": verified.get("scene_hash"),
        "simulation": True, "observation": False,
        "live": False, "fixture": bool(verified.get("fixture")),
        "fixture_counts_as_live": False,
        "tick": verified.get("tick"),
        "tick_is_wall_clock": False,
        "watch_status": verified.get("status"),
        "verdict": verified.get("verdict"),
        "finding_counts": verified.get("finding_counts"),
        "escalation_required":
            bool(verified.get("escalation_required")),
        "escalation_reasons":
            verified.get("escalation_reasons", []),
        "attention_required":
            bool(verified.get("attention_required")),
        "attention_reasons":
            verified.get("attention_reasons", []),
        "meets_threshold": meets,
        "watch_receipt_hash": verified["receipt_hash"],
        "audit_receipt_hash":
            verified.get("audit_receipt_hash"),
        "watch": verified, "envelope": sealed,
        "watch_delivery_policy": wd_policy,
        "watch_delivery_policy_hash": _hash(wd_policy),
        "dedupe_key": dedupe_key,
        "duplicate_of": snapshot["receipt_hash"]
        if duplicate and meets else None,
        "message": message, "status": status,
        "status_vocabulary": list(_WATCH_DELIVERY_STATUSES),
        "sender_outcome": outcome,
        "external_send": external_send,
        "persisted": False, "rendered": False,
        "ack_is_fix": False, "suppression_is_fix": False,
        "escalation_cleared_by_delivery": False,
        "findings_resolved_by_delivery": 0,
        "unresolved_finding_count":
            verified.get("unresolved_finding_count"),
        "unresolved_error_count":
            verified.get("unresolved_error_count"),
        "hash_kind": "unkeyed_sha256_consistency_"
                     "not_authenticity",
        "note": "watch delivery only via a host-injected "
                "sender; recipients masked, ack/suppression/"
                "duplicate are not a fix, escalation stays "
                "as the watch sealed it, fixture stays "
                "fixture, nothing persisted",
    }
    body["receipt_hash"] = _hash(body)
    return {"ok": True, "action": "audit_watch_delivery", **body}


def audit_watch_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Watch-delivery-verify: re-derive threshold/status rules."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err(
            "bad_input", "audit_watch_delivery receipt with "
            "receipt_hash required")
    if _secret_bearing(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical: list[str] = []
    for field in ("live", "observation", "rendered", "fixture",
                  "fixture_counts_as_live", "simulation",
                  "external_send", "persisted", "ack_is_fix",
                  "suppression_is_fix",
                  "escalation_cleared_by_delivery",
                  "escalation_required", "attention_required",
                  "meets_threshold", "tick_is_wall_clock"):
        if field in rec and not isinstance(rec[field], bool):
            critical.append(f"non_bool_{field}")
    if rec.get("live"):
        critical.append("simulation_claimed_live")
    if rec.get("observation"):
        critical.append("simulation_claimed_observation")
    if rec.get("rendered"):
        critical.append("watch_delivery_claimed_rendered")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("ack_is_fix"):
        critical.append("ack_claimed_as_fix")
    if rec.get("suppression_is_fix"):
        critical.append("suppression_claimed_as_fix")
    if rec.get("escalation_cleared_by_delivery"):
        critical.append("escalation_claimed_cleared_by_delivery")
    if rec.get("persisted"):
        critical.append("watch_delivery_claimed_persisted")
    if rec.get("tick_is_wall_clock"):
        critical.append("tick_claimed_wall_clock_observation")
    if rec.get("kind") != "audit_watch_delivery":
        critical.append("not_an_audit_watch_delivery_receipt")
    if rec.get("status") not in _WATCH_DELIVERY_STATUSES:
        critical.append("unknown_watch_delivery_status")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    watch = rec.get("watch")
    sealed = rec.get("envelope")
    wd_policy, policy_error = _seal_watch_delivery_policy(
        rec.get("watch_delivery_policy"))
    outcome = rec.get("sender_outcome")
    if not isinstance(watch, dict) \
            or not isinstance(sealed, dict) \
            or not isinstance(outcome, dict) or policy_error:
        critical.append(
            "underivable_embedded_watch_envelope_or_policy")
    else:
        if not audit_watch_verify(watch).get("valid"):
            critical.append("embedded_watch_invalid")
        for field, source in (
                ("watch_receipt_hash", watch.get("receipt_hash")),
                ("audit_receipt_hash",
                 watch.get("audit_receipt_hash")),
                ("watch_status", watch.get("status")),
                ("tick", watch.get("tick")),
                ("verdict", watch.get("verdict")),
                ("escalation_required",
                 bool(watch.get("escalation_required"))),
                ("escalation_reasons",
                 watch.get("escalation_reasons", [])),
                ("attention_required",
                 bool(watch.get("attention_required"))),
                ("attention_reasons",
                 watch.get("attention_reasons", [])),
                ("unresolved_finding_count",
                 watch.get("unresolved_finding_count")),
                ("unresolved_error_count",
                 watch.get("unresolved_error_count"))):
            if rec.get(field) != source:
                critical.append(f"{field}_mismatch")
        if bool(watch.get("fixture")) != bool(rec.get("fixture")):
            critical.append("fixture_mismatch")
        meets = _watch_meets_threshold(watch, wd_policy)
        if rec.get("meets_threshold") is not meets:
            critical.append("meets_threshold_mismatch")
        if _hash(wd_policy) != rec.get(
                "watch_delivery_policy_hash"):
            critical.append("watch_delivery_policy_hash_mismatch")
        for field in ("dry_run", "allow_fixture", "require_ack"):
            if not isinstance(sealed.get(field), bool):
                critical.append(f"non_bool_envelope_{field}")
        if sealed.get("channel") not in _DELIVERY_CHANNELS:
            critical.append("unknown_channel")
        if sealed.get("min_severity") not in _SEVERITY_RANK:
            critical.append("unknown_min_severity")
        masked = sealed.get("recipients_masked")
        prints = sealed.get("recipient_fingerprints")
        if not isinstance(masked, list) \
                or masked != sorted(set(masked)) \
                or not isinstance(prints, list) \
                or len(prints) != len(masked or []) \
                or sealed.get("recipient_count") != len(masked):
            critical.append("recipients_not_masked_deduped")
        elif _watch_delivery_dedupe(
                watch, sealed, wd_policy) != rec.get("dedupe_key"):
            critical.append("dedupe_key_mismatch")
        if _watch_delivery_message(
                watch, sealed, wd_policy) != rec.get("message"):
            critical.append("message_mismatch")
        if rec.get("findings_resolved_by_delivery") != 0:
            critical.append("delivery_resolved_findings_claim")
        for field in ("sender_called", "sender_accepted",
                      "acknowledged", "ack_malformed"):
            if not isinstance(outcome.get(field), bool):
                critical.append(f"non_bool_sender_{field}")
        called = outcome.get("sender_called") is True
        accepted = outcome.get("sender_accepted") is True
        acked = outcome.get("acknowledged") is True
        if bool(rec.get("external_send")) != (called and accepted):
            critical.append("external_send_mismatch")
        if acked and not (called and accepted):
            critical.append("ack_without_accepted_send")
        if not meets:
            expected = {"suppressed_below_threshold"}
            if called:
                critical.append("below_threshold_still_sent")
            if rec.get("duplicate_of"):
                critical.append(
                    "below_threshold_claimed_duplicate")
        elif rec.get("duplicate_of"):
            expected = {"duplicate_suppressed"}
            if called:
                critical.append("duplicate_still_sent")
        elif rec.get("fixture") \
                and sealed.get("allow_fixture") is not True:
            expected = {"blocked_fixture_not_live"}
            if called:
                critical.append("fixture_sent_without_allowance")
        elif sealed.get("dry_run") is True:
            expected = {"dry_run"}
            if called:
                critical.append("dry_run_still_sent")
        elif not called:
            expected = {"sealed_no_sender"}
        elif not accepted:
            expected = {"sender_rejected", "sender_error"}
        elif acked:
            expected = {"sent_acknowledged"}
        elif sealed.get("require_ack") is True \
                or outcome.get("ack_malformed") is True:
            expected = {"sent_unacknowledged"}
        else:
            expected = {"sent", "sent_unacknowledged"}
        if rec.get("status") not in expected:
            critical.append("status_mismatch")
    return {"ok": True, "action": "audit_watch_delivery_verify",
            "valid": not critical,
            "critical": sorted(set(critical)),
            "live": False, "fixture": False,
            "observation": False, "simulation": True,
            "rendered": False, "ack_is_fix": False,
            "suppression_is_fix": False,
            "escalation_cleared_by_delivery": False,
            "sender_outcome_caller_reported": True,
            "hash_kind": "unkeyed_sha256_consistency_"
                         "not_authenticity"}



_ACTIONS = ("status", "scene", "entities", "lighting", "camera",
            "physics", "render_plan", "validate", "verify",
            "audit", "audit_verify", "audit_delivery",
            "audit_delivery_verify", "audit_watch",
            "audit_watch_verify", "audit_watch_delivery",
            "audit_watch_delivery_verify")


def scene_kernel(action: str = "status", query: str = "",
                 scene: Any = None, steps: Any = None,
                 triangle_budget: Any = None,
                 receipt: Any = None, policy: Any = None,
                 previous: Any = None, envelope: Any = None,
                 previous_delivery: Any = None,
                 sender: Any = None, delivery: Any = None,
                 watch_policy: Any = None,
                 previous_watch: Any = None,
                 tick: Any = None, watch: Any = None,
                 watch_delivery_policy: Any = None,
                 previous_watch_delivery: Any = None
                 ) -> dict[str, Any]:
    act = (action or "status").strip().lower().replace("-", "_")
    q = (query or "").strip().lower()
    if act == "status" and q:
        if "watch" in q and ("deliver" in q or "delivery" in q
                             or "send" in q):
            act = ("audit_watch_delivery_verify"
                   if "verify" in q or "recompute" in q
                   else "audit_watch_delivery")
        elif "watch" in q and ("verify" in q
                               or "recompute" in q):
            act = "audit_watch_verify"
        elif "watch" in q:
            act = "audit_watch"
        elif "delivery" in q and ("verify" in q
                                or "recompute" in q):
            act = "audit_delivery_verify"
        elif "audit" in q and ("deliver" in q or "send" in q):
            act = "audit_delivery"
        elif "audit" in q and ("verify" in q or "recompute" in q):
            act = "audit_verify"
        elif "audit" in q:
            act = "audit"
        elif "light" in q:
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
                "audit_finding_codes": list(_AUDIT_FINDING_CODES),
                "audit_events": list(_AUDIT_EVENTS),
                "delivery_channels": list(_DELIVERY_CHANNELS),
                "delivery_statuses": list(_DELIVERY_STATUSES),
                "watch_events": list(_WATCH_EVENTS),
                "watch_statuses": list(_WATCH_STATUSES),
                "watch_sends": False,
                "watch_delivery_statuses":
                    list(_WATCH_DELIVERY_STATUSES),
                "watch_deliver_on": list(_WATCH_DELIVER_ON),
                "delivery_sender": "host-injected only; "
                                   "registry/HTTP sealed",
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
    if act == "audit":
        return audit_scene(scene, policy=policy,
                           previous=previous,
                           triangle_budget=triangle_budget)
    if act == "audit_verify":
        return audit_verify(receipt)
    if act == "audit_delivery":
        return audit_delivery(
            receipt=receipt, scene=scene, policy=policy,
            previous=previous,
            triangle_budget=triangle_budget, envelope=envelope,
            previous_delivery=previous_delivery, sender=sender)
    if act == "audit_delivery_verify":
        return audit_delivery_verify(receipt)
    if act == "audit_watch":
        return audit_watch(
            receipt=receipt, scene=scene, policy=policy,
            previous=previous,
            triangle_budget=triangle_budget, delivery=delivery,
            watch_policy=watch_policy,
            previous_watch=previous_watch, tick=tick)
    if act == "audit_watch_verify":
        return audit_watch_verify(receipt)
    if act == "audit_watch_delivery":
        return audit_watch_delivery(
            watch=watch, receipt=receipt, scene=scene,
            policy=policy, previous=previous,
            triangle_budget=triangle_budget, delivery=delivery,
            watch_policy=watch_policy,
            previous_watch=previous_watch, tick=tick,
            envelope=envelope,
            watch_delivery_policy=watch_delivery_policy,
            previous_watch_delivery=previous_watch_delivery,
            sender=sender)
    if act == "audit_watch_delivery_verify":
        return audit_watch_delivery_verify(receipt)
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
            "with every defect named, receipts hash-verified, "
            "plus a receipt-only scene audit (sealed strict-bool "
            "policy, closed finding codes deduped, delta events "
            "baseline/no_change/scene_changed/new_finding/"
            "finding_resolved/verdict_changed vs a hash-verified "
            "previous audit, audit_verify re-derives findings "
            "from the embedded scene+policy so rehashed forgery "
            "fails; unkeyed SHA-256 is consistency, not "
            "authenticity; audit sends/persists nothing and a "
            "pass is never a live observation or a fix), "
            "plus audit delivery (hash-verified audit handed "
            "only to a host-injected sender callable; the "
            "registry tool and HTTP endpoint expose no sender "
            "so delivery there is sealed_no_sender and sends "
            "nothing; strict-bool envelope with closed channel "
            "vocabulary, recipients masked and deduped before "
            "the receipt or payload, duplicate delivery "
            "suppressed against a hash-verified "
            "previous_delivery, fixture audit blocked unless "
            "allow_fixture strict-true and still labelled "
            "fixture never live, sender ack/fixed/live claims "
            "recorded or rejected, ack_is_fix always False "
            "and findings stay unresolved, "
            "audit_delivery_verify re-derives message, "
            "dedupe key and status rules so rehashed forgery "
            "fails; sender outcome is caller-reported), "
            "plus audit watch (longitudinal receipt-only "
            "drift/escalation/staleness of a hash-verified "
            "audit and optional verified delivery of that "
            "same audit vs a caller-owned previous watch at "
            "a caller tick that is not a wall clock; sealed "
            "strict-bool watch_policy, closed event/status "
            "vocabulary, ack never suppresses escalation "
            "while errors persist, finding cleared in a "
            "later audit resolves nothing by watch, "
            "audit_watch_verify re-derives events/status/"
            "escalation so rehashed forgery fails; watch "
            "sends/schedules/persists/fixes nothing), "
            "plus audit watch delivery (hash-verified watch "
            "receipt transported only via host-injected "
            "sender, sealed over registry/HTTP; strict "
            "watch_delivery_policy deliver_on "
            "escalation_only/attention_or_escalation/always "
            "threshold, below-threshold and duplicate "
            "suppression are transport outcomes that never "
            "clear escalation or resolve findings, ack is "
            "not a fix, fixture blocked unless allow_fixture, "
            "audit_watch_delivery_verify re-derives message/"
            "dedupe/threshold/status so rehashed forgery "
            "fails). "
            "Deterministic local simulation labelled simulation, "
            "never observation; fixture scenes stay fixture, live "
            "always False. Caps refuse by name, secret-bearing "
            "input refused without echo. Plain words: 'render plan "
            "for this scene', 'camera visibility', 'simulate "
            "physics', 'scene lighting', 'validate the scene', "
            "'audit the scene', 'verify audit', "
            "'deliver scene audit', 'verify audit delivery', 'watch scene audit', 'verify audit watch', 'deliver audit watch', 'verify audit watch delivery'. "
            "Actions: status, scene, entities, lighting, camera, "
            "physics, render_plan, validate, verify, audit, "
            "audit_verify, audit_delivery, "
            "audit_delivery_verify, audit_watch, "
            "audit_watch_verify, audit_watch_delivery, "
            "audit_watch_delivery_verify."),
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
                      "physics|render_plan|validate|verify|audit|"
                      "audit_verify|audit_delivery|"
                      "audit_delivery_verify|audit_watch|"
                      "audit_watch_verify|"
                      "audit_watch_delivery|"
                      "audit_watch_delivery_verify",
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
            "receipt": "JSON receipt for verify/audit_verify/"
                       "audit_delivery/audit_delivery_verify",
            "policy": "JSON audit policy {triangle_budget, "
                      "max_culled, require_lights (strict bool), "
                      "max_total_light, fail_on_warning "
                      "(strict bool)}; unknown keys refused",
            "previous": "JSON previous audit receipt for delta "
                        "events (hash-verified strict)",
            "envelope": "JSON delivery envelope {recipients, "
                        "channel log|email|chat|webhook|sms|"
                        "in_app, dry_run/allow_fixture/"
                        "require_ack strict bool, min_severity}; "
                        "unknown keys refused, recipients "
                        "masked+deduped, no sender on this "
                        "surface so delivery is sealed",
            "previous_delivery": "JSON previous audit_delivery "
                                 "receipt for dedupe "
                                 "(hash-verified strict)",
            "delivery": "JSON audit_delivery receipt of the "
                        "same audit for audit_watch "
                        "(hash-verified; mismatched refused)",
            "watch_policy": "JSON watch policy "
                            "{escalate_on_new_error/"
                            "escalate_on_verdict_worsen/"
                            "require_delivery/"
                            "require_delivery_ack/"
                            "allow_fixture strict bool, "
                            "stale_after_ticks, "
                            "max_unresolved_errors}; "
                            "unknown keys refused",
            "previous_watch": "JSON previous audit_watch "
                              "receipt (hash-verified strict)",
            "tick": "int caller tick, strictly increasing "
                    "over previous_watch; not a wall clock",
            "watch": "JSON audit_watch receipt for "
                     "audit_watch_delivery (hash-verified; "
                     "tampered refused)",
            "watch_delivery_policy": "JSON {deliver_on "
                     "escalation_only|"
                     "attention_or_escalation|always, "
                     "include_events strict bool, "
                     "max_events 1..50}; unknown keys refused",
            "previous_watch_delivery": "JSON previous "
                     "audit_watch_delivery receipt for dedupe "
                     "(hash-verified strict)",
        },
        examples=["render plan for this scene",
                  "simulate physics for the world",
                  "validate the scene", "audit the scene",
                  "deliver scene audit",
                  "watch scene audit",
                  "deliver audit watch"],
    )
    def scene_kernel_tool(action: str = "status", query: str = "",
                          scene: str = "", steps: str = "",
                          triangle_budget: str = "",
                          receipt: str = "", policy: str = "",
                          previous: str = "", envelope: str = "",
                          previous_delivery: str = "", delivery: str = "",
                          watch_policy: str = "",
                          previous_watch: str = "",
                          tick: str = "", watch: str = "",
                          watch_delivery_policy: str = "",
                          previous_watch_delivery: str = ""
                          ) -> dict[str, Any]:
        return scene_kernel(action=action, query=query, scene=scene,
                            steps=steps or None,
                            triangle_budget=triangle_budget or None,
                            receipt=receipt,
                            policy=policy or None,
                            previous=previous or None,
                            envelope=envelope or None,
                            previous_delivery=previous_delivery
                            or None,
                            delivery=delivery or None,
                            watch_policy=watch_policy or None,
                            previous_watch=previous_watch
                            or None, tick=tick or None,
                            watch=watch or None,
                            watch_delivery_policy=
                            watch_delivery_policy or None,
                            previous_watch_delivery=
                            previous_watch_delivery or None)
