"""TUI parity query: one validated composition.

Wave 274. Delegates to the tui organ: the pure state/layout
model, display-width text layout, durable session snapshot +
transcript, owner themes, human keybindings, recovery and the
department corporation (specialists, lanes, metrics, learning,
QA, standalone proof). Catalog reads (status/home/actions/help/
specialists/capabilities/catalog) create nothing and answer
counts/catalogue only; session content, filters and every write
are POST-only at the endpoint and fail closed without tenant_id
+ owner_id. ``python -m nomorals.tui`` (legacy demo/doctor/
health/json/metrics/learning/specialists/themes shapes
preserved), ``nm tui <action>`` (bare ``nm tui`` still launches
the live terminal) and the existing ``tui_department`` brain
tool (reads only) delegate here.

Honest provenance: the parity session store is
``<home>/tui/session.json`` (the organ's schema-versioned atomic
snapshot; no canonical session path was wired before this wave,
named here rather than pretended pre-existing) and outcomes land
in the shared department-learning ledger. A missing session
reads empty and is labelled missing — reads never create it;
``session_save`` creates it. A corrupt session is named by
scoped ``store``, blocks writes, and is never emptied,
overwritten or quarantined away by this surface; a symlinked
session/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``width``/``height``
0 are honoured as given to the layout helpers where they accept
them, ``latency_ms`` 0 is real, ``workers`` 0 = sized to the
work (owner-unlimited width). Validation runs before any store
touch; no absolute path, tenant/owner id or filter text is
echoed. Theme registration is process-local registry state,
named as such — never faked as persisted.

Controls audit (no moral/artificial limits): nothing gates the
owner's themes, bindings, session or transcript; an explicitly
empty owner theme/binding map is respected. What remains is
owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict
types (a bare string is never char-split into history/lines,
``"false"`` is never a success verdict or a setting, bool is
never a width).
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
         "themes", "theme", "keybindings", "parse_key",
         "fuzzy", "width", "wrap", "session", "transcript",
         "search", "commands")
WRITES = ("session_save", "theme_register", "theme_unregister",
          "outcome_record", "proof", "command", "dispatch")
TUI_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "list": "themes", "keys": "keybindings"}
_FIELDS = {"text", "args", "contains", "query", "name", "theme",
           "notation", "detail", "buffer", "history", "lines",
           "colors", "success", "latency_ms", "width", "height",
           "workers", "home", "tenant_id", "owner_id",
           "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "theme",
        "notation", "detail", "buffer", "tenant_id", "owner_id",
        "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "session", "transcript", "search",
                "session_save", "health", "metrics", "learning",
                "qa", "doctor", "outcome_record", "proof"}
_HELP = ("TUI: Devon's terminal surface — pure state/layout "
         "model, display-width layout, durable session, owner "
         "themes and keybindings. 'python -m nomorals.tui "
         "status' counts, 'nm tui themes' lists themes, bare "
         "'nm tui' launches the live terminal.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def tui_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "tui",
            "error_kind": kind, "error": message,
            "provenance": "tui organ", **extra}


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


def _session_path(home: Path) -> Path:
    return home / "tui" / "session.json"


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only session census; creates/empties nothing."""
    path = _session_path(home)
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "tui session snapshot under the home",
        "lines": 0, "history": 0}
    if any(p.is_symlink() for p in (home, home / "tui", path)):
        probe["state"] = "symlink"
        return probe
    if not path.is_file():
        return probe
    probe["present"] = True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("session snapshot is not an object")
        schema = data.get("schema", 0)
        if isinstance(schema, bool) or not isinstance(schema, int) \
                or schema < 0:
            raise ValueError("bad session schema")
        from .session import SESSION_SCHEMA
        if schema > SESSION_SCHEMA:
            probe["state"] = "future_schema"
            probe["corrupt"] = True
            return probe
        lines = data.get("lines") or []
        history = data.get("history") or []
        if not isinstance(lines, list) \
                or not isinstance(history, list):
            raise ValueError("session lines/history must be lists")
        probe["lines"] = len(lines)
        probe["history"] = len(history)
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


