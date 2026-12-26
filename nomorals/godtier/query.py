"""Godtier parity query: one validated composition.

Wave 270. Delegates to the godtier organ: the module scorecard
studio (inventory/grading/aggregation/QA/reporting), the
department-contract studio (ten completeness+speed dimensions),
health/metrics/learning/targets, cache census and the standalone
proofs. Catalog reads (status/home/actions/help/specialists/
capabilities) create nothing, scan no tree and answer counts
only; scorecard/department content, filters and every write are
POST-only at the endpoint and fail closed without tenant_id +
owner_id. ``python -m nomorals.godtier``, ``nm godtier`` and the
existing ``godtier_scorecard`` brain tool delegate here (legacy
summary/weakest/package/module/json/departments/health/selftest
shapes preserved there).

Honest provenance: every score is a static proxy, not capability
proof. A module can score 100 and still be wrong; unknown is
labelled unknown (parse errors, untested-by-mapping and absent
learning are named, never reported as none-found). The scorecard
advises and never gates the owner. Workers 0 = every machine
lane (owner-unlimited width, never laundered to 1);
``min_modules`` 0 judges every package; ``min_score``/
``max_score`` 0 are honoured bounds. The scan ``root`` defaults
to the discovered repo; the learning ledger lives at
``<home>/department_learning/`` (``home``/NM_HOME) — corrupt
journal/snapshot lines are named by scoped ``store``, block
builds that would record outcomes over the damage, and are
never emptied, quarantined or overwritten by this surface; a
symlinked ledger/home is refused for the actions that touch it.
A blank NM_HOME never means the working directory. Validation
runs before any scan/store touch; no absolute filesystem path,
supplied tenant/owner id or filter text is echoed (module paths
stay repo-relative).

Controls audit (no moral/artificial limits): nothing gates
scanning, ranking, cache clearing or the proof; lane width,
filters and root are owner choices, capability is identical
across profiles and only sizing adapts. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/corrupt-ledger refusal, strict types (a bare
string is never char-split, ``"false"`` is never truthy, bool
is never an int, zero is named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "summary", "weakest", "strongest",
         "packages", "package", "modules", "module", "classes",
         "layers", "grades", "contract", "departments",
         "department", "work_queue", "json", "health",
         "metrics", "learning", "targets", "stats", "store",
         "cache")
WRITES = ("qa", "proof", "clear_cache", "command", "dispatch")
GODTIER_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"demo": "proof", "doctor": "health",
            "selftest": "proof", "list": "modules",
            "catalog": "modules", "catalogue": "modules",
            "clear-cache": "clear_cache"}
_FIELDS = {"text", "args", "contains", "query", "name", "grade",
           "layer", "workers", "min_modules", "min_score",
           "max_score", "proof_modules", "full", "refresh",
           "include_trivial", "learning_stats", "root", "home",
           "tenant_id", "owner_id", "actor_id", "limit",
           "offset"}
_STR = {"text", "args", "contains", "query", "name", "grade",
        "layer", "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
# Actions that build a card/report and record a learning outcome,
# plus the ledger readers. Catalog reads never touch either.
_BUILD = {"summary", "weakest", "strongest", "packages",
          "package", "modules", "module", "classes", "layers",
          "work_queue", "json", "departments", "department",
          "qa", "proof"}
_LEDGER_TOUCHING = _BUILD | {"health", "learning", "targets",
                             "stats", "store"}
_HELP = ("Godtier: the completeness scorecard studio — every "
         "module/package/department graded on static proxies "
         "(docs, API, typing, error handling, completeness, "
         "size, tests; departments on surface/state/pipeline/"
         "QA/metrics/recovery/learning/docs/standalone/speed). "
         "Scores are a work queue, not capability proof, and "
         "never gate the owner. 'python -m nomorals.godtier "
         "status' counts, 'nm godtier weakest' ranks.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "root",
               "home"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def godtier_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "godtier",
            "error_kind": kind, "error": message,
            "provenance": "godtier organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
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
    """Read-only learning-ledger census; creates/empties nothing."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "journal": False, "snapshot": False,
        "journal_entries": None, "corrupt_lines": 0,
        "snapshot_corrupt": False, "quarantined_files": 0,
        "durable_store": "department_learning journal+snapshot; "
                         "godtier caches are in-process only"}
    if any(c.is_symlink()
           for c in (home, ledger_dir, journal, snapshot)):
        probe["state"] = "symlink"
        return probe
    try:
        probe["quarantined_files"] = len(
            list(ledger_dir.glob("*.corrupt-*"))) \
            if ledger_dir.is_dir() else 0
    except OSError:
        probe["quarantined_files"] = 0
    corrupt = 0
    if snapshot.is_file():
        probe["snapshot"] = True
        try:
            payload = json.loads(
                snapshot.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("snapshot not an object")
        except (OSError, UnicodeDecodeError, ValueError):
            probe["snapshot_corrupt"] = True
            corrupt += 1
    if journal.is_file():
        probe["journal"] = True
        entries = 0
        try:
            lines = journal.read_text(
                encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            lines = []
            corrupt += 1
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("event not an object")
                entries += 1
            except ValueError:
                corrupt += 1
        probe["journal_entries"] = entries
    probe["corrupt_lines"] = corrupt
    if corrupt:
        probe["state"] = "corrupt"
    elif probe["journal"] or probe["snapshot"]:
        probe["state"] = "ready"
    return probe


def _sanitize(value: Any, *roots: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, *roots)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, *roots) for item in value]
    if isinstance(value, str):
        for root in roots:
            if str(root) and str(root) in value:
                value = value.replace(str(root), "[root]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def godtier_query(action: Any = "status", *,
                  context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in GODTIER_QUERY_ACTIONS:
        return _err("bad_input", "unknown godtier action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("full", "refresh", "include_trivial",
                "learning_stats"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "workers", "min_modules",
                "proof_modules"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("min_score", "max_score"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 "
                    "(0 = every machine lane)")
    min_modules = kw.pop("min_modules", None)
    if min_modules is not None and min_modules < 0:
        return _err("bad_input",
                    "min_modules must be at least 0 "
                    "(0 judges every package)")
    proof_modules = kw.pop("proof_modules", None)
    if proof_modules is not None and proof_modules < 1:
        return _err("bad_input", "proof_modules must be at least 1")
    min_score = kw.pop("min_score", None)
    max_score = kw.pop("max_score", None)
    for label, val in (("min_score", min_score),
                       ("max_score", max_score)):
        if val is not None and not 0 <= val <= 100:
            return _err("bad_input",
                        f"{label} must be 0-100 (0 honoured)")
    if min_score is not None and max_score is not None \
            and min_score > max_score:
        return _err("bad_input", "min_score exceeds max_score")
    full = kw.pop("full", None)
    refresh = kw.pop("refresh", None)
    include_trivial = kw.pop("include_trivial", None)
    learning_stats_flag = kw.pop("learning_stats", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name = s("name")
    grade = s("grade")
    layer = s("layer")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root_in = kw.pop("root", None)
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/godtier ", "godtier ", "/gt ", "gt "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n: n for n in GODTIER_QUERY_ACTIONS
                  if n not in ("command", "dispatch")}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("package", "module", "department") and rest:
            act, name = verb, rest.split()[0]
        elif verb in ("modules", "packages", "departments",
                      "weakest") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a godtier command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in GODTIER_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a godtier action in text")
        act = inner

    # Validate everything before any scan/store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act in ("package", "module", "department") and not name:
        return _err("bad_input", f"{act} needs a name")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    if root_in is not None:
        if not isinstance(root_in, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root_in).strip():
            return _err("bad_input", "root must not be blank")
        root = Path(str(root_in).strip()).expanduser()
    else:
        from .records import default_root
        root = default_root()
    probe = _store_probe(home)
    if act in _LEDGER_TOUCHING and probe["state"] == "symlink":
        return _err("refused",
                    "godtier learning ledger must not be a symlink")
    if act in _BUILD and probe["state"] == "corrupt":
        return _err("unavailable",
                    "godtier learning ledger is damaged; "
                    "refusing to record over corruption or "
                    "empty/overwrite it (store names the damage)")
    base = {"ok": True, "department": "godtier", "action": act,
            "provenance": "godtier organ",
            "disclaimer": "scores are static proxies, not "
                          "capability proof; unknown is "
                          "labelled unknown"}
    from .grading import SPECIALISTS
    from .records import COMPONENT_MAX
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in GODTIER_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.godtier status",
                             "python -m nomorals.godtier "
                             "weakest --limit 5",
                             "nm godtier weakest",
                             "nm godtier departments"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [{"specialist": spec.component,
                  "component": spec.component,
                  "max_score": COMPONENT_MAX[spec.component],
                  "mandate": spec.mandate}
                 for spec in SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "module scorecard by AST inspection only — target "
            "code is never imported; seven specialists, "
            "deterministic serial/parallel/incremental results",
            "package/layer rollups, weakest/strongest rankings "
            "and a ranked work queue with next actions",
            "department-contract grading: ten completeness+"
            "speed dimensions, speed never bought by cutting "
            "capability or designing to the weakest profile",
            "QA audits the studio's own proxies before "
            "anything ships; failure is reported, never hidden",
            "health/metrics/cache/learning with true labels; "
            "absent learning is unknown, not none",
            "standalone proof on a synthetic tree: serial == "
            "parallel == incremental, strong beats stub",
            "advisory only: scores never gate the owner and "
            "are never capability proof")]
        return {**base, **_page(items, limit, offset),
                "surfaces": ["endpoint", "cli", "nm godtier",
                             "godtier_scorecard tool"]}
    if act in ("status", "home"):
        from .contract import CONTRACT
        return {**base, "stats": {
            "specialists": len(SPECIALISTS),
            "components": len(COMPONENT_MAX),
            "contract_dimensions": len(CONTRACT),
            "store_state": probe["state"],
            "ledger_corrupt_lines": probe["corrupt_lines"],
            "actions": len(GODTIER_QUERY_ACTIONS),
            "scores": "static proxies, not capability proof",
            "workers": "owner-set, 0 = every machine lane",
            "verification": "catalog counts only; no scan or "
                            "ledger write on catalog reads"}}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import dept_studio, studio
        if act == "store":
            return {**base, "store": probe,
                    "cache": _sanitize(
                        {"scorecard": studio.cache_stats(),
                         "departments": dept_studio.metrics()},
                        home, root),
                    "reply": f"Godtier store: {probe['state']} "
                             f"({probe['corrupt_lines']} corrupt "
                             "line(s)); caches are in-process."}
        if act == "cache":
            return {**base, "cache": _sanitize(
                {"scorecard": studio.cache_stats(),
                 "departments": dept_studio.metrics()},
                home, root),
                "reply": "Godtier caches: in-process only."}
        if act == "clear_cache":
            cleared = {"scorecard": studio.clear_caches(),
                       "departments": dept_studio.clear_caches()}
            return {**base, "cache": _sanitize(cleared, home,
                                               root),
                    "cleared": True,
                    "reply": "Godtier caches cleared; next "
                             "build re-parses."}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                {"scorecard": studio.metrics(),
                 "departments": dept_studio.metrics()},
                home, root)}
        if act in ("health", "learning", "targets", "stats"):
            learning = _sanitize(studio.learning_stats(), home,
                                 root)
            if act == "learning":
                return {**base, "learning": learning,
                        "reply": "Godtier learning: "
                                 + ("known." if learning.get(
                                     "stats") is not None
                                    else "unknown, labelled "
                                         "unknown.")}
            if act == "targets":
                items = learning.get("evolution_targets") or []
                if contains:
                    needle = contains.lower()
                    items = [i for i in items
                             if needle in json.dumps(i).lower()]
                return {**base, **_page(items, limit, offset),
                        "reply": f"Evolution targets: "
                                 f"{len(items)}."}
            health = _sanitize(studio.health(), home, root)
            dept_health = _sanitize(dept_studio.health(), home,
                                    root)
            if act == "stats":
                return {**base, "stats": {
                            "specialists": len(SPECIALISTS),
                            "store_state": probe["state"],
                            "ledger_corrupt_lines":
                                probe["corrupt_lines"],
                            "health_ok": health.get("ok"),
                            "departments_health_ok":
                                dept_health.get("ok")},
                        "metrics": _sanitize(
                            {"scorecard": studio.metrics(),
                             "departments":
                                 dept_studio.metrics()},
                            home, root)}
            return {**base, "health": health,
                    "departments_health": dept_health,
                    "reply": "Godtier health: "
                             f"{'ok' if health.get('ok') else 'FAILED'}"
                             f", ledger {probe['state']} "
                             "(scores are proxies, not proof)."}
        if act == "grades":
            items = [
                {"grade": "god-tier", "min_score": 90.0},
                {"grade": "strong", "min_score": 80.0},
                {"grade": "solid", "min_score": 65.0},
                {"grade": "thin", "min_score": 50.0},
                {"grade": "stub-risk", "min_score": 0.0}]
            return {**base, **_page(items, limit, offset),
                    "reply": "Grade bands: proxies, not proof."}
        if act == "contract":
            from .contract import CONTRACT
            items = [{"dimension": dim, "max_score": spec[0],
                      "mandate": spec[1],
                      "next_action": spec[2]}
                     for dim, spec in CONTRACT.items()]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["dimension"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Department contract: "
                             f"{len(items)} dimension(s), "
                             "completeness and speed together."}
        if act in ("departments", "department"):
            from .departments import (build_departments,
                                      render_department,
                                      render_departments)
            live_stats = None
            if learning_stats_flag:
                from ..core.department_learning import (
                    all_department_stats)
                live_stats = {row["department"]: row
                              for row in all_department_stats()}
            report = build_departments(
                root, learning_stats=live_stats,
                workers=workers)
            if act == "department":
                dept = report.find(name)
                if dept is None:
                    return _err("not_found",
                                "no such department")
                detail = _sanitize(dept.to_dict(), home, root)
                items = [detail["dimensions"][key]
                         for key in sorted(detail["dimensions"])]
                return {**base, **_page(items, limit, offset),
                        "department_detail": detail,
                        "text": _sanitize(
                            render_department(report, name),
                            home, root),
                        "reply": f"Department {dept.department}: "
                                 f"{dept.score} [{dept.grade}] "
                                 "(proxy, not proof)."}
            payload = _sanitize(report.to_dict(
                max(limit + offset, 1)), home, root)
            items = payload["departments"]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["department"].lower()]
            return {**base, **_page(items, limit, offset),
                    "departments_report": payload,
                    "totals": payload["totals"],
                    "work_queue": payload["work_queue"][:limit],
                    "qa": payload["qa"],
                    "text": _sanitize(
                        render_departments(report, limit),
                        home, root),
                    "reply": f"Departments: "
                             f"{payload['totals']['departments']} "
                             "graded (proxies, not proof)."}
        if act == "proof":
            proof = studio.self_proof(
                modules=160 if proof_modules is None
                else proof_modules)
            return {**base, "proof": _sanitize(proof, home,
                                               root),
                    "reply": "Godtier standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(serial == parallel == "
                             "incremental; a proof of the "
                             "studio, not of capability)."}
        # Scorecard-building actions.
        from .reporting import (render_module, render_package,
                                render_summary, render_weakest)
        card = studio.build_scorecard(
            root, use_cache=not bool(refresh), workers=workers)
        summary = _sanitize(card.summary_dict(
            max(limit + offset, 1)), home, root)
        if act == "summary":
            items = summary["work_queue"]
            return {**base, **_page(items, limit, offset),
                    "scorecard": summary,
                    "totals": summary["totals"],
                    "grades": summary["grades"],
                    "layers": summary["layers"],
                    "text": _sanitize(
                        render_summary(card, limit), home, root),
                    "reply": f"Godtier summary: "
                             f"{summary['totals']['modules']} "
                             "modules, line-weighted proxy "
                             f"{summary['totals']['score_line_weighted']}"
                             " (not capability proof; "
                             f"{summary['totals']['parse_errors']} "
                             "parse error(s) unknown)."}
        if act == "json":
            payload = _sanitize(
                card.to_dict(max(limit + offset, 1)) if full
                else card.summary_dict(max(limit + offset, 1)),
                home, root)
            return {**base, "scorecard": payload,
                    "reply": "Godtier scorecard JSON "
                             "(proxies, not proof)."}
        if act in ("weakest", "strongest", "modules",
                   "work_queue"):
            if act == "strongest":
                pool = card.strongest_modules(
                    len(card.modules) or 1)
            elif act == "modules":
                pool = sorted(card.modules,
                              key=lambda m: (m.score, m.module))
                if not include_trivial:
                    pool = [m for m in pool
                            if m.kind != "trivial"]
            else:
                pool = card.weakest_modules(
                    len(card.modules) or 1,
                    include_trivial=bool(include_trivial))
            items = [m.to_dict() for m in pool]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["module"].lower()]
            if grade:
                items = [i for i in items
                         if i["grade"] == grade]
            if layer:
                items = [i for i in items
                         if i["layer"] == layer]
            if min_score is not None:
                items = [i for i in items
                         if i["score"] >= min_score]
            if max_score is not None:
                items = [i for i in items
                         if i["score"] <= max_score]
            items = _sanitize(items, home, root)
            out = {**base, **_page(items, limit, offset),
                   "reply": f"Godtier {act}: {len(items)} "
                            "module(s) (proxies, not proof)."}
            if act == "weakest":
                out["weakest"] = items[offset:offset + limit]
                out["text"] = _sanitize(
                    render_weakest(card, limit,
                                   bool(include_trivial)),
                    home, root)
            if act == "work_queue":
                queue = []
                for rank, item in enumerate(
                        items[offset:offset + limit]):
                    queue.append({
                        "rank": offset + rank + 1,
                        "module": item["module"],
                        "path": item["path"],
                        "package": item["package"],
                        "layer": item["layer"],
                        "score": item["score"],
                        "grade": item["grade"],
                        "priority": round(
                            100.0 - item["score"], 2),
                        "lines": item["lines"],
                        "tested": item["tested"],
                        "flags": item["flags"],
                        "next_actions": item["next_actions"]})
                out["work_queue"] = queue
            return out
        if act == "packages":
            pool = card.weakest_packages(
                len(card.packages) or 1,
                min_modules=5 if min_modules is None
                else min_modules)
            items = [p.to_dict() for p in pool]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["package"].lower()]
            items = _sanitize(items, home, root)
            return {**base, **_page(items, limit, offset),
                    "reply": f"Godtier packages: {len(items)} "
                             "package(s) weakest first "
                             "(proxies, not proof)."}
        if act == "package":
            pkg = card.find_package(name)
            if pkg is None:
                return _err("not_found", "no such package")
            members = [m.to_dict() for m in sorted(
                (m for m in card.modules
                 if m.package == pkg.package
                 or m.module.startswith(pkg.package + ".")),
                key=lambda m: (m.score, m.module))]
            members = _sanitize(members, home, root)
            return {**base, **_page(members, limit, offset),
                    "package_detail": _sanitize(pkg.to_dict(),
                                                home, root),
                    "text": _sanitize(
                        render_package(card, name, limit),
                        home, root),
                    "reply": f"Package {pkg.package}: "
                             f"{pkg.score} [{pkg.grade}] "
                             "(proxy, not proof)."}
        if act == "module":
            mod = card.find_module(name)
            if mod is None:
                return _err("not_found", "no such module")
            detail = _sanitize(mod.to_dict(), home, root)
            items = [{"component": key, "score": value,
                      "max_score": COMPONENT_MAX[key]}
                     for key, value in
                     sorted(detail["components"].items())]
            return {**base, **_page(items, limit, offset),
                    "module_detail": detail,
                    "text": _sanitize(
                        render_module(card, name), home, root),
                    "reply": f"Module {mod.module}: "
                             f"{mod.score} [{mod.grade}] "
                             "(proxy, not proof)."}
        if act == "classes":
            items = [c.to_dict() for c in card.classes]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["qualname"].lower()
                         or needle in i["module"].lower()]
            items = _sanitize(items, home, root)
            return {**base, **_page(items, limit, offset),
                    "reply": f"Godtier classes: {len(items)} "
                             "class(es) inventoried."}
        if act == "layers":
            items = [{"layer": key, **value}
                     for key, value in
                     sorted(summary["layers"].items())]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["layer"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Godtier layers: {len(items)} "
                             "layer(s) (proxies, not proof)."}
        if act == "qa":
            qa = _sanitize((card.studio or {}).get("qa") or {},
                           home, root)
            checks = qa.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa_ok": bool(qa.get("ok")),
                    "qa": qa,
                    "reply": f"Godtier QA: "
                             f"{'ok' if qa.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks on the "
                             "proxies themselves)."}
    except FileNotFoundError:
        return _err("not_found",
                    "godtier scan root is not a directory")
    except OSError:
        return _err("unavailable",
                    "godtier learning ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"godtier organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown godtier action")


def format_godtier_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Godtier: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Godtier {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("module")
                         or item.get("package")
                         or item.get("department")
                         or item.get("specialist")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("dimension")
                         or item.get("layer")
                         or item.get("grade")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Godtier: {stats['specialists']} specialists, "
                f"{stats['contract_dimensions']} contract "
                f"dimensions, ledger store {stats['store_state']}")
    return f"Godtier {act}: ok"


__all__ = ["GET_READS", "GODTIER_QUERY_ACTIONS", "READS",
           "WRITES", "format_godtier_query", "godtier_is_write",
           "godtier_query"]
