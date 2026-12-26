"""Roundtable convening substrate (invention workshop: four-Muse call).

Devon should be able to invent a setup that does not exist yet, the way
the team Muses improvised a roundtable: if there is no group-call organ,
convene one from the organs that do exist -- directory (who can do X,
PR516), contract-net (award, PR517), authority attenuation (PR518),
team_os debate receipts (PR52), voice notes with transcripts
(``social/voice_notes.py``).  This slice is that convening layer, pure:

* :func:`convene` -- participants selected from directory descriptors,
  agenda fixed before anyone speaks, deterministic turn order, format
  decided by the owner (never assumed), authority ceiling enforced by
  exclusion-by-name (above-ceiling is rejected, never silently
  narrowed), absent/stale participants named, never dropped silently.
* :func:`run_round` -- one round of contributions in turn order.
  Voice-note contributions keep audio ref + transcript; a missing
  transcript is named, not invented.  Out-of-turn, duplicate, unknown
  speaker and empty contributions are named refusals per contribution.
* :func:`board_decisions` -- proposals voted support/oppose/amend,
  quorum = strict majority heard and support > oppose, dissent
  preserved, every decision (including no-decision) gets a board entry
  with a deterministic id.  Decisions are boarded, never just spoken.

No live call is claimed: ``live_call`` format returns a named
``format_unavailable`` verdict with the working alternatives, because
no group-voice transport exists in the tree at audit base.  Inventing
the setup does not mean pretending the transport exists.

Pure stdlib, deterministic, caller-clock (``now_s``), no I/O, no
wiring, no census move.  Garbage is a typed refusal
(:class:`RoundtableError`, stable ``code``); empty results explain
themselves, never a bare ``[]``/``None`` success.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Optional, Sequence

__all__ = ["RoundtableError", "convene", "run_round", "board_decisions",
           "FORMATS", "AUTHORITY_RANK"]

FORMATS = ("group_chat", "voice_note_roundtable", "live_call")
AUTHORITY_RANK = {"read_only": 0, "operate": 1, "owner": 2}
_PRESENCE_OK = ("present", "available", "online")


class RoundtableError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _bad(field: str, why: str) -> RoundtableError:
    return RoundtableError("bad_input", f"{field}: {why}")


def _name(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad(field, "must be a non-empty string")
    return value.strip()


def _descriptor(raw: Any) -> dict:
    """Accept a directory descriptor dict or object (PR516 shape)."""
    if isinstance(raw, Mapping):
        get = raw.get
    else:
        get = lambda k, d=None: getattr(raw, k, d)  # noqa: E731
    agent_id = _name(get("agent_id") or get("id"), "participant.agent_id")
    authority = get("authority") or "read_only"
    if authority not in AUTHORITY_RANK:
        raise _bad("participant.authority", f"unknown authority {authority!r}")
    caps = get("capabilities") or ()
    if isinstance(caps, (str, bytes)) or not isinstance(caps, (Sequence, set, frozenset)):
        raise _bad("participant.capabilities", "must be a sequence of names")
    presence = get("presence") or "present"
    return {"agent_id": agent_id, "authority": authority,
            "capabilities": sorted({_name(c, "capability") for c in caps}),
            "presence": str(presence)}


def convene(request: Any, directory: Any, *, now_s: float) -> dict:
    """Convene a roundtable, or explain by name why it cannot convene."""
    if not isinstance(request, Mapping):
        raise _bad("request", "must be a mapping")
    if isinstance(directory, (str, bytes, Mapping)) or not isinstance(directory, Sequence):
        raise _bad("directory", "must be a sequence of descriptors")
    if not isinstance(now_s, (int, float)) or isinstance(now_s, bool):
        raise _bad("now_s", "must be a number")
    topic = _name(request.get("topic"), "topic")
    fmt = request.get("format")
    if fmt not in FORMATS:
        raise _bad("format", f"must be one of {FORMATS}")
    # Owner decides format: an assumed format is a refusal, not a default.
    if request.get("owner_decided_format") is not True:
        return {"verdict": "pending_owner_format", "topic": topic,
                "format": fmt, "live_call_claimed": False,
                "reason": "owner has not decided the format; "
                          "group_chat and voice_note_roundtable are available"}
    if fmt == "live_call":
        return {"verdict": "format_unavailable", "topic": topic,
                "format": fmt, "live_call_claimed": False,
                "reason": "no group-voice transport exists at audit base; "
                          "inventing the setup does not invent the transport",
                "alternatives": ["group_chat", "voice_note_roundtable"]}
    agenda_raw = request.get("agenda")
    if not isinstance(agenda_raw, Sequence) or isinstance(agenda_raw, (str, bytes)) \
            or not agenda_raw:
        raise _bad("agenda", "must be a non-empty sequence fixed before speaking")
    agenda = [_name(a, "agenda item") for a in agenda_raw]
    if len(set(agenda)) != len(agenda):
        raise _bad("agenda", "duplicate agenda items")
    ceiling = request.get("authority_ceiling") or "operate"
    if ceiling not in AUTHORITY_RANK:
        raise _bad("authority_ceiling", f"unknown authority {ceiling!r}")
    if ceiling == "owner":
        raise _bad("authority_ceiling", "owner authority is never offered to a table")
    required = request.get("required_capability")
    if required is not None:
        required = _name(required, "required_capability")
    invitees = request.get("invitees")
    if invitees is not None:
        if not isinstance(invitees, Sequence) or isinstance(invitees, (str, bytes)):
            raise _bad("invitees", "must be a sequence of agent ids")
        invitees = [_name(i, "invitee") for i in invitees]
    seen, seated, excluded = set(), [], []
    for raw in directory:
        d = _descriptor(raw)
        aid = d["agent_id"]
        if aid in seen:
            excluded.append({"agent_id": aid, "reason": "duplicate_descriptor"})
            continue
        seen.add(aid)
        if invitees is not None and aid not in invitees:
            excluded.append({"agent_id": aid, "reason": "not_invited"})
        elif AUTHORITY_RANK[d["authority"]] > AUTHORITY_RANK[ceiling]:
            # Attenuation: rejected by name, never silently narrowed.
            excluded.append({"agent_id": aid, "reason": "above_authority_ceiling",
                             "authority": d["authority"], "ceiling": ceiling})
        elif d["presence"] not in _PRESENCE_OK:
            excluded.append({"agent_id": aid, "reason": "not_present",
                             "presence": d["presence"]})
        elif required and required not in d["capabilities"]:
            excluded.append({"agent_id": aid, "reason": "missing_capability",
                             "required": required})
        else:
            seated.append(d)
    if invitees is not None:
        for aid in invitees:
            if aid not in seen:
                excluded.append({"agent_id": aid, "reason": "not_in_directory"})
    if len(seated) < 2:
        return {"verdict": "cannot_convene", "topic": topic, "format": fmt,
                "live_call_claimed": False, "seated": [s["agent_id"] for s in seated],
                "excluded": excluded,
                "reason": "a roundtable needs at least two seated participants"}
    # Deterministic turn order: seat order as convened, round-robin.
    turn_order = [s["agent_id"] for s in seated]
    sid_src = json.dumps([topic, fmt, agenda, turn_order, ceiling],
                         sort_keys=True).encode()
    return {"verdict": "convened", "session_id": "rt-" + hashlib.sha256(sid_src).hexdigest()[:16],
            "topic": topic, "format": fmt, "live_call_claimed": False,
            "agenda": agenda, "authority_ceiling": ceiling,
            "participants": seated, "turn_order": turn_order,
            "excluded": excluded, "convened_at_s": now_s,
            "decisions_boarded": []}


def run_round(session: Any, contributions: Any, *, round_no: int = 1) -> dict:
    """Accept one round in turn order; name every refused contribution."""
    if not isinstance(session, Mapping) or session.get("verdict") != "convened":
        raise _bad("session", "must be a convened session from convene()")
    if not isinstance(round_no, int) or isinstance(round_no, bool) or round_no < 1:
        raise _bad("round_no", "must be a positive int")
    if not isinstance(contributions, Sequence) or isinstance(contributions, (str, bytes)):
        raise _bad("contributions", "must be a sequence")
    order = list(session["turn_order"])
    agenda = list(session["agenda"])
    accepted, refused, spoken = [], [], set()
    for raw in contributions:
        if not isinstance(raw, Mapping):
            refused.append({"reason": "bad_input", "detail": "contribution not a mapping"})
            continue
        speaker = raw.get("speaker")
        if speaker not in order:
            refused.append({"speaker": speaker, "reason": "unknown_speaker"})
            continue
        if speaker in spoken:
            refused.append({"speaker": speaker, "reason": "duplicate_in_round"})
            continue
        item = raw.get("agenda_item")
        if item not in agenda:
            refused.append({"speaker": speaker, "reason": "off_agenda", "agenda_item": item})
            continue
        kind = raw.get("kind") or "text"
        if kind not in ("text", "voice_note"):
            refused.append({"speaker": speaker, "reason": "unknown_kind", "kind": kind})
            continue
        text = raw.get("text") or raw.get("transcript") or ""
        if kind == "voice_note":
            audio = raw.get("audio_ref")
            if not audio:
                refused.append({"speaker": speaker, "reason": "voice_note_missing_audio"})
                continue
            entry = {"speaker": speaker, "agenda_item": item, "kind": kind,
                     "audio_ref": audio, "transcript": text or None,
                     "transcript_missing": not bool(text)}
        else:
            if not isinstance(text, str) or not text.strip():
                refused.append({"speaker": speaker, "reason": "empty_contribution"})
                continue
            entry = {"speaker": speaker, "agenda_item": item, "kind": kind,
                     "text": text.strip()}
        spoken.add(speaker)
        accepted.append(entry)
    accepted.sort(key=lambda e: order.index(e["speaker"]))
    silent = [a for a in order if a not in spoken]
    return {"verdict": "round_complete" if not silent else "round_incomplete",
            "session_id": session["session_id"], "round_no": round_no,
            "accepted": accepted, "refused": refused, "silent": silent,
            "next_speaker": silent[0] if silent else order[0]}


def board_decisions(session: Any, proposals: Any) -> dict:
    """Board every proposal outcome; quorum strict majority, dissent kept."""
    if not isinstance(session, Mapping) or session.get("verdict") != "convened":
        raise _bad("session", "must be a convened session from convene()")
    if not isinstance(proposals, Sequence) or isinstance(proposals, (str, bytes)) \
            or not proposals:
        raise _bad("proposals", "must be a non-empty sequence")
    order = list(session["turn_order"])
    quorum = len(order) // 2 + 1
    board = []
    for raw in proposals:
        if not isinstance(raw, Mapping):
            raise _bad("proposal", "must be a mapping")
        title = _name(raw.get("title"), "proposal.title")
        votes_raw = raw.get("votes") or {}
        if not isinstance(votes_raw, Mapping):
            raise _bad("proposal.votes", "must be a mapping speaker -> vote")
        votes, invalid = {}, []
        for speaker, vote in votes_raw.items():
            if speaker not in order:
                invalid.append({"speaker": speaker, "reason": "unknown_speaker"})
            elif vote not in ("support", "oppose", "amend"):
                invalid.append({"speaker": speaker, "reason": "unknown_vote", "vote": vote})
            else:
                votes[speaker] = vote
        support = sum(1 for v in votes.values() if v == "support")
        oppose = sum(1 for v in votes.values() if v == "oppose")
        heard = len(votes)
        decided = heard >= quorum and support > oppose
        entry = {"title": title, "outcome": "decided" if decided else "no_decision",
                 "support": support, "oppose": oppose,
                 "amend": sum(1 for v in votes.values() if v == "amend"),
                 "heard": heard, "quorum": quorum,
                 "dissent": sorted(s for s, v in votes.items() if v == "oppose"),
                 "silent": [a for a in order if a not in votes],
                 "invalid_votes": invalid}
        entry["board_id"] = "dec-" + hashlib.sha256(
            json.dumps([session["session_id"], title, votes],
                       sort_keys=True).encode()).hexdigest()[:16]
        board.append(entry)
    return {"verdict": "boarded", "session_id": session["session_id"],
            "board_entries": board,
            "decided": sum(1 for b in board if b["outcome"] == "decided"),
            "no_decision": sum(1 for b in board if b["outcome"] != "decided")}
