"""Planning parity query: one validated composition.

Wave 297. Delegates to the planning organ (world graph, routing,
estimates/PERT/Monte-Carlo, congestion, counterfactuals, commerce
logistics, commitment sync, graph missions, plan verdict) and the
department corporation (specialists, capabilities, sizing,
metrics, learning, QA, doctor, standalone proof). Catalog reads
(status/home/actions/help/specialists/capabilities/catalog/
modules/caps) create nothing and answer counts/catalogue only;
caller steps, filters and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.planning`` (legacy department verbs
preserved) and plain ``planning <verb>`` delegation land here;
the brain ``planning`` tool delegates parity verbs here too.
Graph/route/eta/congestion/whatif/alerts/calibration stay on
their service surfaces (they read/write the durable stores) —
this query computes over caller-supplied steps/numbers, opens
no graph, and stores no caller steps.

Honest provenance: scoped computes are stateless over caller
input (pert/montecarlo/verdict on the organ's own math;
logistics is the labelled planning fallback estimate, never a
carrier quote — no quote adapter is injected here). Outcomes
land in the shared department-learning ledger under
``<home>/department_learning/``; the world-graph store under
``<home>/planning/`` is probed read-only by scoped ``store``.
A missing store reads empty and is labelled missing — reads
never create it. A corrupt ledger/graph header is named by
scoped ``store``, blocks writes, and is never emptied, moved
or overwritten by this surface; a symlinked store/home is
refused for actions that touch it. A blank NM_HOME never
means the working directory. ``latency_ms`` 0, a 0 estimate,
``seed`` 0, ``distance_km`` 0 and ``workers`` 0 (sized to the
work, owner-unlimited width) are real values, never dropped
as falsy; ``iterations`` 0 means the organ default and is
labelled as such; a 0 the organ cannot honour (weight_kg 0)
is named bad input, never clamped. Validation runs before
any store touch — the organ's own silent clamps (pert swapping
optimistic/pessimistic, monte_carlo filtering non-dict steps)
are named here instead; no absolute path, tenant/owner id,
filter text, goal/step text or place names are echoed
(derived numbers/levels are the compute result), and organ
errors that quote caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner directs; caps are owner-set with 0 = unlimited
and lane width is owner-set without ceiling. What remains is
owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict
types (a bare string is never a steps list and is never
char-split, ``"false"`` is never a success verdict or a
number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'pert', 'montecarlo', 'verdict', 'logistics')
WRITES = ("outcome_record", "proof", "command", "dispatch")
PLANNING_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'monte_carlo': 'montecarlo', 'mc': 'montecarlo', 'plan_verdict': 'verdict'}
_FIELDS = {'args', 'contains', 'owner_id', 'detail', 'name', 'success', 'tenant_id', 'latency_ms', 'workers', 'query', 'offset', 'actor_id', 'text', 'limit', 'home', 'goal', 'task', 'origin', 'destination', 'carrier', 'steps', 'optimistic', 'most_likely', 'pessimistic', 'weight_kg', 'distance_km', 'iterations', 'seed'}
_STR = {'args', 'contains', 'owner_id', 'detail', 'name', 'tenant_id', 'query', 'actor_id', 'text', 'goal', 'task', 'origin', 'destination', 'carrier'}
_INTS = ('limit', 'offset', 'workers', 'iterations', 'seed')
_FLOATS = ('latency_ms', 'optimistic', 'most_likely', 'pessimistic', 'weight_kg', 'distance_km')
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "Planning: Devon's planning corporation — world graph, routing, honest PERT/Monte-Carlo estimates, congestion, counterfactuals, logistics, plan verdicts. 'python -m nomorals.planning actions' counts, 'python -m nomorals.planning caps' lists owner caps (0 = unlimited), 'python -m nomorals.planning pert --optimistic 5 --most-likely 10 --pessimistic 20' computes over caller numbers. Graph/route/whatif/alerts stay on their service surfaces; this query opens no graph and stores no caller steps."
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "last_error", "state_dir",
               "goal", "origin", "destination", "descriptor",
               "quote", "text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def planning_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "planning",
            "error_kind": kind, "error": message,
            "provenance": "planning organ", **extra}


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

    Covers the world-graph store
    (``<home>/planning/world_graph.db``, header checked, never
    opened as SQLite here) and the shared department-learning
    ledger. Corruption is named here, never quarantined,
    emptied or overwritten by this surface."""
    graph_dir = home / "planning"
    graph_db = graph_dir / "world_graph.db"
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "world-graph store plus shared "
                         "department-learning ledger under "
                         "the home; route/estimate/congestion "
                         "stores are never opened or read here",
        "journal_rows": 0, "graph_present": False,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, graph_dir, graph_db,
                                    ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (graph_db.is_file() or journal.is_file()
            or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["graph_present"] = graph_db.is_file()
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if graph_db.is_file():
            with graph_db.open("rb") as fh:
                header = fh.read(16)
            if header and header != b"SQLite format 3\x00":
                raise ValueError("graph store header mismatch")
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


def _validate_steps(steps: Any, *, need_triple: bool
                    ) -> list[dict[str, Any]] | dict[str, Any]:
    if isinstance(steps, (str, bytes, dict)) \
            or not isinstance(steps, (list, tuple)):
        return _err("bad_input",
                    "steps must be a list of step objects (a "
                    "bare string is never char-split)")
    if not steps:
        return _err("bad_input", "steps must not be empty")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for step in steps:
        if not isinstance(step, dict):
            return _err("bad_input",
                        "each step must be an object (garbage "
                        "steps are named, never filtered out)")
        sid = step.get("id") or step.get("name")
        if not isinstance(sid, str) or not sid.strip():
            return _err("bad_input",
                        "each step needs a non-empty id or name")
        sid = sid.strip()
        if sid in seen:
            return _err("bad_input", "step ids must be unique")
        seen.add(sid)
        deps = step.get("depends_on") or []
        if isinstance(deps, (str, bytes)) \
                or not isinstance(deps, (list, tuple)) \
                or any(not isinstance(d, str) or not d.strip()
                       for d in deps):
            return _err("bad_input",
                        "depends_on must be a list of step ids "
                        "(a bare string is never char-split)")
        clean: dict[str, Any] = {
            "id": sid, "label": sid,
            "depends_on": [d.strip() for d in deps]}
        triple = [step.get(k) for k in
                  ("optimistic", "most_likely", "pessimistic")]
        if need_triple or any(v is not None for v in triple):
            if any(isinstance(v, bool)
                   or not isinstance(v, (int, float))
                   or not math.isfinite(float(v))
                   for v in triple):
                return _err("bad_input",
                            "step optimistic/most_likely/"
                            "pessimistic must be numbers "
                            "('false' is never a number)")
            o, m, p = (float(v) for v in triple)  # type: ignore[arg-type]
            if o < 0 or m < 0 or p < 0:
                return _err("bad_input",
                            "step estimates must be at least 0 "
                            "(negatives are named, never clamped)")
            if not o <= m <= p:
                return _err("bad_input",
                            "step estimates need optimistic <= "
                            "most_likely <= pessimistic (never "
                            "swapped or clamped silently)")
            clean.update({"optimistic": o, "most_likely": m,
                          "pessimistic": p})
        out.append(clean)
    return out


def planning_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in PLANNING_QUERY_ACTIONS:
        return _err("bad_input", "unknown planning action")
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
    iterations = kw.pop("iterations", None)
    if iterations is not None and iterations < 0:
        return _err("bad_input",
                    "iterations must be at least 0 (0 = organ "
                    "default, labelled)")
    seed = kw.pop("seed", None)
    nums = {k: kw.pop(k, None) for k in
            ("optimistic", "most_likely", "pessimistic",
             "weight_kg", "distance_km")}
    steps_in = kw.pop("steps", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    goal, task = s("goal"), s("task")
    origin, destination, carrier = s("origin"), s("destination"), s("carrier")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/planning ", "planning "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in PLANNING_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record", "pert",
                               "montecarlo", "verdict",
                               "logistics")}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a planning command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in PLANNING_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a planning action in text")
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
    steps: list[dict[str, Any]] | None = None
    if act in ("montecarlo", "verdict"):
        checked = _validate_steps(
            steps_in, need_triple=(act == "montecarlo"))
        if isinstance(checked, dict):
            return checked
        steps = checked
    if act == "verdict" and not goal:
        return _err("bad_input", "verdict needs goal")
    if act == "pert":
        triple = [nums[k] for k in
                  ("optimistic", "most_likely", "pessimistic")]
        if any(v is None for v in triple):
            return _err("bad_input",
                        "pert needs optimistic, most_likely "
                        "and pessimistic")
        o, m, p = (float(v) for v in triple)  # type: ignore[arg-type]
        if o < 0 or m < 0 or p < 0:
            return _err("bad_input",
                        "pert estimates must be at least 0 "
                        "(negatives are named, never clamped)")
        if not o <= m <= p:
            return _err("bad_input",
                        "pert needs optimistic <= most_likely "
                        "<= pessimistic (never swapped or "
                        "clamped silently)")
    if act == "logistics":
        if not name_:
            return _err("bad_input", "logistics needs name")
        if nums["weight_kg"] is not None \
                and float(nums["weight_kg"]) <= 0:
            return _err("bad_input",
                        "weight_kg must be > 0 (0 is named, "
                        "never defaulted)")
        if nums["distance_km"] is not None \
                and float(nums["distance_km"]) < 0:
            return _err("bad_input",
                        "distance_km must be at least 0")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "planning store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "planning store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "planning",
            "action": act, "provenance": "planning organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [dict(spec) for spec in SPECIALISTS]
    for spec in specialists:
        spec["capabilities"] = list(spec["capabilities"])
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in PLANNING_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.planning actions",
                             "python -m nomorals.planning status"]}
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
        from .caps import PLANNING_CAPS
        items = [{"cap": key, "default": default,
                  "description": what,
                  "zero_means": "unlimited"}
                 for key, default, what, _p in PLANNING_CAPS]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(PLANNING_CAPS)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(PLANNING_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Planning: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller-supplied input.
    if act in ("pert", "montecarlo", "verdict", "logistics"):
        try:
            if act == "pert":
                from .estimates import pert as _pert
                te, sigma = _pert(float(nums["optimistic"]),  # type: ignore[arg-type]
                                  float(nums["most_likely"]),  # type: ignore[arg-type]
                                  float(nums["pessimistic"]))  # type: ignore[arg-type]
                payload = {"expected": te, "sigma": sigma,
                           "low": max(0.0, te - 2 * sigma),
                           "high": te + 2 * sigma,
                           "zero_estimate_honoured":
                               float(nums["optimistic"]) == 0}  # type: ignore[arg-type]
                return {**base, act: payload,
                        "reply": f"Planning pert: expected "
                                 f"{te:.6g} ± {sigma:.6g}, "
                                 "nothing stored."}
            if act == "montecarlo":
                from .estimates import monte_carlo
                result = monte_carlo(
                    task or "project", steps or [],
                    iterations=iterations or 0, seed=seed)
                if not result.ok:
                    return _err("bad_input",
                                "montecarlo steps are not "
                                "simulatable (dependency cycle "
                                "or unknown dependency)")
                payload = {"p10": result.p10, "p50": result.p50,
                           "p80": result.p80, "p90": result.p90,
                           "mean": result.mean,
                           "std": result.std,
                           "iterations": result.iterations,
                           "iterations_defaulted":
                               not iterations,
                           "seed": seed,
                           "steps": len(steps or []),
                           "criticality": dict(
                               result.criticality)}
                return {**base, act: _sanitize(payload, home),
                        "reply": f"Planning montecarlo: p50 "
                                 f"{result.p50:.6g}, p90 "
                                 f"{result.p90:.6g} over "
                                 f"{len(steps or [])} step(s), "
                                 "nothing stored."}
            if act == "verdict":
                from .verdict import verdict_from_steps
                verdict = verdict_from_steps(
                    "planning-query", goal, steps or [])
                payload = {
                    "status": verdict.status,
                    "ok": verdict.ok,
                    "levels": verdict.levels(),
                    "steps": len(verdict.steps),
                    "failure_labels": [
                        f.label for f in
                        verdict.failure_labels]}
                return {**base, act: _sanitize(payload, home),
                        "reply": f"Planning verdict: "
                                 f"{verdict.status}, "
                                 f"{len(payload['levels'])} "
                                 "level(s), nothing executed "
                                 "or stored."}
            from .commerce_logistics import (
                LogisticsDescriptor, plan_logistics_step)
            descriptor = LogisticsDescriptor(
                origin=origin, destination=destination,
                weight_kg=float(nums["weight_kg"])
                if nums["weight_kg"] is not None else 1.0,
                distance_km=float(nums["distance_km"])
                if nums["distance_km"] is not None else None,
                carrier=carrier or "gig")
            step = plan_logistics_step(name_, descriptor)
            payload = {"carrier": step.carrier,
                       "cost_minor": step.cost_minor,
                       "currency": step.currency,
                       "eta": step.eta,
                       "estimated": True,
                       "quote_source": "planning fallback",
                       "weight_kg": descriptor.weight_kg,
                       "distance_km": descriptor.distance_km}
            return {**base, act: _sanitize(payload, home),
                    "reply": "Planning logistics: labelled "
                             "fallback estimate, not a carrier "
                             "quote; nothing booked or stored."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"planning organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Planning store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "planning",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Planning department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Planning department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Planning doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.planning_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "owner_reserve":
                                   sizing["owner_reserve"],
                               "owner_override_env":
                                   "NM_PLANNING_WORKERS",
                               "capability_invariant": True},
                    "reply": "Planning sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Planning learning: success AND "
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
                    "reply": "Planning QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_planning_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Planning standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller steps)."}
    except OSError:
        return _err("unavailable", "planning store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"planning organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown planning action")


def format_planning_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Planning: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Planning {act}: {out['total']} item(s)"]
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
        return (f"Planning: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Planning {act}: ok"


__all__ = ["GET_READS", "PLANNING_QUERY_ACTIONS", "READS",
           "WRITES", "format_planning_query",
           "planning_is_write", "planning_query"]
