"""Legal parity query: one validated composition for every surface.

Legal information, never legal advice — a truthful label on every
reply, never a refusal. Reads create nothing; contract/question/
portfolio/regulatory content is POST-only at the endpoint.
"""
from __future__ import annotations
import os
from pathlib import Path
from typing import Any

READS = ("status","home","actions","commands","citations","caps","types",
         "languages","regulators","specialists","health","doctor",
         "metrics","learning","qa")
WRITES = ("contract","portfolio","contracts","regulatory","regwatch",
          "aid","ask","research")
LEGAL_QUERY_ACTIONS = READS + WRITES
_FIELDS = {"text","args","query","limit","offset","root"}
_STR = {"text","args","query","root"}

def legal_is_write(action: Any) -> bool:
    return isinstance(action, str) and action.strip().lower().replace("-","_") in WRITES

def _err(kind: str, msg: str) -> dict[str, Any]:
    from .contracts import DISCLAIMER
    return {"ok": False, "department": "legal", "error_kind": kind,
            "error": msg, "provenance": "legal organ",
            "disclaimer": DISCLAIMER}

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
        return _err("refused", "legal home must not be a symlink")
    return p

def _preflight(home: Path) -> dict[str, Any] | None:
    for name in ("portfolio", "regulatory"):
        path = home / "legal" / f"{name}.db"
        if path.is_symlink() or path.parent.is_symlink():
            return _err("refused", f"{name} store must not be a symlink")
        if path.exists():
            try:
                head = path.read_bytes()[:16]
            except OSError:
                return _err("unavailable", f"{name} store is unreadable")
            if head and not head.startswith(b"SQLite format 3\x00"):
                return _err("unavailable",
                            f"{name} store is damaged; refusing to empty it")
    return None

def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items()
                if k not in ("path","store_path","db_path","home","doc_text")}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value

def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset+limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}

def legal_query(action: Any = "status", *, context: Any = None, **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = action.strip().lower().replace("-","_")
    if act not in LEGAL_QUERY_ACTIONS:
        return _err("bad_input", "unknown legal action")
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
    text = (kw.pop("text", None) or kw.pop("args", None) or kw.pop("query", None) or "")
    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    bad = _preflight(home)
    if bad:
        return bad
    old = {k: os.environ.get(k) for k in ("NM_HOME","NOMORALS_HOME")}
    os.environ["NM_HOME"] = str(home)
    try:
        return _dispatch(act, text=text, limit=limit, offset=offset,
                         context=context, home=home)
    except Exception as exc:
        return _err("upstream", f"legal organ failed ({type(exc).__name__})")
    finally:
        for k, v in old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

def _dispatch(act, *, text, limit, offset, context, home):
    from .contracts import CONTRACT_TYPES, DISCLAIMER
    base = {"ok": True, "department": "legal", "action": act,
            "provenance": "legal organ", "disclaimer": DISCLAIMER}
    if act in ("status","home"):
        stores = {n: (home/"legal"/f"{n}.db").exists()
                  for n in ("portfolio","regulatory")}
        if any(stores.values()):
            from .status import format_status, legal_status
            report = _strip(legal_status())
            reply = format_status()
        else:
            # Absent stores read as honest zero; a status read must
            # not create portfolio/regulatory DBs as a side effect.
            from .limits import caps
            report = {"contracts": 0, "open_obligations": 0,
                      "unconfirmed_obligations": 0, "sla_breaches": 0,
                      "regulator_watches": 0, "caps": caps(),
                      "disclaimer": DISCLAIMER}
            reply = ("Legal — status (information, never legal advice)\n"
                     "Contracts tracked: 0\nRegulator watches: 0\n"
                     + DISCLAIMER)
        return {**base, "status": report, "stores": stores,
                "count": report.get("contracts", 0), "reply": reply}
    if act in ("actions","commands"):
        items = [{"action": a, "write": a in WRITES} for a in LEGAL_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/legal","/contract","/contracts","/regwatch"]}
    if act == "citations":
        from .chat import CITATIONS_TEXT
        return {**base, "reply": CITATIONS_TEXT}
    if act == "caps":
        from .limits import caps, format_caps
        return {**base, "caps": caps(),
                "reply": format_caps() + "\n\n" + DISCLAIMER}
    if act == "types":
        return {**base, **_page([{"type": t} for t in CONTRACT_TYPES], limit, offset)}
    if act == "languages":
        from .aid import LANGUAGE_NAMES, LANGUAGES
        items = [{"code": c, "name": LANGUAGE_NAMES.get(c, c)} for c in LANGUAGES]
        return {**base, **_page(items, limit, offset)}
    if act == "regulators":
        from .regulatory import REGULATORS
        items = [{"code": r.code, "name": r.name, "site": r.site}
                 for r in REGULATORS.values()]
        return {**base, **_page(items, limit, offset)}
    if act in ("specialists","health","doctor","metrics","learning","qa"):
        from .department import department_action
        verb = "doctor" if act == "qa" else act
        result = _strip(department_action(verb))
        return {**base, act: result, "ok": bool(result.get("ok", True))}
    # Legacy chat controls, same stores and disclaimer.
    from .chat import control_legal_full
    tail = act + (f" {text}" if text.strip() else "")
    return {**base, "reply": control_legal_full(tail, context=context)}

def format_legal_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Legal: {out.get('error','failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action","status")
    if "items" in out:
        lines = [f"Legal {act}: {out['total']} item(s)"]
        for item in out["items"]:
            lines.append(f"- {item.get('action') or item.get('type') or item.get('code') or item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Legal {act}: ok (information, never legal advice)"

__all__ = ["LEGAL_QUERY_ACTIONS","READS","WRITES","legal_is_write",
           "legal_query","format_legal_query"]
