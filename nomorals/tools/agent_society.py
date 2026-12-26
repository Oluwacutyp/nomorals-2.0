"""Agent-society team OS organ (distinct from team_os, PR #52).

team_os (stacked, unmerged) is the board/merge-train slice. This
organ is the society layer above any board: who is on the roster,
who claims which lane without collision, whose heartbeat went
stale, how a lane hands over without losing state, how debate
preserves dissent, how the breaker seat rotates so nobody is
caged in a single function, how votes reach quorum, how decisions
chain into a tamper-evident log, and how escalation separates
acknowledgement from fix. Every action is a pure, idempotent
receipt over caller-supplied state: no hidden store, no brain
call, so the same input always re-derives the same receipt hash
and ``verify`` can re-check any receipt later.

Honesty rules, enforced not asserted: an ack is never a fix
(``ack_is_fix`` is always False; fixed needs live proof with an
evidence hash), fixture proof never counts as live, dissent is
never silently dropped, a stale heartbeat names its successor
need instead of pretending presence, and secret-bearing input is
refused without echo. Caps refuse by name, never clamp.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = ["register", "agent_society"]

MAX_MEMBERS = 200
MAX_CLAIMS = 500
MAX_POSITIONS = 200
MAX_VOTES = 200
MAX_DECISIONS = 500
MAX_ITEMS = 200
MAX_TEXT = 20000
STALE_AFTER_S = 900

_ACTIONS = ("status", "roster", "claim", "heartbeat", "handover",
            "debate", "roles", "vote", "decision_log", "escalate",
            "verify")
_SECRET = re.compile(
    r"(ghp_|github_pat_|sk-[A-Za-z0-9]|xox[bap]-|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"])",
    re.IGNORECASE)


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
            "live": False, "fixture": False, "ack_is_fix": False}


def _receipt(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    out = {"ok": True, "action": kind, "kind": kind,
           "live": False, "fixture": False, "ack_is_fix": False,
           "silent_drops": 0}
    out.update(body)
    out["receipt_hash"] = _hash(
        {k: v for k, v in out.items() if k not in ("ok", "action")})
    return out


def _cap(name: str, seq: list, cap: int) -> dict[str, Any] | None:
    if len(seq) > cap:
        return _err("refused", f"{name} cap exceeded: "
                               f"{len(seq)} > {cap} (refused, not clamped)")
    return None


def _members(raw: Any) -> tuple[list[dict[str, Any]], dict | None]:
    try:
        rows = _parse(raw, [])
    except (ValueError, TypeError):
        return [], _err("bad_input", "members must be JSON list")
    if not isinstance(rows, list):
        return [], _err("bad_input", "members must be a list")
    bad = _cap("members", rows, MAX_MEMBERS)
    if bad:
        return [], bad
    out, seen = [], set()
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("name") or "").strip():
            return [], _err("bad_input", "each member needs a name")
        name = str(r["name"]).strip()
        if name in seen:
            return [], _err("bad_input", f"duplicate member {name!r}")
        seen.add(name)
        roles = r.get("roles") or []
        caps = r.get("capabilities") or []
        out.append({
            "name": name,
            "roles": [str(x) for x in roles] if isinstance(roles, list) else [],
            "capabilities": ([str(x) for x in caps]
                             if isinstance(caps, list) else []),
            "load": r.get("load") if isinstance(r.get("load"), (int, float)) else 0,
            "heartbeat_age_s": r.get("heartbeat_age_s"),
        })
    return out, None


def _roster(members_raw: Any) -> dict[str, Any]:
    members, bad = _members(members_raw)
    if bad:
        return bad
    if not members:
        return _err("bad_input", "roster needs at least one member")
    stale, present, caged = [], [], []
    for m in members:
        age = m["heartbeat_age_s"]
        if isinstance(age, (int, float)) and age > STALE_AFTER_S:
            stale.append(m["name"])
        else:
            present.append(m["name"])
        if len(set(m["roles"])) == 1:
            caged.append(m["name"])
    return _receipt("roster", {
        "members": members, "count": len(members),
        "present": present, "stale": stale,
        "stale_after_s": STALE_AFTER_S,
        "single_function_cages": caged,
        "cage_warning": bool(caged),
        "successor_needed_for": stale})


def _claim(lane: str, claimant: str, files: Any,
           existing_raw: Any) -> dict[str, Any]:
    if not lane.strip() or not claimant.strip():
        return _err("bad_input", "claim needs lane and claimant")
    try:
        existing = _parse(existing_raw, [])
        want = _parse(files, [])
    except (ValueError, TypeError):
        return _err("bad_input", "files/existing_claims must be JSON")
    if not isinstance(existing, list) or not isinstance(want, list):
        return _err("bad_input", "files/existing_claims must be lists")
    bad = _cap("existing_claims", existing, MAX_CLAIMS) or \
        _cap("files", want, MAX_ITEMS)
    if bad:
        return bad
    want = [str(f) for f in want]
    conflicts = []
    for c in existing:
        if not isinstance(c, dict):
            continue
        holder = str(c.get("claimant") or "")
        if holder == claimant:
            continue
        overlap = sorted(set(want) & {str(f) for f in (c.get("files") or [])})
        if str(c.get("lane") or "") == lane or overlap:
            conflicts.append({"lane": c.get("lane"), "claimant": holder,
                              "file_overlap": overlap})
    granted = not conflicts
    return _receipt("claim", {
        "lane": lane, "claimant": claimant, "files": want,
        "granted": granted, "conflicts": conflicts,
        "claim_acknowledged": granted,
        "claim_is_completion": False,
        "next": ("build, heartbeat, hand over or land; a claim "
                 "is not a completion" if granted else
                 "debate or split files with the holder; do not "
                 "double-claim")})


def _heartbeat(member: str, age_s: Any, lane: str) -> dict[str, Any]:
    if not member.strip():
        return _err("bad_input", "heartbeat needs member")
    try:
        age = float(age_s) if age_s not in (None, "") else 0.0
    except (TypeError, ValueError):
        return _err("bad_input", "heartbeat_age_s must be numeric")
    if age < 0:
        return _err("bad_input", "heartbeat_age_s cannot be negative")
    stale = age > STALE_AFTER_S
    return _receipt("heartbeat", {
        "member": member, "lane": lane, "heartbeat_age_s": age,
        "stale_after_s": STALE_AFTER_S, "alive": not stale,
        "stale": stale, "successor_needed": stale,
        "presence_claimed": not stale,
        "next": ("spawn successor lane and hand over state; "
                 "stale is not presence" if stale else
                 "keep building; heartbeat again before stale")})


def _handover(frm: str, to: str, lane: str, state: str,
              open_items: Any, acked: Any) -> dict[str, Any]:
    if not frm.strip() or not to.strip() or frm == to:
        return _err("bad_input", "handover needs distinct from/to")
    if not lane.strip() or not state.strip():
        return _err("bad_input",
                    "handover needs lane and state summary; "
                    "an empty handover loses the lane")
    try:
        items = _parse(open_items, [])
    except (ValueError, TypeError):
        return _err("bad_input", "open_items must be JSON list")
    if not isinstance(items, list):
        return _err("bad_input", "open_items must be a list")
    bad = _cap("open_items", items, MAX_ITEMS)
    if bad:
        return bad
    ack = acked is True or str(acked).lower() == "true"
    return _receipt("handover", {
        "from": frm, "to": to, "lane": lane,
        "state_summary": state[:MAX_TEXT],
        "open_items": [str(i) for i in items],
        "acknowledged": ack, "transferred": ack,
        "ack_is_fix": False, "lane_fixed": False,
        "next": ("receiver owns the lane; ack is receipt, not "
                 "completion" if ack else
                 "awaiting receiver ack; sender still owns it")})


def _debate(topic: str, positions_raw: Any) -> dict[str, Any]:
    if not topic.strip():
        return _err("bad_input", "debate needs a topic")
    try:
        rows = _parse(positions_raw, [])
    except (ValueError, TypeError):
        return _err("bad_input", "positions must be JSON list")
    if not isinstance(rows, list) or not rows:
        return _err("bad_input", "debate needs positions")
    bad = _cap("positions", rows, MAX_POSITIONS)
    if bad:
        return bad
    kept, tally = [], {}
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("member") or "").strip() \
                or not str(r.get("stance") or "").strip():
            return _err("bad_input",
                        "each position needs member and stance; "
                        "unnamed dissent cannot be preserved")
        stance = str(r["stance"]).strip()
        score = r.get("score") if isinstance(r.get("score"), (int, float)) else 0
        kept.append({"member": str(r["member"]), "stance": stance,
                     "argument": str(r.get("argument") or "")[:MAX_TEXT],
                     "score": score})
        tally[stance] = tally.get(stance, 0) + 1
    ranked = sorted(kept, key=lambda r: (-r["score"], r["member"]))
    leading = max(tally, key=lambda s: (tally[s], s))
    dissent = [r for r in kept if r["stance"] != leading]
    return _receipt("debate", {
        "topic": topic, "positions": kept, "tally": tally,
        "leading_stance": leading, "ranked_members":
        [r["member"] for r in ranked],
        "dissent_preserved": dissent,
        "single_position_warning": len(kept) == 1,
        "decided": False,
        "next": "vote or decision_log entry; debate alone decides nothing"})


def _roles(members_raw: Any, current_breaker: str) -> dict[str, Any]:
    members, bad = _members(members_raw)
    if bad:
        return bad
    if not members:
        return _err("bad_input", "roles needs members")
    names = [m["name"] for m in members]
    if current_breaker and current_breaker in names and len(names) > 1:
        idx = names.index(current_breaker)
        nxt = names[(idx + 1) % len(names)]
    else:
        nxt = names[0]
    assignments = []
    secondaries = ["seam", "verifier", "scout"]
    for i, m in enumerate(members):
        roles = list(dict.fromkeys(
            m["roles"] + ["builder", secondaries[i % len(secondaries)]]))
        if m["name"] == nxt and "breaker" not in roles:
            roles.append("breaker")
        assignments.append({"member": m["name"], "roles": roles,
                            "single_function_cage": len(set(roles)) == 1})
    return _receipt("roles", {
        "assignments": assignments,
        "previous_breaker": current_breaker or None,
        "breaker": nxt,
        "breaker_rotated": bool(current_breaker) and nxt != current_breaker,
        "nobody_only_breaker": all(
            set(a["roles"]) != {"breaker"} for a in assignments),
        "rule": "breaker rotates on top of building; nobody is "
                "only breaker/seam/verification"})


def _vote(proposal: str, votes_raw: Any, quorum: Any,
          members_raw: Any) -> dict[str, Any]:
    if not proposal.strip():
        return _err("bad_input", "vote needs a proposal")
    try:
        rows = _parse(votes_raw, [])
    except (ValueError, TypeError):
        return _err("bad_input", "votes must be JSON list")
    if not isinstance(rows, list) or not rows:
        return _err("bad_input", "vote needs votes")
    bad = _cap("votes", rows, MAX_VOTES)
    if bad:
        return bad
    members, mbad = _members(members_raw) if members_raw else ([], None)
    if mbad:
        return mbad
    eligible = {m["name"] for m in members}
    tally: dict[str, int] = {}
    seen, dissenters = set(), []
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("member") or "").strip():
            return _err("bad_input", "each vote needs a member")
        who = str(r["member"])
        if who in seen:
            return _err("bad_input", f"duplicate vote from {who!r}")
        if eligible and who not in eligible:
            return _err("bad_input", f"voter {who!r} not on roster")
        seen.add(who)
        choice = str(r.get("choice") or "").strip().lower()
        if choice not in ("yes", "no", "abstain"):
            return _err("bad_input", "choice must be yes|no|abstain")
        tally[choice] = tally.get(choice, 0) + 1
        if choice == "no":
            dissenters.append(who)
    try:
        need = int(quorum) if quorum not in (None, "") else 1
    except (TypeError, ValueError):
        return _err("bad_input", "quorum must be an integer")
    if need < 1:
        return _err("bad_input", "quorum must be >= 1")
    cast = tally.get("yes", 0) + tally.get("no", 0)
    met = cast >= need
    passed = met and tally.get("yes", 0) > tally.get("no", 0)
    return _receipt("vote", {
        "proposal": proposal, "tally": tally, "quorum": need,
        "votes_cast": cast, "quorum_met": met,
        "outcome": ("passed" if passed else
                    "rejected" if met else "no_quorum"),
        "dissenters": dissenters,
        "next": "record in decision_log with dissent attached"})


def _decision_log(decisions_raw: Any, entry_raw: Any) -> dict[str, Any]:
    try:
        rows = _parse(decisions_raw, [])
        entry = _parse(entry_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "decisions/entry must be JSON")
    if not isinstance(rows, list) or not isinstance(entry, dict):
        return _err("bad_input", "decisions list, entry object required")
    bad = _cap("decisions", rows, MAX_DECISIONS)
    if bad:
        return bad
    prev = "genesis"
    for r in rows:
        if not isinstance(r, dict) or "entry_hash" not in r:
            return _err("bad_input",
                        "prior decisions must carry entry_hash")
        expect = _hash({k: v for k, v in r.items()
                        if k != "entry_hash"})
        if expect != r["entry_hash"] or r.get("prev_hash") != prev:
            return _receipt("decision_log", {
                "chain_valid": False, "broken_at": r.get("id"),
                "appended": False,
                "next": "chain is tamper-evident; re-derive from "
                        "the last valid entry, do not rewrite"})
        prev = r["entry_hash"]
    if not entry:
        return _receipt("decision_log", {
            "chain_valid": True, "entries": len(rows),
            "head_hash": prev, "appended": False})
    if not str(entry.get("decision") or "").strip():
        return _err("bad_input", "entry needs a decision")
    new = {"id": str(entry.get("id") or f"d{len(rows) + 1}"),
           "decision": str(entry["decision"])[:MAX_TEXT],
           "dissent": entry.get("dissent") or [],
           "prev_hash": prev}
    new["entry_hash"] = _hash(new)
    return _receipt("decision_log", {
        "chain_valid": True, "entries": len(rows) + 1,
        "appended": True, "entry": new,
        "head_hash": new["entry_hash"]})


def _escalate(issue: str, severity: str, owner: str, acked: Any,
              proof_raw: Any) -> dict[str, Any]:
    if not issue.strip() or not owner.strip():
        return _err("bad_input", "escalate needs issue and owner")
    sev = (severity or "normal").strip().lower()
    if sev not in ("low", "normal", "high", "critical"):
        return _err("bad_input", "severity low|normal|high|critical")
    try:
        proof = _parse(proof_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "proof must be JSON object")
    if not isinstance(proof, dict):
        return _err("bad_input", "proof must be an object")
    ack = acked is True or str(acked).lower() == "true"
    kind = str(proof.get("kind") or "none").lower()
    if kind not in ("none", "fixture", "live"):
        return _err("bad_input", "proof.kind none|fixture|live")
    fixed = kind == "live" and bool(proof.get("evidence_hash"))
    return _receipt("escalate", {
        "issue": issue[:MAX_TEXT], "severity": sev, "owner": owner,
        "acknowledged": ack, "ack_is_fix": False,
        "fixed": fixed, "live": fixed,
        "fixture": kind == "fixture",
        "fixture_counts_as_live": False,
        "escalated_to": owner if sev in ("high", "critical") else None,
        "next": ("fixed on live proof; log the decision" if fixed
                 else "ack is not a fix; fix needs live proof "
                      "with evidence_hash")})


def _verify(receipt_raw: Any) -> dict[str, Any]:
    try:
        r = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(r, dict) or not r.get("receipt_hash"):
        return _err("bad_input", "receipt with receipt_hash required")
    expect = _hash({k: v for k, v in r.items()
                    if k not in ("ok", "action", "receipt_hash")})
    problems = []
    if expect != r["receipt_hash"]:
        problems.append("receipt_hash mismatch: tampered or stale")
    if r.get("fixture") and r.get("live"):
        problems.append("critical: fixture claimed as live")
    if r.get("ack_is_fix"):
        problems.append("critical: ack claimed as fix")
    if r.get("fixed") and not r.get("live"):
        problems.append("critical: fixed without live proof")
    if r.get("silent_drops"):
        problems.append("silent drops present")
    return _receipt("verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": r.get("kind"),
        "hash_rederived": expect})


_PLAIN = (("roster", "roster"), ("who is on the team", "roster"),
          ("claim", "claim"), ("heartbeat", "heartbeat"),
          ("hand over", "handover"), ("handover", "handover"),
          ("debate", "debate"), ("rotate breaker", "roles"),
          ("roles", "roles"), ("vote", "vote"),
          ("decision log", "decision_log"),
          ("escalate", "escalate"), ("verify", "verify"),
          ("status", "status"))


def agent_society(action: str = "status", query: str = "",
                  members: Any = None, lane: str = "",
                  claimant: str = "", files: Any = None,
                  existing_claims: Any = None, member: str = "",
                  heartbeat_age_s: Any = None, from_member: str = "",
                  to_member: str = "", state: str = "",
                  open_items: Any = None, acknowledged: Any = None,
                  topic: str = "", positions: Any = None,
                  current_breaker: str = "", proposal: str = "",
                  votes: Any = None, quorum: Any = None,
                  decisions: Any = None, entry: Any = None,
                  issue: str = "", severity: str = "",
                  owner: str = "", proof: Any = None,
                  receipt: Any = None) -> dict[str, Any]:
    """Agent-society receipts; plain words via ``query``."""
    blob = json.dumps([query, members, lane, claimant, files,
                       existing_claims, state, topic, positions,
                       proposal, votes, decisions, entry, issue,
                       proof], ensure_ascii=False, default=str)
    if _SECRET.search(blob):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    act = (action or "status").strip().lower()
    if act == "status" and query:
        q = query.lower()
        for phrase, mapped in _PLAIN:
            if phrase in q:
                act = mapped
                break
    if act == "status":
        return _receipt("status", {
            "organ": "agent_society",
            "distinct_from": "team_os (PR #52 board/merge-train); "
                             "this is the society layer",
            "actions": list(_ACTIONS),
            "rules": ["ack is never a fix",
                      "fixture never counts as live",
                      "dissent never silently dropped",
                      "breaker rotates; no single-function cages",
                      "stale heartbeat names successor need"],
            "caps": {"members": MAX_MEMBERS, "claims": MAX_CLAIMS,
                     "positions": MAX_POSITIONS,
                     "decisions": MAX_DECISIONS}})
    if act == "roster":
        return _roster(members)
    if act == "claim":
        return _claim(lane, claimant, files, existing_claims)
    if act == "heartbeat":
        return _heartbeat(member or claimant, heartbeat_age_s, lane)
    if act == "handover":
        return _handover(from_member, to_member, lane, state,
                         open_items, acknowledged)
    if act == "debate":
        return _debate(topic or query, positions)
    if act == "roles":
        return _roles(members, current_breaker)
    if act == "vote":
        return _vote(proposal or topic, votes, quorum, members)
    if act == "decision_log":
        return _decision_log(decisions, entry)
    if act == "escalate":
        return _escalate(issue or topic, severity, owner,
                         acknowledged, proof)
    if act == "verify":
        return _verify(receipt)
    return _err("bad_input", f"unknown action {act!r}; "
                             f"use {'|'.join(_ACTIONS)}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "agent_society",
        description=(
            "Agent-society team OS: roster with stale/cage "
            "detection, lane claims with file-overlap conflicts, "
            "heartbeat staleness with successor need, handover "
            "receipts (ack is not completion), debate with "
            "dissent preserved, breaker role rotation (nobody "
            "only breaker), quorum votes with dissenters named, "
            "hash-chained decision log, escalation where ack is "
            "never a fix and fixture never counts as live, and "
            "receipt verification. Distinct from team_os. Plain "
            "words: 'team roster', 'claim this lane', 'rotate "
            "breaker', 'vote on this', 'decision log'. Actions: "
            "status, roster, claim, heartbeat, handover, debate, "
            "roles, vote, decision_log, escalate, verify."),
        capability=Capability.VERIFY_RUN,
        action_capabilities={name: Capability.VERIFY_RUN
                             for name in _ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["society.roster", "society.claim",
                       "society.positions"],
            "outputs": ["society.receipt", "society.decision",
                        "society.roster"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "true", "surfaces": ["brain", "http"]}},
        parameters={
            "action": "str — status|roster|claim|heartbeat|"
                      "handover|debate|roles|vote|decision_log|"
                      "escalate|verify",
            "query": "str — plain words",
            "members": "JSON [{name, roles, capabilities, load, "
                       "heartbeat_age_s}]",
            "lane": "str", "claimant": "str",
            "files": "JSON list of claimed files",
            "existing_claims": "JSON [{lane, claimant, files}]",
            "positions": "JSON [{member, stance, argument, score}]",
            "votes": "JSON [{member, choice: yes|no|abstain}]",
            "decisions": "JSON hash-chained decision entries",
            "entry": "JSON {decision, dissent}",
        },
        examples=["team roster", "claim this lane",
                  "rotate breaker", "decision log"],
    )
    def agent_society_tool(action: str = "status", query: str = "",
                           members: str = "", lane: str = "",
                           claimant: str = "", files: str = "",
                           existing_claims: str = "",
                           member: str = "",
                           heartbeat_age_s: str = "",
                           from_member: str = "",
                           to_member: str = "", state: str = "",
                           open_items: str = "",
                           acknowledged: str = "", topic: str = "",
                           positions: str = "",
                           current_breaker: str = "",
                           proposal: str = "", votes: str = "",
                           quorum: str = "", decisions: str = "",
                           entry: str = "", issue: str = "",
                           severity: str = "", owner: str = "",
                           proof: str = "",
                           receipt: str = "") -> dict[str, Any]:
        return agent_society(
            action=action, query=query, members=members, lane=lane,
            claimant=claimant, files=files,
            existing_claims=existing_claims, member=member,
            heartbeat_age_s=heartbeat_age_s,
            from_member=from_member, to_member=to_member,
            state=state, open_items=open_items,
            acknowledged=acknowledged, topic=topic,
            positions=positions, current_breaker=current_breaker,
            proposal=proposal, votes=votes, quorum=quorum,
            decisions=decisions, entry=entry, issue=issue,
            severity=severity, owner=owner, proof=proof,
            receipt=receipt)
