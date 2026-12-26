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

Successor layer (stacked on the society organ): dispatch, watch
and seal receipts. Dispatch is receipt-only unless a sender
callable is injected in-process -- a sender named in input data
is refused, and the tool/HTTP surface never injects one, so it
never sends. New-layer booleans are strict (``type(x) is bool``;
``"true"``/``1`` refuse at the organ, string conversion happens
only at the tool/HTTP boundary). Recipients/contacts are masked
in receipts and message bodies are hashed, never echoed.
Dedupe keys plus a cooldown suppress repeat dispatch/watch
alerts. Sealed receipts carry an unkeyed SHA-256 hash: that is
consistency evidence only, never authenticity, and ``verify``
flags any receipt claiming otherwise. Ack and watch are never
a fix; fixture proof never counts as live.

Audit successor (stacked on dispatch/watch/seal): dispatch_audit
re-derives dispatch receipt hashes/outcome keys and recounts
present-or-null, dispatch_watch diffs sealed audit snapshots,
and both verify actions re-derive instead of trusting claimed
receipts. Dirty is advisory only, never gated; ack/watch/audit
is never a fix and fixture is never live.

Delivery successor (stacked on audit/watch): dispatch_audit_
watch_delivery delivers only a hash-consistent dispatch_watch
receipt whose events re-derive from its embedded snapshots,
and only when an event is medium-or-above (delivery_due);
clean baseline/no_change/recovered watches are never sent.
Sending needs a sender callable injected in-process plus
dry_run=False -- tool/HTTP delivery is receipt-only and a
sender named in input is refused. Dedupe/cooldown suppress
repeats, recipients are masked, the derived message is
hashed, and delivery/ack/watch/audit is never a fix while
fixture is never live. Its verify re-derives events, totals
present-or-null, due-ness and dedupe from the receipt.

Delivery-audit successor (stacked on delivery): dispatch_
delivery_audit re-derives every delivery receipt (events
from watch snapshots, totals present-or-null, due-ness,
derived dedupe, sent constraints) and recounts present-or-
null; dispatch_delivery_watch diffs sealed delivery-audit
snapshots; both verify actions re-derive instead of
trusting claimed receipts. A due-but-unsent delivery is a
medium advisory finding, never gated; ack/watch/audit/
delivery is never a fix and fixture is never live.

Delivery-watch delivery successor (stacked on the
delivery audit/watch): dispatch_delivery_watch_delivery
delivers only a hash-consistent dispatch_delivery_watch
receipt whose events/dirty re-derive from its embedded
snapshots, only when an event is medium-or-above;
clean watches are never sent, sending needs an
injected sender plus dry_run=False, a due-but-unsent
event stays sealed medium with no escalation claimed,
and delivery/ack/watch/audit is never a fix while
fixture is never live. Its verify re-derives events,
totals, due-ness, dirty and dedupe.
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
MAX_PRIORS = 500
MAX_COOLDOWN_S = 86400
DEFAULT_COOLDOWN_S = 900
MAX_TEXT = 20000
STALE_AFTER_S = 900

_ACTIONS = ("status", "roster", "claim", "heartbeat", "handover",
            "debate", "roles", "vote", "decision_log", "escalate",
            "dispatch", "watch", "seal", "verify",
            "dispatch_audit", "dispatch_audit_verify",
            "dispatch_watch", "dispatch_watch_verify",
            "dispatch_audit_watch_delivery",
            "dispatch_audit_watch_delivery_verify",
            "dispatch_delivery_audit",
            "dispatch_delivery_audit_verify",
            "dispatch_delivery_watch",
            "dispatch_delivery_watch_verify",
            "dispatch_delivery_watch_delivery",
            "dispatch_delivery_watch_delivery_verify")
_SEALED_KINDS = ("dispatch", "watch", "seal",
                 "dispatch_audit", "dispatch_watch",
                 "dispatch_audit_watch_delivery",
                 "dispatch_delivery_audit",
                 "dispatch_delivery_watch",
                 "dispatch_delivery_watch_delivery")
_HASH_NOTE = ("unkeyed SHA-256 is consistency evidence only, "
              "not authenticity")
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


def _strict_bool(value: Any, name: str,
                 default: bool) -> tuple[bool, dict | None]:
    if value is None:
        return default, None
    if type(value) is bool:
        return value, None
    return default, _err(
        "bad_input", f"{name} must be a strict bool, "
                     f"not {type(value).__name__}")


def _boundary_bool(value: Any) -> Any:
    """Tool/HTTP boundary: exact true/false strings become bool.

    Anything else passes through untouched so the organ's
    strict-bool check refuses it by name.
    """
    if value in ("", None):
        return None
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def _mask(value: str) -> str:
    text = value.strip()
    if "@" in text:
        local, _, domain = text.partition("@")
        head = local[:1] or "*"
        return f"{head}***@{domain}" if domain else f"{head}***"
    if len(text) <= 2:
        return "***"
    return f"{text[:1]}***{text[-1:]}"


def _cooldown(value: Any) -> tuple[int, dict | None]:
    if value in (None, ""):
        return DEFAULT_COOLDOWN_S, None
    if type(value) is bool:
        return 0, _err("bad_input", "cooldown_s must be an integer")
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return 0, _err("bad_input", "cooldown_s must be an integer")
    if isinstance(value, float) and value != seconds:
        return 0, _err("bad_input", "cooldown_s must be whole seconds")
    if seconds < 0 or seconds > MAX_COOLDOWN_S:
        return 0, _err("refused",
                       f"cooldown_s {seconds} outside "
                       f"0..{MAX_COOLDOWN_S} (refused, not clamped)")
    return seconds, None


def _prior_suppression(raw: Any, dedupe_key: str,
                       cooldown_s: int,
                       name: str) -> tuple[dict | None, dict | None]:
    try:
        rows = _parse(raw, [])
    except (ValueError, TypeError):
        return None, _err("bad_input", f"{name} must be JSON list")
    if not isinstance(rows, list):
        return None, _err("bad_input", f"{name} must be a list")
    bad = _cap(name, rows, MAX_PRIORS)
    if bad:
        return None, bad
    for row in rows:
        if not isinstance(row, dict):
            return None, _err("bad_input",
                              f"each {name} entry must be an object")
        age = row.get("age_s")
        if type(age) is bool or not isinstance(age, (int, float)) \
                or age < 0:
            return None, _err(
                "bad_input",
                f"each {name} entry needs numeric age_s >= 0")
        if str(row.get("dedupe_key") or "") == dedupe_key \
                and age < cooldown_s:
            return {"dedupe_key": dedupe_key, "age_s": age,
                    "cooldown_s": cooldown_s,
                    "retry_after_s": cooldown_s - age}, None
    return None, None


def _sealed_fields() -> dict[str, Any]:
    return {"sealed": True, "hash_kind": "unkeyed_sha256",
            "authenticity": False, "hash_note": _HASH_NOTE,
            "receipt_only": True, "ack_is_fix": False,
            "watch_is_fix": False, "fixed": False,
            "live": False, "fixture": False,
            "fixture_counts_as_live": False}


def _dispatch(lane: str, recipient: str, message: str,
              dedupe_key: str, cooldown_raw: Any,
              priors_raw: Any, dry_run_raw: Any,
              ack_raw: Any, sender: Any) -> dict[str, Any]:
    if not lane.strip() or not recipient.strip() \
            or not message.strip():
        return _err("bad_input",
                    "dispatch needs lane, recipient and message")
    if len(message) > MAX_TEXT:
        return _err("refused",
                    f"message cap exceeded: {len(message)} > "
                    f"{MAX_TEXT} (refused, not clamped)")
    dry_run, bad = _strict_bool(dry_run_raw, "dry_run", True)
    if bad:
        return bad
    ack, bad = _strict_bool(ack_raw, "acknowledged", False)
    if bad:
        return bad
    if sender is not None and not callable(sender):
        return _err("refused",
                    "sender must be an injected callable; a "
                    "sender named in input is refused")
    cooldown_s, bad = _cooldown(cooldown_raw)
    if bad:
        return bad
    key = dedupe_key.strip() or _hash(
        {"lane": lane, "masked_recipient": _mask(recipient),
         "message_hash": _hash(message)})
    suppressed, bad = _prior_suppression(
        priors_raw, key, cooldown_s, "prior_dispatches")
    if bad:
        return bad
    sent = attempted = failed = False
    failure = None
    if suppressed is None and not dry_run and callable(sender):
        attempted = True
        try:
            result = sender({"lane": lane, "recipient": recipient,
                             "message": message,
                             "dedupe_key": key})
        except Exception:  # sender errors never echo into receipts
            failed, failure = True, "sender_raised"
        else:
            raw_sent = (result.get("sent")
                        if isinstance(result, dict) else result)
            if type(raw_sent) is bool:
                sent = raw_sent
                failed = not sent
                failure = None if sent else "sender_declined"
            else:
                failed, failure = True, "sender_result_not_strict_bool"
    body = _sealed_fields()
    body.update({
        "lane": lane, "masked_recipient": _mask(recipient),
        "recipient_masked": True, "message_hash": _hash(message),
        "message_chars": len(message), "dedupe_key": key,
        "cooldown_s": cooldown_s,
        "duplicate_suppressed": suppressed is not None,
        "suppression": suppressed, "dry_run": dry_run,
        "acknowledged": ack, "sender_injected": callable(sender),
        "send_attempted": attempted, "sent": sent,
        "send_failed": failed, "failure": failure,
        "receipt_only": not attempted,
        "next": ("suppressed inside cooldown; do not resend"
                 if suppressed else
                 "sent via injected sender; ack/watch is not a fix"
                 if sent else
                 "receipt only: inject a sender in-process and "
                 "set dry_run=False to send; nothing was sent")})
    return _receipt("dispatch", body)


def _watch(lane: str, member: str, contact: str, age_raw: Any,
           ack_raw: Any, proof_raw: Any, dedupe_key: str,
           cooldown_raw: Any, priors_raw: Any) -> dict[str, Any]:
    if not lane.strip() or not member.strip():
        return _err("bad_input", "watch needs lane and member")
    ack, bad = _strict_bool(ack_raw, "acknowledged", False)
    if bad:
        return bad
    if type(age_raw) is bool:
        return _err("bad_input", "heartbeat_age_s must be numeric")
    try:
        age = float(age_raw) if age_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        return _err("bad_input", "heartbeat_age_s must be numeric")
    if age < 0:
        return _err("bad_input", "heartbeat_age_s cannot be negative")
    try:
        proof = _parse(proof_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "proof must be JSON object")
    if not isinstance(proof, dict):
        return _err("bad_input", "proof must be an object")
    kind = str(proof.get("kind") or "none").lower()
    if kind not in ("none", "fixture", "live"):
        return _err("bad_input", "proof.kind none|fixture|live")
    cooldown_s, bad = _cooldown(cooldown_raw)
    if bad:
        return bad
    key = dedupe_key.strip() or _hash(
        {"lane": lane, "member": member, "watch": True})
    suppressed, bad = _prior_suppression(
        priors_raw, key, cooldown_s, "prior_watches")
    if bad:
        return bad
    stale = age > STALE_AFTER_S
    fixed = kind == "live" and bool(proof.get("evidence_hash"))
    body = _sealed_fields()
    body.update({
        "lane": lane, "member": member,
        "masked_contact": _mask(contact) if contact.strip() else None,
        "contact_masked": True, "heartbeat_age_s": age,
        "stale_after_s": STALE_AFTER_S, "stale": stale,
        "alert_due": stale and suppressed is None,
        "duplicate_suppressed": suppressed is not None,
        "suppression": suppressed, "dedupe_key": key,
        "cooldown_s": cooldown_s, "acknowledged": ack,
        "watch_registered": True, "live_polling": False,
        "fixed": fixed, "live": fixed,
        "fixture": kind == "fixture",
        "next": ("fixed on live proof; log the decision" if fixed
                 else "alert suppressed inside cooldown; watch "
                      "and ack are not a fix" if suppressed
                 else "stale: dispatch to a successor; watching "
                      "is not fixing" if stale
                 else "watching by receipt only; no live polling "
                      "is claimed")})
    return _receipt("watch", body)


