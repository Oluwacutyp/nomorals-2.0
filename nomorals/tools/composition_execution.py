"""Composition execution layer: graph-validated receipts, dry-run,
and runner execution over a PR #19 plan receipt.

The planner (``composition.plan_chain``) plans; it does not
execute, and its receipt is only as true as the graph at plan
time. This layer is the missing half, with the same honesty
rules:

* ``validate_receipt`` re-validates a plan receipt against the
  LIVE graph before anything runs: the ``plan_id`` is recomputed
  from the canonical receipt body (a tampered or hand-edited
  receipt fails), every step's tool must still exist with the
  same capability, produces, inputs status, caller inputs and
  cost/latency/idempotency/surfaces declarations the receipt
  claims (drift is named per field, never silently re-planned),
  declared inputs must be supplied by ``have`` or an earlier
  step under the same directional satisfaction the planner used
  (widening only where the receipt recorded it, with its loss),
  derived edges only where the receipt allowed them, and the
  goal must actually be produced (or already held).
* ``dry_run`` simulates the validated chain without invoking
  anything: artifacts before/after per step, caller-input
  parameter NAMES supplied/missing (values are never echoed —
  a caller input may be a key), and named blockers: missing
  caller inputs, unknown-input steps, non-idempotent or
  unknown-idempotency steps, and money-cost steps each block
  unless the caller explicitly allows that class. Derived
  edges, widening losses and unknown dimensions ride as
  warnings. The dry-run receipt id is deterministic.
* ``execute`` runs a validated, unblocked chain through a
  caller-supplied ``runner`` — this module never dispatches a
  tool itself, so capability gating stays with the brain /
  mission layer that owns the runner. A blocked or invalid
  receipt never reaches the runner. Each step's actually
  produced artifacts are contract-checked against the declared
  produces (a subtype of a declared token is fine; an
  undeclared artifact, or a missing artifact a later step
  consumes, stops the chain as a contract violation). Failure
  stops the chain; remaining steps are named skipped, never
  silently dropped. Step receipts are hash-chained
  (``prev_hash`` -> ``step_hash``) and the final execution
  receipt id binds plan, policy and outcomes — no timestamps
  inside any hash. Re-executing a completed plan whose steps
  are not all declared idempotent is refused when the prior
  execution receipt is presented, unless explicitly allowed.

The composition tool exposes ``validate`` / ``dry_run`` only.
``execute`` is library-only for the brain layer: a planner tool
holding ``agent.plan`` must not become an executor by accident.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from .composition import _matches, _node, _satisfies, _widening
from .graph_declarations import DERIVED, GRAPH_DIMENSIONS, UNKNOWN

__all__ = ["dry_run", "execute", "validate_receipt"]

_RECEIPT_BODY_KEYS = (
    "goal", "have", "allow_derived", "allow_widening",
    "widened_steps", "widening_loss", "already_have", "steps",
    "unknown_input_steps",
)
_POLICY_KEYS = (
    "allow_unknown_inputs", "allow_non_idempotent",
    "allow_unknown_idempotency", "allow_money_cost",
    "allow_missing_caller_inputs",
)


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "text": message}


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True,
                      separators=(",", ":")).encode()


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _policy(raw: dict[str, Any]) -> dict[str, bool] | None:
    policy: dict[str, bool] = {}
    for key in _POLICY_KEYS:
        value = raw.get(key, False)
        if not isinstance(value, bool):
            return None
        policy[key] = value
    return policy


def _caller_input_names(caller_inputs: Any) -> dict[str, list[str]]:
    """Parameter names per tool; values are never retained."""
    names: dict[str, list[str]] = {}
    if not isinstance(caller_inputs, dict):
        return names
    for tool, supplied in caller_inputs.items():
        if isinstance(supplied, (dict, list, tuple)):
            names[str(tool)] = sorted(str(k) for k in supplied)
    return names


def validate_receipt(receipt: Any, specs: Any,
                     allow_derived: bool | None = None
                     ) -> dict[str, Any]:
    """Re-validate a plan receipt against the live graph."""
    if not isinstance(receipt, dict):
        return _err("bad_input",
                    "receipt must be a plan receipt object, got "
                    f"{type(receipt).__name__}")
    if allow_derived is not None and not isinstance(allow_derived, bool):
        return _err("bad_input",
                    "allow_derived must be a bool, got "
                    f"{allow_derived!r}")
    findings: list[dict[str, Any]] = []

    def find(kind: str, detail: str, step: int | None = None,
             tool: str = "") -> None:
        findings.append({"kind": kind, "step": step, "tool": tool,
                         "detail": detail})

    for key in (*_RECEIPT_BODY_KEYS, "plan_id", "found"):
        if key not in receipt:
            find("missing_field", f"receipt has no {key!r}")
    if receipt.get("found") is not True:
        find("not_a_plan", "receipt found is not true; a gap "
                           "receipt is not executable")
    goal = receipt.get("goal")
    have = receipt.get("have")
    steps = receipt.get("steps")
    if not isinstance(goal, str) or not goal:
        find("bad_goal", f"goal must be a non-empty token, got {goal!r}")
        goal = ""
    if not isinstance(have, list) or not all(
            isinstance(h, str) for h in have or []):
        find("bad_have", "have must be a list of artifact tokens")
        have = []
    if not isinstance(steps, list):
        find("bad_steps", "steps must be a list")
        steps = []
    receipt_allow_derived = receipt.get("allow_derived")
    receipt_allow_widening = receipt.get("allow_widening")
    for key, value in (("allow_derived", receipt_allow_derived),
                       ("allow_widening", receipt_allow_widening),
                       ("already_have", receipt.get("already_have"))):
        if not isinstance(value, bool):
            find("bad_flag", f"{key} must be a bool, got {value!r}")
    if allow_derived is False and receipt_allow_derived is True:
        find("derived_refused",
             "receipt chained on derived edges; caller refuses them")
    # plan_id binds the canonical body: any edit breaks it.
    if all(key in receipt for key in _RECEIPT_BODY_KEYS):
        body = {key: receipt[key] for key in _RECEIPT_BODY_KEYS}
        try:
            recomputed = _hash(body)
        except (TypeError, ValueError):
            recomputed = ""
            find("unhashable_receipt",
                 "receipt body is not canonical JSON")
        if recomputed and receipt.get("plan_id") != recomputed:
            find("plan_id_mismatch",
                 "plan_id does not recompute from the receipt "
                 "body; the receipt was edited or is stale")
    if receipt.get("step_count") is not None and \
            receipt.get("step_count") != len(steps):
        find("step_count_mismatch",
             f"step_count {receipt.get('step_count')!r} != "
             f"{len(steps)} steps")

    nodes = {}
    for spec in specs:
        node = _node(spec)
        if node["name"]:
            nodes[node["name"]] = node

    supplied: list[tuple[str, str]] = [(t, "have") for t in have]
    artifacts = set(have)
    seen_tools: list[str] = []
    derived_edges = 0
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            find("bad_step", "step is not an object", step=index)
            continue
        tool = step.get("tool")
        if not isinstance(tool, str) or not tool:
            find("bad_step", "step tool is missing", step=index)
            continue
        if tool in seen_tools:
            find("duplicate_tool",
                 "a tool may not repeat in a chain",
                 step=index, tool=tool)
        seen_tools.append(tool)
        node = nodes.get(tool)
        if node is None:
            find("tool_gone",
                 "tool no longer exists in the live graph",
                 step=index, tool=tool)
            continue
        decls = node["decls"]
        live = {
            "capability": node["capability"],
            "produces": list(node["outputs"].value),
            "outputs_status": node["outputs"].status,
            "outputs_rule": node["outputs"].rule,
            "inputs_status": node["inputs_status"],
            "unknown_inputs": node["inputs_status"] == UNKNOWN,
            "caller_inputs": list(node["caller_inputs"]),
            "unknown_dimensions": [d for d in GRAPH_DIMENSIONS
                                   if decls[d].status == UNKNOWN],
        }
        for dimension in ("cost", "latency", "idempotency",
                          "surfaces"):
            live[dimension] = list(decls[dimension].value)
            live[f"{dimension}_status"] = decls[dimension].status
        for field, live_value in live.items():
            if step.get(field) != live_value:
                find("graph_drift",
                     f"{field} receipt={step.get(field)!r} "
                     f"live={live_value!r}",
                     step=index, tool=tool)
        if node["outputs"].status == DERIVED:
            derived_edges += 1
            if receipt_allow_derived is not True:
                find("derived_not_allowed",
                     "step produces via a derived edge the "
                     "receipt did not allow",
                     step=index, tool=tool)
        consumes = step.get("consumes")
        if not isinstance(consumes, dict):
            find("bad_consumes", "consumes must be an object",
                 step=index, tool=tool)
            consumes = {}
        declared = list(node["declared_inputs"])
        if sorted(consumes) != sorted(declared):
            find("consumes_mismatch",
                 f"consumes {sorted(consumes)} != declared "
                 f"inputs {sorted(declared)}",
                 step=index, tool=tool)
        widened = step.get("widened_inputs")
        if not isinstance(widened, list):
            find("bad_widened", "widened_inputs must be a list",
                 step=index, tool=tool)
            widened = []
        widened_wanted = {w.get("wanted") for w in widened
                          if isinstance(w, dict)}
        for token in declared:
            source = consumes.get(token)
            supplier_tokens = [t for t, s in supplied if s == source]
            if source != "have" and not (
                    isinstance(source, str)
                    and source.startswith("step:")
                    and supplier_tokens):
                find("bad_supplier",
                     f"input {token!r} supplier {source!r} is "
                     "not have or an earlier step",
                     step=index, tool=tool)
                continue
            # Detect with widening on, judge with the receipt's
            # own flag: a broader-only supplier is silent
            # widening, not merely unsupplied.
            held = [t for t in supplier_tokens
                    if _satisfies(t, token, True)]
            if not held:
                find("input_unsupplied",
                     f"declared input {token!r} is not supplied "
                     f"by {source!r} under directional "
                     "satisfaction",
                     step=index, tool=tool)
                continue
            if all(_widening(t, token) for t in held):
                if receipt_allow_widening is not True:
                    find("silent_widening",
                         f"input {token!r} only satisfied by a "
                         "broader token without allow_widening",
                         step=index, tool=tool)
                elif token not in widened_wanted:
                    find("unrecorded_widening",
                         f"widened input {token!r} has no "
                         "specificity-loss record on the step",
                         step=index, tool=tool)
        for entry in widened:
            if not isinstance(entry, dict) or not entry.get("loss"):
                find("bad_widened",
                     "widened entry without a named loss",
                     step=index, tool=tool)
        artifacts |= set(node["outputs"].value)
        for token in node["outputs"].value:
            supplied.append((token, f"step:{index}:{tool}"))
    if receipt.get("unknown_input_steps") != [
            s.get("tool") for s in steps if isinstance(s, dict)
            and s.get("unknown_inputs")]:
        find("unknown_steps_mismatch",
             "unknown_input_steps does not match the steps")
    if receipt.get("widened_steps") != [
            s.get("tool") for s in steps if isinstance(s, dict)
            and s.get("widened_inputs")]:
        find("widened_steps_mismatch",
             "widened_steps does not match the steps")
    already = receipt.get("already_have") is True
    if already:
        if steps:
            find("already_have_with_steps",
                 "already_have receipt must have no steps")
        if goal and not any(_matches(h, goal) for h in have):
            find("already_have_false",
                 "have does not directionally satisfy the goal")
    elif goal:
        last = steps[-1] if steps and isinstance(steps[-1], dict) \
            else {}
        if not any(_matches(p, goal)
                   for p in last.get("produces") or []):
            find("goal_not_produced",
                 "final step does not produce the goal "
                 "directionally")
    valid = not findings
    return {
        "ok": True, "action": "validate", "valid": valid,
        "plan_id": receipt.get("plan_id"), "goal": goal,
        "have": have, "step_count": len(steps),
        "derived_edges": derived_edges,
        "findings": findings,
        "text": (f"receipt valid: {len(steps)} step(s) to {goal}"
                 if valid else
                 f"receipt INVALID: {len(findings)} finding(s), "
                 f"first {findings[0]['kind']}: "
                 f"{findings[0]['detail']}"),
    }


def dry_run(receipt: Any, specs: Any, caller_inputs: Any = None,
            **policy_raw: Any) -> dict[str, Any]:
    """Simulate a validated chain; invoke nothing."""
    policy = _policy(policy_raw)
    if policy is None:
        return _err("bad_input",
                    "policy flags must be bools: "
                    + ", ".join(_POLICY_KEYS))
    validation = validate_receipt(receipt, specs)
    if not validation.get("ok"):
        return validation
    supplied_names = _caller_input_names(caller_inputs)
    steps_out: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []
    if not validation["valid"]:
        blockers.append({"kind": "invalid_receipt",
                         "detail": validation["text"]})
    artifacts = set(receipt.get("have") or [])
    for index, step in enumerate(receipt.get("steps") or []):
        tool = step["tool"]
        step_blockers: list[str] = []
        warnings: list[str] = []
        required = [c.split(":", 1)[0]
                    for c in step.get("caller_inputs") or []]
        missing = [p for p in required
                   if p not in supplied_names.get(tool, [])]
        if missing and not policy["allow_missing_caller_inputs"]:
            step_blockers.append(
                f"missing caller inputs {missing} for {tool}")
        if step.get("unknown_inputs") and \
                not policy["allow_unknown_inputs"]:
            step_blockers.append(
                f"{tool} inputs are unknown; execution "
                "requirements are undeclared")
        idempotency = step.get("idempotency") or []
        if idempotency == ["false"] and \
                not policy["allow_non_idempotent"]:
            step_blockers.append(
                f"{tool} is declared non-idempotent")
        if step.get("idempotency_status") == UNKNOWN and \
                not policy["allow_unknown_idempotency"]:
            step_blockers.append(
                f"{tool} idempotency is unknown")
        if "money" in (step.get("cost") or []) and \
                not policy["allow_money_cost"]:
            step_blockers.append(f"{tool} cost class is money")
        if step.get("outputs_status") == DERIVED:
            warnings.append(
                f"derived edge via {step.get('outputs_rule')}")
        for entry in step.get("widened_inputs") or []:
            warnings.append(entry.get("loss", "widened input"))
        if step.get("unknown_dimensions"):
            warnings.append(
                "unknown dimensions "
                + ",".join(step["unknown_dimensions"]))
        before = sorted(artifacts)
        if not step_blockers and validation["valid"]:
            artifacts |= set(step.get("produces") or [])
        steps_out.append({
            "index": index, "tool": tool,
            "status": ("blocked" if step_blockers
                       or not validation["valid"] else "would_run"),
            "consumes": step.get("consumes") or {},
            "produces": step.get("produces") or [],
            "caller_inputs_required": required,
            "caller_inputs_supplied":
                [p for p in required if p not in missing],
            "caller_inputs_missing": missing,
            "artifacts_before": before,
            "artifacts_after": sorted(artifacts),
            "blockers": step_blockers, "warnings": warnings,
        })
        for detail in step_blockers:
            blockers.append({"kind": "step_blocked", "step": index,
                             "tool": tool, "detail": detail})
    goal = receipt.get("goal") or ""
    goal_reached = any(_matches(a, goal) for a in artifacts)
    ready = validation["valid"] and not blockers and (
        goal_reached or receipt.get("already_have") is True)
    body = {
        "plan_id": receipt.get("plan_id"), "goal": goal,
        "policy": policy,
        "caller_input_names": supplied_names,
        "steps": [{k: s[k] for k in ("index", "tool", "status",
                                     "produces",
                                     "caller_inputs_missing",
                                     "blockers")}
                  for s in steps_out],
        "ready": ready,
    }
    return {
        "ok": True, "action": "dry_run", "ready": ready,
        "dry_run_id": _hash(body),
        "plan_id": receipt.get("plan_id"), "goal": goal,
        "already_have": receipt.get("already_have") is True,
        "goal_reached_simulated": goal_reached,
        "policy": policy, "validation": validation,
        "steps": steps_out, "blockers": blockers,
        "invoked": [],
        "text": (f"dry-run ready: {len(steps_out)} step(s) to "
                 f"{goal}, nothing invoked" if ready else
                 f"dry-run blocked: {len(blockers)} blocker(s), "
                 "nothing invoked"),
    }


def execute(receipt: Any, specs: Any,
            runner: Callable[..., Any] | None = None,
            caller_inputs: Any = None,
            prior_execution: Any = None,
            allow_replay: bool = False,
            **policy_raw: Any) -> dict[str, Any]:
    """Execute a validated chain through the caller's runner.

    ``runner(tool, step, artifacts, caller_inputs_for_tool)``
    returns a dict; ``produces``/``artifacts`` names the artifact
    tokens actually produced. This module dispatches nothing.
    """
    if not callable(runner):
        return _err("bad_input",
                    "execute requires a callable runner; the "
                    "composition layer never dispatches tools "
                    "itself")
    if not isinstance(allow_replay, bool):
        return _err("bad_input",
                    f"allow_replay must be a bool, got "
                    f"{allow_replay!r}")
    dry = dry_run(receipt, specs, caller_inputs=caller_inputs,
                  **policy_raw)
    if not dry.get("ok"):
        return dry
    base = {
        "ok": True, "action": "execute",
        "plan_id": receipt.get("plan_id"),
        "goal": receipt.get("goal"),
        "dry_run_id": dry["dry_run_id"],
    }
    if dry["already_have"]:
        return {**base, "status": "already_have", "executed": [],
                "steps": [], "goal_reached": True,
                "execution_id": _hash({**base,
                                       "status": "already_have"}),
                "text": "goal already held; nothing executed"}
    if not dry["ready"]:
        return {**base, "status": "blocked", "executed": [],
                "steps": dry["steps"], "blockers": dry["blockers"],
                "goal_reached": False,
                "execution_id": _hash({**base, "status": "blocked",
                                       "blockers": dry["blockers"]}),
                "text": "blocked before execution; runner "
                        "never called"}
    if isinstance(prior_execution, dict) and not allow_replay and \
            prior_execution.get("plan_id") == receipt.get("plan_id") \
            and prior_execution.get("status") == "completed" and \
            not all((s.get("idempotency") == ["true"])
                    for s in receipt.get("steps") or []):
        return {**base, "status": "replay_refused", "executed": [],
                "steps": [], "goal_reached": False,
                "execution_id": _hash({**base,
                                       "status": "replay_refused"}),
                "text": "prior completed execution of this plan "
                        "presented and steps are not all declared "
                        "idempotent; pass allow_replay to re-run"}
    supplied = caller_inputs if isinstance(caller_inputs, dict) \
        else {}
    artifacts = set(receipt.get("have") or [])
    steps = receipt.get("steps") or []
    later_consumes = [set((s.get("consumes") or {}).keys())
                      for s in steps]
    executed: list[str] = []
    steps_out: list[dict[str, Any]] = []
    prev_hash = str(receipt.get("plan_id") or "")
    status = "completed"
    for index, step in enumerate(steps):
        tool = step["tool"]
        if status != "completed":
            steps_out.append({"index": index, "tool": tool,
                              "status": "skipped",
                              "prev_hash": prev_hash})
            continue
        try:
            result = runner(tool, dict(step), frozenset(artifacts),
                            supplied.get(tool) or {})
        except Exception as exc:  # runner failure is data here
            result = {"ok": False,
                      "error": f"{type(exc).__name__}: {exc}"[:400]}
        if not isinstance(result, dict):
            result = {"ok": False,
                      "error": "runner returned "
                               f"{type(result).__name__}, not dict"}
        produced_raw = result.get("produces",
                                  result.get("artifacts") or [])
        produced = [str(p).strip().lower() for p in produced_raw] \
            if isinstance(produced_raw, (list, tuple)) else []
        declared = step.get("produces") or []
        undeclared = [p for p in produced
                      if not any(_matches(p, d) for d in declared)]
        needed_later = set().union(*later_consumes[index + 1:]) \
            if index + 1 < len(steps) else set()
        if index == len(steps) - 1:
            needed_later.add(receipt.get("goal") or "")
        missing_needed = [
            d for d in declared
            if any(_satisfies(d, n, receipt.get("allow_widening")
                              is True) or _matches(d, n)
                   for n in needed_later)
            and not any(_matches(p, d) for p in produced)]
        missing_unused = [
            d for d in declared if d not in missing_needed
            and not any(_matches(p, d) for p in produced)]
        if result.get("ok") is False:
            step_status = "failed"
            status = "failed"
        elif undeclared or missing_needed:
            step_status = "contract_violation"
            status = "contract_violation"
        else:
            step_status = "completed"
            artifacts |= set(produced)
            executed.append(tool)
        record = {
            "index": index, "tool": tool, "status": step_status,
            "produced": produced, "undeclared_produced": undeclared,
            "missing_needed": missing_needed,
            "missing_unused": missing_unused,
            "error": str(result.get("error") or "")[:400]
                     if step_status == "failed" else "",
            "result_keys": sorted(str(k) for k in result),
            "artifacts_after": sorted(artifacts),
            "prev_hash": prev_hash,
        }
        record["step_hash"] = _hash(record)
        prev_hash = record["step_hash"]
        steps_out.append(record)
    goal = receipt.get("goal") or ""
    goal_reached = status == "completed" and any(
        _matches(a, goal) for a in artifacts)
    if status == "completed" and not goal_reached:
        status = "contract_violation"
    return {
        **base, "status": status, "executed": executed,
        "steps": steps_out, "goal_reached": goal_reached,
        "artifacts": sorted(artifacts),
        "execution_id": _hash({"plan_id": base["plan_id"],
                               "dry_run_id": dry["dry_run_id"],
                               "status": status,
                               "chain_head": prev_hash}),
        "text": (f"executed {len(executed)}/{len(steps)} step(s) "
                 f"to {goal}: {status}"),
    }
