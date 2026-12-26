"""Reviews parity query: one validated composition for every surface.

Reads create nothing; archive/remove/prune/tick writes are POST-only
at the endpoint. Corrupt archive bytes are named unavailable, never
silently emptied. No path is echoed.
"""
from __future__ import annotations
import json, os
from pathlib import Path
from typing import Any

READS = ("status","home","actions","list","search","show","trend",
         "compare","period","weekly","monthly","quarterly","yearly",
         "health","doctor","metrics","learning","qa","capabilities",
         "job_status")
WRITES = ("archive","remove","prune","tick")
REVIEWS_QUERY_ACTIONS = READS + WRITES
_FIELDS = {"text","args","query","id","kind","first","second","weeks",
           "keep","limit","offset","root"}
_STR = {"text","args","query","id","kind","first","second","root"}
_INT = {"weeks","keep","limit","offset"}

def reviews_is_write(action: Any) -> bool:
    return isinstance(action, str) and action.strip().lower().replace("-","_") in WRITES

def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "department": "reviews", "error_kind": kind,
            "error": msg, "provenance": "reviews organ"}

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
        return _err("refused", "reviews home must not be a symlink")
    return p

def _archive_path(home: Path) -> Path:
    raw = (os.environ.get("NM_REVIEWS_ARCHIVE") or "").strip()
    return Path(raw).expanduser() if raw else home / "reviews" / "archive.json"

def _preflight(path: Path) -> dict[str, Any] | None:
    if path.is_symlink() or path.parent.is_symlink():
        return _err("refused", "review archive must not be a symlink")
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _err("unavailable", "review archive is damaged; refusing to empty it")
        if not isinstance(data, (dict, list)):
            return _err("unavailable", "review archive is damaged; refusing to empty it")
    return None

def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items()
                if k not in ("path","store_path","db_path","home","unreadable")}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value

def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset+limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}

