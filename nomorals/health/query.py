"""Health parity query: one validated composition.

Wave 290. Delegates to the health organ: sleep need/score,
readiness from explicit biometrics (unknown inputs skipped,
never zeroed; no signal is honest ``unknown``, never a
faked score), measurement/note parsing (the note's verbatim
words are never echoed back here — event type and severity
only), sparkline/progress rendering, joint-angle geometry,
training-plan generation, muscle-group lookup, owner caps
(``0`` = unlimited, protective defaults named, DB override
path never echoed), and the department corporation
(specialists, capabilities, sizing, metrics, learning, QA,
doctor, standalone proof). Catalog reads (status/home/
actions/help/specialists/capabilities/catalog/event_types/
muscle_groups) create nothing and answer counts/catalogue
only; caller health content (measurements, notes, sleep/
readiness numbers, plan goal), filters and every write are
POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.health`` (legacy
demo|doctor|health|json verbs preserved) and plain
``health <verb>`` delegation land here; the brain
``health_department`` tool delegates parity verbs here too.
Logging health events, meal/form flows and timeline writes
stay on the service/timeline surfaces — this query parses
and computes over caller-supplied values and stores no
health content.

Honest provenance: sleep/readiness/measurement/parse_note/
sparkline/joint_angle/plan/exercise_groups are stateless
over caller-supplied values (tracking/coaching arithmetic
only, exactly as the organ labels itself). Outcomes land in
the shared department-learning ledger under
``<home>/department_learning/``; the timeline DB under
``<home>/health/`` is only probed (presence/header), never
opened or read here, so no stored health record can leak
through this surface. A missing store reads empty and is
labelled missing — reads never create it. A corrupt
ledger/timeline file is named by scoped ``store``, blocks
writes, and is never emptied or overwritten by this
surface; a symlinked store/home is refused for actions
that touch it. A blank NM_HOME never means the working
directory. ``latency_ms`` 0, sleep ``hours`` 0 (a real,
bad night — scored, not defaulted), readiness score 0,
``workers`` 0 (sized to the work, owner-unlimited width)
and cap ``0`` (unlimited) are real values, never dropped
as falsy; plan ``weeks`` 0 is named bad input, never
clamped silently, and weeks beyond the organ's template
range report requested vs effective. Validation runs
before any store touch; no absolute path, tenant/owner id,
filter text, note text or DB path is echoed, and organ
errors that quote caller input are re-named generically
here.

Controls audit (no moral/artificial limits): nothing
filters what the owner tracks, parses or plans; caps are
owner-set with ``0`` = unlimited and lane width is
owner-set without ceiling. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/corrupt-store refusal, strict types (a
bare string is never a value/point list and is never
char-split, ``"false"`` is never a success verdict or a
number, bool is never a number), and no stored-record
reads on this surface because the timeline belongs to its
owner-scoped service surface.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "event_types",
         "muscle_groups", "department", "health", "metrics",
         "learning", "qa", "store", "doctor", "sizing",
         "limits", "sleep", "readiness", "measurement",
         "parse_note", "sparkline", "joint_angle", "plan",
         "exercise_groups")
WRITES = ("outcome_record", "proof", "command", "dispatch")
HEALTH_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog", "event_types",
             "muscle_groups")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "list": "specialists",
            "caps": "limits", "note": "parse_note",
            "angle": "joint_angle", "groups": "exercise_groups"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "unit", "level", "goal", "equipment", "weeks",
           "score", "width", "hours", "need",
           "recent_avg_hours", "workouts_48h", "debt_nights",
           "sleep_hours", "hrv_ratio", "rhr_delta_bpm",
           "hard_sessions_7d", "values", "points", "success",
           "latency_ms", "workers", "home", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "unit", "level", "goal", "equipment", "tenant_id",
        "owner_id", "actor_id"}
_INTS = ("limit", "offset", "workers", "weeks", "width",
         "workouts_48h", "debt_nights", "hard_sessions_7d")
_FLOATS = ("score", "hours", "need", "recent_avg_hours",
           "sleep_hours", "hrv_ratio", "rhr_delta_bpm",
           "latency_ms")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = ("Health: Devon's tracking/coaching corporation — "
         "timeline, coach, drift, patterns, previsit, "
         "nutrition, form, training, challenges. "
         "'python -m nomorals.health actions' counts, "
         "'python -m nomorals.health sleep --hours 6' "
         "scores a night, 'python -m nomorals.health "
         "measurement --text 120/80' parses a reading. "
         "Logging stays on the service/timeline surfaces.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "db_override",
               "db_path", "last_error"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def health_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "health",
            "error_kind": kind, "error": message,
            "provenance": "health organ", **extra}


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
    """Read-only store census; creates/empties nothing."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    snapshot = ledger_dir / "snapshot.json"
    health_dir = home / "health"
    timeline_db = health_dir / "timeline.db"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "plus health timeline DB under the "
                         "home; the timeline is probed for "
                         "presence/header only and never "
                         "opened or read here",
        "journal_rows": 0, "snapshot_present": False,
        "timeline_present": False,
        "db_override_set": bool(
            (os.environ.get("NM_HEALTH_DB") or "").strip())}
    if any(p.is_symlink() for p in (
            home, ledger_dir, journal, snapshot, health_dir,
            timeline_db)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or snapshot.is_file()
            or timeline_db.is_file()):
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    probe["timeline_present"] = timeline_db.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if timeline_db.is_file():
            with timeline_db.open("rb") as fh:
                if fh.read(16) != b"SQLite format 3\x00":
                    raise ValueError("timeline header")
        if journal.is_file():
            rows = 0
            for line in journal.read_text(
                    encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)
                    rows += 1
            probe["journal_rows"] = rows
    except (OSError, ValueError, UnicodeDecodeError):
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


