"""Deals tool - exposes Naija Shopping Engine as a tool for the agent.

This is the tool interface layer. The actual scraping engine lives in
nomorals.integrations.naija_shopping.

Usage from agent:
    deals(action="scan", query="iphone 15", max_price=500000)
    deals(action="steals", threshold=70)
    deals(action="track", url="https://...", target_price=100000)
    deals(action="watchlist")
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_home
from ..integrations.naija_shopping import NaijaShoppingEngine
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = ["register", "init_deals_tool", "init_deal_hunter",
           "deals_query", "format_deals_query"]

_log = get_logger(__name__)

_engine: NaijaShoppingEngine | None = None
_hunter: Any = None
_lazy_context: Any = None


def _get_engine() -> NaijaShoppingEngine:
    """Get or create the shopping engine singleton.

    Lazily builds the engine from the registry context on first use, so
    the tool works in chat without an explicit init call. An explicitly
    injected engine (init_deals_tool) still wins.
    """
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def _build_engine() -> NaijaShoppingEngine:
    """Build a NaijaShoppingEngine from the captured registry context.

    Construction goes through the integrations facade (AA-11):
    ``expose.make_naija_shopping`` is the one place the engine is
    assembled from a db + browser pair.
    """
    from ..integrations import expose as _expose
    from ..storage.db import Database
    from ..tools.browser import BrowserSession

    db = getattr(_lazy_context, "db", None) if _lazy_context else None
    if db is None:
        # Slice 195: the shopping DB lives under the data home
        # (``$NM_HOME/shopping.db``), resolved at call time — the old
        # ``~/.nomorals`` literal ignored NM_HOME. Same file as the
        # price-history tool's shopping DB (slice 194).
        import os
        home = str(nm_home())
        os.makedirs(home, exist_ok=True)
        db = Database(os.path.join(home, "shopping.db"))
    browser = BrowserSession(name="deals")
    engine = _expose.make_naija_shopping(db, browser)
    _log.info("deals engine lazily initialized")
    return engine


def _get_hunter() -> Any:
    """Get or create the NaijaDealHunter singleton (price-drop alerts).

    Lazily builds from the registry context when a vault-backed
    AccountManager is available; otherwise raises an actionable error.
    """
    global _hunter
    if _hunter is None:
        _hunter = _build_hunter()
    return _hunter


def _build_hunter() -> Any:
    from ..accounts.manager import AccountManager
    from ..accounts.vault import VaultLockedError, open_vault
    from ..integrations.naija_deals import NaijaDealHunter
    from ..storage.db import Database

    db = getattr(_lazy_context, "db", None) if _lazy_context else None
    if db is None:
        # Slice 195: same home-seam default as _build_engine.
        import os as _os
        home = str(nm_home())
        _os.makedirs(home, exist_ok=True)
        db = Database(_os.path.join(home, "shopping.db"))
    try:
        vault = open_vault(db, context=_lazy_context, actor="deals")
    except VaultLockedError:
        # Slice 255: a fresh home has no vault and no owner credential
        # at hand, so open_vault raises VaultLockedError — but the
        # hunter never reads its account manager (no hunter method
        # touches it; the integration's own registry factory already
        # passes None when the context carries no manager). Raising a
        # bare RuntimeError here crashed every hunter action on a
        # fresh home. Build the hunter without an account manager
        # instead; when a credential IS available the vault still
        # opens above and the real manager is passed. No vault is
        # created, no lock is bypassed, no credential is invented.
        _log.info(
            "deal hunter running without the credential vault "
            "(fresh home): deal discovery needs no credentials")
        return NaijaDealHunter(None, db)
    hunter = NaijaDealHunter(AccountManager(vault), db)
    _log.info("deal hunter lazily initialized")
    return hunter


def init_deal_hunter(hunter: Any) -> None:
    """Initialize the deal hunter (price-drop monitoring/alerts)."""
    global _hunter
    _hunter = hunter
    _log.info("Deal hunter initialized")


def init_deals_tool(engine: NaijaShoppingEngine) -> None:
    """Initialize the deals tool with a shopping engine instance."""
    global _engine
    _engine = engine
    _log.info("Deals tool initialized")


async def deals(action: str, **kwargs: Any) -> dict[str, Any]:
    """Deals tool - search, track, and find steals across Nigerian marketplaces.
    
    Args:
        action: One of: scan, compare, steals, track, watchlist, check_watchlists
        **kwargs: Action-specific parameters
        
    Returns:
        Dict with results
    """
    engine = kwargs.pop("_engine", None) or _get_engine()
    _hunter_inj = kwargs.pop("_hunter", None)
    
    if action == "scan":
        query = kwargs.get("query", "")
        max_price = kwargs.get("max_price", float("inf"))
        sites = kwargs.get("sites")
        
        snapshots = await engine.scan_category(
            query,
            sites=sites,
            max_price=max_price,
        )
        
        return {
            "action": "scan",
            "query": query,
            "results_count": len(snapshots),
            "results": [s.to_dict() for s in snapshots[:int(kwargs.get("limit") or 20)]],
        }
    
    elif action == "compare":
        query = kwargs.get("query", "")
        sites = kwargs.get("sites")
        max_price = kwargs.get("max_price", float("inf"))
        
        report = await engine.compare_prices(
            query,
            sites=sites,
            max_price=max_price,
        )
        
        return {"action": "compare", **report}
    
    elif action == "steals":
        threshold = kwargs.get("threshold", 70)
        limit = kwargs.get("limit", 20)
        
        steals = await engine.get_steals(threshold=threshold, limit=limit)
        
        return {
            "action": "steals",
            "threshold": threshold,
            "count": len(steals),
            "steals": [s.to_dict() for s in steals],
        }
    
    elif action == "track":
        url = kwargs.get("url", "")
        user_id = kwargs.get("user_id", "")
        target_price = kwargs.get("target_price", 0)
        
        if not url or not user_id:
            return {"error": "url and user_id required"}
        
        watchlist = await engine.track_url(url, user_id, target_price=target_price)
        
        return {
            "action": "track",
            "watchlist_id": watchlist.watchlist_id,
            "product_url": watchlist.product_url,
            "target_price": watchlist.target_price,
        }
    
    elif action == "watchlist":
        user_id = kwargs.get("user_id", "")
        if not user_id:
            return {"error": "user_id required"}
        
        # Through the engine, so the seam rung serves the read too
        # (a direct query here would read the SQLite fossil).
        items = engine.list_watchlists(user_id)

        return {
            "action": "watchlist",
            "count": len(items),
            "items": items,
        }
    
    elif action == "check_watchlists":
        triggered = await engine.check_watchlists()
        
        return {
            "action": "check_watchlists",
            "triggered_count": len(triggered),
            "triggered": [w.to_dict() for w in triggered],
        }

    elif action == "hunt":
        # NaijaDealHunter: find deals with discount scoring
        hunter = _hunter_inj or _get_hunter()
        category = kwargs.get("category", "")
        max_price = kwargs.get("max_price", float("inf"))
        min_discount = kwargs.get("min_discount", 0)
        deals_found = await hunter.find_deals(
            category=category, max_price=max_price, min_discount=min_discount
        )
        return {
            "action": "hunt",
            "count": len(deals_found),
            "deals": [d.to_dict() for d in deals_found],
        }

    elif action == "flash":
        hunter = _hunter_inj or _get_hunter()
        limit = kwargs.get("limit", 10)
        sales = await hunter.find_flash_sales(limit=limit)
        return {
            "action": "flash",
            "count": len(sales),
            "sales": [s.to_dict() for s in sales],
        }

    elif action == "deal_alerts":
        hunter = _hunter_inj or _get_hunter()
        user_id = kwargs.get("user_id", "")
        if user_id:
            alerts = await hunter.get_user_alerts(user_id)
        else:
            alerts = await hunter.check_alerts()
        return {
            "action": "deal_alerts",
            "count": len(alerts),
            "alerts": [a.to_dict() for a in alerts],
        }

    elif action == "price_history":
        hunter = _hunter_inj or _get_hunter()
        url = kwargs.get("url", "")
        history = await hunter.price_history(url)
        return {
            "action": "price_history",
            "history": history.to_dict() if hasattr(history, "to_dict") else str(history),
        }

    else:
        return {"error": f"Unknown action: {action}"}


def register(registry: Any) -> None:
    """Register the deals tool with the tool registry."""
    global _lazy_context
    _lazy_context = getattr(registry, "context", None)
    def _deals_sync(action: str, **kwargs: Any) -> dict[str, Any]:
        """Sync wrapper — the registry dispatches synchronously."""
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            # Already in a loop (shouldn't happen via registry, but be safe):
            # run in a fresh thread with its own loop.
            import concurrent.futures
            with ThreadPoolExecutor(max_workers=1, work_kind="io") as pool:  # deal fetches
                return pool.submit(
                    asyncio.run, deals(action, **kwargs)).result()
        return asyncio.run(deals(action, **kwargs))

    registry.register(
        name="deals",
        fn=_deals_sync,
        description="Search, track, compare, and find steals across Nigerian marketplaces (Jumia, Konga, Jiji, Kara, SLOT, Temu, AliExpress, eBay, Banggood, Amazon)",
        capability="net.out",
        parameters={
            "action": {
                "type": "string",
                "enum": ["scan", "compare", "steals", "track", "watchlist", "check_watchlists",
                         "hunt", "flash", "deal_alerts", "price_history"],
                "description": "Action to perform (compare = cross-site cheapest-price comparison; hunt/flash/deal_alerts/price_history use the DealHunter price-drop engine)",
            },
            "query": {"type": "string", "description": "Search query (for scan/compare)"},
            "sites": {"type": "array", "description": "Sites to scan (for scan/compare)"},
            "max_price": {"type": "number", "description": "Maximum price in Naira"},
            "threshold": {"type": "number", "description": "Steal score threshold (0-100)"},
            "url": {"type": "string", "description": "Product URL to track"},
            "user_id": {"type": "string", "description": "User ID for watchlist"},
            "target_price": {"type": "number", "description": "Target price for alert"},
        },
    )


# --- deals_query: composed parity surface (wave 124) ---
_SITES = ("jumia", "konga", "jiji", "kara", "slot", "temu",
          "aliexpress", "ebay", "banggood", "amazon")
_ACTIONS = ("status", "home", "sites", "scan", "compare", "steals",
            "track", "watchlist", "check_watchlists", "hunt",
            "flash", "deal_alerts", "price_history")
_LIST_KEYS = {"scan": "results", "steals": "steals",
              "watchlist": "items", "check_watchlists": "triggered",
              "hunt": "deals", "flash": "sales",
              "deal_alerts": "alerts"}


def _bad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": "naija marketplaces (deals organ)"}


def deals_query(action="status", *, query="", sites=None,
                max_price=None, threshold=70, url="", user_id="",
                target_price=0, category="", min_discount=0,
                limit=20, offset=0, engine=None, hunter=None):
    """Composed deals surface: paged lists, validation before any
    network/store touch, provenance named, prices as returned by
    the marketplaces (never invented or dressed as live-verified)."""
    action = str(action or "status").strip().lower()
    if action not in _ACTIONS:
        return _bad(f"unknown deals action {action!r}")
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _bad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _bad("limit >= 1 and offset >= 0")
    for name, val in (("max_price", max_price),
                      ("target_price", target_price),
                      ("threshold", threshold),
                      ("min_discount", min_discount)):
        if val is not None and (isinstance(val, bool)
                                or not isinstance(val, (int, float))):
            return _bad(f"{name} must be a number")
    if sites is not None:
        if isinstance(sites, str):
            sites = [x.strip().lower() for x in sites.split(",")
                     if x.strip()]
        if not isinstance(sites, (list, tuple)) or any(
                str(x).lower() not in _SITES for x in sites):
            return _bad(f"sites must be among {', '.join(_SITES)}")
        sites = [str(x).lower() for x in sites]
    if action in ("status", "home"):
        return {"ok": True, "action": action, "actions": list(_ACTIONS),
                "sites": list(_SITES),
                "source": "naija marketplaces (deals organ)",
                "note": "prices as returned by each marketplace; "
                        "scan/compare/hunt hit the network"}
    if action == "sites":
        page = list(_SITES)[offset:offset + limit]
        return {"ok": True, "action": action, "sites": page,
                "count": len(page), "total": len(_SITES),
                "has_more": offset + len(page) < len(_SITES),
                "source": "naija marketplaces (deals organ)"}
    if action in ("scan", "compare") and not str(query).strip():
        return _bad(f"deals {action} needs query")
    if action == "track" and not (str(url).strip()
                                  and str(user_id).strip()):
        return _bad("deals track needs url and user_id")
    if action == "watchlist" and not str(user_id).strip():
        return _bad("deals watchlist needs user_id")
    if action == "price_history" and not str(url).strip():
        return _bad("deals price_history needs url")
    import asyncio
    import math
    kwargs = {"query": query, "sites": sites,
              "max_price": (float("inf") if max_price is None
                            else max_price),
              "threshold": threshold, "url": url,
              "user_id": user_id, "target_price": target_price,
              "category": category, "min_discount": min_discount,
              "limit": offset + limit + 1, "_engine": engine,
              "_hunter": hunter}
    if not math.isfinite(kwargs["max_price"]) and max_price is not None:
        return _bad("max_price must be finite")
    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            out = asyncio.run(deals(action, **kwargs))
        else:
            with ThreadPoolExecutor(max_workers=1,
                                    work_kind="io") as pool:
                out = pool.submit(
                    asyncio.run, deals(action, **kwargs)).result()
    except Exception as exc:  # upstream named, never faked
        return {"ok": False, "error_kind": "upstream",
                "error": f"{type(exc).__name__}: {exc}"[:400],
                "source": "naija marketplaces (deals organ)"}
    if not isinstance(out, dict) or out.get("error"):
        return {"ok": False, "error_kind": "upstream",
                "error": str((out or {}).get("error")
                             or "deals failed")[:400],
                "source": "naija marketplaces (deals organ)"}
    out = {"ok": True, **out,
           "source": "naija marketplaces (deals organ)"}
    key = _LIST_KEYS.get(action)
    if key and isinstance(out.get(key), list):
        full = out[key]
        # scan/hunt/flash fetch offset+limit rows; total is a floor
        # when the fetch window filled.
        fetched = len(full)
        page = full[offset:offset + limit]
        out[key] = page
        out["count"] = len(page)
        out["total"] = fetched
        out["total_is_floor"] = fetched > offset + limit
        out["has_more"] = fetched > offset + len(page)
    return out


def format_deals_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Deals: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Deals ready — scan/compare/steals/hunt/flash/"
                "track across " + ", ".join(out["sites"]) + ".")
    key = _LIST_KEYS.get(action)
    if key:
        rows = out.get(key) or []
        lines = [f"Deals {action}: {out.get('count', len(rows))} "
                 f"shown" + (" (more available)"
                             if out.get("has_more") else "")]
        for r in rows[:10]:
            if isinstance(r, dict):
                name = (r.get("title") or r.get("name")
                        or r.get("product_url") or r.get("url") or "")
                price = r.get("price") or r.get("current_price") or ""
                lines.append(f"- {name} {price}".rstrip())
            else:
                lines.append(f"- {r}")
        return "\n".join(lines)
    return f"Deals {action}: done (source: {out.get('source')})."
