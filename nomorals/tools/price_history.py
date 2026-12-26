"""Price-watch tool: the CamelCamelCamel rung for the brain.

"Watch this on Amazon, tell me under $50" over the price-history
organ — not a standalone tracker. The organ
(:mod:`nomorals.commerce.price_history`) owns the watches, the
journalled points, the alert discipline and the chart; this
module is only the surface between the brain and the organ, plus
the live price fetcher built on the shopping engine (the organ
itself never imports the L5 engine — the fetcher is injected).

The fetcher: a product URL goes through the deal hunter's
``get_price_detail`` (price + stock sniffing); a search phrase
goes through the shopping engine's ``scan_category`` (cheapest
snapshot on the marketplace). Either way a price the fetcher
cannot observe is reported as no observation, never invented.

Wave 186 composes the organ into one validated query surface —
``price_history_query`` + ``format_price_history_query`` — for
endpoint / brain / plain-words parity. No second store: reads
page the organ's own watches/journal and create nothing on a
fresh home; watch/unwatch/check/check_all/chart write through
it and are POST-only, as is parse (the owner's words never ride
a query string). ``action=history`` is the paged journal read;
``action=chart`` renders the PNG under
``<home>/commerce/price_charts/`` — the chart carries the true
start date, the day watching began.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..commerce.price_history import (
    AMAZON_SERIES,
    MARKETPLACES,
    PriceHistoryStore,
    _db_path_for,
    _parse_target,
    _resolve_home,
    _store_present,
    format_history,
    format_minor,
    format_watches,
    parse_price_request,
    trend_stats,
)
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = ["register", "build_fetcher", "init_price_history_tool",
           "price_watch", "PRICE_HISTORY_QUERY_ACTIONS",
           "price_history_is_write", "price_history_query",
           "format_price_history_query"]

_log = get_logger(__name__)

_engine: Any = None
_hunter: Any = None
_lazy_context: Any = None

PRICE_HISTORY_QUERY_ACTIONS = (
    "status", "home", "actions", "marketplaces", "list", "show",
    "history", "parse", "watch", "unwatch", "check", "check_all",
    "chart")
_PRICE_HISTORY_ALIASES = {
    "catalogue": "actions", "catalog": "actions",
    "watches": "list", "get": "show", "add": "watch",
    "track": "watch", "remove": "unwatch", "drop": "unwatch",
    "refresh": "check", "graph": "chart"}
_PRICE_HISTORY_WRITE_ACTIONS = frozenset(
    ("parse", "watch", "unwatch", "check", "check_all", "chart"))
_PRICE_HISTORY_SOURCE = (
    "Devon price-history organ (own journalled checks across "
    "Amazon/Jumia/Konga/Jiji/Kara/SLOT/Temu/AliExpress/eBay/"
    "Banggood; history starts the day watching began, a price "
    "not observed is never invented, alerts fire once per drop "
    "level and once per back-in-stock)")
_MAX_PRODUCT_CHARS = 1000
_MAX_TEXT_CHARS = 2000
_MAX_QUERY_CHARS = 200
_UNSET: Any = object()


def price_history_is_write(action: Any) -> bool:
    """True when the action writes/fetches/renders (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PRICE_HISTORY_ALIASES.get(act, act) \
        in _PRICE_HISTORY_WRITE_ACTIONS


def _home_of(context: Any) -> str:
    return _resolve_home(None, context)


def _store_of(context: Any, home: Any = None,
              now: float | None = None) -> PriceHistoryStore:
    resolved = _resolve_home(home, context)
    return PriceHistoryStore(
        _db_path_for(resolved),
        now=(lambda: now) if now is not None else None)


def _get_engine() -> Any:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def _build_engine() -> Any:
    from ..integrations import expose as _expose
    from ..storage.db import Database
    from ..tools.browser import BrowserSession

    db = getattr(_lazy_context, "db", None) if _lazy_context else None
    if db is None:
        # Slice 194: the shopping DB lives under the data home
        # (``$NM_HOME/shopping.db``), resolved at call time — the old
        # ``~/.nomorals`` literal ignored NM_HOME. Wave 186: the
        # same home seam the watches use (context home, else
        # NM_HOME), so fetcher and journal agree on the home.
        home = _resolve_home(None, _lazy_context)
        os.makedirs(home, exist_ok=True)
        db = Database(os.path.join(home, "shopping.db"))
    browser = BrowserSession(name="price_history")
    return _expose.make_naija_shopping(db, browser)


def _get_hunter() -> Any:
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
        # Slice 194: same home-seam default as _build_engine.
        home = _resolve_home(None, _lazy_context)
        os.makedirs(home, exist_ok=True)
        db = Database(os.path.join(home, "shopping.db"))
    try:
        vault = open_vault(db, context=_lazy_context,
                           actor="price_history")
    except VaultLockedError:
        # Slice 255: same fresh-home shape as tools/deals.py — the
        # hunter never reads its account manager, so a locked vault
        # must not crash the price fetcher with a bare RuntimeError.
        # Build the hunter without one; a credentialed home still
        # opens the vault above. No vault created, no lock bypassed.
        _log.info(
            "deal hunter running without the credential vault "
            "(fresh home): price detail needs no credentials")
        return NaijaDealHunter(None, db)
    return NaijaDealHunter(AccountManager(vault), db)


def init_price_history_tool(*, engine: Any = None,
                            hunter: Any = None) -> None:
    """Inject a ready engine/hunter (tests and explicit setup)."""
    global _engine, _hunter
    if engine is not None:
        if not callable(getattr(engine, "scan_category", None)):
            raise ValueError("engine needs scan_category()")
        _engine = engine
    if hunter is not None:
        if not callable(getattr(hunter, "get_price_detail", None)):
            raise ValueError("hunter needs get_price_detail()")
        _hunter = hunter


def _run_async(coro: Any) -> Any:
    """Run one async fetch from sync code (the deals-tool shape)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        with ThreadPoolExecutor(max_workers=1, work_kind="io") as pool:  # price fetches
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def _stock_flag(value: Any) -> bool:
    return value if isinstance(value, bool) else True


def build_fetcher(*, engine: Any = None, hunter: Any = None
                  ) -> Callable[[str, str], list[dict[str, Any]] | None]:
    """Live price fetcher over the shopping engine.

    URL → the deal hunter's page fetch (price + stock sniffing);
    search phrase → the engine's category scan (cheapest snapshot
    on the marketplace). Returns a list of per-series observations
    (``series``/``price`` or ``price_minor``/``currency``/
    ``in_stock``), ``[]`` when nothing was observed, None only
    when the engine itself is unavailable. Never raises: garbage
    detail/snapshots (bool/NaN/inf/string prices, "false" stock
    flags) are no observation, never a journalled price.
    """
    if engine is not None and not callable(
            getattr(engine, "scan_category", None)):
        raise ValueError("engine needs scan_category()")
    if hunter is not None and not callable(
            getattr(hunter, "get_price_detail", None)):
        raise ValueError("hunter needs get_price_detail()")
    eng = engine if engine is not None else _get_engine()
    hun = hunter

    def fetch(product_ref: str, marketplace: str
              ) -> list[dict[str, Any]] | None:
        if not isinstance(product_ref, str) \
                or not product_ref.strip():
            return []
        if marketplace is not None \
                and not isinstance(marketplace, str):
            return []
        ref = product_ref.strip()
        market = (marketplace or "amazon").strip().lower()
        if market not in MARKETPLACES:
            return []
        try:
            if ref.startswith("http"):
                hunter_ = hun if hun is not None else _get_hunter()
                vendor = hunter_._detect_vendor_from_url(ref)
                if not isinstance(vendor, str) or not vendor.strip():
                    vendor = market
                detail = _run_async(
                    hunter_.get_price_detail(ref, vendor))
                if not isinstance(detail, dict):
                    return []
                price = detail.get("price")
                if isinstance(price, bool) \
                        or not isinstance(price, (int, float)) \
                        or not math.isfinite(float(price)) \
                        or float(price) <= 0:
                    return []
                series = ("amazon" if market == "amazon" else market)
                return [{
                    "series": series, "price": float(price),
                    "currency": MARKETPLACES.get(market, {}).get(
                        "currency", ""),
                    "in_stock": _stock_flag(detail.get("in_stock")),
                }]
            snaps = _run_async(
                eng.scan_category(ref, sites=[market]))
            if not isinstance(snaps, (list, tuple)):
                return []
            usable = []
            for snap in snaps:
                price_ngn = getattr(snap, "price_ngn", None)
                if isinstance(price_ngn, bool) \
                        or not isinstance(price_ngn, (int, float)) \
                        or not math.isfinite(float(price_ngn)) \
                        or float(price_ngn) <= 0:
                    continue
                usable.append(snap)
            mine = [s for s in usable
                    if getattr(s, "site", None) == market]
            pool = mine or usable
            if not pool:
                return []
            best = min(pool, key=lambda s: float(s.price_ngn))
            return [{
                "series": market,
                "price_minor": int(round(float(best.price_ngn) * 100)),
                "currency": "NGN",
                "in_stock": _stock_flag(
                    getattr(best, "in_stock", True)),
            }]
        except Exception:
            return []

    return fetch


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-",
                  text.lower() if isinstance(text, str) else "") \
        .strip("-")
    return slug[:60] or "product"


def _chart_path(home: str | None, watch_id: str, product_ref: str) -> str:
    # Wave 186: no home means the home seam (NM_HOME), never a
    # cwd-relative commerce/ directory wherever Devon was launched.
    resolved = _resolve_home(home, None)
    base = Path(resolved) / "commerce" / "price_charts"
    base.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d")
    tail = watch_id[-6:] if isinstance(watch_id, str) else "watch"
    tail = re.sub(r"[^A-Za-z0-9_-]+", "", tail) or "watch"
    return str(base / f"{_slug(product_ref)}-{tail}-{stamp}.png")


# ── wave 186: the composed query surface ──────────────────────────────

def _ph_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message, "text": message,
            "source": _PRICE_HISTORY_SOURCE}


def _ph_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _watch_row(w: Any) -> dict[str, Any]:
    return {
        "id": w.id, "watch_id": w.id, "product_ref": w.product_ref,
        "marketplace": w.marketplace, "series": w.series,
        "label": w.label, "target_minor": w.target_minor,
        "target": format_minor(w.target_minor, w.currency)
        if w.target_minor else "",
        "threshold_pct": w.threshold_pct, "currency": w.currency,
        "last_minor": w.last_minor,
        "last_price": format_minor(w.last_minor, w.last_currency)
        if w.last_minor else "",
        "last_currency": w.last_currency,
        "alerted_minor": w.alerted_minor,
        "last_in_stock": w.last_in_stock, "active": w.active,
        "created_at": w.created_at, "last_checked": w.last_checked,
        "cooldown_h": w.cooldown_h}


def _check_row(result: dict[str, Any]) -> dict[str, Any]:
    alert = result.get("alert")
    return {
        "ok": bool(result.get("ok")),
        "watch_id": result.get("watch_id", ""),
        "points": result.get("points", 0),
        "observed_series": list(result.get("observed_series") or []),
        "skipped_observations":
            result.get("skipped_observations", 0),
        "fetch_error": result.get("fetch_error", ""),
        "alert": (alert.text if alert is not None else ""),
        "alert_kind": (alert.kind if alert is not None else "")}


def price_history_query(action: str = "status", *,
                        product_ref: str = "", watch_id: str = "",
                        marketplace: str = "", series: str = "",
                        target_minor: Any = 0, target_text: str = "",
                        threshold_pct: Any = 10.0, currency: str = "",
                        cooldown_hours: Any = 24.0, text: str = "",
                        query: str = "", days: Any = None,
                        workers: Any = 8, check_now: Any = False,
                        include_inactive: Any = False,
                        limit: Any = 20, offset: Any = 0,
                        home: Any = None, context: Any = None,
                        fetcher: Any = _UNSET,
                        now: Any = None) -> dict[str, Any]:
    """Compose the price-history organ exactly. All validation
    (unknown action, bool paging, non-string fields, garbage
    marketplace/series/currency/target/threshold/cooldown/days/
    workers, non-bool flags, malformed fetcher/now/home) runs
    before any store or network touch; reads create nothing on a
    fresh home and never build the live fetcher. An exact active
    duplicate watch and an ambiguous product match are refused,
    unknown/inactive watches and a chart with no points are
    not_found, no price source is unavailable, and a source that
    observed nothing usable is upstream — never a faked price."""
    if action is not None and not isinstance(action, str):
        return _ph_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PRICE_HISTORY_ALIASES.get(raw, raw)
    if action not in PRICE_HISTORY_QUERY_ACTIONS:
        return _ph_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(PRICE_HISTORY_QUERY_ACTIONS)}; I can watch "
            "a price, list/show watches, show the history or chart, "
            "check now, or stop watching",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _ph_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _ph_err("limit must be >= 1 and offset >= 0",
                       action=action)
    strings: dict[str, str] = {}
    for label, value in (("product_ref", product_ref),
                         ("watch_id", watch_id),
                         ("marketplace", marketplace),
                         ("series", series),
                         ("target_text", target_text),
                         ("currency", currency), ("text", text),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _ph_err(f"{label} must be a string",
                           action=action)
        strings[label] = (value or "").strip()
    product_ref = strings["product_ref"]
    watch_id = strings["watch_id"]
    marketplace = strings["marketplace"].lower()
    series = strings["series"].lower()
    target_text = strings["target_text"]
    currency = strings["currency"].upper()
    text = strings["text"]
    query = strings["query"].lower()
    if len(product_ref) > _MAX_PRODUCT_CHARS:
        return _ph_err(
            f"product_ref too long ({len(product_ref)} chars, "
            f"max {_MAX_PRODUCT_CHARS})", action=action)
    if len(text) > _MAX_TEXT_CHARS:
        return _ph_err(f"text too long ({len(text)} chars, "
                       f"max {_MAX_TEXT_CHARS})", action=action)
    if len(query) > _MAX_QUERY_CHARS:
        return _ph_err(f"query too long ({len(query)} chars, "
                       f"max {_MAX_QUERY_CHARS})", action=action)
    if len(watch_id) > _MAX_QUERY_CHARS \
            or len(target_text) > _MAX_QUERY_CHARS:
        return _ph_err("watch_id/target_text too long",
                       action=action)
    if marketplace and marketplace not in MARKETPLACES:
        return _ph_err(
            f"unknown marketplace {marketplace!r}; known: "
            f"{sorted(MARKETPLACES)}", action=action)
    if series:
        market = marketplace or "amazon"
        allowed = AMAZON_SERIES if market == "amazon" \
            else (market,)
        if action != "watch" and not marketplace:
            allowed = AMAZON_SERIES + tuple(MARKETPLACES)
        if series not in allowed:
            return _ph_err(
                f"series must be one of {list(allowed)} for "
                f"{market}", action=action)
    if currency and not (len(currency) == 3
                         and currency.isalpha()):
        return _ph_err("currency must be a 3-letter code",
                       action=action)
    if isinstance(target_minor, bool) \
            or not isinstance(target_minor, int) or target_minor < 0:
        return _ph_err("target_minor must be an integer >= 0",
                       action=action)
    if isinstance(threshold_pct, bool) \
            or not isinstance(threshold_pct, (int, float)) \
            or not math.isfinite(float(threshold_pct)) \
            or not 0 <= float(threshold_pct) <= 100:
        return _ph_err("threshold_pct must be between 0 and 100",
                       action=action)
    if isinstance(cooldown_hours, bool) \
            or not isinstance(cooldown_hours, (int, float)) \
            or not math.isfinite(float(cooldown_hours)) \
            or float(cooldown_hours) < 0:
        return _ph_err("cooldown_hours must be >= 0", action=action)
    if days is not None and (isinstance(days, bool)
                             or not isinstance(days, int)
                             or days < 0):
        return _ph_err("days must be an integer >= 0", action=action)
    if isinstance(workers, bool) or not isinstance(workers, int) \
            or workers < 1:
        return _ph_err("workers must be an integer >= 1",
                       action=action)
    for label, value in (("check_now", check_now),
                         ("include_inactive", include_inactive)):
        if not isinstance(value, bool):
            return _ph_err(f"{label} must be true or false",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _ph_err("home must be a string", action=action)
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or not math.isfinite(float(now))
                            or float(now) <= 0):
        return _ph_err("now must be a positive epoch", action=action)
    if fetcher is not _UNSET and fetcher is not None \
            and not callable(fetcher):
        return _ph_err("fetcher must be callable", action=action)
    if action == "watch" and not product_ref:
        return _ph_err("watch needs product_ref (a URL or product "
                       "name)", action=action)
    if action in ("show", "history", "chart", "check", "unwatch") \
            and not watch_id and not product_ref:
        return _ph_err(f"{action} needs watch_id or product_ref",
                       action=action)
    if action == "parse" and not text:
        return _ph_err("parse needs text", action=action)
    # Target words are read before any touch; an unreadable or
    # conflicting target is refused, never silently dropped.
    if action == "watch" and target_text:
        parsed_minor, parsed_currency = _parse_target(
            target_text, marketplace or "amazon")
        if not parsed_minor:
            return _ph_err(
                f"could not read a target from {target_text!r} — "
                "say it like 'under $50' or 'under ₦200k'",
                action=action)
        if target_minor and target_minor != parsed_minor:
            return _ph_err(
                "target_minor and target_text disagree",
                action=action)
        if currency and parsed_currency \
                and currency != parsed_currency:
            return _ph_err("currency and target_text disagree",
                           action=action)
        target_minor = parsed_minor
        currency = currency or parsed_currency

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PRICE_HISTORY_QUERY_ACTIONS),
        "post_only": [a for a in PRICE_HISTORY_QUERY_ACTIONS
                      if price_history_is_write(a)],
        "source": _PRICE_HISTORY_SOURCE}
    resolved_home = _resolve_home(home, context)
    base["home"] = resolved_home

    if action == "parse":
        parsed = parse_price_request(text)
        if parsed is None:
            reply = ("That is not a price-watch request I can "
                     "read — try 'watch the iPhone 15 on Amazon "
                     "under $900' or 'price history of iPhone 15'.")
        elif parsed["kind"] == "history":
            reply = (f"Price-history request: "
                     f"{parsed['product_ref'] or '(which product?)'}"
                     + (f" on {parsed['marketplace']}"
                        if parsed["marketplace"] else ""))
        else:
            reply = (f"Price-watch request: "
                     f"{parsed['product_ref'] or '(which product?)'}"
                     + (f" on {parsed['marketplace']}"
                        if parsed["marketplace"] else "")
                     + (f", target ≤ {format_minor(parsed['target_minor'], parsed['currency'])}"
                        if parsed["target_minor"] else ""))
        return {**base, "parsed": parsed, "reply": reply,
                "text": reply}

    present = _store_present(resolved_home)
    read_only = action in ("status", "home", "actions",
                           "marketplaces", "list", "show",
                           "history")
    store: PriceHistoryStore | None = None
    if present or not read_only:
        try:
            store = _store_of(context, resolved_home,
                              now=float(now) if now else None)
        except Exception as exc:  # noqa: BLE001 - named, not faked
            return _ph_err(
                f"price-history store unavailable: {exc}",
                kind="unavailable", action=action)

    def watches(active_only: bool = True) -> list:
        return store.list_watches(active_only=active_only) \
            if store is not None else []

    if action in ("status", "home", "actions"):
        rows = [{"name": a, "write": price_history_is_write(a)}
                for a in PRICE_HISTORY_QUERY_ACTIONS]
        if query:
            rows = [r for r in rows if query in r["name"]]
        page, meta = _ph_page(rows, limit, offset)
        active = watches()
        total = watches(active_only=False)
        fetcher_state = (
            "injected" if callable(fetcher) else
            "none (explicitly unwired)" if fetcher is None else
            "live shopping engine (built only on watch/check, "
            "never on a read)")
        note = ("watch takes product_ref + marketplace + "
                "target_text/target_minor (POST-only); list/show/"
                "history/marketplaces are stored reads; chart "
                "renders the journal PNG (POST-only)"
                + ("" if present else
                   "; no price-history store yet — watch a "
                   "product to start one"))
        reply = "Price-watch actions: " + ", ".join(
            r["name"] + (" (POST-only)" if r["write"] else "")
            for r in page)
        return {**base, "catalogue": page, **meta,
                "store_present": present,
                "active_watches": len(active),
                "total_watches": len(total),
                "marketplaces": sorted(MARKETPLACES),
                "fetcher": fetcher_state, "note": note,
                "reply": reply, "text": reply}
    if action == "marketplaces":
        rows = [{"slug": slug, "name": info["name"],
                 "currency": info["currency"],
                 "series": list(AMAZON_SERIES)
                 if slug == "amazon" else [slug]}
                for slug, info in sorted(MARKETPLACES.items())]
        if query:
            rows = [r for r in rows if query in r["slug"]
                    or query in r["name"].lower()]
        page, meta = _ph_page(rows, limit, offset)
        reply = "Marketplaces: " + ", ".join(
            f"{r['name']} ({r['slug']}, {r['currency']})"
            for r in page)
        return {**base, "marketplaces": page, **meta,
                "reply": reply, "text": reply}
    if action == "list":
        found = watches(active_only=not include_inactive)
        if marketplace:
            found = [w for w in found
                     if w.marketplace == marketplace]
        if series:
            found = [w for w in found if w.series == series]
        if query:
            found = [w for w in found
                     if query in w.product_ref.lower()
                     or query in w.marketplace
                     or query in w.series or query in w.id.lower()]
        page_objs, meta = _ph_page(found, limit, offset)
        reply = format_watches(page_objs)
        return {**base, "watches": [_watch_row(w)
                                    for w in page_objs],
                **meta, "store_present": present,
                "reply": reply, "text": reply}

    def resolve() -> tuple[Any, dict[str, Any] | None]:
        """The one watch named by id/product, or an honest error."""
        if store is None:
            return None, _ph_err(
                "no price watch yet — watch a product first",
                kind="not_found", action=action)
        if watch_id:
            found_watch = store.get(watch_id)
            if found_watch is None or not found_watch.id:
                return None, _ph_err(
                    f"no price watch {watch_id!r}",
                    kind="not_found", action=action)
            return found_watch, None
        matches = store.find_by_product(product_ref, marketplace)
        exact = [w for w in matches
                 if w.product_ref.lower() == product_ref.lower()]
        if len(exact) == 1:
            return exact[0], None
        if not matches:
            return None, _ph_err(
                f"no price watch for {product_ref!r} — say "
                f"'watch {product_ref} on amazon under $50' first",
                kind="not_found", action=action)
        if len(matches) > 1:
            page, meta = _ph_page(matches, limit, offset)
            err = _ph_err(
                f"a few watches match {product_ref!r} — say the "
                "full name, the marketplace, or the watch id",
                kind="refused", action=action)
            err.update({"matches": [_watch_row(w) for w in page],
                        **meta,
                        "reply": "\n".join(
                            [f"A few watches match "
                             f"{product_ref!r}:"]
                            + [f"• {w.label} (id {w.id})"
                               for w in page])})
            err["text"] = err["reply"]
            return None, err
        return matches[0], None

    def resolve_fetcher() -> tuple[Any, str]:
        if fetcher is not _UNSET:
            return fetcher, ""
        try:
            return build_fetcher(), ""
        except Exception as exc:  # noqa: BLE001 - named
            return None, f"live price fetcher unavailable: {exc}"

    if action == "watch":
        assert store is not None
        market = marketplace or "amazon"
        want_series = series or ("amazon" if market == "amazon"
                                 else market)
        want_currency = currency or MARKETPLACES[market]["currency"]
        for existing in store.list_watches():
            if existing.product_ref.lower() == product_ref.lower() \
                    and existing.marketplace == market \
                    and existing.series == want_series \
                    and existing.target_minor == target_minor \
                    and existing.currency == want_currency \
                    and existing.threshold_pct \
                    == float(threshold_pct):
                err = _ph_err(
                    f"already watching {existing.label} on those "
                    f"terms (id {existing.id})",
                    kind="refused", action=action)
                err.update({"watch": _watch_row(existing),
                            "watch_id": existing.id})
                return err
        try:
            watch = store.watch(
                product_ref, market, series=want_series,
                target_minor=target_minor,
                threshold_pct=float(threshold_pct),
                currency=currency,
                cooldown_hours=float(cooldown_hours))
        except ValueError as exc:
            return _ph_err(str(exc), action=action)
        out = {**base, "watch": _watch_row(watch),
               "watch_id": watch.id,
               "product_ref": watch.product_ref,
               "marketplace": watch.marketplace,
               "series": watch.series,
               "target_minor": watch.target_minor}
        reply = f"👀 Watching {watch.label} (id {watch.id})."
        if watch.target_minor:
            reply += (f" I'll tell you when it drops to "
                      f"{format_minor(watch.target_minor, watch.currency)}.")
        if check_now:
            fetch, fetch_err = resolve_fetcher()
            if fetch is None and fetch_err:
                out["check"] = None
                out["check_error"] = fetch_err
                reply += f"\nfirst check: {fetch_err}"
            else:
                result = store.check(watch, fetch)
                out["check"] = _check_row(result)
                out["check_error"] = result.get("fetch_error", "")
                out["alert"] = out["check"]["alert"]
                if out["alert"]:
                    reply += "\n" + out["alert"]
                elif out["check_error"]:
                    reply += f"\nfirst check: {out['check_error']}"
                else:
                    fresh = store.get(watch.id) or watch
                    out["watch"] = _watch_row(fresh)
                    reply += (f"\nnow {format_minor(fresh.last_minor, fresh.last_currency)}"
                              if fresh.last_minor else "")
        else:
            out["check"] = None
            out["check_error"] = ""
            reply += ("\nFirst check is pending — check now or "
                      "wait for the daily tick.")
        out["reply"] = reply
        out["text"] = reply
        return out
    if action == "check_all":
        assert store is not None
        active = store.list_watches()
        if not active:
            reply = "No active price watches to check."
            return {**base, "results": [], "count": 0, "total": 0,
                    "has_more": False, "checked": 0, "alerts": 0,
                    "reply": reply, "text": reply}
        fetch, fetch_err = resolve_fetcher()
        if fetch is None:
            return _ph_err(
                fetch_err or "no price source wired — the live "
                "fetcher supplies one", kind="unavailable",
                action=action)
        results = [_check_row(r) for r in
                   store.check_all(fetch, workers=workers)]
        page, meta = _ph_page(results, limit, offset)
        alerts = [r["alert"] for r in results if r["alert"]]
        reply = (f"Checked {len(results)} price watch(es); "
                 f"{len(alerts)} alert(s).")
        if alerts:
            reply += "\n" + "\n".join(alerts)
        out = {**base, "results": page, **meta,
               "checked": len(results), "alerts": len(alerts),
               "reply": reply, "text": reply}
        if not any(r["ok"] for r in results):
            err = _ph_err(
                "no price could be observed for any watch: "
                + "; ".join(r["fetch_error"] for r in results
                            if r["fetch_error"])[:400],
                kind="upstream", action=action)
            err.update({"results": page, **meta,
                        "checked": len(results), "alerts": 0})
            return err
        return out

    watch, error = resolve()
    if error is not None:
        return error
    assert watch is not None
    if action == "show":
        points = store.history(watch.id, days=0) \
            if store is not None else []
        stats = trend_stats(points)
        reply = format_watches([watch])
        if points:
            reply += "\n" + format_history(watch, points)
        else:
            reply += "\nno price points yet — the first check " \
                     "is pending."
        if not watch.active:
            reply += "\n(this watch is inactive)"
        return {**base, "watch": _watch_row(watch),
                "watch_id": watch.id, "n_points": len(points),
                "stats": stats, "reply": reply, "text": reply}
    if action == "history":
        assert store is not None
        points = store.history(watch.id, days=days)
        rows = [{"ts": pt.ts,
                 "date": time.strftime("%Y-%m-%d",
                                       time.gmtime(pt.ts)),
                 "series": pt.series,
                 "price_minor": pt.price_minor,
                 "price": format_minor(pt.price_minor,
                                       pt.currency),
                 "currency": pt.currency,
                 "in_stock": pt.in_stock} for pt in points]
        if query:
            rows = [r for r in rows if query in r["series"]
                    or query in r["date"]]
        page, meta = _ph_page(rows, limit, offset)
        reply = format_history(watch, points)
        return {**base, "watch": _watch_row(watch),
                "watch_id": watch.id, "points": page, **meta,
                "n_points": len(points),
                "stats": trend_stats(points),
                "started_at": (time.strftime(
                    "%Y-%m-%d", time.gmtime(points[0].ts))
                    if points else ""),
                "reply": reply, "text": reply}
    if action == "unwatch":
        assert store is not None
        if not watch.active or not store.unwatch(watch.id):
            return _ph_err(
                f"{watch.label} is not an active price watch",
                kind="not_found", action=action)
        reply = f"Stopped watching {watch.label}."
        return {**base, "watch": _watch_row(watch),
                "watch_id": watch.id, "removed": True,
                "reply": reply, "text": reply}
    if action == "check":
        assert store is not None
        if not watch.active:
            return _ph_err(
                f"{watch.label} is not an active price watch",
                kind="not_found", action=action)
        fetch, fetch_err = resolve_fetcher()
        if fetch is None and fetch_err:
            return _ph_err(fetch_err, kind="unavailable",
                           action=action)
        result = store.check(watch, fetch)
        row = _check_row(result)
        fresh = store.get(watch.id) or watch
        if not result.get("ok"):
            message = str(result.get("fetch_error")
                          or "price check failed")
            kind = "unavailable" if (
                "no price source" in message
                or "not callable" in message) else "upstream"
            err = _ph_err(message, kind=kind, action=action)
            err.update({"watch": _watch_row(fresh),
                        "watch_id": watch.id, "check": row,
                        "alert": row["alert"]})
            return err
        reply = row["alert"] or (
            f"{watch.label}: "
            + (format_minor(fresh.last_minor, fresh.last_currency)
               if fresh.last_minor else "checked")
            + (f" — {row['fetch_error']}"
               if row["fetch_error"] else ""))
        return {**base, "watch": _watch_row(fresh),
                "watch_id": watch.id, "check": row,
                "alert": row["alert"],
                "reply": reply, "text": reply}
    # chart — renders + writes the PNG (POST-only).
    assert store is not None
    points = store.history(watch.id, days=days)
    if not points:
        return _ph_err(
            f"no price points yet for {watch.label} — the first "
            "check is pending", kind="not_found", action=action)
    chart = store.chart_for(watch.id, days=days)
    if chart is None:
        return _ph_err(
            "price chart renderer unavailable (matplotlib/Pillow)",
            kind="unavailable", action=action)
    try:
        chart_path = _chart_path(resolved_home, watch.id,
                                 watch.product_ref)
        Path(chart_path).write_bytes(chart.png)
    except OSError as exc:
        return _ph_err(f"could not write price chart: {exc}",
                       kind="upstream", action=action)
    reply = format_history(watch, points, chart_path=chart_path)
    return {**base, "watch": _watch_row(watch),
            "watch_id": watch.id, "chart": chart_path,
            "chart_meta": chart.to_dict(),
            "n_points": len(points),
            "reply": reply, "text": reply}


def format_price_history_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Price watch: {out.get('error') or 'failed'}"
    lines: list[str] = []
    action = out.get("action")
    if action in ("status", "home", "actions"):
        lines.append("Price-watch actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Watches: {out.get('active_watches')} active of "
            f"{out.get('total_watches')} total; marketplaces: "
            f"{', '.join(out.get('marketplaces') or [])}; "
            f"fetcher: {out.get('fetcher')}.")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def price_watch(action: str = "list", context: Any = None,
                **kwargs: Any) -> dict[str, Any]:
    """The ``price_watch`` implementation (also called by the tool
    wrapper below, so tests can drive it without a registry).

    One composition (wave 186): delegates to price_history_query
    exactly — garbage shapes are refused there instead of silently
    coerced, and every field is validated before any store or
    network touch. The brain surface keeps its full-list shapes
    via a large default page, and watch still checks immediately
    unless check_now=false is named."""
    kwargs.setdefault("limit", 100000)
    act = str(action or "list").strip().lower().replace("-", "_")
    if _PRICE_HISTORY_ALIASES.get(act, act) == "watch":
        kwargs.setdefault("check_now", True)
    try:
        return price_history_query(action or "list",
                                   context=context, **kwargs)
    except Exception as exc:  # noqa: BLE001 — the tool never raises
        return {"ok": False, "error": f"price_watch failed: {exc}",
                "error_kind": "upstream",
                "reply": f"Could not do that: {exc}",
                "text": f"Could not do that: {exc}"}


def register(registry: Any) -> None:
    """Attach the ``price_watch`` tool."""
    global _lazy_context
    _lazy_context = getattr(registry, "context", None)
    context = registry.context

    @registry.register(
        "price_watch",
        description=(
            "Watch a retail product's price and alert on drops: "
            "action=<status|home|actions|marketplaces|list|show|"
            "history|parse|watch|unwatch|check|check_all|chart>; "
            "action=watch takes product_ref=<URL or product name>, "
            "marketplace=amazon (default) | jumia | konga | jiji | "
            "kara | slot | temu | aliexpress | ebay | banggood, "
            "series=amazon (default) | tp_new | tp_used (Amazon's "
            "three price series; other marketplaces follow their "
            "own single series), target_minor=<target in minor "
            "units, 0 = alert on any drop ≥ threshold> or "
            "target_text='under $50' / 'under ₦200k', "
            "threshold_pct=<drop % that fires, default 10>, "
            "check_now=<true default: first check immediately>. "
            "action=history is the paged journal read (days=0 is "
            "all history, true start date named); action=chart "
            "renders the price-chart PNG from the journal. "
            "action=list/show are stored reads (query/marketplace "
            "filters, limit/offset paging); action=check runs one "
            "check now for watch_id=<id> or product_ref; "
            "action=check_all checks every active watch; "
            "action=unwatch drops a watch; action=parse reads a "
            "plain-words request without touching the store; "
            "action=status reports the seeded marketplaces and "
            "watch counts without building the live fetcher. "
            "Alerts fire once per drop level and once per "
            "back-in-stock — a second tick below target stays "
            "silent."
        ),
        capability=Capability.NET_OUT,
    )
    def price_watch_tool(action: str = "list", **kwargs: Any
                         ) -> dict[str, Any]:
        return price_watch(action, context=context, **kwargs)
