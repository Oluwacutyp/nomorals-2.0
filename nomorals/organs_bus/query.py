"""Organs-bus parity query: one validated composition per surface.

Delegates to the organs_bus organ (durable JSONL store, per-topic
lanes, dead letters + replay, audit/retention/recovery specialists,
department metrics/learning/QA) so CLI, brain tool and the HTTP
endpoint compose the same capability instead of parallel truths.
Catalog reads (status/home/actions/help/specialists/topics) and
every other read create nothing: an absent store reads as empty
without instantiating the bus (whose constructor makes directories),
and audit/metrics run with learning suppressed. Writes
(publish/publish_many/drain/dispatch/dead_letter/replay/compact/
release/qa/command) are POST-only at the endpoint, as is every
payload-bearing read (pending/dead/event) — event content never
rides a query string. A corrupt log/state/dead-letter store is
unavailable quarantined-by-name (left exactly as found, never
silently emptied or cursor-reset by this surface; the organ's own
redelivery recovery stays available to direct callers); a symlinked
store is refused; a blank NM_HOME seam never resolves to the cwd.
Garbage types, bare-string lists and ``"false"`` truthiness are
refused by name before any store is touched, falsy-zero values
(priority 0, owner False, max_pending 0 = unlimited, workers 0 =
unlimited) keep their meaning, and no path, secret, event id or
caller value is echoed in errors. No moral or artificial gates:
the owner may publish, drain, replay and compact anything; the
``owner`` flag is lane scheduling only, never permission.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "topics", "pending", "dead", "event", "audit", "triage",
         "retention", "replay_plan", "metrics", "learning",
         "targets", "capabilities", "health")
WRITES = ("publish", "publish_many", "drain", "dispatch",
          "dead_letter", "replay", "compact", "release", "qa",
          "command")
ORGANS_BUS_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "topics")
_ALIASES = {"doctor": "health", "stats": "status",
            "dead_letters": "dead", "deadletters": "dead",
            "replay_dead_letters": "replay",
            "pending_by_topic": "topics", "depths": "topics",
            "emit": "publish", "send": "publish",
            "publish_batch": "publish_many",
            "retention_plan": "retention", "plan": "retention",
            "evolution_targets": "targets",
            "capability_matrix": "capabilities",
            "registry": "specialists", "ls": "pending",
            "list": "pending", "show": "event"}
_FIELDS = {"text", "args", "kind", "kinds", "src", "dst", "topic",
           "payload", "event", "events", "event_id", "id", "reason",
           "priority", "owner", "workers", "max_pending",
           "limit", "offset", "root"}
_STR = {"text", "args", "kind", "src", "dst", "topic", "event_id",
        "id", "reason", "root"}
_INT = {"workers", "max_pending", "limit", "offset"}
_STORE_READS = {"status", "home", "topics", "pending", "dead",
                "event", "audit", "triage", "retention",
                "replay_plan", "health"}
_STORE_WRITES = {"publish", "publish_many", "drain", "dispatch",
                 "dead_letter", "replay", "compact", "release"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def organs_bus_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "organs_bus",
            "error_kind": kind, "error": message,
            "provenance": "organs_bus organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _scrub(value: Any) -> Any:
    """Strip filesystem paths out of nested organ payloads."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()
                if k not in ("path", "store_path", "home", "root")}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        text = re.sub(r"(/[^\s:,\"']+)+", "<path>", value)
        text = re.sub(r"[A-Za-z]:\\[^\s:,\"']+", "<path>", text)
        return text[:1000]
    return value


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) \
        if context is not None else None
    hp = getattr(settings, "home_path", None) \
        if settings is not None else None
    if hp is None and settings is not None:
        hp = getattr(settings, "home", None)
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _log_path(context: Any, root: Any) -> Path | dict[str, Any]:
    """Bus log: explicit root > NM_ORGAN_BUS_PATH seams > home.

    A blank env seam is unset, never the cwd; a blank explicit
    root is refused by name. The seams are the same ones
    :mod:`nomorals.organs` honours for the live persisted bus.
    """
    if root is None:
        for name in ("NM_AUTONOMY_ORGAN_BUS_PATH",
                     "NM_ORGAN_BUS_PATH"):
            override = (os.environ.get(name) or "").strip()
            if override:
                return Path(override).expanduser()
    home = _home(context, root)
    if isinstance(home, dict):
        return home
    return home / "organ_events.jsonl"


