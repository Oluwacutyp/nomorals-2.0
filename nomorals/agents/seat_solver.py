"""Review-seat solver + presence-aware work stealing (pure slice).

Workshop 10 audit (main Wave226): the pieces exist separately --
team_os (open PR52) rotates reviewer/breaker through non-author
members and expires stale claims into handover successors, the agent
directory (PR516) carries presence, contract-net (PR517) awards tasks
to eligible bidders, delegation enforces worker != verifier, and the
mesh reclaims orphan tasks. What none of them does is solve the
*seats* as constraints at assignment time:

* seam / surface / breaker are distinct seats held by distinct
  members -- rotation by lane sequence can hand reviewer and breaker
  to the same member silently when the team is small;
* presence is checked fresh at solve time -- a member who went
  silent, is offline, or whose presence is unknown is excluded by
  name, never assigned on a stale record;
* capacity is a hard bound -- a member at capacity is excluded, not
  overloaded because rotation reached them;
* author, co-authors, declared conflicts and explicit exclusions
  never hold a seat, each exclusion named per member per seat;
* an unfillable seat is a named verdict with what would unblock it,
  never a silent double-seat or a bare empty result;
* work stealing is fenced: only an expired claim is stealable, the
  thief must be present and under capacity and not the owner, and
  the steal must name the expected owner/expiry it observed -- if
  the claim moved since, the steal is refused as stale instead of
  hijacking live work. Blocked-but-unexpired work is not stealable;
  it wants a successor lane, not a thief.

Pure stdlib, plain mappings in, plain dicts out. No I/O, no wiring,
no census. Scoring is deterministic and explained per assignment:
department match, shrunk reliability, load headroom, presence
freshness, name tie-break. The solver is exact (permutation search)
for the bounded seat/member counts it accepts, and refuses larger
inputs by name rather than approximating silently.
"""

from __future__ import annotations

import itertools
import math
from typing import Any, Mapping, Sequence

__all__ = ["solve_review_seats", "plan_steal", "steal_candidates"]

DEFAULT_SEATS = ("seam", "surface", "breaker")
PRESENCE_STATES = ("available", "busy", "offline", "unknown")
MAX_SEATS = 5
MAX_MEMBERS = 12


def _bad(field: str, message: str) -> dict:
    return {"verdict": "bad_input", "field": field, "reason": message,
            "assignments": {}, "unfilled": [], "exclusions": []}


def _is_num(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool) and math.isfinite(value))


def _clean_name(value: Any, field: str) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _clean_names(value: Any, field: str) -> list[str] | None:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, Sequence):
        return None
    out = []
    for item in value:
        name = _clean_name(item, field)
        if name is None:
            return None
        if name not in out:
            out.append(name)
    return out


def _parse_member(raw: Any) -> dict | None:
    if not isinstance(raw, Mapping):
        return None
    member_id = _clean_name(raw.get("id"), "id")
    if member_id is None:
        return None
    presence = raw.get("presence", "unknown")
    if presence not in PRESENCE_STATES:
        return None
    last_seen = raw.get("last_seen_s")
    if last_seen is not None and not _is_num(last_seen):
        return None
    load = raw.get("load", 0)
    capacity = raw.get("capacity", 1)
    if not _is_num(load) or load < 0:
        return None
    if not _is_num(capacity) or capacity < 0:
        return None
    departments = _clean_names(raw.get("departments"), "departments")
    capabilities = _clean_names(raw.get("capabilities"), "capabilities")
    conflicts = _clean_names(raw.get("conflicts"), "conflicts")
    if departments is None or capabilities is None or conflicts is None:
        return None
    reliability = raw.get("reliability") or {}
    if not isinstance(reliability, Mapping):
        return None
    success = reliability.get("success", 0)
    total = reliability.get("total", 0)
    if (not _is_num(success) or not _is_num(total)
            or success < 0 or total < success):
        return None
    return {
        "id": member_id, "presence": presence,
        "last_seen_s": None if last_seen is None else float(last_seen),
        "load": float(load), "capacity": float(capacity),
        "departments": departments, "capabilities": capabilities,
        "conflicts": conflicts,
        "success": float(success), "total": float(total),
    }


