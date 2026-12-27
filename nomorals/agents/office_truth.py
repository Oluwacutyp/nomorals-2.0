"""3D office truth layer: desk state derived from receipts, never asserted.

Vrede's first-person office (glass rooms, a desk per agent, walk the
floor, approach to inspect) is only worth building over proven state.
A pretty office over fake telemetry is worse than a board.  This slice
is the truth layer the 3D surface renders, pure and deterministic:

* A desk is ``working`` only when three proofs line up: an active
  claim, a fresh receipt (landed / verdict / handoff / heartbeat /
  claim) inside the staleness window, and the receipt's verified
  performer is the desk's own agent.  A relayed receipt names its
  relayer separately; relaying never becomes performing.
* Asserted activity without that proof is named, never animated:
  ``fake_activity`` (asserted busy, no receipt), ``stale`` (receipt
  older than the window), ``performer_mismatch``, ``head_mismatch``
  (receipt head differs from the claim head), ``future_receipt``.
  ``animated`` is True only for proven ``working`` desks, so the 3D
  surface cannot show busywork without a receipt.
* No claim and no fresh receipt is ``idle`` when a fresh heartbeat
  proves the agent is around, else ``unknown`` -- absent evidence is
  named, never rendered as presence.  (The roundtable substrate
  defaults presence to "present"; the office must not.)
* :func:`floor_layout` places desks deterministically in glass rooms
  (grid coordinates, room per desk) so a first-person surface has a
  stable floor to walk; :func:`inspect_desk` is the approach-to-
  inspect read: claim, head, last verified action + age, verdict /
  handoff state, and every honesty finding by name.

Pure stdlib, caller clock (``now_s``), no I/O.  Garbage is a typed
refusal (:class:`OfficeTruthError`, stable ``code``) naming the field
without echoing its value; secret-shaped text is refused the same
way and never appears in any output.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Mapping, Sequence

__all__ = ["OfficeTruthError", "desk_state", "floor_layout",
           "inspect_desk", "RECEIPT_KINDS", "DESK_STATES"]

RECEIPT_KINDS = ("claim", "heartbeat", "landed", "verdict", "handoff")
DESK_STATES = ("working", "idle", "stale", "unknown", "fake_activity",
               "performer_mismatch", "head_mismatch", "future_receipt")
DEFAULT_STALE_AFTER_S = 900
_MAX_DESKS = 64
_MAX_TEXT = 200
_SECRET_RE = re.compile(
    r"(api[_-]?key|password|passwd|secret|token|bearer|private[_-]?key)"
    r"\s*[:=]\s*\S+", re.IGNORECASE)
_HEAD_RE = re.compile(r"^[0-9a-f]{7,64}$")


class OfficeTruthError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _bad(field: str, why: str) -> OfficeTruthError:
    return OfficeTruthError("bad_input", f"{field}: {why}")


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad(field, "must be a non-empty string")
    value = value.strip()
    if len(value) > _MAX_TEXT:
        raise _bad(field, "too long")
    if _SECRET_RE.search(value):
        raise _bad(field, "secret-shaped text refused")
    return value


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(field, "must be a number")
    if not math.isfinite(value):
        raise _bad(field, "must be finite")
    return float(value)


def _head(value: Any, field: str) -> str:
    value = _text(value, field).lower()
    if not _HEAD_RE.match(value):
        raise _bad(field, "must be a hex commit head")
    return value


def _claim(raw: Any) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise _bad("claim", "must be a mapping or null")
    unknown = set(raw) - {"title", "head_sha", "claimed_at_s", "board_log"}
    if unknown:
        raise _bad("claim", "unknown field")
    out = {"title": _text(raw.get("title"), "claim.title"),
           "head_sha": _head(raw.get("head_sha"), "claim.head_sha"),
           "claimed_at_s": _number(raw.get("claimed_at_s"),
                                   "claim.claimed_at_s")}
    if raw.get("board_log") is not None:
        log = raw["board_log"]
        if isinstance(log, bool) or not isinstance(log, int) or log < 1:
            raise _bad("claim.board_log", "must be a positive int")
        out["board_log"] = log
    return out


def _receipt(raw: Any) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise _bad("receipt", "must be a mapping or null")
    unknown = set(raw) - {"kind", "at_s", "performer", "relayed_by",
                          "head_sha", "evidence_hash", "note"}
    if unknown:
        raise _bad("receipt", "unknown field")
    kind = raw.get("kind")
    if kind not in RECEIPT_KINDS:
        raise _bad("receipt.kind", "unknown receipt kind")
    out = {"kind": kind,
           "at_s": _number(raw.get("at_s"), "receipt.at_s"),
           "performer": _text(raw.get("performer"), "receipt.performer")}
    if raw.get("relayed_by") is not None:
        out["relayed_by"] = _text(raw["relayed_by"], "receipt.relayed_by")
    if raw.get("head_sha") is not None:
        out["head_sha"] = _head(raw["head_sha"], "receipt.head_sha")
    if raw.get("evidence_hash") is not None:
        out["evidence_hash"] = _head(raw["evidence_hash"],
                                     "receipt.evidence_hash")
    if raw.get("note") is not None:
        out["note"] = _text(raw["note"], "receipt.note")
    return out


def desk_state(desk: Any, *, now_s: float,
               stale_after_s: float = DEFAULT_STALE_AFTER_S) -> dict:
    """Derive one desk's proven state; asserted status is only compared."""
    if not isinstance(desk, Mapping):
        raise _bad("desk", "must be a mapping")
    unknown = set(desk) - {"agent_id", "label", "asserted_status",
                           "claim", "receipt"}
    if unknown:
        raise _bad("desk", "unknown field")
    now = _number(now_s, "now_s")
    window = _number(stale_after_s, "stale_after_s")
    if window <= 0:
        raise _bad("stale_after_s", "must be positive")
    agent = _text(desk.get("agent_id"), "desk.agent_id")
    label = _text(desk.get("label") or agent, "desk.label")
    asserted = desk.get("asserted_status")
    if asserted is not None and asserted not in ("busy", "idle", "away"):
        raise _bad("desk.asserted_status", "unknown asserted status")
    claim = _claim(desk.get("claim"))
    receipt = _receipt(desk.get("receipt"))
    findings: list[str] = []
    age = None
    if receipt is not None:
        age = now - receipt["at_s"]
        if age < 0:
            findings.append("future_receipt")
        elif age > window:
            findings.append("stale_receipt")
        if receipt["performer"] != agent:
            findings.append("performer_mismatch")
        if (claim is not None and receipt.get("head_sha") is not None
                and not (claim["head_sha"].startswith(receipt["head_sha"])
                         or receipt["head_sha"].startswith(
                             claim["head_sha"]))):
            findings.append("head_mismatch")
    fresh = receipt is not None and age is not None and 0 <= age <= window
    proven = fresh and not findings
    if proven and claim is not None:
        state = "working"
    elif "future_receipt" in findings:
        state = "future_receipt"
    elif "performer_mismatch" in findings:
        state = "performer_mismatch"
    elif "head_mismatch" in findings:
        state = "head_mismatch"
    elif asserted == "busy" and not proven:
        # The Breaker seed: busy asserted, proof absent or stale.
        state = "fake_activity"
        findings.append("asserted_busy_without_proof")
    elif claim is not None and not proven:
        state = "stale" if receipt is not None else "unknown"
        if receipt is None:
            findings.append("claim_without_receipt")
    elif proven:
        state = "idle"  # fresh receipt, no active claim: around, not busy
    else:
        state = "unknown"
        findings.append("no_evidence")
    return {"agent_id": agent, "label": label, "state": state,
            "animated": state == "working",
            "asserted_status": asserted,
            "claim": claim, "receipt": receipt,
            "receipt_age_s": age, "stale_after_s": window,
            "findings": findings}


