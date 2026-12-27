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
           "scenario_coverage", "verify_receipt", "audit_plan",
           "dispatch_audit", "ack_audit", "verify_audit_packet",
           "deliver_audit", "verify_delivery", "ack_delivery",
           "watch_audit_delivery", "verify_audit_watch",
           "ack_audit_watch", "escalate_audit_watch",
           "verify_escalation", "ack_escalation"]

MAX_DOMAINS = 200
MAX_DEPARTMENTS = 200
MAX_PRIMITIVES = 500
MAX_SCENARIOS = 500
MAX_TASKS = 500
MAX_RISKS = 200
MAX_EXISTING = 10000
MAX_TEXT = 20000
MAX_FINDINGS = 500
MAX_PRIOR = 1000
MAX_COOLDOWN = 86400
MAX_WATCH = 500
MAX_WATCH_ACKS = 1000
MAX_WATCH_SLA = 2592000  # 30 days; a watch SLA is not forever

_SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*"
    r"['\"]?[A-Za-z0-9_\-]{8,})",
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



# --- Expansion audit layer (successor): audit a plan receipt, seal
# --- an audit packet, dispatch it only through an injected sender,
# --- and record acknowledgements. Receipt-only throughout: an ack
# --- is not a fix, a fixture is not live, a plan is not bytes, and
# --- no sender means nothing was sent, however the packet reads.

def _strict_bool(value: Any, label: str) -> bool | dict[str, Any]:
    """Booleans are exactly bool; 1, "true", "yes" are refused."""
    if type(value) is not bool:
        return _err("bad_input",
                    f"{label} must be a strict boolean, "
                    f"got {type(value).__name__}")
    return value


def _mask_recipient(recipient: Any) -> str | dict[str, Any]:
    text = str(recipient or "").strip()
    if not text or len(text) > 320:
        return _err("bad_input", "recipient required (<=320 chars)")
    if _secret_scan(text):
        return _err("refused",
                    "secret-bearing recipient refused, not echoed")
    if "@" in text:
        local, _, domain = text.partition("@")
        head = local[:1] if local else "*"
        return f"{head}***@{domain[:64]}"
    return f"{text[:2]}***" if len(text) > 2 else "***"


def _finding(findings: list, code: str, severity: str,
             detail: str) -> None:
    if len(findings) < MAX_FINDINGS:
        findings.append({"code": code, "severity": severity,
                         "detail": detail[:400],
                         "fixed": False,
                         "remediation_owed": severity == "critical"})


