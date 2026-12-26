"""Deterministic synthesis of independent seat verdicts (workshop 9).

Scoped gap, not a new tribunal organ: ``agents/debate.py`` already runs
coder/critic, PanelDebate confidence-weighted votes and ``arbitrate``;
``llm/adjudicate.py`` is the model judge; ``research/consensus.py`` is
the literature meter.  What none of them gives the coding loop is a
pure, deterministic synthesis over *structured verdicts already cast*
by independent seats (author / seam / surface / Breaker), where:

* the author seat is excluded by name (nobody breaks their own work);
* one seat, one ballot — duplicates are refused, not double-counted;
* abstain / unknown never counts toward quorum or the denominator;
* self-reported confidence can only modulate weight inside a band,
  never dominate observed reliability (shrunk to a prior);
* a tie or near-tie is ``no_decision`` with escalation named — never
  a silent default to the first position;
* dissent is preserved by name with its evidence, and the weight gap
  that would flip the outcome is computed, not asserted.

Pure stdlib, no I/O, no model calls. Wired into
``agents/merge_packet.evaluate_merge_packet``: every packet evaluation
synthesizes its current-head, non-author seat verdicts and carries the
result as ``synthesis`` (advisory; the packet blockers stay the gate).
"""

from __future__ import annotations

import math
import re
from typing import Any

__all__ = ["synthesize_verdicts"]

_ABSTAIN = {"", "abstain", "unknown", "none", "no_verdict"}
_MAX_BALLOTS = 64
_MAX_EVIDENCE = 20
_SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}"
    r"|(?i:(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S{8,}))")


def _bad(field: str, why: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "reason": why,
            "winner": None, "dissent": [], "excluded": []}


def _weight(ballot: dict[str, Any]) -> float | str:
    """Effective weight, or an error string naming the bad field."""
    conf = ballot.get("confidence")
    if conf is not None:
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) \
                or not math.isfinite(conf) or not 0.0 <= conf <= 1.0:
            return "confidence must be a finite number in [0, 1]"
    trials = ballot.get("trials")
    successes = ballot.get("successes")
    if (trials is None) != (successes is None):
        return "trials and successes must be given together"
    if trials is not None:
        for name, val in (("trials", trials), ("successes", successes)):
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                return f"{name} must be a non-negative int"
        if successes > trials:
            return "successes cannot exceed trials"
        reliability = (successes + 2.0) / (trials + 4.0)  # shrunk prior
    else:
        reliability = 0.5  # unobserved seat: prior, named in output
    band = 0.5 + 0.5 * conf if conf is not None else 0.75
    weight = reliability * band
    evidence = ballot.get("evidence") or []
    if not evidence:
        weight *= 0.5  # unevidenced ballot counts, at half, and is named
    return weight


