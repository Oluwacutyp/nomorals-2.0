"""Learning parity query: one validated composition for every surface.

Reads create nothing (absent registry reads honest zero, no DB file
made); teach/tick/reverify content is POST-only at the endpoint.
Only verified skills are ever listed as learned. No path echoed.
"""
from __future__ import annotations
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

READS = ("status","home","actions","skills","modules","runs","frontier",
         "config","health","doctor","metrics","learning","qa",
         "capabilities","specialists")
WRITES = ("teach","tick","reverify")
LEARNING_QUERY_ACTIONS = READS + WRITES
_FIELDS = {"text","args","query","module","skill","status_filter",
           "limit","offset","root"}
_STR = {"text","args","query","module","skill","status_filter","root"}

def learning_is_write(action: Any) -> bool:
    return isinstance(action, str) and action.strip().lower().replace("-","_") in WRITES

def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "department": "learning", "error_kind": kind,
            "error": msg, "provenance": "learning organ"}

def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root:
        p = Path(root).expanduser()
    else:
        settings = getattr(context, "settings", None) if context is not None else None
        hp = getattr(settings, "home_path", None) if settings is not None else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", "home_path must be a path string")
        raw = str(hp).strip() if hp else ((os.environ.get("NM_HOME") or "").strip()
              or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        p = Path(raw).expanduser()
    if p.is_symlink():
        return _err("refused", "learning home must not be a symlink")
    return p

def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items()
                if k not in ("path","store_path","db_path","home",
                             "verify_path","implement_path")}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value

def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset+limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}

def learning_query(action: Any = "status", *, context: Any = None, **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = action.strip().lower().replace("-","_")
    if act not in LEARNING_QUERY_ACTIONS:
        return _err("bad_input", "unknown learning action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for k in _STR & set(kw):
        if kw[k] is not None and not isinstance(kw[k], str):
            return _err("bad_input", f"{k} must be a string")
    for k in ("limit","offset"):
        if k in kw and kw[k] is not None and (isinstance(kw[k], bool) or not isinstance(kw[k], int)):
            return _err("bad_input", f"{k} must be an integer")
    limit = kw.pop("limit", 20); offset = kw.pop("offset", 0)
    if limit is None: limit = 20
    if offset is None: offset = 0
    if limit < 1: return _err("bad_input", "limit must be at least 1")
    if offset < 0: return _err("bad_input", "offset must be at least 0")
    status_filter = (kw.pop("status_filter", None) or "").strip().lower()
    if status_filter and status_filter not in ("learned","rejected","stale"):
        return _err("bad_input", "status_filter must be learned, rejected, or stale")
    text = (kw.pop("text", None) or kw.pop("args", None) or kw.pop("query", None) or "")
    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    db_path = home / "data" / "learning.db"
    if db_path.is_symlink() or db_path.parent.is_symlink():
        return _err("refused", "learning registry must not be a symlink")
    if db_path.exists():
        try:
            head = db_path.read_bytes()[:16]
        except OSError:
            return _err("unavailable", "learning registry is unreadable")
        if head and not head.startswith(b"SQLite format 3\x00"):
            return _err("unavailable",
                        "learning registry is damaged; refusing to empty it")
    ctx_db = getattr(context, "db", None) if context is not None else None
    try:
        return _dispatch(act, text=text, limit=limit, offset=offset,
                         status_filter=status_filter, home=home,
                         db_path=db_path, ctx_db=ctx_db, **kw)
    except Exception as exc:
        return _err("upstream", f"learning organ failed ({type(exc).__name__})")

def _registry(db_path: Path, ctx_db: Any):
    from .registry import LearnedRegistry
    return LearnedRegistry(ctx_db if ctx_db is not None else str(db_path))

def _dispatch(act, *, text, limit, offset, status_filter, home, db_path, ctx_db, **kw):
    base = {"ok": True, "department": "learning", "action": act,
            "provenance": "learning organ"}
    exists = ctx_db is not None or db_path.exists()
    if act in ("status","home"):
        if exists:
            reg = _registry(db_path, ctx_db)
            counts = reg.counts(); modules = reg.modules(); runs = reg.runs(limit=1)
        else:
            counts = {"learned": 0, "rejected": 0, "stale": 0}
            modules = []; runs = []
        return {**base, "counts": counts, "modules": len(modules),
                "last_run": _strip(runs[0]) if runs else None,
                "reply": ("Learning — status\n"
                          f"Learned skills: {counts.get('learned',0)}\n"
                          f"Rejected (refused to claim): {counts.get('rejected',0)}\n"
                          f"Stale: {counts.get('stale',0)}\n"
                          f"Modules plugged in: {len(modules)}")}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES} for a in LEARNING_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/learn system status","/learn system skills",
                             "/learn system modules"]}
    if act == "skills":
        module = (kw.get("module") or text).strip()
        rows = (_registry(db_path, ctx_db).skills(
            module=module, status=status_filter, limit=0) if exists else [])
        return {**base, **_page(_strip(rows), limit, offset)}
    if act == "modules":
        from .registry import list_modules
        rows = list_modules(ctx_db if ctx_db is not None
                            else (str(db_path) if exists else None))
        items = [{"name": m.name, "interests": list(m.interests),
                  "attempts": m.attempts,
                  "has_verify": bool(m.verify_path)} for m in rows]
        return {**base, **_page(items, limit, offset)}
    if act == "runs":
        rows = _registry(db_path, ctx_db).runs(limit=0) if exists else []
        return {**base, **_page(_strip(rows), limit, offset)}
    if act == "frontier":
        rows = _registry(db_path, ctx_db).frontier(limit=0) if exists else []
        return {**base, **_page(_strip(rows), limit, offset)}
    if act == "config":
        from .config import learn_config
        return {**base, "config": learn_config()}
    if act in ("health","doctor","metrics","learning","qa","capabilities","specialists"):
        from .department import run_learning_department
        verb = {"doctor":"health","specialists":"capabilities"}.get(act, act)
        result = _strip(run_learning_department(verb))
        return {**base, act: result, "ok": bool(result.get("ok", True))}
    # Writes delegate to the same surface chat/CLI use.
    from .surface import control_system
    ctx = SimpleNamespace(db=ctx_db if ctx_db is not None else str(db_path))
    if act == "teach":
        area = text.strip()
        if not area:
            return _err("bad_input", "teach needs an area")
        module = (kw.get("module") or "").strip()
        tail = f"teach {area}" + (f" {module}" if module else "")
    elif act == "tick":
        tail = "tick"
    else:  # reverify
        module = (kw.get("module") or "").strip()
        skill = (kw.get("skill") or "").strip()
        if not module or not skill:
            parts = text.split(None, 1)
            if len(parts) == 2:
                module, skill = parts[0], parts[1].strip()
        if not module or not skill:
            return _err("bad_input", "reverify needs module and skill")
        tail = f"reverify {module} {skill}"
    reply = control_system(tail, context=ctx)
    return {**base, "reply": reply}

def format_learning_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Learning: {out.get('error','failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action","status")
    if "items" in out:
        lines = [f"Learning {act}: {out['total']} item(s)"]
        for item in out["items"]:
            label = (item.get("name") or item.get("action")
                     or item.get("area") or item)
            lines.append(f"- {label}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Learning {act}: ok"

__all__ = ["LEARNING_QUERY_ACTIONS","READS","WRITES","learning_is_write",
           "learning_query","format_learning_query"]