def audit_plan(receipt: Any = None,
               existing_departments: Any = None,
               expected_sha: Any = None,
               fixture: Any = False) -> dict[str, Any]:
    """Audit one expansion receipt; findings named, never fixed."""
    fx = _strict_bool(fixture, "fixture")
    if isinstance(fx, dict):
        return fx
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be a JSON object")
    if not isinstance(rec, dict) or not rec:
        return _err("bad_input", "receipt object required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    claimed = rec.get("receipt_hash")
    if not isinstance(claimed, str) or not re.fullmatch(
            r"[0-9a-f]{64}", claimed or ""):
        _finding(findings, "receipt_hash_missing_or_malformed",
                 "critical", "receipt_hash must be sha256 hex")
        claimed = None
    else:
        body = {k: v for k, v in rec.items()
                if k not in ("ok", "action", "receipt_hash")}
        if _hash(body) != claimed:
            _finding(findings, "receipt_hash_mismatch", "critical",
                     "recomputed hash differs from receipt_hash; "
                     "the receipt was altered or forged")
    if expected_sha not in (None, ""):
        exp = str(expected_sha).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{7,64}", exp):
            return _err("bad_input",
                        "expected_sha must be hex, 7..64 chars")
        if claimed is None or not claimed.startswith(exp):
            _finding(findings, "sha_inconsistent", "critical",
                     "expected_sha does not prefix receipt_hash; "
                     "auditing a different receipt than named")
    for flag in ("plan_is_bytes", "built", "live"):
        val = rec.get(flag, False)
        if type(val) is not bool:
            _finding(findings, f"{flag}_not_strict_bool", "critical",
                     f"{flag}={val!r} is not a strict boolean")
        elif val is True:
            _finding(findings, f"{flag}_claimed", "critical",
                     f"{flag}=True: a plan is not bytes, not "
                     "built, and not live")
    rec_fixture = rec.get("fixture", False)
    if type(rec_fixture) is not bool:
        _finding(findings, "fixture_not_strict_bool", "critical",
                 "fixture flag is not a strict boolean")
    if fx and rec.get("live") is True:
        _finding(findings, "fixture_claimed_live", "critical",
                 "fixture audit of a live-claiming receipt; "
                 "fixture never counts as live")
    if rec.get("silent_skips") != 0:
        _finding(findings, "silent_skips_nonzero", "critical",
                 f"silent_skips={rec.get('silent_skips')!r}, "
                 "must be exactly 0")
    depts = _names(existing_departments, MAX_EXISTING,
                   "existing_departments")
    if isinstance(depts, dict):
        return depts
    for dept in rec.get("new_departments") or []:
        if not isinstance(dept, dict):
            _finding(findings, "department_malformed", "critical",
                     "new_departments entry is not an object")
            continue
        if dept.get("name") in depts:
            _finding(findings, "department_not_beyond_existing",
                     "critical",
                     f"{dept.get('name')!r} already exists; "
                     "counted as new in error")
        if dept.get("built") is not False:
            _finding(findings, "department_claimed_built",
                     "critical",
                     f"{dept.get('name')!r} built is not "
                     "strictly False")
    for dup in rec.get("duplicates_named") or []:
        if isinstance(dup, dict) and \
                dup.get("counted_as_new") is not False:
            _finding(findings, "duplicate_counted_as_new",
                     "critical",
                     f"duplicate {dup.get('name')!r} lacks "
                     "counted_as_new=False")
    births, seen_births = [], set()
    pools = [rec.get("tool_births_needed") or []]
    pools += [d.get("tool_births_needed") or []
              for d in rec.get("new_departments") or []
              if isinstance(d, dict)]
    for pool in pools:
        for birth in pool:
            key = birth.get("tool_name") if isinstance(
                birth, dict) else None
            if key not in seen_births:
                seen_births.add(key)
                births.append(birth)
    for birth in births:
        if not isinstance(birth, dict):
            continue
        if birth.get("provisional") is not True:
            _finding(findings, "birth_not_provisional", "critical",
                     f"{birth.get('tool_name')!r} provisional "
                     "is not strictly True")
        if birth.get("proven_on_live_task") is True and \
                birth.get("live_proof_receipt") is None:
            _finding(findings, "birth_proven_without_live_receipt",
                     "critical",
                     f"{birth.get('tool_name')!r} claims live "
                     "proof with no live proof receipt named")
        if birth.get("fixture_counts_as_live") is not False:
            _finding(findings, "fixture_counts_as_live", "critical",
                     f"{birth.get('tool_name')!r} does not carry "
                     "fixture_counts_as_live=False")
    waves = rec.get("waves") or []
    if waves and [w.get("wave") for w in waves
                  if isinstance(w, dict)] != list(range(len(waves))):
        _finding(findings, "waves_not_sequential", "warning",
                 "wave numbers are not 0..n-1 in order")
    critical = [f for f in findings if f["severity"] == "critical"]
    return _receipt("audit", {
        "kind": "expansion_audit",
        "audited_receipt_hash": claimed,
        "fixture": fx,
        "verdict": "findings" if critical else "clean",
        "findings": findings,
        "finding_count": len(findings),
        "critical_count": len(critical),
        "remediation_owed": [f["code"] for f in critical],
        "fixed": False,
        "ack_is_fix": False,
        "receipt_only": True})


def _seal_packet(body: dict[str, Any]) -> dict[str, Any]:
    packet = dict(body)
    packet["sealed"] = True
    packet["packet_hash"] = _hash(packet)
    return packet


def verify_audit_packet(packet: Any = None) -> dict[str, Any]:
    """Recompute the seal; any tamper or claim inflation fails."""
    try:
        pkt = _parse(packet, {})
    except (ValueError, TypeError):
        return _err("bad_input", "packet must be a JSON object")
    if not isinstance(pkt, dict) or "packet_hash" not in pkt:
        return _err("bad_input", "sealed packet required")
    if _secret_scan(pkt):
        return _err("refused",
                    "secret-bearing packet refused, not echoed")
    critical = []
    body = {k: v for k, v in pkt.items() if k != "packet_hash"}
    if _hash(body) != pkt.get("packet_hash"):
        critical.append("packet_hash_mismatch")
    if pkt.get("sealed") is not True:
        critical.append("packet_not_sealed")
    if pkt.get("fixed") is not False:
        critical.append("packet_claims_fixed")
    if pkt.get("ack_is_fix") is not False:
        critical.append("ack_claimed_as_fix")
    if pkt.get("live") is True or pkt.get("built") is True:
        critical.append("packet_claims_live_or_built")
    if pkt.get("fixture") is True and pkt.get("sent") is True:
        critical.append("fixture_packet_claimed_sent_live")
    return {"ok": True, "action": "verify_packet",
            "valid": not critical, "critical": critical,
            "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False,
            "fixed": False, "silent_skips": 0}


def dispatch_audit(receipt: Any = None, recipient: Any = None,
                   sender: Any = None,
                   prior_dispatches: Any = None,
                   cooldown_seconds: Any = 3600,
                   now: Any = None, fixture: Any = False,
                   expected_sha: Any = None,
                   existing_departments: Any = None
                   ) -> dict[str, Any]:
    """Seal + dispatch an audit packet via the injected sender.

    No sender, a suppressed duplicate, or a sender that does not
    strictly accept means sent=False on the receipt -- receipt-only,
    never a claimed delivery. The raw recipient never enters the
    packet or receipt; the injected sender owns routing and sees
    only the masked label, so this organ cannot leak an address.
    """
    fx = _strict_bool(fixture, "fixture")
    if isinstance(fx, dict):
        return fx
    masked = _mask_recipient(recipient)
    if isinstance(masked, dict):
        return masked
    try:
        cooldown = int(cooldown_seconds)
    except (TypeError, ValueError):
        return _err("bad_input", "cooldown_seconds must be int")
    if isinstance(cooldown_seconds, bool) or \
            not 0 <= cooldown <= MAX_COOLDOWN:
        return _err("refused",
                    f"cooldown_seconds cap {MAX_COOLDOWN}")
    try:
        moment = float(now) if now not in (None, "") else None
    except (TypeError, ValueError):
        return _err("bad_input", "now must be epoch seconds")
    if isinstance(now, bool):
        return _err("bad_input", "now must be epoch seconds")
    priors = _rows(prior_dispatches, MAX_PRIOR, "prior_dispatches")
    if isinstance(priors, dict):
        return priors
    audit = audit_plan(receipt, existing_departments,
                       expected_sha, fx)
    if not audit.get("ok"):
        return audit
    if any(f["code"] in ("receipt_hash_mismatch",
                         "sha_inconsistent",
                         "receipt_hash_missing_or_malformed")
           for f in audit["findings"]):
        return _err("refused",
                    "dispatch refused: receipt hash / SHA "
                    "inconsistent; audit the named receipt first")
    dedupe_key = _hash({
        "audited": audit["audited_receipt_hash"],
        "recipient_masked": masked, "kind": "expansion_audit"})
    suppressed = None
    for prior in priors:
        if not isinstance(prior, dict):
            return _err("bad_input",
                        "prior_dispatches entries must be objects")
        if prior.get("dedupe_key") != dedupe_key:
            continue
        sent_at = prior.get("dispatched_at")
        if moment is None or not isinstance(
                sent_at, (int, float)) or isinstance(sent_at, bool):
            suppressed = "duplicate_without_clock_evidence"
            break
        if 0 <= moment - float(sent_at) < cooldown:
            suppressed = "duplicate_within_cooldown"
            break
    packet = _seal_packet({
        "kind": "expansion_audit_packet",
        "recipient_masked": masked,
        "dedupe_key": dedupe_key,
        "audit": {k: audit[k] for k in (
            "audited_receipt_hash", "verdict", "findings",
            "critical_count", "remediation_owed",
            "receipt_hash")},
        "fixture": fx, "live": False, "built": False,
        "fixed": False, "ack_is_fix": False,
        "receipt_only": True, "silent_skips": 0})
    sent, sender_error = False, None
    if suppressed:
        status = "suppressed_duplicate"
    elif sender is None:
        status = "sealed_not_sent_no_sender"
    elif not callable(sender):
        return _err("bad_input", "sender must be callable or None")
    elif fx:
        # A fixture dispatch exercises sealing/dedupe only; the
        # sender is not called, so fixture can never pose as a
        # live delivery.
        status = "fixture_sealed_not_sent"
    else:
        try:
            result = sender(packet)
        except Exception as exc:  # sender failure named, not sent
            result, sender_error = None, type(exc).__name__
        accepted = result is True or (
            isinstance(result, dict)
            and result.get("accepted") is True)
        sent = bool(accepted)
        status = "sent_sender_accepted" if sent else \
            "sender_did_not_accept"
    return _receipt("dispatch_audit", {
        "kind": "expansion_audit_dispatch",
        "status": status, "sent": sent,
        "sender_error": sender_error,
        "suppressed_reason": suppressed,
        "recipient_masked": masked,
        "dedupe_key": dedupe_key,
        "dispatched_at": moment if sent else None,
        "cooldown_seconds": cooldown,
        "packet": packet,
        "fixture": fx, "fixed": False, "ack_is_fix": False,
        "receipt_only": True})


def ack_audit(packet: Any = None, acknowledged: Any = None,
              acknowledged_by: Any = None) -> dict[str, Any]:
    """Record an acknowledgement. Ack is not a fix, ever."""
    ack = _strict_bool(acknowledged, "acknowledged")
    if isinstance(ack, dict):
        return ack
    verdict = verify_audit_packet(packet)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "ack refused: packet seal invalid: "
                    + ",".join(verdict["critical"]))
    pkt = _parse(packet, {})
    masked = _mask_recipient(acknowledged_by) \
        if acknowledged_by else "***"
    if isinstance(masked, dict):
        return masked
    owed = list((pkt.get("audit") or {}).get(
        "remediation_owed") or [])
    return _receipt("ack_audit", {
        "kind": "expansion_audit_ack",
        "packet_hash": pkt.get("packet_hash"),
        "acknowledged": ack,
        "acknowledged_by_masked": masked,
        "fixed": False, "ack_is_fix": False,
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "next": "remediation receipts owed; this ack closes "
                "nothing" if owed else
                "no critical remediation owed; ack recorded",
        "receipt_only": True})


# --- Expansion audit delivery layer (successor on audit): deliver a
# --- sealed audit packet through an injected sender only, verify the
# --- delivery receipt by hash, and ack the delivery. Delivery is
# --- transport evidence, never repair: delivered != fixed, ack !=
# --- fixed, fixture != live, no sender means not delivered.

def _cooldown(value: Any) -> int | dict[str, Any]:
    try:
        cooldown = int(value)
    except (TypeError, ValueError):
        return _err("bad_input", "cooldown_seconds must be int")
    if isinstance(value, bool) or not 0 <= cooldown <= MAX_COOLDOWN:
        return _err("refused", f"cooldown_seconds cap {MAX_COOLDOWN}")
    return cooldown


def _moment(value: Any) -> float | None | dict[str, Any]:
    if isinstance(value, bool):
        return _err("bad_input", "now must be epoch seconds")
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return _err("bad_input", "now must be epoch seconds")


def _receipt_hash_ok(rec: dict[str, Any]) -> bool:
    claimed = rec.get("receipt_hash")
    if not isinstance(claimed, str) or not re.fullmatch(
            r"[0-9a-f]{64}", claimed):
        return False
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    return _hash(body) == claimed


