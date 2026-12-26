"""Anticipation parity query: one validated composition.

Wave 265. Delegates to the anticipation department: mechanism /
dimension / counterfactual catalog, curriculum + held-out cases,
guard-claim audit (derived status, stored status never trusted),
health, idle schedule, held-out foresight evaluation, and the
writes — pre-mortem / deploy pre-mortem rehearsal, incident
learning, reference drills, live-guard drills and the proof tick
(fake legs against real guards; ``proven`` still needs the wiring
leg and live proof, never minted here). Catalog reads
(status/home/actions/help/mechanisms/capabilities) create nothing
and answer counts from a read-only proof-store pre-read. Filters,
action text and every write are POST-only at the endpoint and fail
closed without tenant_id + owner_id.

The guard-proof ledger lives at
``<home>/state/anticipation/drill_proofs.json``. It is pre-read
before any department touch (the department's own loader
quarantines unreadable stores): a symlinked home/dir/store is
refused; a corrupt or garbage-typed ledger is named unavailable
and never emptied, quarantined or persisted over (scoped
``store`` still names the damage, read-only). A blank NM_HOME
never means the working directory. Validation runs before any
store/department touch; no path, supplied tenant/owner id, action
text or incident detail is echoed.

Controls audit (no moral/artificial limits): nothing here gates
rehearsal or action — a pre-mortem hold verdict names the specific
unmitigated catastrophic scenario and the owner proceeds as they
choose. Budget 0 = owner-unlimited rehearsal, weight 0 is honoured
as named. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, symlink/corrupt-store
refusal, strict types (a bare string is never char-split,
``"false"`` is never truthy, zero is named never dropped).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "mechanisms",
         "capabilities", "dimensions", "counterfactuals",
         "curriculum", "held_out", "claims", "claim", "store",
         "health", "idle", "evaluate")
WRITES = ("pre_mortem", "deploy", "learn", "drill", "drill_live",
          "tick", "proof", "command")
ANTICIPATION_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "mechanisms",
             "capabilities")
_ALIASES = {"doctor": "health", "demo": "proof",
            "premortem": "pre_mortem", "pre-mortem": "pre_mortem",
            "deploy_pre_mortem": "deploy",
            "learn_incident": "learn", "guard_claims": "claims",
            "drill-tick": "tick", "foresight": "evaluate"}
_FIELDS = {"text", "args", "contains", "mechanism", "mechanisms",
           "guards", "components", "detail", "weight", "budget",
           "seed", "profile", "full", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "contains", "mechanism", "detail",
        "profile", "tenant_id", "owner_id", "actor_id", "root"}
_LISTS = ("mechanisms", "guards", "components")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_PROFILES = ("tiny", "standard", "large")
_HELP = ("Anticipation: Devon rehearses futures before acting. "
         "'anticipation status' counts, 'anticipation claims' "
         "guard proofs, 'anticipation doctor' health, "
         "'anticipation proof' standalone proof.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def anticipation_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "anticipation",
            "error_kind": kind, "error": message,
            "provenance": "anticipation organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only proof-ledger census; creates/empties nothing."""
    probe: dict[str, Any] = {"state": "missing", "proofs": 0,
                             "corrupt_rows": 0}
    store = home / "state" / "anticipation" / "drill_proofs.json"
    if any(c.is_symlink() for c in
           (home, store.parent.parent, store.parent, store)):
        probe["state"] = "symlink"
        return probe
    if not store.is_file():
        return probe
    try:
        data = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        probe.update(state="corrupt", corrupt_rows=1)
        return probe
    proofs = data.get("proofs") if isinstance(data, dict) else None
    if not isinstance(proofs, dict):
        probe.update(state="corrupt", corrupt_rows=1)
        return probe
    for row in proofs.values():
        if not isinstance(row, dict):
            probe["corrupt_rows"] += 1
            continue
        bad = False
        at = row.get("at")
        if at is not None and (isinstance(at, bool)
                               or not isinstance(at, (int, float))
                               or not math.isfinite(float(at))
                               or at < 0):
            bad = True
        if "ladder" in row and not isinstance(row["ladder"], dict):
            bad = True
        if bad:
            probe["corrupt_rows"] += 1
        else:
            probe["proofs"] += 1
    probe["state"] = "corrupt" if probe["corrupt_rows"] else "ready"
    return probe