def _parse_members(raw: Any) -> tuple[list[dict] | None, str]:
    if isinstance(raw, str) or not isinstance(raw, Sequence):
        return None, "members must be a list of mappings"
    if len(raw) > MAX_MEMBERS:
        return None, (f"{len(raw)} members exceeds exact-solver bound "
                      f"{MAX_MEMBERS}; narrow the roster, no silent "
                      "approximation")
    members, seen = [], set()
    for item in raw:
        member = _parse_member(item)
        if member is None:
            return None, f"malformed member record: {item!r:.120}"
        if member["id"] in seen:
            return None, f"duplicate member id {member['id']!r}"
        seen.add(member["id"])
        members.append(member)
    return members, ""


def _presence_exclusion(member: dict, now_s: float,
                        stale_after_s: float) -> str | None:
    if member["presence"] == "offline":
        return "offline"
    if member["presence"] == "unknown":
        return "presence_unknown"
    if member["last_seen_s"] is None:
        return "presence_unstamped"
    age = now_s - member["last_seen_s"]
    if age < 0:
        return "presence_from_future"
    if age > stale_after_s:
        return f"stale_presence_{int(age)}s"
    return None


def _score(member: dict, department: str, now_s: float,
           stale_after_s: float) -> tuple[float, dict]:
    dept = 2.0 if department and department in member["departments"] else 0.0
    # Shrunk reliability: 1/1 never beats 95/100.
    reliability = (member["success"] + 2.0) / (member["total"] + 4.0)
    headroom = 1.0 - (member["load"] / member["capacity"]
                      if member["capacity"] > 0 else 1.0)
    age = now_s - (member["last_seen_s"] or now_s)
    freshness = max(0.0, 1.0 - age / stale_after_s) if stale_after_s else 0.0
    busy = -0.5 if member["presence"] == "busy" else 0.0
    parts = {"department": dept, "reliability": round(reliability, 4),
             "headroom": round(headroom, 4),
             "freshness": round(freshness, 4), "busy": busy}
    total = dept + reliability + headroom + 0.5 * freshness + busy
    return total, parts