def deliver_audit(packet: Any = None, recipient: Any = None,
                  sender: Any = None,
                  prior_deliveries: Any = None,
                  cooldown_seconds: Any = 3600,
                  now: Any = None, fixture: Any = False,
                  dispatch_receipt: Any = None
                  ) -> dict[str, Any]:
    """Deliver a sealed audit packet via the injected sender only.

    The packet seal is recomputed before anything is sent; a
    tampered packet, a recipient whose mask does not match the
    packet, a fixture packet presented as live, or a dispatch
    receipt whose hash/packet/dedupe do not line up are all refused
    named. The raw recipient never enters the envelope, packet, or
    receipt -- the sender sees the masked label and owns routing.
    Strict acceptance only: ``True``, ``{"accepted": True}``, or
    ``{"delivered": True}``; truthy strings/ints are not delivery.
    """
    fx = _strict_bool(fixture, "fixture")
    if isinstance(fx, dict):
        return fx
    verdict = verify_audit_packet(packet)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "delivery refused: packet seal invalid: "
                    + ",".join(verdict["critical"]))
    pkt = _parse(packet, {})
    if pkt.get("fixture") is True and fx is not True:
        return _err("refused",
                    "fixture packet cannot be delivered as live; "
                    "fixture != live")
    if pkt.get("fixture") not in (True, False):
        return _err("refused",
                    "packet fixture flag is not a strict boolean")
    masked = pkt.get("recipient_masked")
    if not isinstance(masked, str) or not masked:
        return _err("refused", "packet carries no masked recipient")
    if recipient not in (None, ""):
        given = _mask_recipient(recipient)
        if isinstance(given, dict):
            return given
        if given != masked:
            return _err("refused",
                        "recipient mask does not match packet; "
                        "delivering to a different party than "
                        "the packet was sealed for is refused")
    dispatch_sent = None
    if dispatch_receipt not in (None, ""):
        try:
            disp = _parse(dispatch_receipt, {})
        except (ValueError, TypeError):
            return _err("bad_input",
                        "dispatch_receipt must be a JSON object")
        if not isinstance(disp, dict) or not disp:
            return _err("bad_input", "dispatch_receipt object required")
        if _secret_scan(disp):
            return _err("refused",
                        "secret-bearing dispatch receipt refused, "
                        "not echoed")
        if not _receipt_hash_ok(disp):
            return _err("refused",
                        "dispatch receipt hash mismatch; delivery "
                        "refused on an unverifiable dispatch")
        disp_packet = disp.get("packet") or {}
        if disp_packet.get("packet_hash") != pkt.get("packet_hash"):
            return _err("refused",
                        "dispatch receipt names a different packet")
        if disp.get("dedupe_key") != pkt.get("dedupe_key"):
            return _err("refused",
                        "dispatch dedupe_key does not match packet")
        if type(disp.get("sent")) is not bool:
            return _err("refused",
                        "dispatch sent flag is not a strict boolean")
        dispatch_sent = disp["sent"]
    cooldown = _cooldown(cooldown_seconds)
    if isinstance(cooldown, dict):
        return cooldown
    moment = _moment(now)
    if isinstance(moment, dict):
        return moment
    priors = _rows(prior_deliveries, MAX_PRIOR, "prior_deliveries")
    if isinstance(priors, dict):
        return priors
    delivery_key = _hash({
        "packet_hash": pkt["packet_hash"],
        "recipient_masked": masked,
        "kind": "expansion_audit_delivery"})
    suppressed = None
    for prior in priors:
        if not isinstance(prior, dict):
            return _err("bad_input",
                        "prior_deliveries entries must be objects")
        if prior.get("delivery_key") != delivery_key:
            continue
        if type(prior.get("delivered")) is not bool:
            return _err("refused",
                        "prior delivered flag is not a strict "
                        "boolean; dedupe evidence unusable")
        if prior["delivered"] is not True:
            continue
        sent_at = prior.get("delivered_at")
        if moment is None or not isinstance(
                sent_at, (int, float)) or isinstance(sent_at, bool):
            suppressed = "duplicate_without_clock_evidence"
            break
        if 0 <= moment - float(sent_at) < cooldown:
            suppressed = "duplicate_within_cooldown"
            break
    owed = list((pkt.get("audit") or {}).get(
        "remediation_owed") or [])
    envelope = {"kind": "expansion_audit_delivery_envelope",
                "recipient_masked": masked,
                "delivery_key": delivery_key,
                "packet": pkt}
    delivered, sender_error = False, None
    if suppressed:
        status = "suppressed_duplicate"
    elif sender is None:
        status = "sealed_not_delivered_no_sender"
    elif not callable(sender):
        return _err("bad_input", "sender must be callable or None")
    elif fx or pkt.get("fixture") is True:
        # Fixture delivery exercises seal/dedupe only; the sender
        # is not called, so fixture can never pose as live.
        status = "fixture_sealed_not_delivered"
    else:
        try:
            result = sender(envelope)
        except Exception as exc:  # sender failure named, not sent
            result, sender_error = None, type(exc).__name__
        accepted = result is True or (
            isinstance(result, dict) and (
                result.get("accepted") is True
                or result.get("delivered") is True))
        delivered = bool(accepted)
        status = "delivered_sender_accepted" if delivered else \
            "sender_did_not_accept"
    return _receipt("deliver_audit", {
        "kind": "expansion_audit_delivery",
        "status": status, "delivered": delivered,
        "sent": delivered,
        "sender_error": sender_error,
        "suppressed_reason": suppressed,
        "recipient_masked": masked,
        "packet_hash": pkt["packet_hash"],
        "dedupe_key": pkt.get("dedupe_key"),
        "delivery_key": delivery_key,
        "dispatch_sent": dispatch_sent,
        "delivered_at": moment if delivered else None,
        "cooldown_seconds": cooldown,
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "fixture": fx or pkt.get("fixture") is True,
        "fixed": False, "ack_is_fix": False,
        "delivery_is_fix": False,
        "receipt_only": True})


