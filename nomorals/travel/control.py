"""The unified travel control — one verb set over the whole travel
organ, shared by the console (``nm travel``) and the brain
(``travel`` tool).

Chat keeps its existing verbs (``/flight``, ``/trip``, ``/gtrip``,
``/travelclient`` — same organs, same stores); this control is the
front door Devon herself and the console use, and the place the
previously chat-handler-only pieces (price watchers, itineraries,
visa, white-label clients, group trips) become drivable without a
human typing in chat.

Verbs (never raises — every failure is a sentence naming the fix):

* ``travel`` — status: watchers, trips, clients, airports
* ``travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> [target <kobo>]
  [threshold <pct>] [notify <drop|rise|any>]``
* ``travel watches`` · ``travel unwatch <id>`` · ``travel check [id]``
  ``travel history <id> [days]`` · ``travel forecast <id>``
  ``travel grid <ORIGIN> <DEST> <date> [days]``
* ``travel trip list`` · ``travel trip <id>`` · ``travel trip add <text>``
  ``travel trip status|timeline|conflicts|packing|ics|docs <id>``
  ``travel trip delete <id>``
* ``travel visa <ORIGIN> <DEST> <PASSPORT>``
  ``travel visa <trip_id> <passport>``
* ``travel airports`` · ``travel airports <IATA>``
  · ``travel airports refresh``
* ``travel client list`` · ``travel client create <name>``
  ``travel client ask <id> <q>`` · ``travel client knowledge <id>
  <title> | <text>`` · ``travel client spend <id>``
  · ``travel client onboard <id>`` · ``travel client templates``
  · ``travel client template <kind> [name]``
  · ``travel client escalate <text>``
* ``travel gtrip <…>`` — the group-trip stack; needs ``group=<key>``
  (brain/CLI) or a group chat (chat already routes ``/gtrip``)

Prices are advisory — a fare check that finds no provider says so
instead of inventing a price, and booking still goes through the
confirmation gate.  Visa answers come from the curated table only;
an unknown route stays unknown, never guessed.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

__all__ = ["control_travel", "USAGE"]

USAGE = (
    "✈️ travel — watchers, trips, visa, clients, group trips:\n"
    "`travel` — status\n"
    "`travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> [target <kobo>] "
    "[threshold <pct>] [notify <drop|rise|any>]`\n"
    "`travel watches` · `travel unwatch <id>` · `travel check [id]`\n"
    "`travel history <id> [days]` · `travel forecast <id>`\n"
    "`travel grid <ORIGIN> <DEST> <date> [days]`\n"
    "`travel trip list` · `travel trip <id>` · `travel trip add <text>`\n"
    "`travel trip status|timeline|conflicts|packing|ics|docs <id>`\n"
    "`travel trip delete <id>`\n"
    "`travel visa <ORIGIN> <DEST> <PASSPORT>`\n"
    "`travel visa <trip_id> <passport>`\n"
    "`travel airports` · `travel airports <IATA>`\n"
    "`travel airports refresh`\n"
    "`travel client list` · `travel client create <name>`\n"
    "`travel client ask <id> <q>`\n"
    "`travel client knowledge <id> <title> | <text>`\n"
    "`travel client spend <id>` · `travel client onboard <id>`\n"
    "`travel client templates` · `travel client template <kind> [name]`\n"
    "`travel client escalate <text>`\n"
    "`travel gtrip <…>` — needs a group (group=<key> on CLI/brain)"
)


def _watcher(db_path: str = ""):
    from .watchers import PriceWatcher

    return PriceWatcher(db_path=db_path) if db_path else PriceWatcher()


def _builder(db_path: str = ""):
    from .itinerary import ItineraryBuilder

    return ItineraryBuilder(db_path=db_path) if db_path \
        else ItineraryBuilder()


def _clients(db_path: str = ""):
    from .whitelabel import TravelClientStore

    return TravelClientStore(db_path=db_path) if db_path \
        else TravelClientStore()


def _paths(paths: dict[str, str] | None) -> dict[str, str]:
    return dict(paths or {})


def _status(paths: dict[str, str]) -> str:
    from .airports import airport_countries_count, airport_country_count

    watcher = _watcher(paths.get("watchers", ""))
    watches = watcher.list_watches(active_only=False)
    active = [w for w in watches if w.active]
    builder = _builder(paths.get("trips", ""))
    trips = builder.list_trips()
    clients = _clients(paths.get("clients", "")).list()
    lines = [
        "✈️ travel:",
        f"  • price watchers: {len(active)} active of {len(watches)}",
        f"  • trips: {len(trips) if trips is not None else 'unavailable'}",
        f"  • white-label clients: {len(clients)}",
        f"  • airports: {airport_country_count()} IATA codes, "
        f"{airport_countries_count()} countries",
        "",
        "Price checks run daily at 07:00 (`price_watch_check`); "
        "`travel check` runs one now.",
    ]
    return "\n".join(lines)


def _watch_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .watchers import NOTIFY_ANY, NOTIFY_DROP, NOTIFY_RISE

    watcher = _watcher(paths.get("watchers", ""))
    if not words:
        return ("usage: `travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> "
                "[target <kobo>] [threshold <pct>] [notify "
                "<drop|rise|any>]`")
    if words[0].lower() != "add":
        return ("usage: `travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> "
                "[target <kobo>] [threshold <pct>] [notify "
                "<drop|rise|any>]`")
    rest = words[1:]
    if len(rest) < 3:
        return ("usage: `travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> "
                "[target <kobo>] [threshold <pct>] [notify "
                "<drop|rise|any>]`")
    origin, dest, date = rest[0].upper(), rest[1].upper(), rest[2]
    target, threshold, notify = 0, 10.0, NOTIFY_DROP
    i = 3
    while i < len(rest):
        key = rest[i].lower()
        if key == "target" and i + 1 < len(rest):
            try:
                target = int(rest[i + 1])
            except ValueError:
                return f"target must be kobo (integer), got {rest[i + 1]!r}"
            i += 2
        elif key == "threshold" and i + 1 < len(rest):
            try:
                threshold = float(rest[i + 1])
            except ValueError:
                return f"threshold must be a percent, got {rest[i + 1]!r}"
            i += 2
        elif key == "notify" and i + 1 < len(rest):
            notify = rest[i + 1].lower()
            if notify not in (NOTIFY_DROP, NOTIFY_RISE, NOTIFY_ANY):
                return "notify must be drop | rise | any."
            i += 2
        else:
            return (f"unknown watch option {rest[i]!r} — target | "
                    "threshold | notify.")
    try:
        watch = watcher.watch(origin, dest, date, target_kobo=target,
                              threshold_pct=threshold, notify_on=notify)
    except ValueError as exc:
        return f"couldn't add that watch: {exc}"
    return (f"👀 watching {watch.origin}→{watch.destination} "
            f"{watch.departure_date} (`{watch.id}`) — alerts on "
            f"{watch.notify_on}, threshold {watch.threshold_pct:g}%"
            + (f", target ₦{watch.target_kobo / 100:,.0f}"
               if watch.target_kobo else "")
            + ". Checked daily at 07:00.")


def _watches_cmd(paths: dict[str, str]) -> str:
    watcher = _watcher(paths.get("watchers", ""))
    return watcher.format_watches()


def _unwatch_cmd(paths: dict[str, str], words: list[str]) -> str:
    if not words:
        return "usage: `travel unwatch <id>`"
    watcher = _watcher(paths.get("watchers", ""))
    if watcher.unwatch(words[0]):
        return f"🗑️ watch `{words[0]}` removed."
    return f"no watch `{words[0]}` — `travel watches` lists them."


def _check_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .watchers import format_alert

    watcher = _watcher(paths.get("watchers", ""))
    if words:
        watch = watcher.get(words[0])
        if watch is None:
            return f"no watch `{words[0]}` — `travel watches` lists them."
        alert = watcher.check(watch)
        if alert is None:
            return (f"checked `{watch.id}` — no fare move to report "
                    "(or no fare provider answered; prices are advisory).")
        return format_alert(alert)
    alerts = watcher.check_all()
    if not alerts:
        return ("checked every active watch — no fare move to report "
                "(or no fare provider answered; prices are advisory).")
    return "\n\n".join(format_alert(a) for a in alerts)


def _history_cmd(paths: dict[str, str], words: list[str]) -> str:
    if not words:
        return "usage: `travel history <id> [days]`"
    watcher = _watcher(paths.get("watchers", ""))
    watch = watcher.get(words[0])
    if watch is None:
        return f"no watch `{words[0]}` — `travel watches` lists them."
    days = 60
    if len(words) > 1:
        try:
            days = int(words[1])
        except ValueError:
            return "days must be a number."
    points = watcher.history(words[0], days=days)
    if not points:
        return f"no price points for `{words[0]}` yet — check it first."
    lines = [f"📈 {watch.origin}→{watch.destination} "
             f"{watch.departure_date} — {len(points)} point(s):"]
    for p in points[-10:]:
        lines.append(f"  • {p.date}: ₦{p.amount_kobo / 100:,.0f} "
                     f"({p.currency})")
    return "\n".join(lines)


def _forecast_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .watchers import verdict_banner

    if not words:
        return "usage: `travel forecast <id>`"
    watcher = _watcher(paths.get("watchers", ""))
    watch = watcher.get(words[0])
    if watch is None:
        return f"no watch `{words[0]}` — `travel watches` lists them."
    fc = watcher.watch_forecast(words[0])
    if not fc or not (fc.get("stats") or {}).get("n"):
        return (f"not enough price history for `{words[0]}` yet — "
                "run `travel check <id>` a few times first.")
    return verdict_banner(fc)


def _grid_cmd(paths: dict[str, str], words: list[str]) -> str:
    if len(words) < 3:
        return "usage: `travel grid <ORIGIN> <DEST> <date> [days]`"
    watcher = _watcher(paths.get("watchers", ""))
    days = 7
    if len(words) > 3:
        try:
            days = int(words[3])
        except ValueError:
            return "days must be a number."
    try:
        from datetime import date as _date
        from datetime import timedelta as _td

        start = _date.fromisoformat(words[2])
        dates = [(start + _td(days=n)).isoformat()
                 for n in range(days)]
        points = watcher.price_grid(words[0].upper(),
                                    words[1].upper(), dates)
        return watcher.format_grid(words[0].upper(), words[1].upper(),
                                   points)
    except Exception as exc:  # noqa: BLE001 - control never raises
        return (f"couldn't build that grid: {exc} — no fare provider "
                "answered, or the route/date is not searchable.")


def _trip_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .itinerary import ItineraryStoreError, added_message

    builder = _builder(paths.get("trips", ""))
    if not words or words[0].lower() == "list":
        try:
            trips = builder.list_trips()
        except ItineraryStoreError:
            return ("trips unavailable right now — the trip store "
                    "couldn't be read; try again in a moment.")
        if trips is None:
            return ("trips unavailable right now — the trip store "
                    "couldn't be read; try again in a moment.")
        if not trips:
            return ("no trips yet — forward a booking confirmation "
                    "and I'll build the itinerary.\n"
                    "usage: `travel trip add <text>`")
        lines = ["🧳 trips:"]
        for t in trips[:10]:
            n = len(t.flights) + len(t.hotels) + len(t.cars)
            lines.append(f"  • {t.id} — {t.name or 'untitled'} "
                         f"({n} segment(s))")
        return "\n".join(lines)
    verb = words[0].lower()
    if verb == "add":
        text = " ".join(words[1:])
        if not text:
            return "usage: `travel trip add <confirmation text>`"
        trip = builder.ingest_email(text)
        if trip.is_empty():
            return ("couldn't parse a booking from that — I need a "
                    "flight number, PNR, or hotel name.")
        return added_message(trip) + f"\n(trip id: {trip.id})"
    if verb == "delete" and len(words) >= 2:
        if builder.delete_trip(words[1]):
            return f"🗑️ trip `{words[1]}` deleted."
        return f"no trip `{words[1]}`."
    if verb in ("status", "timeline", "conflicts", "packing", "ics",
                "docs") and len(words) >= 2:
        tid = words[1]
        if verb == "status":
            return builder.summary(tid)
        if verb == "timeline":
            return builder.timeline(tid)
        if verb == "conflicts":
            found = builder.conflicts(tid)
            if not found:
                return f"no conflicts in `{tid}`."
            return f"⚠️ conflicts in `{tid}`:\n" + "\n".join(
                f"  • {c}" for c in found)
        if verb == "packing":
            return builder.packing(tid)
        if verb == "ics":
            path = builder.export_ics(tid)
            return f"📅 calendar file: {path}" if path \
                else f"nothing to export for `{tid}`."
        if verb == "docs":
            docs = builder.vault_docs(tid)
            if not docs:
                return f"no docs for `{tid}`."
            return f"📎 `{tid}` vault:\n" + "\n".join(
                f"  • {d}" for d in docs)
    if len(words) == 1:
        # `travel trip <id>` — the summary.
        return builder.summary(words[0])
    return ("usage: `travel trip list` | `travel trip <id>` | "
            "`travel trip add <text>` | `travel trip "
            "status|timeline|conflicts|packing|ics|docs|delete <id>`")


def _visa_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .visa import documents_required, visa_needed

    if len(words) == 3:
        origin, dest, passport = (w.upper() for w in words)
        status = visa_needed(origin, dest, passport)
        docs = documents_required(origin, dest, passport)
        lines = [f"🛂 {origin} → {dest} (passport {passport}): {status}"]
        if docs:
            lines.append("documents: " + ", ".join(docs))
        lines.append("Verify with the destination embassy/consulate "
                     "before travelling — rules change.")
        return "\n".join(lines)
    if len(words) == 2:
        builder = _builder(paths.get("trips", ""))
        answer = builder.visa_for_trip(words[0], words[1].upper())
        return answer or f"no trip `{words[0]}`."
    return ("usage: `travel visa <ORIGIN> <DEST> <PASSPORT>` | "
            "`travel visa <trip_id> <passport>` — ISO codes, e.g. "
            "`travel visa NG GH NG`.")


def _airports_cmd(context: Any, paths: dict[str, str],
                  words: list[str]) -> str:
    from .airports import (
        airport_countries_count,
        airport_country_count,
        lookup_iata,
    )
    from .refresh import (
        AIRPORTS_REFRESH_SPEC,
        AIRPORTS_SOURCE_URL,
        next_refresh_run,
        read_refresh_state,
        run_airport_refresh_tick_once,
    )

    if words and words[0].lower() == "refresh":
        out = run_airport_refresh_tick_once(context=context)
        if out.get("ok"):
            return (f"refreshed: {out.get('rows', 0)} IATA codes, "
                    f"{out.get('countries', 0)} countries, "
                    f"{out.get('dropped', 0)} rows dropped")
        return (f"refresh failed: {out.get('error') or 'unknown error'}"
                " — the old table stays in place.")
    if words:
        found = lookup_iata(words[0])
        if not found.get("known"):
            return (f"{words[0]!r}: {found.get('reason')} — the "
                    "airport table does not know it, never guessed.")
        return f"{words[0].upper()}: {found.get('country')}"
    state = read_refresh_state(context)
    lines = [f"airport table: {airport_country_count()} IATA codes, "
             f"{airport_countries_count()} countries"]
    if state is None:
        lines.append("last refresh: never")
    elif state.get("ok"):
        lines.append(f"last refresh: {state.get('rows', 0)} rows, "
                     f"{state.get('countries', 0)} countries")
    else:
        lines.append(f"last refresh failed: "
                     f"{state.get('error') or 'unknown error'}")
    lines.append(f"source: {AIRPORTS_SOURCE_URL}")
    lines.append(f"schedule: {AIRPORTS_REFRESH_SPEC} "
                 f"(next: {next_refresh_run()})")
    return "\n".join(lines)


def _client_cmd(paths: dict[str, str], words: list[str]) -> str:
    from .whitelabel import (
        TEMPLATES,
        add_knowledge,
        answer,
        client_analytics,
        client_onboarding,
        client_spend_report,
        list_knowledge,
        route_to_human,
        template_for,
    )

    store = _clients(paths.get("clients", ""))
    if not words or words[0].lower() == "list":
        clients = store.list()
        if not clients:
            return ("no travel clients yet — "
                    "`travel client create <name>` makes one.")
        return "🧳 travel clients:\n" + "\n".join(
            f"  • {c.id}: {c.name}" for c in clients)
    verb = words[0].lower()
    rest = words[1:]
    if verb == "create":
        name = " ".join(rest) or "Unnamed"
        client = store.create(name)
        if client is None:
            return "create failed: the client could not be saved."
        return f"created client `{client.id}` — {client.name}"
    if verb == "ask" and len(rest) >= 2:
        out = answer(rest[0], " ".join(rest[1:]))
        hits = out.get("hits") or []
        if not hits:
            return (f"no grounded answer for `{rest[0]}` — add "
                    "knowledge first: `travel client knowledge <id> "
                    "<title> | <text>`.")
        lines = [f"🧳 `{rest[0]}` — grounded in "
                 f"{len(hits)} doc(s):"]
        for hit in hits:
            lines.append(f"  • {hit}")
        return "\n".join(lines)
    if verb == "knowledge" and len(rest) >= 2:
        raw = " ".join(rest[1:])
        if " | " not in raw:
            return ("usage: `travel client knowledge <id> <title> | "
                    "<text>`")
        title, text = raw.split(" | ", 1)
        if add_knowledge(rest[0], title.strip(), text.strip()):
            return f"knowledge added to `{rest[0]}`: {title.strip()}"
        return f"couldn't add knowledge to `{rest[0]}`."
    if verb == "spend" and rest:
        return client_spend_report(rest[0])
    if verb == "onboard" and rest:
        return client_onboarding(rest[0])
    if verb == "templates":
        return "templates: " + ", ".join(sorted(TEMPLATES))
    if verb == "template" and rest:
        return str(template_for(rest[0],
                                " ".join(rest[1:]) if len(rest) > 1 else ""))
    if verb == "escalate":
        yes, reason = route_to_human(" ".join(rest))
        return (f"🚨 escalates ({reason})" if yes
                else "✅ no escalation — bot handles it.")
    if verb == "stats" and rest:
        return client_analytics(rest[0])
    if verb == "docs" and rest:
        docs = list_knowledge(rest[0])
        if not docs:
            return f"no knowledge docs for `{rest[0]}`."
        return "\n".join(f"  • {d.get('title')}" for d in docs)
    return ("usage: `travel client list` | `travel client create "
            "<name>` | `travel client ask <id> <q>` | `travel client "
            "knowledge <id> <title> | <text>` | `travel client spend "
            "<id>` | `travel client onboard <id>` | `travel client "
            "templates` | `travel client template <kind> [name]` | "
            "`travel client escalate <text>`")


def _gtrip_cmd(context: Any, paths: dict[str, str],
               words: list[str], group: str | None) -> str:
    from .groups import control_gtrip

    if not group:
        return ("group trips live in a group — pass the group key "
                "(`travel gtrip … group=<platform:chat_id>`) or use "
                "`/gtrip` in the group chat itself.")
    chat = SimpleNamespace(platform="cli", id=group, kind="group")
    return control_gtrip(" ".join(words), context=context, chat=chat,
                         sender_id="owner", sender="owner")


def control_travel(tail: str, *, context: Any = None,
                   chat_key: str = "", group: str | None = None,
                   paths: dict[str, str] | None = None) -> str:
    """The unified ``travel`` control.  Never raises.

    ``paths`` overrides the store paths (``watchers``/``trips``/
    ``clients``) — tests.  ``group`` is the group-trip key for
    ``gtrip`` verbs outside a group chat.  ``chat_key`` is
    accepted for the shared control shape and unused.
    """
    _ = chat_key
    store_paths = _paths(paths)
    words = (tail or "").split()
    if not words:
        return _status(store_paths)
    verb = words[0].lower()
    rest = words[1:]
    if verb in ("help", "?"):
        return USAGE
    if verb == "status":
        return _status(store_paths)
    if verb == "watch":
        return _watch_cmd(store_paths, rest)
    if verb == "watches":
        return _watches_cmd(store_paths)
    if verb == "unwatch":
        return _unwatch_cmd(store_paths, rest)
    if verb == "check":
        return _check_cmd(store_paths, rest)
    if verb == "history":
        return _history_cmd(store_paths, rest)
    if verb == "forecast":
        return _forecast_cmd(store_paths, rest)
    if verb == "grid":
        return _grid_cmd(store_paths, rest)
    if verb == "trip":
        return _trip_cmd(store_paths, rest)
    if verb == "visa":
        return _visa_cmd(store_paths, rest)
    if verb == "airports":
        return _airports_cmd(context, store_paths, rest)
    if verb == "client":
        return _client_cmd(store_paths, rest)
    if verb == "gtrip":
        return _gtrip_cmd(context, store_paths, rest, group)
    return f"unknown travel verb {verb!r}.\n\n{USAGE}"