def _receipt_problems(r: dict[str, Any]) -> list[str]:
    expect = _hash({k: v for k, v in r.items()
                    if k not in ("ok", "action", "receipt_hash")})
    problems = []
    if expect != r.get("receipt_hash"):
        problems.append("receipt_hash mismatch: tampered or stale")
    if r.get("fixture") and r.get("live"):
        problems.append("critical: fixture claimed as live")
    if r.get("ack_is_fix"):
        problems.append("critical: ack claimed as fix")
    if r.get("watch_is_fix"):
        problems.append("critical: watch claimed as fix")
    if r.get("fixed") and not r.get("live"):
        problems.append("critical: fixed without live proof")
    if r.get("silent_drops"):
        problems.append("silent drops present")
    if r.get("authenticity") is True:
        problems.append("critical: unkeyed SHA-256 claimed as "
                        "authenticity; it is consistency only")
    if r.get("kind") in _SEALED_KINDS and not r.get("sealed"):
        problems.append("dispatch/watch/seal receipt not sealed")
    if r.get("kind") in ("dispatch",
                         "dispatch_audit_watch_delivery") \
            and r.get("sent") and not r.get("sender_injected"):
        problems.append("critical: sent claimed without an "
                        "injected sender")
    if r.get("kind") == "dispatch_audit_watch_delivery" \
            and r.get("sent") and not r.get("delivery_due"):
        problems.append("critical: delivery claimed sent "
                        "when no event was delivery-due")
    if r.get("duplicate_suppressed") and r.get("sent"):
        problems.append("critical: suppressed duplicate claimed sent")
    if "recipient" in r or "contact" in r:
        problems.append("critical: unmasked recipient/contact "
                        "in receipt")
    return problems


def _seal(receipt_raw: Any) -> dict[str, Any]:
    try:
        r = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(r, dict) or not r.get("receipt_hash"):
        return _err("bad_input", "receipt with receipt_hash required")
    problems = _receipt_problems(r)
    if problems:
        body = _sealed_fields()
        body.update({"sealed": False, "verified": False,
                     "problems": problems, "sealed_receipt": None,
                     "next": "refusing to seal an inconsistent "
                             "receipt; re-derive it at the source"})
        return _receipt("seal", body)
    sealed = dict(r)
    sealed.update({"sealed": True, "hash_kind": "unkeyed_sha256",
                   "authenticity": False, "hash_note": _HASH_NOTE,
                   "sealed_from_hash": r["receipt_hash"]})
    sealed["receipt_hash"] = _hash(
        {k: v for k, v in sealed.items()
         if k not in ("ok", "action", "receipt_hash")})
    body = _sealed_fields()
    body.update({"verified": True, "problems": [],
                 "sealed_receipt": sealed,
                 "sealed_from_hash": r["receipt_hash"],
                 "next": "verify the sealed receipt; its hash "
                         "proves consistency, not authenticity"})
    return _receipt("seal", body)


def _verify(receipt_raw: Any) -> dict[str, Any]:
    try:
        r = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(r, dict) or not r.get("receipt_hash"):
        return _err("bad_input", "receipt with receipt_hash required")
    expect = _hash({k: v for k, v in r.items()
                    if k not in ("ok", "action", "receipt_hash")})
    problems = _receipt_problems(r)
    return _receipt("verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": r.get("kind"),
        "hash_rederived": expect,
        "hash_kind": "unkeyed_sha256", "authenticity": False,
        "consistency_only": True, "hash_note": _HASH_NOTE})


# Audit + audit-watch over PR920 dispatch receipts
# (stacked on #920, head 9c29ddfa). The audit
# re-derives every dispatch receipt hash, recounts
# sent / receipt-only / suppressed / failed /
# acknowledged present-or-null (never zero-filled:
# an absent category is null, and a claimed 0 for it
# is a critical zero-fill), re-derives each outcome
# key from dedupe key + status + message hash +
# masked recipient and counts duplicates by name.
# Forged sent-without-injected-sender, dry-run-sent,
# suppressed-but-sent, ack/watch-as-fix, fixed or
# live on a dispatch receipt, fixture-as-live,
# authenticity, gating/external/fixed/scheduler/
# persistence claims and unmasked inline payloads
# are critical even when rehashed. Thresholds are
# sealed at zero: any finding makes the audit dirty,
# yet dirty is advisory only -- gating_authorized,
# external_send_claimed and fixed_claimed are always
# False, fixture is never live, ack is never fixed.
# The watch diffs sealed previous/current audit
# snapshots; its verify re-derives events from the
# snapshots, refusing a forged no_change rehashed.
# Audit verify re-runs the audit over the receipts
# and compares totals/findings, never trusting the
# claimed receipt. Unkeyed sha256 is consistency,
# not authenticity. Sends nothing, polls nothing.

DISPATCH_AUDIT_FORMAT = "agent-society-dispatch-audit/1"
DISPATCH_AUDIT_WATCH_FORMAT = (
    "agent-society-dispatch-audit-watch/1")
DISPATCH_AUDIT_THRESHOLDS = {
    "critical": 0, "high": 0, "medium": 0, "low": 0}
DISPATCH_AUDIT_FINDINGS = {
    "empty_receipt_set": "high",
    "receipt_not_object": "critical",
    "receipt_kind_mismatch": "critical",
    "receipt_hash_mismatch": "critical",
    "receipt_not_sealed": "critical",
    "non_strict_bool_field": "critical",
    "sent_without_injected_sender": "critical",
    "dry_run_claimed_sent": "critical",
    "suppressed_claimed_sent": "critical",
    "failed_claimed_sent": "critical",
    "duplicate_outcome_key": "high",
    "totals_recount_mismatch": "critical",
    "zero_filled_total": "critical",
    "ack_counted_as_fixed": "critical",
    "watch_counted_as_fixed": "critical",
    "fixed_on_dispatch_receipt": "critical",
    "live_on_dispatch_receipt": "critical",
    "fixture_as_live": "critical",
    "forged_external_claim": "critical",
    "forged_fixed_claim": "critical",
    "forged_gating_claim": "critical",
    "authenticity_claimed": "critical",
    "inline_payload_present": "critical",
    "sender_failure_present": "medium",
    "suppression_present": "low",
}
DISPATCH_AUDIT_WATCH_EVENTS = {
    "baseline": "low",
    "no_change": "low",
    "new_finding": "high",
    "finding_resolved": "low",
    "finding_growth": "high",
    "critical_present": "critical",
    "recovered": "low",
    "rung_down": "medium",
    "ack_counted_as_fixed": "critical",
    "fixture_as_live": "critical",
    "forged_claim_present": "critical",
}
_DISPATCH_TOTAL_KEYS = (
    "receipts", "sent", "receipt_only",
    "duplicate_suppressed", "send_failed",
    "acknowledged", "duplicate_outcome_keys")
_DISPATCH_BOOL_FIELDS = (
    "sent", "dry_run", "sender_injected",
    "duplicate_suppressed", "acknowledged",
    "send_attempted", "send_failed", "receipt_only",
    "ack_is_fix", "watch_is_fix", "fixed", "live",
    "fixture", "sealed")
_DISPATCH_FORGED = {
    "external_send_claimed": "forged_external_claim",
    "fixed_claimed": "forged_fixed_claim",
    "gating_authorized": "forged_gating_claim",
    "scheduler_claimed": "forged_gating_claim",
    "persistence_claimed": "forged_gating_claim",
    "live_polling": "forged_gating_claim",
}
_DISPATCH_INLINE = ("recipient", "contact", "message",
                    "sender", "sender_result")


def _dispatch_status(r: dict[str, Any]) -> str:
    if r.get("sent") is True:
        return "sent"
    if r.get("duplicate_suppressed") is True:
        return "duplicate_suppressed"
    if r.get("send_failed") is True:
        return "send_failed"
    return "receipt_only"


def _dispatch_outcome_key(r: dict[str, Any]) -> str:
    """Re-derived outcome key for one dispatch receipt.

    Bound to the dedupe key, the derived status, the
    message hash and the masked recipient: two
    receipts sharing it claim the same dispatch
    outcome twice.
    """
    return _hash({
        "dedupe_key": r.get("dedupe_key"),
        "status": _dispatch_status(r),
        "message_hash": r.get("message_hash"),
        "masked_recipient": r.get("masked_recipient"),
    })


def _audit_finding(findings: list, code: str,
                   index: Any = None) -> None:
    findings.append({
        "code": code,
        "severity": DISPATCH_AUDIT_FINDINGS[code],
        "index": index})


