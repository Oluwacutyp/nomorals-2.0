"""Composition MVP: deterministic planner over the graph declarations.

Wave 1 built the organs and PR #12 censused what each tool declares,
derives, or leaves unknown about its graph dimensions. This module
is the first planner that chains on that census — deterministically,
with receipts, and without inventing edges:

* A tool may enter a chain only through artifacts it is known to
  produce: author-DECLARED outputs, or DERIVED outputs when the
  caller allows derived edges (the rule that derived each edge rides
  the receipt, so trust is priced, not assumed).
* A tool's DECLARED inputs are hard requirements: every one must be
  in the caller's ``have`` set or produced by an earlier step, and
  the receipt names which step (or ``have``) supplied each one.
  Satisfaction is directional: a subtype satisfies its supertype
  (``text.raw.v2`` produced satisfies ``text.raw`` declared), never
  the reverse by default — ``text`` held does not silently satisfy
  ``text.raw``. Widening (a broader held/produced token standing in
  for a narrower wanted one) happens only when the caller passes
  ``allow_widening=True`` explicitly, and every widened consumption
  names its specificity loss on the receipt. The parameter schema is
  caller-supplied values, listed per step whether or not inputs are
  also declared, never silently treated as artifacts. A tool whose
  inputs are UNKNOWN may chain only with that requirement labelled
  on its receipt step (``unknown_inputs``) and named at plan level —
  never silently planned as needing nothing. Other unknown
  dimensions are listed per step as unknown and never defaulted.
* Search is breadth-first over artifact sets with a total order —
  (steps, cost score, tool-name tuple) — so the same graph, goal,
  and have-set always yield the same plan and the same ``plan_id``
  (sha256 of the canonical receipt; no timestamps inside it).
* No plan is a named gap, not a shrug: no producer for the goal,
  producers blocked on missing declared inputs (named), or the
  step bound reached.

The planner plans; it does not execute. The execution layer
(``composition_execution``) re-validates a receipt against the
live registry, dry-runs it with named blockers, and executes it
only through a brain/mission-layer runner — never from here.
Wave 2 (``composition_goal``) lets a brain propose a chain for
a goal, validates or replans it, executes through that runner,
and learns completed chains for re-validated reuse; this tool
exposes only its ``goal_plan`` half.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import time
from typing import Any

from .graph_declarations import (
    DECLARED,
    DERIVED,
    GRAPH_DIMENSIONS,
    UNKNOWN,
    graph_declaration_census,
    graph_declarations_for,
)

__all__ = ["composition", "plan_chain", "register"]

_MAX_STEPS_CAP = 12

# Cost/latency classes -> deterministic score. Unknown scores as
# network: priced, never free, never blocking.
_CLASS_SCORE = {
    "local": 0, "arena-coins": 1, "network": 1, "external": 1,
    "generation": 2, "model": 2, "money": 3,
}


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "text": message}


def _tokens(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = raw.replace(",", " ").split()
    elif isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    else:
        parts = [str(raw)]
    out: list[str] = []
    for part in parts:
        token = part.strip().lower()
        if token and token not in out:
            out.append(token)
    return out


def _matches(produced: str, goal: str) -> bool:
    """Exact token, or a subtype of the goal (media.artifact ~ media)."""
    return produced == goal or produced.startswith(goal + ".")


def _widening(held: str, wanted: str) -> bool:
    """Held is a strict supertype of wanted: text ~> text.raw."""
    return held != wanted and _matches(wanted, held)


def _satisfies(held: str, wanted: str,
               allow_widening: bool = False) -> bool:
    """Directional: subtype satisfies supertype, not the reverse.

    A broader held token satisfies a narrower wanted token only
    under explicit ``allow_widening`` — never silently.
    """
    return _matches(held, wanted) or (
        allow_widening and _widening(held, wanted))


def _satisfied(token: str, artifacts: Any,
               allow_widening: bool = False) -> bool:
    return any(_satisfies(a, token, allow_widening)
               for a in artifacts)


def _supplier(token: str, supplied: list[tuple[str, str]],
              allow_widening: bool = False) -> tuple[str, str]:
    """Who supplied a declared input, and with what token.

    Exact, then subtype, then — only under explicit widening —
    supertype; earliest within each class. Deterministic.
    """
    for held, source in supplied:
        if held == token:
            return source, held
    for held, source in supplied:
        if _matches(held, token):
            return source, held
    if allow_widening:
        for held, source in supplied:
            if _widening(held, token):
                return source, held
    return "have", token


def _widening_loss(held: str, wanted: str) -> str:
    return (f"specificity loss: held {held!r} is broader than "
            f"wanted {wanted!r}; subtype-specific content is "
            f"not guaranteed")


def _parameter_inputs(spec: Any) -> list[str]:
    """Parameter schema as caller inputs, declared inputs or not."""
    parameters = getattr(spec, "parameters", None) or {}
    if not isinstance(parameters, dict):
        return []
    return sorted(
        f"{pname}:"
        f"{pspec.get('type', 'any') if isinstance(pspec, dict) else 'any'}"
        for pname, pspec in parameters.items())


def _node(spec: Any) -> dict[str, Any]:
    decls = graph_declarations_for(spec)
    return {
        "name": str(getattr(spec, "name", "") or ""),
        "capability": str(getattr(spec, "capability", "") or ""),
        "decls": decls,
        "declared_inputs": (decls["inputs"].value
                            if decls["inputs"].status == DECLARED
                            else ()),
        "inputs_status": decls["inputs"].status,
        "caller_inputs": _parameter_inputs(spec),
        "outputs": decls["outputs"],
    }


def _step_receipt(node: dict[str, Any],
                  supplied: list[tuple[str, str]],
                  allow_widening: bool = False) -> dict[str, Any]:
    decls = node["decls"]
    consumes: dict[str, str] = {}
    widened: list[dict[str, str]] = []
    for token in node["declared_inputs"]:
        source, held = _supplier(token, supplied, allow_widening)
        consumes[token] = source
        if _widening(held, token):
            widened.append({
                "wanted": token, "held": held, "supplier": source,
                "loss": _widening_loss(held, token)})
    return {
        "tool": node["name"],
        "capability": node["capability"],
        "consumes": consumes,
        "widened_inputs": widened,
        "inputs_status": node["inputs_status"],
        "unknown_inputs": node["inputs_status"] == UNKNOWN,
        "caller_inputs": list(node["caller_inputs"]),
        "produces": list(node["outputs"].value),
        "outputs_status": node["outputs"].status,
        "outputs_rule": node["outputs"].rule,
        "cost": list(decls["cost"].value),
        "cost_status": decls["cost"].status,
        "latency": list(decls["latency"].value),
        "latency_status": decls["latency"].status,
        "idempotency": list(decls["idempotency"].value),
        "idempotency_status": decls["idempotency"].status,
        "surfaces": list(decls["surfaces"].value),
        "surfaces_status": decls["surfaces"].status,
        "unknown_dimensions": [d for d in GRAPH_DIMENSIONS
                               if decls[d].status == UNKNOWN],
    }


def _score(node: dict[str, Any]) -> int:
    decls = node["decls"]
    total = 0
    for dimension in ("cost", "latency"):
        values = decls[dimension].value
        total += max((_CLASS_SCORE.get(v, 1) for v in values),
                     default=1)
    return total


def _usable(node: dict[str, Any], allow_derived: bool) -> bool:
    if not node["outputs"].value:
        return False
    return allow_derived or node["outputs"].status == DECLARED


def _search(nodes: list[dict[str, Any]], goal_token: str,
            have_tokens: list[str], max_steps: int,
            allow_derived: bool,
            allow_widening: bool = False
            ) -> tuple[dict[str, Any], ...] | None:
    # Only artifacts somebody declared as an input (or the goal)
    # can advance a chain; a tool producing neither is a dead end
    # for planning, however real its output is. This keeps the
    # search over the declared-edge graph, not the power set of
    # every derived output in the registry.
    wanted = {token for n in nodes for token in n["declared_inputs"]}
    start = frozenset(have_tokens)
    heap: list[tuple] = [(0, 0, (), start, ())]
    # State includes the used-tool set: the same artifact set
    # reached via different tools is not the same state, because
    # a tool may not repeat in a chain. Keying on artifacts alone
    # pruned viable routes and reported false gaps.
    best: dict[tuple, tuple] = {(start, frozenset()): (0, 0, ())}
    found: tuple[dict[str, Any], ...] | None = None
    found_key: tuple | None = None
    while heap:
        steps, score, names, artifacts, chain = heapq.heappop(heap)
        if best.get((artifacts, frozenset(names))) != \
                (steps, score, names):
            continue
        if steps >= max_steps:
            continue
        if found_key is not None and steps >= found_key[0]:
            break
        for node in nodes:
            if node["name"] in names or not _usable(node, allow_derived):
                continue
            if not all(_satisfied(t, artifacts, allow_widening)
                       for t in node["declared_inputs"]):
                continue
            # Producing the goal is directional even under
            # widening: a broader output is not the goal.
            # Widening prices declared-input edges only.
            produces_goal = any(_matches(p, goal_token)
                                for p in node["outputs"].value)
            if not produces_goal and not any(
                    _satisfies(p, w, allow_widening)
                    for p in node["outputs"].value for w in wanted):
                continue
            new_artifacts = artifacts | set(node["outputs"].value)
            if new_artifacts == artifacts and not produces_goal:
                continue
            new_chain = chain + (node,)
            key = (steps + 1, score + _score(node),
                   names + (node["name"],))
            if produces_goal:
                if found_key is None or key < found_key:
                    found, found_key = new_chain, key
                continue
            state = (new_artifacts, frozenset(key[2]))
            if best.get(state) is None or key < best[state]:
                best[state] = key
                heapq.heappush(
                    heap, (*key, new_artifacts, new_chain))
    return found


def _reachable(nodes: list[dict[str, Any]],
               have_tokens: list[str], allow_derived: bool,
               allow_widening: bool = False
               ) -> tuple[set[str], dict[str, int], list[str]]:
    """Artifacts producible from have ignoring the step bound.

    Returns the artifact closure, a lower-bound step depth per
    artifact (have = 0; a tool fires at 1 + the deepest declared
    input — shared subchains can only make a real chain longer,
    never shorter), and the unknown-input tools the closure
    relied on. Reachable here is not a claim that a chain fits
    the step cap; callers must name the bound separately.
    """
    artifacts = set(have_tokens)
    depth: dict[str, int] = {token: 0 for token in have_tokens}
    unknown_tools: list[str] = []
    changed = True
    while changed:
        changed = False
        for node in nodes:
            if not _usable(node, allow_derived):
                continue
            if not all(_satisfied(tok, artifacts, allow_widening)
                       for tok in node["declared_inputs"]):
                continue
            fire = 1 + max(
                (min(depth[a] for a in artifacts
                     if _satisfies(a, tok, allow_widening))
                 for tok in node["declared_inputs"]), default=0)
            for token in node["outputs"].value:
                if token not in artifacts:
                    artifacts.add(token)
                    depth[token] = fire
                    changed = True
                    if node["inputs_status"] == UNKNOWN and \
                            node["name"] not in unknown_tools:
                        unknown_tools.append(node["name"])
                elif fire < depth[token]:
                    depth[token] = fire
                    changed = True
    return artifacts, depth, sorted(unknown_tools)


def plan_chain(specs: Any, goal: str, have: Any = (),
               max_steps: int = 6, allow_derived: bool = True,
               allow_widening: bool = False) -> dict[str, Any]:
    """Deterministic shortest chain producing ``goal``, with receipt."""
    goal_token = str(goal or "").strip().lower()
    if not goal_token:
        return _err("bad_input", "goal artifact token is required")
    if isinstance(max_steps, bool) or not isinstance(max_steps, int) \
            or not 1 <= max_steps <= _MAX_STEPS_CAP:
        return _err(
            "bad_input",
            f"max_steps must be an integer 1..{_MAX_STEPS_CAP}, "
            f"got {max_steps!r}")
    if not isinstance(allow_derived, bool):
        return _err(
            "bad_input",
            f"allow_derived must be a bool, got {allow_derived!r}")
    if not isinstance(allow_widening, bool):
        return _err(
            "bad_input",
            f"allow_widening must be a bool, got {allow_widening!r}")
    have_tokens = _tokens(have)
    nodes = [_node(spec) for spec in specs]
    nodes = [n for n in nodes if n["name"]]
    nodes.sort(key=lambda n: n["name"])
    producers = [n for n in nodes
                 if any(_matches(p, goal_token)
                        for p in n["outputs"].value)
                 and (allow_derived
                      or n["outputs"].status == DECLARED)]
    # Already-have is identity, never widening: holding a broader
    # token is not already having the narrower goal, even under
    # explicit widening (which prices input/producer edges).
    if any(_matches(h, goal_token) for h in have_tokens):
        chain: list[dict[str, Any]] = []
        return _receipt(goal_token, have_tokens, chain, nodes,
                        allow_derived, already=True,
                        allow_widening=allow_widening)
    found = _search(nodes, goal_token, have_tokens, max_steps,
                    allow_derived, allow_widening)
    if found is not None:
        return _receipt(goal_token, have_tokens, list(found), nodes,
                        allow_derived,
                        allow_widening=allow_widening)
    # Named gap, distinguishing bound from truly missing: a chain
    # that exists within the cap but beyond max_steps is a bound
    # gap, and a missing input another tool can produce is not
    # "missing" the way an unproducible one is.
    bound_limited = False
    min_steps_needed: int | None = None
    if producers and max_steps < _MAX_STEPS_CAP:
        wider = _search(nodes, goal_token, have_tokens,
                        _MAX_STEPS_CAP, allow_derived,
                        allow_widening)
        if wider is not None:
            bound_limited = True
            min_steps_needed = len(wider)
    if not producers:
        gap = (f"no tool is known to produce {goal_token!r}"
               + ("" if allow_derived else
                  " from declared outputs (derived edges refused)"))
        blocked: list[dict[str, Any]] = []
    else:
        reachable, depth, reach_unknown = _reachable(
            nodes, have_tokens, allow_derived, allow_widening)
        blocked = []
        for node in producers:
            missing = [t for t in node["declared_inputs"]
                       if not _satisfied(t, have_tokens,
                                         allow_widening)]
            producible = [t for t in missing
                          if _satisfied(t, reachable,
                                        allow_widening)]
            beyond_cap = [
                t for t in producible
                if min(depth[a] for a in reachable
                       if _satisfies(a, t, allow_widening))
                >= _MAX_STEPS_CAP]
            blocked.append({
                "tool": node["name"],
                "inputs_status": node["inputs_status"],
                "unknown_inputs": node["inputs_status"] == UNKNOWN,
                "missing_declared_inputs": missing,
                "producible_inputs": producible,
                "producible_ignoring_bound": producible,
                "producible_beyond_cap": beyond_cap,
                "reachable_unknown_input_tools": reach_unknown,
                "truly_missing_inputs": [t for t in missing
                                         if t not in producible],
            })
        if bound_limited:
            gap = (f"a chain to {goal_token!r} exists in "
                   f"{min_steps_needed} steps but exceeds "
                   f"max_steps={max_steps}")
        else:
            parts = []
            if any(b["truly_missing_inputs"] for b in blocked):
                parts.append(
                    "declared inputs no tool can produce from "
                    f"have={have_tokens} (named per producer)")
            if any(b["producible_beyond_cap"] for b in blocked):
                parts.append(
                    "some inputs are reachable only ignoring the "
                    f"step bound (lower-bound depth >= cap "
                    f"{_MAX_STEPS_CAP}), not within it")
            if not parts:
                parts.append(
                    f"no chain of <= {_MAX_STEPS_CAP} steps "
                    f"(cap; max_steps={max_steps}) satisfies "
                    f"the producers' declared inputs from "
                    f"have={have_tokens}; producible inputs are "
                    f"reachable ignoring the bound only")
            gap = (f"producers of {goal_token!r} exist but "
                   + "; ".join(parts))
    return {
        "ok": True, "action": "plan", "found": False,
        "goal": goal_token, "have": have_tokens,
        "max_steps": max_steps, "allow_derived": allow_derived,
        "allow_widening": allow_widening,
        "gap": gap, "blocked_producers": blocked,
        "bound_limited": bound_limited,
        "min_steps_needed": min_steps_needed,
        "graph_tools": len(nodes),
        "text": f"no chain to {goal_token}: {gap}",
    }


def _receipt(goal: str, have: list[str],
             chain: list[dict[str, Any]],
             nodes: list[dict[str, Any]],
             allow_derived: bool, already: bool = False,
             allow_widening: bool = False) -> dict[str, Any]:
    supplied: list[tuple[str, str]] = [(token, "have")
                                       for token in have]
    steps = []
    for index, node in enumerate(chain):
        steps.append(_step_receipt(node, supplied, allow_widening))
        for token in node["outputs"].value:
            supplied.append((token, f"step:{index}:{node['name']}"))
    widening_loss = [
        {"tool": s["tool"], **w}
        for s in steps for w in s["widened_inputs"]]
    derived_edges = sum(
        1 for s in steps if s["outputs_status"] == DERIVED)
    unknown_dims = sum(len(s["unknown_dimensions"]) for s in steps)
    body = {
        "goal": goal, "have": have, "allow_derived": allow_derived,
        "allow_widening": allow_widening,
        "widened_steps": [s["tool"] for s in steps
                          if s["widened_inputs"]],
        "widening_loss": widening_loss,
        "already_have": already, "steps": steps,
        "unknown_input_steps": [s["tool"] for s in steps
                                if s["unknown_inputs"]],
    }
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    plan_id = hashlib.sha256(canonical).hexdigest()
    names = " -> ".join(s["tool"] for s in steps) or "(already have)"
    return {
        "ok": True, "action": "plan", "found": True,
        "plan_id": plan_id, **body,
        "step_count": len(steps),
        "derived_edges": derived_edges,
        "unknown_dimensions": unknown_dims,
        "graph_tools": len(nodes),
        "text": f"chain to {goal}: {names} "
                f"({derived_edges} derived edge(s), "
                f"{unknown_dims} unknown dimension(s) named)",
    }


def _explain(specs: Any, tool: str) -> dict[str, Any]:
    name = str(tool or "").strip().lower()
    if not name:
        return _err("bad_input", "tool name is required for explain")
    for spec in specs:
        if str(getattr(spec, "name", "") or "").strip().lower() == name:
            name = str(getattr(spec, "name", "") or "")
            decls = graph_declarations_for(spec)
            return {
                "ok": True, "action": "explain", "tool": name,
                "capability": str(getattr(spec, "capability", "")
                                  or ""),
                "dimensions": {
                    d: {"status": decls[d].status,
                        "value": list(decls[d].value),
                        "rule": decls[d].rule}
                    for d in GRAPH_DIMENSIONS},
                "text": f"{name}: " + ", ".join(
                    f"{d}={decls[d].status}"
                    for d in GRAPH_DIMENSIONS),
            }
    return _err("not_found", f"no registered tool named {name!r}")


def _graph(specs: Any, goal: str) -> dict[str, Any]:
    spec_list = list(specs)
    census = graph_declaration_census(spec_list)
    out: dict[str, Any] = {
        "ok": True, "action": "graph", **census,
        "text": f"graph over {census['tools']} tools; declared "
                f"orphan inputs {census['declared_orphan_inputs']}, "
                f"dead-end outputs "
                f"{census['declared_dead_end_outputs']}",
    }
    token = str(goal or "").strip().lower()
    if token:
        producers = []
        for spec in spec_list:
            node = _node(spec)
            if any(_matches(p, token) for p in node["outputs"].value):
                producers.append({
                    "tool": node["name"],
                    "produces": list(node["outputs"].value),
                    "outputs_status": node["outputs"].status,
                    "outputs_rule": node["outputs"].rule,
                    "declared_inputs": list(node["declared_inputs"]),
                    "inputs_status": node["inputs_status"],
                    "unknown_inputs": node["inputs_status"] == UNKNOWN,
                })
        producers.sort(key=lambda p: p["tool"])
        out["goal"] = token
        out["producers"] = producers
    return out


_DEFAULT_SPECS_TTL_SECONDS = 60.0
_DEFAULT_SPECS_CACHE: tuple[float, list[Any]] | None = None


def _build_default_specs() -> list[Any]:
    from .registry import ToolRegistry

    registry = ToolRegistry()
    registry.register_builtins()
    return list(registry._tools.values())


def _default_specs(now: float | None = None) -> list[Any]:
    """Registry specs for the endpoint surface, TTL-cached.

    The cache expires so tools registered after the first endpoint
    call appear in plans instead of the first snapshot living for
    the whole process; the registry-tool path reads live specs.
    """
    global _DEFAULT_SPECS_CACHE
    moment = time.monotonic() if now is None else now
    if _DEFAULT_SPECS_CACHE is None or \
            moment - _DEFAULT_SPECS_CACHE[0] >= _DEFAULT_SPECS_TTL_SECONDS:
        _DEFAULT_SPECS_CACHE = (moment, _build_default_specs())
    return _DEFAULT_SPECS_CACHE[1]


def _bool_param(name: str, value: Any) -> bool | dict[str, Any]:
    if isinstance(value, str):
        word = value.strip().lower()
        if word in {"true", "1", "yes", "on"}:
            return True
        if word in {"false", "0", "no", "off"}:
            return False
        return _err("bad_input",
                    f"{name} must be true/false, got {value!r}")
    if not isinstance(value, bool):
        return _err("bad_input",
                    f"{name} must be a bool, got {value!r}")
    return value


def _json_param(name: str, value: Any) -> tuple[Any, Any]:
    if value is None or isinstance(value, dict):
        return value, None
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return None, _err("bad_input",
                              f"{name} must be a JSON object")
        if isinstance(parsed, dict):
            return parsed, None
    return None, _err("bad_input",
                      f"{name} must be a JSON object")


def composition(action: str = "plan", goal: str = "", have: str = "",
                tool: str = "", max_steps: int = 6,
                allow_derived: bool = True,
                allow_widening: bool = False,
                receipt: Any = None, caller_inputs: Any = None,
                brain_chain: Any = None, learned: Any = None,
                allow_unknown_inputs: bool = False,
                allow_non_idempotent: bool = False,
                allow_unknown_idempotency: bool = False,
                allow_money_cost: bool = False,
                allow_missing_caller_inputs: bool = False,
                specs: Any = None) -> dict[str, Any]:
    act = str(action or "plan").strip().lower()
    if act not in {"plan", "explain", "graph", "validate",
                   "dry_run", "goal_plan"}:
        return _err("bad_input",
                    "action must be plan|explain|graph|"
                    "validate|dry_run|goal_plan (execute and "
                    "execute_goal are brain-layer library only, "
                    "never a planner action)")
    flags: dict[str, bool] = {}
    for name, value in (
            ("allow_derived", allow_derived),
            ("allow_widening", allow_widening),
            ("allow_unknown_inputs", allow_unknown_inputs),
            ("allow_non_idempotent", allow_non_idempotent),
            ("allow_unknown_idempotency",
             allow_unknown_idempotency),
            ("allow_money_cost", allow_money_cost),
            ("allow_missing_caller_inputs",
             allow_missing_caller_inputs)):
        parsed = _bool_param(name, value)
        if isinstance(parsed, dict):
            return parsed
        flags[name] = parsed
    spec_list = list(specs) if specs is not None else _default_specs()
    if act == "plan":
        return plan_chain(spec_list, goal, have=have,
                          max_steps=max_steps,
                          allow_derived=flags["allow_derived"],
                          allow_widening=flags["allow_widening"])
    if act == "explain":
        return _explain(spec_list, tool or goal)
    if act == "graph":
        return _graph(spec_list, goal)
    if act == "goal_plan":
        learned_entry, learned_err = _json_param("learned", learned)
        if learned_err is not None:
            return learned_err
        from .composition_goal import plan_goal

        return plan_goal(
            spec_list, goal, have=have, brain_chain=brain_chain,
            learned=learned_entry, max_steps=max_steps,
            allow_derived=flags["allow_derived"],
            allow_widening=flags["allow_widening"])
    # validate / dry_run: an explicit receipt, or plan first
    # from goal/have so the surface is usable in plain words.
    plan, plan_err = _json_param("receipt", receipt)
    if plan_err is not None:
        return plan_err
    if plan is None:
        if not str(goal or "").strip():
            return _err("bad_input",
                        f"{act} needs a receipt or a goal to "
                        "plan first")
        plan = plan_chain(spec_list, goal, have=have,
                          max_steps=max_steps,
                          allow_derived=flags["allow_derived"],
                          allow_widening=flags["allow_widening"])
        if not plan.get("ok") or not plan.get("found"):
            return {**plan, "action": act, "ready": False,
                    "valid": False,
                    "text": f"{act} blocked: "
                            + str(plan.get("text") or
                                  plan.get("error") or "no plan")}
    from .composition_execution import dry_run, validate_receipt

    if act == "validate":
        return validate_receipt(plan, spec_list)
    supplied, supplied_err = _json_param("caller_inputs",
                                         caller_inputs)
    if supplied_err is not None:
        return supplied_err
    return dry_run(
        plan, spec_list, caller_inputs=supplied,
        allow_unknown_inputs=flags["allow_unknown_inputs"],
        allow_non_idempotent=flags["allow_non_idempotent"],
        allow_unknown_idempotency=flags[
            "allow_unknown_idempotency"],
        allow_money_cost=flags["allow_money_cost"],
        allow_missing_caller_inputs=flags[
            "allow_missing_caller_inputs"])


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "composition",
        description=(
            "Deterministic composition planner over the graph "
            "declarations census: chain tools by declared/derived "
            "artifact edges, with a receipt per step. Plain words: "
            "'plan a chain to media.artifact', 'what produces "
            "game.card', 'explain the graph declarations of "
            "card_arena', 'show the composition graph', 'dry-run a "
            "chain to social.post', 'check my brain chain to "
            "social.post'. Actions: "
            "plan (goal artifact token, have comma list, max_steps, "
            "allow_derived, allow_widening), explain (tool), "
            "graph (optional goal "
            "lists producers), validate (receipt JSON, or goal to "
            "plan first; re-validates against the live graph, "
            "plan_id recomputed, drift named), dry_run (receipt or "
            "goal, caller_inputs JSON names, explicit policy "
            "flags; simulates with named blockers, invokes "
            "nothing, caller values never echoed), goal_plan (goal, "
            "brain_chain tool names or learned entry JSON; "
            "proposal validated against the live graph, "
            "rejections named, deterministic replan on "
            "failure). Declared inputs "
            "are hard requirements; derived edges carry their "
            "rule; unknown inputs/dimensions are labelled on the "
            "receipt, never assumed away. Execution itself is "
            "brain-layer library only (composition_execution."
            "execute / composition_goal.execute_goal with a "
            "caller runner) — this tool never "
            "dispatches a step."
        ),
        capability=Capability.AGENT_PLAN,
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": False},
        metadata={"graph": {
            "inputs": ["artifact.goal", "artifact.have",
                       "plan.receipt", "chain.learned"],
            "outputs": ["plan.receipt", "graph.census",
                        "execution.receipt", "goal.receipt"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": ("str — plan|explain|graph|validate|"
                       "dry_run|goal_plan"),
            "goal": "str — artifact token to produce, e.g. media.artifact",
            "have": "str — comma list of artifact tokens already held",
            "tool": "str — tool name for explain",
            "max_steps": "int — chain bound 1..12 (default 6)",
            "allow_derived": "bool — chain on derived outputs too",
            "allow_widening": (
                "bool — explicitly allow a broader held/produced "
                "token to satisfy a narrower wanted one; every "
                "widened step names its specificity loss. "
                "Default false: satisfaction is directional"),
            "receipt": ("str — plan receipt JSON for validate/"
                        "dry_run; omit with a goal to plan first"),
            "caller_inputs": (
                "str — JSON object tool -> {param: value} for "
                "dry_run; only parameter names are reported, "
                "values never echoed"),
            "allow_unknown_inputs": (
                "bool — dry_run may pass unknown-input steps"),
            "allow_non_idempotent": (
                "bool — dry_run may pass declared "
                "non-idempotent steps"),
            "allow_unknown_idempotency": (
                "bool — dry_run may pass unknown-idempotency "
                "steps"),
            "allow_money_cost": (
                "bool — dry_run may pass money-cost steps"),
            "allow_missing_caller_inputs": (
                "bool — dry_run may pass steps missing caller "
                "inputs"),
            "brain_chain": (
                "str — goal_plan brain proposal, tool names "
                "'a -> b'; validated against the live graph, "
                "never trusted"),
            "learned": (
                "str — goal_plan learned entry JSON; id "
                "recomputed and chain re-validated live "
                "before reuse"),
        },
        examples=["plan a chain to media.artifact",
                  "what produces game.card",
                  "explain the graph declarations of card_arena",
                  "show the composition graph",
                  "dry-run a chain to social.post",
                  "check my brain chain to social.post"],
    )
    def composition_tool(action: str = "plan", goal: str = "",
                         have: str = "", tool: str = "",
                         max_steps: int = 6, allow_derived: bool = True,
                         allow_widening: bool = False,
                         receipt: str = "", caller_inputs: str = "",
                         brain_chain: str = "", learned: str = "",
                         allow_unknown_inputs: bool = False,
                         allow_non_idempotent: bool = False,
                         allow_unknown_idempotency: bool = False,
                         allow_money_cost: bool = False,
                         allow_missing_caller_inputs: bool = False
                         ) -> dict[str, Any]:
        specs = list(registry._tools.values()) \
            if hasattr(registry, "_tools") else None
        return composition(
            action=action, goal=goal, have=have, tool=tool,
            max_steps=max_steps, allow_derived=allow_derived,
            allow_widening=allow_widening,
            receipt=receipt or None,
            caller_inputs=caller_inputs or None,
            brain_chain=brain_chain or None,
            learned=learned or None,
            allow_unknown_inputs=allow_unknown_inputs,
            allow_non_idempotent=allow_non_idempotent,
            allow_unknown_idempotency=allow_unknown_idempotency,
            allow_money_cost=allow_money_cost,
            allow_missing_caller_inputs=allow_missing_caller_inputs,
            specs=specs)
