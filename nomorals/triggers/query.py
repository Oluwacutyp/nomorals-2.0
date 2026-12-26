"""Triggers parity query: one validated composition for every surface.

Delegates to the triggers department (specialists, capabilities,
metrics, learning, QA), the engine (create from spec/template,
enable/disable/remove, manual fire, parallel tick, digest flush,
history) and the store (durable definitions/history in the shared
``nomorals.db``). Catalog reads (status/home/actions/help/
specialists/capabilities/templates/sources) create nothing and
carry counts/names only. Trigger definitions, history and every
write are POST-only at the endpoint and fail closed without
tenant_id + owner_id: a definition names paths, urls, chats and
patterns, so it never rides a query string and never leaves
unscoped. The existing ``/trigger`` chat verb, ``trigger`` brain
tool and ``nm trigger`` CLI keep their shapes and delegate to the
same organ; no registered command/tool census moves here.

The store is pre-read read-only: a corrupt database is named
unavailable and never emptied, a symlinked home/database is
refused, and reads over a missing store run in memory so they
create nothing on disk. Blank NM_HOME never means the working
directory. Validation runs before any store or network touch;
no path, supplied tenant/owner id or webhook secret is echoed
(a generated webhook secret is returned exactly once, at
creation, to its owner). Ambiguous refs are named, never
guessed. No moral filtering, no artificial limits: workers=0
is unlimited, capability identical across profiles with only
lane width adapting.
"""
from __future__ import annotations

import math
import os
import sqlite3
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "templates", "sources", "list", "show",
         "history", "failures", "metrics", "learning", "health",
         "qa")
WRITES = ("create", "create_template", "remove", "enable",
          "disable", "run", "tick", "flush_digests", "command")
TRIGGERS_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "templates", "sources")
_ALIASES = {"add": "create", "delete": "remove", "rm": "remove",
            "doctor": "qa", "fire": "run",
            "template": "create_template"}
_FIELDS = {"text", "args", "ref", "name", "source", "condition",
           "trigger_action", "action_params", "template", "params",
           "cooldown_s", "poll_s", "mode", "conditions", "enabled",
           "workers", "force", "tenant_id", "owner_id", "actor_id",
           "limit", "offset", "root"}
_STR = {"text", "args", "ref", "name", "source", "trigger_action",
        "template", "mode", "tenant_id", "owner_id", "actor_id",
        "root"}
_DICTS = {"condition", "action_params", "params"}
_SCOPED = {"list", "show", "history", "failures", "metrics",
           "learning", "health", "qa"} | set(WRITES)
_HELP = ("Triggers: when a source fires (schedule, file, price, "
         "message, webhook, entity_state, bus, url) do an action "
         "(notify, message, command, mission). 'triggers list' "
         "shows them, 'triggers templates' the blueprints, "
         "'/trigger add price BTC below 60000' creates one.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def triggers_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "triggers",
            "error_kind": kind, "error": message,
            "provenance": "triggers organ", **extra}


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
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _probe(db_path: Path) -> str:
    """missing|empty|ready|corrupt — read-only, creates nothing."""
    if not db_path.is_file():
        return "missing"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='trigger_defs'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt"
    return "ready" if row else "empty"


def _engine(context: Any, home: Path, *, write: bool,
            root_given: bool):
    """(engine, error) — live engine wins unless root overrides."""
    from .engine import TriggerEngine, resolve_engine
    if not root_given and context is not None:
        live = resolve_engine(context)
        if live is not None:
            return live, None
    db_path = home / "nomorals.db"
    for candidate in (home, db_path):
        if candidate.is_symlink():
            return None, _err(
                "refused", "triggers store must not be a symlink")
    state = _probe(db_path)
    if state == "corrupt":
        return None, _err(
            "unavailable",
            "triggers store is damaged; refusing to empty it")
    from ..storage.db import Database
    if state in ("missing", "empty") and not write:
        # A read over no store creates nothing on disk.
        return TriggerEngine(Database(":memory:"), context), None
    if write and state == "missing":
        try:
            home.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None, _err("unavailable",
                              "triggers home is unwritable")
        if db_path.is_symlink() or home.is_symlink():
            return None, _err(
                "refused", "triggers store must not be a symlink")
    return TriggerEngine(Database(str(db_path)), context), None