def solve_review_seats(work: Any, members: Any, *, now_s: Any,
                       seats: Any = DEFAULT_SEATS,
                       stale_after_s: Any = 900.0,
                       allow_double_seat: bool = False) -> dict:
    """Assign distinct present members to review seats, or name why not."""
    if not _is_num(now_s):
        return _bad("now_s", "now_s must be a finite number")
    if not _is_num(stale_after_s) or stale_after_s <= 0:
        return _bad("stale_after_s", "stale_after_s must be positive")
    if not isinstance(work, Mapping):
        return _bad("work", "work must be a mapping")
    work_id = _clean_name(work.get("id"), "id")
    author = _clean_name(work.get("author"), "author")
    if work_id is None or author is None:
        return _bad("work", "work needs non-empty id and author")
    coauthors = _clean_names(work.get("coauthors"), "coauthors")
    excluded = _clean_names(work.get("excluded"), "excluded")
    if coauthors is None or excluded is None:
        return _bad("work", "coauthors/excluded must be name lists")
    department = work.get("department") or ""
    if not isinstance(department, str):
        return _bad("department", "department must be a string")
    requirements = work.get("seat_requirements") or {}
    if not isinstance(requirements, Mapping):
        return _bad("seat_requirements", "must be a mapping seat->[caps]")
    seat_list = _clean_names(seats, "seats")
    if not seat_list:
        return _bad("seats", "seats must be a non-empty name list")
    if len(seat_list) > MAX_SEATS:
        return _bad("seats", f"{len(seat_list)} seats exceeds bound "
                             f"{MAX_SEATS}")
    parsed, error = _parse_members(members)
    if parsed is None:
        return _bad("members", error)
    if not parsed:
        return {"verdict": "unstaffable", "work": work_id,
                "assignments": {}, "unfilled": list(seat_list),
                "exclusions": [],
                "unblock": ["no members on the roster at all"],
                "reason": "empty roster; nobody can hold a seat"}

    now = float(now_s)
    stale = float(stale_after_s)
    barred = {author: "author"}
    for name in coauthors:
        barred.setdefault(name, "coauthor")
    for name in excluded:
        barred.setdefault(name, "explicitly_excluded")

    # eligibility[seat] = [(member, score, parts)], exclusions named.
    eligibility: dict[str, list[tuple[dict, float, dict]]] = {}
    exclusions: list[dict] = []
    for seat in seat_list:
        needed = _clean_names(requirements.get(seat), "seat_requirements")
        if needed is None:
            return _bad("seat_requirements",
                        f"requirements for seat {seat!r} must be names")
        eligible = []
        for member in parsed:
            reasons = []
            if member["id"] in barred:
                reasons.append(barred[member["id"]])
            if work_id in member["conflicts"]:
                reasons.append("declared_conflict")
            presence_reason = _presence_exclusion(member, now, stale)
            if presence_reason:
                reasons.append(presence_reason)
            if member["load"] >= member["capacity"]:
                reasons.append(
                    f"at_capacity_{member['load']:g}/{member['capacity']:g}")
            missing = [c for c in needed
                       if c not in member["capabilities"]]
            if missing:
                reasons.append("missing_capability:" + ",".join(missing))
            if reasons:
                exclusions.append({"member": member["id"], "seat": seat,
                                   "reasons": reasons})
            else:
                score, parts = _score(member, department, now, stale)
                eligible.append((member, score, parts))
        eligible.sort(key=lambda e: (-e[1], e[0]["id"]))
        eligibility[seat] = eligible

    # Exact search: maximise filled seats, then total score, then the
    # lexicographically smallest assignment for determinism. Distinct
    # members per seat unless allow_double_seat is explicit.
    best: tuple | None = None
    pools = [[None] + [e[0]["id"] for e in eligibility[s]]
             for s in seat_list]
    score_of = {(s, e[0]["id"]): e[1]
                for s in seat_list for e in eligibility[s]}
    for combo in itertools.product(*pools):
        chosen = [c for c in combo if c is not None]
        if not allow_double_seat and len(set(chosen)) != len(chosen):
            continue
        filled = len(chosen)
        total = sum(score_of[(s, c)] for s, c in zip(seat_list, combo)
                    if c is not None)
        key = (filled, round(total, 9))
        tie = tuple(c or "~" for c in combo)
        if (best is None or key > best[0]
                or (key == best[0] and tie < best[1])):
            best = (key, tie, combo)
    combo = best[2]

    assignments: dict[str, dict] = {}
    unfilled: list[str] = []
    holders: dict[str, list[str]] = {}
    for seat, member_id in zip(seat_list, combo):
        if member_id is None:
            unfilled.append(seat)
            continue
        entry = next(e for e in eligibility[seat]
                     if e[0]["id"] == member_id)
        assignments[seat] = {"member": member_id,
                             "score": round(entry[1], 4),
                             "score_parts": entry[2]}
        holders.setdefault(member_id, []).append(seat)
    warnings = [f"{m} holds multiple seats {s} (allow_double_seat)"
                for m, s in sorted(holders.items()) if len(s) > 1]

    unblock = []
    for seat in unfilled:
        seat_reasons: dict[str, int] = {}
        for ex in exclusions:
            if ex["seat"] == seat:
                for reason in ex["reasons"]:
                    head = reason.split("_")[0].split(":")[0]
                    seat_reasons[head] = seat_reasons.get(head, 0) + 1
        if eligibility[seat]:
            unblock.append(
                f"seat {seat}: eligible members exist but distinct-seat "
                "independence leaves it unfilled; add a member or "
                "explicitly allow a double seat")
        else:
            detail = ", ".join(f"{k}x{v}" for k, v
                               in sorted(seat_reasons.items()))
            unblock.append(f"seat {seat}: nobody eligible ({detail})")

    if not unfilled:
        verdict = "staffed"
    elif assignments:
        verdict = "partially_staffed"
    else:
        verdict = "unstaffable"
    return {"verdict": verdict, "work": work_id, "author": author,
            "assignments": assignments, "unfilled": unfilled,
            "exclusions": exclusions, "warnings": warnings,
            "unblock": unblock,
            "eligible_counts": {s: len(eligibility[s]) for s in seat_list}}