def tui_query(action: Any = "status", *, context: Any = None,
              **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TUI_QUERY_ACTIONS:
        return _err("bad_input", "unknown tui action")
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
    for key in ("limit", "offset", "workers", "width", "height"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    if kw.get("latency_ms") is not None and (
            isinstance(kw["latency_ms"], bool)
            or not isinstance(kw["latency_ms"], (int, float))
            or not math.isfinite(float(kw["latency_ms"]))):
        return _err("bad_input", "latency_ms must be a number")
    lists: dict[str, list[str] | None] = {}
    for key in ("history", "lines"):
        value = kw.pop(key, None)
        if value is not None:
            if isinstance(value, str) or not isinstance(
                    value, (list, tuple)) or any(
                    not isinstance(v, str) for v in value):
                return _err("bad_input",
                            f"{key} must be a list of strings, "
                            "never a bare string")
            value = list(value)
        lists[key] = value
    colors = kw.pop("colors", None)
    if colors is not None:
        if not isinstance(colors, dict) or any(
                not isinstance(k, str)
                or not isinstance(v, str)
                for k, v in colors.items()):
            return _err("bad_input",
                        "colors must map kind to colour name")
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
    height = kw.pop("height", None)
    if width is not None and width < 0:
        return _err("bad_input", "width must be at least 0")
    if height is not None and height < 0:
        return _err("bad_input", "height must be at least 0")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name = s("name") or s("theme")
    notation, detail = s("notation"), s("detail")
    buffer = kw.pop("buffer", None) or ""
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/tui ", "tui "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in TUI_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "fuzzy",
                               "width", "wrap", "search",
                               "parse_key", "session_save",
                               "theme_register",
                               "theme_unregister",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("fuzzy", "width", "wrap", "search") and rest:
            act, text = verb, rest
        elif verb == "parse_key" and rest:
            act, notation = verb, rest.split()[0]
        elif verb in ("themes", "specialists", "capabilities") \
                and rest:
            act, contains = verb, rest
        elif verb == "theme" and rest:
            act, name = verb, rest.split()[0]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a tui command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in TUI_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a tui action in text")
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
    if act in ("fuzzy", "width", "wrap", "search") and not text:
        return _err("bad_input", f"{act} needs text")
    if act == "parse_key" and not notation:
        return _err("bad_input", "parse_key needs notation")
    if act == "theme" and not name:
        return _err("bad_input", "theme needs a name")
    if act == "theme_register" and not (name and colors is not None):
        return _err("bad_input",
                    "theme_register needs name and colors")
    if act == "theme_unregister" and not name:
        return _err("bad_input", "theme_unregister needs a name")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "tui session must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "tui session is damaged; refusing to write "
                    "over corruption or empty/overwrite it "
                    "(store names the damage)")
    base = {"ok": True, "department": "tui", "action": act,
            "provenance": "tui organ"}
    from .department import SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TUI_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.tui status",
                             "nm tui themes",
                             "nm tui (live terminal)"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [{"specialist": n, **spec}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": spec["responsibility"],
                  "specialist": n}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "actions": len(TUI_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no session created on "
                                          "catalog reads"},
                "reply": f"TUI: {len(SPECIALISTS)} specialists, "
                         f"store {probe['state']}."}
    if act == "themes":
        from .themes import available_themes
        items = [{"theme": n} for n in available_themes()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["theme"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "theme":
        from .themes import theme_colors
        try:
            payload = theme_colors(name)
        except ValueError:
            return _err("not_found", "no such theme")
        items = [{"kind": k, "color": v}
                 for k, v in sorted(payload.items())]
        return {**base, **_page(items, limit, offset),
                "theme_detail": {"name": name, "colors": payload},
                "reply": f"Theme {name}."}
    if act == "keybindings":
        from .keybindings import bindings_help
        items = [{"key": k, "action_name": a}
                 for k, a in bindings_help()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["action_name"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "parse_key":
        from .keybindings import parse_notation
        try:
            raw = parse_notation(notation)
        except ValueError:
            return _err("bad_input", "unknown key notation")
        return {**base, "raw_repr": repr(raw),
                "reply": "Key notation parsed."}
    if act == "fuzzy":
        from .model import SLASH_COMMANDS, fuzzy_match
        items = []
        for cmd in SLASH_COMMANDS:
            matched, score = fuzzy_match(text, cmd)
            if matched:
                items.append({"command": cmd, "score": score})
        items.sort(key=lambda i: i["score"])
        return {**base, **_page(items, limit, offset),
                "reply": f"Fuzzy: {len(items)} command(s)."}
    if act == "commands":
        from .model import SLASH_HELP
        items = [{"command": c, "help": h} for c, h in SLASH_HELP]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["command"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "width":
        from .textwidth import display_width
        return {**base, "display_width": display_width(text),
                "reply": "Display width measured."}
    if act == "wrap":
        from .textwidth import wrap_paragraph
        rows = wrap_paragraph(text, width or 80)
        items = [{"row": r} for r in rows]
        return {**base, **_page(items, limit, offset),
                "reply": f"Wrapped into {len(rows)} row(s)."}
    if act == "theme_register":
        from .themes import register_theme
        try:
            payload = register_theme(name, colors)
        except ValueError as exc:
            return _err("bad_input", str(exc)[:200])
        return {**base, "theme_detail": payload,
                "persisted": False,
                "reply": "Theme registered in the process "
                         "registry (not persisted)."}
    if act == "theme_unregister":
        from .themes import unregister_theme
        removed = unregister_theme(name)
        return {**base, "removed": removed, "persisted": False,
                "reply": "Theme unregistered." if removed
                         else "Theme kept (default or absent)."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"TUI store: {probe['state']}."}
        if act == "department":
            items = [{"specialist": n, **spec}
                     for n, spec in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset),
                    "catalog": {"department": "tui",
                                "specialists": SPECIALISTS},
                    "reply": "TUI department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "TUI health: "
                             f"{payload.get('status', 'unknown')}, "
                             f"store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "doctor": payload,
                    "reply": "TUI doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "TUI learning: success AND failure, "
                             "true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "TUI QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act in ("session", "transcript", "search"):
            if probe["corrupt"]:
                return _err("unavailable",
                            "tui session is damaged (store "
                            "names the damage); never emptied")
            from .model import TuiState
            from .session import (export_transcript,
                                  load_session, search_transcript)
            if probe["state"] == "missing":
                state = TuiState()
                recovery: list = []
            else:
                loaded = load_session(_session_path(home))
                state = loaded["state"] or TuiState()
                recovery = loaded.get("recovery") or []
            if act == "session":
                items = [{"text": line.text, "kind": line.kind}
                         for line in state.lines]
                return {**base, **_page(items, limit, offset),
                        "session": {"buffer": state.buffer,
                                    "history": list(state.history),
                                    "recovery": recovery},
                        "store_state": probe["state"],
                        "reply": f"Session: {len(items)} line(s), "
                                 f"store {probe['state']}."}
            if act == "transcript":
                return {**base,
                        "transcript": export_transcript(state),
                        "store_state": probe["state"],
                        "reply": "Transcript exported."}
            found = search_transcript(state, text)
            items = _sanitize(found["matches"], home)
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Search: {found['total']} match(es)."}
        if act == "session_save":
            from .model import Line, TuiState
            from .session import save_session
            state = TuiState(buffer=buffer,
                             history=lists["history"] or [])
            state.lines = [Line(text=t)
                           for t in (lists["lines"] or [])]
            saved = save_session(state, _session_path(home))
            if not saved.get("saved"):
                return _err("unavailable",
                            "tui session is unwritable")
            return {**base, "saved": True,
                    "lines": saved["lines"],
                    "history": saved["history"],
                    "reply": "Session saved atomically."}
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
                    "reply": "TUI standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic states; proof of the "
                             "organ, not of a live terminal)."}
    except OSError:
        return _err("unavailable", "tui store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"tui organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown tui action")


def format_tui_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"TUI: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"TUI {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist") or item.get("theme")
                         or item.get("command") or item.get("key")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("check")
                         or item.get("text") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"TUI: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"TUI {act}: ok"


__all__ = ["TUI_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "tui_is_write", "tui_query", "format_tui_query"]
