"""Console parity query: one validated composition.

Wave 278. Delegates to the console organ: the department
corporation (specialists, lanes, metrics, learning, QA,
standalone proof), dashboard/views/cockpit/termux rendering
over a caller snapshot, console-native commands + discovery
(registry search/completion/help), themes/banner/avatar,
widgets/palette, transcript export, the failure ledger,
DebugHub telemetry, alert policy, the cost meter and session
recording. Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and answer counts/
catalogue only; content, filters and every write are POST-only
at the endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.console`` (legacy demo/doctor/health/
json/tool-spec JSON shapes preserved), the ``console_department``
brain tool (legacy health/metrics/learning/qa shapes preserved)
and ``nomorals.console.tools`` (legacy verbs preserved) delegate
here. There is no ``nm`` console verb and no chat ``/console``
verb in the tree, so none is faked here; the plain-words surface
is the ``command`` action (``console status``,
``/console themes``).

Honest provenance: durable state is the failure ledger
(``<home>/failures/console.json``, the organ's failure store),
recordings under ``<home>/data/console/recordings`` and exports
under ``<home>/data/console/exports`` (both confined by name —
the console-native ``export <path>`` arbitrary-path form, the
fullscreen ``console`` command, ``dashboard --watch`` and
``clear`` are terminal-only and refused in words on this
surface, never faked); outcomes land in the shared
department-learning ledger. Missing stores read empty and are
labelled missing — reads create nothing; ``recording_save`` /
``export`` / ``failure_record`` create theirs. A corrupt
failure ledger or recording is named by scoped ``store``,
blocks its reads/writes, and is never emptied or overwritten
by this surface (the organ's tolerant load would silently
empty it, so this surface probes first); a symlinked
store/home is refused for actions that touch it. ``theme_set``
and a ``theme`` run switch the process-local
``NM_CONSOLE_THEME`` only and say so — nothing persists it.
``alerts`` mode=decision runs the real policy with no channel
sender wired here: the decision is real, delivery is named
absent, never faked. Snapshot/state/events/entries are
caller-supplied transforms: they persist nothing. A blank
NM_HOME never means the working directory. Falsy-zero
semantics are named per field: ``width`` 0 = unlimited
transcript lines, ``seed`` 0 is a real tip seed, ``tokens`` /
``ngn`` / ``value`` / ``latency_ms`` 0 are real, ``window_s``
0 = the empty cost window, ``workers`` 0 = sized to the work,
``color`` false renders plain. Validation runs before any
store touch; no absolute path, tenant/owner id or content
text is echoed in errors or catalog reads.

Controls audit (no moral/artificial limits): nothing gates the
owner's commands, themes, widths, workers or recording count;
the no-black/no-red palette is the owner's own chosen law in
the organ, not a gate added here. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, confined export/recording names, symlink/corrupt-
store refusal, terminal-only verbs refused rather than
half-run, strict types (a bare string is never char-split into
commands/queries/views, ``"false"`` is never a boolean, bool
is never a count).
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "department", "health", "metrics",
         "learning", "qa", "doctor", "store", "commands",
         "search", "themes", "views", "dashboard", "banner",
         "widgets", "transcript", "failures", "debug",
         "alerts", "cost", "recording_load")
WRITES = ("run", "theme_set", "export", "recording_save",
          "failure_record", "outcome_record", "proof",
          "command", "dispatch")
CONSOLE_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "stats": "store",
            "complete": "search", "theme": "themes",
            "avatar": "banner", "tip": "banner",
            "cockpit": "dashboard", "termux": "dashboard",
            "palette": "widgets", "lanes": "store",
            "events": "store", "event_stats": "store",
            "plain_summary": "dashboard",
            "run_many": "run", "save": "recording_save",
            "load": "recording_load"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "mode", "style", "format", "title", "organ",
           "severity", "role", "label", "snapshot", "state",
           "events", "entries", "rows", "values", "commands",
           "queries", "prefixes", "views", "adapters",
           "labels", "headers", "success", "color",
           "battery_low", "owner", "workers", "width", "seed",
           "tokens", "value", "ngn", "window_s", "latency_ms",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "mode", "style", "format", "title", "organ", "severity",
        "role", "label", "tenant_id", "owner_id", "actor_id"}
_BOOL = {"success", "color", "battery_low", "owner"}
_INT = {"limit", "offset", "workers", "width", "seed", "tokens"}
_NUM = {"value", "ngn", "window_s", "latency_ms"}
_STR_LISTS = ("commands", "queries", "prefixes", "views",
              "adapters", "labels", "headers")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_VIEWS = ("status", "games", "jobs", "brain", "debug",
          "adapters", "health", "top")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_HELP = ("Console: Devon's terminal surface — dashboard, "
         "commands, themes, widgets, transcript, failures. "
         "'python -m nomorals.console status' counts, "
         "'python -m nomorals.console themes' lists themes, "
         "'console search dash' finds commands.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "_handler"}
_TERMINAL_ONLY = {"console", "clear", "cls", "export"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def console_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "console",
            "error_kind": kind, "error": message,
            "provenance": "console organ", **extra}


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


def _failure_file(home: Path) -> Path:
    return home / "failures" / "console.json"


def _recordings(home: Path) -> Path:
    return home / "data" / "console" / "recordings"


def _exports(home: Path) -> Path:
    return home / "data" / "console" / "exports"


def _probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties nothing."""
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "console failure ledger + recordings/"
                         "exports under the home data root",
        "failures": 0, "failure_total": 0, "recordings": 0,
        "exports": 0, "corrupt_files": 0}
    chain = (home, home / "failures", _failure_file(home),
             home / "data", home / "data" / "console",
             _recordings(home), _exports(home))
    if any(p.is_symlink() for p in chain):
        probe["state"] = "symlink"
        return probe
    present = False
    ledger = _failure_file(home)
    if ledger.is_file():
        present = True
        try:
            doc = json.loads(ledger.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(
                    doc.get("entries", []), list):
                raise ValueError("ledger is not an object")
            probe["failures"] = len(doc.get("entries", []))
            total = doc.get("total", probe["failures"])
            probe["failure_total"] = int(total) \
                if isinstance(total, int) \
                and not isinstance(total, bool) \
                else probe["failures"]
        except (OSError, ValueError, UnicodeDecodeError):
            probe["corrupt_files"] += 1
    for key, root, suffix in (("recordings", _recordings(home),
                               ".json"),
                              ("exports", _exports(home), ".txt")):
        if root.is_dir():
            present = True
            try:
                files = sorted(root.glob(f"*{suffix}"))
            except OSError:
                probe["corrupt_files"] += 1
                continue
            if any(p.is_symlink() for p in files):
                probe["state"] = "symlink"
                return probe
            probe[key] = sum(1 for p in files if p.is_file())
            if key == "recordings":
                for path in files:
                    if not path.is_file():
                        continue
                    try:
                        rows = json.loads(
                            path.read_text(encoding="utf-8"))
                        if not isinstance(rows, list):
                            raise ValueError("not a list")
                    except (OSError, ValueError,
                            UnicodeDecodeError):
                        probe["corrupt_files"] += 1
    probe["present"] = present
    if probe["corrupt_files"]:
        probe["state"] = "corrupt"
        probe["corrupt"] = True
    elif present:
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


def _str_list(value: Any, label: str) -> list[str] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)) or any(
            not isinstance(v, str) for v in value):
        return _err("bad_input",
                    f"{label} must be a list of strings, "
                    "never a bare string")
    return list(value)