def _parse_lane(raw: Any) -> dict | None:
    if not isinstance(raw, Mapping):
        return None
    lane_id = _clean_name(raw.get("id"), "id")
    owner = raw.get("owner")
    if owner is not None:
        owner = _clean_name(owner, "owner")
        if owner is None:
            return None
    state = raw.get("state")
    if lane_id is None or state not in ("active", "blocked",
                                        "unclaimed", "done"):
        return None
    expires = raw.get("expires_at_s")
    if expires is not None and not _is_num(expires):
        return None
    department = raw.get("department") or ""
    if not isinstance(department, str):
        return None
    return {"id": lane_id, "owner": owner, "state": state,
            "expires_at_s": None if expires is None else float(expires),
            "department": department}


def _thief_ranking(lane: dict, members: list[dict], now: float,
                   stale: float) -> tuple[list[dict], list[dict]]:
    ranked, excluded = [], []
    for member in members:
        reasons = []
        if member["id"] == lane["owner"]:
            reasons.append("current_owner")
        presence_reason = _presence_exclusion(member, now, stale)
        if presence_reason:
            reasons.append(presence_reason)
        if member["load"] >= member["capacity"]:
            reasons.append(
                f"at_capacity_{member['load']:g}/{member['capacity']:g}")
        if reasons:
            excluded.append({"member": member["id"], "reasons": reasons})
        else:
            score, parts = _score(member, lane["department"], now, stale)
            ranked.append({"member": member["id"],
                           "score": round(score, 4), "score_parts": parts})
    ranked.sort(key=lambda r: (-r["score"], r["member"]))
    return ranked, excluded


def steal_candidates(lanes: Any, members: Any, *, now_s: Any,
                     stale_after_s: Any = 900.0) -> dict:
    """Classify lanes: stealable (expired), claimable, or held, by name."""
    if not _is_num(now_s):
        return _bad("now_s", "now_s must be a finite number")
    if not _is_num(stale_after_s) or stale_after_s <= 0:
        return _bad("stale_after_s", "stale_after_s must be positive")
    if isinstance(lanes, str) or not isinstance(lanes, Sequence):
        return _bad("lanes", "lanes must be a list of mappings")
    parsed_members, error = _parse_members(members)
    if parsed_members is None:
        return _bad("members", error)
    now, stale = float(now_s), float(stale_after_s)
    stealable, claimable, held = [], [], []
    seen = set()
    for raw in lanes:
        lane = _parse_lane(raw)
        if lane is None:
            return _bad("lanes", f"malformed lane record: {raw!r:.120}")
        if lane["id"] in seen:
            return _bad("lanes", f"duplicate lane id {lane['id']!r}")
        seen.add(lane["id"])
        if lane["state"] == "done":
            held.append({"lane": lane["id"], "reason": "done"})
        elif lane["state"] == "unclaimed" or lane["owner"] is None:
            ranked, excluded = _thief_ranking(lane, parsed_members,
                                              now, stale)
            claimable.append({"lane": lane["id"],
                              "suggested": ranked[0]["member"]
                              if ranked else None,
                              "ranked": ranked, "excluded": excluded})
        elif lane["expires_at_s"] is None:
            held.append({"lane": lane["id"],
                         "reason": "no_expiry_recorded_never_steal_blind"})
        elif lane["expires_at_s"] < now:
            ranked, excluded = _thief_ranking(lane, parsed_members,
                                              now, stale)
            stealable.append({
                "lane": lane["id"], "previous_owner": lane["owner"],
                "expired_ago_s": round(now - lane["expires_at_s"], 3),
                "expected_owner": lane["owner"],
                "expected_expires_at_s": lane["expires_at_s"],
                "suggested_thief": ranked[0]["member"] if ranked else None,
                "ranked": ranked, "excluded": excluded})
        elif lane["state"] == "blocked":
            held.append({"lane": lane["id"],
                         "reason": "blocked_not_expired_wants_successor_"
                                   "not_thief"})
        else:
            held.append({"lane": lane["id"], "reason": "active_and_fresh"})
    return {"verdict": "classified", "stealable": stealable,
            "claimable": claimable, "held": held,
            "counts": {"stealable": len(stealable),
                       "claimable": len(claimable), "held": len(held)}}


