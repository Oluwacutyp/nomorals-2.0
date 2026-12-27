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
    "debt", "debt_ratchet",
)
_MAX_JSON_CHARS = 1_000_000
_STR_FIELDS = (
    "action", "ballots", "packet", "policy", "author_seat",
    "subject", "base", "ours", "theirs", "sources", "baseline",
    "today",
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


def merge_gate(action: str = "status", ballots: str = "",
               packet: str = "", policy: str = "advisory",
               author_seat: str = "", subject: str = "",
               base: str = "", ours: str = "", theirs: str = "",
               sources: str = "", baseline: str = "",
               today: str = "") -> dict[str, Any]:
    """Dispatch one merge-gate action.  See module docstring."""
    given = {
        "action": action, "ballots": ballots, "packet": packet,
        "policy": policy, "author_seat": author_seat,
        "subject": subject, "base": base, "ours": ours,
        "theirs": theirs, "sources": sources,
        "baseline": baseline, "today": today,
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
            "debt markers'. Actions: "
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
                       "code.module", "code.sources"],
            "outputs": ["verdict.synthesis", "merge.decision",
                        "code.merged", "debt.scan"],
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
                        "(debt_ratchet)",
            "today": "str — YYYY-MM-DD override (debt)",
        },
        examples=["synthesize these seat verdicts",
                  "judge this merge packet",
                  "semantic merge these modules",
                  "scan for debt markers"],
    )
    def merge_gate_tool(action: str = "status", ballots: str = "",
                        packet: str = "", policy: str = "advisory",
                        author_seat: str = "", subject: str = "",
                        base: str = "", ours: str = "",
                        theirs: str = "", sources: str = "",
                        baseline: str = "",
                        today: str = "") -> dict[str, Any]:
        return merge_gate(
            action=action, ballots=ballots, packet=packet,
            policy=policy, author_seat=author_seat,
            subject=subject, base=base, ours=ours, theirs=theirs,
            sources=sources, baseline=baseline, today=today)
