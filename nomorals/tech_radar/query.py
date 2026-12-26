"""Tech-radar parity query: one validated composition.

Wave 266. Delegates to the tech_radar department: department /
producer / watchlist catalog, stale-assumption registry + audit,
durable ledger signals/events, health, idle schedule, capability
-ladder inputs, and the writes — signal ingest+evaluate, local
code-side producer scan (no network), assumption register/retire,
be-first mission start, standalone proof. Live fetchers stay
opt-in code-surface (injected transport, owner-enabled watchlist);
nothing here fetches. Catalog reads
(status/home/actions/help/departments/capabilities) create nothing
and answer counts from a read-only ledger pre-read. Filters,
signal/statement/goal text and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id.

The durable ledger lives at
``<home>/state/tech_radar/ledger.jsonl`` (ladder inputs beside it).
It is pre-read before any department touch (the organ's own loader
skips torn lines): a symlinked home/dir/store is refused; a
corrupt or garbage-typed ledger/inputs file is named unavailable
and never emptied, skipped-over or persisted over (scoped
``store`` still names the damage, read-only). Registered/retired
assumptions and seen signals/evaluations replay from the ledger,
so state survives across calls. A blank NM_HOME never means the
working directory. Validation runs before any store/department
touch; no path, supplied tenant/owner id, summary, statement or
goal text is echoed.

Controls audit (no moral/artificial limits): nothing gates
ingest, scanning, missions or adoption here; owner override of
eval gates stays the owner's code-surface call and is recorded,
never hidden. Producer budget 0 = owner-unlimited. What remains
is owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict types
(a bare string is never char-split, ``"false"`` is never truthy,
zero is named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "departments",
         "capabilities", "assumptions", "audit", "producers",
         "watchlist", "signals", "events", "store", "health",
         "idle", "ladder", "deadlines")
WRITES = ("ingest", "scan_local", "register_assumption",
          "retire_assumption", "mission", "proof", "command")
TECH_RADAR_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "departments",
             "capabilities")
_ALIASES = {"doctor": "health", "demo": "proof",
            "scan": "scan_local", "producers_run": "scan_local",
            "register": "register_assumption",
            "retire": "retire_assumption",
            "be_first": "mission", "start_mission": "mission",
            "ladder_inputs": "ladder"}
_FIELDS = {"text", "args", "contains", "name", "kind", "summary",
           "department", "departments", "capabilities",
           "maturity", "trust", "cost", "breaking", "budget",
           "assumption_id", "full", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "contains", "name", "kind", "summary",
        "department", "maturity", "assumption_id", "tenant_id",
        "owner_id", "actor_id", "root"}
_LISTS = ("departments", "capabilities")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_HELP = ("Tech radar: Devon watches technology move and adopts "
         "what clears the bar. 'tech radar status' counts, "
         "'tech radar assumptions' stale-assumption registry, "
         "'tech radar doctor' health, 'tech radar proof' "
         "standalone proof.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def tech_radar_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "tech_radar",
            "error_kind": kind, "error": message,
            "provenance": "tech_radar organ", **extra}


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
    """Read-only ledger census; creates/empties nothing."""
    probe: dict[str, Any] = {"state": "missing", "events": 0,
                             "signals": 0, "corrupt_rows": 0,
                             "types": {}}
    state_dir = home / "state" / "tech_radar"
    store = state_dir / "ledger.jsonl"
    inputs = state_dir / "inputs.json"
    if any(c.is_symlink() for c in
           (home, state_dir.parent, state_dir, store, inputs)):
        probe["state"] = "symlink"
        return probe
    if inputs.is_file():
        try:
            data = json.loads(inputs.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("inputs wrong shape")
        except (OSError, UnicodeDecodeError, ValueError):
            probe.update(state="corrupt", corrupt_rows=1)
            return probe
    if not store.is_file():
        probe["state"] = "ready" if inputs.is_file() else "missing"
        return probe
    try:
        lines = store.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        probe.update(state="corrupt", corrupt_rows=1)
        return probe
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            probe["corrupt_rows"] += 1
            continue
        seq = event.get("seq") if isinstance(event, dict) else None
        if not isinstance(event, dict) \
                or isinstance(seq, bool) \
                or not isinstance(seq, int) or seq < 0 \
                or not isinstance(event.get("type"), str) \
                or not isinstance(event.get("payload"), dict):
            probe["corrupt_rows"] += 1
            continue
        probe["events"] += 1
        probe["types"][event["type"]] = \
            probe["types"].get(event["type"], 0) + 1
        if event["type"] == "signal_seen":
            probe["signals"] += 1
    probe["state"] = "corrupt" if probe["corrupt_rows"] else "ready"
    return probe


def _probe_error(probe: dict[str, Any]) -> dict[str, Any] | None:
    if probe["state"] == "symlink":
        return _err("refused",
                    "tech_radar ledger must not be a symlink")
    if probe["state"] == "corrupt":
        return _err("unavailable",
                    "tech_radar ledger is damaged; refusing to "
                    "empty, skip or persist over it (store names "
                    "the damage)")
    return None


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "state_dir", "store", "home",
                       "root", "summary", "statement", "goal",
                       "invented_route", "url", "evidence", "raw",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization"):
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


def _department(home: Path, *, durable: bool) -> Any:
    """Department bound to the durable ledger when writing or when
    it already exists; replay registered assumptions + signals."""
    from . import TechRadarDepartment
    from .models import Evaluation, Signal, Verdict
    from .radar import TechRadar
    ledger = home / "state" / "tech_radar" / "ledger.jsonl"
    radar = TechRadar(ledger_path=ledger) if durable \
        or ledger.is_file() else TechRadar()
    for event in list(radar.ledger.events()):
        payload = event.get("payload") or {}
        kind = event.get("type")
        try:
            if kind == "assumption_registered" and payload.get("id"):
                if radar.assumptions.get(payload["id"]) is None:
                    radar.assumptions.register(
                        str(payload.get("statement") or ""),
                        id=payload["id"],
                        recorded_at=payload.get("recorded_at")
                        or radar._clock())
            elif kind == "assumption_retired" and payload.get("id"):
                if radar.assumptions.get(payload["id"]) is not None:
                    radar.assumptions.retire(payload["id"])
            elif kind == "signal_seen" and payload.get("name"):
                clean = {k: v for k, v in payload.items()
                         if k not in ("id", "dedupe_key", "raw")}
                signal = Signal.from_dict(clean)
                radar.signals[signal.id] = signal
                radar._seen.add(signal.dedupe_key)
            elif kind == "evaluation" and payload.get("signal_id"):
                radar.evaluations[payload["signal_id"]] = Evaluation(
                    signal_id=payload["signal_id"],
                    department_scores=dict(
                        payload.get("department_scores") or {}),
                    relevance=float(payload.get("relevance") or 0.0),
                    novelty=float(payload.get("novelty") or 0.0),
                    risk=float(payload.get("risk") or 0.0),
                    opportunity=float(
                        payload.get("opportunity") or 0.0),
                    verdict=Verdict(str(payload.get("verdict")
                                        or "watch")),
                    reasons=tuple(payload.get("reasons") or ()),
                    best_department=str(
                        payload.get("best_department") or ""),
                    evaluated_at=float(
                        payload.get("evaluated_at") or 0.0))
        except (TypeError, ValueError):
            continue  # probe already gated garbage rows
    return TechRadarDepartment(radar)


def tech_radar_query(action: Any = "status", *,
                     context: Any = None,
                     **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TECH_RADAR_QUERY_ACTIONS:
        return _err("bad_input", "unknown tech_radar action")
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
    for key in ("full", "breaking"):
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "budget"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    numbers: dict[str, float | None] = {}
    for key in ("trust", "cost"):
        value = kw.pop(key, None)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or float(value) < 0):
            return _err("bad_input",
                        f"{key} must be a number at least 0")
        numbers[key] = None if value is None else float(value)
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
    full = kw.pop("full", None)
    breaking = kw.pop("breaking", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains")
    name = s("name")
    kind = s("kind").lower()
    summary = kw.pop("summary", None) or ""
    department = s("department")
    maturity = s("maturity").lower()
    assumption_id = s("assumption_id")
    lists = {key: [v.strip() for v in (kw.pop(key, None) or [])]
             for key in _LISTS}
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/tech-radar ", "tech-radar ",
                       "/tech_radar ", "tech_radar ", "tech radar "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {n: n for n in (
            "status", "home", "help", "actions", "departments",
            "capabilities", "assumptions", "audit", "producers",
            "watchlist", "signals", "events", "store", "health",
            "idle", "ladder", "proof", "scan_local", "deadlines")}
        simple.update({"doctor": "health", "demo": "proof",
                       "scan": "scan_local"})
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("ingest", "mission") and rest:
            act, text, name = verb, rest, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a tech_radar command")

    # Validate everything before any store/department touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .models import Maturity, SignalKind
    if kind and kind not in {k.value for k in SignalKind}:
        return _err("bad_input", "kind is not a signal kind")
    if maturity and maturity not in {m.value for m in Maturity}:
        return _err("bad_input", "maturity is not a maturity")
    if act == "ingest" and not (name or text):
        return _err("bad_input", "ingest needs name")
    if act in ("register_assumption", "mission") and not text:
        return _err("bad_input", f"{act} needs text")
    if act == "retire_assumption" and not assumption_id:
        return _err("bad_input",
                    "retire_assumption needs assumption_id")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    problem = _probe_error(probe)
    if problem is not None and act not in ("store",):
        return problem
    if probe["state"] == "symlink":
        return _probe_error(probe)
    base = {"ok": True, "department": "tech_radar",
            "action": act, "provenance": "tech_radar organ"}
    from .producers import default_producers
    from .radar import default_departments
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TECH_RADAR_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.tech_radar doctor",
                    "python -m nomorals.tech_radar assumptions",
                    "tech radar proof"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "departments":
        items = [{"department": d.name, "wants": list(d.wants),
                  "keywords": list(d.keywords),
                  "current_stack": list(d.current_stack),
                  "weight": d.weight}
                 for d in default_departments()]
        if contains:
            needle = contains.lower()
            items = [i for i in items if needle in
                     i["department"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "signal ingest scored against every department, "
            "dedupe durable in the ledger",
            "local code-side producers: stale assumptions, "
            "dependency drift, platform matrix, benchmark gaps",
            "opt-in live fetchers behind owner-enabled watchlist "
            "(code-surface transport, never auto-registered)",
            "prototype + eval gates before adoption; owner "
            "override recorded, never hidden",
            "stale-assumption registry flagged by signals, "
            "be-first missions when no precedent exists",
            "capability-ladder velocity inputs from real counts, "
            "never invented",
            "labelled idle research/eval slices; producer budget "
            "0 = owner-unlimited")]
        return {**base, **_page(items, limit, offset),
                "departments": len(default_departments()),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        from .fetchers import default_watchlist
        watch = default_watchlist()
        return {**base, "stats": {
            "store_state": probe["state"],
            "ledger_events": probe["events"],
            "ledger_signals": probe["signals"],
            "departments": len(default_departments()),
            "producers": len(default_producers()),
            "watchlist_enabled": bool(watch.enabled),
            "watchlist_feeds": len(watch.feeds),
            "watchlist_repos": len(watch.github_repos),
            "watchlist_providers": len(watch.providers),
            "budget": "owner-set, 0 = unlimited",
            "live_fetch": "opt-in, owner-enabled, code-surface",
            "verification": "catalog counts only; signals and "
                            "health are a scoped POST"}}

    prior_nm_home = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        dept = _department(home, durable=act in WRITES)
        radar = dept.radar
        if act == "deadlines":
            from .deadlines import platform_deadlines
            items = platform_deadlines()
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         i["route"].lower() or needle in
                         i["state"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": "Platform deadlines: " + "; ".join(
                        f"{i['date']} {i['title']} [{i['state']}]"
                        for i in items)}
        if act == "assumptions":
            items = [_sanitize(a.to_dict(), home)
                     for a in radar.assumptions.all()]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         str(i.get("status", "")).lower()]
            return {**base, **_page(items, limit, offset)}
        if act == "audit":
            flagged = dept.audit_assumptions()
            items = [_sanitize(a.to_dict(), home) for a in flagged]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Assumption audit: {len(flagged)} "
                             "newly flagged."}
        if act == "producers":
            items = [{"producer": p.name,
                      "provenance": getattr(p, "provenance",
                                            "unknown")}
                     for p in default_producers()]
            return {**base, **_page(items, limit, offset)}
        if act == "watchlist":
            from .fetchers import config_from_env
            watch = config_from_env()
            items = (
                [{"watch": "feed",
                  "name": getattr(f, "name", "feed"),
                  "enabled": bool(getattr(f, "enabled", True))}
                 for f in watch.feeds]
                + [{"watch": "github_repo",
                    "name": getattr(r, "name", "repo"),
                    "enabled": bool(getattr(r, "enabled", True))}
                   for r in watch.github_repos]
                + [{"watch": "provider",
                    "name": getattr(p, "name", "provider"),
                    "enabled": bool(getattr(p, "enabled", True))}
                   for p in watch.providers])
            return {**base, **_page(items, limit, offset),
                    "enabled": bool(watch.enabled),
                    "reply": "Watchlist: live fetch "
                             f"{'enabled by owner' if watch.enabled else 'off (opt-in)'}; "
                             f"{len(items)} source(s) declared."}
        if act == "signals":
            items = []
            for signal in radar.signals.values():
                evaluation = radar.evaluations.get(signal.id)
                items.append({
                    "id": signal.id, "name": signal.name,
                    "kind": signal.kind.value,
                    "maturity": signal.maturity.value,
                    "source": signal.source,
                    "departments": list(signal.departments),
                    "capabilities": list(signal.capabilities),
                    "verdict": (evaluation.verdict.value
                                if evaluation else None),
                    "opportunity": (evaluation.opportunity
                                    if evaluation else None)})
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         i["name"].lower()
                         or needle in str(i["verdict"]).lower()]
            return {**base, **_page(
                _sanitize(items, home), limit, offset)}
        if act == "events":
            items = [{"seq": e.get("seq"), "type": e.get("type"),
                      "ts": e.get("ts")}
                     for e in radar.ledger.events()]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         str(i["type"]).lower()]
            return {**base, **_page(items, limit, offset)}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Ledger: {probe['state']} "
                             f"({probe['events']} event(s), "
                             f"{probe['signals']} signal(s), "
                             f"{probe['corrupt_rows']} corrupt "
                             "row(s))."}
        if act == "health":
            health = dept.health()
            health["ledger_events"] = probe["events"] \
                if probe["state"] == "ready" \
                else health["ledger_events"]
            return {**base, "health": _sanitize(health, home),
                    "reply": "Tech radar health: "
                             f"{health['signals']} signal(s), "
                             f"{health['ledger_events']} ledger "
                             "event(s)."}
        if act == "idle":
            items = [{"name": spec.name, "category": spec.category,
                      "label": spec.label,
                      "interval_s": spec.interval_s,
                      "summary": spec.description}
                     for spec in dept.idle_schedule()]
            jobs = [{"kind": job.kind, "category": job.category,
                     "label": job.label}
                    for job in dept.idle_jobs()]
            return {**base, **_page(items, limit, offset),
                    "jobs": jobs}
        if act == "ladder":
            from .producers import ladder_inputs
            inputs = ladder_inputs(radar)
            return {**base, "ladder": _sanitize(inputs, home),
                    "reply": "Ladder inputs: "
                             f"{inputs['stale_assumptions']} stale "
                             "assumption(s), "
                             f"{len(inputs['adoption_lags_days'])} "
                             "adoption lag(s)."}
        if act == "ingest":
            outcome = radar.ingest({
                "name": name or text, "kind": kind or "api",
                "summary": summary,
                "capabilities": lists["capabilities"],
                "departments": lists["departments"]
                or ([department] if department else []),
                "maturity": maturity or "beta",
                "trust": 0.6 if numbers["trust"] is None
                else numbers["trust"],
                "cost": 0.0 if numbers["cost"] is None
                else numbers["cost"],
                "breaking": bool(breaking)})
            signal = outcome["signal"]
            evaluation = outcome["evaluation"]
            return {**base, "signal_id": signal.id,
                    "duplicate": bool(outcome["duplicate"]),
                    "evaluation": (_sanitize(
                        evaluation.to_dict(), home)
                        if evaluation else None),
                    "flagged": [a.id for a in outcome["flagged"]],
                    "summary_chars": len(summary),
                    "reply": ("Signal already seen (dedupe held)."
                              if outcome["duplicate"] else
                              f"Signal scored: {evaluation.verdict.value} "
                              f"(opportunity {evaluation.opportunity}, "
                              f"best {evaluation.best_department}).")}
        if act == "scan_local":
            from .producers import run_local_producers
            report = run_local_producers(
                nm_home=home, radar=radar,
                budget=None if budget == 0 else (
                    200 if budget is None else budget),
                owner_override=budget == 0)
            producers = report.pop("producers", {})
            return {**base, "scan": _sanitize(report, home),
                    "producers": {pname: {
                        "emitted": row.get("emitted"),
                        "new": row.get("new"),
                        "duplicates": row.get("duplicates"),
                        "error": bool(row.get("error"))}
                        for pname, row in producers.items()},
                    "reply": f"Local scan: {report['new']} new "
                             f"signal(s), {report['duplicates']} "
                             "duplicate(s), no network."}
        if act == "register_assumption":
            assumption = radar.register_assumption(text)
            return {**base, "assumption_id": assumption.id,
                    "status": assumption.status,
                    "statement_chars": len(text),
                    "reply": f"Assumption registered: "
                             f"{assumption.id} ({assumption.status})."}
        if act == "retire_assumption":
            if radar.assumptions.get(assumption_id) is None:
                return _err("not_found", "unknown assumption")
            retired = radar.assumptions.retire(assumption_id)
            radar.ledger.append(
                "assumption_retired",
                {"id": assumption_id, "status": retired.status})
            return {**base, "assumption_id": assumption_id,
                    "status": retired.status,
                    "reply": f"Assumption retired: {assumption_id}."}
        if act == "mission":
            mission = radar.start_mission(
                text, department=department)
            return {**base, "mission_id": mission.id,
                    "status": mission.status,
                    "gap": radar._gap_text(mission.benchmark),
                    "goal_chars": len(text),
                    "reply": f"Be-first mission started: "
                             f"{mission.id} ({mission.status})."}
        if act == "proof":
            from . import TechRadarDepartment
            fresh = TechRadarDepartment()
            outcome = fresh.radar.ingest({
                "name": "proof signal", "kind": "tool",
                "capabilities": ["proof"],
                "departments": ["core"]})
            mission = fresh.radar.start_mission(
                "proof mission", department="core")
            if full:
                fresh.radar.invent_signal(mission.id)
            ok = not outcome["duplicate"] and bool(
                outcome["evaluation"])
            return {**base, "proof": {
                        "ok": ok, "full": bool(full),
                        "verdict": outcome["evaluation"]
                        .verdict.value,
                        "mission_status": mission.status,
                        "assumptions": len(
                            fresh.radar.assumptions.all()),
                        "health": _sanitize(fresh.health(), home)},
                    "reply": "Standalone proof: "
                             f"{'ok' if ok else 'FAILED'} "
                             f"({'full be-first' if full else 'light'}; "
                             "in-memory, live fetch still opt-in)."}
    except OSError:
        return _err("unavailable", "tech_radar ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"tech_radar organ failed ({type(exc).__name__})")
    finally:
        if prior_nm_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_nm_home
    return _err("bad_input", "unknown tech_radar action")


def format_tech_radar_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Tech radar: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Tech radar {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("department") or item.get("action")
                         or item.get("capability")
                         or item.get("producer") or item.get("name")
                         or item.get("id") or item.get("type")
                         or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Tech radar: store {stats['store_state']} "
                f"({stats['ledger_signals']} signal(s)), "
                f"{stats['departments']} departments, "
                f"{stats['producers']} local producers, live "
                f"fetch {'on' if stats['watchlist_enabled'] else 'off'}")
    return f"Tech radar {act}: ok"


__all__ = ["GET_READS", "READS", "TECH_RADAR_QUERY_ACTIONS",
           "WRITES", "format_tech_radar_query",
           "tech_radar_is_write", "tech_radar_query"]
