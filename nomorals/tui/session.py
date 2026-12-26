"""TUI session department: durable state store + transcript.

The department's durable store: a schema-versioned JSON snapshot
of the whole session (scrollback lines, input buffer/cursor,
history, status, settings) written atomically (tmp + fsync +
replace), loaded with migration from the legacy plain shape and
corrupt-snapshot quarantine + honest recovery — a crash or a
hand-edited file never eats the owner's session silently and
never crashes the terminal. Transcript export (plain/markdown)
and scrollback search ride the same snapshot shape.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

__all__ = [
    "SESSION_SCHEMA", "export_transcript", "load_session",
    "save_session", "search_transcript", "session_snapshot",
    "state_from_snapshot",
]

SESSION_SCHEMA = 1


def session_snapshot(state: Any) -> dict[str, Any]:
    """Snapshot dict for a TuiState (schema-versioned)."""
    return {
        "schema": SESSION_SCHEMA,
        "department": "tui",
        "saved_at": time.time(),
        "buffer": state.buffer,
        "cursor": state.cursor,
        "scroll": state.scroll,
        "focus": getattr(state.focus, "value", str(state.focus)),
        "status": state.status,
        "prompt": state.prompt,
        "history": list(state.history),
        "lines": [{"text": line.text, "kind": line.kind,
                   "at": line.at} for line in state.lines],
        "settings": {
            "markdown": state.markdown,
            "show_timestamps": state.show_timestamps,
            "follow_output": state.follow_output,
            "max_history": state.max_history,
            "max_lines": state.max_lines,
            "spin_ascii": state.spin_ascii,
        },
    }


def state_from_snapshot(data: dict[str, Any]) -> Any:
    """Rebuild a TuiState from a snapshot (v0 legacy migrated).

    v0 was a bare ``{"history": [...], "lines": [...]}`` dict with
    no schema; it loads with defaults for everything else. A
    snapshot from a newer schema is refused by name.
    """
    from .model import Line, Panel, TuiState

    if not isinstance(data, dict):
        raise ValueError("session snapshot is not an object")
    schema = data.get("schema", 0)
    if not isinstance(schema, int) or isinstance(schema, bool) \
            or schema < 0:
        raise ValueError(f"bad session schema {schema!r}")
    if schema > SESSION_SCHEMA:
        raise ValueError(
            f"session schema {schema} newer than {SESSION_SCHEMA}")
    settings = data.get("settings") or {}
    if not isinstance(settings, dict):
        raise ValueError("session settings must be an object")
    for _key in ("markdown", "show_timestamps", "follow_output",
                 "spin_ascii"):
        if _key in settings and not isinstance(settings[_key], bool):
            raise ValueError(f"session setting {_key} must be a boolean")
    for _key in ("history", "lines"):
        _value = data.get(_key)
        if _value is not None and not isinstance(_value, list):
            raise ValueError(
                f"session {_key} must be a list, never a bare string")
    state = TuiState(
        buffer=str(data.get("buffer") or ""),
        status=str(data.get("status") or "ready"),
        prompt=str(data.get("prompt") or "> "),
        history=[str(h) for h in data.get("history") or []],
        markdown=bool(settings.get("markdown", True)),
        show_timestamps=bool(settings.get("show_timestamps", False)),
        follow_output=bool(settings.get("follow_output", True)),
        spin_ascii=bool(settings.get("spin_ascii", False)),
    )
    if settings.get("max_history") is not None:
        state.max_history = max(0, int(settings["max_history"]))
    if settings.get("max_lines") is not None:
        state.max_lines = max(0, int(settings["max_lines"]))
    state.cursor = max(0, min(len(state.buffer),
                              int(data.get("cursor") or 0)))
    state.scroll = max(0, int(data.get("scroll") or 0))
    try:
        state.focus = Panel(str(data.get("focus") or "input"))
    except ValueError:
        state.focus = Panel.INPUT
    lines = []
    for entry in data.get("lines") or []:
        if isinstance(entry, dict):
            lines.append(Line(
                text=str(entry.get("text") or ""),
                kind=str(entry.get("kind") or "info"),
                at=float(entry.get("at") or time.time())))
        elif isinstance(entry, str):
            lines.append(Line(text=entry))
    if state.max_lines and len(lines) > state.max_lines:
        lines = lines[-state.max_lines:]
    state.lines = lines
    if state.max_history and len(state.history) > state.max_history:
        state.history = state.history[-state.max_history:]
    return state


def save_session(state: Any, path: str | Path) -> dict[str, Any]:
    """Atomically persist the session snapshot. Never raises."""
    target = Path(path)
    try:
        text = json.dumps(session_snapshot(state), indent=1,
                          sort_keys=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent),
                                   prefix=".tui-session-",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"saved": True, "path": str(target),
                "lines": len(state.lines),
                "history": len(state.history)}
    except (OSError, ValueError, TypeError) as exc:
        return {"saved": False, "path": str(target),
                "error": f"{type(exc).__name__}: {exc}"}


def load_session(path: str | Path) -> dict[str, Any]:
    """Load a session snapshot with quarantine recovery.

    Returns ``{"state": TuiState|None, "recovery": [...]}``. A
    corrupt or future-schema snapshot is quarantined beside
    itself (unique name, evidence preserved) and reported —
    never a crash, never a silent overwrite.
    """
    target = Path(path)
    if not target.is_file():
        return {"state": None, "recovery": [],
                "reason": "no session snapshot"}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        state = state_from_snapshot(data)
        recovery = (["migrated v0 session snapshot"]
                    if isinstance(data, dict)
                    and data.get("schema", 0) == 0 else [])
        return {"state": state, "recovery": recovery}
    except Exception as exc:  # noqa: BLE001 — quarantine + report
        quarantine = target.with_name(
            f"{target.name}.corrupt-{int(time.time())}-"
            f"{uuid.uuid4().hex[:8]}")
        try:
            os.replace(target, quarantine)
            note = f"quarantined corrupt session to {quarantine.name}"
        except OSError:
            note = "corrupt session could not be quarantined"
        return {"state": None,
                "recovery": [f"{note} ({type(exc).__name__}: "
                             f"{exc})"[:300]]}


def export_transcript(state: Any, *, fmt: str = "plain") -> str:
    """Scrollback as a transcript (plain text or markdown)."""
    if fmt == "markdown":
        rows = ["# TUI transcript", ""]
        for line in state.lines:
            if line.kind == "user":
                rows.append(f"**{line.text}**")
            elif line.kind == "error":
                rows.append(f"> error: {line.text}")
            else:
                rows.append(line.text)
            rows.append("")
        return "\n".join(rows).rstrip() + "\n"
    if fmt != "plain":
        raise ValueError(f"unknown transcript format {fmt!r} "
                         "(plain|markdown)")
    return "\n".join(line.text for line in state.lines) + \
        ("\n" if state.lines else "")


def search_transcript(state: Any, query: str, *,
                      limit: int | None = None) -> dict[str, Any]:
    """Case-insensitive scrollback search with match context."""
    if limit is not None and (isinstance(limit, bool)
                               or not isinstance(limit, int)
                               or limit < 0):
        raise ValueError(f"limit must be a non-negative int or "
                         f"None, got {limit!r}")
    needle = (query or "").lower()
    if not needle:
        return {"query": query, "count": 0, "total": 0, "matches": []}
    matches = [{"index": i, "kind": line.kind, "text": line.text}
               for i, line in enumerate(state.lines)
               if needle in line.text.lower()]
    total = len(matches)
    if limit is not None:
        matches = matches[:limit]
    return {"query": query, "count": len(matches), "total": total,
            "matches": matches}
