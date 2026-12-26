"""Context parity query: one validated composition.

Wave 277. Delegates to the context organ: the scope-isolation
gate (own-room only; owner-private + cross-chat only in an
owner DM; labelled owner override), the token-budgeted engine
(priority/cache/rot ordering), budget profiles, compression,
cache planning, waste detection, scope-stamped snapshots and
the department corporation (specialists, lanes, metrics,
learning, QA, standalone proof). Catalog reads (status/home/
actions/help/specialists/capabilities/catalog) create nothing
and answer counts/catalogue only; content, records, filters
and every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. ``python -m nomorals.context``
(legacy doctor/capabilities/stats/self-test/demo/speed-proof/
status/qa JSON shapes preserved) and the existing
``context_department`` brain tool (new parity verbs; legacy
verb shapes preserved) delegate here. There is no ``nm``
context verb and no chat ``/context`` verb in the tree, so
none is faked here; the plain-words surface is the ``command``
action (``context status``, ``/context snapshots``).

Honest provenance: the parity snapshot store is
``<home>/data/context/snapshots`` (the organ's SnapshotStore;
no production caller pinned a different root) and outcomes
land in the shared department-learning ledger. A missing
store reads empty and is labelled missing — reads never
create it (the organ's SnapshotStore constructor mkdirs, so
this surface probes first and only constructs it when present
or saving); ``snapshot_save`` creates it. ``build`` /
``compact`` / ``compress`` are pure transforms of caller-
supplied content: they persist nothing and record nothing
(department ``build_snapshot`` runs with ``record=False``);
``build_many`` / ``snapshot_save`` / ``outcome_record`` /
``proof`` record outcomes under true labels and are writes.
A corrupt snapshot file is named by scoped ``store``, blocks
snapshot reads/writes, and is never emptied, overwritten,
pruned or quarantined away by this surface; a symlinked
store/snapshot/home is refused for actions that touch it.
Cross-room snapshot restore is refused by the organ's scope
stamp, never widened here. A blank NM_HOME never means the
working directory. Falsy-zero semantics are named per field:
``budget_tokens`` 0 = the capability-invariant budget,
``keep_last_n`` 0 keeps nothing verbatim, ``keep_n`` 0 prunes
nothing, ``breakpoints`` 0 = a breakpoint after every stable
block (negative = none), ``max_tokens`` 0 compresses to the
marker/pinned keep only, ``workers`` 0 = sized to the work,
``latency_ms`` 0 is real. Validation runs before any store
touch; no absolute path, tenant/owner id or content text is
echoed in errors or catalog reads.

Controls audit (no moral/artificial limits): nothing gates
the owner's sections, records, budget or snapshot count; the
budget may be raised without limit and profiles never shrink
capability. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, the organ's own-room
scope gate, symlink/corrupt-store refusal, strict types (a
bare string is never char-split into sections/records/keep,
``"false"`` is never a boolean, bool is never a count).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "sections", "profiles", "caps", "sizing",
         "snapshots", "snapshot", "snapshot_load", "diff",
         "budget", "tokens",
         "build", "cache_plan", "waste", "compress",
         "compact", "scope_check")
WRITES = ("snapshot_save", "snapshot_delete", "snapshot_prune",
          "build_many", "outcome_record", "proof", "command",
          "dispatch")
CONTEXT_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "stats": "store",
            "list": "snapshots", "describe": "snapshot",
            "save": "snapshot_save", "delete": "snapshot_delete",
            "prune": "snapshot_prune", "load": "snapshot_load",
            "scope": "scope_check",
            "cache": "cache_plan"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "other", "profile", "profile_kind", "ordering",
           "mode", "chat_key", "platform", "kind", "sender_id",
           "focus", "sections", "records", "history", "rooms",
           "keep", "budget_tokens", "max_tokens", "keep_last_n",
           "keep_n", "breakpoints", "workers", "success",
           "is_owner_chat", "owner_override", "latency_ms",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "other", "profile", "profile_kind", "ordering", "mode",
        "chat_key", "platform", "kind", "sender_id", "focus",
        "tenant_id", "owner_id", "actor_id"}
_BOOL = {"success", "is_owner_chat", "owner_override"}
_INT = {"limit", "offset", "workers", "budget_tokens",
        "max_tokens", "keep_last_n", "keep_n", "breakpoints"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_SNAPSHOT_TOUCH = {"snapshots", "snapshot",
                   "snapshot_load", "diff",
                   "snapshot_save", "snapshot_delete",
                   "snapshot_prune"}
_HELP = ("Context: Devon's token-budgeted, scope-isolated "
         "prompt assembly — own-room only, owner-private only "
         "in an owner DM. 'python -m nomorals.context status' "
         "counts, 'python -m nomorals.context snapshots' lists "
         "snapshots, 'context tokens <words>' counts tokens.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}
_SECTION_KEYS = {"name", "content", "priority", "load_bearing",
                 "volatile", "keep", "chat_key", "owner_private"}
_RECORD_KEYS = {"text", "chat_key", "owner_private"}
_ROOM_KEYS = {"chat_key", "records", "owner", "kind", "platform"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def context_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "context",
            "error_kind": kind, "error": message,
            "provenance": "context organ", **extra}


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


def _root(home: Path) -> Path:
    return home / "data" / "context" / "snapshots"


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only snapshot-store census; creates/empties nothing."""
    root = _root(home)
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "context snapshots under the home "
                         "data root",
        "snapshots": 0, "bytes": 0, "corrupt_files": 0}
    if any(p.is_symlink() for p in
           (home, home / "data", home / "data" / "context", root)):
        probe["state"] = "symlink"
        return probe
    if not root.is_dir():
        return probe
    probe["present"] = True
    try:
        files = sorted(root.glob("*.json"))
    except OSError:
        probe["state"] = "unreadable"
        probe["corrupt"] = True
        return probe
    if any(p.is_symlink() for p in files):
        probe["state"] = "symlink"
        return probe
    for path in files:
        if not path.is_file():
            continue
        probe["snapshots"] += 1
        try:
            probe["bytes"] += path.stat().st_size
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("snapshot is not a JSON object")
        except (OSError, ValueError, UnicodeDecodeError):
            probe["corrupt_files"] += 1
    if probe["corrupt_files"]:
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