def synthesize_verdicts(
    ballots: Any,
    *,
    subject: Any = None,
    author_seat: Any = None,
    quorum: Any = 2,
    tie_margin: Any = 0.05,
) -> dict[str, Any]:
    """Synthesize structured seat ballots into one named verdict.

    Each ballot: ``{"seat": str, "choice": str|None, "confidence"?:
    float, "evidence"?: [str], "trials"?: int, "successes"?: int}``.
    Returns decided / no_decision / insufficient_evidence / bad_input,
    always with denominator, excluded and dissent named — never a bare
    empty success.
    """
    if not isinstance(subject, str) or not subject.strip():
        return _bad("subject", "subject must be a non-empty string")
    if author_seat is not None and (
            not isinstance(author_seat, str) or not author_seat.strip()):
        return _bad("author_seat", "author_seat must be a non-empty string")
    if isinstance(quorum, bool) or not isinstance(quorum, int) or quorum < 1:
        return _bad("quorum", "quorum must be a positive int")
    if isinstance(tie_margin, bool) \
            or not isinstance(tie_margin, (int, float)) \
            or not math.isfinite(tie_margin) or not 0.0 <= tie_margin < 1.0:
        return _bad("tie_margin", "tie_margin must be finite in [0, 1)")
    if not isinstance(ballots, (list, tuple)):
        return _bad("ballots", "ballots must be a list of ballot dicts")
    if len(ballots) > _MAX_BALLOTS:
        return _bad("ballots", f"at most {_MAX_BALLOTS} ballots")
    if len(subject.strip()) > 200 or _SECRET_RE.search(subject):
        return _bad("subject", "subject too long or secret-shaped; not echoed")

    seen: set[str] = set()
    decisive: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for i, ballot in enumerate(ballots):
        if not isinstance(ballot, dict):
            return _bad(f"ballots[{i}]", "ballot must be a dict")
        seat = ballot.get("seat")
        if not isinstance(seat, str) or not seat.strip():
            return _bad(f"ballots[{i}].seat", "seat must be non-empty string")
        seat = seat.strip()
        if len(seat) > 80 or _SECRET_RE.search(seat):
            return _bad(f"ballots[{i}].seat",
                        "seat too long or secret-shaped; not echoed")
        if seat in seen:
            return _bad(f"ballots[{i}].seat",
                        f"duplicate seat {seat!r}: one seat, one ballot")
        seen.add(seat)
        choice = ballot.get("choice")
        if choice is not None and not isinstance(choice, str):
            return _bad(f"ballots[{i}].choice", "choice must be str or None")
        evidence = ballot.get("evidence") or []
        if not isinstance(evidence, (list, tuple)) or \
                not all(isinstance(e, str) for e in evidence):
            return _bad(f"ballots[{i}].evidence",
                        "evidence must be a list of strings")
        if len(evidence) > _MAX_EVIDENCE or \
                any(len(e) > 500 for e in evidence):
            return _bad(f"ballots[{i}].evidence",
                        "evidence capped at 20 items of 500 chars")
        if isinstance(choice, str) and (len(choice.strip()) > 80
                                        or _SECRET_RE.search(choice)):
            return _bad(f"ballots[{i}].choice",
                        "choice too long or secret-shaped; not echoed")
        if any(_SECRET_RE.search(e) for e in evidence):
            return _bad(f"ballots[{i}].evidence",
                        "evidence is secret-shaped; refused, not echoed")
        weight = _weight(ballot)
        if isinstance(weight, str):
            return _bad(f"ballots[{i}]", weight)
        entry = {"seat": seat,
                 "choice": choice.strip() if isinstance(choice, str) else None,
                 "weight": round(weight, 6),
                 "evidence": list(evidence),
                 "unevidenced": not evidence,
                 "reliability_observed": ballot.get("trials") is not None}
        if author_seat is not None and seat == author_seat.strip():
            excluded.append({**entry, "excluded_reason": "author_seat"})
        elif entry["choice"] is None or entry["choice"].lower() in _ABSTAIN:
            excluded.append({**entry, "excluded_reason": "abstain_or_unknown"})
        else:
            decisive.append(entry)

    base = {"subject": subject.strip(), "winner": None,
            "denominator": {"ballots": len(ballots),
                            "decisive": len(decisive),
                            "excluded": len(excluded)},
            "excluded": excluded, "dissent": [],
            "unevidenced_seats": [d["seat"] for d in decisive
                                  if d["unevidenced"]]}
    if len(decisive) < quorum:
        return {**base, "verdict": "insufficient_evidence",
                "reason": f"{len(decisive)} decisive independent ballot(s) "
                          f"below quorum {quorum}",
                "dissent": decisive, "escalate": True}

    totals: dict[str, float] = {}
    for d in decisive:
        totals[d["choice"]] = totals.get(d["choice"], 0.0) + d["weight"]
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    total_weight = sum(totals.values())
    top_choice, top_weight = ranked[0]
    runner_weight = ranked[1][1] if len(ranked) > 1 else 0.0
    gap = top_weight - runner_weight
    dissent = [d for d in decisive if d["choice"] != top_choice]
    shares = {c: round(w / total_weight, 6) for c, w in ranked}
    if len(ranked) > 1 and gap <= tie_margin * total_weight:
        return {**base, "verdict": "no_decision", "shares": shares,
                "reason": "tie or near-tie inside tie_margin; "
                          "escalate, never default to first position",
                "dissent": decisive, "escalate": True,
                "what_would_flip": round(gap, 6)}
    return {**base, "verdict": "decided", "winner": top_choice,
            "shares": shares, "unanimous": not dissent,
            "dissent": dissent, "escalate": False,
            "what_would_flip": round(gap, 6)}