def floor_layout(desks: Any, *, now_s: float,
                 stale_after_s: float = DEFAULT_STALE_AFTER_S,
                 columns: int = 2) -> dict:
    """Deterministic glass-room floor: one room + desk per agent."""
    if isinstance(desks, (str, bytes, Mapping)) \
            or not isinstance(desks, Sequence):
        raise _bad("desks", "must be a sequence of desks")
    if not desks:
        raise _bad("desks", "must not be empty")
    if len(desks) > _MAX_DESKS:
        raise _bad("desks", "too many desks")
    if isinstance(columns, bool) or not isinstance(columns, int) \
            or not 1 <= columns <= 8:
        raise _bad("columns", "must be an int between 1 and 8")
    states = [desk_state(d, now_s=now_s, stale_after_s=stale_after_s)
              for d in desks]
    ids = [s["agent_id"] for s in states]
    if len(set(ids)) != len(ids):
        raise _bad("desks", "duplicate agent_id")
    rooms = []
    for i, s in enumerate(states):
        rooms.append({**s, "room": f"glass-{i + 1}",
                      "position": {"x": i % columns, "y": i // columns,
                                   "z": 0},
                      "desk": {"x": i % columns, "y": i // columns,
                               "facing": "floor"}})
    counts = {state: sum(1 for s in states if s["state"] == state)
              for state in DESK_STATES}
    digest = hashlib.sha256(json.dumps(
        [[s["agent_id"], s["state"], s["findings"]] for s in states],
        sort_keys=True).encode()).hexdigest()
    return {"verdict": "floor_ready", "rooms": rooms, "counts": counts,
            "animated_desks": [s["agent_id"] for s in states
                               if s["animated"]],
            "floor_hash": digest, "generated_at_s": _number(now_s, "now_s")}


def inspect_desk(floor: Any, agent_id: Any) -> dict:
    """Approach-to-inspect read for one desk on a laid-out floor."""
    if not isinstance(floor, Mapping) \
            or floor.get("verdict") != "floor_ready" \
            or not isinstance(floor.get("rooms"), list):
        raise _bad("floor", "must be a floor_layout result")
    agent = _text(agent_id, "agent_id")
    for room in floor["rooms"]:
        if room.get("agent_id") == agent:
            claim, receipt = room.get("claim"), room.get("receipt")
            return {"agent_id": agent, "label": room["label"],
                    "room": room["room"], "position": room["position"],
                    "state": room["state"], "animated": room["animated"],
                    "claim_title": claim["title"] if claim else None,
                    "claim_head": claim["head_sha"] if claim else None,
                    "board_log": claim.get("board_log") if claim else None,
                    "last_verified_action": receipt["kind"]
                    if receipt else None,
                    "last_verified_age_s": room["receipt_age_s"],
                    "verified_performer": receipt["performer"]
                    if receipt else None,
                    "relayed_by": receipt.get("relayed_by")
                    if receipt else None,
                    "findings": room["findings"]}
    return {"agent_id": agent, "state": "unknown",
            "findings": ["no_such_desk"], "animated": False}