def _str_list(value: Any, label: str) -> list[str] | dict[str, Any]:
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)) or any(
            not isinstance(v, str) for v in value):
        return _err("bad_input",
                    f"{label} must be a list of strings, "
                    "never a bare string")
    return list(value)


def _sections(value: Any) -> list[dict[str, Any]] | dict[str, Any]:
    """Validate caller sections before any organ touch."""
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "sections must be a list of objects, "
                    "never a bare string")
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) \
                or set(row) - _SECTION_KEYS:
            return _err("bad_input",
                        "each section must be an object with "
                        "known fields only")
        if not isinstance(row.get("name"), str) \
                or not row["name"].strip():
            return _err("bad_input",
                        "each section needs a name string")
        if row.get("content") is not None and not isinstance(
                row["content"], str):
            return _err("bad_input",
                        "section content must be a string")
        if row.get("priority") is not None and (
                isinstance(row["priority"], bool)
                or not isinstance(row["priority"], (int, float))
                or not math.isfinite(float(row["priority"]))):
            return _err("bad_input",
                        "section priority must be a number")
        for flag in ("load_bearing", "volatile", "owner_private"):
            if row.get(flag) is not None and not isinstance(
                    row[flag], bool):
                return _err("bad_input",
                            f"section {flag} must be a boolean")
        if row.get("chat_key") is not None and not isinstance(
                row["chat_key"], str):
            return _err("bad_input",
                        "section chat_key must be a string")
        if row.get("keep") is not None:
            keep = _str_list(row["keep"], "section keep")
            if isinstance(keep, dict):
                return keep
            row = {**row, "keep": keep}
        rows.append(dict(row))
    return rows


