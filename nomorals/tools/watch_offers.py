"""Watch-offers brain tool (JustWatch native build, 52-websites #5).

``watch_offers`` — where can a film or show be watched, legally, in
the owner's country: which services stream it, rent it or sell it,
at what price and quality, with the date each offer was last
verified. Ask it as "where can I watch Dune in Nigeria?" Every
answer carries checked_at per offer plus a staleness label — an
availability claim without a date is exactly the ungrounded shape
Devon avoids elsewhere. Watchlisted titles are re-checked daily;
a new or leaving offer pages the owner once.

Wave 185 composes the organ (``nomorals.media.film_sources``) into
one validated query surface — ``watch_offers_query`` +
``format_watch_offers_query`` — for endpoint / brain / plain-words
parity. No second store, parser or catalogue layer: where/reconcile
delegate to the organ exactly, list/offers read its durable store,
watch/unwatch/changes write through it. Reads are paged and create
nothing on a fresh home; where/watch/unwatch/reconcile/changes are
POST-only (where may fetch catalogues and store offers, changes
consumes the alerts it returns). The TMDB key is an input only —
read from config/env by the organ, never echoed.
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.film_sources import (
    DEFAULT_TERRITORY,
    OFFER_KINDS,
    OfferStore,
    _resolve_home,
    _valid_territory,
    default_offer_adapters,
    format_offers_reply,
    normalize_title,
    reconcile_offers,
    where_to_watch,
)

__all__ = ["register", "watch_offers", "WATCH_OFFERS_QUERY_ACTIONS",
           "watch_offers_is_write", "watch_offers_query",
           "format_watch_offers_query"]

WATCH_OFFERS_QUERY_ACTIONS = (
    "status", "home", "actions", "offers", "list", "where",
    "watch", "unwatch", "reconcile", "changes")
_WATCH_OFFERS_ALIASES = {
    "catalogue": "actions", "catalog": "actions",
    "watchlist": "list", "stored": "offers",
    "check": "reconcile", "refresh": "reconcile",
    "add": "watch", "remove": "unwatch", "alerts": "changes"}
_WATCH_OFFERS_WRITE_ACTIONS = frozenset(
    ("where", "watch", "unwatch", "reconcile", "changes"))
_WATCH_OFFERS_SOURCE = (
    "Devon watch-offers organ (archive.org free streams + TMDB "
    "watch providers, the JustWatch-supplied feed; every offer "
    "carries checked_at + staleness, a failed catalogue never "
    "deletes stored offers, no offer/price/date is invented)")
_MAX_TITLE_CHARS = 300
_MAX_QUERY_CHARS = 200


def watch_offers_is_write(action: Any) -> bool:
    """True when the action writes/fetches/consumes (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _WATCH_OFFERS_ALIASES.get(act, act) \
        in _WATCH_OFFERS_WRITE_ACTIONS


def _wo_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _WATCH_OFFERS_SOURCE}


def _wo_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _adapter_rows(adapters: list) -> list[dict[str, Any]]:
    rows = []
    for adapter in adapters:
        try:
            available, reason = adapter.available()
        except Exception as exc:  # noqa: BLE001 - named, not faked
            available, reason = False, f"adapter check failed: {exc}"
        rows.append({"name": str(getattr(adapter, "name", "")),
                     "available": bool(available),
                     "reason": str(reason or "")})
    return rows


