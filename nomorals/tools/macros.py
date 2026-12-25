"""Automation recorder: record action sequences into reusable tools.

Two ways a macro is built:

1. **Explicit** — ``record_start`` / ``record_step`` / ``record_stop`` from
   chat (/record) or from the model itself;
2. **Captured** — while a recording is active, every tool call the runtime
   or a Devon agent executes on the user's behalf is appended
   automatically (the devon loop and the chat commands call
   :func:`record_step`).

A saved macro is a durable row (migration 16) AND a live tool: it is
registered as ``macro_<name>`` in the tool registry, so the main AI and
every sub-agent can call it by name with the same schema as any tool.
``macro_run`` replays the steps sequentially through the registry, stops at
the first failure, and keeps run history (runs / last_result).
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from ..core.errors import ToolError
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..core.policy import Capability

_log = get_logger(__name__)

__all__ = ["record_start", "record_step", "record_stop", "record_status",
           "record_checkpoint", "record_continue",
           "list_macros", "show_macro", "run_macro", "delete_macro",
           "export_macro", "import_macro", "register",
           "macros_query", "format_macros_query"]

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")

# ── live recorder state (one partner process) ────────────────────────────────

_recorder_lock = threading.Lock()
_active: dict[str, Any] = {}  # name -> {"steps": [...], "started_at": float}
_DEFAULT_IDLE_TIMEOUT_S = 1200.0  # 20 min, like playwriter's auto-stop


def record_start(name: str, description: str = "",
                 idle_timeout_s: float = _DEFAULT_IDLE_TIMEOUT_S) -> dict[str, Any]:
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        raise ToolError(f"bad macro name {name!r} — letters/digits/._-, <= 48 chars")
    with _recorder_lock:
        _active["current"] = {"name": name, "description": description,
                              "steps": [], "started_at": time.time(),
                              "last_step_at": time.time(),
                              "idle_timeout_s": max(60.0, float(idle_timeout_s or 0))}
    _log.info("macro recording started: %s", name)
    return {"recording": name, "steps": 0}


def _auto_stop_if_idle(registry: Any = None,
                       context: Any = None) -> dict[str, Any] | None:
    """Save the recording when it has been idle past its timeout.

    Returns the save result when an auto-stop fired, else None.
    """
    with _recorder_lock:
        rec = _active.get("current")
        if rec is None:
            return None
        idle_for = time.time() - float(rec.get("last_step_at", 0))
        if idle_for < float(rec.get("idle_timeout_s", _DEFAULT_IDLE_TIMEOUT_S)):
            return None
    _log.info("macro %s auto-stopped after %.0fs idle", rec["name"], idle_for)
    try:
        result = record_stop(registry=registry, context=context)
    except ToolError:
        return None
    result["auto_stopped"] = True
    result["idle_seconds"] = round(idle_for, 1)
    return result


def record_checkpoint(description: str, *, tool: str = "",
                      args: dict[str, Any] | None = None,
                      expect_contains: str = "") -> dict[str, Any]:
    """Record an assertion into the active macro (Playwright-codegen checks).

    A checkpoint says what SHOULD be true at this point in the replay.
    On replay, when ``tool`` is given the macro runs it and verifies the
    output contains ``expect_contains``; otherwise the checkpoint is a
    manual verification note in the run trace.
    """
    with _recorder_lock:
        rec = _active.get("current")
        if rec is None:
            raise ToolError("no recording active — record_start first")
        step = {"tool": "__checkpoint__",
                "args": {"description": description, "verify_tool": tool,
                         "verify_args": dict(args or {}),
                         "expect_contains": expect_contains}}
        rec["steps"].append(step)
        rec["last_step_at"] = time.time()
        count = len(rec["steps"])
    return {"recording": True, "steps": count, "checkpoint": description}


def record_step(tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Append one step. Called explicitly, or automatically by the devon
    loop / runtime while a recording is active."""
    with _recorder_lock:
        rec = _active.get("current")
        if rec is None:
            return {"recording": False, "note": "no recording active"}
        step = {"tool": str(tool or ""), "args": dict(args or {})}
        rec["steps"].append(step)
        rec["last_step_at"] = time.time()
        count = len(rec["steps"])
        name = rec["name"]
    _log.debug("macro %s: step %d = %s", name, count, tool)
    return {"recording": True, "steps": count}