def verify_delivery(receipt: Any = None) -> dict[str, Any]:
    """Recompute a delivery receipt hash; claim inflation fails."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be a JSON object")
    if not isinstance(rec, dict) or not rec:
        return _err("bad_input", "delivery receipt object required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical = []
    if rec.get("kind") != "expansion_audit_delivery":
        critical.append("not_a_delivery_receipt")
    if not _receipt_hash_ok(rec):
        critical.append("receipt_hash_mismatch")
    for flag in ("delivered", "sent", "fixture", "fixed",
                 "ack_is_fix", "delivery_is_fix", "live", "built",
                 "plan_is_bytes"):
        if type(rec.get(flag)) is not bool:
            critical.append(f"{flag}_not_strict_bool")
    if rec.get("fixed") is True:
        critical.append("delivery_claims_fixed")
    if rec.get("ack_is_fix") is True:
        critical.append("ack_claimed_as_fix")
    if rec.get("delivery_is_fix") is True:
        critical.append("delivery_claimed_as_fix")
    if rec.get("live") is True or rec.get("built") is True:
        critical.append("delivery_claims_live_or_built")
    if rec.get("fixture") is True and rec.get("delivered") is True:
        critical.append("fixture_claimed_delivered_live")
    if rec.get("delivered") is True and rec.get("status") != \
            "delivered_sender_accepted":
        critical.append("delivered_without_sender_acceptance")
    if rec.get("delivered") is not rec.get("sent"):
        critical.append("delivered_sent_disagree")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_nonzero")
    if not isinstance(rec.get("packet_hash"), str) or \
            not re.fullmatch(r"[0-9a-f]{64}",
                             rec.get("packet_hash") or ""):
        critical.append("packet_hash_missing_or_malformed")
    return {"ok": True, "action": "verify_delivery",
            "valid": not critical, "critical": critical,
            "packet_hash": rec.get("packet_hash"),
            "delivered": rec.get("delivered") is True,
            "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False,
            "fixed": False, "ack_is_fix": False,
            "delivery_is_fix": False, "silent_skips": 0}


def ack_delivery(delivery_receipt: Any = None,
                 acknowledged: Any = None,
                 acknowledged_by: Any = None) -> dict[str, Any]:
    """Ack a verified delivery. Ack is not a fix, ever."""
    ack = _strict_bool(acknowledged, "acknowledged")
    if isinstance(ack, dict):
        return ack
    verdict = verify_delivery(delivery_receipt)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "ack refused: delivery receipt invalid: "
                    + ",".join(verdict["critical"]))
    rec = _parse(delivery_receipt, {})
    masked = _mask_recipient(acknowledged_by) \
        if acknowledged_by else "***"
    if isinstance(masked, dict):
        return masked
    owed = list(rec.get("remediation_owed") or [])
    return _receipt("ack_delivery", {
        "kind": "expansion_audit_delivery_ack",
        "packet_hash": rec.get("packet_hash"),
        "delivery_key": rec.get("delivery_key"),
        "delivered": rec.get("delivered") is True,
        "acknowledged": ack,
        "acknowledged_by_masked": masked,
        "fixed": False, "ack_is_fix": False,
        "delivery_is_fix": False,
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "next": "remediation receipts owed; delivery and ack "
                "close nothing" if owed else
                "no critical remediation owed; ack recorded",
        "receipt_only": True})



# --- Expansion audit-watch layer (successor on delivery): watch a
# --- batch of delivery receipts (and their ack receipts) over time
# --- and name what is overdue. The watcher is distinct from
# --- delivery: it has no sender, sends nothing, redelivers
# --- nothing, and fixes nothing. It verifies every receipt by
# --- hash, accounts for every input (silent_skips=0), and emits
# --- an escalation *plan* -- plan != bytes, watch != fix,
# --- ack != fix, delivery != fix, fixture != live. A watch with
# --- no clock evidence is refused rather than guessed clear.

def _sla(value: Any, label: str) -> int | dict[str, Any]:
    """SLA seconds: strict int (or digit string), capped, >= 0."""
    if isinstance(value, bool):
        return _err("bad_input", f"{label} must be int seconds")
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if type(value) is not int:
        return _err("bad_input", f"{label} must be int seconds")
    if not 0 <= value <= MAX_WATCH_SLA:
        return _err("refused", f"{label} cap {MAX_WATCH_SLA}")
    return value


def _ack_receipt_critical(rec: Any) -> list[str]:
    """Critical codes for one delivery-ack receipt, [] if sound."""
    if not isinstance(rec, dict) or not rec:
        return ["ack_not_an_object"]
    critical = []
    if rec.get("kind") != "expansion_audit_delivery_ack":
        critical.append("not_a_delivery_ack_receipt")
    if not _receipt_hash_ok(rec):
        critical.append("ack_receipt_hash_mismatch")
    for flag in ("acknowledged", "delivered", "fixed",
                 "ack_is_fix", "delivery_is_fix", "live", "built",
                 "plan_is_bytes"):
        if type(rec.get(flag)) is not bool:
            critical.append(f"ack_{flag}_not_strict_bool")
    if rec.get("fixed") is True:
        critical.append("ack_claims_fixed")
    if rec.get("ack_is_fix") is True:
        critical.append("ack_claimed_as_fix")
    if rec.get("delivery_is_fix") is True:
        critical.append("delivery_claimed_as_fix")
    if rec.get("live") is True or rec.get("built") is True:
        critical.append("ack_claims_live_or_built")
    if rec.get("silent_skips") != 0:
        critical.append("ack_silent_skips_nonzero")
    return critical


def watch_audit_delivery(deliveries: Any = None,
                         delivery_acks: Any = None,
                         now: Any = None,
                         ack_sla_seconds: Any = 86400,
                         remediation_sla_seconds: Any = 604800,
                         fixture: Any = False) -> dict[str, Any]:
    """Watch delivery receipts over time; name overdue, send none.

    Every delivery receipt is hash-verified (``verify_delivery``)
    and every ack receipt likewise; invalid, duplicate, orphan,
    fixture, clock-less and future-dated entries are named in
    ``findings`` and still accounted -- nothing is silently
    skipped. ``now`` is required: without clock evidence the
    watcher refuses rather than pronouncing a batch clear.
    Escalations are a plan for a human/sender elsewhere;
    ``escalated``/``sent`` stay False on this receipt.
    """
    fx = _strict_bool(fixture, "fixture")
    if isinstance(fx, dict):
        return fx
    moment = _moment(now)
    if isinstance(moment, dict):
        return moment
    if moment is None:
        return _err("bad_input",
                    "now (epoch seconds) required: a watch "
                    "without clock evidence cannot judge overdue")
    ack_sla = _sla(ack_sla_seconds, "ack_sla_seconds")
    if isinstance(ack_sla, dict):
        return ack_sla
    rem_sla = _sla(remediation_sla_seconds,
                   "remediation_sla_seconds")
    if isinstance(rem_sla, dict):
        return rem_sla
    rows = _rows(deliveries, MAX_WATCH, "deliveries")
    if isinstance(rows, dict):
        return rows
    if not rows:
        return _err("bad_input",
                    "deliveries required (non-empty): an empty "
                    "watch must not pose as all-clear")
    ack_rows = _rows(delivery_acks, MAX_WATCH_ACKS,
                     "delivery_acks")
    if isinstance(ack_rows, dict):
        return ack_rows
    findings: list[dict[str, Any]] = []

    def note(code: str, severity: str, detail: str) -> None:
        _finding(findings, code, severity, detail)

    # Validate acks first; only a sound, strictly-acknowledged
    # ack counts. Invalid/duplicate/orphan acks are named.
    ack_by_key: dict[str, dict[str, Any]] = {}
    refused_ack_keys: set[str] = set()
    delivery_keys = {r.get("delivery_key") for r in rows
                     if isinstance(r, dict)}
    invalid_acks = orphan_acks = duplicate_acks = 0
    for ack in ack_rows:
        crit = _ack_receipt_critical(ack)
        if crit:
            invalid_acks += 1
            note("invalid_ack_receipt", "critical",
                 "ack receipt invalid: " + ",".join(crit))
            continue
        key = ack.get("delivery_key")
        if key not in delivery_keys:
            orphan_acks += 1
            note("orphan_ack", "critical",
                 "ack names a delivery_key not in this watch; "
                 "it closes nothing here")
            continue
        if ack.get("acknowledged") is not True:
            refused_ack_keys.add(key)
            note("ack_refused", "warning",
                 "acknowledged=False recorded; delivery still "
                 "counts as unacked")
            continue
        if key in ack_by_key:
            duplicate_acks += 1
            note("duplicate_ack", "warning",
                 "second sound ack for one delivery; first "
                 "counts, duplicate named not double-counted")
            continue
        ack_by_key[key] = ack

    entries: list[dict[str, Any]] = []
    escalations: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    counts = {"total": len(rows), "accounted": 0, "acked": 0,
              "unacked": 0, "ack_overdue": 0,
              "remediation_overdue": 0, "invalid": 0,
              "fixture_not_live": 0, "not_delivered": 0,
              "duplicates_named": 0, "orphan_acks": orphan_acks,
              "invalid_acks": invalid_acks,
              "duplicate_acks": duplicate_acks}
    for rec in rows:
        counts["accounted"] += 1
        if not isinstance(rec, dict) or not rec:
            counts["invalid"] += 1
            note("delivery_not_an_object", "critical",
                 "deliveries entry is not an object; accounted, "
                 "not skipped")
            entries.append({"delivery_key": None,
                            "packet_hash": None,
                            "recipient_masked": "***",
                            "state": "invalid_delivery",
                            "age_seconds": None,
                            "acknowledged": False,
                            "remediation_owed": [],
                            "codes": ["delivery_not_an_object"]})
            continue
        key = rec.get("delivery_key")
        masked = rec.get("recipient_masked")
        codes: list[str] = []
        if not isinstance(masked, str) or "***" not in masked:
            # Never echo a possibly-raw recipient from a receipt.
            masked = "***"
            codes.append("recipient_not_masked")
            note("recipient_not_masked", "critical",
                 "delivery receipt recipient is not masked; "
                 "withheld from the watch receipt")
        owed = [str(c)[:120] for c in
                (rec.get("remediation_owed") or [])][:50] \
            if isinstance(rec.get("remediation_owed"), list) \
            else []
        entry = {"delivery_key": key if isinstance(key, str)
                 else None,
                 "packet_hash": rec.get("packet_hash"),
                 "recipient_masked": masked,
                 "state": None, "age_seconds": None,
                 "acknowledged": False,
                 "remediation_owed": owed, "codes": codes}
        verdict = verify_delivery(rec)
        if not verdict.get("ok") or not verdict["valid"]:
            counts["invalid"] += 1
            crit = verdict.get("critical") or ["unverifiable"]
            codes.extend(crit)
            note("invalid_delivery_receipt", "critical",
                 "delivery receipt invalid: " + ",".join(crit))
            entry["state"] = "invalid_delivery"
            entries.append(entry)
            escalations.append({
                "delivery_key": entry["delivery_key"],
                "recipient_masked": masked,
                "reason": "invalid_delivery_receipt",
                "age_seconds": None,
                "next": "re-audit the named packet; an invalid "
                        "receipt proves no delivery"})
            continue
        if isinstance(key, str) and key in seen_keys:
            counts["duplicates_named"] += 1
            codes.append("duplicate_delivery_key")
            note("duplicate_delivery_key", "warning",
                 "same delivery_key watched twice; duplicate "
                 "named, primary entry carries the state")
            entry["state"] = "duplicate_delivery"
            entry["acknowledged"] = key in ack_by_key
            entries.append(entry)
            continue
        if isinstance(key, str):
            seen_keys.add(key)
        if rec.get("fixture") is True and fx is not True:
            counts["fixture_not_live"] += 1
            codes.append("fixture_not_live")
            note("fixture_not_live", "warning",
                 "fixture delivery in a live watch; fixture "
                 "!= live, never overdue, never escalated")
            entry["state"] = "fixture_not_live"
            entries.append(entry)
            continue
        if fx is True and rec.get("delivered") is True:
            counts["invalid"] += 1
            codes.append("fixture_watch_of_live_delivery")
            note("fixture_watch_of_live_delivery", "critical",
                 "fixture watch presented with a live delivered "
                 "receipt; fixture != live")
            entry["state"] = "fixture_watch_of_live_delivery"
            entries.append(entry)
            continue
        if rec.get("delivered") is not True:
            counts["not_delivered"] += 1
            status = str(rec.get("status") or "unknown")[:80]
            if status == "suppressed_duplicate":
                entry["state"] = "suppressed_duplicate"
                codes.append("suppressed_duplicate")
            else:
                entry["state"] = "not_delivered"
                codes.append("not_delivered")
                note("not_delivered", "warning",
                     f"delivery status {status}: nothing was "
                     "delivered to ack")
                escalations.append({
                    "delivery_key": entry["delivery_key"],
                    "recipient_masked": masked,
                    "reason": "not_delivered",
                    "age_seconds": None,
                    "next": "deliver via an injected sender "
                            "elsewhere; the watcher sends "
                            "nothing"})
            entries.append(entry)
            continue
        delivered_at = rec.get("delivered_at")
        age = None
        if isinstance(delivered_at, bool) or not isinstance(
                delivered_at, (int, float)):
            codes.append("clock_evidence_missing")
            note("clock_evidence_missing", "critical",
                 "delivered receipt carries no delivered_at; "
                 "age unprovable, not assumed fresh")
            entry["state"] = "clock_evidence_missing"
            entries.append(entry)
            escalations.append({
                "delivery_key": entry["delivery_key"],
                "recipient_masked": masked,
                "reason": "clock_evidence_missing",
                "age_seconds": None,
                "next": "obtain a clock-stamped delivery "
                        "receipt; do not assume freshness"})
            continue
        age = moment - float(delivered_at)
        entry["age_seconds"] = age
        if age < 0:
            codes.append("future_delivered_at")
            note("future_delivered_at", "critical",
                 "delivered_at is after now; clock evidence "
                 "inconsistent, not overdue-by-arithmetic")
            entry["state"] = "future_timestamp"
            entries.append(entry)
            escalations.append({
                "delivery_key": entry["delivery_key"],
                "recipient_masked": masked,
                "reason": "future_delivered_at",
                "age_seconds": age,
                "next": "reconcile clocks and re-receipt; "
                        "future proof is no proof"})
            continue
        acked = key in ack_by_key
        entry["acknowledged"] = acked
        if key in refused_ack_keys and not acked:
            codes.append("ack_refused")
        if owed and age > rem_sla:
            codes.append("remediation_overdue")
        if acked:
            counts["acked"] += 1
            if owed and age > rem_sla:
                counts["remediation_overdue"] += 1
                entry["state"] = "remediation_overdue"
                note("remediation_overdue", "critical",
                     "acked but remediation still owed past "
                     "the remediation SLA; ack != fix")
                escalations.append({
                    "delivery_key": entry["delivery_key"],
                    "recipient_masked": masked,
                    "reason": "remediation_overdue",
                    "age_seconds": age,
                    "remediation_owed": owed,
                    "next": "remediation receipts owed; "
                            "delivery and ack closed nothing"})
            elif owed:
                entry["state"] = "acked_remediation_owed"
            else:
                entry["state"] = "acked_no_remediation_owed"
        else:
            counts["unacked"] += 1
            if age > ack_sla:
                counts["ack_overdue"] += 1
                entry["state"] = "ack_overdue"
                note("ack_overdue", "critical",
                     "delivered, unacked, past the ack SLA")
                escalations.append({
                    "delivery_key": entry["delivery_key"],
                    "recipient_masked": masked,
                    "reason": "ack_overdue",
                    "age_seconds": age,
                    "remediation_owed": owed,
                    "next": "escalate to the masked recipient "
                            "via an injected sender elsewhere; "
                            "the watcher sends nothing"})
                if owed and age > rem_sla:
                    counts["remediation_overdue"] += 1
                    note("remediation_overdue", "critical",
                         "remediation also past its SLA while "
                         "unacked")
            else:
                entry["state"] = "delivered_unacked_within_sla"
        entries.append(entry)
    critical = [f for f in findings
                if f["severity"] == "critical"]
    verdict_word = ("escalate" if escalations else
                    "attention" if findings or any(
                        e["remediation_owed"] for e in entries)
                    else "clear")
    return _receipt("watch_audit_delivery", {
        "kind": "expansion_audit_delivery_watch",
        "verdict": verdict_word,
        "watched_at": moment,
        "ack_sla_seconds": ack_sla,
        "remediation_sla_seconds": rem_sla,
        "entries": entries,
        "escalations": escalations,
        "escalation_count": len(escalations),
        "findings": findings,
        "finding_count": len(findings),
        "critical_count": len(critical),
        "counts": counts,
        "fixture": fx,
        "fixed": False, "ack_is_fix": False,
        "delivery_is_fix": False, "watch_is_fix": False,
        "escalated": False, "sent": False,
        "delivered_by_watch": False,
        "receipt_only": True,
        "next": "escalations are a plan, not bytes: a sender/"
                "human elsewhere acts; this watch sent and "
                "fixed nothing"})


def verify_audit_watch(receipt: Any = None) -> dict[str, Any]:
    """Recompute a watch receipt hash; claim inflation fails."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be a JSON object")
    if not isinstance(rec, dict) or not rec:
        return _err("bad_input", "watch receipt object required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical = []
    if rec.get("kind") != "expansion_audit_delivery_watch":
        critical.append("not_a_watch_receipt")
    if not _receipt_hash_ok(rec):
        critical.append("receipt_hash_mismatch")
    for flag in ("fixture", "fixed", "ack_is_fix",
                 "delivery_is_fix", "watch_is_fix", "escalated",
                 "sent", "delivered_by_watch", "live", "built",
                 "plan_is_bytes"):
        if type(rec.get(flag)) is not bool:
            critical.append(f"{flag}_not_strict_bool")
    if rec.get("fixed") is True:
        critical.append("watch_claims_fixed")
    if rec.get("watch_is_fix") is True:
        critical.append("watch_claimed_as_fix")
    if rec.get("ack_is_fix") is True:
        critical.append("ack_claimed_as_fix")
    if rec.get("delivery_is_fix") is True:
        critical.append("delivery_claimed_as_fix")
    if rec.get("escalated") is True or rec.get("sent") is True \
            or rec.get("delivered_by_watch") is True:
        critical.append("watch_claims_it_sent_or_escalated")
    if rec.get("live") is True or rec.get("built") is True:
        critical.append("watch_claims_live_or_built")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_nonzero")
    counts = rec.get("counts") or {}
    entries = rec.get("entries")
    if not isinstance(entries, list) or \
            counts.get("accounted") != counts.get("total") or \
            counts.get("accounted") != len(entries or []):
        critical.append("watch_accounting_inconsistent")
    if rec.get("verdict") not in ("clear", "attention",
                                  "escalate"):
        critical.append("watch_verdict_unknown")
    if rec.get("escalation_count") != len(
            rec.get("escalations") or []):
        critical.append("escalation_count_inconsistent")
    return {"ok": True, "action": "verify_audit_watch",
            "valid": not critical, "critical": critical,
            "verdict": rec.get("verdict"),
            "escalation_count": rec.get("escalation_count"),
            "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False,
            "fixed": False, "ack_is_fix": False,
            "delivery_is_fix": False, "watch_is_fix": False,
            "silent_skips": 0}


def ack_audit_watch(watch_receipt: Any = None,
                    acknowledged: Any = None,
                    acknowledged_by: Any = None
                    ) -> dict[str, Any]:
    """Ack a verified watch. Ack is not a fix, ever."""
    ack = _strict_bool(acknowledged, "acknowledged")
    if isinstance(ack, dict):
        return ack
    verdict = verify_audit_watch(watch_receipt)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "ack refused: watch receipt invalid: "
                    + ",".join(verdict["critical"]))
    rec = _parse(watch_receipt, {})
    masked = _mask_recipient(acknowledged_by) \
        if acknowledged_by else "***"
    if isinstance(masked, dict):
        return masked
    escalations = rec.get("escalations") or []
    owed = sorted({code for e in rec.get("entries") or []
                   for code in e.get("remediation_owed") or []})
    return _receipt("ack_audit_watch", {
        "kind": "expansion_audit_delivery_watch_ack",
        "watch_receipt_hash": rec.get("receipt_hash"),
        "verdict": rec.get("verdict"),
        "acknowledged": ack,
        "acknowledged_by_masked": masked,
        "escalations_still_owed": [e.get("reason")
                                   for e in escalations],
        "escalation_count": len(escalations),
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "fixed": False, "ack_is_fix": False,
        "delivery_is_fix": False, "watch_is_fix": False,
        "escalated": False, "sent": False,
        "next": "escalations/remediation still owed; watch "
                "and ack close nothing" if escalations or owed
                else "no escalation owed; ack recorded",
        "receipt_only": True})