def _jsonish(value: Any, depth: int = 0) -> bool:
    if depth > 12:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_jsonish(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str)
                   and _jsonish(v, depth + 1)
                   for k, v in value.items())
    return False


def _mapping(value: Any, label: str) -> dict[str, Any] | dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not _jsonish(value):
        return _err("bad_input",
                    f"{label} must be a JSON object")
    return dict(value)


def _events(value: Any) -> list[dict[str, Any]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "events must be a list of objects, "
                    "never a bare string")
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) or set(row) - {
                "seq", "ts", "kind", "payload"} \
                or not _jsonish(row):
            return _err("bad_input",
                        "each event must be an object with "
                        "seq/ts/kind/payload fields only")
        if row.get("kind") is not None and not isinstance(
                row["kind"], str):
            return _err("bad_input", "event kind must be a string")
        for key in ("seq", "ts"):
            if row.get(key) is not None and (
                    isinstance(row[key], bool)
                    or not isinstance(row[key], (int, float))):
                return _err("bad_input",
                            f"event {key} must be a number")
        rows.append(dict(row))
    return rows


def _entries(value: Any) -> list[dict[str, Any]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "entries must be a list of objects, "
                    "never a bare string")
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) or set(row) - {
                "organ", "tokens", "ngn", "ts", "label", "value"}:
            return _err("bad_input",
                        "each entry must be an object with "
                        "known fields only")
        rows.append(dict(row))
    return rows


def _numbers(value: Any, label: str) -> list[float] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)) \
            or any(isinstance(v, bool)
                   or not isinstance(v, (int, float))
                   or not math.isfinite(float(v)) for v in value):
        return _err("bad_input",
                    f"{label} must be a list of numbers, "
                    "never a bare string")
    return [float(v) for v in value]


def _rows(value: Any) -> list[list[Any]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "rows must be a list of lists, "
                    "never a bare string")
    rows: list[list[Any]] = []
    for row in value:
        if isinstance(row, str) or not isinstance(
                row, (list, tuple)) or any(
                isinstance(v, bool) or not isinstance(
                    v, (str, int, float))
                or (isinstance(v, float)
                    and not math.isfinite(v)) for v in row):
            return _err("bad_input",
                        "each row must be a list of strings "
                        "or numbers")
        rows.append(list(row))
    return rows