def watch_offers_query(action: str = "status", *, title: str = "",
                       territory: str = DEFAULT_TERRITORY,
                       refresh: Any = False, query: str = "",
                       limit: Any = 20, offset: Any = 0,
                       home: Any = None, context: Any = None,
                       adapters: Any = None,
                       now: Any = None) -> dict[str, Any]:
    """Compose the watch-offers organ exactly. All validation
    (unknown action, bool paging, non-string fields, non-bool
    refresh, garbage territory, empty-normalizing or over-cap
    title, malformed adapters/now/home) runs before any store
    or network touch; already-watched is refused, unwatching an
    unwatched title and a catalogue-confirmed no-offer are
    not_found, and every catalogue unavailable/failed is
    unavailable — never a faked availability answer."""
    if action is not None and not isinstance(action, str):
        return _wo_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _WATCH_OFFERS_ALIASES.get(raw, raw)
    if action not in WATCH_OFFERS_QUERY_ACTIONS:
        return _wo_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(WATCH_OFFERS_QUERY_ACTIONS)}; I can tell "
            "you where to watch something, watch or unwatch a "
            "title, list the watchlist, reconcile, or show changes",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _wo_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _wo_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("title", title),
                         ("territory", territory),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _wo_err(f"{label} must be a string",
                           action=action)
    if not isinstance(refresh, bool):
        return _wo_err("refresh must be true or false",
                       action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _wo_err("home must be a string", action=action)
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or not math.isfinite(float(now))
                            or float(now) <= 0):
        return _wo_err("now must be a positive epoch",
                       action=action)
    if adapters is not None:
        if not isinstance(adapters, (list, tuple)):
            return _wo_err("adapters must be a list", action=action)
        for adapter in adapters:
            if not callable(getattr(adapter, "available", None)) \
                    or not callable(
                        getattr(adapter, "fetch_offers", None)) \
                    or not isinstance(
                        getattr(adapter, "name", None), str) \
                    or not adapter.name.strip():
                return _wo_err(
                    "each adapter needs a name, available() and "
                    "fetch_offers()", action=action)
        adapters = list(adapters)
    title = (title or "").strip()
    query = (query or "").strip().lower()
    if len(title) > _MAX_TITLE_CHARS:
        return _wo_err(f"title too long ({len(title)} chars, "
                       f"max {_MAX_TITLE_CHARS})", action=action)
    if len(query) > _MAX_QUERY_CHARS:
        return _wo_err(f"query too long ({len(query)} chars, "
                       f"max {_MAX_QUERY_CHARS})", action=action)
    territory_given = bool((territory or "").strip())
    code = _valid_territory(territory) if territory_given \
        else DEFAULT_TERRITORY
    if territory_given and not code:
        return _wo_err(
            "territory must be a 2-letter code like NG, not "
            f"{territory!r}", action=action)
    if action in ("where", "watch", "unwatch", "reconcile",
                  "offers") and not normalize_title(title):
        return _wo_err(f"{action} needs a title", action=action)

    now_f = float(now) if now is not None else time.time()
    store = OfferStore(_resolve_home(home, context))
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(WATCH_OFFERS_QUERY_ACTIONS),
        "post_only": [a for a in WATCH_OFFERS_QUERY_ACTIONS
                      if watch_offers_is_write(a)],
        "source": _WATCH_OFFERS_SOURCE}

    if action in ("status", "home", "actions"):
        rows = [{"name": a, "write": watch_offers_is_write(a)}
                for a in WATCH_OFFERS_QUERY_ACTIONS]
        if query:
            rows = [r for r in rows if query in r["name"]]
        page, meta = _wo_page(rows, limit, offset)
        runs = adapters if adapters is not None \
            else default_offer_adapters(context)
        summary = store.summary()
        return {**base, "catalogue": page, **meta, **summary,
                "default_territory": DEFAULT_TERRITORY,
                "offer_kinds": list(OFFER_KINDS),
                "adapters": _adapter_rows(runs),
                "note": ("where takes title + territory (POST-only; "
                         "it may check the catalogues and store "
                         "offers); offers/list are stored reads; "
                         "changes consumes the alerts it returns"
                         + ("" if summary["store_present"] else
                            "; no offer store yet — watch a title "
                            "or ask where to watch something")),
                "reply": "Watch-offers actions: " + ", ".join(
                    r["name"] + (" (POST-only)" if r["write"] else "")
                    for r in page)}
    if action == "offers":
        rows = []
        for offer in store.offers_for(title, code):
            row = offer.to_dict()
            row["staleness"] = OfferStore.staleness(offer, now=now_f)
            rows.append(row)
        if query:
            rows = [r for r in rows
                    if query in r["service"].lower()
                    or query in r["kind"]
                    or query in r["note"].lower()]
        page, meta = _wo_page(rows, limit, offset)
        out = {**base, "title": title, "territory": code,
               "offers": page, **meta,
               "stale": any(r["staleness"] == "stale" for r in rows),
               "from_store": True,
               "note": ("" if rows else
                        "no stored offers — where/reconcile checks "
                        "the catalogues")}
        out["reply"] = format_offers_reply(
            {**out, "offers": page}) if rows else (
            f"No stored offers for {title} in {code} yet — ask "
            "where to watch it and I'll check the catalogues.")
        return out
    if action == "list":
        rows = []
        for entry in store.watchlist_entries():
            if territory_given and entry["territory"] != code:
                continue
            offers = store.offers_for(entry["title"],
                                      entry["territory"])
            rows.append({
                **entry, "offers": len(offers),
                "stale": any(
                    OfferStore.staleness(o, now=now_f) == "stale"
                    for o in offers)})
        if query:
            rows = [r for r in rows
                    if query in r["title"].lower()
                    or query in r["territory"].lower()]
        page, meta = _wo_page(rows, limit, offset)
        lines = ["Watchlist:"] + [
            f"- {r['title']} ({r['territory']}): {r['offers']} "
            "offer(s)" + (" — stale, needs a refresh"
                          if r["stale"] else "")
            for r in page]
        return {**base, "watchlist": page, **meta,
                "reply": ("\n".join(lines) if rows else
                          "Nothing is on the watchlist yet.")}
    if action == "watch":
        if not store.watch(title, code, now=now_f):
            return {**_wo_err(
                f"{title} is already watched in {code}",
                kind="refused", action=action),
                "title": title, "territory": code,
                "reply": (f"{title} is already on the watchlist "
                          f"for {code}.")}
        return {**base, "title": title, "territory": code,
                "reply": (f"Watching {title} in {code} — I'll "
                          "tell you when a new service picks it up "
                          "or one drops it.")}
    if action == "unwatch":
        if not store.unwatch(title, code):
            return {**_wo_err(
                f"{title} is not watched in {code}",
                kind="not_found", action=action),
                "title": title, "territory": code,
                "reply": (f"{title} is not on the watchlist "
                          f"for {code}.")}
        return {**base, "title": title, "territory": code,
                "reply": f"Stopped watching {title} in {code}."}
    if action == "changes":
        rows = [{"title": c.title, "territory": c.territory,
                 "service": c.service, "kind": c.kind, "at": c.at}
                for c in store.unseen_changes()]
        if query:
            rows = [r for r in rows
                    if query in r["title"].lower()
                    or query in r["service"].lower()
                    or query in r["kind"]]
        page, meta = _wo_page(rows, limit, offset)
        # Only the returned page is consumed — marking the whole
        # journal seen would skip alerts past the page; call
        # again (offset 0) for the next batch while has_more.
        returned = {(r["title"], r["territory"], r["service"],
                     r["kind"], r["at"]) for r in page}
        store.mark_changes_seen([
            c for c in store.unseen_changes()
            if (c.title, c.territory, c.service, c.kind, c.at)
            in returned])
        lines = ["Availability changes:"] + [
            f"- {r['title']}: {r['kind']} — {r['service']} "
            f"({time.strftime('%Y-%m-%d', time.gmtime(r['at']))})"
            for r in page]
        return {**base, "changes": page, **meta,
                "reply": ("\n".join(lines) if page else
                          "No new availability changes.")}
    # where / reconcile — catalogue-facing, POST-only.
    runs = adapters if adapters is not None \
        else default_offer_adapters(context)
    if action == "where":
        from_store = bool(store.offers_for(title, code)) \
            and not refresh
        result = where_to_watch(store, title, code, adapters=runs,
                                context=context, now=now_f,
                                refresh=refresh)
    else:
        from_store = False
        result = reconcile_offers(store, title, code, adapters=runs,
                                  context=context, now=now_f)
    outcomes = result.get("adapters") or {}
    fetched = any(isinstance(info, dict) and info.get("ok")
                  for info in outcomes.values())
    if not result.get("ok"):
        message = str(result.get("error") or "watch-offers failed")
        if outcomes and not fetched:
            kind = "unavailable"
        elif "no streaming offer found" in message:
            kind = "not_found"
        elif "title is needed" in message \
                or "2-letter" in message:
            kind = "bad_input"
        else:
            kind = "upstream"
        return {**_wo_err(message, kind=kind, action=action),
                "title": title, "territory": code,
                "offers": [], "adapters": outcomes,
                "reply": format_offers_reply(result)}
    offers = list(result.get("offers") or [])
    if action == "reconcile" and not offers and not fetched:
        message = ("no catalogue could be checked for "
                   f"{title} in {code} — " + "; ".join(
                       f"{name}: {info.get('reason', '')}"
                       for name, info in outcomes.items()
                       if isinstance(info, dict)
                       and info.get("reason")))
        return {**_wo_err(message, kind="unavailable",
                          action=action),
                "title": title, "territory": code, "offers": [],
                "adapters": outcomes,
                "reply": f"Could not check {title} in {code}: "
                         "no catalogue was reachable."}
    if query:
        offers = [o for o in offers
                  if query in str(o.get("service", "")).lower()
                  or query in str(o.get("kind", ""))]
    page, meta = _wo_page(offers, limit, offset)
    out = {**base, **result, "ok": True, "offers": page, **meta,
           "from_store": from_store,
           "reply": format_offers_reply({**result,
                                         "offers": page})}
    new = result.get("new") or []
    leaving = result.get("leaving") or []
    if new or leaving:
        out["reply"] += "\n" + "; ".join(
            ([f"new: {', '.join(new)}"] if new else [])
            + ([f"leaving: {', '.join(leaving)}"]
               if leaving else []))
    return out


