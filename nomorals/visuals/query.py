"""Visuals parity query: one validated composition.

Wave 299. Delegates to the visuals scene-spec organ (spec validation +
auto-layout, renderer profile pick that never clamps a renderer
away, Bezier flight frames as pure data, NM_VISUALS_* owner caps)
and the department corporation (specialists, capabilities,
sizing, metrics, learning, QA, doctor, standalone proof).
Catalog reads create nothing and answer counts/catalogue only;
caller specs/coords, filters and every write are POST-only at
the endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.visuals`` (legacy department verbs
preserved) and plain ``visuals <verb>`` delegation land here;
the brain ``visuals_action`` tool delegates parity verbs here
too. Rendering, the bridge and the annotation board stay on
their service surfaces — this query renders nothing, starts no
bridge, opens no board and stores no caller spec; its computes
are stateless over caller input (profile pick, diagram spec
validation/layout counts, flight duration/frame count).

Honest provenance: scoped computes are stateless over caller
input. Outcomes land in the shared department-learning ledger
under ``<home>/department_learning/`` — the only home store
this surface probes. A missing ledger reads empty and is
labelled missing — reads never create it. A corrupt ledger is
named by scoped ``store``, blocks writes, and is never
emptied, moved or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
falsy-zero caller values and ``workers`` 0 (sized to the work,
owner-unlimited width) are real values, never dropped as
falsy; unknown kinds are named bad input, never silently
fallen back. Validation runs before any store touch; no
absolute path, tenant/owner id, filter or caller content is
echoed, and organ errors that quote caller input are re-named
generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner directs; caps are owner-set with 0 = unlimited
where a cap exists and lane width is owner-set without
ceiling. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, symlink/corrupt-store
refusal, strict types (a bare string is never a list and is
never char-split, ``"false"`` is never a success verdict or a
number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'profile', 'spec', 'flight')
WRITES = ("outcome_record", "proof", "command", "dispatch")
VISUALS_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'pick': 'profile', 'validate': 'spec', 'frames': 'flight'}
_FIELDS = {'args', 'workers', 'detail', 'owner_id', 'tenant_id', 'nodes', 'contains', 'y1', 'edges', 'query', 'kind', 'success', 'limit', 'home', 'offset', 'x1', 'y2', 'actor_id', 'x2', 'surface', 'name', 'text', 'latency_ms'}
_STR = {'query', 'actor_id', 'args', 'owner_id', 'tenant_id', 'contains', 'surface', 'name', 'text', 'detail', 'kind'}
_INTS = ('limit', 'offset', 'workers')
_FLOATS = ('latency_ms', 'x1', 'y1', 'x2', 'y2')
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "Visuals: Devon's scene-spec organ — diagram/overlay/scene specs, PNG/live-HTML/terminal render ladder, headless 3D, annotations, codegraph, flight. 'python -m nomorals.visuals actions' counts, 'python -m nomorals.visuals caps' lists owner caps (0 = unlimited where a cap exists), 'python -m nomorals.visuals profile --kind diagram' picks a renderer target. Rendering/bridge/board stay on their service surfaces; this query renders nothing, starts no bridge and stores no caller spec."
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret", "token", "password", "authorization", "home", "root", "path", "store", "last_error", "state_dir", "text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def visuals_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "visuals",
            "error_kind": kind, "error": message,
            "provenance": "visuals organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties/moves nothing.

    Covers the shared department-learning ledger only.
    Corruption is named here, never quarantined, emptied or
    overwritten by this surface."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; organ service state "
                         "is never opened or read here",
        "journal_rows": 0,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if ledger_snapshot.is_file():
            json.loads(ledger_snapshot.read_text(
                encoding="utf-8"))
        if journal.is_file():
            rows = 0
            for line in journal.read_text(
                    encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)
                    rows += 1
            probe["journal_rows"] = rows
    except (OSError, ValueError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def visuals_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in VISUALS_QUERY_ACTIONS:
        return _err("bad_input", "unknown visuals action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("success") is not None \
            and not isinstance(kw["success"], bool):
        return _err("bad_input", "success must be a boolean")
    for key in _INTS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _FLOATS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    kind = s("kind")
    surface = s("surface")
    nodes_in = kw.pop("nodes", None)
    edges_in = kw.pop("edges", None)
    x1 = kw.pop("x1", None)
    y1 = kw.pop("y1", None)
    x2 = kw.pop("x2", None)
    y2 = kw.pop("y2", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/visuals ", "visuals "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in VISUALS_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record")
                  + ('profile', 'spec', 'flight')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif verb == "intent" and rest and "intent" in VISUALS_QUERY_ACTIONS:
            act, text = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a visuals command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in VISUALS_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a visuals action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                ch in val for ch in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "outcome_record" and not (name_ and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    nodes: list[str] | None = None
    edges: list[list[str]] = []
    if act == "spec":
        if isinstance(nodes_in, (str, bytes, dict)) \
                or not isinstance(nodes_in, (list, tuple)):
            return _err("bad_input",
                        "nodes must be a list of node ids (a "
                        "bare string is never char-split)")
        if not nodes_in:
            return _err("bad_input", "nodes must not be empty")
        if any(not isinstance(n, str) or not n.strip()
               for n in nodes_in):
            return _err("bad_input",
                        "nodes must be non-empty strings "
                        "('false' is never a node id list)")
        if len(set(nodes_in)) != len(nodes_in):
            return _err("bad_input", "node ids must be unique")
        nodes = [str(n) for n in nodes_in]
        if edges_in is not None:
            if isinstance(edges_in, (str, bytes, dict)) \
                    or not isinstance(edges_in, (list, tuple)):
                return _err("bad_input",
                            "edges must be a list of [from, to] pairs")
            for edge in edges_in:
                if isinstance(edge, (str, bytes, dict)) \
                        or not isinstance(edge, (list, tuple)) \
                        or len(edge) != 2 \
                        or any(not isinstance(e, str)
                               or e not in nodes for e in edge):
                    return _err("bad_input",
                                "each edge must be a [from, to] "
                                "pair of known node ids")
                edges.append([str(edge[0]), str(edge[1])])
    if act == "profile":
        if kind and kind.lower() not in ("diagram", "overlay", "scene"):
            return _err("bad_input",
                        "unknown spec kind (named, never "
                        "silently fallen back)")
        if surface and surface.lower() not in ("live", "chat", "terminal"):
            return _err("bad_input",
                        "unknown surface (named, never "
                        "silently fallen back)")
    if act == "flight":
        for label, val in (("x1", x1), ("y1", y1),
                           ("x2", x2), ("y2", y2)):
            if val is None:
                return _err("bad_input", f"flight needs {label}")
            if not 0.0 <= float(val) <= 1.0:
                return _err("bad_input",
                            f"{label} must be within 0..1 "
                            "(0 is a real coordinate)")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "visuals store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "visuals store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "visuals",
            "action": act, "provenance": "visuals organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [dict(spec) for spec in SPECIALISTS]
    for spec in specialists:
        spec["capabilities"] = list(spec["capabilities"])
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in VISUALS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.visuals actions",
                             "python -m nomorals.visuals status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = specialists
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "modules":
        items = [{"module": m} for m in MODULES]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["module"].lower()]
        return {**base, **_page(items, limit, offset)}

    if act == "caps":
        from .limits import LIMIT_SPECS
        zero = {"cap": "unlimited", "offable": "disabled",
                "value": "tuned value (owner-overridable)"}
        items = [{"cap": key, "default": default, "kind": kind,
                  "description": what,
                  "zero_means": zero.get(kind, kind)}
                 for key, default, kind, what in LIMIT_SPECS]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(LIMIT_SPECS)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(VISUALS_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Visuals: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller input.
    if act in ('profile', 'spec', 'flight'):
        try:
            if act == "profile":
                from .profile import pick_target
                picked = pick_target(
                    {"kind": (kind or "diagram").lower()},
                    surface=(surface.lower() if surface else None))
                payload = {"kind": (kind or "diagram").lower(),
                           "surface": surface.lower() if surface else None,
                           "target": picked,
                           "capability_invariant": True}
                return {**base, act: payload,
                        "reply": f"Visuals profile: {payload['kind']} "
                                 f"-> {picked} (profile never "
                                 "clamps a renderer away)."}
            if act == "spec":
                from .spec import diagram_from_parts
                spec = diagram_from_parts("", nodes or [], edges)
                laid = spec.get("nodes", [])
                payload = {"kind": spec.get("kind"),
                           "nodes": len(laid),
                           "edges": len(spec.get("edges", [])),
                           "laid_out": all(
                               "x" in n and "y" in n for n in laid),
                           "stored": False}
                return {**base, act: payload,
                        "reply": f"Visuals spec: valid diagram, "
                                 f"{payload['nodes']} node(s), "
                                 f"{payload['edges']} edge(s), "
                                 "auto-laid-out; nothing rendered "
                                 "or stored, node ids not echoed."}
            from .flight import flight_duration, flight_frames
            start = (float(x1), float(y1))
            end = (float(x2), float(y2))
            frames = flight_frames(start, end)
            payload = {"duration_s": flight_duration(start, end),
                       "frames": len(frames),
                       "zero_coord_honoured": any(
                           v == 0 for v in (x1, y1, x2, y2)),
                       "first": frames[0] if frames else None,
                       "last": frames[-1] if frames else None}
            return {**base, act: _sanitize(payload, home),
                    "reply": f"Visuals flight: "
                             f"{payload['duration_s']:.6g}s, "
                             f"{payload['frames']} frame(s) as "
                             "pure data; no window moved."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"visuals organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Visuals store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "visuals",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Visuals department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Visuals department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Visuals doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.visuals_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "workers_defaulted": not workers,
                               "owner_reserve":
                                   sizing.get("owner_reserve", 1),
                               "capability_invariant": True},
                    "reply": "Visuals sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Visuals learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [{"check": ch.get("name", "check"),
                             "ok": bool(ch.get("ok"))}
                            if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Visuals QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_visuals_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Visuals standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller values)."}
    except OSError:
        return _err("unavailable", "visuals store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"visuals organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown visuals action")


def format_visuals_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Visuals: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Visuals {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Visuals: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Visuals {act}: ok"


__all__ = ["GET_READS", "VISUALS_QUERY_ACTIONS", "READS",
           "WRITES", "format_visuals_query",
           "visuals_is_write", "visuals_query"]