def _confined_name(name: str) -> bool:
    return bool(_NAME_RE.match(name)) and ".." not in name


def console_query(action: Any = "status", *, context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in CONSOLE_QUERY_ACTIONS:
        return _err("bad_input", "unknown console action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _BOOL & set(kw):
        if kw[key] is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    lists: dict[str, list[str]] = {}
    for label in _STR_LISTS:
        checked = _str_list(kw.pop(label, None), label)
        if isinstance(checked, dict):
            return checked
        lists[label] = checked
    snapshot = _mapping(kw.pop("snapshot", None), "snapshot")
    if snapshot.get("ok") is False \
            and snapshot.get("department") == "console" \
            and "error_kind" in snapshot:
        return snapshot
    state = _mapping(kw.pop("state", None), "state")
    if state.get("ok") is False \
            and state.get("department") == "console" \
            and "error_kind" in state:
        return state
    events_in = _events(kw.pop("events", None))
    if isinstance(events_in, dict):
        return events_in
    entries_in = _entries(kw.pop("entries", None))
    if isinstance(entries_in, dict):
        return entries_in
    values_in = _numbers(kw.pop("values", None), "values")
    if isinstance(values_in, dict):
        return values_in
    rows_in = _rows(kw.pop("rows", None))
    if isinstance(rows_in, dict):
        return rows_in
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
    width = kw.pop("width", None)
    seed = kw.pop("seed", None)
    tokens = kw.pop("tokens", None)
    if tokens is not None and tokens < 0:
        return _err("bad_input", "tokens must be at least 0")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    value = kw.pop("value", None)
    ngn = kw.pop("ngn", None)
    if ngn is not None and ngn < 0:
        return _err("bad_input", "ngn must be at least 0")
    window_s = kw.pop("window_s", None)
    if window_s is not None and window_s < 0:
        return _err("bad_input",
                    "window_s must be at least 0 (0 = the "
                    "empty window)")
    success = kw.pop("success", None)
    color = kw.pop("color", None)
    battery_low = bool(kw.pop("battery_low", None))
    owner = bool(kw.pop("owner", None))

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = kw.pop("text", None) or kw.pop("args", None) or ""
    query_text = s("query")
    contains = s("contains")
    name, detail = s("name"), s("detail")
    mode = s("mode").lower()
    style = s("style").lower()
    fmt = s("format").lower()
    title = s("title")
    organ, severity = s("organ"), s("severity").lower()
    role, label = s("role").lower(), s("label")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/console ", "console "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in CONSOLE_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "run",
                               "search", "themes", "banner",
                               "commands", "specialists",
                               "capabilities", "theme_set",
                               "export", "recording_save",
                               "recording_load",
                               "failure_record",
                               "outcome_record", "widgets",
                               "transcript", "cost", "alerts",
                               "debug", "dashboard", "views")}
        if verb in simple and not rest:
            act = verb
        elif verb == "run" and rest:
            act, text = verb, rest
        elif verb == "search" and rest:
            act, query_text = verb, rest
        elif verb in ("themes", "commands", "specialists",
                      "capabilities") and rest:
            act, contains = verb, rest
        elif verb == "banner" and rest:
            act, style = verb, rest.split()[0].lower()
        elif verb in ("theme_set", "export", "recording_load") \
                and rest:
            act, name = verb, rest.split()[0]
        elif verb == "dashboard" and rest:
            act, mode = verb, rest.split()[0].lower()
        elif not text.strip():
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a console command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in CONSOLE_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a console action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label_, val in (("tenant_id", tenant_id),
                        ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label_} is not valid")
    if name and (len(name) > 512
                 or any(ord(c) < 32 for c in name)):
        return _err("bad_input", "name is not valid")
    if act == "run" and not (text.strip() or lists["commands"]):
        return _err("bad_input", "run needs text or commands")
    if act == "run":
        for line in ([text] if text.strip() else []) \
                + lists["commands"]:
            parts = line.strip().split()
            if not parts:
                return _err("bad_input",
                            "each command must be non-empty")
            verb = parts[0].lower().lstrip("/")
            if verb in _TERMINAL_ONLY or (
                    verb in ("dashboard", "dash")
                    and any(a in ("--watch", "-w", "watch")
                            for a in parts[1:])):
                return _err(
                    "refused",
                    "that console verb is terminal-only "
                    "(fullscreen/watch/clear/arbitrary-path "
                    "export) and is not run or faked on this "
                    "surface; export is the confined action")
    if act in ("theme_set", "export", "recording_save",
               "recording_load") and not name:
        return _err("bad_input", f"{act} needs a name")
    if act in ("export", "recording_save", "recording_load") \
            and not _confined_name(name):
        return _err("bad_input",
                    "name must be a plain confined name, "
                    "never a path")
    if act == "recording_save" and not events_in:
        return _err("bad_input", "recording_save needs events")
    if act == "failure_record" and not (name and text.strip()):
        return _err("bad_input",
                    "failure_record needs name (site) and "
                    "text (message)")
    if act == "outcome_record" and not (
            name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    if act == "search" and not (
            query_text or lists["queries"]
            or lists["prefixes"]):
        return _err("bad_input",
                    "search needs query, queries or prefixes")
    if act == "views":
        wanted = lists["views"] or ["status", "jobs", "health"]
        if any(v.lower() not in _VIEWS for v in wanted):
            return _err("bad_input",
                        "views must be known dashboard views")
        lists["views"] = [v.lower() for v in wanted]
    if width is not None and width < 0:
        return _err("bad_input",
                    "width must be at least 0 (0 = unlimited "
                    "transcript lines)")
    if act in ("widgets", "dashboard") and width == 0:
        return _err("bad_input",
                    "width must be at least 1 here (0 = "
                    "unlimited is transcript only)")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _probe(home)
    touches = act in ("store", "failures", "failure_record",
                      "recording_save", "recording_load",
                      "export")
    if touches and probe["state"] == "symlink":
        return _err("refused",
                    "console store must not be a symlink")
    if probe["corrupt"] and act in (
            "failures", "failure_record", "recording_save",
            "recording_load", "export"):
        return _err("unavailable",
                    "a console store file is damaged; "
                    "refusing to read or write over "
                    "corruption or empty/overwrite it "
                    "(store names the damage)")
    base = {"ok": True, "department": "console", "action": act,
            "provenance": "console organ"}
    from . import department as dept
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in CONSOLE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.console status",
                             "python -m nomorals.console themes",
                             "console search dash"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [{"specialist": key, **val}
                 for key, val in dept.SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .tools import ACTIONS as tool_actions

        caps = sorted(set(dept.tool_spec()["actions"])
                      | set(tool_actions)
                      | set(CONSOLE_QUERY_ACTIONS))
        items = [{"capability": cap} for cap in caps]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        from .discovery import CommandRegistry
        from .themes import list_themes, theme_name

        registry = CommandRegistry()
        loaded = registry.load_from_console()
        return {**base,
                "stats": {"specialists": len(dept.SPECIALISTS),
                          "actions": len(CONSOLE_QUERY_ACTIONS),
                          "commands": loaded,
                          "themes": len(list_themes()),
                          "theme": theme_name(),
                          "store_state": probe["state"],
                          "failures": probe["failure_total"],
                          "recordings": probe["recordings"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Console: {len(dept.SPECIALISTS)} "
                         f"specialists, {loaded} commands, "
                         f"theme {theme_name()}, store "
                         f"{probe['state']}."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        if act == "store":
            return {**base, "store": probe,
                    "lanes": _sanitize(dept.lane_stats(workers),
                                       home),
                    "events": dept.event_stats(),
                    "reply": f"Console store: {probe['state']}, "
                             f"{probe['failure_total']} "
                             f"failure(s), "
                             f"{probe['recordings']} "
                             "recording(s)."}
        if act == "department":
            items = [{"specialist": key, **val}
                     for key, val in dept.SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset),
                    "tool_spec": _sanitize(dept.tool_spec(), home),
                    "reply": "Console department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(snapshot or None),
                                home)
            return {**base, "health": payload,
                    "store_state": probe["state"],
                    "reply": "Console health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            qa = _sanitize(dept.qa_self_check(), home)
            payload = _sanitize(dept.health(snapshot or None),
                                home)
            return {**base, "doctor": {"qa": qa,
                                       "health": payload},
                    "store_state": probe["state"],
                    "reply": "Console doctor: "
                             f"{'ok' if qa.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Console learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Console QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Console standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic panels/commands; "
                             "proof of the organ, not of a "
                             "live terminal)."}
        if act == "commands":
            from .discovery import CommandRegistry

            registry = CommandRegistry()
            registry.load_from_console()
            if name:
                help_text = registry.help_for(name)
                if help_text is None:
                    return _err("not_found",
                                "no such console command")
                return {**base, "command": name.lower(),
                        "help": help_text,
                        "reply": help_text}
            items = [{"command": entry.name, "help": entry.help,
                      "usage_count": entry.usage_count}
                     for entry in sorted(
                         registry._entries.values(),
                         key=lambda e: e.name)]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["command"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Console commands: {len(items)}."}
        if act == "search":
            from .discovery import CommandRegistry

            registry = CommandRegistry()
            registry.load_from_console()
            if mode == "complete" or lists["prefixes"]:
                prefixes = lists["prefixes"] or [query_text]
                found = dept.complete_many(
                    prefixes, workers=workers or None)
                items = [{"prefix": p, "candidates": found.get(p, [])}
                         for p in prefixes]
                return {**base, **_page(items, limit, offset),
                        "reply": "Completion: "
                                 f"{sum(len(i['candidates']) for i in items)}"
                                 " candidate(s)."}
            if mode not in ("", "search"):
                return _err("bad_input",
                            "mode must be search or complete")
            queries = lists["queries"] or [query_text]
            found = dept.search_many(
                registry, queries, limit=limit + offset,
                workers=workers or None)
            items = [{"query": q, "hits": found.get(q, [])}
                     for q in queries]
            return {**base, **_page(items, limit, offset),
                    "reply": "Search: "
                             f"{sum(len(i['hits']) for i in items)}"
                             " hit(s)."}
        if act == "themes":
            from .themes import (describe_theme, get_theme,
                                 list_themes, theme_name,
                                 theme_preview, validate_theme)

            if name:
                want = name.lower()
                if want not in list_themes():
                    return _err("not_found", "no such theme")
                return {**base, "theme": want,
                        "active": theme_name(),
                        "describe": describe_theme(want),
                        "problems": validate_theme(
                            get_theme(want)),
                        "preview": theme_preview(
                            want, color=color),
                        "reply": f"Theme {want}."}
            items = [{"theme": t, "active": t == theme_name()}
                     for t in list_themes()]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["theme"].lower()]
            return {**base, **_page(items, limit, offset),
                    "active": theme_name(),
                    "reply": f"Themes: {len(items)}, active "
                             f"{theme_name()}."}
        if act == "theme_set":
            from .themes import list_themes

            want = name.lower()
            if want not in list_themes():
                return _err("not_found", "no such theme")
            os.environ["NM_CONSOLE_THEME"] = want
            return {**base, "theme": want, "persisted": False,
                    "reply": f"Theme → {want} (process-local "
                             "NM_CONSOLE_THEME; not persisted)."}
        if act == "views":
            rendered = dept.render_views_many(
                snapshot, lists["views"],
                workers=workers or None, owner=owner,
                color=color)
            items = [{"view": v, "text": rendered.get(v, "")}
                     for v in lists["views"]]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Views: {len(rendered)}/"
                             f"{len(lists['views'])} rendered."}
        if act == "dashboard":
            return _dashboard(base, mode or "dashboard",
                              snapshot, state, width, color,
                              battery_low, home)
        if act == "banner":
            return _banner(base, mode, style, lists["adapters"],
                           seed, color, title)
        if act == "widgets":
            return _widgets(base, mode or "sparkline", text,
                            values_in, rows_in, lists, width,
                            value, label, title, role, color)
        if act == "transcript":
            from .transcript import (export_transcript,
                                     transcript_stats)

            fmt_want = fmt or "markdown"
            if fmt_want not in ("markdown", "json", "plain"):
                return _err("bad_input",
                            "format must be markdown, json "
                            "or plain")
            rendered = export_transcript(
                events_in, format=fmt_want,
                title=title or "console session",
                width=width or 0)
            return {**base, "transcript": rendered,
                    "format": fmt_want,
                    "stats": transcript_stats(events_in),
                    "reply": f"Transcript ({fmt_want}): "
                             f"{len(events_in)} event(s)."}
        if act == "failures":
            from .failures import (failure_count, format_failures,
                                   recent_failures)

            rows = recent_failures(limit + offset)
            items = [{"ts": f.ts, "site": f.site,
                      "exc_type": f.exc_type,
                      "message": f.message} for f in rows]
            return {**base, **_page(items, limit, offset),
                    "failure_total": failure_count(),
                    "store_state": probe["state"],
                    "render": format_failures(limit),
                    "reply": f"Failures: {failure_count()} "
                             "recorded."}
        if act == "failure_record":
            from .failures import failure_count, record_failure

            record_failure(name, RuntimeError(text.strip()))
            return {**base, "recorded": True,
                    "failure_total": failure_count(),
                    "reply": "Failure recorded in the console "
                             "ledger."}
        if act == "debug":
            return _debug(base, mode or "stats", query_text,
                          limit, offset, home)
        if act == "alerts":
            from .alerts import AlertPolicy

            policy = AlertPolicy()
            if mode == "decision":
                sev = severity or "info"
                if not text.strip():
                    return _err("bad_input",
                                "alerts decision needs text")
                sent = policy.send_alert(sev, text.strip(),
                                         None)
                rule = policy.rule_for(sev)
                return {**base, "severity": sev,
                        "decision": "send" if sent
                        else "suppressed",
                        "channels": list(rule.channels),
                        "throttle_s": rule.throttle_s,
                        "delivered": {},
                        "reply": "Alert policy decision made; "
                                 "no channel sender is wired "
                                 "on this surface, so nothing "
                                 "was delivered."}
            if mode not in ("", "rules"):
                return _err("bad_input",
                            "mode must be rules or decision")
            from .alerts import DEFAULT_POLICY

            items = [{"severity": sev,
                      "channels": list(channels),
                      "throttle_s": throttle}
                     for sev, (channels, throttle)
                     in sorted(DEFAULT_POLICY.items())]
            if severity:
                rule = policy.rule_for(severity)
                items = [{"severity": severity,
                          "channels": list(rule.channels),
                          "throttle_s": rule.throttle_s}]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Alert policy: {len(items)} "
                             "severity rule(s)."}
        if act == "cost":
            from .costmeter import CostMeter

            meter = CostMeter()
            rows = list(entries_in)
            if organ or tokens is not None or ngn is not None:
                rows.append({"organ": organ or "console",
                             "tokens": tokens or 0,
                             "ngn": ngn or 0.0})
            for row in rows:
                row_organ = row.get("organ")
                row_tokens = row.get("tokens", 0)
                row_ngn = row.get("ngn", 0.0)
                if not isinstance(row_organ, str) \
                        or not row_organ.strip() \
                        or isinstance(row_tokens, bool) \
                        or not isinstance(row_tokens, int) \
                        or row_tokens < 0 \
                        or isinstance(row_ngn, bool) \
                        or not isinstance(row_ngn, (int, float)) \
                        or not math.isfinite(float(row_ngn)) \
                        or row_ngn < 0:
                    return _err("bad_input",
                                "each cost entry needs organ, "
                                "tokens >= 0 and ngn >= 0")
                meter.record_cost(row_organ.strip(), row_tokens,
                                  float(row_ngn))
            per = meter.per_organ(window_s=window_s)
            items = [per[key].to_dict() for key in sorted(per)]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["organ"].lower()]
            return {**base, **_page(items, limit, offset),
                    "total_tokens": meter.total_tokens(
                        window_s=window_s),
                    "total_ngn": round(meter.total_ngn(
                        window_s=window_s), 4),
                    "total_calls": meter.total_calls(
                        window_s=window_s),
                    "per_hour_ngn": round(meter.total_per_hour(
                        window_s=window_s), 4),
                    "render": meter.render(window_s=window_s),
                    "reply": f"Cost: {meter.total_tokens(window_s=window_s)}"
                             " token(s) across "
                             f"{len(items)} organ(s)."}
        if act == "recording_save":
            from .recording import SessionRecorder

            recorder = SessionRecorder(max_events=0)
            for row in events_in:
                recorder.record_event(
                    str(row.get("kind") or "event"),
                    row.get("payload"),
                    ts=float(row["ts"]) if isinstance(
                        row.get("ts"), (int, float)) else None)
            root = _recordings(home)
            root.mkdir(parents=True, exist_ok=True)
            if root.is_symlink():
                return _err("refused",
                            "console store must not be a symlink")
            target = root / f"{name}.json"
            if target.is_symlink():
                return _err("refused",
                            "recording must not be a symlink")
            recorder.save(target)
            return {**base, "recording": name,
                    "events": len(recorder),
                    "stats": recorder.stats(),
                    "reply": f"Recording saved: "
                             f"{len(recorder)} event(s)."}
        if act == "recording_load":
            from .recording import SessionRecorder
            from .transcript import transcript_stats

            target = _recordings(home) / f"{name}.json"
            if target.is_symlink():
                return _err("refused",
                            "recording must not be a symlink")
            if not target.is_file():
                return _err("not_found", "no such recording")
            try:
                recorder = SessionRecorder.load(target)
            except (OSError, ValueError, UnicodeDecodeError):
                return _err("unavailable",
                            "that recording is damaged; "
                            "refusing to read over corruption")
            rows = recorder.events()
            return {**base, **_page(rows, limit, offset),
                    "recording": name,
                    "stats": transcript_stats(rows),
                    "reply": f"Recording: {len(rows)} event(s)."}
        if act == "export":
            from .dashboard import render_summary
            from .palette import strip_ansi

            root = _exports(home)
            root.mkdir(parents=True, exist_ok=True)
            if root.is_symlink():
                return _err("refused",
                            "console store must not be a symlink")
            target = root / f"{name}.txt"
            if target.is_symlink():
                return _err("refused",
                            "export must not be a symlink")
            body = strip_ansi(render_summary(
                snapshot, color=False))
            body += "\n\n── raw snapshot ──\n" \
                + json.dumps(snapshot, indent=2,
                             sort_keys=True, default=str) + "\n"
            tmp = target.with_name(f".{target.name}.tmp")
            tmp.write_text(body, encoding="utf-8")
            tmp.replace(target)
            return {**base, "export": name,
                    "bytes": len(body.encode("utf-8")),
                    "reply": "Exported the dashboard snapshot "
                             "to the confined console exports "
                             "store."}
        if act == "run":
            from .commands import ConsoleCommands

            handler = ConsoleCommands(lambda: snapshot)
            if lists["commands"]:
                results = dept.run_commands_many(
                    handler.handle, lists["commands"],
                    workers=workers or None, owner=True)
                items = [_sanitize(
                    {"index": r["index"], "ok": r["ok"],
                     "output": r.get("output"),
                     "error": r.get("error", "")}, home)
                    for r in results]
                unknown = [i for i in items
                           if i["ok"] and i["output"] is None]
                return {**base, **_page(items, limit, offset),
                        "unknown": len(unknown),
                        "reply": f"Ran {len(items)} command(s)"
                                 f"{f'; {len(unknown)} not console commands (would flow to the brain)' if unknown else ''}."}
            output = handler.handle(text.strip())
            if output is None:
                return _err("not_found",
                            "not a console command (it would "
                            "flow to the brain; no brain is "
                            "wired on this surface)")
            return {**base, "output": _sanitize(output, home),
                    "reply": _sanitize(output, home)}
    except OSError:
        return _err("unavailable", "console store is unwritable")
    except ValueError:
        return _err("bad_input",
                    "console organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"console organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown console action")


def _dashboard(base: dict[str, Any], mode: str,
               snapshot: dict[str, Any], state: dict[str, Any],
               width: int | None, color: bool | None,
               battery_low: bool,
               home: Path) -> dict[str, Any]:
    if mode in ("dashboard", "status_line", "summary",
                "statusbar", "plain"):
        from .dashboard import (render_dashboard, render_status_line,
                                render_statusbar, render_summary)
        from .transcript import plain_summary

        if mode == "dashboard":
            rendered = render_dashboard(
                snapshot, color=color, width=width)
        elif mode == "status_line":
            rendered = render_status_line(snapshot)
        elif mode == "summary":
            rendered = render_summary(snapshot, color=color)
        elif mode == "statusbar":
            rendered = render_statusbar(snapshot, color=color)
        else:
            rendered = plain_summary(snapshot, width=width or 0)
        return {**base, "mode": mode, "render": rendered,
                "reply": rendered}
    if mode == "termux":
        from .termux import render as termux_render

        rendered = termux_render(state or snapshot,
                                 battery_low=battery_low,
                                 width=width)
        return {**base, "mode": mode, "render": rendered,
                "reply": rendered}
    if mode == "cockpit":
        from .cockpit import Cockpit

        src = state or snapshot
        for key in ("missions", "organs", "ledger"):
            if src.get(key) is not None and (
                    isinstance(src[key], str)
                    or not isinstance(src[key], list)
                    or any(not isinstance(r, dict)
                           for r in src[key])):
                return _err("bad_input",
                            f"state {key} must be a list of "
                            "objects")
        for key in ("browser", "budget"):
            if src.get(key) is not None and not isinstance(
                    src[key], dict):
                return _err("bad_input",
                            f"state {key} must be an object")
        cockpit = Cockpit(
            missions=src.get("missions"), organs=src.get("organs"),
            browser_status=src.get("browser"),
            ledger=src.get("ledger"), budget=src.get("budget"))
        rendered = cockpit.render()
        return {**base, "mode": mode, "render": rendered,
                "missions": len(cockpit.missions()),
                "organs": len(cockpit.organs()),
                "controls_wired": False,
                "reply": rendered}
    return _err("bad_input",
                "mode must be dashboard, status_line, summary, "
                "statusbar, plain, termux or cockpit")


def _banner(base: dict[str, Any], mode: str, style: str,
            adapters: list[str], seed: int | None,
            color: bool | None, title: str) -> dict[str, Any]:
    if mode == "tip":
        from .banner import tip_of_the_day

        tip = tip_of_the_day(seed)
        return {**base, "mode": mode, "tip": tip,
                "reply": f"💡 {tip}"}
    if mode == "avatar":
        from .avatar import (avatar_size, list_avatar_styles,
                             render_avatar)

        want = style or "mini"
        if want not in list_avatar_styles():
            return _err("bad_input", "unknown avatar style")
        rendered = render_avatar(want, color=color)
        width_, height = avatar_size(want)
        return {**base, "mode": mode, "style": want,
                "size": {"width": width_, "height": height},
                "render": rendered, "reply": rendered}
    if mode not in ("", "banner"):
        return _err("bad_input",
                    "mode must be banner, avatar or tip")
    from .banner import list_banner_styles, render_banner

    want = style or "block"
    if want not in list_banner_styles():
        return _err("bad_input", "unknown banner style")
    rendered = render_banner(adapters, version=title,
                             style=want, tip_seed=seed,
                             color=color)
    return {**base, "mode": "banner", "style": want,
            "render": rendered, "reply": rendered}


def _widgets(base: dict[str, Any], mode: str, text: str,
             values: list[float], rows: list[list[Any]],
             lists: dict[str, list[str]], width: int | None,
             value: float | None, label: str, title: str,
             role: str, color: bool | None) -> dict[str, Any]:
    from . import widgets as w
    from .palette import (paint_sem, strip_ansi, truncate_visible,
                          visible_width, wrap_visible)

    if mode == "sparkline":
        if not values:
            return _err("bad_input", "sparkline needs values")
        rendered = w.sparkline(values, width=width or 24,
                               color=color)
    elif mode == "gauge":
        if value is None:
            return _err("bad_input",
                        "gauge needs value (0 is real)")
        rendered = w.gauge(float(value), width=width or 18,
                           color=color, label=label)
    elif mode == "barchart":
        if not values:
            return _err("bad_input", "barchart needs values")
        labels = lists["labels"] or [str(i + 1)
                                     for i in range(len(values))]
        rendered = "\n".join(w.barchart(
            list(zip(labels, values)), width=width or 18,
            color=color))
    elif mode == "columns":
        if not values:
            return _err("bad_input", "columns needs values")
        rendered = "\n".join(w.columns_chart(
            values, width=width, color=color,
            labels=lists["labels"] or None))
    elif mode == "heatmap":
        numeric = [[float(v) for v in row] for row in rows
                   if all(isinstance(v, (int, float))
                          for v in row)]
        if not numeric or len(numeric) != len(rows):
            return _err("bad_input",
                        "heatmap needs numeric rows")
        rendered = "\n".join(w.heatmap(
            numeric, color=color,
            labels=lists["labels"] or None))
    elif mode == "table":
        if not lists["headers"]:
            return _err("bad_input", "table needs headers")
        rendered = "\n".join(w.table(
            lists["headers"], rows, color=color,
            max_width=width))
    elif mode == "panel":
        if not text:
            return _err("bad_input", "panel needs text")
        rendered = "\n".join(w.panel(
            text, title=title, width=width, color=color))
    elif mode == "paint":
        if not text:
            return _err("bad_input", "paint needs text")
        rendered = paint_sem(text, role or "info", color=color)
    elif mode == "truncate":
        if not text or width is None:
            return _err("bad_input",
                        "truncate needs text and width")
        rendered = truncate_visible(text, width)
    elif mode == "wrap":
        if not text or width is None:
            return _err("bad_input", "wrap needs text and width")
        rendered = "\n".join(wrap_visible(text, width))
    elif mode == "width":
        if not text:
            return _err("bad_input", "width needs text")
        return {**base, "mode": mode,
                "visible_width": visible_width(text),
                "chars": len(text),
                "reply": f"Visible width: "
                         f"{visible_width(text)}."}
    elif mode == "strip":
        if not text:
            return _err("bad_input", "strip needs text")
        rendered = strip_ansi(text)
    else:
        return _err("bad_input",
                    "mode must be sparkline, gauge, barchart, "
                    "columns, heatmap, table, panel, paint, "
                    "truncate, wrap, width or strip")
    return {**base, "mode": mode, "render": rendered,
            "reply": rendered}


def _debug(base: dict[str, Any], mode: str, query_text: str,
           limit: int, offset: int,
           home: Path) -> dict[str, Any]:
    from .debug import DebugHub

    fetch = limit + offset
    if mode == "stats":
        payload = _sanitize(DebugHub.stats(), home)
        return {**base, "mode": mode, "debug": payload,
                "reply": f"Debug: {payload.get('captured', 0)} "
                         "record(s) captured."}
    if mode in ("recent", "search"):
        if mode == "search" and not query_text:
            return _err("bad_input", "debug search needs query")
        rows = DebugHub.search(query_text, fetch) \
            if mode == "search" else DebugHub.recent(fetch)
        items = [{"ts": ts, "level": level, "logger": logger,
                  "message": message}
                 for ts, level, logger, message in rows]
    elif mode == "exceptions":
        items = _sanitize(DebugHub.exceptions(fetch), home)
    elif mode == "slow":
        items = _sanitize(DebugHub.slow_ops(), home)
    elif mode == "llm":
        items = _sanitize(DebugHub.llm_calls(fetch), home)
    elif mode == "levels":
        items = [{"level": k, "count": v} for k, v in
                 sorted(DebugHub.level_counts().items())]
    elif mode == "loggers":
        items = [{"logger": k, "count": v}
                 for k, v in DebugHub.top_loggers(fetch)]
    elif mode == "histogram":
        payload = DebugHub.histogram()
        return {**base, "mode": mode, "debug": payload,
                "reply": "Debug histogram: "
                         f"{len(payload.get('buckets', []))} "
                         "bucket(s)."}
    else:
        return _err("bad_input",
                    "mode must be stats, recent, search, "
                    "exceptions, slow, llm, levels, loggers "
                    "or histogram")
    return {**base, "mode": mode, **_page(items, limit, offset),
            "reply": f"Debug {mode}: {len(items)} item(s)."}


def format_console_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Console: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Console {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist")
                         or item.get("command")
                         or item.get("theme")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("view")
                         or item.get("organ")
                         or item.get("severity")
                         or item.get("site")
                         or item.get("name")
                         or item.get("query")
                         or item.get("prefix") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Console: {stats['specialists']} specialists, "
                f"{stats['commands']} commands, store "
                f"{stats['store_state']}")
    return f"Console {act}: ok"


__all__ = ["CONSOLE_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "console_is_write", "console_query",
           "format_console_query"]