def format_watch_offers_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Watch offers: {out.get('error') or 'failed'}"
    lines: list[str] = []
    action = out.get("action")
    if action in ("status", "home", "actions"):
        lines.append("Watch-offers actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Store: {out.get('offers')} offer(s), "
            f"{out.get('watchlist')} watched title(s), "
            f"{out.get('unseen_changes')} unseen change(s); "
            f"default territory {out.get('default_territory')}.")
        for adapter in out.get("adapters") or []:
            lines.append(
                f"• {adapter.get('name')}: "
                + ("available" if adapter.get("available")
                   else f"unavailable — {adapter.get('reason')}"))
        if out.get("note"):
            lines.append(str(out["note"]))
    elif out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def watch_offers(action: str = "where", title: str = "",
                 territory: str = DEFAULT_TERRITORY,
                 refresh: bool = False,
                 context: Any = None, **kwargs: Any) -> dict[str, Any]:
    """The ``watch_offers`` implementation (also called by the tool
    wrapper below, so tests can drive it without a registry).

    One composition (wave 185): delegates to watch_offers_query
    exactly — garbage territory/refresh/title shapes are refused
    there instead of silently coerced, and every field is
    validated before any store/network touch. The brain surface
    keeps its full-list shapes via a large default page."""
    kwargs.setdefault("limit", 100000)
    try:
        return watch_offers_query(
            action or "where", title=title, territory=territory,
            refresh=refresh, context=context, **kwargs)
    except Exception as exc:  # noqa: BLE001 — the tool never raises
        return {"ok": False, "error": f"watch_offers failed: {exc}",
                "error_kind": "upstream",
                "reply": f"Could not do that: {exc}"}


