"""Property parity query: one validated composition for every surface.

Reads never create stores. Listing/passport/value work is POST-only at
the endpoint because it carries owner/listing content and writes the
seen-listing/passport/estimate stores. No moral/artificial gate is
added: passport/truecost stay owner-context (owner sovereignty), the
rest is open exactly as chat has it.
"""
from __future__ import annotations
import json, os
from pathlib import Path
from typing import Any

READS = ("status","home","actions","commands","areas","norms","capabilities","specialists","doctor","health","metrics","learning","qa","demo","speed","parallel")
WRITES = ("scamcheck","passport","truecost","value","valuepick","assess","batch")
PROPERTY_QUERY_ACTIONS = READS + WRITES
_FIELDS = {"text","args","query","area","listings","workers","limit","offset","root"}
_STR = {"text","args","query","area","root"}

def property_is_write(action: Any) -> bool:
    return isinstance(action, str) and action.strip().lower().replace("-","_") in WRITES

def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "department": "property", "error_kind": kind,
            "error": msg, "provenance": "property organ"}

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
        return _err("refused", "property home must not be a symlink")
    return p

def _store_files(home: Path) -> dict[str, Path]:
    base = home / "property"
    return {"scam_seen_listings": base/"scam.db",
            "rental_passport": base/"passport.db",
            "value_estimates": base/"values.db",
            "property_passports": base/"cross_listing_passports.json"}

def _preflight(home: Path) -> dict[str, Any] | None:
    """Refuse symlinked/damaged stores by name; never silently empty."""
    for name, path in _store_files(home).items():
        if path.is_symlink() or path.parent.is_symlink():
            return _err("refused", f"{name} store must not be a symlink")
        if not path.exists():
            continue
        try:
            head = path.read_bytes()[:64]
        except OSError:
            return _err("unavailable", f"{name} store is unreadable")
        if path.suffix == ".db" and head and not head.startswith(b"SQLite format 3\x00"):
            return _err("unavailable", f"{name} store is damaged; refusing to empty it")
        if path.suffix == ".json" and head.strip():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return _err("unavailable", f"{name} store is damaged; refusing to empty it")
    return None

def _strip_paths(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_paths(v) for k, v in value.items()
                if k not in ("path","store_path","db_path","home")}
    if isinstance(value, list):
        return [_strip_paths(v) for v in value]
    return value

def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset+limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}

def property_query(action: Any = "status", *, context: Any = None, **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = action.strip().lower().replace("-","_")
    if act not in PROPERTY_QUERY_ACTIONS:
        return _err("bad_input", "unknown property action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for k in _STR & set(kw):
        if kw[k] is not None and not isinstance(kw[k], str):
            return _err("bad_input", f"{k} must be a string")
    for k in ("limit","offset","workers"):
        if k in kw and kw[k] is not None and (isinstance(kw[k], bool) or not isinstance(kw[k], int)):
            return _err("bad_input", f"{k} must be an integer")
    limit = kw.pop("limit", 20); offset = kw.pop("offset", 0)
    if limit is None: limit = 20
    if offset is None: offset = 0
    if limit < 1: return _err("bad_input", "limit must be at least 1")
    if offset < 0: return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 1:
        return _err("bad_input", "workers must be at least 1")
    listings = kw.pop("listings", None)
    if listings is not None and (not isinstance(listings, list)
            or any(not isinstance(x, str) for x in listings)):
        return _err("bad_input", "listings must be a list of strings")
    text = (kw.pop("text", None) or kw.pop("args", None) or kw.pop("query", None) or "")
    area = (kw.pop("area", None) or "").strip().lower()
    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    bad = _preflight(home)
    if bad:
        return bad
    # Point the organ's stores at this home for the call (NM_HOME seam).
    old = {k: os.environ.get(k) for k in ("NM_HOME","NOMORALS_HOME")}
    os.environ["NM_HOME"] = str(home)
    try:
        return _dispatch(act, text=text, area=area, listings=listings,
                         workers=workers, limit=limit, offset=offset,
                         context=context, home=home)
    except Exception as exc:  # organ failure named, never echoed content
        return _err("upstream", f"property organ failed ({type(exc).__name__})")
    finally:
        for k, v in old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

def _dispatch(act, *, text, area, listings, workers, limit, offset, context, home):
    from . import department as dept
    from .scam import AREA_NORMS
    base = {"ok": True, "department": "property", "action": act,
            "provenance": "property organ"}
    if act in ("status","home"):
        from .standalone import render_status, status
        report = _strip_paths(status())
        stores = {name: {"exists": p.exists(),
                         "bytes": p.stat().st_size if p.exists() else 0}
                  for name, p in _store_files(home).items()}
        return {**base, "status": report, "stores": stores,
                "count": sum(1 for s in stores.values() if s["exists"]),
                "reply": render_status(status())}
    if act in ("actions","commands"):
        items = [{"action": a, "write": a in WRITES} for a in PROPERTY_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/scamcheck","/passport","/truecost","/value","/valuepick"]}
    if act in ("areas","norms"):
        if area and area not in AREA_NORMS:
            return _err("not_found", "no norms for that area")
        items = [{"area": a, "norms": AREA_NORMS[a]} for a in sorted(AREA_NORMS)
                 if not area or a == area]
        return {**base, **_page(items, limit, offset), "live": False,
                "origin": "seeded area norms, not a live feed"}
    if act == "capabilities":
        return {**base, "capabilities": _strip_paths(dept.capability_matrix())}
    if act == "specialists":
        reg = dept.specialist_registry()
        items = reg.get("specialists", []) if isinstance(reg, dict) else []
        return {**base, **_page(list(items), limit, offset), "registry": _strip_paths(reg)}
    if act in ("doctor","health","metrics","learning","qa"):
        fn = {"doctor": dept.doctor, "health": dept.health,
              "metrics": dept.metrics, "learning": dept.learning_stats,
              "qa": dept.qa_self_check}[act]
        return {**base, act: _strip_paths(fn())}
    if act == "demo":
        return {**base, "demo": _strip_paths(dept.demo())}
    if act in ("speed","parallel"):
        return {**base, "speed": _strip_paths(
            dept.speed_proof(workers=workers or 8))}
    if act == "assess":
        if not text.strip():
            return _err("bad_input", "assess needs listing text")
        return {**base, "assessment": _strip_paths(dept.assess_listing(text))}
    if act == "batch":
        rows = listings if listings is not None else (
            [ln for ln in text.splitlines() if ln.strip()] if text.strip() else [])
        if not rows:
            return _err("bad_input", "batch needs listings")
        out = dept.assess_many(rows)
        return {**base, **_page(_strip_paths(list(out)), limit, offset)}
    # Legacy chat controls, same stores, owner-context for passport.
    from .tools import run_property
    result = run_property(act, text, context=context)
    return {**base, "reply": result.get("reply", "")}

def format_property_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Property: {out.get('error','failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action","status")
    if "items" in out:
        lines = [f"Property {act}: {out['total']} item(s)"]
        for item in out["items"]:
            lines.append(f"- {item.get('action') or item.get('area') or item.get('name') or item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Property {act}: ok (provenance: property organ)"

__all__ = ["PROPERTY_QUERY_ACTIONS","READS","WRITES","property_is_write",
           "property_query","format_property_query"]