# --- Expansion audit-escalation layer (successor on watch): turn a
# --- verified watch receipt's escalation *plan* into bytes only
# --- through an injected sender. The watcher itself sent nothing;
# --- this layer is the sender-owning step, and it is still not a
# --- fix: escalated != fixed, ack != fixed, watch != fixed,
# --- delivery != fixed, fixture != live, plan != bytes. A clear
# --- watch escalates nothing and calls no sender; no sender, a
# --- suppressed duplicate, or a sender that does not strictly
# --- accept means escalated=False on the receipt, named.

def _watch_ack_critical(rec: Any, watch_hash: Any) -> list[str]:
    """Critical codes for one watch-ack receipt, [] if sound."""
    if not isinstance(rec, dict) or not rec:
        return ["watch_ack_not_an_object"]
    critical = []
    if rec.get("kind") != "expansion_audit_delivery_watch_ack":
        critical.append("not_a_watch_ack_receipt")
    if not _receipt_hash_ok(rec):
        critical.append("watch_ack_receipt_hash_mismatch")
    if rec.get("watch_receipt_hash") != watch_hash:
        critical.append("watch_ack_names_a_different_watch")
    for flag in ("acknowledged", "fixed", "ack_is_fix",
                 "delivery_is_fix", "watch_is_fix", "escalated",
                 "sent", "live", "built", "plan_is_bytes"):
        if type(rec.get(flag)) is not bool:
            critical.append(f"watch_ack_{flag}_not_strict_bool")
    if rec.get("fixed") is True:
        critical.append("watch_ack_claims_fixed")
    if rec.get("ack_is_fix") is True or \
            rec.get("watch_is_fix") is True:
        critical.append("watch_ack_claimed_as_fix")
    if rec.get("escalated") is True or rec.get("sent") is True:
        critical.append("watch_ack_claims_it_escalated")
    if rec.get("silent_skips") != 0:
        critical.append("watch_ack_silent_skips_nonzero")
    return critical


