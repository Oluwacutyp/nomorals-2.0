"""Wave-4 living world: Devon's persistent simulated world organ.

A deterministic, seed-driven world that lives between calls: worlds
hold climate, resources, population, morale, entities on a grid, and
an append-only event journal. Ticks advance the simulation (weather
drift, production/consumption, entity wandering, incidents) with a
seeded RNG, so the same seed + same actions replay identically.
State persists in one JSON store written atomically under a lock;
tick request_ids are deduped so a retried tick never double-advances
the world. Surfaces: the ``living_world`` tool (plain words), the
GET/POST ``/v1/devon/living-world`` endpoint, a text snapshot with an
ASCII map, and a paged event feed. No third-party account, no
network: this is Devon's own world, simulated locally and honestly
labelled as simulation, never as real-world observation.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import threading
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
GRID = 100
# Free-caps (owner order: the system should be free). Cage caps are
# env knobs via core.limits register_cap; 0 = unlimited. Worlds and
# entities default unlimited; event retention and tick steps keep
# large defaults only as storage/compute budgets, raisable by knob.
# Named invariants that stay: morale/health/energy/mood 0..100 and
# physical climate bounds — those are the simulation's physics,
# not cages. Resources have a floor of 0 and no ceiling.
def _cap(env_key, default, what):
    from ..core.limits import register_cap
    return int(register_cap(env_key, default, area="living_world",
                            what=what))


def max_worlds():
    return _cap("NM_LIVING_WORLD_MAX_WORLDS", 0,
                "most living worlds kept (0 = unlimited)")


def max_entities():
    return _cap("NM_LIVING_WORLD_MAX_ENTITIES", 0,
                "most entities per world (0 = unlimited)")


def max_events():
    return _cap("NM_LIVING_WORLD_MAX_EVENTS", 100_000,
                "event journal retention per world (0 = unlimited)")


def max_steps():
    return _cap("NM_LIVING_WORLD_MAX_STEPS", 10_000,
                "most ticks per tick call (0 = unlimited)")


def max_page_limit():
    return _cap("NM_LIVING_WORLD_MAX_PAGE_LIMIT", 1_000,
                "largest page size (0 = unlimited)")


# Back-compat names: 0 now means unlimited.
MAX_WORLDS = 0
MAX_ENTITIES = 0
MAX_EVENTS = 100_000
MAX_STEPS = 10_000
SEASONS = ("spring", "summer", "autumn", "winter")
ENTITY_KINDS = ("person", "animal", "plant", "machine", "spirit", "place")
EVENT_KINDS = ("festival", "drought", "storm", "discovery", "harvest",
               "migration", "plague", "boom", "note")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_LOCK = threading.RLock()


def _resolve_store(explicit: str | None) -> Path:
    raw = explicit or os.environ.get("NOMORALS_LIVING_WORLD_PATH") \
        or str(Path.home() / ".nomorals" / "living_world.json")
    return Path(raw).expanduser()


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "proof": "local-simulation"}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _clamp(value: float, lo: float, hi: float) -> float:
    return round(max(lo, min(hi, value)), 3)


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema": SCHEMA_VERSION, "worlds": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"living world store unreadable: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION \
            or not isinstance(data.get("worlds"), dict):
        raise ValueError("living world store has unknown schema; refusing "
                         "to overwrite it")
    return data


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _season(tick: int) -> str:
    return SEASONS[(tick // 30) % 4]


def _new_world(world_id: str, name: str, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    return {
        "id": world_id, "name": name, "seed": seed, "tick": 0,
        "climate": {"temp_c": round(rng.uniform(8, 26), 2),
                    "rain_mm": round(rng.uniform(0, 12), 2),
                    "wind_kph": round(rng.uniform(2, 30), 2)},
        "resources": {"food": 500.0, "water": 500.0, "energy": 300.0,
                      "materials": 200.0},
        "population": 100, "morale": 60.0,
        "entities": [], "events": [], "tick_requests": [],
    }


def _journal(world: dict[str, Any], kind: str, text: str) -> dict[str, Any]:
    event = {"seq": len(world["events"]) + 1, "tick": world["tick"],
             "kind": kind, "text": text}
    world["events"].append(event)
    cap = max_events()
    if cap and len(world["events"]) > cap:
        world["events"] = world["events"][-cap:]
        for i, kept in enumerate(world["events"], 1):
            kept["seq"] = i
    return event


def _snapshot(world: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": world["id"], "name": world["name"], "seed": world["seed"],
        "tick": world["tick"], "day": world["tick"] % 30 + 1,
        "season": _season(world["tick"]),
        "climate": dict(world["climate"]),
        "resources": dict(world["resources"]),
        "population": world["population"], "morale": world["morale"],
        "entity_count": len(world["entities"]),
        "event_count": len(world["events"]),
        "proof": "local-simulation",
    }


def _map_text(world: dict[str, Any], width: int = 40, height: int = 12) -> str:
    grid = [["."] * width for _ in range(height)]
    glyphs = {"person": "P", "animal": "A", "plant": "T",
              "machine": "M", "spirit": "S", "place": "#"}
    for ent in world["entities"]:
        x = min(width - 1, ent["x"] * width // GRID)
        y = min(height - 1, ent["y"] * height // GRID)
        grid[y][x] = glyphs.get(ent["kind"], "?")
    return "\n".join("".join(row) for row in grid)


_INCIDENT_EFFECTS = {
    "festival": {"morale": 6.0, "food": -20.0},
    "drought": {"water": -80.0, "food": -40.0, "morale": -4.0},
    "storm": {"materials": -30.0, "energy": -20.0, "morale": -3.0},
    "discovery": {"materials": 60.0, "morale": 3.0},
    "harvest": {"food": 120.0, "morale": 4.0},
    "migration": {"population": 12, "morale": 1.0},
    "plague": {"population": -8, "morale": -7.0},
    "boom": {"energy": 50.0, "materials": 40.0, "morale": 2.0},
    "note": {},
}


def _apply_effects(world: dict[str, Any], kind: str) -> None:
    for key, delta in _INCIDENT_EFFECTS[kind].items():
        if key == "morale":
            world["morale"] = _clamp(world["morale"] + delta, 0, 100)
        elif key == "population":
            world["population"] = max(0, world["population"] + int(delta))
        else:
            world["resources"][key] = round(
                max(0.0, world["resources"][key] + delta), 3)


def _tick_once(world: dict[str, Any]) -> list[dict[str, Any]]:
    world["tick"] += 1
    rng = random.Random(world["seed"] * 1000003 + world["tick"])
    season = _season(world["tick"])
    base_temp = {"spring": 16, "summer": 27, "autumn": 14,
                 "winter": 3}[season]
    clim = world["climate"]
    clim["temp_c"] = _clamp(
        clim["temp_c"] + (base_temp - clim["temp_c"]) * 0.2
        + rng.uniform(-2, 2), -15, 45)
    clim["rain_mm"] = _clamp(clim["rain_mm"] + rng.uniform(-4, 4), 0, 60)
    clim["wind_kph"] = _clamp(clim["wind_kph"] + rng.uniform(-6, 6), 0, 90)
    res = world["resources"]
    growth = 1.0 + max(0.0, clim["rain_mm"]) / 20.0 \
        - (0.5 if season == "winter" else 0.0)
    res["food"] = round(max(0.0, res["food"] + 14 * growth
                         - world["population"] * 0.08), 3)
    res["water"] = round(max(0.0, res["water"] + clim["rain_mm"] * 2
                          - world["population"] * 0.05), 3)
    res["energy"] = round(max(0.0, res["energy"] + rng.uniform(2, 10)
                              - len(world["entities"]) * 0.02), 3)
    res["materials"] = round(max(0.0, res["materials"]
                                 + rng.uniform(0, 6)), 3)
    hunger = res["food"] <= 0 or res["water"] <= 0
    world["morale"] = _clamp(
        world["morale"] + (-5 if hunger else rng.uniform(-1, 1.5)), 0, 100)
    if not hunger and world["morale"] > 55 and rng.random() < 0.3:
        world["population"] += rng.randint(1, 3)
    elif hunger and world["population"] > 0:
        world["population"] -= 1
    for ent in world["entities"]:
        if ent["kind"] in ("plant", "place"):
            continue
        ent["x"] = max(0, min(GRID - 1, ent["x"] + rng.randint(-3, 3)))
        ent["y"] = max(0, min(GRID - 1, ent["y"] + rng.randint(-3, 3)))
        ent["energy"] = _clamp(ent["energy"] + rng.uniform(-4, 5), 0, 100)
        ent["mood"] = _clamp(ent["mood"] + (world["morale"] - ent["mood"])
                             * 0.05, 0, 100)
    fired = []
    roll = rng.random()
    if roll < 0.06:
        kind = rng.choice([k for k in EVENT_KINDS if k != "note"])
        _apply_effects(world, kind)
        fired.append(_journal(world, kind,
                              f"{kind} in {world['name']} "
                              f"({season}, tick {world['tick']})"))
    fired.append(_journal(
        world, "tick",
        f"tick {world['tick']}: {season}, {clim['temp_c']}C, "
        f"pop {world['population']}, morale {world['morale']}"))
    return fired


def living_world(action: str = "status", world: str = "", name: str = "",
                 seed: Any = None, steps: Any = 1, entity: str = "",
                 kind: str = "", x: Any = None, y: Any = None,
                 text: str = "", request_id: str = "",
                 limit: Any = 20, offset: Any = 0,
                 _store_path: str | None = None) -> dict[str, Any]:
    """Persistent living-world organ. Actions: create, list, status,
    tick, spawn, move, event, feed, snapshot, delete."""
    action = str(action or "status").strip().lower()
    world_id = str(world or "").strip().lower()
    page_cap = max_page_limit()
    if not _is_int(limit) or not _is_int(offset) or limit < 1 \
            or (page_cap and limit > page_cap) or offset < 0:
        return _err("bad_input",
                    "limit must be >= 1"
                    + (f" and <= {page_cap}" if page_cap else "")
                    + ", offset >= 0")
    path = _resolve_store(_store_path)
    with _LOCK:
        try:
            data = _load(path)
        except ValueError as exc:
            return _err("refused", str(exc))
        worlds = data["worlds"]
        if action == "list":
            rows = [_snapshot(w) for w in
                    sorted(worlds.values(), key=lambda w: w["id"])]
            return {"ok": True, "action": action,
                    "worlds": rows[offset:offset + limit],
                    "total": len(rows), "proof": "local-simulation"}
        if action == "create":
            if not _ID_RE.match(world_id):
                return _err("bad_input",
                            "world id must be a slug [a-z0-9_-], 1..64")
            if world_id in worlds:
                return _err("refused", f"world {world_id!r} already exists")
            cap = max_worlds()
            if cap and len(worlds) >= cap:
                return _err("refused", f"world cap {cap} reached "
                            "(NM_LIVING_WORLD_MAX_WORLDS)")
            if seed is None:
                seed_val = int(hashlib.sha256(
                    world_id.encode()).hexdigest()[:8], 16)
            elif _is_int(seed):
                seed_val = seed
            else:
                return _err("bad_input", "seed must be an integer")
            label = str(name or world_id).strip()[:80] or world_id
            created = _new_world(world_id, label, seed_val)
            _journal(created, "note", f"world {label} created "
                                      f"(seed {seed_val})")
            worlds[world_id] = created
            _save(path, data)
            return {"ok": True, "action": action,
                    "world": _snapshot(created)}
        if not _ID_RE.match(world_id):
            return _err("bad_input", "world id must be a slug [a-z0-9_-]")
        current = worlds.get(world_id)
        if current is None:
            return _err("not_found", f"no world {world_id!r}; "
                                     "create it first")
        if action == "status":
            return {"ok": True, "action": action,
                    "world": _snapshot(current),
                    "entities": current["entities"][:limit]}
        if action == "snapshot":
            snap = _snapshot(current)
            lines = [f"{snap['name']} — tick {snap['tick']} "
                     f"({snap['season']} day {snap['day']}), "
                     f"pop {snap['population']}, morale {snap['morale']}",
                     _map_text(current),
                     "recent: " + "; ".join(
                         e["text"] for e in current["events"][-3:])]
            return {"ok": True, "action": action, "world": snap,
                    "map": _map_text(current), "text": "\n".join(lines)}
        if action == "feed":
            events = list(reversed(current["events"]))
            return {"ok": True, "action": action,
                    "events": events[offset:offset + limit],
                    "total": len(events), "proof": "local-simulation"}
        if action == "tick":
            step_cap = max_steps()
            if not _is_int(steps) or steps < 1 \
                    or (step_cap and steps > step_cap):
                return _err("bad_input",
                            "steps must be an integer >= 1"
                            + (f" and <= {step_cap}" if step_cap
                               else ""))
            rid = str(request_id or "").strip()[:128]
            if rid and rid in current["tick_requests"]:
                return {"ok": True, "action": action, "replayed": True,
                        "world": _snapshot(current), "events": []}
            fired: list[dict[str, Any]] = []
            for _ in range(steps):
                fired.extend(_tick_once(current))
            if rid:
                current["tick_requests"] = (
                    current["tick_requests"] + [rid])[-1000:]
            _save(path, data)
            return {"ok": True, "action": action, "replayed": False,
                    "world": _snapshot(current), "events": fired}
        if action == "spawn":
            ent_id = str(entity or "").strip().lower()
            ent_kind = str(kind or "person").strip().lower()
            if not _ID_RE.match(ent_id):
                return _err("bad_input", "entity id must be a slug")
            if ent_kind not in ENTITY_KINDS:
                return _err("bad_input",
                            f"kind must be one of {ENTITY_KINDS}")
            if any(e["id"] == ent_id for e in current["entities"]):
                return _err("refused", f"entity {ent_id!r} already exists")
            cap = max_entities()
            if cap and len(current["entities"]) >= cap:
                return _err("refused", f"entity cap {cap} reached "
                            "(NM_LIVING_WORLD_MAX_ENTITIES)")
            for label, value in (("x", x), ("y", y)):
                if value is not None and (not _is_int(value)
                                          or not 0 <= value < GRID):
                    return _err("bad_input",
                                f"{label} must be an integer 0..{GRID - 1}")
            rng = random.Random(current["seed"] + len(current["entities"]))
            ent = {"id": ent_id, "kind": ent_kind,
                   "name": str(name or ent_id).strip()[:80] or ent_id,
                   "x": x if x is not None else rng.randrange(GRID),
                   "y": y if y is not None else rng.randrange(GRID),
                   "health": 100.0, "energy": 80.0,
                   "mood": current["morale"]}
            current["entities"].append(ent)
            _journal(current, "note",
                     f"{ent['name']} ({ent_kind}) arrived")
            _save(path, data)
            return {"ok": True, "action": action, "entity": ent,
                    "world": _snapshot(current)}
        if action == "move":
            ent_id = str(entity or "").strip().lower()
            ent = next((e for e in current["entities"]
                        if e["id"] == ent_id), None)
            if ent is None:
                return _err("not_found", f"no entity {ent_id!r}")
            if not _is_int(x) or not _is_int(y) \
                    or not 0 <= x < GRID or not 0 <= y < GRID:
                return _err("bad_input",
                            f"x/y must be integers 0..{GRID - 1}")
            ent["x"], ent["y"] = x, y
            _journal(current, "note",
                     f"{ent['name']} moved to ({x},{y})")
            _save(path, data)
            return {"ok": True, "action": action, "entity": ent}
        if action == "event":
            ev_kind = str(kind or "note").strip().lower()
            if ev_kind not in EVENT_KINDS:
                return _err("bad_input",
                            f"kind must be one of {EVENT_KINDS}")
            label = str(text or ev_kind).strip()[:200] or ev_kind
            _apply_effects(current, ev_kind)
            event = _journal(current, ev_kind, label)
            _save(path, data)
            return {"ok": True, "action": action, "event": event,
                    "world": _snapshot(current)}
        if action == "delete":
            if str(name or "").strip() != current["name"]:
                return _err("refused",
                            "delete requires name= the world's exact name")
            del worlds[world_id]
            _save(path, data)
            return {"ok": True, "action": action, "deleted": world_id,
                    "proof": "local-simulation"}
        return _err("bad_input",
                    "action must be create|list|status|tick|spawn|move|"
                    "event|feed|snapshot|delete")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "living_world",
        description=(
            "Devon's persistent living world (Wave-4): seeded simulated "
            "worlds that live between calls — climate, resources, "
            "population, morale, entities on a grid, event journal. "
            "Plain words: 'create a world called Lagos-2', 'tick my "
            "world', 'what is happening in my world', 'spawn Anu in my "
            "world', 'show my world map'. Actions: create (world, name, "
            "seed), list, status, tick (steps, request_id deduped), "
            "spawn (entity, kind, x, y), move, event (kind, text), "
            "feed, snapshot (ASCII map), delete (exact name). "
            "Deterministic: same seed + actions replay identically. "
            "Local simulation, never real-world observation."),
        capability=Capability.DB_WRITE,
        action_capabilities={
            "list": Capability.DB_READ,
            "status": Capability.DB_READ,
            "feed": Capability.DB_READ,
            "snapshot": Capability.DB_READ,
            "create": Capability.DB_WRITE,
            "tick": Capability.DB_WRITE,
            "spawn": Capability.DB_WRITE,
            "move": Capability.DB_WRITE,
            "event": Capability.DB_WRITE,
            "delete": Capability.DB_WRITE,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["world.id", "world.seed", "entity.id",
                       "event.kind"],
            "outputs": ["world.snapshot", "world.event",
                        "world.map"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — create|list|status|tick|spawn|move|event|"
                      "feed|snapshot|delete",
            "world": "str — world slug id",
            "name": "str — display name (create/spawn; exact name for "
                    "delete)",
            "seed": "int — world seed (create; derived from id if "
                    "omitted)",
            "steps": "int — ticks to advance, >= 1 (tick)",
            "entity": "str — entity slug id (spawn/move)",
            "kind": "str — entity kind or event kind",
            "x": "int — grid x 0..99",
            "y": "int — grid y 0..99",
            "text": "str — event text (event)",
            "request_id": "str — tick dedupe id; replay never "
                          "double-advances",
            "limit": "int — page size >= 1",
            "offset": "int — page offset",
        },
    )
    def _living_world(action: str = "status", world: str = "",
                      name: str = "", seed: Any = None,
                      steps: Any = 1, entity: str = "", kind: str = "",
                      x: Any = None, y: Any = None, text: str = "",
                      request_id: str = "", limit: Any = 20,
                      offset: Any = 0) -> dict[str, Any]:
        return living_world(action=action, world=world, name=name,
                            seed=seed, steps=steps, entity=entity,
                            kind=kind, x=x, y=y, text=text,
                            request_id=request_id, limit=limit,
                            offset=offset)
