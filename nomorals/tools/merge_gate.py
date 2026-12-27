"""Reachable door for the coding-loop gate organs (536/545/558 wiring).

Workshop 9 ``agents/verdict_synthesis``, workshop 12
``agents/semantic_merge`` and workshop 23 ``agents/debt_markers``
landed as pure slices wired into library doors
(``agents/merge_packet.evaluate_merge_packet``,
``agents/patch.apply_semantic_merge``,
``security/audit_repo`` debt-markers check), but no registered
tool, CLI command or department intent reached those doors: the
organs were library-only.  This module is the brain/http surface.

Actions (all pure, read-only, deterministic; nothing here merges,
writes files, posts, or authorizes a gate):

* ``status`` — organs, doors and honesty pins, named.
* ``verdict`` — ``synthesize_verdicts`` over seat ballots JSON;
  author seat excluded by name, abstain never counts, tie is
  ``no_decision`` (PR536).
* ``packet`` — ``evaluate_merge_packet`` over a packet JSON.
  Caller-supplied ``verified`` facts are *not* accepted here:
  everything through this door is author-asserted and caps at
  ``sandboxed``; verified facts stay with the wiring layer that
  actually fetched GitHub/CI/live state (PR895/PR536).
* ``semantic_merge`` — ``merge_python`` over base/ours/theirs
  Python sources; conflict/bad input returns no merged text and
  writes nothing (the writing door stays
  ``agents/patch.apply_semantic_merge``, library-only) (PR545).
* ``debt`` — ``scan_debt_markers`` over a path->text JSON map;
  unaccountable/overdue markers named path:line, raw comment
  text never echoed (PR558).
* ``debt_ratchet`` — scan plus ``check_ratchet`` against a
  baseline JSON; a new marker regresses even when total falls.
* ``review_plan`` — ``plan_review`` over a change-set JSON
  (deterministic_review, PR676 Alibaba OCR port): selection,
  grouping and per-file rules decided before dispatch, stale
  head refused with zero packets, no-rule-match named partial.
* ``review_anchor`` — ``anchor_comments`` over a plan JSON plus
  comments JSON at an exact head; sibling-packet snippets are
  refused, never relocated across the isolation wall.
* ``capability_solve`` — ``solve_capability_gap`` over request +
  inventory JSON (capability_gap, PR736): compose / build /
  honest-blocker. Inventory may be an organ list, or a registry
  adapter object ``{"tool_names": [...], "provides": {...}}``
  whose names become registered/trusted/ok organs.
* ``capability_ledger`` — ``check_ledger`` tighten-only ratchet
  over baseline/current verdict maps; regression named.
* ``capability_baseline_check`` — ratchet ``current`` against a
  persisted baseline document (``agents/capability_ledger``,
  slice 4): schema/provenance/digest validated, tampering named.
* ``capability_baseline_propose`` — tighten-only baseline update
  proposal (improvements/new named, missing retained, regression
  refused with no proposal).  Read-only: persisting stays the
  library door (``save_baseline``/``update_baseline_file``).
* ``review_repo_plan`` — repo door (OCR slice 3): build the
  change set from a GitHub compare payload, a PR object + files
  list, or a unified git diff (``agents/review_changeset``),
  then ``plan_review`` it in one step.  Patch-missing/truncated,
  pagination-cap and compare-ceiling incompleteness is named and
  downgrades a ready plan to partial; the built change set (and
  its patch text) is never echoed back through this door.

Garbage is refused by field name (``bad_input``), never defaulted
and never echoed: JSON parse failures name the field only, so a
secret-shaped payload cannot republish through an error.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["merge_gate", "register", "MERGE_GATE_ACTIONS"]

MERGE_GATE_ACTIONS = (
    "status", "verdict", "packet", "semantic_merge",
    "debt", "debt_ratchet", "review_plan", "review_anchor",
    "capability_solve", "capability_ledger",
    "capability_baseline_check", "capability_baseline_propose",
    "review_repo_plan",
)
_MAX_JSON_CHARS = 1_000_000
_STR_FIELDS = (
    "action", "ballots", "packet", "policy", "author_seat",
    "subject", "base", "ours", "theirs", "sources", "baseline",
    "today", "request", "inventory", "constraints", "plan",
    "comments", "head_sha", "current",
)


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "field": field, "error": detail}


def _parse_json(raw: str, field: str, kind: type):
    """Parsed JSON of the required kind, or a named refusal."""
    if not raw.strip():
        return None, _bad(field, f"{field} JSON is required")
    if len(raw) > _MAX_JSON_CHARS:
        return None, _bad(
            field, f"{field} exceeds {_MAX_JSON_CHARS} chars; "
                   "refused before parse, not echoed")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None, _bad(field, f"{field} is not valid JSON")
    if not isinstance(value, kind):
        return None, _bad(
            field, f"{field} must be a JSON {kind.__name__}, "
                   f"got {type(value).__name__}")
    return value, None


def _inventory_adapter(value: Any):
    """Organ list as-is, or registry adapter object -> organ list."""
    if isinstance(value, list):
        return value, None
    if not isinstance(value, dict):
        return None, _bad("inventory", "inventory must be a JSON "
                          "list or registry adapter object")
    names = value.get("tool_names")
    provides = value.get("provides", {})
    if not isinstance(names, list) or not all(
            isinstance(n, str) and n.strip() for n in names):
        return None, _bad("inventory", "tool_names must be a list "
                          "of non-empty strings")
    if not isinstance(provides, dict) or not all(
            isinstance(v, list) and all(
                isinstance(x, str) and x.strip() for x in v)
            for v in provides.values()):
        return None, _bad("inventory", "provides must map name to "
                          "a list of non-empty strings")
    unknown = sorted(set(provides) - set(names))
    if unknown:
        return None, _bad("inventory", "provides names not in "
                          f"tool_names: {unknown}")
    return [{"name": n, "provides": list(provides.get(n, [])),
             "state": "registered", "trust": "trusted",
             "health": "ok", "credential": "none"}
            for n in names], None


def merge_gate(action: str = "status", ballots: str = "",
               packet: str = "", policy: str = "advisory",
               author_seat: str = "", subject: str = "",
               base: str = "", ours: str = "", theirs: str = "",
               sources: str = "", baseline: str = "",
               today: str = "", request: str = "",
               inventory: str = "", constraints: str = "",
               plan: str = "", comments: str = "",
               head_sha: str = "",
               current: str = "") -> dict[str, Any]:
    """Dispatch one merge-gate action.  See module docstring."""
    given = {
        "action": action, "ballots": ballots, "packet": packet,
        "policy": policy, "author_seat": author_seat,
        "subject": subject, "base": base, "ours": ours,
        "theirs": theirs, "sources": sources,
        "baseline": baseline, "today": today,
        "request": request, "inventory": inventory,
        "constraints": constraints, "plan": plan,
        "comments": comments, "head_sha": head_sha,
        "current": current,
    }
    for field in _STR_FIELDS:
        if not isinstance(given[field], str):
            return _bad(field, f"{field} must be str, got "
                               f"{type(given[field]).__name__}")
    if action not in MERGE_GATE_ACTIONS:
        return _bad("action", f"unknown action {action!r}; "
                              f"expected one of {MERGE_GATE_ACTIONS}")
    if action == "status":
        return {
            "ok": True, "action": "status",
            "organs": {
                "verdict_synthesis": "agents.verdict_synthesis"
                                     " (PR536)",
                "semantic_merge": "agents.semantic_merge (PR545)",
                "debt_markers": "agents.debt_markers (PR558)",
                "merge_packet": "agents.merge_packet (PR895)",
                "deterministic_review":
                    "agents.deterministic_review (PR676)",
                "capability_gap": "agents.capability_gap (PR736)",
                "capability_ledger":
                    "agents.capability_ledger (slice 4)",
                "review_changeset":
                    "agents.review_changeset (OCR slice 3)",
            },
            "actions": list(MERGE_GATE_ACTIONS),
            "read_only": True, "writes": False, "merges": False,
            "gating_authorized": False,
            "verified_facts": "not_accepted_asserted_only",
            "live_proven": False,
        }
    if action == "verdict":
        parsed, err = _parse_json(ballots, "ballots", list)
        if err:
            return err
        from ..agents.verdict_synthesis import synthesize_verdicts
        result = synthesize_verdicts(
            parsed, subject=subject or None,
            author_seat=author_seat or None)
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result}
    if action == "packet":
        parsed, err = _parse_json(packet, "packet", dict)
        if err:
            return err
        from ..agents.merge_packet import evaluate_merge_packet
        result = evaluate_merge_packet(
            parsed, policy=policy or "advisory")
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result,
                "verified_facts": "not_supplied_asserted_only"}
    if action == "semantic_merge":
        from ..agents.semantic_merge import merge_python
        result = merge_python(base, ours, theirs)
        return {"ok": result.get("verdict") == "merged",
                "action": action, "result": result,
                "written": None}
    if action == "review_plan":
        parsed, err = _parse_json(request, "request", dict)
        if err:
            return err
        from ..agents.deterministic_review import plan_review
        result = plan_review(parsed)
        return {"ok": result.get("status") in ("ready", "partial"),
                "action": action, "result": result}
    if action == "review_anchor":
        parsed_plan, err = _parse_json(plan, "plan", dict)
        if err:
            return err
        parsed_comments, err = _parse_json(
            comments, "comments", list)
        if err:
            return err
        from ..agents.deterministic_review import anchor_comments
        result = anchor_comments(parsed_plan, parsed_comments,
                                 head_sha)
        return {"ok": result.get("status") in
                ("anchored", "partial"),
                "action": action, "result": result}
    if action == "review_repo_plan":
        parsed, err = _parse_json(request, "request", dict)
        if err:
            return err
        options = {}
        if constraints.strip():
            options, err = _parse_json(
                constraints, "constraints", dict)
            if err:
                return err
        from ..agents.deterministic_review import plan_review
        from ..agents.review_changeset import build_review_request
        built = build_review_request(parsed, options or None)
        if built.get("status") == "bad_input":
            return {"ok": False, "action": action,
                    "result": built}
        plan = plan_review(built["change_set"])
        status = plan.get("status")
        if built["incomplete"] and status == "ready":
            # A patchless/truncated/capped change set is never a
            # clean ready plan, however well it grouped.
            status = "partial"
            plan = {**plan, "status": "partial",
                    "detail": "change set incomplete (named in "
                              "incomplete); " + plan.get(
                                  "detail", "")}
        return {"ok": status in ("ready", "partial"),
                "action": action, "result": plan,
                "source": built["source"],
                "incomplete": built["incomplete"],
                "counts": built["counts"]}
    if action == "capability_solve":
        parsed_req, err = _parse_json(request, "request", dict)
        if err:
            return err
        if not inventory.strip():
            return _bad("inventory", "inventory JSON is required")
        if len(inventory) > _MAX_JSON_CHARS:
            return _bad("inventory", "inventory exceeds cap; "
                        "refused before parse, not echoed")
        try:
            raw_inventory = json.loads(inventory)
        except (ValueError, RecursionError):
            return _bad("inventory", "inventory is not valid JSON")
        organs, err = _inventory_adapter(raw_inventory)
        if err:
            return err
        parsed_constraints = {}
        if constraints.strip():
            parsed_constraints, err = _parse_json(
                constraints, "constraints", dict)
            if err:
                return err
        from ..agents.capability_gap import solve_capability_gap
        result = solve_capability_gap(
            parsed_req, organs, parsed_constraints or None)
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result}
    if action in ("capability_baseline_check",
                  "capability_baseline_propose"):
        parsed_base, err = _parse_json(baseline, "baseline", dict)
        if err:
            return err
        parsed_current, err = _parse_json(current, "current", dict)
        if err:
            return err
        from ..agents.capability_ledger import (
            check_baseline, propose_baseline_update)
        if action == "capability_baseline_check":
            result = check_baseline(parsed_base, parsed_current)
            ok = result.get("verdict") == "ledger_ok"
        else:
            result = propose_baseline_update(
                parsed_base, parsed_current, head_sha=head_sha)
            ok = result.get("verdict") in (
                "baseline_update_ready", "baseline_unchanged")
        return {"ok": ok, "action": action, "result": result,
                "written": None}
    if action == "capability_ledger":
        parsed_base, err = _parse_json(baseline, "baseline", dict)
        if err:
            return err
        parsed_current, err = _parse_json(current, "current", dict)
        if err:
            return err
        from ..agents.capability_gap import check_ledger
        result = check_ledger(parsed_base, parsed_current)
        return {"ok": result.get("verdict") == "ledger_ok",
                "action": action, "result": result}
    # debt / debt_ratchet
    parsed, err = _parse_json(sources, "sources", dict)
    if err:
        return err
    from ..agents.debt_markers import check_ratchet, scan_debt_markers
    scan = scan_debt_markers(parsed, today=today or None)
    if action == "debt":
        return {"ok": scan.get("verdict") in ("clean", "debt_found"),
                "action": action, "result": scan}
    base_parsed, err = _parse_json(baseline, "baseline", dict)
    if err:
        return err
    ratchet = check_ratchet(scan, base_parsed, today=today or None)
    return {"ok": ratchet.get("verdict") == "ok",
            "action": action, "result": ratchet, "scan": scan}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "merge_gate",
        description=(
            "Coding-loop merge gate over the workshop organs: "
            "deterministic seat-verdict synthesis (author "
            "excluded, abstain never counts, tie is no_decision), "
            "exact-head merge-packet evaluation (asserted "
            "evidence caps at sandboxed; verified facts are not "
            "accepted through this door), semantic three-way "
            "merge for Python modules (disjoint definitions "
            "merge, same-definition edits conflict by name, "
            "nothing written), and accountable TODO/FIXME/HACK/"
            "XXX debt-marker scan plus ratchet (new marker "
            "regresses even when total falls). Pure, read-only, "
            "never merges or authorizes a gate. Plain words: "
            "'synthesize these seat verdicts', 'judge this merge "
            "packet', 'semantic merge these modules', 'scan for "
            "debt markers', 'plan this review "
            "deterministically', 'anchor these review comments', "
            "'can we compose this capability', 'check the "
            "capability ledger', 'check the capability baseline', "
            "'propose a capability baseline update', "
            "'plan this repo change "
            "deterministically'. Actions: "
            + ", ".join(MERGE_GATE_ACTIONS)),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            name: Capability.VERIFY_RUN
            for name in MERGE_GATE_ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": False},
        metadata={"graph": {
            "inputs": ["verdict.ballots", "merge.packet",
                       "code.module", "code.sources",
                       "review.changeset", "review.repo_payload",
                       "capability.request",
                       "capability.inventory",
                       "capability.baseline"],
            "outputs": ["verdict.synthesis", "merge.decision",
                        "code.merged", "debt.scan",
                        "review.packets", "capability.verdict",
                        "capability.ledger"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(MERGE_GATE_ACTIONS),
            "ballots": "str — seat ballots JSON list (verdict)",
            "packet": "str — merge packet JSON object (packet)",
            "policy": "str — advisory|strict (packet)",
            "author_seat": "str — author seat excluded (verdict)",
            "subject": "str — subject label (verdict)",
            "base": "str — base Python source (semantic_merge)",
            "ours": "str — ours Python source (semantic_merge)",
            "theirs": "str — theirs Python source "
                      "(semantic_merge)",
            "sources": "str — path->text JSON object (debt)",
            "baseline": "str — debt baseline JSON object "
                        "(debt_ratchet) or capability baseline "
                        "document (capability_baseline_*)",
            "today": "str — YYYY-MM-DD override (debt)",
            "request": "str — change-set, repo payload (compare/"
                       "pull_request+files/diff) or capability "
                       "request JSON object (review_plan/"
                       "review_repo_plan/capability_solve)",
            "inventory": "str — organ list or registry adapter "
                         "JSON (capability_solve)",
            "constraints": "str — constraints/options JSON "
                           "object (capability_solve/"
                           "review_repo_plan rules+globs+caps)",
            "plan": "str — review plan JSON object "
                    "(review_anchor)",
            "comments": "str — comments JSON list "
                        "(review_anchor)",
            "head_sha": "str — exact current head SHA "
                        "(review_anchor) or proposed baseline "
                        "head (capability_baseline_propose)",
            "current": "str — current ledger JSON object "
                       "(capability_ledger/"
                       "capability_baseline_*)",
        },
        examples=["synthesize these seat verdicts",
                  "judge this merge packet",
                  "semantic merge these modules",
                  "scan for debt markers",
                  "plan this review deterministically",
                  "anchor these review comments",
                  "can we compose this capability",
                  "check the capability ledger",
                  "check the capability baseline",
                  "propose a capability baseline update",
                  "plan this repo change deterministically"],
    )
    def merge_gate_tool(action: str = "status", ballots: str = "",
                        packet: str = "", policy: str = "advisory",
                        author_seat: str = "", subject: str = "",
                        base: str = "", ours: str = "",
                        theirs: str = "", sources: str = "",
                        baseline: str = "",
                        today: str = "", request: str = "",
                        inventory: str = "",
                        constraints: str = "", plan: str = "",
                        comments: str = "", head_sha: str = "",
                        current: str = "") -> dict[str, Any]:
        return merge_gate(
            action=action, ballots=ballots, packet=packet,
            policy=policy, author_seat=author_seat,
            subject=subject, base=base, ours=ours, theirs=theirs,
            sources=sources, baseline=baseline, today=today,
            request=request, inventory=inventory,
            constraints=constraints, plan=plan,
            comments=comments, head_sha=head_sha,
            current=current)