def escalate_audit_watch(watch_receipt: Any = None,
                         recipient: Any = None,
                         sender: Any = None,
                         prior_escalations: Any = None,
                         cooldown_seconds: Any = 3600,
                         now: Any = None, fixture: Any = False,
                         watch_ack_receipt: Any = None
                         ) -> dict[str, Any]:
    """Escalate a verified watch plan via the injected sender only.

    The watch receipt is hash-verified before anything is sent; a
    tampered watch, a fixture watch presented as live, or a watch
    ack naming a different watch are refused named. A watch ack
    never cancels the escalation (ack != fix). The raw recipient
    never enters the envelope or receipt -- the sender sees the
    masked label and owns routing. Strict acceptance only:
    ``True``, ``{"accepted": True}``, ``{"escalated": True}`` or
    ``{"delivered": True}``; truthy strings/ints are not bytes.
    Every escalation in the plan is accounted in the envelope
    (accounted == total, silent_skips=0); unmasked recipients
    forged into a plan are withheld as ``***``, never echoed.
    """
    fx = _strict_bool(fixture, "fixture")
    if isinstance(fx, dict):
        return fx
    verdict = verify_audit_watch(watch_receipt)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "escalation refused: watch receipt invalid: "
                    + ",".join(verdict["critical"]))
    rec = _parse(watch_receipt, {})
    if rec.get("fixture") is True and fx is not True:
        return _err("refused",
                    "fixture watch cannot be escalated as live; "
                    "fixture != live")
    if rec.get("fixture") not in (True, False):
        return _err("refused",
                    "watch fixture flag is not a strict boolean")
    masked = _mask_recipient(recipient)
    if isinstance(masked, dict):
        return masked
    watch_acknowledged = None
    if watch_ack_receipt not in (None, ""):
        try:
            wack = _parse(watch_ack_receipt, {})
        except (ValueError, TypeError):
            return _err("bad_input",
                        "watch_ack_receipt must be a JSON object")
        if _secret_scan(wack):
            return _err("refused",
                        "secret-bearing watch ack refused, "
                        "not echoed")
        crit = _watch_ack_critical(wack, rec.get("receipt_hash"))
        if crit:
            return _err("refused",
                        "escalation refused: watch ack invalid: "
                        + ",".join(crit))
        # Recorded, never obeyed as a cancellation: ack != fix.
        watch_acknowledged = wack["acknowledged"]
    cooldown = _cooldown(cooldown_seconds)
    if isinstance(cooldown, dict):
        return cooldown
    moment = _moment(now)
    if isinstance(moment, dict):
        return moment
    priors = _rows(prior_escalations, MAX_PRIOR,
                   "prior_escalations")
    if isinstance(priors, dict):
        return priors
    plan = rec.get("escalations") or []
    if not isinstance(plan, list):
        return _err("refused", "watch escalations is not a list")
    escalations: list[dict[str, Any]] = []
    reasons: dict[str, int] = {}
    for item in plan:
        if not isinstance(item, dict):
            escalations.append({
                "delivery_key": None, "recipient_masked": "***",
                "reason": "escalation_plan_entry_malformed",
                "age_seconds": None, "remediation_owed": []})
            reasons["escalation_plan_entry_malformed"] = \
                reasons.get("escalation_plan_entry_malformed", 0) + 1
            continue
        emasked = item.get("recipient_masked")
        if not isinstance(emasked, str) or "***" not in emasked:
            emasked = "***"  # forged raw value withheld, not echoed
        reason = str(item.get("reason") or "unknown")[:120]
        reasons[reason] = reasons.get(reason, 0) + 1
        owed_i = [str(c)[:120] for c in
                  (item.get("remediation_owed") or [])][:50] \
            if isinstance(item.get("remediation_owed"), list) \
            else []
        age = item.get("age_seconds")
        escalations.append({
            "delivery_key": item.get("delivery_key")
            if isinstance(item.get("delivery_key"), str) else None,
            "recipient_masked": emasked, "reason": reason,
            "age_seconds": age if isinstance(age, (int, float))
            and not isinstance(age, bool) else None,
            "remediation_owed": owed_i})
    owed = sorted({code for e in rec.get("entries") or []
                   if isinstance(e, dict)
                   for code in e.get("remediation_owed") or []})
    escalation_key = _hash({
        "watch_receipt_hash": rec.get("receipt_hash"),
        "recipient_masked": masked,
        "reasons": sorted(reasons),
        "kind": "expansion_audit_escalation"})
    suppressed = None
    for prior in priors:
        if not isinstance(prior, dict):
            return _err("bad_input",
                        "prior_escalations entries must be objects")
        if prior.get("escalation_key") != escalation_key:
            continue
        if type(prior.get("escalated")) is not bool:
            return _err("refused",
                        "prior escalated flag is not a strict "
                        "boolean; dedupe evidence unusable")
        if prior["escalated"] is not True:
            continue
        sent_at = prior.get("escalated_at")
        if moment is None or not isinstance(
                sent_at, (int, float)) or isinstance(sent_at, bool):
            suppressed = "duplicate_without_clock_evidence"
            break
        if 0 <= moment - float(sent_at) < cooldown:
            suppressed = "duplicate_within_cooldown"
            break
    envelope = {"kind": "expansion_audit_escalation_envelope",
                "recipient_masked": masked,
                "escalation_key": escalation_key,
                "watch_receipt_hash": rec.get("receipt_hash"),
                "verdict": rec.get("verdict"),
                "escalations": escalations,
                "escalation_count": len(escalations),
                "remediation_owed": owed,
                "fixture": fx or rec.get("fixture") is True,
                "live": False, "built": False, "fixed": False,
                "ack_is_fix": False, "watch_is_fix": False,
                "delivery_is_fix": False,
                "escalation_is_fix": False,
                "plan_is_bytes": False, "silent_skips": 0}
    envelope["envelope_hash"] = _hash(envelope)
    escalated, sender_error = False, None
    if not escalations:
        # A clear/attention watch with no plan escalates nothing;
        # calling a sender would invent bytes the watch never owed.
        status = "no_escalation_owed"
    elif suppressed:
        status = "suppressed_duplicate"
    elif sender is None:
        status = "sealed_not_escalated_no_sender"
    elif not callable(sender):
        return _err("bad_input", "sender must be callable or None")
    elif fx or rec.get("fixture") is True:
        # Fixture escalation exercises seal/dedupe only; the
        # sender is not called, so fixture can never pose as a
        # live escalation.
        status = "fixture_sealed_not_escalated"
    else:
        try:
            result = sender(envelope)
        except Exception as exc:  # sender failure named, not sent
            result, sender_error = None, type(exc).__name__
        accepted = result is True or (
            isinstance(result, dict) and (
                result.get("accepted") is True
                or result.get("escalated") is True
                or result.get("delivered") is True))
        escalated = bool(accepted)
        status = "escalated_sender_accepted" if escalated else \
            "sender_did_not_accept"
    return _receipt("escalate_audit_watch", {
        "kind": "expansion_audit_escalation",
        "status": status, "escalated": escalated,
        "sent": escalated, "delivered": escalated,
        "sender_error": sender_error,
        "suppressed_reason": suppressed,
        "recipient_masked": masked,
        "watch_receipt_hash": rec.get("receipt_hash"),
        "verdict": rec.get("verdict"),
        "escalation_key": escalation_key,
        "envelope_hash": envelope["envelope_hash"],
        "envelope": envelope,
        "escalation_count": len(escalations),
        "counts": {"total": len(plan),
                   "accounted": len(escalations),
                   "reasons": reasons},
        "watch_acknowledged": watch_acknowledged,
        "escalated_at": moment if escalated else None,
        "cooldown_seconds": cooldown,
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "fixture": fx or rec.get("fixture") is True,
        "fixed": False, "ack_is_fix": False,
        "watch_is_fix": False, "delivery_is_fix": False,
        "escalation_is_fix": False,
        "receipt_only": True,
        "next": "remediation receipts still owed; escalation "
                "is transport, not repair" if owed else
                "escalation recorded; ack/remediation state "
                "unchanged by transport"})