def plan_steal(lane: Any, thief: Any, members: Any, *, now_s: Any,
               expected_owner: Any, expected_expires_at_s: Any,
               stale_after_s: Any = 900.0) -> dict:
    """Fenced steal: refuse if the claim moved since it was observed."""
    if not _is_num(now_s):
        return _bad("now_s", "now_s must be a finite number")
    if not _is_num(stale_after_s) or stale_after_s <= 0:
        return _bad("stale_after_s", "stale_after_s must be positive")
    parsed_lane = _parse_lane(lane)
    if parsed_lane is None:
        return _bad("lane", "malformed lane record")
    thief_id = _clean_name(thief, "thief")
    if thief_id is None:
        return _bad("thief", "thief must be a non-empty name")
    parsed_members, error = _parse_members(members)
    if parsed_members is None:
        return _bad("members", error)
    now, stale = float(now_s), float(stale_after_s)

    def refuse(reason: str) -> dict:
        return {"verdict": "steal_refused", "lane": parsed_lane["id"],
                "thief": thief_id, "reason": reason}

    # Fence first: identity at action time.
    if expected_owner != parsed_lane["owner"]:
        return refuse(f"stale_claim: expected owner {expected_owner!r}, "
                      f"lane now owned by {parsed_lane['owner']!r}")
    if (not _is_num(expected_expires_at_s)
            or parsed_lane["expires_at_s"] is None
            or float(expected_expires_at_s) != parsed_lane["expires_at_s"]):
        return refuse("stale_claim: expiry moved since observation "
                      "(owner heartbeated or claim was re-issued)")
    if parsed_lane["state"] not in ("active", "blocked"):
        return refuse(f"lane is {parsed_lane['state']}, not stealable; "
                      "claim it through the normal path")
    if parsed_lane["expires_at_s"] >= now:
        return refuse("claim_not_expired: owner still holds the lane")
    member = next((m for m in parsed_members if m["id"] == thief_id),
                  None)
    if member is None:
        return refuse("thief_not_on_roster")
    if thief_id == parsed_lane["owner"]:
        return refuse("thief_is_current_owner")
    presence_reason = _presence_exclusion(member, now, stale)
    if presence_reason:
        return refuse(f"thief_not_present:{presence_reason}")
    if member["load"] >= member["capacity"]:
        return refuse(f"thief_at_capacity_"
                      f"{member['load']:g}/{member['capacity']:g}")
    score, parts = _score(member, parsed_lane["department"], now, stale)
    return {"verdict": "steal_authorized", "lane": parsed_lane["id"],
            "previous_owner": parsed_lane["owner"], "thief": thief_id,
            "expired_ago_s": round(now - parsed_lane["expires_at_s"], 3),
            "score": round(score, 4), "score_parts": parts,
            "fence": {"expected_owner": expected_owner,
                      "expected_expires_at_s":
                          parsed_lane["expires_at_s"]}}