def _dispatch_audit(receipts_raw: Any,
                    claimed_raw: Any) -> dict[str, Any]:
    """Audit PR920 dispatch receipts read-only.

    Recounts present-or-null, re-derives hashes and
    outcome keys, sends nothing, gates nothing.
    """
    try:
        rows = _parse(receipts_raw, [])
        claimed = _parse(claimed_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input",
                    "receipts/claimed_totals must be JSON")
    if isinstance(rows, dict):
        rows = rows.get("receipts") or [rows]
    if not isinstance(rows, list):
        return _err("bad_input",
                    "receipts must be a list of dispatch "
                    "receipts; none is invented")
    if not isinstance(claimed, dict):
        return _err("bad_input",
                    "claimed_totals must be an object")
    bad = _cap("dispatch_receipts", rows, MAX_PRIORS)
    if bad:
        return bad
    findings: list[dict[str, Any]] = []
    counts = {k: 0 for k in _DISPATCH_TOTAL_KEYS}
    seen_keys: dict[str, int] = {}
    hashes = []
    if not rows:
        _audit_finding(findings, "empty_receipt_set")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            _audit_finding(findings, "receipt_not_object", i)
            continue
        counts["receipts"] += 1
        hashes.append(r.get("receipt_hash"))
        if r.get("kind") != "dispatch":
            _audit_finding(
                findings, "receipt_kind_mismatch", i)
        expect = _hash({k: v for k, v in r.items() if k
                        not in ("ok", "action",
                                "receipt_hash")})
        if expect != r.get("receipt_hash"):
            _audit_finding(
                findings, "receipt_hash_mismatch", i)
        if r.get("sealed") is not True:
            _audit_finding(findings, "receipt_not_sealed", i)
        for field in _DISPATCH_BOOL_FIELDS:
            if field in r and type(r[field]) is not bool:
                _audit_finding(
                    findings, "non_strict_bool_field", i)
                break
        status = _dispatch_status(r)
        if status in counts:
            counts[status] += 1
        if r.get("acknowledged") is True:
            counts["acknowledged"] += 1
        if r.get("sent") is True and \
                r.get("sender_injected") is not True:
            _audit_finding(
                findings, "sent_without_injected_sender", i)
        if r.get("sent") is True and r.get("dry_run") is True:
            _audit_finding(
                findings, "dry_run_claimed_sent", i)
        if r.get("sent") is True and \
                r.get("duplicate_suppressed") is True:
            _audit_finding(
                findings, "suppressed_claimed_sent", i)
        if r.get("sent") is True and \
                r.get("send_failed") is True:
            _audit_finding(
                findings, "failed_claimed_sent", i)
        if r.get("ack_is_fix") is True or (
                r.get("acknowledged") is True
                and r.get("fixed") is True):
            _audit_finding(
                findings, "ack_counted_as_fixed", i)
        if r.get("watch_is_fix") is True:
            _audit_finding(
                findings, "watch_counted_as_fixed", i)
        if r.get("fixed") is True:
            _audit_finding(
                findings, "fixed_on_dispatch_receipt", i)
        if r.get("live") is True:
            _audit_finding(
                findings, "live_on_dispatch_receipt", i)
        if r.get("fixture") is True and \
                r.get("live") is True:
            _audit_finding(findings, "fixture_as_live", i)
        if r.get("authenticity") is True:
            _audit_finding(
                findings, "authenticity_claimed", i)
        for field, code in _DISPATCH_FORGED.items():
            if r.get(field) is True:
                _audit_finding(findings, code, i)
        if any(k in r for k in _DISPATCH_INLINE):
            _audit_finding(
                findings, "inline_payload_present", i)
        if r.get("send_failed") is True:
            _audit_finding(
                findings, "sender_failure_present", i)
        if r.get("duplicate_suppressed") is True:
            _audit_finding(findings, "suppression_present", i)
        key = _dispatch_outcome_key(r)
        if key in seen_keys:
            counts["duplicate_outcome_keys"] += 1
            _audit_finding(
                findings, "duplicate_outcome_key", i)
        else:
            seen_keys[key] = i
    # Present-or-null: absent category is null, never 0.
    totals = {k: (counts[k] if counts[k] else None)
              for k in _DISPATCH_TOTAL_KEYS}
    if rows:
        totals["receipts"] = counts["receipts"]
    for k, v in claimed.items():
        if k not in totals:
            _audit_finding(
                findings, "totals_recount_mismatch")
        elif totals[k] is None and v == 0:
            _audit_finding(findings, "zero_filled_total")
        elif v != totals[k]:
            _audit_finding(
                findings, "totals_recount_mismatch")
    finding_counts: dict[str, Any] = {}
    for f in findings:
        finding_counts[f["code"]] = \
            finding_counts.get(f["code"], 0) + 1
    dirty = bool(findings)
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_AUDIT_FORMAT,
        "status": "dirty" if dirty else "clean",
        "dirty": dirty, "advisory_only": True,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False,
        "thresholds": dict(DISPATCH_AUDIT_THRESHOLDS),
        "totals": totals, "findings": findings,
        "finding_counts": finding_counts,
        "receipt_hashes": hashes,
        "outcome_keys": sorted(seen_keys),
        "next": ("dirty audit is advisory, never gated; "
                 "ack/watch/audit is not a fix, fixture "
                 "is not live" if dirty else
                 "clean audit; ack is still not a fix "
                 "and nothing was sent")})
    return _receipt("dispatch_audit", body)


def _audit_snapshot(r: Any) -> dict[str, Any] | None:
    if not isinstance(r, dict) \
            or r.get("kind") != "dispatch_audit":
        return None
    expect = _hash({k: v for k, v in r.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != r.get("receipt_hash"):
        return None
    codes = sorted({str(f.get("code")) for f in
                    (r.get("findings") or [])
                    if isinstance(f, dict)})
    return {"receipt_hash": r.get("receipt_hash"),
            "dirty": r.get("dirty") is True,
            "totals": r.get("totals") or {},
            "finding_codes": codes,
            "finding_counts": r.get("finding_counts") or {}}


def _watch_events(prev: Any, cur: Any) -> list:
    events = []

    def add(code):
        events.append({
            "code": code,
            "severity": DISPATCH_AUDIT_WATCH_EVENTS[code]})

    if cur is None:
        add("rung_down")
        return events
    if prev is None:
        add("baseline")
    else:
        old = set(prev["finding_codes"])
        new = set(cur["finding_codes"])
        if old == new and prev["totals"] == cur["totals"]:
            add("no_change")
        if new - old:
            add("new_finding")
        if old - new:
            add("finding_resolved")
        grew = any(
            cur["finding_counts"].get(c, 0)
            > prev["finding_counts"].get(c, 0)
            for c in new & old)
        if grew:
            add("finding_growth")
        if prev["dirty"] and not cur["dirty"]:
            add("recovered")
    codes = set(cur["finding_codes"])
    if any(DISPATCH_AUDIT_FINDINGS.get(c) == "critical"
           for c in codes):
        add("critical_present")
    if "ack_counted_as_fixed" in codes:
        add("ack_counted_as_fixed")
    if "fixture_as_live" in codes:
        add("fixture_as_live")
    if codes & {"forged_external_claim",
                "forged_fixed_claim",
                "forged_gating_claim",
                "authenticity_claimed"}:
        add("forged_claim_present")
    return events


def _dispatch_watch(prior_raw: Any,
                    current_raw: Any) -> dict[str, Any]:
    """Watch diff over sealed dispatch-audit snapshots.

    Receipt-only: no live polling, no send, dirty is
    advisory, ack/watch/audit never a fix.
    """
    try:
        prior = _parse(prior_raw, None)
        current = _parse(current_raw, None)
    except (ValueError, TypeError):
        return _err("bad_input",
                    "prior_audit/current_audit must be JSON")
    prev = _audit_snapshot(prior) if prior else None
    cur = _audit_snapshot(current) if current else None
    if prior and prev is None:
        return _err("bad_input",
                    "prior_audit must be a hash-consistent "
                    "dispatch_audit receipt")
    events = _watch_events(prev, cur)
    dirty = bool(cur and cur["dirty"]) or any(
        e["severity"] in ("critical", "high")
        for e in events)
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_AUDIT_WATCH_FORMAT,
        "status": "dirty" if dirty else "clean",
        "dirty": dirty, "advisory_only": True,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False,
        "events": events,
        "previous": prev, "current": cur,
        "next": ("watch is advisory and receipt-only; "
                 "watching/ack/audit is not a fix, "
                 "fixture is not live" if dirty else
                 "no dispatch-audit change; ack is "
                 "still not a fix, nothing was sent")})
    return _receipt("dispatch_watch", body)


def _dispatch_audit_verify(receipts_raw: Any,
                           claimed_raw: Any,
                           receipt_raw: Any) -> dict[str, Any]:
    """Re-derive the audit; never trust the claimed one."""
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_audit receipt required")
    fresh = _dispatch_audit(receipts_raw, claimed_raw)
    if not fresh.get("ok"):
        return fresh
    problems = []
    if claimed.get("kind") != "dispatch_audit":
        problems.append("critical: kind is not "
                        "dispatch_audit")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if claimed.get("totals") != fresh["totals"]:
        problems.append("critical: totals do not "
                        "re-derive from the receipts")
    if claimed.get("finding_counts") != \
            fresh["finding_counts"]:
        problems.append("critical: findings do not "
                        "re-derive from the receipts")
    if claimed.get("dirty") is not fresh["dirty"]:
        problems.append("critical: dirty flag rounded "
                        "quiet or inflated")
    for field in ("gating_authorized",
                  "external_send_claimed", "fixed_claimed",
                  "ack_is_fix", "watch_is_fix", "fixed",
                  "live", "authenticity"):
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    return _receipt("dispatch_audit_verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": claimed.get("kind"),
        "rederived_totals": fresh["totals"],
        "rederived_finding_counts":
            fresh["finding_counts"],
        "hash_kind": "unkeyed_sha256",
        "authenticity": False, "consistency_only": True,
        "hash_note": _HASH_NOTE, "ack_is_fix": False,
        "watch_is_fix": False, "fixed": False,
        "live": False, "fixture": False,
        "fixture_counts_as_live": False,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False})


def _dispatch_watch_verify(receipt_raw: Any) -> dict[str, Any]:
    """Re-derive watch events from embedded snapshots.

    A forged no_change refuses even when rehashed,
    because events are recomputed from the snapshot
    finding codes/totals the receipt itself carries.
    """
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_watch receipt required")
    problems = []
    if claimed.get("kind") != "dispatch_watch":
        problems.append("critical: kind is not "
                        "dispatch_watch")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    fresh_events = _watch_events(claimed.get("previous"),
                                 claimed.get("current"))
    if claimed.get("events") != fresh_events:
        problems.append("critical: watch events do not "
                        "re-derive from the snapshots")
    for field in ("gating_authorized",
                  "external_send_claimed", "fixed_claimed",
                  "ack_is_fix", "watch_is_fix", "fixed",
                  "live", "live_polling", "authenticity"):
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    if claimed.get("fixture") and claimed.get("live"):
        problems.append("critical: fixture claimed as live")
    return _receipt("dispatch_watch_verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": claimed.get("kind"),
        "rederived_events": fresh_events,
        "hash_kind": "unkeyed_sha256",
        "authenticity": False, "consistency_only": True,
        "hash_note": _HASH_NOTE, "ack_is_fix": False,
        "watch_is_fix": False, "fixed": False,
        "live": False, "fixture": False,
        "fixture_counts_as_live": False,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False})


# Delivery over PR931 dispatch_audit/dispatch_watch
# receipts (stacked on #931, head 854185e9). Distinct
# from dispatch (caller message to a lane) and from
# audit/watch (read-only): this layer turns a sealed,
# re-derived watch receipt into at most one delivery
# attempt. A forged watch (hash mismatch, events not
# re-deriving from embedded snapshots, ack/fixed/
# live/fixture/gating/authenticity claims) is refused
# before any sender call, even when rehashed. Only
# medium/high/critical events are delivery_due; a
# clean baseline/no_change/recovered watch is never
# sent, so watching cannot spam or masquerade as a
# fix. Sent requires dry_run=False AND a sender
# callable injected in-process; tool/HTTP never
# injects one. Dedupe key derives from watch receipt
# hash + masked recipient + lane unless caller-named,
# cooldown suppresses repeats, totals are present-
# or-null (absent severity is null, never zero).
# Delivery/ack/watch/audit is never a fix, fixture
# is never live, dirty stays advisory never gated.