def verify_escalation(receipt: Any = None) -> dict[str, Any]:
    """Recompute an escalation receipt hash; inflation fails."""
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be a JSON object")
    if not isinstance(rec, dict) or not rec:
        return _err("bad_input", "escalation receipt object required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    critical = []
    if rec.get("kind") != "expansion_audit_escalation":
        critical.append("not_an_escalation_receipt")
    if not _receipt_hash_ok(rec):
        critical.append("receipt_hash_mismatch")
    for flag in ("escalated", "sent", "delivered", "fixture",
                 "fixed", "ack_is_fix", "watch_is_fix",
                 "delivery_is_fix", "escalation_is_fix", "live",
                 "built", "plan_is_bytes"):
        if type(rec.get(flag)) is not bool:
            critical.append(f"{flag}_not_strict_bool")
    if rec.get("fixed") is True:
        critical.append("escalation_claims_fixed")
    if rec.get("escalation_is_fix") is True:
        critical.append("escalation_claimed_as_fix")
    if rec.get("ack_is_fix") is True:
        critical.append("ack_claimed_as_fix")
    if rec.get("watch_is_fix") is True:
        critical.append("watch_claimed_as_fix")
    if rec.get("delivery_is_fix") is True:
        critical.append("delivery_claimed_as_fix")
    if rec.get("live") is True or rec.get("built") is True:
        critical.append("escalation_claims_live_or_built")
    if rec.get("fixture") is True and rec.get("escalated") is True:
        critical.append("fixture_claimed_escalated_live")
    if rec.get("escalated") is True and rec.get("status") != \
            "escalated_sender_accepted":
        critical.append("escalated_without_sender_acceptance")
    if rec.get("status") == "no_escalation_owed" and \
            rec.get("escalation_count") not in (0, None):
        critical.append("no_escalation_owed_with_plan_entries")
    if rec.get("escalated") is not rec.get("sent") or \
            rec.get("escalated") is not rec.get("delivered"):
        critical.append("escalated_sent_delivered_disagree")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_nonzero")
    counts = rec.get("counts") or {}
    envelope = rec.get("envelope") or {}
    if counts.get("accounted") != counts.get("total") or \
            counts.get("accounted") != rec.get("escalation_count") \
            or rec.get("escalation_count") != len(
                envelope.get("escalations") or []):
        critical.append("escalation_accounting_inconsistent")
    if not isinstance(rec.get("watch_receipt_hash"), str) or \
            not re.fullmatch(r"[0-9a-f]{64}",
                             rec.get("watch_receipt_hash") or ""):
        critical.append("watch_receipt_hash_missing_or_malformed")
    return {"ok": True, "action": "verify_escalation",
            "valid": not critical, "critical": critical,
            "status": rec.get("status"),
            "escalated": rec.get("escalated") is True,
            "escalation_count": rec.get("escalation_count"),
            "live": False, "fixture": False,
            "plan_is_bytes": False, "built": False,
            "fixed": False, "ack_is_fix": False,
            "watch_is_fix": False, "delivery_is_fix": False,
            "escalation_is_fix": False, "silent_skips": 0}


def ack_escalation(escalation_receipt: Any = None,
                   acknowledged: Any = None,
                   acknowledged_by: Any = None) -> dict[str, Any]:
    """Ack a verified escalation. Ack is not a fix, ever."""
    ack = _strict_bool(acknowledged, "acknowledged")
    if isinstance(ack, dict):
        return ack
    verdict = verify_escalation(escalation_receipt)
    if not verdict.get("ok"):
        return verdict
    if not verdict["valid"]:
        return _err("refused",
                    "ack refused: escalation receipt invalid: "
                    + ",".join(verdict["critical"]))
    rec = _parse(escalation_receipt, {})
    masked = _mask_recipient(acknowledged_by) \
        if acknowledged_by else "***"
    if isinstance(masked, dict):
        return masked
    owed = list(rec.get("remediation_owed") or [])
    reasons = [e.get("reason") for e in
               (rec.get("envelope") or {}).get("escalations") or []
               if isinstance(e, dict)]
    return _receipt("ack_escalation", {
        "kind": "expansion_audit_escalation_ack",
        "escalation_key": rec.get("escalation_key"),
        "watch_receipt_hash": rec.get("watch_receipt_hash"),
        "escalated": rec.get("escalated") is True,
        "acknowledged": ack,
        "acknowledged_by_masked": masked,
        "escalations_still_owed": reasons,
        "escalation_count": rec.get("escalation_count"),
        "fixed": False, "ack_is_fix": False,
        "watch_is_fix": False, "delivery_is_fix": False,
        "escalation_is_fix": False,
        "remediation_owed": owed,
        "remediation_still_owed": bool(owed),
        "next": "remediation receipts owed; escalation and ack "
                "close nothing" if owed else
                "no critical remediation owed; ack recorded",
        "receipt_only": True})


_ACTIONS = ("status", "gap_scan", "departments", "primitives",
            "waves", "plan", "sequence", "risk", "coverage",
            "verify", "audit", "dispatch_audit", "ack_audit",
            "verify_packet", "deliver_audit", "verify_delivery",
            "ack_delivery", "watch_audit_delivery",
            "verify_audit_watch", "ack_audit_watch",
            "escalate_audit_watch", "verify_escalation",
            "ack_escalation")


def expansion_planner(action: str = "status", query: str = "",
                      goal: str = "", domains: Any = None,
                      existing_departments: Any = None,
                      existing_tools: Any = None,
                      candidates: Any = None,
                      departments: Any = None,
                      scenarios: Any = None, tasks: Any = None,
                      risks: Any = None, goals: Any = None,
                      limit: Any = None,
                      receipt: Any = None,
                      recipient: Any = None, sender: Any = None,
                      prior_dispatches: Any = None,
                      cooldown_seconds: Any = 3600,
                      now: Any = None, fixture: Any = False,
                      expected_sha: Any = None,
                      packet: Any = None,
                      acknowledged: Any = None,
                      acknowledged_by: Any = None,
                      prior_deliveries: Any = None,
                      delivery_receipt: Any = None,
                      dispatch_receipt: Any = None,
                      deliveries: Any = None,
                      delivery_acks: Any = None,
                      ack_sla_seconds: Any = 86400,
                      remediation_sla_seconds: Any = 604800,
                      watch_receipt: Any = None,
                      prior_escalations: Any = None,
                      escalation_receipt: Any = None,
                      watch_ack_receipt: Any = None
                      ) -> dict[str, Any]:
    act = (action or "status").strip().lower().replace("-", "_")
    q = (query or "").strip().lower()
    if _secret_scan([goal, query, acknowledged_by]):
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
        elif "escalat" in q and \
                (" ack" in q or "acknowledg" in q):
            act = "ack_escalation"
        elif "escalat" in q and "verify" in q:
            act = "verify_escalation"
        elif "escalat" in q and ("audit" in q or "watch" in q
                                 or "expansion" in q):
            act = "escalate_audit_watch"
        elif "watch" in q and ("audit" in q or "deliver" in q) \
                and (" ack" in q or "acknowledg" in q):
            act = "ack_audit_watch"
        elif "watch" in q and ("audit" in q or "deliver" in q) \
                and "verify" in q:
            act = "verify_audit_watch"
        elif "watch" in q and ("audit" in q or "deliver" in q):
            act = "watch_audit_delivery"
        elif "audit" in q and "deliver" in q and \
                (" ack" in q or "acknowledg" in q):
            act = "ack_delivery"
        elif "audit" in q and "deliver" in q and "verify" in q:
            act = "verify_delivery"
        elif "audit" in q and "deliver" in q:
            act = "deliver_audit"
        elif "audit" in q and (" ack" in q or "acknowledg" in q):
            act = "ack_audit"
        elif "audit" in q and ("dispatch" in q or "send" in q):
            act = "dispatch_audit"
        elif "audit" in q:
            act = "audit"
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
    if act == "audit":
        return audit_plan(receipt, existing_departments,
                          expected_sha, fixture)
    if act == "dispatch_audit":
        return dispatch_audit(
            receipt, recipient, sender, prior_dispatches,
            cooldown_seconds, now, fixture, expected_sha,
            existing_departments)
    if act == "ack_audit":
        return ack_audit(packet, acknowledged, acknowledged_by)
    if act == "verify_packet":
        return verify_audit_packet(packet)
    if act == "deliver_audit":
        return deliver_audit(
            packet, recipient, sender, prior_deliveries,
            cooldown_seconds, now, fixture, dispatch_receipt)
    if act == "verify_delivery":
        return verify_delivery(delivery_receipt)
    if act == "ack_delivery":
        return ack_delivery(delivery_receipt, acknowledged,
                            acknowledged_by)
    if act == "watch_audit_delivery":
        return watch_audit_delivery(
            deliveries, delivery_acks, now, ack_sla_seconds,
            remediation_sla_seconds, fixture)
    if act == "verify_audit_watch":
        return verify_audit_watch(watch_receipt)
    if act == "ack_audit_watch":
        return ack_audit_watch(watch_receipt, acknowledged,
                               acknowledged_by)
    if act == "escalate_audit_watch":
        return escalate_audit_watch(
            watch_receipt, recipient, sender, prior_escalations,
            cooldown_seconds, now, fixture, watch_ack_receipt)
    if act == "verify_escalation":
        return verify_escalation(escalation_receipt)
    if act == "ack_escalation":
        return ack_escalation(escalation_receipt, acknowledged,
                              acknowledged_by)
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
            "sequence, risk, coverage, verify, plus the audit "
            "layer: audit a plan receipt (hash/SHA consistency, "
            "strict booleans, findings named, fixed=False), "
            "dispatch_audit seals a masked packet and sends only "
            "through an injected sender with dedupe/cooldown "
            "(no sender or fixture means sent=False, receipt-"
            "only), ack_audit records acknowledgement which is "
            "never a fix, verify_packet recomputes the seal, plus "
            "the delivery layer: deliver_audit delivers a sealed "
            "packet only through an injected sender (masked, "
            "dedupe/cooldown, strict acceptance, fixture never "
            "delivered live), verify_delivery recomputes the "
            "delivery receipt hash, ack_delivery acks a verified "
            "delivery and is still never a fix, plus the "
            "audit-watch layer over delivery: "
            "watch_audit_delivery hash-verifies a batch of "
            "delivery and ack receipts against a required clock "
            "and ack/remediation SLAs, naming overdue, invalid, "
            "duplicate, orphan-ack, fixture, clock-less and "
            "future-dated entries with silent_skips=0 -- the "
            "watcher has no sender, sends and fixes nothing, "
            "escalations are a plan not bytes; "
            "verify_audit_watch recomputes the watch hash, "
            "ack_audit_watch acks a verified watch and is still "
            "never a fix, plus the audit-escalation layer over "
            "watch: escalate_audit_watch turns a verified watch "
            "plan into bytes only through an injected sender "
            "(masked, dedupe/cooldown, strict acceptance, clear "
            "watch escalates nothing, fixture never live, a "
            "watch ack never cancels), verify_escalation "
            "recomputes the escalation hash, ack_escalation "
            "acks a verified escalation and is still never a "
            "fix."),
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
                      "waves|plan|sequence|risk|coverage|verify|"
                      "audit|dispatch_audit|ack_audit|verify_packet|"
                      "deliver_audit|verify_delivery|ack_delivery|"
                      "watch_audit_delivery|verify_audit_watch|"
                      "ack_audit_watch|escalate_audit_watch|"
                      "verify_escalation|ack_escalation",
            "receipt": "JSON expansion receipt to audit",
            "recipient": "str — masked in every packet/receipt",
            "expected_sha": "str — must prefix receipt_hash",
            "packet": "JSON sealed audit packet",
            "delivery_receipt": "JSON delivery receipt to verify/ack",
            "prior_deliveries": "JSON list [{delivery_key, "
                                "delivered, delivered_at}]",
            "deliveries": "JSON list of delivery receipts to "
                          "watch",
            "delivery_acks": "JSON list of delivery ack "
                             "receipts",
            "now": "epoch seconds (required for watch)",
            "ack_sla_seconds": "int seconds, cap 2592000",
            "remediation_sla_seconds": "int seconds, cap "
                                       "2592000",
            "watch_receipt": "JSON watch receipt to verify/ack/"
                             "escalate",
            "prior_escalations": "JSON list [{escalation_key, "
                                 "escalated, escalated_at}]",
            "escalation_receipt": "JSON escalation receipt to "
                                  "verify/ack",
            "watch_ack_receipt": "JSON watch ack receipt; never "
                                 "cancels escalation",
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
                               risks: str = "", receipt: str = "",
                               recipient: str = "",
                               expected_sha: str = "",
                               packet: str = "",
                               acknowledged: Any = None,
                               acknowledged_by: str = "",
                               prior_deliveries: str = "",
                               delivery_receipt: str = "",
                               dispatch_receipt: str = "",
                               deliveries: str = "",
                               delivery_acks: str = "",
                               now: Any = "",
                               fixture: Any = False,
                               ack_sla_seconds: Any = 86400,
                               remediation_sla_seconds: Any = 604800,
                               watch_receipt: str = "",
                               prior_escalations: str = "",
                               escalation_receipt: str = "",
                               watch_ack_receipt: str = ""
                               ) -> dict[str, Any]:
        # No sender on the registry surface: dispatch_audit,
        # deliver_audit and escalate_audit_watch here seal and
        # receipt only, sent/delivered/escalated False, by
        # construction.
        return expansion_planner(
            action=action, query=query, goal=goal, domains=domains,
            existing_departments=existing_departments,
            existing_tools=existing_tools, candidates=candidates,
            scenarios=scenarios, tasks=tasks, risks=risks,
            receipt=receipt, recipient=recipient,
            expected_sha=expected_sha, packet=packet,
            acknowledged=acknowledged,
            acknowledged_by=acknowledged_by,
            prior_deliveries=prior_deliveries,
            delivery_receipt=delivery_receipt,
            dispatch_receipt=dispatch_receipt,
            deliveries=deliveries,
            delivery_acks=delivery_acks, now=now,
            fixture=fixture, ack_sla_seconds=ack_sla_seconds,
            remediation_sla_seconds=remediation_sla_seconds,
            watch_receipt=watch_receipt,
            prior_escalations=prior_escalations,
            escalation_receipt=escalation_receipt,
            watch_ack_receipt=watch_ack_receipt)