def _sidecars(log: Path) -> tuple[Path, Path]:
    return (log.with_suffix(log.suffix + ".state.json"),
            log.with_suffix(log.suffix + ".dead.jsonl"))


def _inspect(log: Path) -> dict[str, Any]:
    """Read-only store inspection; never creates or repairs.

    Returns state absent/present/symlink/corrupt with parsed rows
    for present stores. Corrupt means an unparseable log/dead line
    or a damaged state sidecar — named unavailable by the caller,
    left exactly as found.
    """
    state_path, dead_path = _sidecars(log)
    for path in (log.parent, log, state_path, dead_path):
        if path.is_symlink():
            return {"state": "symlink"}
    if not any(p.exists() for p in (log, state_path, dead_path)):
        return {"state": "absent", "events": [], "dead": [],
                "consumed": set(), "attempts": {}}
    torn = 0
    events: list[dict[str, Any]] = []
    dead: list[dict[str, Any]] = []
    consumed: set[Any] = set()
    attempts: dict[str, Any] = {}
    try:
        if log.exists():
            if not log.is_file():
                return {"state": "corrupt", "torn_lines": 1}
            for line in log.read_text(
                    encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    torn += 1
                    continue
                if isinstance(row, dict) and row.get("id") is not None:
                    events.append(row)
                else:
                    torn += 1
        if dead_path.exists():
            if not dead_path.is_file():
                return {"state": "corrupt", "torn_lines": torn + 1}
            for line in dead_path.read_text(
                    encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    torn += 1
                    continue
                if isinstance(row, dict) \
                        and isinstance(row.get("event"), dict):
                    dead.append(row)
                else:
                    torn += 1
        if state_path.exists():
            if not state_path.is_file():
                return {"state": "corrupt", "torn_lines": torn + 1}
            state = json.loads(state_path.read_text(
                encoding="utf-8"))
            if not isinstance(state, dict) \
                    or not isinstance(state.get("consumed", []), list) \
                    or not isinstance(state.get("attempts", {}), dict):
                return {"state": "corrupt", "torn_lines": torn + 1}
            consumed = set(state.get("consumed") or [])
            attempts = dict(state.get("attempts") or {})
    except (OSError, ValueError):
        return {"state": "corrupt", "torn_lines": torn + 1}
    if torn:
        return {"state": "corrupt", "torn_lines": torn}
    return {"state": "present", "events": events, "dead": dead,
            "consumed": consumed, "attempts": attempts}


def _command(text: str) -> tuple[str, str] | None:
    """Plain-words command -> (action, dst); None when unknown."""
    words = text.strip().strip("/").split()
    lowered = [w.lower() for w in words]
    for prefix in (["organs", "bus"], ["organ", "bus"], ["bus"],
                   ["organs_bus"], ["organs-bus"]):
        if lowered[:len(prefix)] == prefix:
            words = words[len(prefix):]
            lowered = lowered[len(prefix):]
            break
    if not words:
        return ("status", "")
    joined = " ".join(lowered).strip("?.!")
    verbs = {"status": "status", "health": "health",
             "help": "help", "actions": "actions",
             "specialists": "specialists", "topics": "topics",
             "depths": "topics", "pending": "pending",
             "dead": "dead", "dead letters": "dead",
             "audit": "audit", "triage": "triage",
             "retention": "retention", "metrics": "metrics",
             "learning": "learning", "targets": "targets",
             "capabilities": "capabilities", "qa": "qa",
             "drain": "drain", "dispatch": "dispatch",
             "compact": "compact", "replay": "replay",
             "replay dead letters": "replay",
             "what is pending": "pending",
             "what's pending": "pending",
             "how many pending": "status"}
    if joined in verbs:
        return (verbs[joined], "")
    match = re.fullmatch(
        r"(?:pending|drain)(?:\s+for)?\s+(\S+)", joined)
    if match:
        return (joined.split()[0], match.group(1))
    return None


def _valid_label(value: str) -> bool:
    return bool(value) and len(value) <= 200 \
        and not any(ord(c) < 32 for c in value)


def _validate_event(event: Any, where: str) -> dict[str, Any] | None:
    """Error dict when a publish payload is garbage, else None."""
    if not isinstance(event, dict):
        return _err("bad_input", f"{where} must be an object")
    for key in ("kind", "src", "dst", "topic"):
        value = event.get(key)
        if value is not None and (not isinstance(value, str)
                                  or not _valid_label(value.strip())):
            return _err("bad_input", f"{where}.{key} is not valid")
    if event.get("payload") is not None \
            and not isinstance(event["payload"], dict):
        return _err("bad_input", f"{where}.payload must be an object")
    if event.get("id") is not None and (
            not isinstance(event["id"], str)
            or not _valid_label(event["id"].strip())):
        return _err("bad_input", f"{where}.id is not valid")
    priority = event.get("priority")
    if priority is not None and (
            isinstance(priority, bool)
            or not isinstance(priority, (int, float))
            or not math.isfinite(float(priority))):
        return _err("bad_input",
                    f"{where}.priority must be a finite number")
    if event.get("owner") is not None \
            and not isinstance(event["owner"], bool):
        return _err("bad_input", f"{where}.owner must be a boolean")
    try:
        json.dumps(event)
    except (TypeError, ValueError):
        return _err("bad_input",
                    f"{where} must be JSON-serializable")
    return None


def organs_bus_query(action: Any = "status", *, context: Any = None,
                     **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in ORGANS_BUS_QUERY_ACTIONS:
        return _err("bad_input", "unknown organs_bus action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _INT & set(kw):
        if kw[key] is not None and (isinstance(kw[key], bool)
                                    or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    if kw.get("owner") is not None \
            and not isinstance(kw["owner"], bool):
        return _err("bad_input", "owner must be a boolean")
    priority = kw.get("priority")
    if priority is not None and (
            isinstance(priority, bool)
            or not isinstance(priority, (int, float))
            or not math.isfinite(float(priority))):
        return _err("bad_input",
                    "priority must be a finite number")
    kinds = kw.get("kinds")
    if kinds is not None and (
            isinstance(kinds, (str, bytes))
            or not isinstance(kinds, (list, tuple))
            or any(not isinstance(k, str) or not _valid_label(k.strip())
                   for k in kinds)):
        return _err("bad_input", "kinds must be a list of strings")
    explicit_limit = kw.get("limit") is not None
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    max_pending = kw.pop("max_pending", None)
    if max_pending is not None and max_pending < 0:
        return _err("bad_input", "max_pending must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    kind, src, dst, topic = s("kind"), s("src"), s("dst"), s("topic")
    event_id = s("event_id") or s("id")
    reason = s("reason")
    owner = kw.pop("owner", None)
    priority = kw.pop("priority", None)
    payload = kw.pop("payload", None)
    event_in = kw.pop("event", None)
    events_in = kw.pop("events", None)
    kinds = list(kw.pop("kinds", None) or []) or None
    root = kw.pop("root", None)

    if act == "command":
        if not text:
            return _err("bad_input", "command needs text")
        resolved = _command(text)
        if resolved is None:
            return _err("bad_input", "not an organs_bus command")
        act, cmd_dst = resolved
        if cmd_dst and not dst:
            dst = cmd_dst
        text = ""

    # Validate payloads by name before touching any store.
    for label, value in (("kind", kind), ("src", src),
                         ("dst", dst), ("topic", topic)):
        if value and not _valid_label(value):
            return _err("bad_input", f"{label} is not valid")
    if event_id and not _valid_label(event_id):
        return _err("bad_input", "event_id is not valid")
    if reason and (len(reason) > 500
                   or any(ord(c) < 32 for c in reason)):
        return _err("bad_input", "reason is not valid")
    if text and len(text) > 200:
        return _err("bad_input", "text filter is too long")
    if act == "event" and not event_id:
        return _err("bad_input", "event needs event_id")
    if act == "release" and not event_id:
        return _err("bad_input", "release needs event_id")
    if act == "dead_letter":
        if not event_id:
            return _err("bad_input", "dead_letter needs event_id")
        if not reason:
            return _err("bad_input", "dead_letter needs reason")
    if act == "drain" and offset:
        return _err("bad_input",
                    "drain has no offset; it consumes from the head")
    publish_events: list[dict[str, Any]] = []
    if act == "publish":
        merged = dict(event_in) if isinstance(event_in, dict) else {}
        if event_in is not None and not isinstance(event_in, dict):
            return _err("bad_input", "event must be an object")
        for key, value in (("kind", kind), ("src", src),
                           ("dst", dst), ("topic", topic),
                           ("id", event_id), ("payload", payload),
                           ("priority", priority), ("owner", owner)):
            if value is not None and value != "":
                merged[key] = value
        problem = _validate_event(merged, "event")
        if problem is not None:
            return problem
        publish_events = [merged]
    if act == "publish_many":
        if isinstance(events_in, (str, bytes)) \
                or not isinstance(events_in, (list, tuple)) \
                or not events_in:
            return _err("bad_input",
                        "events must be a non-empty list of objects")
        for index, item in enumerate(events_in):
            problem = _validate_event(item, f"events[{index}]")
            if problem is not None:
                return problem
        publish_events = [dict(item) for item in events_in]

    base = {"ok": True, "department": "organs_bus", "action": act,
            "provenance": "organs_bus organ"}
    from .department import suppress_learning

    try:
        if act == "actions":
            items = [{"action": a, "write": a in WRITES,
                      "get": a in GET_READS}
                     for a in ORGANS_BUS_QUERY_ACTIONS]
            return {**base, **_page(items, limit, offset),
                    "commands": [
                        "python -m nomorals.organs_bus status",
                        "python -m nomorals.organs_bus pending",
                        "python -m nomorals.organs_bus dead",
                        "bus status (plain words)",
                        "dead letters (plain words)"]}
        if act == "help":
            return {**base, "reply":
                    "Organs bus: Devon's durable organ event bus — "
                    "publish, pending depths per topic, drain, "
                    "dead letters and replay, compaction, audit. "
                    "Ask in plain words — 'bus status', 'dead "
                    "letters', 'replay dead letters' — or run "
                    "python -m nomorals.organs_bus "
                    "[status|pending|dead|topics]. Reads create "
                    "nothing; nothing here gates you."}
        if act == "specialists":
            from .department import SPECIALISTS

            items = [{"specialist": key, **value}
                     for key, value in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset)}
        if act == "metrics":
            from .department import metrics

            return {**base, "metrics": _scrub(metrics())}
        if act == "learning":
            from .department import learning_stats

            return {**base, "learning": _scrub(learning_stats())}
        if act == "targets":
            from .department import evolution_targets

            items = _scrub(evolution_targets(limit + offset))
            return {**base, **_page(items, limit, offset)}
        if act == "capabilities":
            from .department import capability_matrix

            return {**base, "capabilities": _scrub(
                capability_matrix())}
        if act == "qa":
            from .department import qa_self_check

            qa = qa_self_check()
            if not qa.get("ok"):
                return _err("unavailable",
                            "organs_bus QA gate failed", qa=qa)
            return {**base, "qa": qa,
                    "reply": f"Organs bus QA: {len(qa['checks'])} "
                             f"checks green."}

        # Every remaining action touches the durable store.
        log = _log_path(context, root)
        if isinstance(log, dict):
            return log
        store = _inspect(log)
        if store["state"] == "symlink":
            return _err("refused",
                        "organs_bus store must not be a symlink")
        if store["state"] == "corrupt":
            return _err("unavailable",
                        "organs_bus store is damaged; quarantined "
                        "by name, refusing to empty it",
                        torn_lines=store.get("torn_lines", 0))
        absent = store["state"] == "absent"
        if absent and act in _STORE_READS:
            stats = {"events_logged": 0, "pending": 0,
                     "pending_by_topic": {}, "consumed": 0,
                     "dead_lettered": 0, "store_state": "absent"}
            if act in ("status", "home"):
                out = {**base, "stats": stats,
                       "reply": "Organs bus: store absent; 0 "
                                "pending, 0 dead letter(s)."}
                if act == "home":
                    from .department import SPECIALISTS

                    out["actions"] = list(ORGANS_BUS_QUERY_ACTIONS)
                    out["specialists"] = sorted(SPECIALISTS)
                return out
            if act == "health":
                from .department import health

                with suppress_learning():
                    report = _scrub(health())
                report["bus"] = stats
                return {**base, "health": report,
                        "reply": "Organs bus health: ok; store "
                                 "absent, 0 pending."}
            if act == "event":
                return _err("not_found", "no such event")
            if act in ("audit", "triage", "retention",
                       "replay_plan"):
                empty = {"department": "organs_bus", "ok": True,
                         "events": 0, "pending": 0,
                         "dead_lettered": 0, "issues": [],
                         "store_state": "absent"}
                return {**base, act: empty,
                        "reply": f"Organs bus {act}: store absent, "
                                 f"nothing to report."}
            return {**base, **_page([], limit, offset),
                    "store_state": "absent"}

        from .bus import BusFull, PersistedBus

        bus = PersistedBus(log, max_pending=max_pending)
        try:
            if act in ("status", "home", "topics", "health"):
                with suppress_learning():
                    stats = bus.stats()
                clean = {k: _scrub(v) for k, v in stats.items()
                         if k != "path"}
                clean["store_state"] = "present"
                if act == "topics":
                    items = [{"topic": name, "pending": depth}
                             for name, depth in sorted(
                                 clean["pending_by_topic"].items())]
                    return {**base, **_page(items, limit, offset),
                            "pending": clean["pending"]}
                if act == "health":
                    from .department import health

                    with suppress_learning():
                        report = _scrub(health(bus))
                    return {**base, "health": report,
                            "reply": f"Organs bus health: "
                                     f"{report.get('status')}; "
                                     f"{clean['pending']} pending, "
                                     f"{clean['dead_lettered']} "
                                     f"dead letter(s)."}
                out = {**base, "stats": clean,
                       "reply": f"Organs bus: {clean['pending']} "
                                f"pending across "
                                f"{len(clean['pending_by_topic'])} "
                                f"topic(s), "
                                f"{clean['dead_lettered']} dead "
                                f"letter(s), "
                                f"{clean['events_logged']} logged."}
                if act == "home":
                    from .department import SPECIALISTS

                    out["actions"] = list(ORGANS_BUS_QUERY_ACTIONS)
                    out["specialists"] = sorted(SPECIALISTS)
                return out
            if act == "pending":
                with suppress_learning():
                    pending = bus._pending(dst or None,
                                           bus._load_state(), kinds)
                needle = text.lower()
                items = [e for e in pending if not needle
                         or needle in str(e.get("kind", "")).lower()
                         or needle in str(e.get("dst", "")).lower()
                         or needle in str(e.get("src", "")).lower()]
                return {**base, **_page(items, limit, offset)}
            if act == "dead":
                with suppress_learning():
                    dead = bus.dead_letter_review()
                if dst:
                    dead = [d for d in dead
                            if d.get("event", {}).get("dst") == dst]
                return {**base, **_page(dead, limit, offset)}
            if act == "event":
                for event in store["events"]:
                    if str(event.get("id")) == event_id:
                        return {**base, "event": event,
                                "consumed": event["id"]
                                in store["consumed"],
                                "attempts": int(
                                    store["attempts"].get(
                                        event["id"], 0)),
                                "reply": "Event found in the log."}
                for entry in store["dead"]:
                    if str(entry["event"].get("id")) == event_id:
                        return {**base, "event": entry["event"],
                                "dead_letter": {
                                    "reason": entry.get("reason", ""),
                                    "dead_at": entry.get("dead_at")},
                                "reply": "Event is dead-lettered."}
                return _err("not_found", "no such event")
            if act == "audit":
                with suppress_learning():
                    report = bus.audit()
                return {**base, "audit": _scrub(report),
                        "reply": f"Audit: "
                                 f"{'clean' if report['ok'] else 'issues found'}; "
                                 f"{report['events']} event(s), "
                                 f"{report['pending']} pending, "
                                 f"{report['dead_lettered']} dead."}
            if act == "triage":
                with suppress_learning():
                    report = bus.triage_dead_letters()
                return {**base, "triage": _scrub(report),
                        "reply": f"Triage: "
                                 f"{report['dead_lettered']} dead "
                                 f"letter(s)."}
            if act == "retention":
                with suppress_learning():
                    report = bus.retention_plan()
                return {**base, "retention": _scrub(report),
                        "reply": f"Retention: compaction would "
                                 f"remove {report['removed']}, keep "
                                 f"{report['kept']}."}
            if act == "replay_plan":
                from .specialists.recovery import replay_plan

                with suppress_learning():
                    report = replay_plan(
                        bus, limit=limit if explicit_limit else 0)
                return {**base, "replay_plan": _scrub(report),
                        "reply": f"Replay plan: "
                                 f"{report['would_replay']} of "
                                 f"{report['dead_lettered']} dead "
                                 f"letter(s) would re-drive."}

            # Writes (POST-only at the endpoint).
            if act in ("publish", "publish_many"):
                try:
                    stored = bus.publish_many(publish_events)
                except BusFull:
                    return _err("refused",
                                "organs bus is full; owner override "
                                "is max_pending=0 (unlimited) or "
                                "owner=true")
                return {**base, "events": stored,
                        "published": len(stored),
                        "reply": f"Published {len(stored)} "
                                 f"event(s) durably."}
            if act == "drain":
                drained = bus.drain(dst or None, limit=limit,
                                    kinds=kinds)
                return {**base, "events": drained,
                        "drained": len(drained),
                        "pending": bus.pending_count(dst or None),
                        "reply": f"Drained {len(drained)} "
                                 f"event(s); exactly-once per bus "
                                 f"state."}
            if act == "dispatch":
                result = bus.dispatch(
                    dst=dst or None,
                    limit=limit if explicit_limit else 1000,
                    kinds=kinds, workers=workers)
                return {**base, "dispatch": _scrub(result),
                        "reply": f"Dispatch: {result['delivered']} "
                                 f"delivered, {result['unrouted']} "
                                 f"unrouted (still pending, never "
                                 f"dropped), "
                                 f"{result['dead_lettered']} dead."}
            if act == "dead_letter":
                target = next(
                    (e for e in store["events"]
                     if str(e.get("id")) == event_id), None)
                if target is None:
                    return _err("not_found", "no such event")
                bus.dead_letter(target, reason)
                return {**base, "dead_lettered": True,
                        "reply": "Event dead-lettered with its "
                                 "reason; replay can re-drive it."}
            if act == "replay":
                result = bus.replay_dead_letters(
                    event_id or None,
                    limit=limit if explicit_limit else 0)
                if event_id and not result["replayed"]:
                    return _err("not_found",
                                "no such dead letter")
                return {**base, **result,
                        "reply": f"Replayed {result['replayed']} "
                                 f"dead letter(s); "
                                 f"{result['remaining_dead']} "
                                 f"remain."}
            if act == "compact":
                result = bus.compact()
                return {**base, "compact": result,
                        "reply": f"Compacted: removed "
                                 f"{result['removed']}, kept "
                                 f"{result['kept']} pending; dead "
                                 f"letters stay replayable."}
            if act == "release":
                if not bus.release(event_id):
                    return _err("not_found",
                                "event is not consumed")
                return {**base, "released": True,
                        "attempts": bus.attempts_for(event_id),
                        "reply": "Event released back to pending."}
            return _err("bad_input", "unknown organs_bus action")
        finally:
            bus.close()
    except (TypeError, ValueError) as exc:
        return _err("bad_input", _scrub(str(exc))[:300]
                    or "invalid organs_bus input")
    except OSError:
        return _err("unavailable",
                    "organs_bus store is unavailable on this host")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"organs_bus organ failed ({type(exc).__name__})")


def format_organs_bus_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Organs bus: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Organs bus {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("topic") or item.get("action")
                         or item.get("specialist")
                         or item.get("kind") or "event")
                detail = ""
                if "pending" in item and "topic" in item:
                    detail = f" — {item['pending']} pending"
                elif item.get("dst"):
                    detail = f" -> {item['dst']}"
                elif item.get("event"):
                    detail = (f" -> "
                              f"{item['event'].get('dst', '?')}: "
                              f"{item.get('reason', '')}")
                lines.append(f"- {label}{detail}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Organs bus {act}: ok"


__all__ = ["ORGANS_BUS_QUERY_ACTIONS", "READS", "WRITES", "GET_READS",
           "organs_bus_is_write", "organs_bus_query",
           "format_organs_bus_query"]