def reviews_query(action: Any = "status", *, context: Any = None, **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = action.strip().lower().replace("-","_")
    if act not in REVIEWS_QUERY_ACTIONS:
        return _err("bad_input", "unknown reviews action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for k in _STR & set(kw):
        if kw[k] is not None and not isinstance(kw[k], str):
            return _err("bad_input", f"{k} must be a string")
    for k in _INT & set(kw):
        if kw[k] is not None and (isinstance(kw[k], bool) or not isinstance(kw[k], int)):
            return _err("bad_input", f"{k} must be an integer")
    limit = kw.pop("limit", 20); offset = kw.pop("offset", 0)
    if limit is None: limit = 20
    if offset is None: offset = 0
    if limit < 1: return _err("bad_input", "limit must be at least 1")
    if offset < 0: return _err("bad_input", "offset must be at least 0")
    weeks = kw.pop("weeks", None); keep = kw.pop("keep", None)
    if weeks is not None and weeks < 1:
        return _err("bad_input", "weeks must be at least 1")
    if keep is not None and keep < 0:
        return _err("bad_input", "keep must be at least 0")
    text = (kw.pop("text", None) or kw.pop("args", None) or kw.pop("query", None) or "")
    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    path = _archive_path(home)
    bad = _preflight(path)
    if bad:
        return bad
    try:
        return _dispatch(act, text=text, limit=limit, offset=offset,
                         weeks=weeks, keep=keep, home=home, path=path, **kw)
    except Exception as exc:
        return _err("upstream", f"reviews organ failed ({type(exc).__name__})")

def _dispatch(act, *, text, limit, offset, weeks, keep, home, path, **kw):
    from .archive import ReviewArchive
    base = {"ok": True, "department": "reviews", "action": act,
            "provenance": "reviews organ"}
    archive = ReviewArchive(path)
    if act in ("status","home"):
        if path.exists():
            stats = _strip(archive.stats())
        else:
            stats = {"schema_version": 1, "reviews": 0, "kinds": {},
                     "backup_exists": False, "recovered_from_backup": False,
                     "migrated_from": None}
        return {**base, "status": stats, "count": stats["reviews"],
                "reply": f"Reviews — status\nArchived reviews: {stats['reviews']}"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES} for a in REVIEWS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/reviews status","/reviews list","/reviews weekly"]}
    if act == "list":
        rows = archive.list(kind=(kw.get("kind") or "")) if path.exists() else []
        return {**base, **_page(_strip(rows), limit, offset)}
    if act == "search":
        if not text.strip():
            return _err("bad_input", "search needs query text")
        rows = archive.search(text) if path.exists() else []
        return {**base, **_page(_strip(rows), limit, offset)}
    if act == "show":
        rid = (kw.get("id") or text).strip()
        if not rid:
            return _err("bad_input", "show needs a review id")
        row = archive.get(rid) if path.exists() else None
        if row is None:
            return _err("not_found", "unknown archived review")
        return {**base, "review": _strip(row),
                "reply": str(row.get("markdown") or row.get("week_label") or rid)}
    if act == "trend":
        return {**base, "trend": archive.trend() if path.exists()
                else {"weeks": 0, "reliability": [], "wins": [],
                      "slipped": [], "blocked": [], "focus_seconds": []}}
    if act == "compare":
        first = (kw.get("first") or "").strip(); second = (kw.get("second") or "").strip()
        if not first or not second:
            parts = text.split()
            if len(parts) == 2:
                first, second = parts
        if not first or not second:
            return _err("bad_input", "compare needs first and second review ids")
        if not path.exists() or archive.get(first) is None or archive.get(second) is None:
            return _err("not_found", "unknown archived review")
        return {**base, **archive.compare(first, second)}
    if act in ("period","monthly","quarterly","yearly"):
        n = weeks or {"monthly":4,"quarterly":13,"yearly":52}.get(act, 4)
        result = archive.period(weeks=n) if path.exists() else {
            "ok": False, "weeks_covered": 0,
            "error": "no weekly reviews supplied; nothing invented"}
        if not result.get("ok"):
            return {**base, "ok": False, "error_kind": "not_found",
                    "error": result.get("error","no archived weeks"),
                    "weeks_covered": 0}
        return {**base, **_strip(result), "reply": result.get("markdown","")}
    if act == "weekly":
        from .review import build_weekly_review
        review = build_weekly_review()
        return {**base, "review": review.to_dict(),
                "reply": review.render_markdown()}
    if act in ("health","doctor","metrics","learning","qa","capabilities"):
        from .department import run_reviews_department
        verb = {"doctor":"status","qa":"qa"}.get(act, act)
        result = _strip(run_reviews_department(verb))
        return {**base, act: result, "ok": bool(result.get("ok", True))}
    if act == "job_status":
        from .jobs import WEEKLY_REVIEW_JOB, WEEKLY_REVIEW_TOOL
        return {**base, "job": WEEKLY_REVIEW_JOB, "tool": WEEKLY_REVIEW_TOOL,
                "count": archive.stats()["reviews"] if path.exists() else 0}
    if act == "archive":
        from .review import build_weekly_review
        row = archive.put(build_weekly_review())
        return {**base, "review": _strip(row),
                "reply": f"Archived weekly review {row['id']}."}
    if act == "remove":
        rid = (kw.get("id") or text).strip()
        if not rid:
            return _err("bad_input", "remove needs a review id")
        if not path.exists() or not archive.remove(rid):
            return _err("not_found", "unknown archived review")
        return {**base, "removed": True, "reply": "Archived review removed."}
    if act == "prune":
        if keep is None:
            return _err("bad_input", "prune needs keep")
        pruned = archive.prune(keep=keep) if path.exists() and keep > 0 else 0
        return {**base, "pruned": pruned,
                "reply": f"Pruned {pruned} archived review(s); keep={keep}."}
    if act == "tick":
        from types import SimpleNamespace
        from .jobs import run_weekly_review_tick_once
        ctx = SimpleNamespace(settings=SimpleNamespace(home_path=str(home)))
        result = _strip(run_weekly_review_tick_once(context=ctx))
        return {**base, **result, "ok": bool(result.get("ok", True))}
    return _err("bad_input", "unknown reviews action")

def format_reviews_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Reviews: {out.get('error','failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action","status")
    if "items" in out:
        lines = [f"Reviews {act}: {out['total']} item(s)"]
        for item in out["items"]:
            label = item.get("id") or item.get("action") or item.get("week_label") or item
            lines.append(f"- {label}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Reviews {act}: ok"

def control_reviews(tail: Any = "", *, context: Any = None) -> str:
    """Plain-words chat door: ``/reviews status|list|weekly|search <q>``."""
    if tail is not None and not isinstance(tail, str):
        return "Reviews: command needs text"
    raw = (tail or "").strip()
    if not raw:
        return format_reviews_query(reviews_query("status", context=context))
    verb, _, rest = raw.partition(" ")
    verb = verb.lower().replace("-","_")
    if verb not in REVIEWS_QUERY_ACTIONS:
        return ("Usage: /reviews status | list | weekly | monthly | "
                "search <words> | show <id> | trend | archive")
    kw: dict[str, Any] = {}
    if verb in ("search",):
        kw["query"] = rest.strip()
    elif verb in ("show","remove"):
        kw["id"] = rest.strip()
    elif verb == "compare":
        kw["text"] = rest.strip()
    elif verb == "prune":
        try:
            kw["keep"] = int(rest.strip())
        except ValueError:
            return "Usage: /reviews prune <keep>"
    return format_reviews_query(reviews_query(verb, context=context, **kw))

__all__ = ["REVIEWS_QUERY_ACTIONS","READS","WRITES","reviews_is_write",
           "reviews_query","format_reviews_query","control_reviews"]