def _resolve_ref(engine: Any, ref: str):
    """(trigger, error) — exact id, unique prefix, exact name;
    ambiguity is named with candidate names, never guessed."""
    from .models import TriggerError
    triggers = engine.list()
    for t in triggers:
        if t.id == ref:
            return t, None
    by_prefix = [t for t in triggers if t.id.startswith(ref)]
    if len(by_prefix) == 1:
        return by_prefix[0], None
    by_name = [t for t in triggers if t.name.lower() == ref.lower()]
    if len(by_name) == 1:
        return by_name[0], None
    candidates = by_prefix or by_name
    if candidates:
        names = ", ".join(sorted(t.name for t in candidates))
        return None, _err(
            "bad_input",
            f"trigger ref is ambiguous ({names}); use the full id")
    return None, _err("not_found", "no such trigger")


def _view(trigger: Any) -> dict[str, Any]:
    from .chat import public_trigger
    return public_trigger(trigger)


def triggers_query(action: Any = "status", *, context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TRIGGERS_QUERY_ACTIONS:
        return _err("bad_input", "unknown triggers action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _DICTS & set(kw):
        if kw[key] is not None and not isinstance(kw[key], dict):
            return _err("bad_input", f"{key} must be an object")
    conditions = kw.get("conditions")
    if conditions is not None and (
            isinstance(conditions, (str, dict))
            or not isinstance(conditions, (list, tuple))
            or any(not isinstance(c, dict) for c in conditions)):
        return _err("bad_input",
                    "conditions must be a list of objects")
    for key in ("enabled", "force"):
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("cooldown_s", "poll_s"):
        value = kw.get(key)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value)) or value < 0):
            return _err("bad_input",
                        f"{key} must be a non-negative number")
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
        return _err("bad_input", "workers must be at least 0")
    # workers=0 is unlimited, kept (owner call).

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    ref, name = s("ref"), s("name")
    source = s("source").lower()
    trigger_action = s("trigger_action").lower()
    template, mode = s("template"), s("mode").lower() or "parallel"
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    condition = kw.pop("condition", None) or {}
    action_params = kw.pop("action_params", None) or {}
    params = kw.pop("params", None) or {}
    conditions = list(kw.pop("conditions", None) or [])
    enabled = kw.pop("enabled", None)
    force = bool(kw.pop("force", None))
    cooldown_s = kw.pop("cooldown_s", None)
    poll_s = kw.pop("poll_s", None)
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/trigger ", "triggers ", "trigger "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower(), rest.strip()
        mapping = {"status": "status", "help": "help",
                   "list": "list", "templates": "templates",
                   "failures": "failures", "actions": "actions",
                   "specialists": "specialists",
                   "health": "health", "qa": "qa",
                   "doctor": "qa", "tick": "tick"}
        if verb in mapping and not rest:
            act = mapping[verb]
        elif verb in ("show", "history", "enable", "disable",
                      "remove", "run") and rest:
            act, ref = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a triggers command")

    # Validate everything before touching any store or network.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, value in (("tenant_id", tenant_id),
                         ("owner_id", owner_id)):
        if value and (len(value) > 256 or any(
                c in value for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .models import ACTIONS, MODES, SOURCES
    if source and source not in SOURCES:
        return _err("bad_input", "source is not valid")
    if trigger_action and trigger_action not in ACTIONS:
        return _err("bad_input", "trigger_action is not valid")
    if mode not in MODES:
        return _err("bad_input", "mode is not valid")
    if act in ("show", "remove", "enable", "disable", "run") \
            and not ref:
        return _err("bad_input", f"{act} needs ref")
    if act == "create":
        if template and (source or trigger_action):
            return _err("bad_input",
                        "create takes template or "
                        "source+trigger_action, not both")
        if template:
            act = "create_template"
        elif not (name and source and trigger_action):
            return _err("bad_input",
                        "create needs name, source and "
                        "trigger_action (or template)")
    if act == "create_template" and not template:
        return _err("bad_input", "create_template needs template")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "triggers", "action": act,
            "provenance": "triggers organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TRIGGERS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/trigger list", "triggers status",
                             "python -m nomorals.triggers status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"specialist": key, **value}
                 for key, value in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import capability_matrix
        matrix = capability_matrix()
        items = [{"specialist": name}
                 for name in matrix["specialists"]]
        return {**base, **_page(items, limit, offset),
                "pipeline": matrix["pipeline_stages"],
                "surfaces": matrix["surfaces"]}
    if act == "templates":
        from .templates import list_templates
        return {**base, **_page(list_templates(), limit, offset)}
    if act == "sources":
        items = ([{"kind": "source", "name": n}
                  for n in sorted(SOURCES)]
                 + [{"kind": "action", "name": n}
                    for n in sorted(ACTIONS)]
                 + [{"kind": "mode", "name": n}
                    for n in sorted(MODES)])
        return {**base, **_page(items, limit, offset)}
    if act == "metrics":
        from .department import metrics
        report = metrics()
        return {**base, "metrics": {
            "actions": sorted(report.get("actions") or {}),
            "calls": int(report.get("calls") or 0),
            "failures": int(report.get("failures") or 0),
            "denied": int(report.get("denied") or 0)}}
    if act == "learning":
        from .department import learning_stats
        stats = learning_stats()
        return {**base, "learning": {
            "shared_available": bool(stats.get("shared_available")),
            "evolution_targets": len(
                stats.get("evolution_targets") or [])}}
    if act == "qa":
        from .department import qa_self_check, suppress_learning
        with suppress_learning():
            verdict = qa_self_check()
        checks = verdict.get("checks") or []
        return {**base, "qa": {
            "ok": bool(verdict.get("ok")), "checks": len(checks),
            "failed": [c.get("check") for c in checks
                       if not c.get("ok")]}}
    if act == "failures":
        from .failures import failure_count, recent_failures
        rows = recent_failures(limit + offset)
        items = [{"ts": f.ts, "site": f.site,
                  "exc_type": f.exc_type}
                 for f in rows]
        return {**base, **_page(items, limit, offset),
                "failures_total": failure_count()}

    engine, problem = _engine(
        context, home, write=act in WRITES,
        root_given=root is not None)
    if problem:
        return problem
    try:
        if act in ("status", "home"):
            from .department import SPECIALISTS
            triggers = engine.list()
            return {**base, "stats": {
                "triggers": len(triggers),
                "enabled": sum(1 for t in triggers if t.enabled),
                "sources": sorted({t.source for t in triggers}),
                "specialists": len(SPECIALISTS),
                "profile": "capability identical across profiles; "
                           "only lane width adapts; "
                           "workers=0 unlimited",
                "verification": "catalog counts only; live firing "
                                "is not claimed here"}}
        if act == "list":
            triggers = engine.list(source=source or None)
            if enabled is not None:
                triggers = [t for t in triggers
                            if t.enabled is enabled]
            items = [_view(t) for t in triggers]
            return {**base, **_page(items, limit, offset)}
        if act == "health":
            triggers = engine.list()
            return {**base, "health": {
                "ok": True, "triggers": len(triggers),
                "enabled": sum(1 for t in triggers if t.enabled)}}
        if act == "history":
            trigger_id = None
            if ref:
                trigger, problem = _resolve_ref(engine, ref)
                if problem:
                    return problem
                trigger_id = trigger.id
            rows = engine.history(trigger_id,
                                  limit=limit + offset)
            items = [{k: row.get(k) for k in
                      ("seq", "trigger_id", "at", "outcome")}
                     for row in rows]
            return {**base, **_page(items, limit, offset)}
        if act in ("create", "create_template"):
            from .models import TriggerError
            supplied = bool(condition.get("secret")
                            or params.get("secret"))
            try:
                if act == "create_template":
                    overrides: dict[str, Any] = {}
                    if name:
                        overrides["name"] = name
                    if enabled is not None:
                        overrides["enabled"] = enabled
                    if mode != "parallel":
                        overrides["mode"] = mode
                    if conditions:
                        overrides["conditions"] = conditions
                    if poll_s is not None:
                        overrides["poll_s"] = float(poll_s)
                    trigger = engine.add_from_template(
                        template, params, **overrides)
                else:
                    trigger = engine.add(
                        name, source, condition, trigger_action,
                        action_params,
                        cooldown_s=float(cooldown_s or 0.0),
                        enabled=True if enabled is None else enabled,
                        conditions=conditions or None, mode=mode,
                        poll_s=float(poll_s or 0.0))
            except TriggerError:
                return _err("bad_input",
                            "trigger definition is not valid")
            out = {**base, "trigger": _view(trigger),
                   "reply": f"Trigger created: {trigger.name} "
                            f"({trigger.source} -> "
                            f"{trigger.action})."}
            if trigger.source == "webhook":
                secret = (trigger.condition or {}).get("secret")
                if secret and not supplied:
                    out["generated_secret"] = secret
                    out["reply"] += (
                        " Webhook secret generated; shown once, "
                        "masked everywhere else.")
                elif not secret:
                    out["warning"] = (
                        "open webhook: anyone who can reach the "
                        "endpoint can fire it")
            return out
        if act == "tick":
            return {**base, "tick": engine.tick(),
                    "reply": "Trigger tick evaluated."}
        if act == "flush_digests":
            return {**base,
                    "flush": engine.flush_digests(force=force),
                    "reply": "Digest flush evaluated."}
        # Everything below needs a trigger ref.
        trigger, problem = _resolve_ref(engine, ref)
        if problem:
            return problem
        if act == "show":
            status = engine.status(trigger.id)
            status["condition"] = _view(trigger)["condition"]
            status.pop("canonical_job", None)
            return {**base, "trigger": status}
        if act == "remove":
            removed = engine.remove(trigger.id)
            if not removed:
                return _err("not_found", "no such trigger")
            return {**base, "removed": True,
                    "reply": f"Removed trigger {trigger.name}."}
        if act in ("enable", "disable"):
            updated = engine.set_enabled(trigger.id,
                                         act == "enable")
            return {**base, "trigger": _view(updated),
                    "reply": f"{'Enabled' if updated.enabled else 'Disabled'} "
                             f"{updated.name}."}
        if act == "run":
            if not trigger.enabled:
                return _err("refused",
                            "trigger is disabled; enable it first")
            result = engine.manual_fire(trigger.id)
            return {**base, "fired": bool(result.get("fired")),
                    "outcome": result.get("outcome"),
                    "reply": f"Ran {trigger.name}: "
                             f"{result.get('outcome')}."}
    except OSError:
        return _err("unavailable", "triggers store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"triggers organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown triggers action")


def format_triggers_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Triggers: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Triggers {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("specialist")
                         or item.get("action") or item.get("site")
                         or item.get("outcome") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Triggers: {stats['triggers']} trigger(s), "
                f"{stats['enabled']} enabled")
    return f"Triggers {act}: ok"


__all__ = ["GET_READS", "READS", "TRIGGERS_QUERY_ACTIONS",
           "WRITES", "format_triggers_query", "triggers_is_write",
           "triggers_query"]