def _records(value: Any, label: str = "records"
             ) -> list[dict[str, Any]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    f"{label} must be a list of objects, "
                    "never a bare string")
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) or set(row) - _RECORD_KEYS:
            return _err("bad_input",
                        f"each {label[:-1]} must be an object "
                        "with known fields only")
        if not isinstance(row.get("text"), str):
            return _err("bad_input",
                        f"each {label[:-1]} needs a text string")
        if row.get("chat_key") is not None and not isinstance(
                row["chat_key"], str):
            return _err("bad_input",
                        "record chat_key must be a string")
        if row.get("owner_private") is not None and not isinstance(
                row["owner_private"], bool):
            return _err("bad_input",
                        "record owner_private must be a boolean")
        rows.append({"text": row["text"],
                     "chat_key": row.get("chat_key") or "",
                     "owner_private": bool(
                         row.get("owner_private"))})
    return rows


def _history(value: Any) -> list[tuple[str, str]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "history must be a list of [role, text] "
                    "pairs, never a bare string")
    rows: list[tuple[str, str]] = []
    for row in value:
        if isinstance(row, (list, tuple)) and len(row) == 2 \
                and all(isinstance(v, str) for v in row):
            rows.append((row[0], row[1]))
        elif isinstance(row, dict) \
                and set(row) <= {"role", "content", "text"} \
                and isinstance(row.get("role"), str) \
                and isinstance(
                    row.get("content", row.get("text")), str):
            rows.append((row["role"],
                         row.get("content", row.get("text"))))
        else:
            return _err("bad_input",
                        "each history entry must be a "
                        "[role, text] pair of strings")
    return rows


def _rooms(value: Any) -> list[dict[str, Any]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "rooms must be a list of objects, "
                    "never a bare string")
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) or set(row) - _ROOM_KEYS:
            return _err("bad_input",
                        "each room must be an object with "
                        "known fields only")
        if not isinstance(row.get("chat_key"), str) \
                or not row["chat_key"].strip():
            return _err("bad_input",
                        "each room needs a chat_key string")
        for key in ("kind", "platform"):
            if row.get(key) is not None and not isinstance(
                    row[key], str):
                return _err("bad_input",
                            f"room {key} must be a string")
        if row.get("owner") is not None and not isinstance(
                row["owner"], bool):
            return _err("bad_input",
                        "room owner must be a boolean")
        records = _records(row.get("records"), "records")
        if isinstance(records, dict):
            return records
        rows.append({"chat_key": row["chat_key"].strip(),
                     "kind": (row.get("kind") or "group").strip(),
                     "platform": (row.get("platform")
                                  or "telegram").strip(),
                     "owner": bool(row.get("owner")),
                     "records": records})
    return rows