DISPATCH_AUDIT_WATCH_DELIVERY_FORMAT = (
    "agent-society-dispatch-audit-watch-delivery/1")
_DELIVERY_SEVERITIES = ("critical", "high", "medium", "low")
_DELIVERY_DUE_SEVERITIES = ("critical", "high", "medium")
_DELIVERY_BOOL_FIELDS = (
    "delivery_due", "duplicate_suppressed", "dry_run",
    "acknowledged", "sender_injected", "send_attempted",
    "sent", "send_failed", "receipt_only", "ack_is_fix",
    "watch_is_fix", "audit_is_fix", "delivery_is_fix",
    "fixed", "live", "fixture", "sealed", "dirty",
    "advisory_only", "gating_authorized",
    "external_send_claimed", "fixed_claimed",
    "live_polling", "authenticity")
_DELIVERY_FORGED_FIELDS = (
    "gating_authorized", "external_send_claimed",
    "fixed_claimed", "scheduler_claimed",
    "persistence_claimed", "live_polling", "authenticity",
    "ack_is_fix", "watch_is_fix", "audit_is_fix",
    "delivery_is_fix", "fixed", "live")
_DELIVERY_INLINE = ("recipient", "contact", "message",
                    "sender", "sender_result")


def _delivery_totals(events: list) -> dict[str, Any]:
    counts = {k: 0 for k in _DELIVERY_SEVERITIES}
    for e in events:
        if isinstance(e, dict) and \
                e.get("severity") in counts:
            counts[e["severity"]] += 1
    totals = {k: (counts[k] if counts[k] else None)
              for k in _DELIVERY_SEVERITIES}
    totals["events"] = len(events) if events else None
    return totals


def _delivery_due(events: list) -> bool:
    return any(isinstance(e, dict) and e.get("severity")
               in _DELIVERY_DUE_SEVERITIES for e in events)


def _watch_receipt_problems(w: Any) -> list[str]:
    if not isinstance(w, dict) or not w.get("receipt_hash"):
        return ["dispatch_watch receipt required"]
    problems = []
    if w.get("kind") != "dispatch_watch":
        problems.append("critical: kind is not dispatch_watch")
    expect = _hash({k: v for k, v in w.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != w.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if w.get("sealed") is not True:
        problems.append("critical: watch receipt not sealed")
    if w.get("events") != _watch_events(
            w.get("previous"), w.get("current")):
        problems.append("critical: watch events do not "
                        "re-derive from the snapshots")
    for field in _DELIVERY_FORGED_FIELDS:
        if w.get(field) is True:
            problems.append(
                f"critical: forged {field} claim on watch")
    if w.get("fixture") is True and w.get("live") is True:
        problems.append("critical: fixture claimed as live")
    if any(k in w for k in _DELIVERY_INLINE):
        problems.append("critical: inline payload on watch")
    return problems


def _dispatch_audit_watch_delivery(
        watch_raw: Any, lane: str, recipient: str,
        dedupe_key: str, cooldown_raw: Any,
        priors_raw: Any, dry_run_raw: Any,
        ack_raw: Any, sender: Any) -> dict[str, Any]:
    """Deliver a re-derived dispatch_watch receipt once.

    Receipt-only unless a sender is injected in-process
    and dry_run is False; never delivers a clean watch.
    """
    if not lane.strip() or not recipient.strip():
        return _err("bad_input",
                    "delivery needs lane and recipient")
    try:
        watch = _parse(watch_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input",
                    "watch_receipt must be JSON object")
    problems = _watch_receipt_problems(watch)
    if problems:
        return _err("refused",
                    "refusing to deliver an inconsistent "
                    "dispatch_watch receipt: "
                    + "; ".join(problems))
    dry_run, bad = _strict_bool(dry_run_raw, "dry_run", True)
    if bad:
        return bad
    ack, bad = _strict_bool(ack_raw, "acknowledged", False)
    if bad:
        return bad
    if sender is not None and not callable(sender):
        return _err("refused",
                    "sender must be an injected callable; a "
                    "sender named in input is refused")
    cooldown_s, bad = _cooldown(cooldown_raw)
    if bad:
        return bad
    events = watch.get("events") or []
    codes = [e.get("code") for e in events
             if isinstance(e, dict)]
    due = _delivery_due(events)
    derived_key = _hash({
        "watch_receipt_hash": watch["receipt_hash"],
        "masked_recipient": _mask(recipient), "lane": lane})
    key = dedupe_key.strip() or derived_key
    suppressed, bad = _prior_suppression(
        priors_raw, key, cooldown_s, "prior_deliveries")
    if bad:
        return bad
    message = ("dispatch audit watch [" + lane + "]: "
               + (", ".join(str(c) for c in codes)
                  or "no events")
               + "; ack/watch/audit/delivery is not a fix, "
                 "fixture is not live")
    sent = attempted = failed = False
    failure = None
    if due and suppressed is None and not dry_run \
            and callable(sender):
        attempted = True
        try:
            result = sender({
                "lane": lane, "recipient": recipient,
                "message": message, "dedupe_key": key,
                "watch_receipt_hash": watch["receipt_hash"],
                "event_codes": codes})
        except Exception:  # sender errors never echo
            failed, failure = True, "sender_raised"
        else:
            raw_sent = (result.get("sent")
                        if isinstance(result, dict) else result)
            if type(raw_sent) is bool:
                sent = raw_sent
                failed = not sent
                failure = None if sent else "sender_declined"
            else:
                failed = True
                failure = "sender_result_not_strict_bool"
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_AUDIT_WATCH_DELIVERY_FORMAT,
        "lane": lane, "masked_recipient": _mask(recipient),
        "recipient_masked": True,
        "message_hash": _hash(message),
        "message_chars": len(message),
        "watch_receipt_hash": watch["receipt_hash"],
        "watch_previous": watch.get("previous"),
        "watch_current": watch.get("current"),
        "events": events, "event_codes": codes,
        "totals": _delivery_totals(events),
        "dirty": watch.get("dirty") is True,
        "advisory_only": True, "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False,
        "audit_is_fix": False, "delivery_is_fix": False,
        "delivery_due": due, "dedupe_key": key,
        "dedupe_source": ("caller" if dedupe_key.strip()
                          else "derived"),
        "cooldown_s": cooldown_s,
        "duplicate_suppressed": suppressed is not None,
        "suppression": suppressed, "dry_run": dry_run,
        "acknowledged": ack,
        "sender_injected": callable(sender),
        "send_attempted": attempted, "sent": sent,
        "send_failed": failed, "failure": failure,
        "receipt_only": not attempted,
        "next": ("suppressed inside cooldown; do not resend"
                 if suppressed else
                 "sent via injected sender; delivery/ack/"
                 "watch/audit is not a fix" if sent else
                 "not delivery-due: clean watch is never "
                 "sent; ack is not a fix" if not due else
                 "receipt only: inject a sender in-process "
                 "and set dry_run=False to send; nothing "
                 "was sent")})
    return _receipt("dispatch_audit_watch_delivery", body)


def _dispatch_audit_watch_delivery_verify(
        receipt_raw: Any) -> dict[str, Any]:
    """Re-derive a delivery receipt; trust nothing claimed.

    Events re-derive from the embedded watch snapshots,
    totals/due/dedupe re-derive from events/recipient,
    and forged sent/fixed/live/fixture/gating claims
    refuse even when the receipt is rehashed.
    """
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_audit_watch_delivery "
                    "receipt required")
    problems = []
    if claimed.get("kind") != \
            "dispatch_audit_watch_delivery":
        problems.append("critical: kind is not "
                        "dispatch_audit_watch_delivery")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if claimed.get("sealed") is not True:
        problems.append("critical: delivery receipt "
                        "not sealed")
    for field in _DELIVERY_BOOL_FIELDS:
        if field in claimed and \
                type(claimed[field]) is not bool:
            problems.append(
                f"critical: non-strict bool {field}")
            break
    fresh_events = _watch_events(
        claimed.get("watch_previous"),
        claimed.get("watch_current"))
    if claimed.get("events") != fresh_events:
        problems.append("critical: events do not re-derive "
                        "from the watch snapshots")
    if claimed.get("event_codes") != [
            e.get("code") for e in fresh_events]:
        problems.append("critical: event_codes do not "
                        "re-derive from the events")
    if claimed.get("totals") != _delivery_totals(fresh_events):
        problems.append("critical: totals do not re-derive "
                        "present-or-null from the events")
    due = _delivery_due(fresh_events)
    if claimed.get("delivery_due") is not due:
        problems.append("critical: delivery_due does not "
                        "re-derive from event severities")
    if claimed.get("dedupe_source") == "derived":
        derived = _hash({
            "watch_receipt_hash":
                claimed.get("watch_receipt_hash"),
            "masked_recipient":
                claimed.get("masked_recipient"),
            "lane": claimed.get("lane")})
        if claimed.get("dedupe_key") != derived:
            problems.append("critical: dedupe_key does not "
                            "re-derive from watch hash, "
                            "masked recipient and lane")
    if claimed.get("sent") is True and \
            claimed.get("sender_injected") is not True:
        problems.append("critical: sent claimed without "
                        "an injected sender")
    if claimed.get("sent") is True and \
            claimed.get("dry_run") is True:
        problems.append("critical: dry-run claimed sent")
    if claimed.get("sent") is True and \
            claimed.get("duplicate_suppressed") is True:
        problems.append("critical: suppressed duplicate "
                        "claimed sent")
    if claimed.get("sent") is True and not due:
        problems.append("critical: clean watch claimed "
                        "delivered when not delivery-due")
    if claimed.get("send_attempted") is True and not due:
        problems.append("critical: send attempted on a "
                        "watch that was not delivery-due")
    for field in _DELIVERY_FORGED_FIELDS:
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    if claimed.get("fixture") is True and \
            claimed.get("live") is True:
        problems.append("critical: fixture claimed as live")
    if any(k in claimed for k in _DELIVERY_INLINE):
        problems.append("critical: inline payload present")
    return _receipt("dispatch_audit_watch_delivery_verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": claimed.get("kind"),
        "rederived_events": fresh_events,
        "rederived_totals": _delivery_totals(fresh_events),
        "rederived_delivery_due": due,
        "hash_kind": "unkeyed_sha256",
        "authenticity": False, "consistency_only": True,
        "hash_note": _HASH_NOTE, "ack_is_fix": False,
        "watch_is_fix": False, "audit_is_fix": False,
        "delivery_is_fix": False, "fixed": False,
        "live": False, "fixture": False,
        "fixture_counts_as_live": False,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False})


