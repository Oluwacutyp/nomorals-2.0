"""Wave 2: brain-planned goal execution over composition receipts.

Wave 1 planned deterministically (``composition.plan_chain``) and
PR #35 added the execution half: live-graph receipt validation,
dry-run blockers, and runner execution with hash-chained step
receipts. This layer is where a brain actually drives a goal:

* The brain may PROPOSE a chain (tool names only). A proposal is
  never trusted: every step must exist in the live graph, chain
  on declared inputs under directional satisfaction (widening
  only as explicitly allowed and recorded), produce through
  declared outputs (derived only as allowed), contain no
  duplicate, dead, or post-goal step, and finish by producing
  the goal directionally. A valid brain chain is used as
  proposed — the brain's intent is priced against the
  deterministic optimum on the receipt, not silently replaced.
  An invalid proposal is rejected with named findings and the
  deterministic planner replans; the rejection rides the
  receipt, so a bad brain plan is data, not a silent swap.
* Execution goes through ``composition_execution.execute``
  unchanged: validated, dry-run-unblocked, or the runner is
  never called. This module dispatches nothing itself;
  capability gating stays with the runner owner.
* A completed, goal-reached execution becomes a LEARNED chain:
  goal, tool chain, plan/execution receipt ids, success and
  failure counts — hashes and names only, never caller values.
  Learned chains are proposals with provenance, not authority:
  reuse re-validates the chain against the LIVE graph and the
  caller's current ``have`` set, a tampered learned entry fails
  its id recompute, graph drift rejects it with findings, and
  a chain whose failures catch its successes is not reused.
  The store is in-memory with a JSON snapshot the caller owns;
  this module does no file IO, so persistence and host
  sovereignty stay with the brain layer.
* ``execute_goals`` runs goals sequentially, carrying produced
  artifacts forward, stopping at the first non-completed goal
  with the rest named skipped, goal receipts hash-chained.

The composition tool exposes ``goal_plan`` only (brain-chain /
learned-chain validation and planning). Goal execution is
brain-layer library only, exactly like ``execute``.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from typing import Any

from .composition import (
    _MAX_STEPS_CAP,
    _matches,
    _node,
    _receipt,
    _satisfies,
    _tokens,
    plan_chain,
)
from .composition_execution import execute as _execute_plan
from .graph_declarations import DERIVED, UNKNOWN

__all__ = [
    "LearnedChainStore",
    "execute_goal",
    "execute_goals",
    "learn_chain",
    "plan_goal",
    "validate_learned",
]

_MAX_GOALS = 12
_MAX_PROVENANCE = 20


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "text": message}


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _nodes(specs: Any) -> list[dict[str, Any]]:
    nodes = [_node(spec) for spec in specs]
    nodes = [n for n in nodes if n["name"]]
    nodes.sort(key=lambda n: n["name"])
    return nodes


def _parse_chain(raw: Any) -> list[str] | None:
    """Brain chain: list of tool names, or 'a -> b' / 'a,b' text."""
    if isinstance(raw, str):
        parts = raw.replace("->", ",").split(",")
        return [p.strip() for p in parts if p.strip()]
    if isinstance(raw, (list, tuple)):
        if not all(isinstance(p, str) for p in raw):
            return None
        return [p.strip() for p in raw if p.strip()]
    return None


def _validate_chain(chain: list[str], nodes: list[dict[str, Any]],
                    goal: str, have: list[str], max_steps: int,
                    allow_derived: bool,
                    allow_widening: bool
                    ) -> tuple[list[dict[str, Any]],
                               list[dict[str, Any]]]:
    """Findings + chain nodes; empty findings means usable."""
    by_name = {n["name"]: n for n in nodes}
    findings: list[dict[str, Any]] = []

    def find(kind: str, detail: str, step: int | None = None,
             tool: str = "") -> None:
        findings.append({"kind": kind, "step": step, "tool": tool,
                         "detail": detail})

    if not chain:
        find("empty_chain", "proposed chain has no steps")
        return findings, []
    if len(chain) > max_steps:
        find("over_step_bound",
             f"chain has {len(chain)} steps, bound is {max_steps}")
    seen: list[str] = []
    chain_nodes: list[dict[str, Any]] = []
    artifacts = list(have)
    for index, tool in enumerate(chain):
        if tool in seen:
            find("duplicate_tool", "a tool may not repeat in a "
                                   "chain", step=index, tool=tool)
        seen.append(tool)
        node = by_name.get(tool)
        if node is None:
            find("tool_gone", "tool does not exist in the live "
                              "graph", step=index, tool=tool)
            continue
        chain_nodes.append(node)
        if not node["outputs"].value:
            find("no_known_outputs",
                 "tool is not known to produce any artifact",
                 step=index, tool=tool)
        elif node["outputs"].status == DERIVED and not allow_derived:
            find("derived_not_allowed",
                 "step produces via a derived edge the caller "
                 "refused", step=index, tool=tool)
        for token in node["declared_inputs"]:
            if not any(_satisfies(a, token, allow_widening)
                       for a in artifacts):
                find("input_unsupplied",
                     f"declared input {token!r} is not supplied "
                     "by have or an earlier step under "
                     "directional satisfaction",
                     step=index, tool=tool)
        if node["outputs"].value and all(
                any(_matches(a, produced) for a in artifacts)
                for produced in node["outputs"].value):
            find("redundant_step",
                 "step produces only artifacts already held; "
                 "running it is an unpriced side effect",
                 step=index, tool=tool)
        artifacts.extend(node["outputs"].value)
        if index < len(chain) - 1 and any(
                _matches(p, goal) for p in node["outputs"].value):
            find("goal_before_final",
                 "goal already produced before the final step; "
                 "later steps are unpriced side effects",
                 step=index, tool=tool)
    if chain:
        last = by_name.get(chain[-1])
        if last is None or not any(
                _matches(p, goal) for p in last["outputs"].value):
            find("goal_not_produced",
                 "final step does not produce the goal "
                 "directionally", step=len(chain) - 1,
                 tool=chain[-1])
    if chain_nodes and len(chain_nodes) == len(chain):
        # Dead steps: produce nothing the goal or a later
        # declared input consumes. A later unknown-input step
        # may consume anything, so it keeps earlier steps live.
        for index, node in enumerate(chain_nodes[:-1]):
            later = chain_nodes[index + 1:]
            wanted = {t for n in later
                      for t in n["declared_inputs"]}
            useful = any(
                _satisfies(p, w, allow_widening)
                for p in node["outputs"].value for w in wanted)
            if not useful and not any(
                    n["inputs_status"] == UNKNOWN for n in later):
                find("dead_step",
                     "step produces nothing a later step or the "
                     "goal consumes", step=index,
                     tool=node["name"])
    return findings, chain_nodes


def _learned_id(goal: str, chain: list[str], plan_id: str) -> str:
    return _hash({"goal": goal, "chain": chain,
                  "plan_id": plan_id})


def learn_chain(plan: Any, execution: Any) -> dict[str, Any]:
    """Learned entry from a completed execution, or a refusal.

    Only a completed, goal-reached execution of exactly this
    plan teaches anything. Blocked/failed/contract receipts and
    mismatched plan ids are refused with the reason named.
    """
    if not isinstance(plan, dict) or not isinstance(execution, dict):
        return _err("bad_input",
                    "learn_chain needs plan and execution "
                    "receipt objects")
    if execution.get("status") != "completed" or \
            execution.get("goal_reached") is not True:
        return _err("not_learnable",
                    "only a completed, goal-reached execution "
                    f"teaches a chain; status is "
                    f"{execution.get('status')!r}")
    if execution.get("plan_id") != plan.get("plan_id"):
        return _err("not_learnable",
                    "execution plan_id does not match the plan "
                    "receipt")
    chain = [s.get("tool") for s in plan.get("steps") or []
             if isinstance(s, dict)]
    if not chain or execution.get("executed") != chain:
        return _err("not_learnable",
                    "executed steps do not match the plan steps")
    goal = str(plan.get("goal") or "")
    return {
        "ok": True,
        "learned_id": _learned_id(goal, chain,
                                  str(plan.get("plan_id") or "")),
        "goal": goal,
        "chain": chain,
        "plan_id": plan.get("plan_id"),
        "execution_ids": [execution.get("execution_id")],
        "successes": 1,
        "failures": 0,
        "last_status": "completed",
    }


def validate_learned(entry: Any, specs: Any, have: Any = (),
                     max_steps: int = 6,
                     allow_derived: bool = True,
                     allow_widening: bool = False
                     ) -> dict[str, Any]:
    """Re-validate a learned entry against the live graph."""
    if not isinstance(entry, dict):
        return _err("bad_input",
                    "learned entry must be an object")
    findings: list[dict[str, Any]] = []
    goal = str(entry.get("goal") or "").strip().lower()
    chain = _parse_chain(entry.get("chain"))
    if not goal:
        findings.append({"kind": "bad_goal", "step": None,
                         "tool": "", "detail": "entry goal is "
                         "missing"})
    if chain is None or not chain:
        findings.append({"kind": "bad_chain", "step": None,
                         "tool": "", "detail": "entry chain is "
                         "not a list of tool names"})
        chain = []
    if goal and chain and entry.get("learned_id") != _learned_id(
            goal, chain, str(entry.get("plan_id") or "")):
        findings.append({"kind": "learned_id_mismatch",
                         "step": None, "tool": "",
                         "detail": "learned_id does not recompute "
                         "from goal/chain/plan_id; entry was "
                         "edited"})
    successes = entry.get("successes")
    failures = entry.get("failures")
    for key, value in (("successes", successes),
                       ("failures", failures)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0:
            findings.append({"kind": "bad_counts", "step": None,
                             "tool": "", "detail": f"{key} must "
                             f"be a non-negative int, got "
                             f"{value!r}"})
    if isinstance(successes, int) and isinstance(failures, int) \
            and not isinstance(successes, bool) \
            and not isinstance(failures, bool) \
            and successes <= failures:
        findings.append({"kind": "failures_caught_successes",
                         "step": None, "tool": "",
                         "detail": f"successes {successes} <= "
                         f"failures {failures}; chain is not "
                         "reused until it earns trust back"})
    nodes = _nodes(specs)
    chain_findings, _ = _validate_chain(
        chain, nodes, goal, _tokens(have), max_steps,
        allow_derived, allow_widening) if goal and chain else ([], [])
    findings.extend(chain_findings)
    valid = not findings
    return {
        "ok": True, "action": "validate_learned", "valid": valid,
        "goal": goal, "chain": chain,
        "learned_id": entry.get("learned_id"),
        "findings": findings,
        "text": (f"learned chain to {goal} still valid: "
                 + " -> ".join(chain) if valid else
                 f"learned chain to {goal} INVALID: "
                 f"{len(findings)} finding(s), first "
                 f"{findings[0]['kind']}"),
    }


class LearnedChainStore:
    """In-memory learned chains; caller owns persistence.

    ``snapshot()`` is JSON-serializable (names and hashes only);
    ``restore`` re-checks every entry's id before trusting it.
    """

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def record(self, plan: Any, execution: Any) -> dict[str, Any]:
        learned = learn_chain(plan, execution)
        if not learned.get("ok"):
            return learned
        with self._lock:
            entry = self._entries.get(learned["learned_id"])
            if entry is None:
                entry = {k: learned[k] for k in (
                    "learned_id", "goal", "chain", "plan_id",
                    "execution_ids", "successes", "failures",
                    "last_status")}
                self._entries[entry["learned_id"]] = entry
            else:
                entry["successes"] += 1
                entry["last_status"] = "completed"
                for eid in learned["execution_ids"]:
                    if eid not in entry["execution_ids"]:
                        entry["execution_ids"].append(eid)
                entry["execution_ids"] = \
                    entry["execution_ids"][-_MAX_PROVENANCE:]
            return {"ok": True, "learned": dict(entry)}

    def record_failure(self, plan: Any,
                       execution: Any) -> dict[str, Any]:
        """Count a failed/contract execution against its chain.

        Blocked executions never ran, so they teach nothing and
        are refused here rather than counted.
        """
        if not isinstance(plan, dict) \
                or not isinstance(execution, dict):
            return _err("bad_input",
                        "record_failure needs plan and "
                        "execution receipt objects")
        status = execution.get("status")
        if status not in ("failed", "contract_violation"):
            return _err("not_learnable",
                        f"status {status!r} does not count "
                        "against a chain; only failed / "
                        "contract_violation executions do")
        if execution.get("plan_id") != plan.get("plan_id"):
            return _err("not_learnable",
                        "execution plan_id does not match the "
                        "plan receipt")
        chain = [s.get("tool") for s in plan.get("steps") or []
                 if isinstance(s, dict)]
        if not chain:
            return _err("not_learnable", "plan has no steps")
        goal = str(plan.get("goal") or "")
        learned_id = _learned_id(goal, chain,
                                 str(plan.get("plan_id") or ""))
        with self._lock:
            entry = self._entries.get(learned_id)
            if entry is None:
                entry = {
                    "learned_id": learned_id, "goal": goal,
                    "chain": chain, "plan_id": plan.get("plan_id"),
                    "execution_ids": [], "successes": 0,
                    "failures": 0, "last_status": status,
                }
                self._entries[learned_id] = entry
            entry["failures"] += 1
            entry["last_status"] = status
            return {"ok": True, "learned": dict(entry)}

    def lookup(self, goal: str) -> list[dict[str, Any]]:
        token = str(goal or "").strip().lower()
        with self._lock:
            entries = [dict(e) for e in self._entries.values()
                       if e["goal"] == token]
        entries.sort(key=lambda e: (-e["successes"],
                                    e["failures"],
                                    tuple(e["chain"])))
        return entries

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            entries = [dict(e) for e in self._entries.values()]
        entries.sort(key=lambda e: (e["goal"], tuple(e["chain"])))
        return {"version": 1, "entries": entries}

    @classmethod
    def restore(cls, snapshot: Any) -> LearnedChainStore:
        if not isinstance(snapshot, dict) \
                or snapshot.get("version") != 1 \
                or not isinstance(snapshot.get("entries"), list):
            raise ValueError(
                "snapshot must be {version: 1, entries: [...]}")
        store = cls()
        for entry in snapshot["entries"]:
            if not isinstance(entry, dict):
                raise ValueError("snapshot entry is not an object")
            chain = _parse_chain(entry.get("chain"))
            goal = str(entry.get("goal") or "").strip().lower()
            if not goal or not chain or entry.get("learned_id") \
                    != _learned_id(goal, chain,
                                   str(entry.get("plan_id") or "")):
                raise ValueError(
                    "snapshot entry learned_id does not "
                    "recompute; refusing tampered store")
            for key in ("successes", "failures"):
                value = entry.get(key)
                if isinstance(value, bool) \
                        or not isinstance(value, int) or value < 0:
                    raise ValueError(
                        f"snapshot entry {key} is not a "
                        "non-negative int")
            store._entries[entry["learned_id"]] = {
                "learned_id": entry["learned_id"], "goal": goal,
                "chain": chain, "plan_id": entry.get("plan_id"),
                "execution_ids": list(
                    entry.get("execution_ids") or []
                )[-_MAX_PROVENANCE:],
                "successes": entry["successes"],
                "failures": entry["failures"],
                "last_status": str(entry.get("last_status") or ""),
            }
        return store


def plan_goal(specs: Any, goal: str, have: Any = (),
              brain_chain: Any = None, learned: Any = None,
              store: LearnedChainStore | None = None,
              max_steps: int = 6, allow_derived: bool = True,
              allow_widening: bool = False) -> dict[str, Any]:
    """Plan one goal: brain proposal, learned chain, or replan.

    Order: explicit brain chain, then explicit learned entry,
    then store candidates for the goal, then the deterministic
    planner. Every rejection is named on the receipt.
    """
    goal_token = str(goal or "").strip().lower()
    if not goal_token:
        return _err("bad_input", "goal artifact token is required")
    if isinstance(max_steps, bool) \
            or not isinstance(max_steps, int) \
            or not 1 <= max_steps <= _MAX_STEPS_CAP:
        return _err("bad_input",
                    f"max_steps must be an integer "
                    f"1..{_MAX_STEPS_CAP}, got {max_steps!r}")
    for name, value in (("allow_derived", allow_derived),
                        ("allow_widening", allow_widening)):
        if not isinstance(value, bool):
            return _err("bad_input",
                        f"{name} must be a bool, got {value!r}")
    have_tokens = _tokens(have)
    nodes = _nodes(specs)
    deterministic = plan_chain(
        specs, goal_token, have=have_tokens, max_steps=max_steps,
        allow_derived=allow_derived,
        allow_widening=allow_widening)
    findings: list[dict[str, Any]] = []
    source = "deterministic"
    plan: dict[str, Any] | None = None
    learned_id = None

    def try_chain(chain: list[str], origin: str) -> bool:
        nonlocal plan, source
        chain_findings, chain_nodes = _validate_chain(
            chain, nodes, goal_token, have_tokens, max_steps,
            allow_derived, allow_widening)
        for finding in chain_findings:
            findings.append({"origin": origin, **finding})
        if chain_findings:
            return False
        plan = _receipt(goal_token, have_tokens, chain_nodes,
                        nodes, allow_derived,
                        allow_widening=allow_widening)
        source = origin
        return True

    if deterministic.get("already_have"):
        plan, source = deterministic, "already_have"
        if brain_chain is not None:
            findings.append({
                "origin": "brain", "kind": "redundant_chain",
                "step": None, "tool": "",
                "detail": "goal already held; brain chain not "
                          "run"})
    elif brain_chain is not None:
        chain = _parse_chain(brain_chain)
        if chain is None:
            return _err("bad_input",
                        "brain_chain must be a list of tool "
                        "names or 'a -> b' text")
        try_chain(chain, "brain")
    if plan is None and learned is not None:
        verdict = validate_learned(
            learned, specs, have=have_tokens,
            max_steps=max_steps, allow_derived=allow_derived,
            allow_widening=allow_widening)
        if not verdict.get("ok"):
            return verdict
        if verdict["goal"] != goal_token:
            findings.append({
                "origin": "learned", "kind": "goal_mismatch",
                "step": None, "tool": "",
                "detail": f"learned entry is for "
                          f"{verdict['goal']!r}, not "
                          f"{goal_token!r}"})
        elif verdict["valid"] and try_chain(verdict["chain"],
                                            "learned"):
            learned_id = verdict["learned_id"]
        else:
            for finding in verdict["findings"]:
                findings.append({"origin": "learned", **finding})
    if plan is None and store is not None:
        for entry in store.lookup(goal_token):
            verdict = validate_learned(
                entry, specs, have=have_tokens,
                max_steps=max_steps, allow_derived=allow_derived,
                allow_widening=allow_widening)
            if verdict["valid"] and try_chain(verdict["chain"],
                                              "learned"):
                learned_id = verdict["learned_id"]
                break
            for finding in verdict["findings"]:
                findings.append({"origin": "learned", **finding})
    if plan is None:
        plan, source = deterministic, "deterministic"
    optimal = deterministic.get("step_count") \
        if deterministic.get("found") else None
    body = {
        "goal": goal_token, "have": have_tokens, "source": source,
        "plan_id": plan.get("plan_id"),
        "found": plan.get("found") is True,
        "learned_id": learned_id,
        "findings": findings,
    }
    return {
        "ok": True, "action": "goal_plan",
        "goal_plan_id": _hash(body),
        **body,
        "plan": plan,
        "optimal_step_count": optimal,
        "step_count": plan.get("step_count"),
        "brain_step_count": len(_parse_chain(brain_chain) or [])
        if brain_chain is not None else None,
        "text": (f"goal {goal_token}: source={source}, "
                 + str(plan.get("text") or "")
                 + (f"; {len(findings)} rejection finding(s) "
                    "named" if findings else "")),
    }


def execute_goal(specs: Any, goal: str,
                 runner: Callable[..., Any] | None = None,
                 have: Any = (), brain_chain: Any = None,
                 learned: Any = None,
                 store: LearnedChainStore | None = None,
                 caller_inputs: Any = None,
                 prior_execution: Any = None,
                 allow_replay: bool = False,
                 max_steps: int = 6, allow_derived: bool = True,
                 allow_widening: bool = False,
                 **policy_raw: Any) -> dict[str, Any]:
    """Plan (brain/learned/deterministic) then execute one goal.

    Gap, blocked, invalid, and replay-refused goals never call
    the runner. Completed executions are learned into ``store``
    when one is supplied; failed/contract executions count
    against their chain there.
    """
    if not callable(runner):
        return _err("bad_input",
                    "execute_goal requires a callable runner; "
                    "the composition layer never dispatches "
                    "tools itself")
    planned = plan_goal(
        specs, goal, have=have, brain_chain=brain_chain,
        learned=learned, store=store, max_steps=max_steps,
        allow_derived=allow_derived,
        allow_widening=allow_widening)
    if not planned.get("ok"):
        return planned
    plan = planned["plan"]
    base = {
        "ok": True, "action": "execute_goal",
        "goal": planned["goal"], "have": planned["have"],
        "source": planned["source"],
        "goal_plan_id": planned["goal_plan_id"],
        "plan_id": plan.get("plan_id"),
        "findings": planned["findings"],
        "plan": plan,
    }
    if not planned["found"]:
        body = {**base, "status": "gap", "executed": [],
                "goal_reached": False, "learned": None,
                "execution": None,
                "artifacts": planned["have"]}
        return {**body,
                "goal_execution_id": _hash(
                    {"goal_plan_id": planned["goal_plan_id"],
                     "status": "gap"}),
                "text": f"goal {planned['goal']}: no chain; "
                        "runner never called. "
                        + str(plan.get("text") or "")}
    execution = _execute_plan(
        plan, specs, runner=runner, caller_inputs=caller_inputs,
        prior_execution=prior_execution,
        allow_replay=allow_replay, **policy_raw)
    if not execution.get("ok"):
        return execution
    learned_entry = None
    if store is not None:
        if execution["status"] == "completed":
            recorded = store.record(plan, execution)
            learned_entry = recorded.get("learned")
        elif execution["status"] in ("failed",
                                     "contract_violation"):
            recorded = store.record_failure(plan, execution)
            learned_entry = recorded.get("learned")
    artifacts = execution.get("artifacts") or planned["have"]
    return {
        **base,
        "status": execution["status"],
        "executed": execution.get("executed") or [],
        "goal_reached": execution.get("goal_reached") is True,
        "dry_run_id": execution.get("dry_run_id"),
        "execution_id": execution.get("execution_id"),
        "execution": execution,
        "learned": learned_entry,
        "artifacts": artifacts,
        "goal_execution_id": _hash({
            "goal_plan_id": planned["goal_plan_id"],
            "execution_id": execution.get("execution_id"),
            "status": execution["status"],
            "learned_id": (learned_entry or {}).get("learned_id"),
        }),
        "text": f"goal {planned['goal']} via "
                f"{planned['source']}: {execution['status']}",
    }


def execute_goals(specs: Any, goals: Any,
                  runner: Callable[..., Any] | None = None,
                  have: Any = (), brain_chains: Any = None,
                  store: LearnedChainStore | None = None,
                  caller_inputs: Any = None,
                  max_steps: int = 6, allow_derived: bool = True,
                  allow_widening: bool = False,
                  **policy_raw: Any) -> dict[str, Any]:
    """Sequential goals, artifacts carried, receipts chained.

    Stops at the first goal that does not complete (or is not
    already held); remaining goals are named ``skipped``, never
    silently dropped and never run.
    """
    if not callable(runner):
        return _err("bad_input",
                    "execute_goals requires a callable runner")
    if isinstance(goals, str):
        goal_list = _tokens(goals)
    elif isinstance(goals, (list, tuple)) and all(
            isinstance(g, str) for g in goals):
        goal_list = [g.strip().lower() for g in goals if g.strip()]
    else:
        return _err("bad_input",
                    "goals must be a list of artifact tokens")
    if not goal_list:
        return _err("bad_input", "at least one goal is required")
    if len(goal_list) > _MAX_GOALS:
        return _err("bad_input",
                    f"at most {_MAX_GOALS} goals per run, got "
                    f"{len(goal_list)}")
    if brain_chains is not None and not isinstance(
            brain_chains, dict):
        return _err("bad_input",
                    "brain_chains must map goal -> chain")
    artifacts = _tokens(have)
    receipts: list[dict[str, Any]] = []
    prev_hash = _hash({"goals": goal_list, "have": artifacts})
    status = "completed"
    for index, goal in enumerate(goal_list):
        if status != "completed":
            record = {"index": index, "goal": goal,
                      "status": "skipped", "prev_hash": prev_hash}
            record["goal_hash"] = _hash(record)
            prev_hash = record["goal_hash"]
            receipts.append(record)
            continue
        out = execute_goal(
            specs, goal, runner=runner, have=artifacts,
            brain_chain=(brain_chains or {}).get(goal),
            store=store, caller_inputs=caller_inputs,
            max_steps=max_steps, allow_derived=allow_derived,
            allow_widening=allow_widening, **policy_raw)
        if not out.get("ok"):
            return out
        record = {
            "index": index, "goal": goal,
            "status": out["status"], "source": out["source"],
            "goal_execution_id": out["goal_execution_id"],
            "plan_id": out["plan_id"],
            "executed": out["executed"],
            "artifacts_after": out["artifacts"],
            "prev_hash": prev_hash,
        }
        record["goal_hash"] = _hash(record)
        prev_hash = record["goal_hash"]
        receipts.append({**record, "receipt": out})
        artifacts = out["artifacts"]
        if out["status"] not in ("completed", "already_have"):
            status = out["status"]
    return {
        "ok": True, "action": "execute_goals", "status": status,
        "goals": goal_list, "receipts": receipts,
        "artifacts": artifacts,
        "goals_execution_id": _hash({
            "goals": goal_list, "status": status,
            "chain_head": prev_hash}),
        "text": f"{len(goal_list)} goal(s): {status}",
    }
