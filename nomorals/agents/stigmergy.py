"""Stigmergic help routing: decaying traces instead of direct bidding.

Workshop 11 audit (main Wave227): the pieces exist separately -- the
blackboard (``agents/blackboard.py``) is a shared store whose entries
expire by TTL, the swarm board posts briefs and @mentions that are
explicitly "never a routed message", the mesh broadcasts tasks that
the first polling node claims, the agent directory (open PR516)
carries presence plus a static shrunk-reliability score, contract-net
(open PR517) runs a direct announce/bid/award market, identity_trust
keeps observed peer-reputation counts, and router_select routes tasks
to *models*, not helpers.  What none of them does is coordinate
indirectly through the environment:

* a helper leaves a *trace* on a topic when it helps (or fails, or
  refuses) -- later help requests on that topic are attracted to the
  strongest trace without anyone bidding, polling, or being named;
* traces *evaporate*: strength decays with a half-life, so last
  month's hero does not outrank this week's worker forever, and a
  trace past its max age is stale by name, never silently counted;
* failure and refusal leave *negative* traces -- a helper who keeps
  breaking a topic repels routing until the trace decays, instead of
  being re-picked because its success count never goes down;
* anti-herding is explicit: recent assignments and load penalise the
  strongest trace, and an exploration bonus keeps trace-less helpers
  reachable so the first helper to succeed does not capture a topic
  forever (rich-get-richer is the classic stigmergy failure);
* self-reported success is a claim, not a grant: it deposits at half
  weight and is named unverified, while a self-reported failure
  deposits at full weight (it is against the reporter's interest);
* identity is re-checked at route time: presence, capacity,
  capability, authority ceiling and posted price are all evaluated
  when the request routes, so a strong trace can never resurrect an
  offline, full, incapable or above-ceiling helper.

This complements contract-net rather than duplicating it: contract-net
is the direct market (announce, bid, award) for work worth bidding
on; stigmergy is the ambient layer for "who usually helps with X"
when nobody should have to bid.  A posted price on a helper and a
budget on a request are checked as a bound, never negotiated here.

Pure stdlib, plain mappings in, plain dicts out, explicit ``now_s``
everywhere (no wall clock).  No I/O, no wiring, no census.  Every
verdict is named -- ``routed`` / ``no_route`` / ``bad_input`` for
routing, never a bare empty list -- and every exclusion, stale trace
and score component is reported so a routing decision can be
explained after the fact.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

__all__ = [
    "deposit_trace",
    "prune_traces",
    "reinforce_outcome",
    "route_help",
    "trace_strength",
]

TRACE_KINDS = ("success", "failure", "refusal", "presence")
# Signed base weight per kind before decay / verification scaling.
KIND_WEIGHT = {"success": 1.0, "failure": -1.5, "refusal": -0.4,
               "presence": 0.15}
PRESENCE_STATES = ("available", "busy", "offline", "unknown")
AUTHORITY_ORDER = ("read_only", "operate", "owner")
DEFAULT_HALF_LIFE_S = 7 * 86400.0
DEFAULT_MAX_AGE_S = 60 * 86400.0
DEFAULT_STALE_PRESENCE_S = 3600.0
MAX_TRACES = 5000
MAX_HELPERS = 200
MAX_WEIGHT = 5.0


def _is_num(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool) and math.isfinite(value))


def _name(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _bad(field: str, reason: str) -> dict:
    return {"verdict": "bad_input", "field": field, "reason": reason,
            "routed_to": None, "candidates": [], "exclusions": []}


def _validate_traces(traces: Any) -> tuple[list[dict] | None, dict | None]:
    """Normalise a trace ledger, or return a bad_input verdict."""
    if traces is None:
        return [], None
    if isinstance(traces, (str, bytes)) or not isinstance(traces, Sequence):
        return None, _bad("traces", "traces must be a sequence of mappings")
    if len(traces) > MAX_TRACES:
        return None, _bad(
            "traces",
            f"{len(traces)} traces exceeds the {MAX_TRACES} bound; "
            "prune before routing, never truncate silently")
    out: list[dict] = []
    for i, raw in enumerate(traces):
        if not isinstance(raw, Mapping):
            return None, _bad(f"traces[{i}]", "trace must be a mapping")
        helper = _name(raw.get("helper"))
        topic = _name(raw.get("topic"))
        kind = raw.get("kind")
        at = raw.get("at_s")
        weight = raw.get("weight", KIND_WEIGHT.get(kind, 0.0))
        if helper is None:
            return None, _bad(f"traces[{i}].helper", "helper name required")
        if topic is None:
            return None, _bad(f"traces[{i}].topic", "topic required")
        if kind not in TRACE_KINDS:
            return None, _bad(f"traces[{i}].kind",
                              f"kind must be one of {TRACE_KINDS}")
        if not _is_num(at):
            return None, _bad(f"traces[{i}].at_s",
                              "at_s must be a finite number (explicit time)")
        if not _is_num(weight) or weight == 0 or abs(weight) > MAX_WEIGHT:
            return None, _bad(
                f"traces[{i}].weight",
                f"weight must be finite, non-zero, |weight| <= {MAX_WEIGHT}")
        # Sign must agree with the kind: a "failure" carrying a
        # positive weight is a forged trace, refused by name.
        if (weight > 0) != (KIND_WEIGHT[kind] > 0):
            return None, _bad(
                f"traces[{i}].weight",
                f"{kind} traces must carry a "
                f"{'positive' if KIND_WEIGHT[kind] > 0 else 'negative'} "
                "weight; sign-flipped traces are refused")
        out.append({"helper": helper, "topic": topic, "kind": kind,
                    "at_s": float(at), "weight": float(weight),
                    "source": _name(raw.get("source")) or "",
                    "verified": raw.get("verified") is True})
    return out, None


def _decayed(trace: Mapping, now_s: float, half_life_s: float) -> float:
    age = now_s - trace["at_s"]
    return trace["weight"] * (0.5 ** (age / half_life_s))


def trace_strength(traces: Any, *, helper: Any, topic: Any, now_s: Any,
                   half_life_s: float = DEFAULT_HALF_LIFE_S,
                   max_age_s: float = DEFAULT_MAX_AGE_S) -> dict:
    """Decayed net trace strength for one helper on one topic.

    Future-dated traces (clock skew or forgery) and traces past
    ``max_age_s`` contribute zero and are counted by name -- a stale
    trace never resurrects a helper, and an empty ledger reports
    ``no_traces`` rather than a vacuous zero-strength success.
    """
    helper_n, topic_n = _name(helper), _name(topic)
    if helper_n is None:
        return _bad("helper", "helper name required")
    if topic_n is None:
        return _bad("topic", "topic required")
    if not _is_num(now_s):
        return _bad("now_s", "now_s must be a finite number")
    if not _is_num(half_life_s) or half_life_s <= 0:
        return _bad("half_life_s", "half_life_s must be positive")
    if not _is_num(max_age_s) or max_age_s <= 0:
        return _bad("max_age_s", "max_age_s must be positive")
    ledger, err = _validate_traces(traces)
    if err:
        return err
    mine = [t for t in ledger
            if t["helper"] == helper_n and t["topic"] == topic_n]
    fresh = [t for t in mine if 0 <= now_s - t["at_s"] <= max_age_s]
    future = [t for t in mine if t["at_s"] > now_s]
    stale = [t for t in mine if now_s - t["at_s"] > max_age_s]
    strength = sum(_decayed(t, now_s, half_life_s) for t in fresh)
    return {
        "verdict": "measured" if mine else "no_traces",
        "helper": helper_n, "topic": topic_n,
        "strength": round(strength, 6),
        "traces_seen": len(mine), "traces_fresh": len(fresh),
        "traces_stale": len(stale), "traces_future": len(future),
        "by_kind": {k: sum(1 for t in fresh if t["kind"] == k)
                    for k in TRACE_KINDS},
        "unverified_fresh": sum(1 for t in fresh if not t["verified"]),
        "newest_at_s": max((t["at_s"] for t in mine), default=None),
    }


def deposit_trace(traces: Any, *, helper: Any, topic: Any, kind: Any,
                  at_s: Any, weight: Any = None,
                  source: Any = "", verified: Any = False) -> dict:
    """Append one trace to the ledger (input ledger is not mutated)."""
    ledger, err = _validate_traces(traces)
    if err:
        return {**err, "traces": []}
    candidate = {"helper": helper, "topic": topic, "kind": kind,
                 "at_s": at_s, "source": source,
                 "verified": verified is True}
    if weight is not None:
        candidate["weight"] = weight
    checked, err = _validate_traces([candidate])
    if err:
        return {**err, "traces": ledger}
    return {"verdict": "deposited", "trace": checked[0],
            "traces": ledger + checked,
            "ledger_size": len(ledger) + 1}


def reinforce_outcome(traces: Any, *, helper: Any, topic: Any,
                      outcome: Any, at_s: Any,
                      verified: Any = False) -> dict:
    """Deposit the trace an outcome earns, with claim-not-grant scaling.

    Verified success deposits full weight; self-reported success
    deposits half and is named unverified.  Failure deposits full
    negative weight whether verified or not (reporting your own
    failure is against interest, so it needs no discount).  Refusal
    is a small negative: declining is honest, but routing should
    still learn who declines a topic.
    """
    if outcome not in ("success", "failure", "refusal"):
        return {**_bad("outcome",
                       "outcome must be success, failure or refusal"),
                "traces": []}
    is_verified = verified is True
    weight = KIND_WEIGHT[outcome]
    notes: list[str] = []
    if outcome == "success" and not is_verified:
        weight *= 0.5
        notes.append("unverified_success_half_weight")
    result = deposit_trace(traces, helper=helper, topic=topic,
                           kind=outcome, at_s=at_s, weight=weight,
                           source="outcome", verified=is_verified)
    if result["verdict"] == "deposited":
        result["notes"] = notes
        result["deposited_weight"] = weight
    return result


def prune_traces(traces: Any, *, now_s: Any,
                 max_age_s: float = DEFAULT_MAX_AGE_S) -> dict:
    """Drop evaporated traces, naming every drop; future traces are
    kept and flagged as anomalies, never silently deleted or counted.
    """
    if not _is_num(now_s):
        return {**_bad("now_s", "now_s must be a finite number"),
                "traces": []}
    if not _is_num(max_age_s) or max_age_s <= 0:
        return {**_bad("max_age_s", "max_age_s must be positive"),
                "traces": []}
    ledger, err = _validate_traces(traces)
    if err:
        return {**err, "traces": []}
    kept = [t for t in ledger if now_s - t["at_s"] <= max_age_s]
    pruned = [t for t in ledger if now_s - t["at_s"] > max_age_s]
    return {"verdict": "pruned", "traces": kept,
            "kept": len(kept), "pruned_stale": len(pruned),
            "future_anomalies": sum(1 for t in kept if t["at_s"] > now_s)}


def _validate_helpers(helpers: Any) -> tuple[list[dict] | None, dict | None]:
    if isinstance(helpers, (str, bytes)) or not isinstance(helpers, Sequence):
        return None, _bad("helpers", "helpers must be a sequence of mappings")
    if len(helpers) > MAX_HELPERS:
        return None, _bad("helpers",
                          f"{len(helpers)} helpers exceeds {MAX_HELPERS}")
    out: list[dict] = []
    seen: set[str] = set()
    for i, raw in enumerate(helpers):
        if not isinstance(raw, Mapping):
            return None, _bad(f"helpers[{i}]", "helper must be a mapping")
        hid = _name(raw.get("id"))
        if hid is None:
            return None, _bad(f"helpers[{i}].id", "helper id required")
        if hid in seen:
            return None, _bad(f"helpers[{i}].id",
                              f"duplicate helper id {hid!r}; one helper, "
                              "one identity -- duplicates are refused")
        seen.add(hid)
        presence = raw.get("presence", "unknown")
        if presence not in PRESENCE_STATES:
            return None, _bad(f"helpers[{i}].presence",
                              f"presence must be one of {PRESENCE_STATES}")
        last_seen = raw.get("last_seen_s")
        if last_seen is not None and not _is_num(last_seen):
            return None, _bad(f"helpers[{i}].last_seen_s",
                              "last_seen_s must be a finite number")
        load, capacity = raw.get("load", 0), raw.get("capacity", 1)
        if not _is_num(load) or load < 0:
            return None, _bad(f"helpers[{i}].load", "load must be >= 0")
        if not _is_num(capacity) or capacity <= 0:
            return None, _bad(f"helpers[{i}].capacity",
                              "capacity must be positive")
        caps = raw.get("capabilities", [])
        if isinstance(caps, (str, bytes)) or not isinstance(caps, Sequence):
            return None, _bad(f"helpers[{i}].capabilities",
                              "capabilities must be a sequence of names")
        cap_names = [_name(c) for c in caps]
        if any(c is None for c in cap_names):
            return None, _bad(f"helpers[{i}].capabilities",
                              "capability names must be non-empty strings")
        authority = raw.get("authority", "read_only")
        if authority not in AUTHORITY_ORDER:
            return None, _bad(f"helpers[{i}].authority",
                              f"authority must be one of {AUTHORITY_ORDER}")
        price = raw.get("price", 0)
        if not _is_num(price) or price < 0:
            return None, _bad(f"helpers[{i}].price", "price must be >= 0")
        recent = raw.get("recent_assignments", 0)
        if not _is_num(recent) or recent < 0:
            return None, _bad(f"helpers[{i}].recent_assignments",
                              "recent_assignments must be >= 0")
        out.append({"id": hid, "presence": presence,
                    "last_seen_s": last_seen, "load": float(load),
                    "capacity": float(capacity),
                    "capabilities": cap_names, "authority": authority,
                    "price": float(price),
                    "recent_assignments": float(recent)})
    return out, None


def route_help(request: Any, helpers: Any, traces: Any, *,
               now_s: Any,
               half_life_s: float = DEFAULT_HALF_LIFE_S,
               max_age_s: float = DEFAULT_MAX_AGE_S,
               stale_presence_s: float = DEFAULT_STALE_PRESENCE_S) -> dict:
    """Route one help request to the helper its topic traces attract.

    Hard exclusions are checked at route time and named per helper:
    the requester themself, offline/unknown/stale presence, at
    capacity, missing capability, authority below the request's
    requirement (rejected, never silently narrowed), and posted
    price above budget.  Survivors are scored on bounded decayed
    trace strength, an exploration bonus that shrinks as a helper
    accumulates traces on the topic, load headroom, and a herding
    penalty for recent assignments.  Urgent requests explore less.
    The verdict names the routed helper, a reserve, every candidate's
    score components, and every exclusion -- or ``no_route`` with
    what would unblock it.  Never a bare empty result.
    """
    if not isinstance(request, Mapping):
        return _bad("request", "request must be a mapping")
    topic = _name(request.get("topic"))
    requester = _name(request.get("requester"))
    if topic is None:
        return _bad("request.topic", "topic required")
    if requester is None:
        return _bad("request.requester", "requester required")
    if not _is_num(now_s):
        return _bad("now_s", "now_s must be a finite number")
    for field, value in (("half_life_s", half_life_s),
                         ("max_age_s", max_age_s),
                         ("stale_presence_s", stale_presence_s)):
        if not _is_num(value) or value <= 0:
            return _bad(field, f"{field} must be positive")
    capability = request.get("capability")
    if capability is not None and _name(capability) is None:
        return _bad("request.capability", "capability must be a name")
    required_authority = request.get("required_authority", "read_only")
    if required_authority not in AUTHORITY_ORDER:
        return _bad("request.required_authority",
                    f"must be one of {AUTHORITY_ORDER}")
    budget = request.get("budget")
    if budget is not None and (not _is_num(budget) or budget < 0):
        return _bad("request.budget", "budget must be >= 0")
    urgency = request.get("urgency", "normal")
    if urgency not in ("normal", "urgent"):
        return _bad("request.urgency", "urgency must be normal or urgent")
    excluded_raw = request.get("exclude", [])
    if isinstance(excluded_raw, (str, bytes)) or not isinstance(
            excluded_raw, Sequence):
        return _bad("request.exclude", "exclude must be a sequence of names")
    excluded = {_name(x) for x in excluded_raw}
    if None in excluded:
        return _bad("request.exclude", "excluded names must be non-empty")

    helper_list, err = _validate_helpers(helpers)
    if err:
        return err
    ledger, err = _validate_traces(traces)
    if err:
        return err
    if not helper_list:
        return {"verdict": "no_route", "routed_to": None, "reserve": None,
                "topic": topic, "candidates": [], "exclusions": [],
                "unblock": ["no helpers supplied; register a helper or "
                            "announce the request on contract-net"]}

    topic_traces = [t for t in ledger if t["topic"] == topic]
    total_fresh = sum(1 for t in topic_traces
                      if 0 <= now_s - t["at_s"] <= max_age_s)
    candidates: list[dict] = []
    exclusions: list[dict] = []
    for helper in helper_list:
        reasons: list[str] = []
        if helper["id"] == requester:
            reasons.append("requester_self")
        if helper["id"] in excluded:
            reasons.append("explicitly_excluded")
        if helper["presence"] == "offline":
            reasons.append("offline")
        elif helper["presence"] == "unknown":
            reasons.append("presence_unknown")
        elif helper["last_seen_s"] is None:
            reasons.append("presence_unstamped")
        elif now_s - helper["last_seen_s"] > stale_presence_s:
            reasons.append(
                f"stale_presence:{int(now_s - helper['last_seen_s'])}s")
        elif helper["last_seen_s"] > now_s:
            reasons.append("presence_from_future")
        if helper["load"] >= helper["capacity"]:
            reasons.append("at_capacity")
        if capability is not None and _name(capability) not in \
                helper["capabilities"]:
            reasons.append(f"missing_capability:{_name(capability)}")
        if AUTHORITY_ORDER.index(helper["authority"]) < \
                AUTHORITY_ORDER.index(required_authority):
            reasons.append(
                f"authority_below_required:{helper['authority']}"
                f"<{required_authority}")
        if budget is not None and helper["price"] > budget:
            reasons.append(f"price_above_budget:{helper['price']}>{budget}")
        measured = trace_strength(
            ledger, helper=helper["id"], topic=topic, now_s=now_s,
            half_life_s=half_life_s, max_age_s=max_age_s)
        if reasons:
            exclusions.append({"helper": helper["id"], "reasons": reasons,
                               "trace_strength": measured["strength"],
                               "traces_stale": measured["traces_stale"]})
            continue
        strength = measured["strength"]
        # Bounded trace term: tanh-shaped via s/(1+|s|) so a mountain
        # of old successes cannot drown every other signal.
        trace_term = strength / (1.0 + abs(strength))
        fresh_n = measured["traces_fresh"]
        exploration = math.sqrt(
            math.log(total_fresh + 2.0) / (fresh_n + 1.0))
        exploration = min(exploration, 1.0)
        if urgency == "urgent":
            exploration *= 0.25
        headroom = 1.0 - helper["load"] / helper["capacity"]
        herding = min(helper["recent_assignments"], 10.0) / 10.0
        busy = 0.15 if helper["presence"] == "busy" else 0.0
        score = (2.0 * trace_term + 0.6 * exploration
                 + 0.4 * headroom - 0.8 * herding - busy)
        candidates.append({
            "helper": helper["id"], "score": round(score, 6),
            "components": {
                "trace_strength": strength,
                "trace_term": round(trace_term, 6),
                "exploration": round(exploration, 6),
                "headroom": round(headroom, 6),
                "herding_penalty": round(herding, 6),
                "busy_penalty": busy},
            "traces_fresh": fresh_n,
            "traces_stale": measured["traces_stale"],
            "traces_future": measured["traces_future"],
            "by_kind": measured["by_kind"],
            "price": helper["price"]})
    candidates.sort(key=lambda c: (-c["score"], c["helper"]))
    if not candidates:
        unblock = sorted({r.split(":")[0] for e in exclusions
                          for r in e["reasons"]})
        return {"verdict": "no_route", "routed_to": None, "reserve": None,
                "topic": topic, "candidates": [],
                "exclusions": exclusions,
                "unblock": [f"resolve exclusion: {u}" for u in unblock]
                or ["no eligible helper"]}
    return {"verdict": "routed", "routed_to": candidates[0]["helper"],
            "reserve": (candidates[1]["helper"]
                        if len(candidates) > 1 else None),
            "topic": topic, "urgency": urgency,
            "candidates": candidates, "exclusions": exclusions,
            "topic_traces_fresh": total_fresh,
            "notes": (["urgent_exploration_reduced"]
                      if urgency == "urgent" else [])}