def _numbers(rows: Any) -> list[float] | None:
    if isinstance(rows, (str, bytes, dict)) \
            or not isinstance(rows, (list, tuple)):
        return None
    out = []
    for value in rows:
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)):
            return None
        out.append(float(value))
    return out


def health_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in HEALTH_QUERY_ACTIONS:
        return _err("bad_input", "unknown health action")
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
    for key in _INTS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _FLOATS:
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
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)
    nums = {key: kw.pop(key, None) for key in
            ("weeks", "score", "width", "hours", "need",
             "recent_avg_hours", "workouts_48h", "debt_nights",
             "sleep_hours", "hrv_ratio", "rhr_delta_bpm",
             "hard_sessions_7d")}
    raw_values = kw.pop("values", None)
    raw_points = kw.pop("points", None)
    for key in ("workouts_48h", "debt_nights",
                "hard_sessions_7d", "width"):
        if nums[key] is not None and nums[key] < 0:
            return _err("bad_input", f"{key} must be at least 0")
    if nums["weeks"] is not None and nums["weeks"] < 1:
        return _err("bad_input",
                    "weeks must be at least 1 (0 is named, "
                    "never defaulted)")
    for key in ("hours", "need", "recent_avg_hours",
                "sleep_hours", "hrv_ratio"):
        if nums[key] is not None and nums[key] < 0:
            return _err("bad_input", f"{key} must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    unit, level = s("unit"), s("level").lower()
    goal, equipment = s("goal"), s("equipment")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/health ", "health "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in HEALTH_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "sleep",
                               "readiness", "measurement",
                               "parse_note", "sparkline",
                               "joint_angle", "plan",
                               "exercise_groups",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities",
                      "event_types", "muscle_groups") and rest:
            act, contains = verb, rest
        elif verb in ("measurement", "parse_note") and rest:
            act, text = verb, rest
        elif verb == "exercise_groups" and rest:
            act, name = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a health command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in HEALTH_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a health action in text")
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
    values = points = None
    if act == "measurement" and not text:
        return _err("bad_input",
                    "measurement needs text (e.g. 120/80)")
    if act == "parse_note" and not text:
        return _err("bad_input", "parse_note needs text")
    if act == "sparkline":
        values = _numbers(raw_values)
        if values is None:
            return _err("bad_input",
                        "sparkline needs values (a list of "
                        "numbers; a bare string is never "
                        "char-split, bool is never a number)")
    if act == "joint_angle":
        if isinstance(raw_points, (str, bytes, dict)) \
                or not isinstance(raw_points, (list, tuple)) \
                or len(raw_points) != 3:
            return _err("bad_input",
                        "joint_angle needs points [[x,y],"
                        "[x,y],[x,y]]")
        points = []
        for row in raw_points:
            vec = _numbers(row)
            if vec is None or len(vec) not in (2, 3):
                return _err("bad_input",
                            "each point must be [x, y] or "
                            "[x, y, z] numbers")
            points.append(tuple(vec + [0.0] * (3 - len(vec))))
    if act == "exercise_groups" and not (name or text):
        return _err("bad_input",
                    "exercise_groups needs name (exercise key)")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "health store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "health store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "health",
            "action": act, "provenance": "health organ"}
    from .department import CAPABILITIES, SPECIALISTS
    specialists = [{"name": key, **spec}
                   for key, spec in SPECIALISTS.items()]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in HEALTH_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.health actions",
                             "python -m nomorals.health sleep "
                             "--hours 6"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = specialists
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "event_types":
        from .timeline import EVENT_TYPES
        items = [{"event_type": kind} for kind in EVENT_TYPES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["event_type"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "muscle_groups":
        from .training import MUSCLE_GROUPS, VOLUME_LANDMARKS
        items = [{"muscle_group": group,
                  "volume_landmark": list(
                      VOLUME_LANDMARKS.get(group, ()))}
                 for group in MUSCLE_GROUPS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["muscle_group"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(HEALTH_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads, no "
                                          "timeline opened"},
                "reply": f"Health: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless work over caller-supplied values.
    if act in ("sleep", "readiness", "measurement",
               "parse_note", "sparkline", "joint_angle",
               "plan", "exercise_groups", "limits"):
        try:
            if act == "sleep":
                from .coach import (progress_bar,
                                    sleep_need,
                                    sleep_score_vs_need)
                need = nums["need"] if nums["need"] is not None \
                    else sleep_need(
                        recent_avg_hours=nums["recent_avg_hours"],
                        workouts_48h=nums["workouts_48h"] or 0,
                        debt_nights=nums["debt_nights"] or 0)
                payload: dict[str, Any] = {"need_hours": need}
                if nums["hours"] is not None:
                    score = sleep_score_vs_need(
                        nums["hours"], need)
                    payload.update(
                        hours=nums["hours"], score=score,
                        bar=progress_bar(
                            score, width=nums["width"] or 12))
                return {**base, "sleep": payload,
                        "reply": "Health sleep: need "
                                 f"{need}h"
                                 + (f", score {payload['score']}"
                                    if "score" in payload
                                    else "") + "."}
            if act == "readiness":
                from .coach import readiness_band_advice
                from .training import BioMetrics, compute_readiness
                info = compute_readiness(BioMetrics(
                    sleep_hours=nums["sleep_hours"],
                    hrv_ratio=nums["hrv_ratio"],
                    rhr_delta_bpm=nums["rhr_delta_bpm"],
                    hard_sessions_7d=(
                        nums["hard_sessions_7d"] or 0)))
                payload = {"score": info.score,
                           "level": info.level,
                           "has_data": bool(info.has_data),
                           "reasons": list(info.reasons),
                           "advice": readiness_band_advice(
                               level or info.level)}
                return {**base, "readiness": payload,
                        "reply": "Health readiness: "
                                 f"{info.level} "
                                 f"({info.score}/100)"
                                 + ("." if info.has_data else
                                    " — no signal, honest "
                                    "unknown, never faked.")}
            if act == "measurement":
                from .timeline import parse_measurement
                rows = parse_measurement(text, unit)
                items = [{"metric": metric, "value": value,
                          "unit": row_unit}
                         for metric, value, row_unit in rows]
                return {**base, **_page(items, limit, offset),
                        "reply": f"Health measurement: "
                                 f"{len(items)} reading(s)"
                                 + ("." if items else
                                    " — nothing measurable "
                                    "parsed, named not "
                                    "invented.")}
            if act == "parse_note":
                from .timeline import parse_health_note
                parsed = parse_health_note(text)
                return {**base,
                        "note": {"event_type":
                                 parsed.get("event_type"),
                                 "severity":
                                 parsed.get("severity")},
                        "reply": "Health parse_note: "
                                 f"{parsed.get('event_type')}"
                                 " (verbatim words never "
                                 "echoed here)."}
            if act == "sparkline":
                from .timeline import sparkline
                return {**base,
                        "sparkline": sparkline(values or []),
                        "count": len(values or []),
                        "reply": "Health sparkline: "
                                 f"{len(values or [])} "
                                 "value(s)."}
            if act == "joint_angle":
                from .form import joint_angle
                angle = joint_angle(*points)
                return {**base, "angle_degrees": angle,
                        "reply": "Health joint_angle: "
                                 + (f"{angle} degrees."
                                    if angle is not None else
                                    "degenerate points, "
                                    "honest null.")}
            if act == "plan":
                from .training import generate_plan
                requested = nums["weeks"] or 12
                plan = generate_plan(
                    goal or "general",
                    equipment or "full", weeks=requested)
                items = [{"slot": slot, "kind": kind}
                         for slot, kind in
                         sorted(plan.schedule.items())]
                return {**base, **_page(items, limit, offset),
                        "plan": {"goal": plan.goal,
                                 "equipment": plan.equipment,
                                 "requested_weeks": requested,
                                 "effective_weeks": plan.weeks,
                                 "blurb": plan.blurb},
                        "reply": "Health plan: "
                                 f"{plan.goal}, "
                                 f"{plan.weeks} week(s)"
                                 + (f" (requested {requested}, "
                                    "template range named)"
                                    if plan.weeks != requested
                                    else "") + "."}
            if act == "exercise_groups":
                from .training import muscle_groups_for
                groups = muscle_groups_for(name or text)
                items = [{"muscle_group": group}
                         for group in groups]
                return {**base, **_page(items, limit, offset),
                        "known": bool(groups),
                        "reply": "Health exercise_groups: "
                                 f"{len(items)} group(s)"
                                 + ("." if groups else
                                    " — unknown exercise "
                                    "key, named.")}
            from .limits import limits_report
            report = _sanitize(limits_report(), home)
            caps = report.get("caps") or []
            return {**base, **_page(caps, limit, offset),
                    "limits": {"form_vision":
                               report.get("form_vision"),
                               "note": report.get("note")},
                    "reply": "Health limits: owner caps, "
                             "0 = unlimited, DB path never "
                             "echoed."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"health organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Health store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "health",
                                "capabilities": list(CAPABILITIES)},
                    "reply": "Health department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Health department health: "
                             f"{payload.get('status', 'unknown')}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Health doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            return {**base,
                    "sizing": {"workers": dept.resolve_workers(
                                   workers),
                               "requested_workers": workers,
                               "owner_override_env":
                                   "NM_HEALTH_WORKERS",
                               "capability_invariant": True},
                    "reply": "Health sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Health learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Health QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_health_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Health standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (isolated temp timeline + "
                             "lanes + QA; no real health "
                             "data)."}
    except OSError:
        return _err("unavailable", "health store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"health organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown health action")


def format_health_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Health: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Health {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("event_type")
                         or item.get("muscle_group")
                         or item.get("metric")
                         or item.get("knob", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Health: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Health {act}: ok"


__all__ = ["GET_READS", "HEALTH_QUERY_ACTIONS", "READS",
           "WRITES", "format_health_query", "health_is_write",
           "health_query"]
