"""Cognition parity query: one validated composition.

Wave 272. Delegates to the cognition organ: department
registry/catalog/health/doctor/QA/metrics/learning, the
trajectory journal + failure clusters/KB, calibration records
and abstention thresholds, thinking plans, lessons, failure-loop
proposals and transferable strategies. Catalog reads (status/
home/actions/help/specialists/capabilities/catalog) create
nothing and answer counts/catalogue only; store content,
filters and every write are POST-only at the endpoint and fail
closed without tenant_id + owner_id. ``python -m
nomorals.cognition`` (legacy demo/doctor/health/json shapes
preserved), ``nm cognition`` (legacy verbs preserved; new verbs
delegate) and the existing ``cognition_department`` brain tool
(reads only) delegate here.

Honest provenance: rows come from the owner's own cognition
tables in the shared database (``context.db``, else
``<home>/data/nomorals.db``). A missing database reads empty and
is labelled missing — reads never create it; writes create it.
A corrupt database file is named by scoped ``store``, blocks
writes, and is never emptied or overwritten by this surface; a
symlinked database/home is refused for actions that touch it.
A blank NM_HOME never means the working directory. Confidence/
latency/cost 0 are real values, never dropped as falsy;
``workers`` 0 = sized to the work (owner-unlimited width).
Validation runs before any store touch; no absolute path,
tenant/owner id or filter text is echoed. Proposal approval
records on the KB and reports the upgrade-queue handoff
honestly — unwired is named, never faked as handed off.

Controls audit (no moral/artificial limits): nothing gates
recording outcomes, noting failures, approving proposals or
reading lessons; abstention thresholds advise routing and never
gate the owner. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/corrupt-store refusal, strict types (a bare string is
never char-split into candidates/tags, ``"false"`` is never a
success verdict, bool is never a confidence).
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "overview", "failures",
         "calibration", "calibration_records", "thresholds",
         "trajectories", "clusters", "trend", "rank", "recommend",
         "thinking", "lessons", "proposals", "strategies",
         "strategy", "department", "health", "metrics",
         "learning", "qa", "store", "doctor")
WRITES = ("trajectory_record", "calibration_record",
          "failure_note", "proposal_approve", "proof", "command",
          "dispatch")
COGNITION_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "abstention": "thresholds", "list": "strategies"}
_FIELDS = {"text", "args", "contains", "query", "name", "id",
           "task", "task_kind", "capability", "model", "model_id",
           "skill_id", "tool", "error", "failure_class",
           "cluster_key", "note", "candidates", "kind",
           "objective", "strategy", "success", "confidence",
           "predicted_confidence", "latency_s", "cost", "ts",
           "index", "workers", "home", "tenant_id", "owner_id",
           "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "id", "task",
        "task_kind", "capability", "model", "model_id", "skill_id",
        "tool", "error", "failure_class", "cluster_key", "note",
        "kind", "objective", "strategy", "tenant_id", "owner_id",
        "actor_id"}
_NUM = {"confidence", "predicted_confidence", "latency_s",
        "cost", "ts"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_SURFACE = {"overview", "failures", "calibration", "thresholds",
            "trajectories", "thinking", "lessons", "proposals"}
_DB_TOUCH = (_SURFACE | {"calibration_records", "clusters",
                         "trend", "rank", "recommend",
                         "strategies", "strategy", "store",
                         "trajectory_record",
                         "calibration_record", "failure_note",
                         "proposal_approve"})
_HELP = ("Cognition: Devon's learning organ — trajectories, "
         "thinking, calibration, failure clusters/KB/lessons, "
         "proposals and strategies, learning from success AND "
         "failure under true labels. 'python -m "
         "nomorals.cognition status' counts, 'nm cognition "
         "failures' triages, 'nm cognition calibration' shows "
         "predicted-vs-actual.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "db_path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def cognition_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "cognition",
            "error_kind": kind, "error": message,
            "provenance": "cognition organ", **extra}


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


def _store_probe(home: Path, context: Any) -> dict[str, Any]:
    """Read-only database census; creates/empties nothing."""
    if context is not None and getattr(context, "db", None) is not None:
        return {"state": "context-db", "present": True,
                "corrupt": False,
                "durable_store": "shared context database "
                                 "cognition tables"}
    db_path = home / "data" / "nomorals.db"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "cognition tables in the shared "
                         "database under the home"}
    if any(p.is_symlink() for p in (home, home / "data", db_path)):
        probe["state"] = "symlink"
        return probe
    if not db_path.is_file():
        return probe
    probe["present"] = True
    try:
        with open(db_path, "rb") as fh:
            header = fh.read(16)
        if header and not header.startswith(b"SQLite format 3"):
            raise ValueError("not a sqlite database")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            conn.execute("PRAGMA quick_check").fetchone()
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def cognition_query(action: Any = "status", *,
                    context: Any = None,
                    **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in COGNITION_QUERY_ACTIONS:
        return _err("bad_input", "unknown cognition action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("success") is not None \
            and not isinstance(kw["success"], bool):
        return _err("bad_input", "success must be a boolean")
    for key in ("limit", "offset", "index", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM & set(kw):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    candidates = kw.pop("candidates", None)
    if candidates is not None:
        if isinstance(candidates, str) or not isinstance(
                candidates, (list, tuple)) or any(
                not isinstance(c, str) or not c.strip()
                for c in candidates):
            return _err("bad_input",
                        "candidates must be a list of names, "
                        "never a bare string")
        candidates = [c.strip() for c in candidates]
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    index = kw.pop("index", None)
    if index is not None and index < 1:
        return _err("bad_input", "index must be at least 1")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    nums = {key: kw.pop(key, None) for key in _NUM}
    confidence = nums["predicted_confidence"]
    if confidence is None:
        confidence = nums["confidence"]
    if confidence is not None and not 0 <= confidence <= 1:
        return _err("bad_input",
                    "confidence must be 0-1 (0 honoured)")
    for key in ("latency_s", "cost"):
        if nums[key] is not None and nums[key] < 0:
            return _err("bad_input", f"{key} must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    fields = {key: s(key) for key in (
        "name", "id", "task", "task_kind", "capability", "model",
        "model_id", "skill_id", "tool", "error", "failure_class",
        "cluster_key", "note", "kind", "objective", "strategy")}
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/cognition ", "cognition "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in COGNITION_QUERY_ACTIONS
                  if n not in ("command", "dispatch")}
        if verb in simple and not rest:
            act = verb
        elif verb == "strategy" and rest:
            act, fields["name"] = verb, rest.split()[0]
        elif verb in ("strategies", "clusters", "lessons") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a cognition command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in COGNITION_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a cognition action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if fields["kind"] and fields["kind"] not in ("model", "skill"):
        return _err("bad_input", "kind must be model|skill")
    if fields["objective"] and fields["objective"] not in (
            "success", "efficiency", "speed"):
        return _err("bad_input",
                    "objective must be success|efficiency|speed")
    if act == "trajectory_record" and not (
            fields["task_kind"] and fields["capability"]
            and success is not None):
        return _err("bad_input",
                    "trajectory_record needs task_kind, "
                    "capability and success")
    if act == "calibration_record" and not (
            (fields["task"] or fields["task_kind"])
            and (fields["model"] or fields["model_id"])
            and confidence is not None and success is not None):
        return _err("bad_input",
                    "calibration_record needs task, model, "
                    "confidence and success")
    if act == "failure_note" and not (
            fields["cluster_key"] and fields["note"]):
        return _err("bad_input",
                    "failure_note needs cluster_key and note")
    if act == "proposal_approve" and not (
            fields["cluster_key"] or index):
        return _err("bad_input",
                    "proposal_approve needs cluster_key or index")
    if act == "strategy" and not fields["name"]:
        return _err("bad_input", "strategy needs a name")
    if act in ("rank", "recommend") and not (
            fields["task_kind"] and candidates):
        return _err("bad_input",
                    f"{act} needs task_kind and candidates")
    if act == "trend" and not fields["task_kind"]:
        return _err("bad_input", "trend needs task_kind")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home, context)
    if act in _DB_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "cognition database must not be a symlink")
    if act in _DB_TOUCH and probe["corrupt"] and act in WRITES:
        return _err("unavailable",
                    "cognition database is damaged; refusing to "
                    "write over corruption or empty/overwrite it "
                    "(store names the damage)")
    base = {"ok": True, "department": "cognition", "action": act,
            "provenance": "cognition organ"}
    from .department import SPECIALISTS, TOOL_SPEC
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in COGNITION_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.cognition status",
                             "python -m nomorals.cognition failures",
                             "nm cognition failures",
                             "nm cognition calibration"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [{"specialist": name, **spec}
                 for name, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": spec["responsibility"],
                  "specialist": name}
                 for name, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset),
                "tool_actions": list(TOOL_SPEC["actions"]),
                "surfaces": ["endpoint", "cli", "nm cognition",
                             "cognition_department tool (reads)"]}
    if act in ("status", "home"):
        return {**base, "stats": {
            "specialists": len(SPECIALISTS),
            "store_state": probe["state"],
            "actions": len(COGNITION_QUERY_ACTIONS),
            "workers": "owner-set, 0 = sized to the work",
            "verification": "catalog counts only; no database "
                            "created on catalog reads"}}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            census = dept.store_census(
                getattr(context, "db", None)) \
                if probe["state"] == "context-db" else {
                    "known": probe["present"],
                    "tables": {}}
            if probe["state"] == "ready":
                db = _open_db(home, context, write=False)
                census = dept.store_census(db)
            return {**base, "store": {**probe, "census": census},
                    "reply": f"Cognition store: {probe['state']}."}
        if act == "department":
            payload = _sanitize(dept.catalog(), home)
            items = [{"specialist": name, **spec} for name, spec
                     in payload["specialists"].items()]
            return {**base, **_page(items, limit, offset),
                    "catalog": payload,
                    "reply": "Cognition department: "
                             f"{len(items)} specialists."}
        if act == "health":
            db = _open_db(home, context, write=False) \
                if probe["state"] in ("ready", "context-db") \
                else None
            payload = _sanitize(dept.cognition_health(db), home)
            return {**base, "health": payload,
                    "reply": "Cognition health: ok, store "
                             f"{probe['state']}."}
        if act == "doctor":
            db = _open_db(home, context, write=False) \
                if probe["state"] in ("ready", "context-db") \
                else None
            payload = _sanitize(dept.doctor(db), home)
            return {**base, "doctor": payload,
                    "reply": "Cognition doctor: "
                             f"{'ok' if payload.get('ok', True) else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Cognition learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Cognition QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Cognition standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (throwaway DB; proof of the organ, "
                             "not of live learning)."}
        # Database-backed actions. Missing DB: reads answer empty
        # from an in-memory store and create nothing on disk.
        write = act in WRITES
        db = _open_db(home, context, write=write)
        if act in _SURFACE:
            from .surfaces import cognition_action
            surface_kw: dict[str, Any] = {
                "limit": limit + offset}
            if fields["task_kind"]:
                surface_kw["task_kind"] = fields["task_kind"]
            if fields["model"] or fields["model_id"]:
                surface_kw["model"] = fields["model"] \
                    or fields["model_id"]
            if fields["capability"]:
                surface_kw["capability"] = fields["capability"]
            if candidates:
                surface_kw["candidates"] = ",".join(candidates)
            if fields["id"]:
                surface_kw["plan_id"] = fields["id"]
            result = cognition_action(
                act, context=context, db=db, **surface_kw)
            if not result.get("ok"):
                return _err("upstream",
                            "cognition surface failed")
            data = _sanitize(result.get("data") or {}, home)
            items = _surface_items(act, data)
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in json.dumps(i).lower()]
            return {**base, **_page(items, limit, offset),
                    "data": data, "store_state": probe["state"],
                    "reply": _sanitize(
                        str(result.get("text") or
                            f"Cognition {act}: ok"), home)}
        from .calibration import CalibrationStore
        from .failure_kb import FailureKB
        from .trajectories import TrajectoryStore
        store = TrajectoryStore(db)
        if act == "clusters":
            items = store.failure_clusters(
                fields["task_kind"] or None,
                limit=limit + offset)
            items = _sanitize(items, home)
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Failure clusters: {len(items)}."}
        if act == "trend":
            trend = store.trend(
                fields["task_kind"], fields["capability"],
                fields["model"] or fields["model_id"])
            return {**base, "trend": _sanitize(trend, home),
                    "reply": f"Trend {fields['task_kind']}: "
                             f"{trend.get('direction', 'unknown')}."}
        if act in ("rank", "recommend"):
            kind = fields["kind"] or "model"
            if act == "rank":
                ranked = store.rank(
                    fields["task_kind"], fields["capability"],
                    candidates, kind=kind,
                    objective=fields["objective"] or "success")
                items = [{"candidate": c, "rank": i + 1}
                         for i, c in enumerate(ranked)]
                return {**base, **_page(items, limit, offset),
                        "rank": ranked,
                        "reply": "Rank: " + ", ".join(ranked)}
            best, details = store.recommend(
                fields["task_kind"], fields["capability"],
                candidates, kind=kind,
                strategy=fields["strategy"] or "mean")
            return {**base, "recommend": _sanitize(
                        {"best": best, **details}, home),
                    "reply": f"Recommend: {best} "
                             "(unknowns keep the 0.5 prior, "
                             "labelled unknown)."}
        if act == "calibration_records":
            calib = CalibrationStore(db)
            records = calib.records(
                fields["task"] or fields["task_kind"] or None,
                fields["model"] or fields["model_id"] or None)
            items = [{"task": r.task, "model": r.model,
                      "predicted": r.predicted,
                      "success": r.success,
                      "created_at": r.created_at}
                     for r in records]
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Calibration records: "
                             f"{len(items)}."}
        if act in ("strategies", "strategy"):
            from .strategies import get_strategy, strategies
            if act == "strategy":
                record = get_strategy(db, fields["name"])
                if record is None:
                    return _err("not_found", "no such strategy")
                return {**base,
                        "strategy_detail": _sanitize(record, home),
                        "reply": f"Strategy {fields['name']}."}
            items = strategies(db, limit=limit + offset)
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in str(i.get("name", "")).lower()]
            items = _sanitize(items, home)
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Strategies: {len(items)}."}
        if act == "trajectory_record":
            store.record(
                task_kind=fields["task_kind"],
                capability=fields["capability"],
                model_id=fields["model_id"] or fields["model"],
                skill_id=fields["skill_id"], tool=fields["tool"],
                success=success, latency_s=nums["latency_s"] or 0.0,
                cost=nums["cost"] or 0.0, error=fields["error"],
                failure_class=fields["failure_class"], sync=True)
            return {**base, "recorded": True,
                    "reply": "Trajectory recorded under its true "
                             "label."}
        if act == "calibration_record":
            calib = CalibrationStore(db)
            record = calib.record(
                fields["task"] or fields["task_kind"],
                fields["model"] or fields["model_id"],
                confidence, success, created_at=nums["ts"])
            return {**base, "recorded": True,
                    "calibration_record": {
                        "task": record.task, "model": record.model,
                        "predicted": record.predicted,
                        "success": record.success},
                    "reply": "Calibration outcome recorded."}
        if act == "failure_note":
            kb = FailureKB(store=store)
            note_id = kb.note(fields["cluster_key"],
                              fields["note"])
            return {**base, "note_id": note_id,
                    "reply": "Failure note filed on the cluster."}
        if act == "proposal_approve":
            from .surfaces import approve_proposal
            result = approve_proposal(
                context, db, cluster_key=fields["cluster_key"],
                index=index or 0)
            if not result.get("ok"):
                kind = "not_found" if "no such" in str(
                    result.get("error", "")) else "refused"
                return _err(kind, str(result.get(
                    "error", "proposal approval refused"))[:200])
            return {**base, "proposal": _sanitize(result, home),
                    "reply": "Proposal approved and recorded; "
                             "handoff "
                             + ("done." if result.get("handed_off")
                                else "named unwired, not faked.")}
    except OSError:
        return _err("unavailable", "cognition database is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"cognition organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown cognition action")


def _open_db(home: Path, context: Any, *, write: bool) -> Any:
    if context is not None and getattr(context, "db", None) is not None:
        return context.db
    from ..storage.db import Database
    db_path = home / "data" / "nomorals.db"
    if not db_path.is_file() and not write:
        return Database(":memory:")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return Database(str(db_path))


def _surface_items(act: str, data: dict[str, Any]) -> list:
    for key in ("triage", "clusters", "plans", "lessons",
                "proposals", "thresholds", "slices"):
        value = data.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            return [{"name": k, **(v if isinstance(v, dict)
                                   else {"value": v})}
                    for k, v in sorted(value.items())]
    return [data] if data else []


def format_cognition_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Cognition: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Cognition {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist") or item.get("name")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("task_kind")
                         or item.get("candidate")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Cognition: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Cognition {act}: ok"


__all__ = ["COGNITION_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "cognition_is_write", "cognition_query",
           "format_cognition_query"]