def _probe_error(probe: dict[str, Any]) -> dict[str, Any] | None:
    if probe["state"] == "symlink":
        return _err("refused",
                    "anticipation proof store must not be a symlink")
    if probe["state"] == "corrupt":
        return _err("unavailable",
                    "anticipation proof store is damaged; refusing "
                    "to empty, quarantine or persist over it "
                    "(store names the damage)")
    return None


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "proof_path", "store", "home",
                       "root", "detail", "description",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization", "quarantined_store"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str) and str(home) in value:
        return value.replace(str(home), "[home]")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _clean_scenarios(rows: list, text: str) -> list:
    """Scenario stories prefix the action text; content never echoes."""
    out = []
    for row in rows:
        row = dict(row)
        story = row.get("story")
        if isinstance(story, str) and text:
            for prefix in (f"deploy {text}", text):
                if story.startswith(prefix):
                    row["story"] = story[len(prefix):] \
                        .lstrip(": ").strip()
                    break
        out.append(row)
    return out


def anticipation_query(action: Any = "status", *,
                       context: Any = None,
                       **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in ANTICIPATION_QUERY_ACTIONS:
        return _err("bad_input", "unknown anticipation action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _LISTS:
        value = kw.get(key)
        if value is not None and (
                not isinstance(value, (list, tuple))
                or any(not isinstance(v, str) or not v.strip()
                       for v in value)):
            return _err("bad_input",
                        f"{key} must be a list of non-empty "
                        "strings (a bare string is never split)")
    if kw.get("full") is not None and not isinstance(kw["full"], bool):
        return _err("bad_input", "full must be a boolean")
    for key in ("limit", "offset", "budget", "seed"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    weight = kw.pop("weight", None)
    if weight is not None and (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(float(weight))
            or float(weight) < 0):
        return _err("bad_input", "weight must be a number at least 0")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    budget = kw.pop("budget", None)
    if budget is not None and budget < 0:
        return _err("bad_input",
                    "budget must be at least 0 (0 = unlimited)")
    seed = kw.pop("seed", None)
    full = kw.pop("full", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains")
    mechanism = s("mechanism")
    profile = s("profile") or "standard"
    detail = kw.pop("detail", None) or ""
    lists = {key: [v.strip() for v in (kw.pop(key, None) or [])]
             for key in _LISTS}
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/anticipation ", "anticipation "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {name: name for name in (
            "status", "home", "help", "actions", "mechanisms",
            "capabilities", "dimensions", "counterfactuals",
            "curriculum", "held_out", "claims", "store",
            "health", "idle", "evaluate", "proof", "tick")}
        simple.update({"doctor": "health", "demo": "proof",
                       "guard_claims": "claims"})
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("pre_mortem", "premortem", "deploy") and rest:
            act = "deploy" if verb == "deploy" else "pre_mortem"
            text = rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an anticipation command")

    # Validate everything before any store/department touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if profile not in _PROFILES:
        return _err("bad_input",
                    "profile must be tiny, standard or large")
    if act in ("pre_mortem", "deploy") and not text:
        return _err("bad_input", f"{act} needs text")
    if act in ("learn", "claim", "drill_live") and not mechanism:
        return _err("bad_input", f"{act} needs mechanism")

    from .curriculum import CURRICULUM, HELD_OUT
    from .drills import DRILL_MECHANISMS
    from .scenarios import COUNTERFACTUALS, DIMENSIONS, MECHANISMS
    known = {m.name for m in MECHANISMS}
    for mech in ([mechanism] if mechanism else []) \
            + lists["mechanisms"]:
        if mech not in known:
            return _err("not_found",
                        "unknown anticipation mechanism")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    problem = _probe_error(probe)
    if problem is not None and act not in ("store",):
        return problem
    if probe["state"] == "symlink":
        return _probe_error(probe)
    base = {"ok": True, "department": "anticipation",
            "action": act, "provenance": "anticipation organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in ANTICIPATION_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.anticipation doctor",
                    "python -m nomorals.anticipation claims",
                    "anticipation proof"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "mechanisms":
        items = [{"mechanism": m.name, "story": m.story,
                  "needs": sorted(m.needs),
                  "breaks": list(m.breaks),
                  "base_likelihood": m.base_likelihood,
                  "impact": m.impact, "mitigation": m.mitigation,
                  "probe": m.probe, "adversarial": m.adversarial,
                  "drillable": m.name in DRILL_MECHANISMS}
                 for m in MECHANISMS]
        if contains:
            needle = contains.lower()
            items = [i for i in items if needle in
                     i["mechanism"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "pre-mortem rehearsal: mechanism x dimension x "
            "counterfactual x composition, unlikely tail kept",
            "deploy pre-mortem with prepared mitigations/probes",
            "red-team curriculum from lived incidents, held-out "
            "foresight scoring",
            "guard drills proven by execution; live-guard claim "
            "ladder, proven never minted without wiring+live",
            "incident learning into priors + world causal model",
            "labelled idle simulation/eval/drill slices, owner "
            "lane never waits",
            "profile-aware sizing, capability identical; budget "
            "0 = owner-unlimited")]
        return {**base, **_page(items, limit, offset),
                "mechanisms": len(MECHANISMS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        return {**base, "stats": {
            "store_state": probe["state"],
            "store_proofs": probe["proofs"],
            "mechanisms": len(MECHANISMS),
            "dimensions": len(DIMENSIONS),
            "counterfactuals": len(COUNTERFACTUALS),
            "curriculum_classes": len(CURRICULUM),
            "held_out_cases": len(HELD_OUT),
            "drillable": len(DRILL_MECHANISMS),
            "budget": "owner-set, 0 = unlimited",
            "profile": "capability identical across profiles; "
                       "slice size adapts",
            "verification": "catalog counts only; claims and "
                            "health are a scoped POST"}}

    prior_nm_home = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import AnticipationDepartment
        dept = AnticipationDepartment()
        eff_budget = None if budget is None else (
            100000 if budget == 0 else budget)
        if act == "dimensions":
            items = [{"dimension": name, "values": list(values)}
                     for name, values in DIMENSIONS.items()]
            return {**base, **_page(items, limit, offset)}
        if act == "counterfactuals":
            items = [{"counterfactual": c} for c in COUNTERFACTUALS]
            return {**base, **_page(items, limit, offset)}
        if act == "curriculum":
            items = [{"class": c.name, "mechanism": c.mechanism,
                      "lived_example": c.lived_example,
                      "generalisation": c.generalisation,
                      "also_teaches": list(c.also_teaches)}
                     for c in CURRICULUM]
            return {**base, **_page(items, limit, offset)}
        if act == "held_out":
            items = [{"mechanism": c.mechanism, "note": c.note}
                     for c in HELD_OUT]
            return {**base, **_page(items, limit, offset),
                    "note": "held-out ground truth; action text "
                            "stays in the organ"}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Proof store: {probe['state']} "
                             f"({probe['proofs']} proof(s), "
                             f"{probe['corrupt_rows']} corrupt "
                             "row(s))."}
        if act == "claims":
            audit = dept.guard_claims()
            rows = [dict(row, mechanism=name) for name, row in
                    audit.pop("claims").items()]
            if contains:
                needle = contains.lower()
                rows = [r for r in rows if needle in
                        r["mechanism"].lower()
                        or needle in str(r.get("status", "")).lower()]
            return {**base, "claims": _sanitize(audit, home),
                    **_page(_sanitize(rows, home), limit, offset),
                    "reply": f"Guard claims: {audit['headline']}"}
        if act == "claim":
            audit = dept.guard_claims()
            row = dict(audit["claims"][mechanism],
                       mechanism=mechanism)
            return {**base, "claim": _sanitize(row, home),
                    "reply": f"{mechanism}: {row['status']}."}
        if act == "health":
            health = dept.health()
            return {**base, "health": _sanitize(health, home),
                    "reply": "Anticipation health: "
                             f"{'ok' if health['ok'] else 'degraded'} "
                             f"({health['drills']['headline']})"}
        if act == "idle":
            items = [{"name": spec.name, "category": spec.category,
                      "label": spec.label,
                      "interval_s": spec.interval_s,
                      "summary": spec.description}
                     for spec in dept.idle_schedule()]
            return {**base, **_page(items, limit, offset)}
        if act == "evaluate":
            result = dept.evaluate(
                budget=40 if eff_budget is None else eff_budget)
            result.pop("per_case_after", None)
            return {**base, "evaluate": _sanitize(result, home),
                    "reply": "Foresight: top10 recall "
                             f"{result['before']['top10_recall']} -> "
                             f"{result['after']['top10_recall']} "
                             "after curriculum."}
        if act == "pre_mortem":
            pm = dept.pre_mortem(
                text, budget=240 if eff_budget is None
                else eff_budget,
                seed=17 if seed is None else seed,
                guards_in_place=lists["guards"])
            data = pm.to_dict()
            scenarios = _clean_scenarios(
                [s.to_dict() for s in pm.scenarios], text)
            for key in ("top_risks", "unlikely_tail"):
                data[key] = _clean_scenarios(data.get(key) or [], text)
            return {**base, "pre_mortem": _sanitize(data, home),
                    **_page(_sanitize(scenarios, home),
                            limit, offset),
                    "reply": f"Pre-mortem: {pm.verdict} — "
                             f"{pm.coverage['scenarios']} scenario(s) "
                             "rehearsed, mitigations prepared."}
        if act == "deploy":
            pm = dept.deploy_pre_mortem(
                text, components=lists["components"],
                budget=320 if eff_budget is None else eff_budget)
            data = pm.to_dict()
            scenarios = _clean_scenarios(
                [s.to_dict() for s in pm.scenarios], text)
            for key in ("top_risks", "unlikely_tail"):
                data[key] = _clean_scenarios(data.get(key) or [], text)
            return {**base, "pre_mortem": _sanitize(data, home),
                    **_page(_sanitize(scenarios, home),
                            limit, offset),
                    "reply": f"Deploy pre-mortem: {pm.verdict} — "
                             f"{pm.coverage['scenarios']} scenario(s) "
                             "rehearsed."}
        if act == "learn":
            prior = dept.learn_incident(
                mechanism,
                weight=0.12 if weight is None else float(weight),
                detail=detail)
            return {**base, "mechanism": mechanism,
                    "prior": prior, "detail_chars": len(detail),
                    "reply": f"Learned {mechanism}: prior "
                             f"{prior:.3f} (rehearsed harder)."}
        if act == "drill":
            report = dept.drill(
                lists["mechanisms"] or None,
                seed=60 if seed is None else seed, profile=profile)
            data = report.to_dict()
            outcomes = data.pop("outcomes", [])
            return {**base, "drill": _sanitize(data, home),
                    **_page(_sanitize(outcomes, home),
                            limit, offset),
                    "reply": f"Drill: {report.verdict} — "
                             f"{len(report.proven_guards)} proven, "
                             f"{len(report.failed_guards)} failed."}
        if act == "drill_live":
            row = dept.drill_wiring().drill_live_one(
                mechanism, seed=61 if seed is None else seed)
            return {**base, "claim": _sanitize(row, home),
                    "reply": f"Live drill {mechanism}: "
                             f"{row['status']} (fake legs; proven "
                             "needs wiring + live proof)."}
        if act == "tick":
            slice_size = {"tiny": 3, "standard": 6,
                          "large": 27}[profile]
            result = dept.drill_wiring().tick(
                seed=61 if seed is None else seed,
                limit=None if lists["mechanisms"] else slice_size,
                mechanisms=lists["mechanisms"] or None).to_dict()
            return {**base, "tick": _sanitize(result, home),
                    "reply": "Drill tick: "
                             f"{len(result['drilled'])} mechanism(s) "
                             "refreshed (fake legs; live proof "
                             "still owed)."}
        if act == "proof":
            result = dept.evaluate(budget=40)
            report = dept.drill(
                None if full else list(DRILL_MECHANISMS)[:3],
                profile="large" if full else profile)
            ok = bool(report.proven_guards) \
                and not report.failed_guards
            return {**base, "proof": {
                        "ok": ok, "full": bool(full),
                        "evaluate": {k: result[k] for k in
                                     ("before", "after",
                                      "top10_delta")},
                        "drill_verdict": report.verdict,
                        "proven_guards": report.proven_guards,
                        "failed_guards": report.failed_guards},
                    "reply": "Standalone proof: "
                             f"{'ok' if ok else 'FAILED'} "
                             f"({'full drill range' if full else 'light'}; "
                             "in-memory, live proof still owed)."}
    except OSError:
        return _err("unavailable",
                    "anticipation store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    "anticipation organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior_nm_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_nm_home
    return _err("bad_input", "unknown anticipation action")


def format_anticipation_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Anticipation: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Anticipation {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("mechanism") or item.get("action")
                         or item.get("capability")
                         or item.get("dimension")
                         or item.get("counterfactual")
                         or item.get("class") or item.get("name")
                         or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Anticipation: store {stats['store_state']} "
                f"({stats['store_proofs']} proof(s)), "
                f"{stats['mechanisms']} mechanisms, "
                f"{stats['drillable']} drillable guards")
    return f"Anticipation {act}: ok"


__all__ = ["ANTICIPATION_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "anticipation_is_write", "anticipation_query",
           "format_anticipation_query"]