def context_query(action: Any = "status", *, context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in CONTEXT_QUERY_ACTIONS:
        return _err("bad_input", "unknown context action")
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
    if kw.get("latency_ms") is not None and (
            isinstance(kw["latency_ms"], bool)
            or not isinstance(kw["latency_ms"], (int, float))
            or not math.isfinite(float(kw["latency_ms"]))):
        return _err("bad_input", "latency_ms must be a number")
    sections_in = _sections(kw.pop("sections", None))
    if isinstance(sections_in, dict):
        return sections_in
    records_in = _records(kw.pop("records", None))
    if isinstance(records_in, dict):
        return records_in
    history_in = _history(kw.pop("history", None))
    if isinstance(history_in, dict):
        return history_in
    rooms_in = _rooms(kw.pop("rooms", None))
    if isinstance(rooms_in, dict):
        return rooms_in
    keep_in: list[str] = []
    if kw.get("keep") is not None:
        keep_checked = _str_list(kw.pop("keep"), "keep")
        if isinstance(keep_checked, dict):
            return keep_checked
        keep_in = keep_checked
    else:
        kw.pop("keep", None)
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
    is_owner_chat = bool(kw.pop("is_owner_chat", None))
    owner_override = bool(kw.pop("owner_override", None))
    budget_tokens = kw.pop("budget_tokens", None)
    max_tokens = kw.pop("max_tokens", None)
    keep_last_n = kw.pop("keep_last_n", None)
    keep_n = kw.pop("keep_n", None)
    breakpoints = kw.pop("breakpoints", None)
    for label, val in (("budget_tokens", budget_tokens),
                       ("max_tokens", max_tokens),
                       ("keep_last_n", keep_last_n),
                       ("keep_n", keep_n)):
        if val is not None and val < 0:
            return _err("bad_input", f"{label} must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = kw.pop("text", None) or kw.pop("args", None) or ""
    query_text = s("query")
    contains = s("contains")
    name, detail, other = s("name"), s("detail"), s("other")
    profile = s("profile").lower() or "default"
    profile_kind = s("profile_kind").lower()
    ordering = s("ordering").lower() or "priority"
    mode = s("mode").lower() or "section"
    chat_key, platform = s("chat_key"), s("platform")
    kind, sender_id, focus = s("kind"), s("sender_id"), s("focus")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    if ordering not in ("priority", "cache", "rot"):
        return _err("bad_input",
                    "ordering must be priority, cache or rot")
    if mode not in ("section", "extractive", "salient"):
        return _err("bad_input",
                    "mode must be section, extractive or salient")
    if owner_override and not is_owner_chat:
        return _err("refused",
                    "owner_override needs an owner chat; a "
                    "stranger cannot widen their own scope")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/context ", "context "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in CONTEXT_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "tokens",
                               "compress", "snapshot",
                               "snapshot_delete", "budget",
                               "sizing", "build", "cache_plan",
                               "waste", "compact", "scope_check",
                               "snapshot_load",
                               "diff", "snapshot_save",
                               "snapshot_prune", "build_many",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("tokens", "compress") and rest:
            act, text = verb, rest
        elif verb in ("snapshot", "snapshot_load",
                          "snapshot_delete") and rest:
            act, name = verb, rest.split()[0]
        elif verb == "budget" and rest:
            act, profile = verb, rest.split()[0].lower()
        elif verb == "sizing" and rest:
            act, profile_kind = verb, rest.split()[0].lower()
        elif verb in ("specialists", "capabilities", "sections",
                      "profiles", "caps", "snapshots") and rest:
            act, contains = verb, rest
        elif not text.strip():
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a context command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in CONTEXT_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a context action in text")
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
    for label, val in (("name", name), ("other", other)):
        if val and (len(val) > 512 or any(
                ord(c) < 32 for c in val)):
            return _err("bad_input", f"{label} is not valid")
    has_scope = bool(chat_key or is_owner_chat)
    tagged = any(row.get("chat_key") or row.get("owner_private")
                 for row in sections_in)
    if act in ("snapshot", "snapshot_load",
               "snapshot_delete", "snapshot_save") \
            and not name:
        return _err("bad_input", f"{act} needs a snapshot name")
    if act == "diff" and not (name and other):
        return _err("bad_input",
                    "diff needs name and other snapshot names")
    if act in ("tokens", "compress") and not (text or query_text):
        return _err("bad_input", f"{act} needs text")
    if act == "compress" and max_tokens is None:
        return _err("bad_input",
                    "compress needs max_tokens (0 = marker/"
                    "pinned keep only)")
    if act == "compress" and keep_in and mode != "section":
        return _err("bad_input",
                    "keep pins only apply in section mode")
    if act in ("build", "snapshot_save") and not (
            sections_in or records_in or text):
        return _err("bad_input",
                    f"{act} needs sections, records or text")
    if act in ("cache_plan", "waste") and not (
            sections_in or text):
        return _err("bad_input", f"{act} needs sections or text")
    if act == "compact" and not history_in:
        return _err("bad_input", "compact needs history entries")
    if act == "scope_check" and not records_in:
        return _err("bad_input", "scope_check needs records")
    if act == "scope_check" and not has_scope:
        return _err("bad_input",
                    "scope_check needs chat_key or an owner chat")
    if act in ("build", "snapshot_save") and records_in \
            and not has_scope:
        return _err("bad_input",
                    "records need a scope: chat_key or an "
                    "owner chat (fail closed, never unscoped)")
    if act in ("build", "snapshot_save") and tagged \
            and not has_scope:
        return _err("bad_input",
                    "tagged sections need a scope: chat_key "
                    "or an owner chat")
    if act == "build_many" and not rooms_in:
        return _err("bad_input", "build_many needs rooms")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _SNAPSHOT_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "snapshot store must not be a symlink")
    if probe["corrupt"] and act in _SNAPSHOT_TOUCH:
        return _err("unavailable",
                    "a context snapshot is damaged; refusing "
                    "to read or write over corruption or "
                    "empty/overwrite/prune it (store names "
                    "the damage)")
    base = {"ok": True, "department": "context", "action": act,
            "provenance": "context organ"}
    from . import department as dept
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in CONTEXT_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.context status",
                             "python -m nomorals.context "
                             "snapshots",
                             "context tokens <words>"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [{"specialist": spec.name, **spec.to_dict()}
                 for spec in dept.SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        registry = dept.specialist_registry()
        items = [{"capability": cap,
                  "specialists": registry["capability_owners"]
                  .get(cap, [])}
                 for cap in dept.CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(dept.SPECIALISTS),
                          "capabilities": len(dept.CAPABILITIES),
                          "modules": len(dept.MODULES),
                          "actions": len(CONTEXT_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "snapshots": probe["snapshots"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Context: {len(dept.SPECIALISTS)} "
                         f"specialists, {probe['snapshots']} "
                         f"snapshot(s), store {probe['state']}."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from .budget import BUDGET_PROFILES, ContextBudget
        from .budget import SECTION_NAMES
        from .sections import SECTION_PRIORITIES, Section
        from .sections import priority_for, token_count

        def scope_obj() -> Any:
            from .scope import context_scope

            return context_scope(
                chat_key=chat_key, platform=platform, kind=kind,
                sender_id=sender_id,
                is_owner_chat=is_owner_chat,
                owner_override=owner_override)

        def make_sections() -> list[Any]:
            rows = []
            for row in sections_in:
                meta: dict[str, Any] = {}
                if row.get("chat_key"):
                    meta["chat_key"] = row["chat_key"]
                if row.get("owner_private"):
                    meta["owner_private"] = True
                rows.append(Section(
                    name=row["name"].strip(),
                    content=row.get("content") or "",
                    priority=float(row["priority"])
                    if row.get("priority") is not None
                    else priority_for(row["name"].strip()),
                    load_bearing=bool(row.get("load_bearing")),
                    volatile=bool(row.get("volatile")),
                    keep=tuple(row.get("keep") or ()),
                    meta=meta))
            if not rows and text:
                rows.append(Section(
                    name=name or "history", content=text,
                    priority=priority_for(name or "history"),
                    volatile=True))
            return rows

        def budget_obj() -> Any:
            total = budget_tokens or dept.context_sizing()[
                "context_budget_tokens"]
            return ContextBudget.profile(profile, total)

        def build_built() -> tuple[Any, dict[str, Any] | None]:
            """(BuiltContext, extra) via the real organ paths."""
            from .engine import ContextEngine

            if records_in:
                result = dept.build_snapshot(
                    scope_obj(), {"history": records_in},
                    budget_tokens=budget_tokens or None,
                    record=False)
                extra = {"lines": result["lines"],
                         "leakage": _sanitize(
                             result["leakage"], home)}
                return result["built"], extra
            built = ContextEngine(ordering=ordering).build(
                extra_sections=make_sections(),
                budget=budget_obj(), ordering=ordering,
                scope=scope_obj() if has_scope else None)
            return built, None

        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Context snapshot store: "
                             f"{probe['state']}, "
                             f"{probe['snapshots']} snapshot(s)."}
        if act == "department":
            items = [{"specialist": spec.name, **spec.to_dict()}
                     for spec in dept.SPECIALISTS]
            return {**base, **_page(items, limit, offset),
                    "catalog": _sanitize(
                        dept.specialist_registry(), home),
                    "reply": "Context department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "store_state": probe["state"],
                    "reply": "Context health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "store_state": probe["state"],
                    "reply": "Context doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Context learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Context QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_context_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_test(), home)
            return {**base, "proof": payload,
                    "reply": "Context standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic rooms; proof of the "
                             "organ, not of a live chat)."}
        if act == "sections":
            budget = budget_obj()
            items = [{"section": n,
                      "priority": SECTION_PRIORITIES.get(n),
                      "allocation": budget.allocation_for(n),
                      "share": budget.allocations.get(n)}
                     for n in SECTION_NAMES]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["section"].lower()]
            return {**base, **_page(items, limit, offset),
                    "budget_tokens": budget.total,
                    "reply": f"Sections: {len(items)} canonical."}
        if act == "profiles":
            items = [{"profile": n, "allocations": shares}
                     for n, shares in BUDGET_PROFILES.items()]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["profile"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Budget profiles: {len(items)}."}
        if act == "caps":
            from .caps import CONTEXT_CAPS

            items = [{"env": env, "default": default,
                      "what": what, "protective": protective}
                     for env, default, what, protective
                     in CONTEXT_CAPS]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["env"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Context caps: {len(items)} knobs, "
                             "no hard caps."}
        if act == "sizing":
            if profile_kind and profile_kind not in \
                    dept.PROFILE_KINDS:
                return _err("bad_input",
                            "profile_kind is not a known "
                            "profile")
            sizing = _sanitize(
                dept.context_sizing(profile_kind), home)
            return {**base, "sizing": sizing,
                    "reply": "Context sizing: "
                             f"{sizing['profile_kind']}, "
                             f"{sizing['workers']} workers, "
                             f"budget "
                             f"{sizing['context_budget_tokens']} "
                             "tokens on every profile."}
        if act == "budget":
            try:
                budget = budget_obj()
            except ValueError:
                return _err("bad_input",
                            "unknown budget profile")
            items = [{"section": n,
                      "allocation": budget.allocation_for(n),
                      "share": budget.allocations.get(n)}
                     for n in SECTION_NAMES]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["section"].lower()]
            return {**base, **_page(items, limit, offset),
                    "profile": profile,
                    "budget_tokens": budget.total,
                    "table": budget.render_table(),
                    "reply": f"Budget {profile}: "
                             f"{budget.total} tokens."}
        if act == "tokens":
            body = text or query_text
            section = Section(name=name or "history",
                              content=body)
            return {**base, "tokens": token_count(body),
                    "chars": len(body),
                    "density": section.density(),
                    "fingerprint": section.fingerprint(),
                    "reply": f"Tokens: ~{token_count(body)} "
                             f"for {len(body)} chars."}
        if act == "compress":
            body = text or query_text
            from .compress import (compress_section,
                                   extractive_summary,
                                   salient_extract)

            if mode == "extractive":
                out_text = extractive_summary(body, max_tokens)
                truncated = token_count(out_text) < \
                    token_count(body)
                extra: dict[str, Any] = {}
            elif mode == "salient":
                out_text = salient_extract(body, max_tokens)
                truncated = token_count(out_text) < \
                    token_count(body)
                extra = {}
            else:
                section = Section(
                    name=name or "history", content=body,
                    priority=priority_for(name or "history"),
                    keep=tuple(keep_in))
                compress_section(section, max_tokens)
                out_text = section.content
                truncated = section.truncated
                extra = {"missing_keep":
                         list(section.missing_keep),
                         "over_allocation":
                         section.over_allocation}
            return {**base, "compressed": out_text,
                    "mode": mode, "max_tokens": max_tokens,
                    "tokens": token_count(out_text),
                    "original_tokens": token_count(body),
                    "truncated": truncated, **extra,
                    "reply": f"Compressed ({mode}): "
                             f"~{token_count(body)} -> "
                             f"~{token_count(out_text)} tokens."}
        if act == "compact":
            from .engine import ContextEngine

            entries, boundary = ContextEngine().compact_history(
                history_in, keep_last_n=keep_last_n,
                focus=focus or query_text,
                summary_tokens=max_tokens)
            items = [{"role": role, "text": body}
                     for role, body in entries]
            return {**base, **_page(items, limit, offset),
                    "boundary": _sanitize(boundary, home),
                    "reply": "Compact: "
                             f"{len(history_in)} -> "
                             f"{len(entries)} entries"
                             f"{'' if boundary.get('compacted') else ' (nothing to compact)'}."}
        if act == "scope_check":
            from .scope import leakage_audit, scoped_lines

            scope = scope_obj()
            visible = scoped_lines(records_in, scope)
            items = [{"line": line} for line in visible]
            out = {**base, **_page(items, limit, offset),
                   "scope": scope.to_dict(),
                   "visible": len(visible),
                   "dropped": len(records_in) - len(visible),
                   "reply": f"Scope: {len(visible)} of "
                            f"{len(records_in)} record(s) "
                            "visible in this room."}
            if text:
                out["leakage"] = _sanitize(
                    leakage_audit(text, records_in, scope), home)
            return out
        if act == "build":
            try:
                built, extra = build_built()
            except ValueError:
                return _err("bad_input",
                            "unknown budget profile")
            report = _sanitize(built.report(), home)
            return {**base, **_page(report["sections"],
                                    limit, offset),
                    "build": report, "text": built.text,
                    "dashboard": built.render_dashboard(),
                    **(extra or {}),
                    "reply": f"Built context: "
                             f"~{built.total_tokens}/"
                             f"{built.budget_total} tokens"
                             f"{' OVER BUDGET' if built.over_budget else ''}"
                             f", {len(built.sections)} "
                             "section(s)."}
        if act == "cache_plan":
            from .cache import cache_plan

            plan = cache_plan(make_sections(),
                              max_breakpoints=breakpoints)
            return {**base, "cache_plan": plan.to_dict(),
                    "render": plan.render(),
                    "reply": "Cache plan: "
                             f"~{plan.cacheable_tokens}/"
                             f"~{plan.total_tokens} tokens "
                             "cacheable."}
        if act == "waste":
            from .engine import BuiltContext
            from .waste import WasteDetector

            sections = make_sections()
            built = BuiltContext(
                text="\n\n".join(s.render() for s in sections),
                sections=sections,
                total_tokens=sum(s.tokens for s in sections),
                budget_total=budget_obj().total)
            report = WasteDetector().analyze(
                built, budget_obj())
            items = [f.to_dict() for f in report.findings]
            return {**base, **_page(items, limit, offset),
                    "waste": report.to_dict(),
                    "render": report.render(),
                    "reply": f"Waste: ~{report.total_wasted} "
                             "tokens wasted, "
                             f"~{report.total_reclaimable} "
                             "reclaimable."}
        if act == "build_many":
            from .scope import context_scope

            requests = []
            for room in rooms_in:
                requests.append({
                    "scope": context_scope(
                        chat_key=room["chat_key"],
                        platform=room["platform"],
                        kind=room["kind"],
                        is_owner_chat=room["owner"]),
                    "categories": {"history": room["records"]},
                    "owner": room["owner"],
                    "budget_tokens": budget_tokens or None,
                    "keep_recent": keep_last_n
                    if keep_last_n is not None else 50})
            width = workers or dept.context_sizing()["workers"]
            with dept.ContextPipeline(
                    workers=max(1, width)) as pipe:
                results = dept.build_many(requests, pipeline=pipe)
            items = []
            for room, result in zip(rooms_in, results):
                items.append(_sanitize({
                    "chat_key": room["chat_key"],
                    "ok": bool(result.get("ok")),
                    "total_tokens": result.get("total_tokens"),
                    "over_budget": result.get("over_budget"),
                    "leakage_ok": bool(
                        (result.get("leakage") or {}).get("ok")),
                    "text": result.get("text", ""),
                    "error": result.get("error", ""),
                }, home))
            return {**base, **_page(items, limit, offset),
                    "workers": width,
                    "reply": f"Built {len(items)} room(s) in "
                             f"parallel on {width} lane(s), "
                             "each leakage-audited."}

        # Snapshot store actions. A missing store reads empty
        # and creates nothing; snapshot_save constructs it
        # (the organ mkdirs).
        from .snapshots import SnapshotStore, snapshot_diff
        from .snapshots import format_snapshot_diff

        if act == "snapshots":
            if probe["state"] == "missing":
                return {**base, **_page([], limit, offset),
                        "store_state": "missing",
                        "reply": "Snapshot store is missing; "
                                 "reads empty, nothing created."}
            names = SnapshotStore(_root(home)).list()
            if contains:
                needle = contains.lower()
                names = [n for n in names
                         if needle in n.lower()]
            items = [{"snapshot": n} for n in names]
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Snapshots: {len(items)}."}
        if act == "snapshot_prune":
            if probe["state"] == "missing":
                return {**base, "deleted": [],
                        "store_state": "missing",
                        "reply": "Snapshot store is missing; "
                                 "nothing pruned, nothing "
                                 "created."}
            deleted = SnapshotStore(_root(home)).prune(keep_n)
            return {**base, "deleted": deleted,
                    "reply": f"Pruned {len(deleted)} "
                             "snapshot(s)."}
        if act == "snapshot_save":
            try:
                built, _extra = build_built()
            except ValueError:
                return _err("bad_input",
                            "unknown budget profile")
            store = SnapshotStore(_root(home))
            dept.save_snapshot(store, name, built)
            return {**base, "snapshot": name,
                    "total_tokens": built.total_tokens,
                    "scope_stamped": bool(
                        (built.meta or {}).get("scope")),
                    "reply": f"Snapshot saved: "
                             f"~{built.total_tokens} tokens"
                             f"{' (scope-stamped)' if (built.meta or {}).get('scope') else ' (no scope stamp)'}."}
        if probe["state"] == "missing":
            return _err("not_found", "no such snapshot")
        store = SnapshotStore(_root(home))
        if act == "snapshot":
            try:
                described = store.describe(name)
            except FileNotFoundError:
                return _err("not_found", "no such snapshot")
            except ValueError:
                return _err("unavailable",
                            "that snapshot is damaged; "
                            "refusing to read over corruption")
            described.pop("meta", None)
            return {**base,
                    "snapshot": _sanitize(described, home),
                    "reply": "Snapshot: "
                             f"{described.get('section_count', 0)}"
                             " section(s), "
                             f"~{described.get('total_tokens', 0)}"
                             " tokens."}
        if act == "snapshot_delete":
            if not store.delete(name):
                return _err("not_found", "no such snapshot")
            return {**base, "deleted": True,
                    "reply": "Snapshot deleted."}

        def load_gated(snap_name: str) -> Any:
            return dept.load_snapshot(
                store, snap_name,
                scope=scope_obj() if has_scope else None)

        if act == "snapshot_load":
            try:
                built = load_gated(name)["built"]
            except FileNotFoundError:
                return _err("not_found", "no such snapshot")
            except ValueError:
                return _err("refused",
                            "snapshot restore refused for "
                            "this scope (cross-room or "
                            "damaged snapshot)")
            report = _sanitize(built.report(), home)
            return {**base, **_page(report["sections"],
                                    limit, offset),
                    "build": report, "text": built.text,
                    "reply": "Snapshot restored: "
                             f"~{built.total_tokens} tokens, "
                             f"{len(built.sections)} "
                             "section(s)."}
        if act == "diff":
            try:
                older = load_gated(name)["built"]
                newer = load_gated(other)["built"]
            except FileNotFoundError:
                return _err("not_found", "no such snapshot")
            except ValueError:
                return _err("refused",
                            "snapshot restore refused for "
                            "this scope (cross-room or "
                            "damaged snapshot)")
            diff = snapshot_diff(older, newer)
            return {**base,
                    **_page(diff["sections"], limit, offset),
                    "diff": _sanitize(diff, home),
                    "render": format_snapshot_diff(diff),
                    "reply": "Snapshot diff: "
                             f"{diff['token_delta']:+} tokens."}
    except OSError:
        return _err("unavailable", "snapshot store is unwritable")
    except ValueError:
        return _err("bad_input",
                    "context organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"context organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown context action")


def format_context_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Context: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Context {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist")
                         or item.get("snapshot")
                         or item.get("section")
                         or item.get("profile")
                         or item.get("env")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("check")
                         or item.get("chat_key")
                         or item.get("kind") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Context: {stats['specialists']} specialists, "
                f"{stats['snapshots']} snapshot(s), "
                f"store {stats['store_state']}")
    return f"Context {act}: ok"


__all__ = ["CONTEXT_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "context_is_write", "context_query",
           "format_context_query"]