# Audit + watch over PR936 delivery receipts (stacked
# on #936, head a5151976). Distinct from delivery
# itself: this layer sends nothing. The audit
# re-derives each delivery receipt from its embedded
# watch snapshots (events, event codes, totals
# present-or-null, delivery_due, derived dedupe) and
# recounts sent / receipt-only / suppressed / failed /
# acknowledged / delivery-due present-or-null (absent
# is null, a claimed 0 is a critical zero-fill).
# Forged sent-without-injected-sender, dry-run /
# suppressed / failed / clean-watch claimed sent,
# ack/watch/audit/delivery-as-fix, fixed/live on a
# delivery receipt, fixture-as-live, authenticity,
# gating/external/fixed/scheduler/persistence claims
# and unmasked inline payloads are critical even
# when rehashed. A delivery-due receipt that was
# never sent is a medium advisory finding (pending,
# not fixed); suppression is low, sender failure
# medium. Thresholds sealed at zero, dirty advisory
# only, never gated. The watch diffs sealed
# previous/current delivery-audit snapshots and its
# verify re-derives events, refusing a forged
# no_change rehashed. Audit verify re-runs the audit
# over the receipts and compares totals/findings.
# Unkeyed sha256 is consistency, not authenticity.
# Sends nothing, polls nothing, ack is never fixed,
# fixture is never live.

DISPATCH_DELIVERY_AUDIT_FORMAT = (
    "agent-society-dispatch-delivery-audit/1")
DISPATCH_DELIVERY_WATCH_FORMAT = (
    "agent-society-dispatch-delivery-watch/1")
DISPATCH_DELIVERY_AUDIT_THRESHOLDS = {
    "critical": 0, "high": 0, "medium": 0, "low": 0}
DISPATCH_DELIVERY_AUDIT_FINDINGS = {
    "empty_receipt_set": "high",
    "receipt_not_object": "critical",
    "receipt_kind_mismatch": "critical",
    "receipt_hash_mismatch": "critical",
    "receipt_not_sealed": "critical",
    "non_strict_bool_field": "critical",
    "events_rederive_mismatch": "critical",
    "event_codes_mismatch": "critical",
    "totals_rederive_mismatch": "critical",
    "delivery_due_mismatch": "critical",
    "dedupe_rederive_mismatch": "critical",
    "sent_without_injected_sender": "critical",
    "dry_run_claimed_sent": "critical",
    "suppressed_claimed_sent": "critical",
    "failed_claimed_sent": "critical",
    "clean_watch_claimed_sent": "critical",
    "duplicate_outcome_key": "high",
    "totals_recount_mismatch": "critical",
    "zero_filled_total": "critical",
    "ack_counted_as_fixed": "critical",
    "watch_counted_as_fixed": "critical",
    "audit_counted_as_fixed": "critical",
    "delivery_counted_as_fixed": "critical",
    "fixed_on_delivery_receipt": "critical",
    "live_on_delivery_receipt": "critical",
    "fixture_as_live": "critical",
    "forged_external_claim": "critical",
    "forged_fixed_claim": "critical",
    "forged_gating_claim": "critical",
    "authenticity_claimed": "critical",
    "inline_payload_present": "critical",
    "delivery_due_not_sent": "medium",
    "sender_failure_present": "medium",
    "suppression_present": "low",
}
DISPATCH_DELIVERY_WATCH_EVENTS = {
    "baseline": "low",
    "no_change": "low",
    "new_finding": "high",
    "finding_resolved": "low",
    "finding_growth": "high",
    "critical_present": "critical",
    "recovered": "low",
    "rung_down": "medium",
    "delivery_due_not_sent": "medium",
    "ack_counted_as_fixed": "critical",
    "delivery_counted_as_fixed": "critical",
    "fixture_as_live": "critical",
    "forged_claim_present": "critical",
}
_DELIVERY_AUDIT_TOTAL_KEYS = (
    "receipts", "sent", "receipt_only",
    "duplicate_suppressed", "send_failed",
    "acknowledged", "delivery_due",
    "duplicate_outcome_keys")
_DELIVERY_AUDIT_FORGED = {
    "external_send_claimed": "forged_external_claim",
    "fixed_claimed": "forged_fixed_claim",
    "gating_authorized": "forged_gating_claim",
    "scheduler_claimed": "forged_gating_claim",
    "persistence_claimed": "forged_gating_claim",
    "live_polling": "forged_gating_claim",
}


def _delivery_outcome_key(r: dict[str, Any]) -> str:
    """Re-derived outcome key for one delivery receipt.

    Bound to dedupe key, derived status, watch receipt
    hash and masked recipient: two receipts sharing it
    claim the same delivery outcome twice.
    """
    return _hash({
        "dedupe_key": r.get("dedupe_key"),
        "status": _dispatch_status(r),
        "watch_receipt_hash": r.get("watch_receipt_hash"),
        "masked_recipient": r.get("masked_recipient"),
    })


def _delivery_audit_finding(findings: list, code: str,
                            index: Any = None) -> None:
    findings.append({
        "code": code,
        "severity": DISPATCH_DELIVERY_AUDIT_FINDINGS[code],
        "index": index})


def _dispatch_delivery_audit(receipts_raw: Any,
                             claimed_raw: Any) -> dict[str, Any]:
    """Audit PR936 delivery receipts read-only.

    Re-derives events/totals/due/dedupe per receipt,
    recounts present-or-null, sends nothing, gates
    nothing, ack/delivery is never a fix.
    """
    try:
        rows = _parse(receipts_raw, [])
        claimed = _parse(claimed_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input",
                    "receipts/claimed_totals must be JSON")
    if isinstance(rows, dict):
        rows = rows.get("receipts") or [rows]
    if not isinstance(rows, list):
        return _err("bad_input",
                    "receipts must be a list of delivery "
                    "receipts; none is invented")
    if not isinstance(claimed, dict):
        return _err("bad_input",
                    "claimed_totals must be an object")
    bad = _cap("delivery_receipts", rows, MAX_PRIORS)
    if bad:
        return bad
    findings: list[dict[str, Any]] = []
    counts = {k: 0 for k in _DELIVERY_AUDIT_TOTAL_KEYS}
    seen_keys: dict[str, int] = {}
    hashes = []
    if not rows:
        _delivery_audit_finding(findings, "empty_receipt_set")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            _delivery_audit_finding(
                findings, "receipt_not_object", i)
            continue
        counts["receipts"] += 1
        hashes.append(r.get("receipt_hash"))
        if r.get("kind") != "dispatch_audit_watch_delivery":
            _delivery_audit_finding(
                findings, "receipt_kind_mismatch", i)
        expect = _hash({k: v for k, v in r.items() if k
                        not in ("ok", "action",
                                "receipt_hash")})
        if expect != r.get("receipt_hash"):
            _delivery_audit_finding(
                findings, "receipt_hash_mismatch", i)
        if r.get("sealed") is not True:
            _delivery_audit_finding(
                findings, "receipt_not_sealed", i)
        for field in _DELIVERY_BOOL_FIELDS:
            if field in r and type(r[field]) is not bool:
                _delivery_audit_finding(
                    findings, "non_strict_bool_field", i)
                break
        fresh_events = _watch_events(
            r.get("watch_previous"), r.get("watch_current"))
        if r.get("events") != fresh_events:
            _delivery_audit_finding(
                findings, "events_rederive_mismatch", i)
        if r.get("event_codes") != [
                e.get("code") for e in fresh_events]:
            _delivery_audit_finding(
                findings, "event_codes_mismatch", i)
        if r.get("totals") != _delivery_totals(fresh_events):
            _delivery_audit_finding(
                findings, "totals_rederive_mismatch", i)
        due = _delivery_due(fresh_events)
        if r.get("delivery_due") is not due:
            _delivery_audit_finding(
                findings, "delivery_due_mismatch", i)
        if r.get("dedupe_source") == "derived":
            derived = _hash({
                "watch_receipt_hash":
                    r.get("watch_receipt_hash"),
                "masked_recipient": r.get("masked_recipient"),
                "lane": r.get("lane")})
            if r.get("dedupe_key") != derived:
                _delivery_audit_finding(
                    findings, "dedupe_rederive_mismatch", i)
        status = _dispatch_status(r)
        if status in counts:
            counts[status] += 1
        if r.get("acknowledged") is True:
            counts["acknowledged"] += 1
        if due:
            counts["delivery_due"] += 1
        if r.get("sent") is True and \
                r.get("sender_injected") is not True:
            _delivery_audit_finding(
                findings, "sent_without_injected_sender", i)
        if r.get("sent") is True and r.get("dry_run") is True:
            _delivery_audit_finding(
                findings, "dry_run_claimed_sent", i)
        if r.get("sent") is True and \
                r.get("duplicate_suppressed") is True:
            _delivery_audit_finding(
                findings, "suppressed_claimed_sent", i)
        if r.get("sent") is True and \
                r.get("send_failed") is True:
            _delivery_audit_finding(
                findings, "failed_claimed_sent", i)
        if (r.get("sent") is True
                or r.get("send_attempted") is True) and not due:
            _delivery_audit_finding(
                findings, "clean_watch_claimed_sent", i)
        if r.get("ack_is_fix") is True or (
                r.get("acknowledged") is True
                and r.get("fixed") is True):
            _delivery_audit_finding(
                findings, "ack_counted_as_fixed", i)
        if r.get("watch_is_fix") is True:
            _delivery_audit_finding(
                findings, "watch_counted_as_fixed", i)
        if r.get("audit_is_fix") is True:
            _delivery_audit_finding(
                findings, "audit_counted_as_fixed", i)
        if r.get("delivery_is_fix") is True:
            _delivery_audit_finding(
                findings, "delivery_counted_as_fixed", i)
        if r.get("fixed") is True:
            _delivery_audit_finding(
                findings, "fixed_on_delivery_receipt", i)
        if r.get("live") is True:
            _delivery_audit_finding(
                findings, "live_on_delivery_receipt", i)
        if r.get("fixture") is True and r.get("live") is True:
            _delivery_audit_finding(
                findings, "fixture_as_live", i)
        if r.get("authenticity") is True:
            _delivery_audit_finding(
                findings, "authenticity_claimed", i)
        for field, code in _DELIVERY_AUDIT_FORGED.items():
            if r.get(field) is True:
                _delivery_audit_finding(findings, code, i)
        if any(k in r for k in _DELIVERY_INLINE):
            _delivery_audit_finding(
                findings, "inline_payload_present", i)
        if due and r.get("sent") is not True and \
                r.get("duplicate_suppressed") is not True and \
                r.get("send_failed") is not True:
            _delivery_audit_finding(
                findings, "delivery_due_not_sent", i)
        if r.get("send_failed") is True:
            _delivery_audit_finding(
                findings, "sender_failure_present", i)
        if r.get("duplicate_suppressed") is True:
            _delivery_audit_finding(
                findings, "suppression_present", i)
        key = _delivery_outcome_key(r)
        if key in seen_keys:
            counts["duplicate_outcome_keys"] += 1
            _delivery_audit_finding(
                findings, "duplicate_outcome_key", i)
        else:
            seen_keys[key] = i
    # Present-or-null: absent category is null, never 0.
    totals = {k: (counts[k] if counts[k] else None)
              for k in _DELIVERY_AUDIT_TOTAL_KEYS}
    if rows:
        totals["receipts"] = counts["receipts"]
    for k, v in claimed.items():
        if k not in totals:
            _delivery_audit_finding(
                findings, "totals_recount_mismatch")
        elif totals[k] is None and v == 0:
            _delivery_audit_finding(
                findings, "zero_filled_total")
        elif v != totals[k]:
            _delivery_audit_finding(
                findings, "totals_recount_mismatch")
    finding_counts: dict[str, Any] = {}
    for f in findings:
        finding_counts[f["code"]] = \
            finding_counts.get(f["code"], 0) + 1
    dirty = bool(findings)
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_DELIVERY_AUDIT_FORMAT,
        "status": "dirty" if dirty else "clean",
        "dirty": dirty, "advisory_only": True,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False,
        "audit_is_fix": False, "delivery_is_fix": False,
        "thresholds": dict(
            DISPATCH_DELIVERY_AUDIT_THRESHOLDS),
        "totals": totals, "findings": findings,
        "finding_counts": finding_counts,
        "receipt_hashes": hashes,
        "outcome_keys": sorted(seen_keys),
        "next": ("dirty delivery audit is advisory, never "
                 "gated; ack/watch/audit/delivery is not "
                 "a fix, fixture is not live" if dirty else
                 "clean delivery audit; ack/delivery is "
                 "still not a fix and nothing was sent")})
    return _receipt("dispatch_delivery_audit", body)


