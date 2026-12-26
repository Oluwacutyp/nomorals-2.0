"""Computer parity query: one validated composition.

Wave 288. Delegates to the computer organ: persistent desktop
sessions + sticky owner stop/takeover gate (sessions), the
service facade (availability profile gate, perceive/act/run,
owner controls), the driver protocol + control-loop action
kinds, the failure ledger, and the department corporation
(specialists, pipeline, metrics, learning, QA, standalone
proof, speed proof). Catalog reads (status/home/actions/help/
specialists/capabilities/catalog) create nothing, probe no
desktop, provision no bridge and answer counts/catalogue
only; session/perceive/window content, filters and every
write are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.computer`` (legacy
demo|doctor|health|json verbs preserved), ``nm computer``
handler delegation, plain ``computer <verb>`` and the brain
``computer`` tool land here for parity verbs.

Acting is real or it is named: open/act/run/perceive delegate
to ComputerService on the named home — a missing session, an
unavailable profile, no wired brain for ``run``, or the owner
stop/takeover/degraded-brain gate returns a named refusal/
unavailable, never a faked desktop action, frame or success.
Watching (perceive/windows) stays allowed under stop/
takeover; hands stay bound. Availability here is deliberately
*unprobed* (profile/platform/bridge-or-display presence only)
because probing provisions; open/act probe for real.

Honest provenance / no echo: session ids, mission, display,
auth/frame paths, window titles, typed text/keys, goals,
journal/failure messages, tenant/owner ids and absolute paths
never leave this surface — sessions/journal/failures answer
redacted rows or aggregates, perceive answers dimensions and
counts, act/run answer kind/status/counts. A missing store
reads empty and is labelled missing — reads never create it;
writes create it. A corrupt sessions/journal/learning/failure
store is named by scoped ``store``, blocks writes (and
qa/doctor/proof), and is never emptied, overwritten or
quarantined by this surface; a symlinked store/home is
refused for actions that touch it. A blank NM_HOME never
means the working directory. ``x``/``y`` 0, ``latency_ms`` 0,
``max_steps`` 0 (no steps, budget-exhausted — never dressed
as completed) and ``workers`` 0 (sized to the work) are real
values, never dropped as falsy; speed-proof ``items`` below
2 is named bad input, never defaulted. Validation runs
before any store touch.

Controls audit (no moral/artificial limits): nothing filters
what goal, text, keys or program the owner drives; lane width
and step budget are owner-set without ceiling. What remains
is owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, the sticky owner stop/takeover and
degraded-brain observe-only gate, symlink/corrupt-store
refusal, strict types (a bare string is never argv/args and
is never char-split, ``"false"`` is never a success/stop
verdict, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "doctor", "store",
         "sizing", "targets", "pipeline", "protocol",
         "action_kinds", "availability", "sessions", "journal",
         "failures", "perceive", "windows")
WRITES = ("outcome_record", "proof", "speed_proof", "open",
          "close", "act", "run", "takeover", "handback", "stop",
          "resume", "command", "dispatch")
COMPUTER_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "speed-proof": "speed_proof", "fairness": "speed_proof",
            "view": "perceive", "screenshot": "perceive",
            "dept": "department", "caps": "capabilities",
            "list": "sessions", "kinds": "action_kinds",
            "methods": "protocol"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "session", "kind", "goal", "mission", "profile_kind",
           "state", "mode", "event", "site", "success",
           "latency_ms", "workers", "max_steps", "items",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "contains", "query", "name", "detail", "session",
        "kind", "goal", "mission", "profile_kind", "state",
        "mode", "event", "site", "tenant_id", "owner_id",
        "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = _SCOPED - {"sizing", "pipeline", "protocol",
                          "action_kinds", "availability"}
_HELP = ("Computer: Devon's own persistent desktop — sessions, "
         "perceive (eyes always allowed), one gated act, the "
         "verified run loop, owner takeover/stop. "
         "'python -m nomorals.computer status' counts, "
         "'python -m nomorals.computer sessions' redacted "
         "session rows, 'python -m nomorals.computer perceive' "
         "looks. Acting refuses under owner stop/takeover or "
         "a degraded brain; nothing is faked.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "auth_path", "frame_path",
               "frame_hash", "display", "mission", "note",
               "takeover_by", "session", "session_id", "goal",
               "summary", "windows", "last_error", "message",
               "text", "keys", "key", "argv", "xvfb_pid",
               "before_frame", "after_frame", "reason",
               "detail", "error"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def computer_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "computer",
            "error_kind": kind, "error": message,
            "provenance": "computer organ", **extra}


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
    for owner, attr in ((settings, "home_path"), (settings, "home"),
                        (context, "home_path")):
        hp = getattr(owner, attr, None) if owner else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _probe(home: Path):
    """Read-only store census; creates/empties/quarantines nothing.

    Returns (public, sessions, journal, failures) where the row
    lists stay internal — callers answer redacted/aggregate."""
    comp = home / "computer"
    sessions_file = comp / "sessions.json"
    journal_file = comp / "journal.jsonl"
    ledger_dir = home / "department_learning"
    ledger = ledger_dir / "journal.jsonl"
    snapshot = ledger_dir / "snapshot.json"
    failures_file = home / "failures" / "computer.json"
    public: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "session store + journal + frames, "
                         "shared department-learning ledger and "
                         "computer failure ledger under the home",
        "sessions": 0, "journal_rows": 0, "learning_rows": 0,
        "failure_entries": 0, "snapshot_present": False}
    sessions: list[dict[str, Any]] = []
    journal: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    if any(p.is_symlink() for p in (
            home, comp, sessions_file, journal_file, ledger_dir,
            ledger, snapshot, home / "failures", failures_file)):
        public["state"] = "symlink"
        return public, sessions, journal, failures
    if not any(p.is_file() for p in (sessions_file, journal_file,
                                     ledger, snapshot,
                                     failures_file)):
        return public, sessions, journal, failures
    public["present"] = True
    public["snapshot_present"] = snapshot.is_file()
    try:
        if sessions_file.is_file():
            doc = json.loads(sessions_file.read_text(
                encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(
                    doc.get("sessions"), dict):
                raise ValueError("session store malformed")
            for row in doc["sessions"].values():
                if not isinstance(row, dict):
                    raise ValueError("session row malformed")
                for key in ("id", "mode", "display", "state",
                            "mission", "auth_path", "takeover_by",
                            "note"):
                    if key in row and not isinstance(row[key], str):
                        raise ValueError("session row malformed")
                for key in ("owner_stop", "takeover"):
                    if key in row and not isinstance(row[key], bool):
                        raise ValueError("session row malformed")
                for key in ("width", "height", "xvfb_pid"):
                    if key in row and (isinstance(row[key], bool)
                                       or not isinstance(
                                           row[key], int)):
                        raise ValueError("session row malformed")
                for key in ("created", "last_activity"):
                    if key in row and (isinstance(row[key], bool)
                                       or not isinstance(
                                           row[key], (int, float))):
                        raise ValueError("session row malformed")
                sessions.append(row)
            sessions.sort(key=lambda r: float(r.get("created") or 0))
        for path, sink in ((journal_file, journal),
                           (ledger, None)):
            if path.is_file():
                rows = 0
                for line in path.read_text(
                        encoding="utf-8").splitlines():
                    if line.strip():
                        row = json.loads(line)
                        if not isinstance(row, dict):
                            raise ValueError("journal row malformed")
                        rows += 1
                        if sink is not None:
                            sink.append(row)
                if sink is None:
                    public["learning_rows"] = rows
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if failures_file.is_file():
            doc = json.loads(failures_file.read_text(
                encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(
                    doc.get("entries"), list):
                raise ValueError("failure ledger malformed")
            for row in doc["entries"]:
                if not isinstance(row, dict) or not all(
                        isinstance(row.get(k), str)
                        for k in ("site", "exc_type")):
                    raise ValueError("failure row malformed")
                failures.append(row)
    except (OSError, ValueError, UnicodeDecodeError):
        public["state"] = "corrupt"
        public["corrupt"] = True
        return public, [], [], []
    public["sessions"] = len(sessions)
    public["journal_rows"] = len(journal)
    public["failure_entries"] = len(failures)
    public["state"] = "ready"
    return public, sessions, journal, failures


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


def _gate_categories(reasons: Any) -> list[str]:
    cats = []
    for reason in reasons or []:
        text = str(reason).lower()
        if "owner stopped" in text or "owner stop" in text:
            cats.append("owner_stop")
        elif "taken over" in text or "takeover" in text:
            cats.append("owner_takeover")
        elif "brain" in text:
            cats.append("degraded_brain_observe_only")
        elif "session is" in text:
            cats.append("session_not_open")
        else:
            cats.append("gate_refused")
    return sorted(set(cats))


def _session_row(row: dict[str, Any]) -> dict[str, Any]:
    gate = []
    if row.get("state", "open") != "open":
        gate.append("session_not_open")
    if row.get("owner_stop"):
        gate.append("owner_stop")
    if row.get("takeover"):
        gate.append("owner_takeover")
    return {"state": row.get("state", "open"),
            "mode": row.get("mode", ""),
            "width": row.get("width", 0),
            "height": row.get("height", 0),
            "owner_stop": bool(row.get("owner_stop")),
            "takeover": bool(row.get("takeover")),
            "gate": gate, "brain_gate": "not probed on reads"}


def _validate_act_args(args: Any) -> dict[str, Any] | None:
    """Strict act args, or None (bare string never char-split)."""
    if args is None:
        return {}
    if not isinstance(args, dict):
        return None
    for key, value in args.items():
        if not isinstance(key, str):
            return None
        if key in ("x", "y", "x1", "y1", "x2", "y2", "dx", "dy",
                   "scroll_x", "scroll_y", "seconds", "delay"):
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) \
                    or not math.isfinite(float(value)):
                return None
        elif key in ("text", "keys", "key", "button"):
            if not isinstance(value, str):
                return None
        elif key == "argv":
            if isinstance(value, (str, bytes, dict)) \
                    or not isinstance(value, (list, tuple)) \
                    or not value or any(
                        not isinstance(v, str) or not v
                        for v in value):
                return None
        elif key in ("window", "pid", "clicks"):
            if isinstance(value, bool) \
                    or not isinstance(value, int) or value < 0:
                return None
            if key == "clicks" and value < 1:
                return None
        elif isinstance(value, (bytes, bytearray)):
            return None
    return dict(args)


def computer_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in COMPUTER_QUERY_ACTIONS:
        return _err("bad_input", "unknown computer action")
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
    for key in ("limit", "offset", "workers", "max_steps", "items"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    if kw.get("latency_ms") is not None and (
            isinstance(kw["latency_ms"], bool)
            or not isinstance(kw["latency_ms"], (int, float))
            or not math.isfinite(float(kw["latency_ms"]))):
        return _err("bad_input", "latency_ms must be a number")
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
    max_steps = kw.pop("max_steps", None)
    if max_steps is not None and max_steps < 0:
        return _err("bad_input",
                    "max_steps must be at least 0 (0 = no steps, "
                    "budget-exhausted, never completed)")
    items_n = kw.pop("items", None)
    if items_n is not None and items_n < 2:
        return _err("bad_input",
                    "items must be at least 2 (0/1 named, "
                    "never defaulted)")
    success = kw.pop("success", None)
    raw_args = kw.pop("args", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    session, kind = s("session"), s("kind").lower()
    goal, mission = s("goal") or text, s("mission")
    profile_kind, state, mode = s("profile_kind"), s("state"), s("mode")
    event, site = s("event"), s("site")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/computer ", "computer "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = _canon(verb), rest.strip()
        simple = {n for n in COMPUTER_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "act",
                               "run", "open", "outcome_record",
                               "speed_proof")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities",
                      "protocol", "action_kinds") and rest:
            act, contains = verb, rest
        elif verb in ("act", "run", "open"):
            return _err("bad_input",
                        f"{verb} needs structured fields "
                        "(kind/args, goal, mission), never "
                        "parsed from plain text")
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a computer command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in COMPUTER_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a computer action in text")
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
    if session and any(c in session for c in "\x00/\\ \t\r\n"):
        return _err("bad_input", "session is not valid")
    if state and state not in ("open", "closed", "lost"):
        return _err("bad_input", "state must be open|closed|lost")
    if mode and mode not in ("virtual", "host", "windows"):
        return _err("bad_input",
                    "mode must be virtual|host|windows")
    act_args = _validate_act_args(raw_args)
    if act == "act":
        from .loop import ACTION_METHODS
        if kind == "wait":
            return _err("bad_input",
                        "wait is a loop step, not a single act")
        if kind not in ACTION_METHODS:
            return _err("bad_input",
                        "act needs a kind (click|move|drag|"
                        "scroll|key|type|launch|focus|"
                        "close_window|kill)")
        if act_args is None:
            return _err("bad_input",
                        "args must be a JSON object (a bare "
                        "string is never argv/args and is never "
                        "char-split; argv is a list of strings, "
                        "coordinates are numbers, bool/'false' "
                        "is never a number)")
        if kind == "type" and not act_args.get("text"):
            return _err("bad_input", "type needs text")
        if kind == "key" and not (act_args.get("keys")
                                  or act_args.get("key")):
            return _err("bad_input", "key needs keys")
        if kind == "launch" and not act_args.get("argv"):
            return _err("bad_input",
                        "launch needs argv (a list of strings)")
    elif raw_args is not None and act_args is None:
        return _err("bad_input", "args must be a JSON object")
    if act == "run" and not goal:
        return _err("bad_input", "run needs a goal")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe, session_rows, journal_rows, failure_rows = _probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "computer store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor", "sessions",
                                 "journal", "failures",
                                 "perceive", "windows")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "computer store is damaged; refusing to "
                    "act over corruption or empty/overwrite/"
                    "quarantine it (store names the damage)",
                    store=probe)
    base = {"ok": True, "department": "computer",
            "action": act, "provenance": "computer organ"}
    from .department import CAPABILITIES, PIPELINE, SPECIALISTS
    specialists = [{"name": key, **spec}
                   for key, spec in SPECIALISTS.items()]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in COMPUTER_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.computer status",
                             "python -m nomorals.computer "
                             "sessions"]}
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
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "pipeline_stages": len(PIPELINE),
                          "actions": len(COMPUTER_QUERY_ACTIONS),
                          "sessions": probe["sessions"],
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created, no "
                                          "desktop probed or "
                                          "provisioned on "
                                          "catalog reads"},
                "reply": f"Computer: {len(SPECIALISTS)} "
                         f"specialists, {probe['sessions']} "
                         f"session(s), store {probe['state']}."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Computer store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "computer",
                                "capabilities": list(CAPABILITIES),
                                "pipeline": _sanitize(
                                    [dict(p) for p in PIPELINE],
                                    home)},
                    "reply": "Computer department: "
                             f"{len(specialists)} specialists."}
        if act == "pipeline":
            return {**base, **_page(
                _sanitize([dict(p) for p in PIPELINE], home),
                limit, offset)}
        if act == "protocol":
            from .protocol import METHODS, PROTOCOL_VERSION
            items = [{"method": m} for m in sorted(METHODS)]
            if contains:
                items = [i for i in items
                         if contains.lower() in i["method"]]
            return {**base, **_page(items, limit, offset),
                    "protocol_version": PROTOCOL_VERSION}
        if act == "action_kinds":
            from .loop import ACTION_METHODS
            items = [{"kind": k, "method": v}
                     for k, v in sorted(ACTION_METHODS.items())]
            if contains:
                items = [i for i in items
                         if contains.lower() in i["kind"]]
            return {**base, **_page(items, limit, offset)}
        if act == "sizing":
            payload = _sanitize(dept.sizing(profile_kind), home)
            payload["workers"] = dept.resolve_workers(workers)
            return {**base, "sizing": payload,
                    "reply": "Computer sizing: scheduling "
                             "adapts, capability never does."}
        if act == "availability":
            from ..core import profile as _profile
            from . import provision
            override = (os.environ.get("NM_COMPUTER_BRIDGE")
                        or "").strip()
            bridge_present = bool(
                (override and Path(override).expanduser().is_file())
                or provision.bridge_binary_path().is_file())
            payload = {
                "profile": _profile.detect_profile().kind,
                "platform": sys.platform,
                "available": None, "probed": False,
                "bridge_present": bridge_present,
                "display_present": bool(
                    os.environ.get("NM_COMPUTER_DISPLAY")
                    or os.environ.get("DISPLAY")),
                "xvfb_present": bool(provision.find_xvfb()),
                "verification": "unprobed presence only — "
                                "probing provisions; open/act "
                                "probe for real and name "
                                "unavailable, never fake it"}
            return {**base, "availability": payload,
                    "reply": "Computer availability: not probed "
                             f"(profile {payload['profile']}, "
                             "bridge "
                             f"{'present' if bridge_present else 'absent'}"
                             "); open probes for real."}
        if act == "sessions":
            rows = [_session_row(r) for r in session_rows
                    if (not state or r.get("state") == state)
                    and (not mode or r.get("mode") == mode)]
            by_state: dict[str, int] = {}
            for r in session_rows:
                by_state[r.get("state", "open")] = by_state.get(
                    r.get("state", "open"), 0) + 1
            return {**base, **_page(rows, limit, offset),
                    "by_state": by_state,
                    "owner_stopped": sum(
                        1 for r in session_rows
                        if r.get("owner_stop")),
                    "takeovers": sum(
                        1 for r in session_rows
                        if r.get("takeover")),
                    "store_state": probe["state"],
                    "reply": f"Computer sessions: {len(rows)} "
                             "redacted row(s), store "
                             f"{probe['state']}."}
        if act == "journal":
            counts: dict[str, int] = {}
            for row in journal_rows:
                if event and row.get("event") != event:
                    continue
                if session and row.get("session") != session:
                    continue
                key = str(row.get("event") or "unknown")
                counts[key] = counts.get(key, 0) + 1
            items = [{"event": k, "count": v}
                     for k, v in sorted(counts.items())]
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": "Computer journal: event counts "
                             "only, no content."}
        if act == "failures":
            counts = {}
            for row in failure_rows:
                if site and row.get("site") != site:
                    continue
                key = (row.get("site", ""), row.get("exc_type", ""))
                counts[key] = counts.get(key, 0) + 1
            items = [{"site": k[0], "exc_type": k[1], "count": v}
                     for k, v in sorted(counts.items())]
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": "Computer failures: site/type "
                             "counts only, no messages."}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                dept.metrics(), home)}
        if act == "learning":
            if probe["state"] == "missing":
                payload = {"store_state": "missing",
                           "local": _sanitize(dept.metrics(), home)}
            else:
                payload = _sanitize(dept.learning_stats(), home)
            return {**base, "learning": payload,
                    "reply": "Computer learning: success AND "
                             "failure, true labels."}
        if act == "targets":
            items = _sanitize(
                dept.evolution_targets(limit + offset), home)
            return {**base, **_page(items, limit, offset)}
        if act == "health":
            status = "degraded" if probe["corrupt"] else "ok"
            payload = {"department": "computer", "status": status,
                       "specialists": len(SPECIALISTS),
                       "pipeline_stages": len(PIPELINE),
                       "sessions": probe["sessions"],
                       "failures": probe["failure_entries"],
                       "store_state": probe["state"],
                       "metrics": _sanitize(dept.metrics(), home),
                       "lanes": _sanitize(dept.sizing(), home)}
            return {**base, "health": payload,
                    "reply": f"Computer health: {status}, store "
                             f"{probe['state']}."}
        if act in ("qa", "doctor"):
            qa = dept.qa_self_check()
            checks = [{"check": c.get("check"),
                       "ok": bool(c.get("ok"))}
                      for c in qa.get("checks") or []]
            if act == "qa":
                return {**base, **_page(checks, limit, offset),
                        "qa": {"ok": bool(qa.get("ok")),
                               "checks": checks},
                        "reply": "Computer QA: "
                                 f"{'ok' if qa.get('ok') else 'FAILED'}"
                                 f" ({sum(1 for c in checks if c['ok'])}"
                                 f"/{len(checks)} checks)."}
            payload = {"ok": bool(qa.get("ok")),
                       "qa": {"ok": bool(qa.get("ok")),
                              "checks": checks},
                       "store_state": probe["state"]}
            return {**base, "doctor": payload,
                    "reply": "Computer doctor: "
                             f"{'ok' if payload['ok'] else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "outcome_record":
            outcome = dept.record_computer_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "speed_proof":
            payload = dept.speed_proof(
                items_n if items_n is not None else 24)
            summary = {k: payload.get(k) for k in (
                "ok", "items", "sessions", "serial_s",
                "parallel_s", "speedup", "per_session_ordering",
                "owner_wait_s")}
            return {**base, "speed_proof": summary,
                    "reply": "Computer speed proof: "
                             f"{summary['speedup']}x, owner wait "
                             f"{summary['owner_wait_s']}s."}
        if act == "proof":
            payload = dept.self_proof()
            summary = {k: payload.get(k) for k in (
                "ok", "sessions", "per_session", "batch_ok",
                "batch_failed", "protocol_parallel_calls",
                "loop_status", "watch_frames",
                "corrupt_state_quarantined", "health_status",
                "elapsed_s")}
            summary["qa_ok"] = bool(
                (payload.get("qa") or {}).get("ok"))
            summary["speedup"] = (payload.get("speed")
                                  or {}).get("speedup")
            return {**base, "proof": summary,
                    "reply": "Computer standalone proof: "
                             f"{'ok' if summary['ok'] else 'FAILED'}"
                             " (isolated home, labelled fake "
                             "bridge — not a live desktop)."}
        # No session on record: name unavailable without
        # touching the service (its manager would create the
        # store dirs and record learning on a pure miss).
        if act in ("perceive", "windows", "act", "run", "close",
                   "takeover", "handback", "stop", "resume"):
            ids = [str(r.get("id") or "") for r in session_rows]
            matched = bool(ids) if not session else (
                session in ids or sum(
                    1 for i in ids if i.startswith(session)) == 1)
            if not matched:
                return _err("unavailable",
                            f"computer {act} unavailable "
                            "(no desktop session on record; "
                            "open one first, nothing faked)")
        if act in ("act", "run"):
            # Store gate first: hands bound means refused
            # without reconciling/provisioning a driver first.
            rows = session_rows
            if session:
                exact = [r for r in rows
                         if str(r.get("id") or "") == session]
                pref = [r for r in rows if str(
                    r.get("id") or "").startswith(session)]
                row = exact[0] if exact else (
                    pref[0] if len(pref) == 1 else {})
            else:
                open_rows = [r for r in rows
                             if r.get("state") == "open"]
                row = (max(open_rows, key=lambda r: float(
                    r.get("last_activity") or r.get("created")
                    or 0)) if open_rows else rows[-1])
            gate = _session_row(row)["gate"]
            if gate:
                return _err("refused",
                            f"computer {act} refused by the "
                            "owner gate (hands bound, eyes "
                            "free)", gate=gate,
                            run_status="gate_refused"
                            if act == "run" else None)
        # Real desktop surface via the service facade.
        from .service import ComputerService
        from .sessions import ComputerSessionManager
        manager = ComputerSessionManager(home=home)
        svc = ComputerService(context=context, manager=manager)
        if context is not None:
            manager.brain_probe = svc._brain_ok
        if act == "perceive":
            out = svc.perceive(session)
            if not out.get("ok"):
                return _err("unavailable",
                            "computer perceive unavailable "
                            "(no open session or driver did "
                            "not answer; nothing faked)")
            payload = {"width": out.get("width"),
                       "height": out.get("height"),
                       "window_count": len(out.get("windows")
                                           or []),
                       "focused_present": bool(
                           out.get("focused_id")),
                       "pointer": _sanitize(
                           out.get("pointer") or {}, home)}
            return {**base, "perception": payload,
                    "reply": f"Computer perceive: "
                             f"{payload['width']}x"
                             f"{payload['height']}, "
                             f"{payload['window_count']} "
                             "window(s) (titles/frame withheld)."}
        if act == "windows":
            out = svc.windows(session)
            if not out.get("ok"):
                return _err("unavailable",
                            "computer windows unavailable "
                            "(no open session or driver did "
                            "not answer; nothing faked)")
            payload = {"window_count": len(out.get("windows")
                                           or []),
                       "focused_present": bool(
                           out.get("focused_id"))}
            return {**base, "windows_summary": payload,
                    "reply": f"Computer windows: "
                             f"{payload['window_count']} "
                             "window(s) (titles withheld)."}
        if act == "open":
            out = svc.open(mission=mission)
            if not out.get("ok"):
                return _err("unavailable",
                            "computer open unavailable on this "
                            "host/profile (named, not faked)")
            row = _session_row(out.get("session") or {})
            return {**base, "session_summary": row,
                    "reply": "Computer session opened "
                             f"({row['mode']}, {row['state']})."}
        if act in ("close", "takeover", "handback", "stop",
                   "resume"):
            fn = {"close": svc.close, "takeover": svc.takeover,
                  "handback": svc.handback, "stop": svc.stop,
                  "resume": svc.resume}[act]
            out = fn(session)
            if not out.get("ok"):
                return _err("unavailable",
                            f"computer {act} unavailable "
                            "(no such/open session; nothing "
                            "faked)")
            row = _session_row(out.get("session") or {})
            return {**base, "session_summary": row,
                    "gate": _gate_categories(out.get("gate")),
                    "reply": f"Computer {act}: session "
                             f"{row['state']}, gate "
                             f"{row['gate'] or 'hands free'}."}
        if act == "act":
            out = svc.act(kind, act_args, session)
            if not out.get("ok"):
                if out.get("gate"):
                    return _err(
                        "refused",
                        "computer act refused by the owner "
                        "gate (hands bound, eyes free)",
                        gate=_gate_categories(out.get("gate")))
                return _err("unavailable",
                            "computer act unavailable (no open "
                            "session or driver refused; "
                            "nothing faked)")
            return {**base, "acted": True, "kind": kind,
                    "reply": f"Computer act: {kind} done "
                             "(result content withheld)."}
        if act == "run":
            out = svc.run(goal, session,
                          max_steps=(25 if max_steps is None
                                     else max_steps))
            status = out.get("status") or (
                "completed" if out.get("ok") else "unavailable")
            report = out.get("report") or ""
            steps = report.count("\n  ") if isinstance(
                report, str) else 0
            if status == "gate_refused":
                return _err("refused",
                            "computer run refused by the owner "
                            "gate (hands bound, eyes free)",
                            run_status=status)
            if status == "unavailable" or (
                    not out.get("ok") and status not in (
                        "budget_exhausted", "failed")):
                return _err("unavailable",
                            "computer run unavailable (no "
                            "wired brain or no open session; "
                            "nothing faked)",
                            run_status=status)
            return {**base, "run_status": status,
                    "completed": status == "completed",
                    "steps_reported": steps,
                    "reply": f"Computer run: {status} "
                             "(goal/report content withheld)."}
    except OSError:
        return _err("unavailable", "computer store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"computer organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown computer action")


def format_computer_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Computer: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Computer {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("kind") or item.get("method")
                         or item.get("event") or item.get("site")
                         or item.get("state") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Computer {act}: ok"


__all__ = ["COMPUTER_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "computer_is_write", "computer_query",
           "format_computer_query"]