def record_stop(registry: Any = None, context: Any = None) -> dict[str, Any]:
    with _recorder_lock:
        rec = _active.get("current")
        if rec is None:
            raise ToolError("no recording active — /record start <name> first")
        _active.pop("current", None)
    steps = rec["steps"]
    if not steps:
        raise ToolError("recording captured no steps — nothing to save")
    result = save_macro(context, registry, rec["name"], rec["description"], steps)
    return result


def record_continue(context: Any, name: str,
                    new_description: str = "") -> dict[str, Any]:
    """Continue recording from an existing macro (demo-maker continue-from).

    The macro's steps become the recording prefix; new steps append after
    them. ``record_stop`` saves the extended macro (same name = overwrite).
    """
    db = _db(context)
    row = db.query_one("SELECT steps, description FROM macros WHERE name = ?",
                       ((name or "").strip(),))
    if row is None:
        raise ToolError(f"no macro named {name!r}")
    steps = json.loads(row["steps"] or "[]")
    record_start(name, new_description or (row["description"] or ""))
    with _recorder_lock:
        rec = _active.get("current")
        if rec is not None:
            rec["steps"] = list(steps)
            rec["last_step_at"] = time.time()
    return {"recording": name, "steps": len(steps),
            "continued_from": len(steps)}


def export_macro(context: Any, name: str,
                 format: str = "json") -> dict[str, Any]:
    """Export a macro as portable JSON (or YAML when pyyaml is installed)."""
    macro = show_macro(context, name)
    payload = {"name": macro["name"], "description": macro["description"],
               "steps": macro["steps"], "exported_at": time.time(),
               "format_version": 1}
    if (format or "json").lower() == "yaml":
        try:
            import yaml  # type: ignore
            return {"name": name, "format": "yaml",
                    "text": yaml.safe_dump(payload, sort_keys=False)}
        except Exception:  # noqa: BLE001 - fall back to JSON
            pass
    return {"name": name, "format": "json",
            "text": json.dumps(payload, indent=2)}


def import_macro(context: Any, registry: Any, text: str,
                 name: str = "") -> dict[str, Any]:
    """Import a macro exported by :func:`export_macro` (JSON or YAML)."""
    text = (text or "").strip()
    if not text:
        raise ToolError("nothing to import")
    payload: dict[str, Any] | None = None
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        try:
            import yaml  # type: ignore
            payload = yaml.safe_load(text)
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"could not parse macro (not JSON/YAML): {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(
            payload.get("steps"), list):
        raise ToolError("macro payload needs a 'steps' list")
    macro_name = (name or str(payload.get("name") or "")).strip()
    return save_macro(context, registry, macro_name,
                      str(payload.get("description") or ""),
                      payload["steps"])


def record_status() -> dict[str, Any]:
    with _recorder_lock:
        rec = _active.get("current")
        if rec is None:
            return {"recording": False}
        return {"recording": True, "name": rec["name"], "steps": len(rec["steps"]),
                "seconds": round(time.time() - rec["started_at"], 1),
                "last": rec["steps"][-1]["tool"] if rec["steps"] else None}


# ── durable store ────────────────────────────────────────────────────────────


def _db(context: Any):
    db = getattr(context, "db", None)
    if db is None:
        raise ToolError("macro store needs a database context")
    return db


def list_macros(context: Any, limit: int = 50) -> list[dict[str, Any]]:
    db = _db(context)
    rows = db.query("SELECT name, description, steps, runs, last_run, last_result "
                    "FROM macros ORDER BY created_at DESC LIMIT ?",
                    (max(0, int(limit)),))
    out = []
    for row in rows:
        steps = json.loads(row["steps"] or "[]")
        out.append({
            "name": row["name"], "description": row["description"],
            "steps": len(steps), "tools": sorted({s["tool"] for s in steps}),
            "runs": row["runs"],
            "last_result": (row["last_result"] or "")[:120],
        })
    return out


def show_macro(context: Any, name: str) -> dict[str, Any]:
    db = _db(context)
    row = db.query_one("SELECT * FROM macros WHERE name = ?", ((name or "").strip(),))
    if row is None:
        raise ToolError(f"no macro named {name!r}")
    return {"name": row["name"], "description": row["description"],
            "steps": json.loads(row["steps"] or "[]"),
            "runs": row["runs"], "last_result": row["last_result"]}