def _delivery_audit_snapshot(r: Any) -> dict[str, Any] | None:
    if not isinstance(r, dict) \
            or r.get("kind") != "dispatch_delivery_audit":
        return None
    expect = _hash({k: v for k, v in r.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != r.get("receipt_hash"):
        return None
    codes = sorted({str(f.get("code")) for f in
                    (r.get("findings") or [])
                    if isinstance(f, dict)})
    return {"receipt_hash": r.get("receipt_hash"),
            "dirty": r.get("dirty") is True,
            "totals": r.get("totals") or {},
            "finding_codes": codes,
            "finding_counts": r.get("finding_counts") or {}}


def _delivery_watch_events(prev: Any, cur: Any) -> list:
    events = []

    def add(code):
        events.append({
            "code": code,
            "severity":
                DISPATCH_DELIVERY_WATCH_EVENTS[code]})

    if cur is None:
        add("rung_down")
        return events
    if prev is None:
        add("baseline")
    else:
        old = set(prev["finding_codes"])
        new = set(cur["finding_codes"])
        if old == new and prev["totals"] == cur["totals"]:
            add("no_change")
        if new - old:
            add("new_finding")
        if old - new:
            add("finding_resolved")
        grew = any(
            cur["finding_counts"].get(c, 0)
            > prev["finding_counts"].get(c, 0)
            for c in new & old)
        if grew:
            add("finding_growth")
        if prev["dirty"] and not cur["dirty"]:
            add("recovered")
    codes = set(cur["finding_codes"])
    if any(DISPATCH_DELIVERY_AUDIT_FINDINGS.get(c)
           == "critical" for c in codes):
        add("critical_present")
    if "delivery_due_not_sent" in codes:
        add("delivery_due_not_sent")
    if "ack_counted_as_fixed" in codes:
        add("ack_counted_as_fixed")
    if "delivery_counted_as_fixed" in codes:
        add("delivery_counted_as_fixed")
    if "fixture_as_live" in codes:
        add("fixture_as_live")
    if codes & {"forged_external_claim",
                "forged_fixed_claim",
                "forged_gating_claim",
                "authenticity_claimed"}:
        add("forged_claim_present")
    return events


def _dispatch_delivery_watch(prior_raw: Any,
                             current_raw: Any) -> dict[str, Any]:
    """Watch diff over sealed delivery-audit snapshots.

    Receipt-only: no live polling, no send, dirty is
    advisory, ack/watch/audit/delivery never a fix.
    """
    try:
        prior = _parse(prior_raw, None)
        current = _parse(current_raw, None)
    except (ValueError, TypeError):
        return _err("bad_input",
                    "prior_audit/current_audit must be JSON")
    prev = _delivery_audit_snapshot(prior) if prior else None
    cur = _delivery_audit_snapshot(current) if current else None
    if prior and prev is None:
        return _err("bad_input",
                    "prior_audit must be a hash-consistent "
                    "dispatch_delivery_audit receipt")
    events = _delivery_watch_events(prev, cur)
    dirty = bool(cur and cur["dirty"]) or any(
        e["severity"] in ("critical", "high", "medium")
        for e in events)
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_DELIVERY_WATCH_FORMAT,
        "status": "dirty" if dirty else "clean",
        "dirty": dirty, "advisory_only": True,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False,
        "audit_is_fix": False, "delivery_is_fix": False,
        "events": events,
        "previous": prev, "current": cur,
        "next": ("delivery watch is advisory and "
                 "receipt-only; watching/ack/audit/"
                 "delivery is not a fix, fixture is not "
                 "live" if dirty else
                 "no delivery-audit change; ack/delivery "
                 "is still not a fix, nothing was sent")})
    return _receipt("dispatch_delivery_watch", body)


def _dispatch_delivery_audit_verify(
        receipts_raw: Any, claimed_raw: Any,
        receipt_raw: Any) -> dict[str, Any]:
    """Re-derive the delivery audit; trust nothing."""
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_delivery_audit receipt required")
    fresh = _dispatch_delivery_audit(receipts_raw, claimed_raw)
    if not fresh.get("ok"):
        return fresh
    problems = []
    if claimed.get("kind") != "dispatch_delivery_audit":
        problems.append("critical: kind is not "
                        "dispatch_delivery_audit")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if claimed.get("totals") != fresh["totals"]:
        problems.append("critical: totals do not "
                        "re-derive from the receipts")
    if claimed.get("finding_counts") != \
            fresh["finding_counts"]:
        problems.append("critical: findings do not "
                        "re-derive from the receipts")
    if claimed.get("dirty") is not fresh["dirty"]:
        problems.append("critical: dirty flag rounded "
                        "quiet or inflated")
    for field in ("gating_authorized",
                  "external_send_claimed", "fixed_claimed",
                  "ack_is_fix", "watch_is_fix",
                  "audit_is_fix", "delivery_is_fix",
                  "fixed", "live", "live_polling",
                  "authenticity"):
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    if claimed.get("fixture") and claimed.get("live"):
        problems.append("critical: fixture claimed as live")
    return _receipt("dispatch_delivery_audit_verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": claimed.get("kind"),
        "rederived_totals": fresh["totals"],
        "rederived_finding_counts": fresh["finding_counts"],
        "hash_kind": "unkeyed_sha256",
        "authenticity": False, "consistency_only": True,
        "hash_note": _HASH_NOTE, "ack_is_fix": False,
        "watch_is_fix": False, "audit_is_fix": False,
        "delivery_is_fix": False, "fixed": False,
        "live": False, "fixture": False,
        "fixture_counts_as_live": False,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False})


