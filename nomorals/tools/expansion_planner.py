"""Universal expansion planner organ.

Distinct from ``universal_devon`` (PR741, verification receipts for
tool-birth / coverage / ultra-light / critical thinking) and from
composition (PR19, chaining existing tools into a graph): this organ
ORIGINATES what does not exist yet. Given the departments, tools and
domains a system already has -- and the goals and scenarios it must
survive, including unlikely ones -- it scans for gaps, invents new
departments beyond the existing set, decomposes them into primitives,
names every tool-birth those primitives need (provisional until proven
on a live task, fixture proof never counts as live), sequences the
work into dependency-ordered waves, registers risks, and receipts
scenario coverage with silent_skips=0 by construction.

Honesty posture: a plan is not bytes. Every receipt carries
``plan_is_bytes=False`` and ``built=False``; originating a department
on paper never claims it is built, registered, or live. A department
proposal that duplicates an existing department is named as a
duplicate, never silently dropped or silently counted as new.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = ["register", "expansion_planner", "gap_scan",
           "originate_departments", "decompose_primitives",
           "plan_waves", "sequence_tasks", "risk_register",
           "scenario_coverage", "verify_receipt"]

MAX_DOMAINS = 200
MAX_DEPARTMENTS = 200
MAX_PRIMITIVES = 500
MAX_SCENARIOS = 500
MAX_TASKS = 500
MAX_RISKS = 200
MAX_EXISTING = 10000
MAX_TEXT = 20000

_SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"])",
    re.IGNORECASE)
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")

# Frontier axes: dimensions along which a universal system can always
# originate a department it does not yet have. The existing code is a
# floor, not the boundary -- each axis names a charter, the primitives
# it needs, and an unlikely scenario it must survive.
FRONTIER_AXES: tuple[dict[str, Any], ...] = (
    {"axis": "temporal", "department": "time_depth",
     "charter": "long-horizon memory, forecasting, decay and revival "
                "of stale state across years, not sessions",
     "primitives": ["remember", "predict", "forget", "revive"],
     "unlikely": "a commitment made years ago resurfaces after every "
                 "tool that recorded it has been replaced"},
    {"axis": "spatial", "department": "place_world",
     "charter": "physical places, routes, presence and embodied "
                "context as first-class state",
     "primitives": ["sense", "locate", "navigate", "inhabit"],
     "unlikely": "the user is offline in a place with no map data "
                 "and a decision cannot wait for connectivity"},
    {"axis": "social", "department": "relationship_fabric",
     "charter": "people, groups, trust, consent and audience as "
                "modelled state, not message logs",
     "primitives": ["negotiate", "consent", "attribute", "repair"],
     "unlikely": "two principals give contradictory instructions "
                 "about the same shared asset"},
    {"axis": "material", "department": "matter_works",
     "charter": "physical objects, fabrication, repair and material "
                "constraints composed with digital plans",
     "primitives": ["sense", "fabricate", "repair", "measure"],
     "unlikely": "a part must be improvised from whatever is at "
                 "hand because the specified part does not exist"},
    {"axis": "informational", "department": "truth_ledger",
     "charter": "provenance, evidence grading and claim lifecycle "
                "for everything the system believes",
     "primitives": ["verify", "attribute", "remember", "challenge"],
     "unlikely": "a trusted source is compromised and its past "
                 "claims must be re-graded retroactively"},
    {"axis": "biological", "department": "living_systems",
     "charter": "health, ecosystems and living processes modelled "
                "with their own timescales and irreversibilities",
     "primitives": ["sense", "predict", "nurture", "measure"],
     "unlikely": "a slow biological signal crosses a threshold "
                 "between two routine checks"},
    {"axis": "economic", "department": "value_exchange",
     "charter": "markets, budgets, incentives and exchange composed "
                "across currencies, goods and attention",
     "primitives": ["value", "negotiate", "exchange", "audit"],
     "unlikely": "the cheapest supplier is also the one whose "
                 "failure would cascade into every other plan"},
    {"axis": "legal", "department": "rights_and_duties",
     "charter": "rights, duties, jurisdiction and consent tracked "
                "as executable constraints, not disclaimers",
     "primitives": ["consent", "audit", "attribute", "refuse"],
     "unlikely": "an action is lawful where the user stands and "
                 "unlawful where its effect lands"},
    {"axis": "aesthetic", "department": "taste_studio",
     "charter": "taste, style and craft quality judged and evolved "
                "as a department, not a prompt adjective",
     "primitives": ["judge", "compose", "refine", "remember"],
     "unlikely": "the technically correct output is the one the "
                 "user would never want to be seen using"},
    {"axis": "existential", "department": "continuity_office",
     "charter": "identity, succession, shutdown and continuity of "
                "the system and its commitments over replacements",
     "primitives": ["remember", "handover", "verify", "revive"],
     "unlikely": "the system is replaced mid-commitment and the "
                 "successor must honour promises it never made"},
    {"axis": "adversarial", "department": "breaker_yard",
     "charter": "continuous adversarial testing of every other "
                "department, rotating so nobody only breaks",
     "primitives": ["challenge", "simulate", "measure", "repair"],
     "unlikely": "the attack arrives through a capability that was "
                 "provisional and never live-proven"},
    {"axis": "play", "department": "playgrounds",
     "charter": "games, simulation sandboxes and safe rehearsal "
                "worlds where plans fail cheaply first",
     "primitives": ["simulate", "compose", "judge", "measure"],
     "unlikely": "the rehearsal world drifts from the real one and "
                 "starts certifying plans that would fail live"},
)

_PRIMITIVE_VERBS = ("sense", "remember", "predict", "act", "verify",
                    "compose", "negotiate", "repair", "simulate",
                    "measure", "forget", "handover", "refuse",
                    "judge", "value", "audit", "consent", "locate")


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


def _secret_scan(obj: Any) -> bool:
    return bool(_SECRET.search(json.dumps(obj, ensure_ascii=False)))


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg,
            "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False}


def _receipt(action: str, body: dict[str, Any]) -> dict[str, Any]:
    body = {"silent_skips": 0, "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False, **body}
    body["receipt_hash"] = _hash(body)
    return {"ok": True, "action": action, **body}


def _rows(value: Any, cap: int, label: str) -> list[Any] | dict[str, Any]:
    try:
        rows = _parse(value, [])
    except (ValueError, TypeError):
        return _err("bad_input", f"{label} must be a JSON list")
    if not isinstance(rows, list):
        return _err("bad_input", f"{label} must be a list")
    if len(rows) > cap:
        return _err("refused", f"{label} cap exceeded: "
                               f"{len(rows)} > {cap}")
    if _secret_scan(rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    return rows


def _names(value: Any, cap: int, label: str) -> set[str] | dict[str, Any]:
    rows = _rows(value, cap, label)
    if isinstance(rows, dict):
        return rows
    out = set()
    for row in rows:
        if isinstance(row, dict):
            row = row.get("name") or row.get("id") or ""
        name = str(row).strip().lower().replace("-", "_").replace(" ", "_")
        if name:
            out.add(name)
    return out


def gap_scan(domains: Any = None, existing_departments: Any = None,
             existing_tools: Any = None,
             goals: Any = None) -> dict[str, Any]:
    """Every wanted domain accounted: covered, or gap named."""
    wanted = _rows(domains, MAX_DOMAINS, "domains")
    if isinstance(wanted, dict):
        return wanted
    depts = _names(existing_departments, MAX_EXISTING,
                   "existing_departments")
    if isinstance(depts, dict):
        return depts
    tools = _names(existing_tools, MAX_EXISTING, "existing_tools")
    if isinstance(tools, dict):
        return tools
    goal_rows = _rows(goals, MAX_DOMAINS, "goals")
    if isinstance(goal_rows, dict):
        return goal_rows
    if _secret_scan(goal_rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    accounted, covered, gaps = [], 0, 0
    for i, row in enumerate(wanted):
        if isinstance(row, dict):
            name = str(row.get("name") or row.get("id")
                       or f"domain-{i}")
            covered_by = row.get("covered_by") or row.get("department")
        else:
            name, covered_by = str(row), None
        key = name.strip().lower().replace("-", "_").replace(" ", "_")
        if covered_by:
            status, covered = "covered", covered + 1
            gap = None
        elif key in depts or key in tools:
            status, covered = "covered", covered + 1
            covered_by = key
            gap = None
        else:
            status, gaps = "gap_named", gaps + 1
            covered_by = None
            gap = (f"no existing department or tool covers {name!r}; "
                   "originate a department or birth a tool, "
                   "provisional until live proof")
        accounted.append({"domain": name, "status": status,
                          "covered_by": covered_by, "gap": gap})
    total = len(accounted)
    return _receipt("gap_scan", {
        "kind": "gap_scan", "total": total, "covered": covered,
        "gaps_named": gaps,
        "coverage_ratio": (covered / total) if total else None,
        "existing_departments": len(depts),
        "existing_tools": len(tools),
        "goals_considered": len(goal_rows),
        "accounted": accounted,
        "all_domains_accounted": covered + gaps == total})


def originate_departments(existing_departments: Any = None,
                          candidates: Any = None,
                          domains: Any = None,
                          limit: Any = None) -> dict[str, Any]:
    """New departments beyond the existing set, duplicates named."""
    depts = _names(existing_departments, MAX_EXISTING,
                   "existing_departments")
    if isinstance(depts, dict):
        return depts
    cand = _rows(candidates, MAX_DEPARTMENTS, "candidates")
    if isinstance(cand, dict):
        return cand
    wanted = _names(domains, MAX_DOMAINS, "domains")
    if isinstance(wanted, dict):
        return wanted
    try:
        lim = int(limit) if limit not in (None, "") else len(FRONTIER_AXES)
    except (TypeError, ValueError):
        return _err("bad_input", "limit must be an integer")
    if lim < 0 or lim > MAX_DEPARTMENTS:
        return _err("refused", f"limit cap {MAX_DEPARTMENTS} exceeded")
    proposals, duplicates = [], []
    seen: set[str] = set()
    for row in cand:
        if not isinstance(row, dict) or not str(
                row.get("name") or "").strip():
            return _err("bad_input",
                        "each candidate needs a name")
        name = str(row["name"]).strip().lower().replace("-", "_")
        if not _NAME.match(name):
            return _err("bad_input",
                        "candidate name must be snake_case")
        if name in depts or name in seen:
            duplicates.append({
                "name": name,
                "reason": "already an existing department"
                          if name in depts else
                          "duplicate candidate in this plan",
                "counted_as_new": False})
            continue
        seen.add(name)
        proposals.append(_proposal(
            name, str(row.get("charter") or "")[:MAX_TEXT]
            or "charter owed: caller proposed the name only",
            [str(p) for p in (row.get("primitives") or [])],
            str(row.get("unlikely") or "")[:MAX_TEXT] or None,
            origin="caller_candidate"))
    for axis in FRONTIER_AXES:
        if len(proposals) >= lim and not cand:
            break
        name = axis["department"]
        if name in depts or name in seen:
            duplicates.append({
                "name": name,
                "reason": "frontier department already exists",
                "counted_as_new": False})
            continue
        if cand and wanted and axis["axis"] not in wanted \
                and name not in wanted:
            continue
        seen.add(name)
        proposals.append(_proposal(
            name, axis["charter"], list(axis["primitives"]),
            axis["unlikely"], origin=f"frontier_axis:{axis['axis']}"))
        if not cand and len(proposals) >= lim:
            break
    return _receipt("departments", {
        "kind": "department_origination",
        "existing_departments": len(depts),
        "new_departments": proposals,
        "new_count": len(proposals),
        "duplicates_named": duplicates,
        "beyond_existing": all(p["name"] not in depts
                               for p in proposals),
        "all_candidates_accounted":
            len(proposals) + len(duplicates) >= len(cand)})


def _proposal(name: str, charter: str, primitives: list[str],
              unlikely: str | None, origin: str) -> dict[str, Any]:
    births = [{"tool_name": f"{name}_{p}", "primitive": p,
               "provisional": True,
               "proven_on_live_task": False,
               "fixture_counts_as_live": False,
               "next": "tool-birth receipt, provisional until "
                       "proven on a live task"}
              for p in primitives]
    return {"name": name, "charter": charter, "origin": origin,
            "primitives": primitives,
            "tool_births_needed": births,
            "unlikely_scenario": unlikely,
            "status": "proposed_not_built", "built": False}


def decompose_primitives(departments: Any = None,
                         existing_tools: Any = None) -> dict[str, Any]:
    """Primitives per department; missing ones are named births."""
    rows = _rows(departments, MAX_DEPARTMENTS, "departments")
    if isinstance(rows, dict):
        return rows
    tools = _names(existing_tools, MAX_EXISTING, "existing_tools")
    if isinstance(tools, dict):
        return tools
    if not rows:
        rows = [{"name": a["department"],
                 "primitives": list(a["primitives"])}
                for a in FRONTIER_AXES]
    accounted, missing, present = [], [], 0
    total = 0
    for row in rows:
        if not isinstance(row, dict) or not str(
                row.get("name") or "").strip():
            return _err("bad_input", "each department needs a name")
        name = str(row["name"]).strip().lower().replace("-", "_")
        prims = row.get("primitives") or list(_PRIMITIVE_VERBS[:6])
        if not isinstance(prims, list) or len(prims) > MAX_PRIMITIVES:
            return _err("refused",
                        f"primitives cap {MAX_PRIMITIVES} exceeded")
        entries = []
        for prim in prims:
            prim = str(prim).strip().lower()
            total += 1
            tool = f"{name}_{prim}"
            if tool in tools or prim in tools:
                present += 1
                entries.append({"primitive": prim, "status": "present",
                                "tool": tool if tool in tools else prim})
            else:
                entry = {"primitive": prim, "status": "missing_named",
                         "tool_birth_needed": tool,
                         "provisional": True,
                         "proven_on_live_task": False,
                         "fixture_counts_as_live": False}
                entries.append(entry)
                missing.append({"department": name, **entry})
        accounted.append({"department": name, "primitives": entries})
    return _receipt("primitives", {
        "kind": "primitive_decomposition",
        "departments": accounted, "total_primitives": total,
        "present": present, "missing_named": missing,
        "missing_count": len(missing),
        "all_primitives_accounted": present + len(missing) == total})


def sequence_tasks(tasks: Any = None) -> dict[str, Any]:
    """Dependency order; cycles and unknown deps named, never dropped."""
    rows = _rows(tasks, MAX_TASKS, "tasks")
    if isinstance(rows, dict):
        return rows
    deps: dict[str, list[str]] = {}
    for i, row in enumerate(rows):
        if isinstance(row, dict):
            tid = str(row.get("id") or row.get("name") or f"task-{i}")
            raw = row.get("depends_on") or row.get("deps") or []
        else:
            tid, raw = str(row), []
        if not isinstance(raw, list):
            return _err("bad_input", "depends_on must be a list")
        deps[tid] = [str(d) for d in raw]
    unknown = sorted({d for ds in deps.values() for d in ds
                      if d not in deps})
    order, done, remaining = [], set(), dict(deps)
    while remaining:
        ready = sorted(t for t, ds in remaining.items()
                       if all(d in done or d in unknown for d in ds))
        if not ready:
            break
        for tid in ready:
            order.append(tid)
            done.add(tid)
            del remaining[tid]
    cycle = sorted(remaining)
    return _receipt("sequence", {
        "kind": "task_sequence", "order": order,
        "total": len(deps), "sequenced": len(order),
        "cycle_named": cycle,
        "unknown_dependencies_named": unknown,
        "all_tasks_accounted": len(order) + len(cycle) == len(deps)})


def plan_waves(departments: Any = None,
               existing_departments: Any = None) -> dict[str, Any]:
    """Wave order: audit, primitives, departments, composition, proof."""
    orig = originate_departments(existing_departments, departments)
    if not orig.get("ok"):
        return orig
    names = [p["name"] for p in orig["new_departments"]]
    waves = [
        {"wave": 0, "name": "audit_and_graph_schema",
         "work": ["gap_scan against live registry",
                  "graph dimensions declared for every proposal"],
         "departments": []},
        {"wave": 1, "name": "primitives_and_tool_births",
         "work": ["birth primitive tools, provisional until live"],
         "departments": names},
        {"wave": 2, "name": "departments_stand_up",
         "work": ["department surfaces, plain words, endpoints"],
         "departments": names},
        {"wave": 3, "name": "composition_and_waves",
         "work": ["compose departments into planned goal execution"],
         "departments": names},
        {"wave": 4, "name": "proof_and_coverage",
         "work": ["live-task proof per tool-birth",
                  "unlikely-scenario coverage, silent_skips=0"],
         "departments": names},
    ]
    return _receipt("waves", {
        "kind": "expansion_waves", "waves": waves,
        "new_departments": names, "new_count": len(names),
        "duplicates_named": orig["duplicates_named"]})


def risk_register(risks: Any = None,
                  departments: Any = None) -> dict[str, Any]:
    """Risks scored; unmitigated and unlikely ones named, not dropped."""
    rows = _rows(risks, MAX_RISKS, "risks")
    if isinstance(rows, dict):
        return rows
    if not rows:
        rows = [{"id": f"{a['department']}_unlikely",
                 "description": a["unlikely"], "likelihood": 1,
                 "impact": 5, "unlikely": True}
                for a in FRONTIER_AXES]
    scored, unmitigated = [], []
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            return _err("bad_input", "each risk must be an object")
        for key in ("likelihood", "impact"):
            val = row.get(key, 1)
            if isinstance(val, bool) or not isinstance(val, (int, float)) \
                    or not 0 <= val <= 10:
                return _err("bad_input",
                            f"risk {key} must be a number 0..10")
        entry = {
            "id": str(row.get("id") or f"risk-{i}"),
            "description": str(row.get("description") or "")[:MAX_TEXT],
            "likelihood": row.get("likelihood", 1),
            "impact": row.get("impact", 1),
            "score": row.get("likelihood", 1) * row.get("impact", 1),
            "unlikely": bool(row.get("unlikely")),
            "mitigation": row.get("mitigation") or None,
            "owner": row.get("owner") or None}
        scored.append(entry)
        if not entry["mitigation"]:
            unmitigated.append(entry["id"])
    scored.sort(key=lambda r: (-r["score"], r["id"]))
    return _receipt("risk", {
        "kind": "risk_register", "risks": scored,
        "total": len(scored),
        "unlikely_count": sum(1 for r in scored if r["unlikely"]),
        "unmitigated_named": unmitigated,
        "all_risks_accounted": True})


def scenario_coverage(scenarios: Any = None,
                      existing_tools: Any = None) -> dict[str, Any]:
    """Every scenario accounted, unlikely included, silent_skips=0."""
    rows = _rows(scenarios, MAX_SCENARIOS, "scenarios")
    if isinstance(rows, dict):
        return rows
    tools = _names(existing_tools, MAX_EXISTING, "existing_tools")
    if isinstance(tools, dict):
        return tools
    if not rows:
        rows = [{"id": f"{a['department']}_unlikely",
                 "description": a["unlikely"], "likelihood": "unlikely"}
                for a in FRONTIER_AXES]
    accounted, covered, gaps, unlikely = [], 0, 0, 0
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            row = {"id": str(row)}
        sid = str(row.get("id") or f"scenario-{i}")
        covered_by = row.get("covered_by") or row.get("tool")
        gap = row.get("gap")
        is_unlikely = str(row.get("likelihood") or "").lower() \
            in ("unlikely", "rare", "low") or bool(row.get("unlikely"))
        unlikely += 1 if is_unlikely else 0
        birth = None
        if covered_by and (not tools or str(covered_by) in tools):
            status, covered = "covered", covered + 1
        elif covered_by and tools and str(covered_by) not in tools:
            status, gaps = "gap_named", gaps + 1
            gap = (f"claimed cover {covered_by!r} is not in the "
                   "existing tool set; named, not counted covered")
            birth = _birth_need(sid)
            covered_by = None
        elif gap:
            status, gaps = "gap_named", gaps + 1
            birth = _birth_need(sid)
        else:
            status, gaps = "gap_named", gaps + 1
            gap = ("unaccounted scenario: no tool, no gap named by "
                   "caller -- named here, never silently skipped")
            birth = _birth_need(sid)
        accounted.append({"id": sid, "status": status,
                          "covered_by": covered_by or None,
                          "gap": gap or None, "unlikely": is_unlikely,
                          "tool_birth_needed": birth})
    total = len(accounted)
    return _receipt("coverage", {
        "kind": "scenario_coverage", "total": total,
        "covered": covered, "gaps_named": gaps,
        "unlikely_total": unlikely,
        "coverage_ratio": (covered / total) if total else None,
        "accounted": accounted,
        "all_scenarios_accounted": covered + gaps == total})


def _birth_need(scenario_id: str) -> dict[str, Any]:
    slug = re.sub(r"[^a-z0-9]+", "_", scenario_id.lower()).strip("_")
    return {"tool_name": f"cover_{slug}"[:64], "provisional": True,
            "proven_on_live_task": False,
            "fixture_counts_as_live": False,
            "next": "named provisional tool-birth; fixture proof "
                    "never counts as live"}


def verify_receipt(receipt: Any = None) -> dict[str, Any]:
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be a JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "receipt with receipt_hash required")
    rec = dict(rec)
    claimed = rec.pop("receipt_hash")
    body = {k: v for k, v in rec.items() if k not in ("ok", "action")}
    critical = []
    if _hash(body) != claimed:
        critical.append("receipt_hash_mismatch")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("plan_is_bytes") or rec.get("built"):
        critical.append("plan_claimed_as_built_bytes")
    if rec.get("silent_skips") not in (0, None):
        critical.append("silent_skips_nonzero")
    text = json.dumps(rec, ensure_ascii=False)
    if '"fixture_counts_as_live": true' in text:
        critical.append("fixture_counts_as_live_claim")
    if '"provisional": false' in text and \
            '"proven_on_live_task": false' in text and \
            "tool_birth" in text:
        critical.append("provisional_claimed_proven_without_live")
    return {"ok": True, "action": "verify", "valid": not critical,
            "critical": critical, "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False,
            "silent_skips": 0}


_ACTIONS = ("status", "gap_scan", "departments", "primitives",
            "waves", "plan", "sequence", "risk", "coverage", "verify")


def expansion_planner(action: str = "status", query: str = "",
                      goal: str = "", domains: Any = None,
                      existing_departments: Any = None,
                      existing_tools: Any = None,
                      candidates: Any = None,
                      departments: Any = None,
                      scenarios: Any = None, tasks: Any = None,
                      risks: Any = None, goals: Any = None,
                      limit: Any = None,
                      receipt: Any = None) -> dict[str, Any]:
    act = (action or "status").strip().lower().replace("-", "_")
    q = (query or "").strip().lower()
    if _secret_scan([goal, query]):
        return _err("refused", "secret-bearing input refused, not echoed")
    if act == "status" and q:
        if "gap" in q:
            act = "gap_scan"
        elif "department" in q or "originate" in q or "new organ" in q:
            act = "departments"
        elif "primitive" in q:
            act = "primitives"
        elif "wave" in q:
            act = "waves"
        elif "sequence" in q or "order" in q or "depend" in q:
            act = "sequence"
        elif "risk" in q:
            act = "risk"
        elif "scenario" in q or "coverage" in q or "unlikely" in q:
            act = "coverage"
        elif "expand" in q or "plan" in q or "universal" in q:
            act = "plan"
    if act == "status":
        return {"ok": True, "action": "status",
                "organ": "expansion_planner",
                "posture": "originate beyond existing; plan is not "
                           "bytes; honest proof levels",
                "actions": list(_ACTIONS),
                "frontier_axes": [a["axis"] for a in FRONTIER_AXES],
                "silent_skips": 0, "live": False, "fixture": False,
                "plan_is_bytes": False, "built": False}
    if act == "gap_scan":
        return gap_scan(domains, existing_departments,
                        existing_tools, goals)
    if act == "departments":
        return originate_departments(existing_departments, candidates,
                                     domains, limit)
    if act == "primitives":
        return decompose_primitives(departments or candidates,
                                    existing_tools)
    if act == "waves":
        return plan_waves(candidates, existing_departments)
    if act == "sequence":
        return sequence_tasks(tasks)
    if act == "risk":
        return risk_register(risks, departments)
    if act == "coverage":
        return scenario_coverage(scenarios, existing_tools)
    if act == "verify":
        return verify_receipt(receipt)
    if act == "plan":
        gap = gap_scan(domains, existing_departments,
                       existing_tools, goals)
        if not gap.get("ok"):
            return gap
        orig = originate_departments(existing_departments, candidates,
                                     domains, limit)
        if not orig.get("ok"):
            return orig
        prim = decompose_primitives(orig["new_departments"],
                                    existing_tools)
        if not prim.get("ok"):
            return prim
        cov = scenario_coverage(scenarios, existing_tools)
        if not cov.get("ok"):
            return cov
        waves = plan_waves(candidates, existing_departments)
        if not waves.get("ok"):
            return waves
        risk = risk_register(risks, departments)
        if not risk.get("ok"):
            return risk
        births = [b for p in orig["new_departments"]
                  for b in p["tool_births_needed"]]
        births += [a["tool_birth_needed"] for a in cov["accounted"]
                   if a["tool_birth_needed"]]
        return _receipt("plan", {
            "kind": "expansion_plan", "goal": str(goal)[:MAX_TEXT],
            "gap_scan": {k: gap[k] for k in
                         ("total", "covered", "gaps_named",
                          "coverage_ratio")},
            "new_departments": orig["new_departments"],
            "new_count": orig["new_count"],
            "duplicates_named": orig["duplicates_named"],
            "primitives": {k: prim[k] for k in
                           ("total_primitives", "present",
                            "missing_count")},
            "waves": waves["waves"],
            "coverage": {k: cov[k] for k in
                         ("total", "covered", "gaps_named",
                          "unlikely_total", "coverage_ratio")},
            "risks": {k: risk[k] for k in
                      ("total", "unlikely_count",
                       "unmitigated_named")},
            "tool_births_needed": births,
            "tool_birth_count": len(births),
            "all_tool_births_provisional":
                all(b["provisional"] for b in births)})
    return _err("bad_input", f"unknown action {act!r}; "
                             f"use {'|'.join(_ACTIONS)}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "expansion_planner",
        description=(
            "Universal expansion planner: originates new departments "
            "beyond the existing set (frontier axes: temporal, "
            "spatial, social, material, informational, biological, "
            "economic, legal, aesthetic, existential, adversarial, "
            "play), gap-scans wanted domains against existing "
            "departments/tools with every gap named, decomposes "
            "departments into primitives with missing ones as named "
            "provisional tool-births (fixture never counts as live), "
            "sequences dependency-ordered waves and tasks (cycles "
            "named), registers risks including unlikely scenarios, "
            "and receipts scenario coverage with silent_skips=0. "
            "A plan is not bytes: built=False on every receipt. "
            "Distinct from universal_devon verification receipts and "
            "from composition of existing tools. Plain words: "
            "'plan the expansion', 'originate new departments', "
            "'gap scan', 'unlikely scenario coverage'. Actions: "
            "status, gap_scan, departments, primitives, waves, plan, "
            "sequence, risk, coverage, verify."),
        capability=Capability.VERIFY_RUN,
        action_capabilities={name: Capability.VERIFY_RUN
                             for name in _ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["goal.spec", "department.set", "scenario.set"],
            "outputs": ["devon.expansion-plan",
                        "devon.department-proposal",
                        "devon.coverage-receipt"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "true", "surfaces": ["brain", "http"]}},
        parameters={
            "action": "str — status|gap_scan|departments|primitives|"
                      "waves|plan|sequence|risk|coverage|verify",
            "query": "str — plain words",
            "goal": "str",
            "domains": "JSON list of wanted domains",
            "existing_departments": "JSON list of department names",
            "existing_tools": "JSON list of registered tool names",
            "candidates": "JSON list [{name, charter, primitives}]",
            "scenarios": "JSON list [{id, covered_by|gap, likelihood}]",
            "tasks": "JSON list [{id, depends_on}]",
            "risks": "JSON list [{id, likelihood, impact, mitigation}]",
        },
        examples=["plan the expansion beyond existing departments",
                  "originate new departments for this goal",
                  "unlikely scenario coverage for the plan"],
    )
    def expansion_planner_tool(action: str = "status", query: str = "",
                               goal: str = "", domains: str = "",
                               existing_departments: str = "",
                               existing_tools: str = "",
                               candidates: str = "",
                               scenarios: str = "", tasks: str = "",
                               risks: str = "") -> dict[str, Any]:
        return expansion_planner(
            action=action, query=query, goal=goal, domains=domains,
            existing_departments=existing_departments,
            existing_tools=existing_tools, candidates=candidates,
            scenarios=scenarios, tasks=tasks, risks=risks)