def delete_macro(context: Any, name: str) -> dict[str, Any]:
    db = _db(context)
    name = (name or "").strip()
    row = db.query_one("SELECT id FROM macros WHERE name = ?", (name,))
    if row is None:
        raise ToolError(f"no macro named {name!r}")
    with db.transaction():
        db.execute("DELETE FROM macros WHERE id = ?", (row["id"],))
    return {"deleted": name}


def save_macro(context: Any, registry: Any, name: str, description: str,
               steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate, persist, and register the macro as a callable tool."""
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        raise ToolError(f"bad macro name {name!r}")
    clean: list[dict[str, Any]] = []
    registry_names = registry.names() if registry is not None else None
    for step in steps:
        tool = str(step.get("tool") or "")
        args = step.get("args") or {}
        if not tool:
            raise ToolError("macro steps need a tool name")
        if registry_names is not None and tool not in registry_names \
                and not tool.startswith("macro_") \
                and tool != "__checkpoint__":
            raise ToolError(f"unknown tool {tool!r} in macro — record real steps only")
        if not isinstance(args, dict):
            raise ToolError("macro step args must be an object")
        clean.append({"tool": tool, "args": args})
    if not clean:
        raise ToolError("macro has no steps")

    db = _db(context)
    existing = db.query_one("SELECT id FROM macros WHERE name = ?", (name,))
    with db.transaction():
        if existing:
            db.execute(
                "UPDATE macros SET description = ?, steps = ? WHERE id = ?",
                (description, json.dumps(clean), existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO macros (id, name, description, steps, created_at, runs) "
                "VALUES (?, ?, ?, ?, ?, 0)",
                (new_id(), name, description, json.dumps(clean), time.time()),
            )
    if registry is not None:
        _register_tool(registry, context, name, clean)
    return {"saved": name, "steps": len(clean),
            "tool": f"macro_{name}",
            "callable": registry is not None}


def _register_tool(registry: Any, context: Any, name: str,
                   steps: list[dict[str, Any]]) -> None:
    """(Re)register ``macro_<name>`` as a live tool."""
    tool_name = f"macro_{name}"
    try:
        registry.unregister(tool_name)
    except Exception:  # noqa: BLE001
        pass

    @registry.register(
        tool_name,
        description=f"recorded automation macro: {len(steps)} steps ({' -> '.join(s['tool'] for s in steps[:5])}{' …' if len(steps) > 5 else ''})",
        capability=Capability.NET_OUT,
        parameters={
            "overrides": "str (optional) — JSON object mapping step index to replacement args"
        },
    )
    def macro_tool(overrides: str = "") -> dict[str, Any]:
        return run_macro(context, registry, name, overrides)

    # keep a stable reference so unregister works later
    macro_tool._nm_macro = name


def _run_checkpoint(registry: Any, args: dict[str, Any]) -> tuple[bool, str]:
    """Execute one recorded checkpoint during replay."""
    description = str(args.get("description") or "checkpoint")
    verify_tool = str(args.get("verify_tool") or "")
    if not verify_tool:
        return True, f"VERIFY: {description}"
    outcome = registry.call(verify_tool, actor="macro",
                            **dict(args.get("verify_args") or {}))
    if not outcome.ok:
        return False, (f"checkpoint FAILED ({description}): verify tool "
                       f"{verify_tool} errored: "
                       f"{getattr(outcome.error, 'message', outcome.error)}")
    expect = str(args.get("expect_contains") or "")
    if expect and expect not in str(outcome.value):
        return False, (f"checkpoint FAILED ({description}): output of "
                       f"{verify_tool} did not contain {expect!r}")
    return True, f"checkpoint ok: {description}"


def run_macro(context: Any, registry: Any, name: str, overrides: str = "") -> dict[str, Any]:
    name = (name or "").strip()
    db = _db(context)
    row = db.query_one("SELECT * FROM macros WHERE name = ?", (name,))
    if row is None:
        raise ToolError(f"no macro named {name!r}")
    steps = json.loads(row["steps"] or "[]")
    override_map: dict[int, dict[str, Any]] = {}
    if (overrides or "").strip():
        try:
            parsed = json.loads(overrides)
        except (ValueError, TypeError) as exc:
            raise ToolError(f"overrides must be a JSON object: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ToolError("overrides must be a JSON object of index -> args")
        for key, value in parsed.items():
            try:
                idx = int(key)
            except (TypeError, ValueError):
                raise ToolError(f"bad override key {key!r}") from None
            if not isinstance(value, dict):
                raise ToolError(f"override for step {idx} must be an args object")
            override_map[idx] = value

    started = time.monotonic()
    results: list[dict[str, Any]] = []
    failed_at: int | None = None
    for idx, step in enumerate(steps):
        if step["tool"] == "__checkpoint__":
            ok, note = _run_checkpoint(registry, step["args"] or {})
            results.append({"step": idx, "tool": "__checkpoint__", "ok": ok,
                            "result": note[:300]})
            if not ok:
                failed_at = idx
                break
            continue
        args = override_map.get(idx, step["args"])
        outcome = registry.call(step["tool"], actor="macro", **args)
        ok = bool(outcome.ok)
        results.append({
            "step": idx, "tool": step["tool"], "ok": ok,
            "result": (str(outcome.value)[:300] if ok
                       else str(getattr(outcome.error, "message", outcome.error))[:300]),
        })
        if not ok:
            failed_at = idx
            break
    summary = (f"{len(steps)} steps ok" if failed_at is None
               else f"stopped at step {failed_at}: {results[-1]['result']}")
    with db.transaction():
        db.execute(
            "UPDATE macros SET runs = runs + 1, last_run = ?, last_result = ? WHERE id = ?",
            (time.time(), summary[:500], row["id"]),
        )
    return {"macro": name, "ok": failed_at is None, "steps": results,
            "summary": summary, "seconds": round(time.monotonic() - started, 2)}


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "record_start",
        description="Begin recording tool actions into a named macro.",
        capability=Capability.DB_WRITE,
        parameters={"name": "str — macro name", "description": "str (optional)"},
    )
    def record_start_tool(name: str, *, description: str = "") -> dict[str, Any]:
        return record_start(name, description)

    @registry.register(
        "record_step",
        description="Append an explicit step to the active recording.",
        capability=Capability.DB_WRITE,
        parameters={"tool": "str", "args": "str (optional) — JSON object"},
    )
    def record_step_tool(tool: str, *, args: str = "") -> dict[str, Any]:
        parsed: dict[str, Any] = {}
        if (args or "").strip():
            try:
                loaded = json.loads(args)
            except (ValueError, TypeError) as exc:
                raise ToolError(f"args must be a JSON object: {exc}") from exc
            if not isinstance(loaded, dict):
                raise ToolError("args must be a JSON object")
            parsed = loaded
        return record_step(tool, parsed)

    @registry.register(
        "record_stop",
        description="Finish the recording: save it and register it as a callable tool.",
        capability=Capability.DB_WRITE,
    )
    def record_stop_tool() -> dict[str, Any]:
        return record_stop(registry, context)

    @registry.register(
        "record_status",
        description="Is a recording active? How many steps so far?",
        capability=Capability.DB_READ,
    )
    def record_status_tool() -> dict[str, Any]:
        return record_status()

    @registry.register(
        "macro_list",
        description="List recorded automation macros with their step counts.",
        capability=Capability.DB_READ,
    )
    def macro_list_tool() -> dict[str, Any]:
        return {"macros": list_macros(context)}

    @registry.register(
        "macro_show",
        description="Show a macro's steps.",
        capability=Capability.DB_READ,
        parameters={"name": "str"},
    )
    def macro_show_tool(name: str) -> dict[str, Any]:
        return show_macro(context, name)

    @registry.register(
        "macro_run",
        description=(
            "Replay a recorded macro through the tool registry; stops at the first "
            "failing step. Optional overrides: JSON {step index: replacement args}."
        ),
        capability=Capability.DB_READ,
        parameters={"name": "str", "overrides": "str (optional) — JSON object"},
    )
    def macro_run_tool(name: str, *, overrides: str = "") -> dict[str, Any]:
        return run_macro(context, registry, name, overrides)

    @registry.register(
        "macro_delete",
        description="Delete a recorded macro.",
        capability=Capability.DB_WRITE,
        parameters={"name": "str"},
    )
    def macro_delete_tool(name: str) -> dict[str, Any]:
        out = delete_macro(context, name)
        try:
            registry.unregister(f"macro_{name}")
        except Exception:  # noqa: BLE001 - row is gone; a stale tool is harmless
            _log.debug("could not unregister macro_%s", name, exc_info=True)
        return out

    @registry.register(
        "record_checkpoint",
        description=("Record an assertion into the active macro: what SHOULD "
                     "be true at this point. On replay the checkpoint runs "
                     "an optional verify tool and checks its output."),
        capability=Capability.DB_WRITE,
        parameters={"description": "str",
                    "tool": "str (optional) — verify tool",
                    "args": "str (optional) — JSON args for the verify tool",
                    "expect_contains": "str (optional)"},
    )
    def record_checkpoint_tool(description: str, *, tool: str = "",
                               args: str = "",
                               expect_contains: str = "") -> dict[str, Any]:
        parsed: dict[str, Any] = {}
        if (args or "").strip():
            parsed = json.loads(args)
        return record_checkpoint(description, tool=tool, args=parsed,
                                 expect_contains=expect_contains)

    @registry.register(
        "record_continue",
        description=("Continue recording from an existing macro: its steps "
                     "become the prefix, new steps append after them."),
        capability=Capability.DB_WRITE,
        parameters={"name": "str", "new_description": "str (optional)"},
    )
    def record_continue_tool(name: str, *,
                             new_description: str = "") -> dict[str, Any]:
        return record_continue(context, name, new_description)

    @registry.register(
        "macro_export",
        description="Export a macro as portable JSON (or YAML).",
        capability=Capability.DB_READ,
        parameters={"name": "str", "format": "str — json|yaml (default json)"},
    )
    def macro_export_tool(name: str, *, format: str = "json") -> dict[str, Any]:
        return export_macro(context, name, format)

    @registry.register(
        "macro_import",
        description="Import a macro exported by macro_export (JSON or YAML).",
        capability=Capability.DB_WRITE,
        parameters={"text": "str — exported macro",
                    "name": "str (optional) — override the macro name"},
    )
    def macro_import_tool(text: str, *, name: str = "") -> dict[str, Any]:
        return import_macro(context, registry, text, name)

    # Register every macro already on disk as a live tool at boot.
    try:
        rows = context.db.query("SELECT name, steps FROM macros") if getattr(context, "db", None) else []
        for row in rows or []:
            try:
                _register_tool(registry, context, row["name"], json.loads(row["steps"] or "[]"))
            except Exception:  # noqa: BLE001 - one broken macro must not block boot
                _log.warning("could not register macro %s", row.get("name"), exc_info=True)
    except Exception:  # noqa: BLE001
        _log.debug("macro boot registration skipped", exc_info=True)


# ── composed parity query (wave 157) ─────────────────────────────────────────
# One query over the recorder/store organ exactly — no second store, no
# second replay. Reads never create a database; writes that persist do.

_MACRO_ACTIONS = (
    ("status", "recording state + saved-macro count when a store exists"),
    ("home", "actions, post-only writes, provenance; touches nothing"),
    ("actions", "paged action catalogue"),
    ("list", "paged saved macros (probe-row has_more)"),
    ("show", "one macro with paged steps"),
    ("export", "portable JSON/YAML text for one macro"),
    ("recording", "active recording state (this process)"),
    ("start", "begin recording a named macro (POST)"),
    ("step", "append an explicit step (POST)"),
    ("checkpoint", "append a verification checkpoint (POST)"),
    ("stop", "save the recording as a macro (POST)"),
    ("continue", "resume recording from a saved macro (POST)"),
    ("run", "replay through the live registry (POST)"),
    ("delete", "delete a saved macro; needs confirm=true (POST)"),
    ("import", "import an exported macro (POST)"),
)
_MACRO_POST_ONLY = ("start", "step", "checkpoint", "stop", "continue",
                    "run", "delete", "import")
_MACRO_NEEDS_NAME = ("show", "export", "continue", "run", "delete", "start")
_MACRO_NEEDS_DB = ("list", "show", "export", "stop", "continue", "run",
                   "delete", "import")


def _mq_err(kind: str, msg: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg, **extra}


def _mq_page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows)}


def _mq_context(context: Any, home: str, *, write: bool):
    """(context, closer, error) — injected db wins; else NM_HOME store.

    Reads never create/migrate a database. Persisting writes create and
    migrate the organ store at ``<home>/data/nomorals.db`` — the same
    database the brain tools use.
    """
    if context is not None and getattr(context, "db", None) is not None:
        return context, None, None
    if not home:
        return None, None, _mq_err(
            "unavailable",
            "macro store unavailable: no database context or home")
    from pathlib import Path
    from types import SimpleNamespace

    path = Path(home) / "data" / "nomorals.db"
    if not write and not path.exists():
        return None, None, _mq_err(
            "unavailable",
            "macro store unavailable: no database yet (record and "
            "stop a macro first)")
    from ..storage.db import Database

    path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(str(path))
    if write:
        db.migrate()
    return SimpleNamespace(db=db), db.close, None


def macros_query(action: str = "status", *, context: Any = None,
                 registry: Any = None, home: str = "", name: str = "",
                 description: str = "", tool: str = "",
                 args: Any = None, text: str = "", format: str = "json",
                 overrides: Any = "", expect_contains: str = "",
                 confirm: Any = False, limit: Any = 20,
                 offset: Any = 0) -> dict[str, Any]:
    """Composed macros query: recorder + store, paged, honest errors."""
    action = str(action or "status").strip().lower()
    names = [a for a, _ in _MACRO_ACTIONS]
    if action not in names:
        return _mq_err("bad_input", f"unknown macros action {action!r}",
                       actions=names)
    for nm, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _mq_err("bad_input", f"{nm} must be an integer")
    if limit < 1 or offset < 0:
        return _mq_err("bad_input", "limit >= 1 and offset >= 0")
    for nm, val in (("name", name), ("description", description),
                    ("tool", tool), ("text", text), ("format", format),
                    ("expect_contains", expect_contains), ("home", home)):
        if not isinstance(val, str):
            return _mq_err("bad_input", f"{nm} must be a string")
    if not isinstance(confirm, bool):
        return _mq_err("bad_input", "confirm must be a boolean")
    name = name.strip()
    if action in _MACRO_NEEDS_NAME:
        if not name:
            return _mq_err("bad_input", f"{action} needs a macro name")
        if not _NAME_RE.match(name):
            return _mq_err("bad_input",
                           f"bad macro name {name!r} — letters/digits/._-, "
                           "<= 48 chars")
    if action == "import" and not text.strip():
        return _mq_err("bad_input", "import needs the exported text")
    if action == "import" and name and not _NAME_RE.match(name):
        return _mq_err("bad_input", f"bad macro name {name!r}")
    if action == "step" and not tool.strip():
        return _mq_err("bad_input", "step needs a tool name")
    if action == "checkpoint" and not description.strip():
        return _mq_err("bad_input", "checkpoint needs a description")
    if format.strip().lower() not in ("json", "yaml"):
        return _mq_err("bad_input", "format must be json or yaml")
    if args is not None and not isinstance(args, dict):
        return _mq_err("bad_input", "args must be an object")
    if not isinstance(overrides, (str, dict)):
        return _mq_err("bad_input", "overrides must be an object or JSON")
    if action == "delete" and not confirm:
        return _mq_err("refused",
                       "delete needs confirm=true; nothing deleted")
    if action == "run" and registry is None:
        return _mq_err("unavailable",
                       "macro replay needs the live tool registry; "
                       "this surface has none, nothing ran")

    prov = ("macro recorder/store organ (durable macros table; "
            "recording state is this process)")
    base = {"ok": True, "action": action, "provenance": prov,
            "post_only": list(_MACRO_POST_ONLY)}
    try:
        if action in ("home", "actions"):
            rows = [{"name": a, "does": d,
                     "post_only": a in _MACRO_POST_ONLY}
                    for a, d in _MACRO_ACTIONS]
            return {**base, **_mq_page(rows, limit, offset),
                    "catalogue": rows[offset:offset + limit],
                    "reads": [a for a in names
                              if a not in _MACRO_POST_ONLY]}
        if action == "recording":
            return {**base, "recording_state": record_status()}
        if action == "status":
            out = {**base, "recording_state": record_status(),
                   "store": "unknown"}
            ctx, closer, err = _mq_context(context, home, write=False)
            if err is not None:
                out["store"] = "unavailable"
                out["store_note"] = err["error"]
                out.update(count=0, total=0, has_more=False, macros=[])
                return out
            try:
                rows = list_macros(ctx, limit=offset + limit + 1)
            finally:
                if closer:
                    closer()
            page = rows[offset:offset + limit]
            out.update(store="ready", count=len(page),
                       total=len(rows),
                       total_is_floor=len(rows) > offset + limit,
                       has_more=len(rows) > offset + limit,
                       macros=page)
            return out
        if action == "start":
            return {**base, **record_start(name, description)}
        if action == "step":
            out = record_step(tool.strip(), dict(args or {}))
            if not out.get("recording"):
                return _mq_err("refused",
                               "no recording active — start one first")
            return {**base, **out}
        if action == "checkpoint":
            return {**base, **record_checkpoint(
                description, tool=tool.strip(), args=dict(args or {}),
                expect_contains=expect_contains)}
        # everything below needs the durable store
        ctx, closer, err = _mq_context(
            context, home, write=action in ("stop", "import", "delete",
                                            "run"))
        if err is not None:
            return err
        try:
            if action == "list":
                rows = list_macros(ctx, limit=offset + limit + 1)
                page = rows[offset:offset + limit]
                return {**base, "count": len(page), "total": len(rows),
                        "total_is_floor": len(rows) > offset + limit,
                        "has_more": len(rows) > offset + limit,
                        "macros": page}
            if action == "show":
                macro = show_macro(ctx, name)
                steps = macro.pop("steps")
                return {**base, **macro, **_mq_page(steps, limit, offset),
                        "steps": steps[offset:offset + limit]}
            if action == "export":
                return {**base, **export_macro(
                    ctx, name, format.strip().lower())}
            if action == "stop":
                return {**base, **record_stop(registry=registry,
                                              context=ctx)}
            if action == "continue":
                return {**base, **record_continue(ctx, name, description)}
            if action == "run":
                ov = overrides if isinstance(overrides, str) \
                    else json.dumps(overrides)
                result = run_macro(ctx, registry, name, ov)
                return {**base, **result, "ok": True,
                        "replay_ok": bool(result.get("ok"))}
            if action == "delete":
                out = delete_macro(ctx, name)
                if registry is not None:
                    try:
                        registry.unregister(f"macro_{name}")
                    except Exception:  # noqa: BLE001
                        pass
                return {**base, **out}
            if action == "import":
                return {**base, **import_macro(ctx, registry, text, name)}
        finally:
            if closer:
                closer()
    except ToolError as exc:
        msg = str(exc)
        if msg.startswith("no macro named"):
            return _mq_err("not_found", msg)
        if "needs a database" in msg:
            return _mq_err("unavailable", msg)
        return _mq_err("bad_input", msg)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _mq_err("upstream", str(exc) or type(exc).__name__)
    return _mq_err("bad_input", f"unknown macros action {action!r}")


def format_macros_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Macros: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("home", "actions"):
        lines = [f"Macros — {out.get('total', 0)} actions:"]
        lines += [f"• {r['name']}: {r['does']}"
                  for r in out.get("catalogue") or []]
        if out.get("has_more"):
            lines.append("…more actions on the next page.")
        return "\n".join(lines)
    if action in ("status", "list"):
        rec = out.get("recording_state") or {}
        head = (f"Recording {rec.get('name')} "
                f"({rec.get('steps', 0)} steps)."
                if rec.get("recording") else "Not recording.")
        macros = out.get("macros") or []
        if not macros:
            note = out.get("store_note") or "no saved macros yet"
            return f"Macros: {head} {note}."
        lines = [f"Macros: {head}"]
        lines += [f"• {m['name']} — {m['steps']} steps, "
                  f"{m.get('runs', 0)} runs"
                  + (f" — {m['description']}" if m.get("description")
                     else "")
                  for m in macros]
        if out.get("has_more"):
            lines.append("…more macros on the next page.")
        return "\n".join(lines)
    if action == "show":
        lines = [f"Macro {out.get('name')} — {out.get('total', 0)} "
                 f"steps, {out.get('runs', 0)} runs:"]
        lines += [f"• {s.get('tool')}" for s in out.get("steps") or []]
        if out.get("has_more"):
            lines.append("…more steps on the next page.")
        return "\n".join(lines)
    if action == "run":
        return (f"Macro {out.get('macro')}: {out.get('summary')} "
                f"({out.get('seconds')}s)")
    if action == "export":
        return str(out.get("text") or "")
    if action == "delete":
        return f"Deleted macro {out.get('deleted')}."
    if action in ("stop", "import"):
        return (f"Saved macro {out.get('saved')} "
                f"({out.get('steps')} steps)"
                + (f", callable as {out.get('tool')}."
                   if out.get("callable")
                   else "; not registered on this surface."))
    if action == "recording":
        rec = out.get("recording_state") or {}
        return (f"Recording {rec.get('name')} "
                f"({rec.get('steps', 0)} steps)."
                if rec.get("recording") else "Not recording.")
    return f"Macros {action}: ok."