def register(registry: Any) -> None:
    """Attach the ``watch_offers`` tool to a registry."""
    context = registry.context

    @registry.register(
        "watch_offers",
        description=(
            "Say where a film or show can be watched, legally, in a "
            "country — which services stream it, rent it or sell it, "
            "at what price and quality, with the date each offer was "
            "last verified. Ask it as 'where can I watch Dune in "
            "Nigeria?' or 'where can I watch X?'. "
            "action=<status|home|actions|offers|list|where|watch|"
            "unwatch|reconcile|changes>; where/reconcile/offers take "
            "title=<film or show> territory=<2-letter country code, "
            "default NG> refresh=<true to re-check the catalogues "
            "now>; watch adds a title to the daily watchlist (new "
            "or leaving offers alert the owner once); offers/list "
            "are stored reads, changes consumes the alerts it "
            "returns; lists page with limit/offset and query "
            "filters. Every offer carries its checked_at and a "
            "staleness label (fresh/aging/stale); an offer with no "
            "fresh check says so and names its last check — never "
            "an availability claim without a date."
        ),
        capability=Capability.NET_OUT,
    )
    def watch_offers_tool(action: str = "where", title: str = "",
                          territory: str = DEFAULT_TERRITORY,
                          refresh: bool = False, query: str = "",
                          limit: int = 100000,
                          offset: int = 0) -> dict[str, Any]:
        return watch_offers(action=action, title=title,
                            territory=territory, refresh=refresh,
                            context=context, query=query,
                            limit=limit, offset=offset)