def _dispatch_delivery_watch_verify(
        receipt_raw: Any) -> dict[str, Any]:
    """Re-derive delivery-watch events from snapshots.

    A forged no_change refuses even when rehashed,
    because events are recomputed from the snapshot
    finding codes/totals the receipt itself carries.
    """
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_delivery_watch receipt required")
    problems = []
    if claimed.get("kind") != "dispatch_delivery_watch":
        problems.append("critical: kind is not "
                        "dispatch_delivery_watch")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    fresh_events = _delivery_watch_events(
        claimed.get("previous"), claimed.get("current"))
    if claimed.get("events") != fresh_events:
        problems.append("critical: delivery watch events "
                        "do not re-derive from snapshots")
    for field in ("gating_authorized",
                  "external_send_claimed", "fixed_claimed",
                  "ack_is_fix", "watch_is_fix",
                  "audit_is_fix", "delivery_is_fix",
                  "fixed", "live", "live_polling",
                  "authenticity"):
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    if claimed.get("fixture") and claimed.get("live"):
        problems.append("critical: fixture claimed as live")
    return _receipt("dispatch_delivery_watch_verify", {
        "verified": not problems, "problems": problems,
        "receipt_kind": claimed.get("kind"),
        "rederived_events": fresh_events,
        "hash_kind": "unkeyed_sha256",
        "authenticity": False, "consistency_only": True,
        "hash_note": _HASH_NOTE, "ack_is_fix": False,
        "watch_is_fix": False, "audit_is_fix": False,
        "delivery_is_fix": False, "fixed": False,
        "live": False, "fixture": False,
        "fixture_counts_as_live": False,
        "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False})

# Delivery over PR957 dispatch_delivery_watch receipts
# (stacked on #957, head 99f5ed56). Distinct from the
# delivery audit/watch layer, which sends nothing: this
# layer turns a sealed, re-derived delivery-watch
# receipt into at most one delivery attempt. A forged
# watch (hash mismatch, events/dirty not re-deriving
# from its embedded delivery-audit snapshots, ack/
# watch/audit/delivery-as-fix, fixed/live, fixture-as-
# live, gating/external/fixed/scheduler/persistence/
# authenticity claims, unmasked inline payload) is
# refused before any sender call, even when rehashed.
# Only medium/high/critical events are delivery_due;
# a clean baseline/no_change/recovered watch is never
# sent. A delivery_due_not_sent event stays sealed
# medium -- this layer names it (due_not_sent_present)
# and delivers it, but claims no age/repeat severity
# escalation it cannot re-derive. Sending needs a
# sender callable injected in-process plus
# dry_run=False; tool/HTTP delivery is receipt-only
# and a sender named in input is refused. Dedupe
# derives from watch receipt hash + masked recipient
# + lane unless caller-named, cooldown suppresses
# repeats, totals present-or-null. Delivery/ack/
# watch/audit is never a fix, fixture never live.

DISPATCH_DELIVERY_WATCH_DELIVERY_FORMAT = (
    "agent-society-dispatch-delivery-watch-delivery/1")


def _delivery_watch_dirty(prev: Any, cur: Any,
                          events: list) -> bool:
    return bool(isinstance(cur, dict)
                and cur.get("dirty") is True) or any(
        isinstance(e, dict) and e.get("severity")
        in _DELIVERY_DUE_SEVERITIES for e in events)


def _delivery_watch_receipt_problems(w: Any) -> list[str]:
    if not isinstance(w, dict) or not w.get("receipt_hash"):
        return ["dispatch_delivery_watch receipt required"]
    problems = []
    if w.get("kind") != "dispatch_delivery_watch":
        problems.append(
            "critical: kind is not dispatch_delivery_watch")
    expect = _hash({k: v for k, v in w.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != w.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if w.get("sealed") is not True:
        problems.append(
            "critical: delivery watch receipt not sealed")
    events = _delivery_watch_events(
        w.get("previous"), w.get("current"))
    if w.get("events") != events:
        problems.append(
            "critical: delivery watch events do not "
            "re-derive from the snapshots")
    if w.get("dirty") is not _delivery_watch_dirty(
            w.get("previous"), w.get("current"), events):
        problems.append(
            "critical: delivery watch dirty flag does "
            "not re-derive from snapshots/events")
    for field in _DELIVERY_FORGED_FIELDS:
        if w.get(field) is True:
            problems.append(
                f"critical: forged {field} claim on "
                "delivery watch")
    if w.get("fixture") is True and w.get("live") is True:
        problems.append("critical: fixture claimed as live")
    if any(k in w for k in _DELIVERY_INLINE):
        problems.append(
            "critical: inline payload on delivery watch")
    return problems


def _dispatch_delivery_watch_delivery(
        watch_raw: Any, lane: str, recipient: str,
        dedupe_key: str, cooldown_raw: Any,
        priors_raw: Any, dry_run_raw: Any,
        ack_raw: Any, sender: Any) -> dict[str, Any]:
    """Deliver a re-derived delivery-watch receipt once.

    Receipt-only unless a sender is injected in-process
    and dry_run is False; never delivers a clean watch.
    """
    if not lane.strip() or not recipient.strip():
        return _err("bad_input",
                    "delivery needs lane and recipient")
    try:
        watch = _parse(watch_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input",
                    "watch_receipt must be JSON object")
    problems = _delivery_watch_receipt_problems(watch)
    if problems:
        return _err("refused",
                    "refusing to deliver an inconsistent "
                    "dispatch_delivery_watch receipt: "
                    + "; ".join(problems))
    dry_run, bad = _strict_bool(dry_run_raw, "dry_run", True)
    if bad:
        return bad
    ack, bad = _strict_bool(ack_raw, "acknowledged", False)
    if bad:
        return bad
    if sender is not None and not callable(sender):
        return _err("refused",
                    "sender must be an injected callable; a "
                    "sender named in input is refused")
    cooldown_s, bad = _cooldown(cooldown_raw)
    if bad:
        return bad
    events = watch.get("events") or []
    codes = [e.get("code") for e in events
             if isinstance(e, dict)]
    due = _delivery_due(events)
    derived_key = _hash({
        "watch_receipt_hash": watch["receipt_hash"],
        "masked_recipient": _mask(recipient), "lane": lane})
    key = dedupe_key.strip() or derived_key
    suppressed, bad = _prior_suppression(
        priors_raw, key, cooldown_s, "prior_deliveries")
    if bad:
        return bad
    message = ("dispatch delivery watch [" + lane + "]: "
               + (", ".join(str(c) for c in codes)
                  or "no events")
               + "; ack/watch/audit/delivery is not a fix, "
                 "fixture is not live")
    sent = attempted = failed = False
    failure = None
    if due and suppressed is None and not dry_run \
            and callable(sender):
        attempted = True
        try:
            result = sender({
                "lane": lane, "recipient": recipient,
                "message": message, "dedupe_key": key,
                "watch_receipt_hash": watch["receipt_hash"],
                "event_codes": codes})
        except Exception:  # sender errors never echo
            failed, failure = True, "sender_raised"
        else:
            raw_sent = (result.get("sent")
                        if isinstance(result, dict) else result)
            if type(raw_sent) is bool:
                sent = raw_sent
                failed = not sent
                failure = None if sent else "sender_declined"
            else:
                failed = True
                failure = "sender_result_not_strict_bool"
    body = _sealed_fields()
    body.update({
        "format": DISPATCH_DELIVERY_WATCH_DELIVERY_FORMAT,
        "lane": lane, "masked_recipient": _mask(recipient),
        "recipient_masked": True,
        "message_hash": _hash(message),
        "message_chars": len(message),
        "watch_receipt_hash": watch["receipt_hash"],
        "watch_previous": watch.get("previous"),
        "watch_current": watch.get("current"),
        "events": events, "event_codes": codes,
        "totals": _delivery_totals(events),
        "dirty": watch.get("dirty") is True,
        "due_not_sent_present":
            "delivery_due_not_sent" in codes,
        "severity_escalation_claimed": False,
        "advisory_only": True, "gating_authorized": False,
        "external_send_claimed": False,
        "fixed_claimed": False, "live_polling": False,
        "audit_is_fix": False, "delivery_is_fix": False,
        "delivery_due": due, "dedupe_key": key,
        "dedupe_source": ("caller" if dedupe_key.strip()
                          else "derived"),
        "cooldown_s": cooldown_s,
        "duplicate_suppressed": suppressed is not None,
        "suppression": suppressed, "dry_run": dry_run,
        "acknowledged": ack,
        "sender_injected": callable(sender),
        "send_attempted": attempted, "sent": sent,
        "send_failed": failed, "failure": failure,
        "receipt_only": not attempted,
        "next": ("suppressed inside cooldown; do not resend"
                 if suppressed else
                 "sent via injected sender; delivery/ack/"
                 "watch/audit is not a fix" if sent else
                 "not delivery-due: clean delivery watch "
                 "is never sent; ack is not a fix"
                 if not due else
                 "receipt only: inject a sender in-process "
                 "and set dry_run=False to send; nothing "
                 "was sent")})
    return _receipt("dispatch_delivery_watch_delivery", body)


def _dispatch_delivery_watch_delivery_verify(
        receipt_raw: Any) -> dict[str, Any]:
    """Re-derive a delivery-watch delivery receipt.

    Events/dirty re-derive from the embedded snapshots,
    totals/due/dedupe/due-not-sent re-derive from
    events/recipient, and forged sent/fixed/live/
    fixture/gating/escalation claims refuse rehashed.
    """
    try:
        claimed = _parse(receipt_raw, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON")
    if not isinstance(claimed, dict) \
            or not claimed.get("receipt_hash"):
        return _err("bad_input",
                    "dispatch_delivery_watch_delivery "
                    "receipt required")
    problems = []
    if claimed.get("kind") != \
            "dispatch_delivery_watch_delivery":
        problems.append(
            "critical: kind is not "
            "dispatch_delivery_watch_delivery")
    expect = _hash({k: v for k, v in claimed.items() if k
                    not in ("ok", "action", "receipt_hash")})
    if expect != claimed.get("receipt_hash"):
        problems.append("receipt_hash mismatch: "
                        "tampered or stale")
    if claimed.get("sealed") is not True:
        problems.append("critical: delivery receipt "
                        "not sealed")
    for field in _DELIVERY_BOOL_FIELDS + (
            "due_not_sent_present",
            "severity_escalation_claimed"):
        if field in claimed and \
                type(claimed[field]) is not bool:
            problems.append(
                f"critical: non-strict bool {field}")
            break
    fresh_events = _delivery_watch_events(
        claimed.get("watch_previous"),
        claimed.get("watch_current"))
    if claimed.get("events") != fresh_events:
        problems.append(
            "critical: events do not re-derive from "
            "the delivery watch snapshots")
    if claimed.get("event_codes") != [
            e.get("code") for e in fresh_events]:
        problems.append("critical: event_codes do not "
                        "re-derive from the events")
    if claimed.get("totals") != _delivery_totals(fresh_events):
        problems.append("critical: totals do not re-derive "
                        "present-or-null from the events")
    due = _delivery_due(fresh_events)
    if claimed.get("delivery_due") is not due:
        problems.append("critical: delivery_due does not "
                        "re-derive from event severities")
    if claimed.get("dirty") is not _delivery_watch_dirty(
            claimed.get("watch_previous"),
            claimed.get("watch_current"), fresh_events):
        problems.append("critical: dirty does not "
                        "re-derive from snapshots/events")
    if claimed.get("due_not_sent_present") is not (
            "delivery_due_not_sent" in
            [e.get("code") for e in fresh_events]):
        problems.append("critical: due_not_sent_present "
                        "does not re-derive from events")
    if claimed.get("severity_escalation_claimed") is True:
        problems.append("critical: forged severity "
                        "escalation claim")
    if claimed.get("dedupe_source") == "derived":
        derived = _hash({
            "watch_receipt_hash":
                claimed.get("watch_receipt_hash"),
            "masked_recipient":
                claimed.get("masked_recipient"),
            "lane": claimed.get("lane")})
        if claimed.get("dedupe_key") != derived:
            problems.append(
                "critical: dedupe_key does not re-derive "
                "from watch hash, masked recipient and lane")
    if claimed.get("sent") is True and \
            claimed.get("sender_injected") is not True:
        problems.append("critical: sent claimed without "
                        "an injected sender")
    if claimed.get("sent") is True and \
            claimed.get("dry_run") is True:
        problems.append("critical: dry-run claimed sent")
    if claimed.get("sent") is True and \
            claimed.get("duplicate_suppressed") is True:
        problems.append("critical: suppressed duplicate "
                        "claimed sent")
    if claimed.get("sent") is True and \
            claimed.get("send_failed") is True:
        problems.append("critical: failed send "
                        "claimed sent")
    if claimed.get("sent") is True and not due:
        problems.append("critical: clean delivery watch "
                        "claimed delivered when not due")
    if claimed.get("send_attempted") is True and not due:
        problems.append("critical: send attempted on a "
                        "watch that was not delivery-due")
    for field in _DELIVERY_FORGED_FIELDS:
        if claimed.get(field) is True:
            problems.append(
                f"critical: forged {field} claim")
    if claimed.get("fixture") is True and \
            claimed.get("live") is True:
        problems.append("critical: fixture claimed as live")
    if any(k in claimed for k in _DELIVERY_INLINE):
        problems.append("critical: inline payload present")
    return _receipt(
        "dispatch_delivery_watch_delivery_verify", {
            "verified": not problems, "problems": problems,
            "receipt_kind": claimed.get("kind"),
            "rederived_events": fresh_events,
            "rederived_totals":
                _delivery_totals(fresh_events),
            "rederived_delivery_due": due,
            "hash_kind": "unkeyed_sha256",
            "authenticity": False, "consistency_only": True,
            "hash_note": _HASH_NOTE, "ack_is_fix": False,
            "watch_is_fix": False, "audit_is_fix": False,
            "delivery_is_fix": False, "fixed": False,
            "live": False, "fixture": False,
            "fixture_counts_as_live": False,
            "gating_authorized": False,
            "external_send_claimed": False,
            "fixed_claimed": False, "live_polling": False})


_PLAIN = (("deliver delivery watch",
           "dispatch_delivery_watch_delivery"),
          ("delivery watch delivery",
           "dispatch_delivery_watch_delivery"),
          ("audit delivery receipts",
           "dispatch_delivery_audit"),
          ("watch delivery audit",
           "dispatch_delivery_watch"),
          ("deliver dispatch audit watch",
           "dispatch_audit_watch_delivery"),
          ("dispatch audit watch delivery",
           "dispatch_audit_watch_delivery"),
          ("watch dispatch audit", "dispatch_watch"),
          ("audit dispatch receipts", "dispatch_audit"),
          ("dispatch audit", "dispatch_audit"),
          ("roster", "roster"), ("who is on the team", "roster"),
          ("claim", "claim"), ("heartbeat", "heartbeat"),
          ("hand over", "handover"), ("handover", "handover"),
          ("debate", "debate"), ("rotate breaker", "roles"),
          ("roles", "roles"), ("vote", "vote"),
          ("decision log", "decision_log"),
          ("escalate", "escalate"), ("dispatch", "dispatch"),
          ("watch this lane", "watch"), ("watch", "watch"),
          ("seal this receipt", "seal"), ("seal", "seal"),
          ("verify", "verify"),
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
                  receipt: Any = None, recipient: str = "",
                  contact: str = "", message: str = "",
                  dedupe_key: str = "", cooldown_s: Any = None,
                  prior_dispatches: Any = None,
                  prior_watches: Any = None,
                  dry_run: Any = None,
                  receipts: Any = None,
                  claimed_totals: Any = None,
                  prior_audit: Any = None,
                  current_audit: Any = None,
                  watch_receipt: Any = None,
                  prior_deliveries: Any = None,
                  sender: Any = None) -> dict[str, Any]:
    """Agent-society receipts; plain words via ``query``."""
    # sender is deliberately excluded: it is an injected
    # callable, never input data, and must not be serialized.
    blob = json.dumps([query, members, lane, claimant, files,
                       existing_claims, state, topic, positions,
                       proposal, votes, decisions, entry, issue,
                       proof, recipient, contact, message,
                       dedupe_key, prior_dispatches,
                       prior_watches, receipt, receipts,
                       claimed_totals, prior_audit,
                       current_audit, watch_receipt,
                       prior_deliveries],
                      ensure_ascii=False, default=str)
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
                      "stale heartbeat names successor need",
                      "dispatch sends only via an injected "
                      "sender; tool/HTTP dispatch is receipt-only",
                      "watch is never a fix and claims no live "
                      "polling",
                      "unkeyed SHA-256 is consistency, not "
                      "authenticity",
                      "recipients masked; dedupe/cooldown "
                      "suppress repeats",
                      "dispatch audit re-derives receipts, "
                      "present-or-null, dirty advisory "
                      "never gated, ack never fixed",
                      "audit-watch delivery sends only a "
                      "re-derived delivery-due watch via an "
                      "injected sender; clean watch never "
                      "sent, delivery never a fix",
                      "delivery audit/watch re-derives "
                      "delivery receipts present-or-null, "
                      "due-but-unsent is advisory, dirty "
                      "never gated, delivery never a fix",
                      "delivery-watch delivery sends only "
                      "a re-derived delivery-due watch via "
                      "an injected sender; clean watch "
                      "never sent, no severity escalation "
                      "claimed, delivery never a fix"],
            "caps": {"members": MAX_MEMBERS, "claims": MAX_CLAIMS,
                     "positions": MAX_POSITIONS,
                     "decisions": MAX_DECISIONS,
                     "priors": MAX_PRIORS}})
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
    if act == "dispatch":
        return _dispatch(lane, recipient, message, dedupe_key,
                         cooldown_s, prior_dispatches, dry_run,
                         acknowledged, sender)
    if act == "watch":
        return _watch(lane, member or claimant or owner, contact,
                      heartbeat_age_s, acknowledged, proof,
                      dedupe_key, cooldown_s, prior_watches)
    if act == "seal":
        return _seal(receipt)
    if act == "verify":
        return _verify(receipt)
    if act == "dispatch_audit":
        return _dispatch_audit(receipts, claimed_totals)
    if act == "dispatch_audit_verify":
        return _dispatch_audit_verify(
            receipts, claimed_totals, receipt)
    if act == "dispatch_watch":
        return _dispatch_watch(prior_audit, current_audit)
    if act == "dispatch_watch_verify":
        return _dispatch_watch_verify(receipt)
    if act == "dispatch_audit_watch_delivery":
        return _dispatch_audit_watch_delivery(
            watch_receipt if watch_receipt is not None
            else receipt, lane, recipient, dedupe_key,
            cooldown_s, prior_deliveries, dry_run,
            acknowledged, sender)
    if act == "dispatch_audit_watch_delivery_verify":
        return _dispatch_audit_watch_delivery_verify(receipt)
    if act == "dispatch_delivery_audit":
        return _dispatch_delivery_audit(
            receipts, claimed_totals)
    if act == "dispatch_delivery_audit_verify":
        return _dispatch_delivery_audit_verify(
            receipts, claimed_totals, receipt)
    if act == "dispatch_delivery_watch":
        return _dispatch_delivery_watch(
            prior_audit, current_audit)
    if act == "dispatch_delivery_watch_verify":
        return _dispatch_delivery_watch_verify(receipt)
    if act == "dispatch_delivery_watch_delivery":
        return _dispatch_delivery_watch_delivery(
            watch_receipt if watch_receipt is not None
            else receipt, lane, recipient, dedupe_key,
            cooldown_s, prior_deliveries, dry_run,
            acknowledged, sender)
    if act == "dispatch_delivery_watch_delivery_verify":
        return _dispatch_delivery_watch_delivery_verify(
            receipt)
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
            "never a fix and fixture never counts as live, "
            "dispatch/watch/seal receipts (dispatch is "
            "receipt-only here: sending needs a sender callable "
            "injected in-process, never named in input; "
            "recipients masked, dedupe/cooldown suppress "
            "repeats, strict bools, sealed unkeyed SHA-256 is "
            "consistency not authenticity, ack/watch never a "
            "fix), and receipt verification. Distinct from "
            "team_os. Plain words: 'team roster', 'claim this "
            "lane', 'rotate breaker', 'vote on this', 'decision "
            "log', 'dispatch', 'watch this lane', 'seal this "
            "receipt', 'audit dispatch receipts', 'watch "
            "dispatch audit', 'deliver dispatch audit "
            "watch', 'audit delivery receipts', "
            "'watch delivery audit', 'deliver delivery "
            "watch'. Audit/watch over dispatch "
            "receipts re-derives hashes/outcome keys, "
            "recounts present-or-null, dirty advisory "
            "never gated, ack/watch/audit never a fix, "
            "fixture never live, forged claims refused "
            "rehashed. Delivery over a re-derived "
            "dispatch_watch receipt is receipt-only here, "
            "sends only delivery-due (medium+) events via "
            "a sender injected in-process, dedupe/cooldown "
            "suppress repeats, clean watch never sent, "
            "delivery/ack/watch/audit never a fix. "
            "Delivery audit/watch over delivery receipts "
            "re-derives events/totals/due/dedupe, "
            "recounts present-or-null, due-but-unsent "
            "advisory medium, dirty never gated, "
            "ack/watch/audit/delivery never a fix, "
            "fixture never live, forged claims refused "
            "rehashed; sends nothing. Delivery-watch "
            "delivery over a re-derived "
            "dispatch_delivery_watch receipt is "
            "receipt-only here, sends only delivery-due "
            "(medium+) events via a sender injected "
            "in-process, dedupe/cooldown suppress "
            "repeats, clean watch never sent, "
            "due-but-unsent stays sealed medium with "
            "no escalation claimed, delivery/ack/watch/"
            "audit never a fix. "
            "Actions: status, roster, claim, "
            "heartbeat, handover, debate, roles, vote, "
            "decision_log, escalate, dispatch, watch, seal, "
            "verify, dispatch_audit, "
            "dispatch_audit_verify, dispatch_watch, "
            "dispatch_watch_verify, "
            "dispatch_audit_watch_delivery, "
            "dispatch_audit_watch_delivery_verify, "
            "dispatch_delivery_audit, "
            "dispatch_delivery_audit_verify, "
            "dispatch_delivery_watch, "
            "dispatch_delivery_watch_verify, "
            "dispatch_delivery_watch_delivery, "
            "dispatch_delivery_watch_delivery_verify."),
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
                      "escalate|dispatch|watch|seal|verify|"
                      "dispatch_audit|dispatch_audit_verify|"
                      "dispatch_watch|dispatch_watch_verify|"
                      "dispatch_audit_watch_delivery|"
                      "dispatch_audit_watch_delivery_verify|"
                      "dispatch_delivery_audit|"
                      "dispatch_delivery_audit_verify|"
                      "dispatch_delivery_watch|"
                      "dispatch_delivery_watch_verify|"
                      "dispatch_delivery_watch_delivery|"
                      "dispatch_delivery_watch_delivery_verify",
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
            "recipient": "str — masked in dispatch receipts",
            "message": "str — hashed in receipts, never echoed",
            "dedupe_key": "str — derived when omitted",
            "cooldown_s": "int seconds 0..86400",
            "prior_dispatches": "JSON [{dedupe_key, age_s}]",
            "prior_watches": "JSON [{dedupe_key, age_s}]",
            "dry_run": "strict bool (default true; dispatch "
                       "via tool/HTTP is always receipt-only)",
            "receipts": "JSON list of dispatch receipts "
                        "for dispatch_audit, or delivery "
                        "receipts for dispatch_delivery_audit",
            "claimed_totals": "JSON present-or-null totals",
            "prior_audit": "JSON dispatch_audit or "
                           "dispatch_delivery_audit receipt",
            "current_audit": "JSON dispatch_audit or "
                             "dispatch_delivery_audit receipt",
            "watch_receipt": "JSON dispatch_watch or "
                             "dispatch_delivery_watch "
                             "receipt for delivery",
            "prior_deliveries": "JSON [{dedupe_key, age_s}]",
        },
        examples=["team roster", "claim this lane",
                  "rotate breaker", "decision log",
                  "watch this lane", "seal this receipt",
                  "audit dispatch receipts",
                  "watch dispatch audit",
                  "deliver dispatch audit watch",
                  "audit delivery receipts",
                  "watch delivery audit",
                  "deliver delivery watch"],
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
                           receipt: str = "",
                           recipient: str = "",
                           contact: str = "",
                           message: str = "",
                           dedupe_key: str = "",
                           cooldown_s: str = "",
                           prior_dispatches: str = "",
                           prior_watches: str = "",
                           receipts: str = "",
                           claimed_totals: str = "",
                           prior_audit: str = "",
                           current_audit: str = "",
                           watch_receipt: str = "",
                           prior_deliveries: str = "",
                           dry_run: str = "") -> dict[str, Any]:
        return agent_society(
            action=action, query=query, members=members, lane=lane,
            claimant=claimant, files=files,
            existing_claims=existing_claims, member=member,
            heartbeat_age_s=heartbeat_age_s,
            from_member=from_member, to_member=to_member,
            state=state, open_items=open_items,
            topic=topic,
            positions=positions, current_breaker=current_breaker,
            proposal=proposal, votes=votes, quorum=quorum,
            decisions=decisions, entry=entry, issue=issue,
            severity=severity, owner=owner, proof=proof,
            receipt=receipt, recipient=recipient,
            contact=contact, message=message,
            dedupe_key=dedupe_key,
            cooldown_s=cooldown_s or None,
            prior_dispatches=prior_dispatches,
            prior_watches=prior_watches,
            receipts=receipts,
            claimed_totals=claimed_totals,
            prior_audit=prior_audit,
            current_audit=current_audit,
            watch_receipt=watch_receipt,
            prior_deliveries=prior_deliveries,
            dry_run=_boundary_bool(dry_run),
            acknowledged=_boundary_bool(acknowledged)
            if action.strip().lower() in (
                "dispatch", "watch",
                "dispatch_audit_watch_delivery",
                "dispatch_delivery_watch_delivery")
            else acknowledged)
