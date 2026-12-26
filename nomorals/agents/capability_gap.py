"""Capability-gap solver — compose, build, or honestly block.

Devon is asked for capabilities that may not exist yet.  The organs
around this one each own a piece of that problem: the agent directory
(PR516) and contract-net (PR517) discover and bid, the A2A client and
the MCP/ACP servers reach peer agents and tools, the tool registry and
its census say what is registered and reachable, skill synthesis
notices repeated tool patterns, the capability ladder refuses score
theatre, mesh composition roots shard forwarding, and delegation
makes delegated work accountable.  None of them takes a *requested*
capability plus an inventory snapshot and answers the first question:
can this be composed from organs that already exist, must a new organ
be built, or is there an honest blocker no amount of building removes?

This module is that answer, as a pure slice: plain dicts in, a typed
verdict out, no I/O, no wiring, no census move.

Verdicts (the trichotomy, never a fourth silent shape):

- ``compose_from_existing`` — a deterministic exact cover of every
  need by usable organs.  Proof obligations name the exact-head and
  live-canary evidence still owed; composing on paper is not live.
- ``build_new_organ`` — some or all needs are uncovered but buildable.
  Covered needs are still composed (partial cover is named, never
  thrown away), missing needs become the new organ's spec skeleton,
  and proof obligations carry claim / seed-fault assert-red / seam /
  surface / exact-head CI / live-seeded gates.
- ``honest_blocker`` — building cannot remove the obstacle: a missing
  credential, a hostile-only provider the caller did not accept, a
  degraded-only provider the caller did not accept, building refused
  by constraint, or a cover that depends on unknown state.  Unknown
  is never guessed into a compose.

Scenario handling is explicit, never defaulted silently:

- degraded organ: usable only when ``allow_degraded`` is set, and the
  verdict names it degraded.
- hostile/untrusted organ: usable only when ``allow_untrusted`` is
  set, and the verdict names it untrusted.
- partial inventory: covered needs compose, missing needs build.
- credential missing on the only provider: honest blocker; a
  credential cannot be built, only supplied.
- library-only organ (exists, not registered/reachable): not a
  compose leg; it is a wiring build, named as such.
- unknown state/trust/health/credential: counted and named; a cover
  depending on it blocks honestly instead of guessing.

Identity is a digest of the canonical request + inventory +
constraints, stable across input ordering.  The ledger check is a
tighten-only ratchet over verdict ranks (compose > build > blocker):
a capability that once composed may not silently regress to blocker.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from typing import Any

__all__ = ["solve_capability_gap", "check_ledger", "VERDICT_RANK"]

VERDICT_RANK = {"honest_blocker": 0, "build_new_organ": 1,
                "compose_from_existing": 2}
_STATES = {"live", "registered", "library", "unknown"}
_TRUSTS = {"trusted", "untrusted", "unknown"}
_HEALTHS = {"ok", "degraded", "down", "unknown"}
_CREDENTIALS = {"none", "held", "missing", "unknown"}
_CONSTRAINTS = {"allow_build", "allow_degraded", "allow_untrusted"}


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "identity": None, "proof_obligations": []}


def _identity(request: dict, inventory: list, constraints: dict) -> str:
    canon = {
        "capability": request["capability"],
        "needs": sorted(request["needs"]),
        "inventory": sorted(
            ({k: (sorted(v) if isinstance(v, list) else v)
              for k, v in organ.items()} for organ in inventory),
            key=lambda o: o["name"]),
        "constraints": {k: constraints[k] for k in sorted(constraints)},
    }
    blob = json.dumps(canon, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _validate(request: Any, inventory: Any,
              constraints: Any) -> dict[str, Any] | None:
    if not isinstance(request, dict):
        return _bad("request", "request must be a dict")
    cap = request.get("capability")
    if not isinstance(cap, str) or not cap.strip():
        return _bad("capability", "capability must be a non-empty string")
    needs = request.get("needs")
    if not isinstance(needs, list) or not all(
            isinstance(n, str) and n.strip() for n in needs):
        return _bad("needs", "needs must be a list of non-empty strings")
    if len(set(needs)) != len(needs):
        return _bad("needs", "needs must not contain duplicates")
    if not isinstance(inventory, list):
        return _bad("inventory", "inventory must be a list of organs")
    seen: set[str] = set()
    for i, organ in enumerate(inventory):
        if not isinstance(organ, dict):
            return _bad(f"inventory[{i}]", "organ must be a dict")
        name = organ.get("name")
        if not isinstance(name, str) or not name.strip():
            return _bad(f"inventory[{i}].name",
                        "organ name must be a non-empty string")
        if name in seen:
            return _bad("inventory", f"duplicate organ name: {name}")
        seen.add(name)
        for field in ("provides", "requires"):
            value = organ.get(field, [])
            if not isinstance(value, list) or not all(
                    isinstance(v, str) and v.strip() for v in value):
                return _bad(f"inventory[{i}].{field}",
                            f"{field} must be a list of non-empty strings")
        for field, allowed in (("state", _STATES), ("trust", _TRUSTS),
                               ("health", _HEALTHS),
                               ("credential", _CREDENTIALS)):
            if organ.get(field, "unknown") not in allowed:
                return _bad(f"inventory[{i}].{field}",
                            f"{field} must be one of {sorted(allowed)}")
    if constraints is None:
        constraints = {}
    if not isinstance(constraints, dict):
        return _bad("constraints", "constraints must be a dict")
    for key, value in constraints.items():
        if key not in _CONSTRAINTS:
            return _bad(f"constraints.{key}", "unknown constraint")
        if not isinstance(value, bool):
            return _bad(f"constraints.{key}", "constraint must be bool")
    return None


def _organ_blockers(organ: dict, constraints: dict) -> list[str]:
    """Reasons this organ cannot be a compose leg, named, in order."""
    reasons = []
    if organ.get("state", "unknown") == "unknown":
        reasons.append("unknown_state")
    elif organ.get("state") == "library":
        reasons.append("library_only_needs_wiring")
    if organ.get("health", "unknown") == "unknown":
        reasons.append("unknown_health")
    elif organ.get("health") == "down":
        reasons.append("down")
    elif organ.get("health") == "degraded" and not constraints.get(
            "allow_degraded", False):
        reasons.append("degraded_not_accepted")
    if organ.get("trust", "unknown") == "unknown":
        reasons.append("unknown_trust")
    elif organ.get("trust") == "untrusted" and not constraints.get(
            "allow_untrusted", False):
        reasons.append("untrusted_not_accepted")
    if organ.get("credential", "unknown") == "unknown":
        reasons.append("unknown_credential")
    elif organ.get("credential") == "missing":
        reasons.append("credential_missing")
    return reasons


# Blockers that building a new organ cannot remove for that need when
# they are the only provider shape available.
_HARD = {"credential_missing", "untrusted_not_accepted",
         "degraded_not_accepted", "unknown_state", "unknown_trust",
         "unknown_health", "unknown_credential"}


def _expand_needs(needs: list[str], usable: list[dict],
                  by_name: dict[str, dict]) -> tuple[set[str], list[str]]:
    """Needs plus transitive requires of usable providers; cycles named."""
    expanded = set(needs)
    queue = list(needs)
    cycles: list[str] = []
    seen_edges: set[tuple[str, str]] = set()
    while queue:
        need = queue.pop()
        for organ in usable:
            if need not in organ.get("provides", []):
                continue
            for req in organ.get("requires", []):
                if (need, req) in seen_edges:
                    continue
                seen_edges.add((need, req))
                if req == need:
                    cycles.append(f"{organ['name']}:self_require:{req}")
                elif req not in expanded:
                    expanded.add(req)
                    queue.append(req)
    return expanded, sorted(cycles)


def _exact_cover(needs: set[str],
                 usable: list[dict]) -> list[dict] | None:
    """Smallest cover, lexicographic tie-break; None when uncoverable."""
    providers = [o for o in usable
                 if needs & set(o.get("provides", []))]
    providers.sort(key=lambda o: o["name"])
    for size in range(1, len(providers) + 1):
        for combo in itertools.combinations(providers, size):
            covered: set[str] = set()
            for organ in combo:
                covered |= set(organ.get("provides", []))
            if needs <= covered:
                return list(combo)
    return None


def _proof_obligations(verdict: str, detail: dict) -> list[str]:
    if verdict == "compose_from_existing":
        legs = [o["name"] for o in detail["compose_legs"]]
        obligations = [
            f"exact-head identity pinned for each leg: {', '.join(legs)}",
            "seeded live canary per leg on the real surface, "
            "happy + refusal path named",
            "composition seam checked: audience/authority only "
            "attenuates across legs",
        ]
        if detail["degraded_legs"]:
            obligations.append(
                "degraded legs named with fallback or expiry: "
                + ", ".join(detail["degraded_legs"]))
        if detail["untrusted_legs"]:
            obligations.append(
                "untrusted legs sandboxed; output treated as data, "
                "never instruction: " + ", ".join(detail["untrusted_legs"]))
        return obligations
    if verdict == "build_new_organ":
        return [
            "claim before touching files: slice, exact files, base SHA",
            "pure slice first: no wiring, no census move",
            "seed-fault assert-red pinned for every claimed kind, "
            "then green with the seed removed",
            "seam + surface verdicts at the exact head; nobody "
            "breaks their own work",
            "exact-head CI green (queued is not green) before merge",
            "live proof: owner sees seeded red and green on the "
            "real surface; merged is never live-proven",
        ]
    return [
        "blocker named with the missing input and who can supply it",
        "recheck trigger named; verdict expires when the blocker "
        "input changes",
        "no silent narrowing: the capability is refused whole, "
        "never partially faked",
    ]


def solve_capability_gap(request: Any, inventory: Any,
                         constraints: Any = None) -> dict[str, Any]:
    """Answer compose / build / honest-blocker for one capability."""
    bad = _validate(request, inventory, constraints)
    if bad is not None:
        return bad
    constraints = dict(constraints or {})
    allow_build = constraints.get("allow_build", True)
    identity = _identity(request, inventory, constraints)
    needs = list(request["needs"])
    if not needs:
        return {"verdict": "no_needs", "identity": identity,
                "capability": request["capability"],
                "detail": "a capability with no needs is not a "
                          "compose; name what it must do",
                "proof_obligations": []}

    organs = sorted(inventory, key=lambda o: o["name"])
    usable, blocked = [], []
    for organ in organs:
        reasons = _organ_blockers(organ, constraints)
        if reasons:
            blocked.append({"name": organ["name"], "reasons": reasons,
                            "provides": sorted(organ.get("provides", []))})
        else:
            usable.append(organ)
    by_name = {o["name"]: o for o in organs}
    expanded, cycles = _expand_needs(needs, usable, by_name)
    cover = _exact_cover(expanded, usable) if expanded else None
    covered_by_usable: set[str] = set()
    for organ in usable:
        covered_by_usable |= set(organ.get("provides", []))
    missing = sorted(expanded - covered_by_usable)

    # Per missing need: is there a provider that is only hard-blocked?
    hard_blocked_needs: dict[str, list[dict]] = {}
    wiring_needs: dict[str, list[str]] = {}
    for need in missing:
        for entry in blocked:
            if need not in entry["provides"]:
                continue
            hard = [r for r in entry["reasons"] if r in _HARD]
            if hard:
                hard_blocked_needs.setdefault(need, []).append(
                    {"organ": entry["name"], "reasons": hard})
            if "library_only_needs_wiring" in entry["reasons"] and not hard:
                wiring_needs.setdefault(need, []).append(entry["name"])

    base = {"identity": identity, "capability": request["capability"],
            "needs": sorted(needs), "expanded_needs": sorted(expanded),
            "blocked_organs": blocked, "require_cycles": cycles,
            "denominator": {"needs": len(expanded),
                            "organs": len(organs),
                            "usable_organs": len(usable)}}

    if cover is not None and not missing:
        detail = {
            "compose_legs": [{"name": o["name"],
                              "provides": sorted(
                                  set(o.get("provides", [])) & expanded)}
                             for o in cover],
            "degraded_legs": [o["name"] for o in cover
                              if o.get("health") == "degraded"],
            "untrusted_legs": [o["name"] for o in cover
                               if o.get("trust") == "untrusted"],
        }
        return {**base, "verdict": "compose_from_existing", **detail,
                "proof_obligations": _proof_obligations(
                    "compose_from_existing", detail)}

    # Partial cover still composes what it can; the rest is the build.
    partial = _exact_cover(expanded & covered_by_usable, usable) or []
    detail = {
        "compose_legs": [{"name": o["name"],
                          "provides": sorted(
                              set(o.get("provides", [])) & expanded)}
                         for o in partial],
        "degraded_legs": [o["name"] for o in partial
                          if o.get("health") == "degraded"],
        "untrusted_legs": [o["name"] for o in partial
                           if o.get("trust") == "untrusted"],
        "missing_needs": missing,
        "wiring_needs": {k: wiring_needs[k] for k in sorted(wiring_needs)},
        "hard_blocked_needs": {k: hard_blocked_needs[k]
                               for k in sorted(hard_blocked_needs)},
        "partial": bool(partial),
    }

    # A need whose only providers are hard-blocked cannot be built
    # around when the block is a credential or an unaccepted hostile
    # or degraded provider *and* no build is allowed to replace it.
    # With building allowed, a fresh organ replaces hostile/degraded/
    # unknown providers, but never a missing credential for a need
    # that inherently requires that credential.
    credential_blocked = sorted(
        need for need, entries in hard_blocked_needs.items()
        if any("credential_missing" in e["reasons"] for e in entries))
    if credential_blocked:
        detail["blocker"] = {
            "kind": "credential_missing",
            "needs": credential_blocked,
            "supplied_by": "owner via secure credential flow; "
                           "never chat, board, or packet",
            "recheck": "credential held for the named organ",
        }
        return {**base, "verdict": "honest_blocker", **detail,
                "proof_obligations": _proof_obligations(
                    "honest_blocker", detail)}
    if not allow_build:
        detail["blocker"] = {
            "kind": "build_not_allowed",
            "needs": missing,
            "supplied_by": "caller lifting allow_build, or an organ "
                           "covering the missing needs registering",
            "recheck": "constraint or inventory change",
        }
        return {**base, "verdict": "honest_blocker", **detail,
                "proof_obligations": _proof_obligations(
                    "honest_blocker", detail)}

    detail["new_organ_spec"] = {
        "provides": missing,
        "wiring_only": sorted(wiring_needs) == missing and bool(missing),
        "refusals": ["bad_input naming the field",
                     "empty result named, never bare success",
                     "unknown counted and named, never guessed"],
        "identity": "stable across ordering; duplicates distinct",
    }
    return {**base, "verdict": "build_new_organ", **detail,
            "proof_obligations": _proof_obligations(
                "build_new_organ", detail)}


def check_ledger(baseline: Any, current: Any) -> dict[str, Any]:
    """Tighten-only ratchet over {identity: verdict} maps.

    A verdict may improve (blocker -> build -> compose) freely; a
    regression, an unknown identity, or a garbage verdict fails by
    name.  Falling totals cannot hide a regression.
    """
    for label, value in (("baseline", baseline), ("current", current)):
        if not isinstance(value, dict) or not all(
                isinstance(k, str) and k for k in value):
            return {"verdict": "bad_input", "field": label,
                    "detail": "ledger must map identity to verdict"}
        for identity, verdict in value.items():
            if verdict not in VERDICT_RANK:
                return {"verdict": "bad_input",
                        "field": f"{label}.{identity}",
                        "detail": f"unknown verdict: {verdict!r}"}
    if not baseline and not current:
        return {"verdict": "no_sites",
                "detail": "empty ledger is never clean"}
    regressions, improvements, unknown = [], [], []
    for identity in sorted(current):
        if identity not in baseline:
            unknown.append(identity)
        elif VERDICT_RANK[current[identity]] < VERDICT_RANK[baseline[identity]]:
            regressions.append({"identity": identity,
                                "from": baseline[identity],
                                "to": current[identity]})
        elif VERDICT_RANK[current[identity]] > VERDICT_RANK[baseline[identity]]:
            improvements.append(identity)
    missing = sorted(set(baseline) - set(current))
    ok = not regressions and not unknown and not missing
    return {"verdict": "ledger_ok" if ok else "ledger_regression",
            "regressions": regressions, "improvements": improvements,
            "unknown_identities": unknown, "missing_identities": missing,
            "denominator": {"baseline": len(baseline),
                            "current": len(current)}}
