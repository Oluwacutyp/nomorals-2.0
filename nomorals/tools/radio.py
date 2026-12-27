"""Radio tool: live stations by place, genre, and name.

Wave-84 parity composition: the station index organ already held
place/genre/near search, health, votes, and the globe, but only the
brain tool could reach it — no plain-word chat surface and no Devon
endpoint, while media/streaming was the biggest parity gap. This
module now also carries ``radio_query``, the query composition over
that organ (stations/search/place/genre/genres/places/near/top/
station/status with honest health labels and paging), wired to
``/play stations …`` on every chat surface and
``GET /v1/devon/radio`` — on the existing ``radio`` tool and the
existing ``/play`` command, so the census does not move.

"What's on in Accra?" over the radio organ — not a standalone
fetcher. The organ (:mod:`nomorals.music_sources.radio`) owns the
station index, the place queries, the directory growth, the health
checks and the bounded live samples; this module is only the
surface between the brain and the organ.

A live stream has no end, so ``action=play`` never promises the
whole stream: it captures a bounded live sample (45 s, 2 MB cap),
returns the sample file for the play spine to send, and always
carries the direct stream URL in the reply so the owner can open
the full live stream in their own player. A dead stream degrades
via source health — the play names the reason and tries the next
station in the same place — never a silent hang.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..music_sources.radio import (
    Station,
    StationStore,
    capture_sample,
    check_all,
    check_station,
    default_store_path,
    format_radio_reply,
    globe_dots,
    grow_from_directory,
    haversine_km,
    normalize_place,
    search_stations,
    station_by_id,
    station_by_name,
)

__all__ = ["RADIO_QUERY_ACTIONS", "format_radio_query", "radio_query",
           "register"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _store_of(context: Any) -> StationStore:
    home = _home_of(context)
    return (StationStore(default_store_path(home)) if home
            else StationStore())


def _find(store: StationStore, ref: str) -> Any | None:
    ref = (ref or "").strip()
    if not ref:
        return None
    station = station_by_id(store, ref)
    if station is not None:
        return station
    return station_by_name(store, ref)


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _play_one(store: StationStore, station: Any, home: str | None,
              seconds: float) -> dict[str, Any]:
    sample = capture_sample(
        station, seconds=seconds,
        dest_dir=(Path(home) / "radio_samples") if home else None)
    if not sample.ok:
        return {"ok": False, "station": station.to_dict(),
                "error": sample.error}
    return {"ok": True, "station": station.to_dict(),
            "sample": {"path": sample.path, "bytes": sample.n_bytes,
                       "seconds": sample.seconds,
                       "content_type": sample.content_type},
            "stream_url": station.stream_url,
            "reply": (f"🔴 LIVE {station.name} — {station.city}, "
                      f"{station.country}\n"
                      f"  {sample.seconds}s live sample, "
                      f"{sample.n_bytes} bytes — the full live stream is "
                      f"at {station.stream_url}")}


RADIO_QUERY_ACTIONS = ("stations", "search", "place", "genre",
                       "genres", "places", "near", "top", "station",
                       "status")

_HEALTH_RANK = {"up": 0, "unchecked": 1, "unknown": 1, "down": 2}
_HEALTH_LABEL = {"up": "live", "down": "down", "unknown": "unverified",
                 "unchecked": "unverified"}


def _bad(message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": message}


def _row(station: Station,
         distance_km: float | None = None) -> dict[str, Any]:
    row = station.to_dict()
    row["health_label"] = _HEALTH_LABEL.get(station.health,
                                            "unverified")
    if distance_km is not None:
        row["distance_km"] = round(distance_km, 1)
    return row


def _genre_hit(genre: str, station: Station) -> bool:
    want = normalize_place(genre)
    return bool(want) and any(
        want in normalize_place(g) or normalize_place(g) in want
        for g in station.genres)


def _place_hit(place: str, station: Station) -> int:
    """0 exact city, 1 exact region/country, 2 substring, -1 none."""
    want = normalize_place(place)
    if not want:
        return -1
    if normalize_place(station.city) == want:
        return 0
    if want in (normalize_place(station.region),
                normalize_place(station.country),
                normalize_place(station.country_code)):
        return 1
    if any(want in normalize_place(h) for h in
           (station.city, station.region, station.country)):
        return 2
    return -1


def _search_rank(query: str, station: Station) -> int:
    """Lower is a stronger match; -1 is no match at all."""
    want = normalize_place(query)
    if not want:
        return -1
    name = normalize_place(station.name)
    if name == want or station.id == want.replace(" ", "-"):
        return 0
    if want in name:
        return 1
    place = _place_hit(query, station)
    if place >= 0:
        return 2 + place
    if _genre_hit(query, station):
        return 5
    if want in normalize_place(station.language):
        return 6
    return -1


def _page(rows: list[dict[str, Any]], limit: int,
          offset: int) -> dict[str, Any]:
    total = len(rows)
    page = rows[offset:offset + limit]
    return {"stations": page, "count": len(page), "total": total,
            "limit": limit, "offset": offset,
            "has_more": offset + len(page) < total}


def radio_query(action: str = "stations", *, query: str = "",
                place: str = "", genre: str = "",
                lat: float | None = None, lon: float | None = None,
                radius_km: float = 100.0, limit: int = 20,
                offset: int = 0, store: StationStore | None = None,
                stations: list[Station] | None = None,
                home: str | None = None) -> dict[str, Any]:
    """Live-radio query composition over the station index organ.

    ``stations`` is injectable so the composition is provable on
    fixtures with no disk and no network. Any query words pass
    through as-is — matching is by name/place/genre/language only.
    Empty results are an honest ``ok`` answer naming what was asked;
    a missing named station is ``not_found``; bad shapes are
    ``bad_input``. Health is labelled, never dressed up: only a
    probed-up stream reads ``live``.
    """
    act = (action or "stations").strip().lower()
    if act in ("list", "all"):
        act = "stations"
    if act not in RADIO_QUERY_ACTIONS:
        return _bad(f"unknown action {action!r}; actions are "
                    + ", ".join(RADIO_QUERY_ACTIONS))
    try:
        limit = int(limit)
        offset = int(offset)
        radius_km = float(radius_km or 100.0)
        lat = None if lat is None else float(lat)
        lon = None if lon is None else float(lon)
    except (TypeError, ValueError):
        return _bad("limit/offset/radius_km/lat/lon must be numbers")
    if limit < 1 or offset < 0:
        return _bad("limit >= 1, offset >= 0")
    limit = min(limit, 100)
    if not 0 < radius_km <= 20000:
        return _bad("radius_km must be in (0, 20000]")
    if (lat is None) != (lon is None):
        return _bad("lat and lon come together")
    if lat is not None and not (-90 <= lat <= 90
                                and -180 <= lon <= 180):
        return _bad("lat in [-90, 90], lon in [-180, 180]")
    query = (query or "").strip()
    place = (place or "").strip()
    genre = (genre or "").strip()
    if act == "search" and not query:
        return _bad("search needs words: query=<name, place, genre>")
    if act == "place":
        place = place or query
        if not place:
            return _bad("place needs a city or country: place=<words>")
    if act == "genre":
        genre = genre or query
        if not genre:
            return _bad("genre needs a genre: genre=<words>")
    if act == "near" and lat is None:
        return _bad("near needs lat=<n> lon=<n> [radius_km=<n>]")
    if act == "station" and not query:
        return _bad("station needs a name or id: query=<words>")

    if stations is None:
        if store is None:
            store = StationStore(default_store_path(home)) \
                if home else StationStore()
        stations = store.all()
    base: dict[str, Any] = {"ok": True, "action": act}

    if act == "status":
        health = {k: 0 for k in _HEALTH_LABEL}
        sources: dict[str, int] = {}
        for s in stations:
            health[s.health] = health.get(s.health, 0) + 1
            sources[s.source] = sources.get(s.source, 0) + 1
        return {**base, "count": len(stations), "health": health,
                "countries": len({normalize_place(s.country)
                                  for s in stations}),
                "cities": len({normalize_place(
                    f"{s.city}|{s.country}") for s in stations}),
                "genres": len({g for s in stations for g in s.genres}),
                "sources": sources}
    if act == "genres":
        catalog: dict[str, dict[str, Any]] = {}
        for s in stations:
            for g in s.genres:
                row = catalog.setdefault(
                    g, {"genre": g, "count": 0, "live": 0,
                        "top_station": "", "_votes": -1})
                row["count"] += 1
                row["live"] += s.health == "up"
                if s.votes > row["_votes"]:
                    row["_votes"] = s.votes
                    row["top_station"] = s.name
        rows = sorted(catalog.values(),
                      key=lambda r: (-r["count"], r["genre"]))
        for row in rows:
            del row["_votes"]
        return {**base, "genres": rows[offset:offset + limit],
                "count": len(rows[offset:offset + limit]),
                "total": len(rows), "limit": limit, "offset": offset,
                "has_more": offset + limit < len(rows)}
    if act == "places":
        by_country: dict[str, dict[str, Any]] = {}
        for s in stations:
            row = by_country.setdefault(
                normalize_place(s.country),
                {"country": s.country,
                 "country_code": s.country_code, "count": 0,
                 "live": 0, "_cities": {}})
            row["count"] += 1
            row["live"] += s.health == "up"
            city = row["_cities"].setdefault(
                normalize_place(s.city),
                {"city": s.city, "count": 0, "live": 0})
            city["count"] += 1
            city["live"] += s.health == "up"
        rows = []
        for row in by_country.values():
            cities = sorted(row.pop("_cities").values(),
                            key=lambda c: (-c["count"], c["city"]))
            rows.append({**row, "cities": cities})
        rows.sort(key=lambda r: (-r["count"], r["country"]))
        return {**base, "places": rows[offset:offset + limit],
                "count": len(rows[offset:offset + limit]),
                "total": len(rows), "limit": limit, "offset": offset,
                "has_more": offset + limit < len(rows)}
    if act == "station":
        ranked = sorted(
            ((r, s) for s in stations
             if (r := _search_rank(query, s)) >= 0),
            key=lambda t: (t[0], _HEALTH_RANK.get(t[1].health, 1),
                           -t[1].votes, t[1].name.casefold()))
        if not ranked or ranked[0][0] > 1:
            return {"ok": False, "error_kind": "not_found",
                    "error": f"no station named {query!r} in the "
                             "radio index yet"}
        station = ranked[0][1]
        similar = [s for s in stations if s.id != station.id and (
            normalize_place(s.city) == normalize_place(station.city)
            or set(s.genres) & set(station.genres))]
        similar.sort(key=lambda s: (
            normalize_place(s.city) != normalize_place(station.city),
            _HEALTH_RANK.get(s.health, 1), -s.votes,
            s.name.casefold()))
        return {**base, "station": _row(station),
                "similar": [_row(s) for s in similar[:limit]]}

    scored: list[tuple[tuple, Station, float | None]] = []
    for s in stations:
        distance = None
        if act == "near" or (act == "stations" and lat is not None):
            if not s.has_coords:
                continue
            distance = haversine_km(lat, lon, *s.anchor)
            if distance > radius_km:
                continue
            if genre and not _genre_hit(genre, s):
                continue
            key = (distance, _HEALTH_RANK.get(s.health, 1), -s.votes)
        elif act == "search":
            rank = _search_rank(query, s)
            if rank < 0:
                continue
            key = (rank, _HEALTH_RANK.get(s.health, 1), -s.votes,
                   s.name.casefold())
        elif act in ("place", "stations") and place:
            rank = _place_hit(place, s)
            if rank < 0 or (genre and not _genre_hit(genre, s)):
                continue
            key = (rank, _HEALTH_RANK.get(s.health, 1), -s.votes,
                   s.name.casefold())
        elif act == "genre" or (act == "stations" and genre):
            if not _genre_hit(genre, s):
                continue
            key = (_HEALTH_RANK.get(s.health, 1), -s.votes,
                   s.name.casefold())
        else:  # stations bare / top: most-voted, down streams last
            key = (_HEALTH_RANK.get(s.health, 1), -s.votes,
                   s.name.casefold()) if act == "stations" else \
                (-s.votes, s.name.casefold())
        scored.append((key, s, distance))
    scored.sort(key=lambda t: t[0])
    rows = [_row(s, d) for _k, s, d in scored]
    out = {**base, **_page(rows, limit, offset)}
    what = (f"stations matching {query!r}" if act == "search" else
            f"{genre} stations in {place}" if genre and place else
            f"stations in {place}" if place else
            f"{genre} stations" if genre else
            f"stations within {radius_km:g} km" if act == "near"
            else "stations")
    out["text"] = (f"📻 {what} — {out['total']} in the index"
                   if rows else
                   f"📻 I don't have {what} in my radio index yet — "
                   "it grows from the open radio directory. Try "
                   "/play stations places or /play stations genres.")
    return out


def format_radio_query(report: dict[str, Any]) -> str:
    """Plain-word rendering of a ``radio_query`` report for chat."""
    if not report.get("ok"):
        return f"radio: {report.get('error') or 'no answer'}"
    act = report.get("action")
    if act == "status":
        health = report.get("health") or {}
        return (f"📻 radio index — {report['count']} station(s), "
                f"{report['cities']} cities in "
                f"{report['countries']} countries, "
                f"{report['genres']} genres; live {health.get('up', 0)}"
                f", down {health.get('down', 0)}, unverified "
                f"{health.get('unchecked', 0) + health.get('unknown', 0)}"
                "\ntry: /play stations lagos · /play stations genre "
                "afrobeats · /play stations top · /play station <name>")
    if act == "genres":
        lines = [f"📻 radio genres — {report['total']} in the index:"]
        lines += [f"  {r['genre']} — {r['count']} station(s)"
                  + (f", {r['live']} live" if r["live"] else "")
                  + (f" · top: {r['top_station']}"
                     if r["top_station"] else "")
                  for r in report["genres"]]
        lines.append("try: /play stations genre <genre>")
        return "\n".join(lines)
    if act == "places":
        lines = [f"📻 radio places — {report['total']} countries:"]
        for r in report["places"]:
            cities = ", ".join(f"{c['city']} ({c['count']})"
                               for c in r["cities"][:6])
            lines.append(f"  {r['country']} — {r['count']} "
                         f"station(s): {cities}")
        lines.append("try: /play stations <city or country>")
        return "\n".join(lines)
    if act == "station":
        s = report["station"]
        lines = [f"📻 {s['name']} — {s['city']}, {s['country']} "
                 f"[{s['health_label']}]",
                 f"  genres: {', '.join(s['genres']) or 'radio'}"
                 + (f" · {s['language']}" if s["language"] else "")
                 + f" · {s['votes']} votes · source {s['source']}",
                 f"  stream: {s['stream_url']}",
                 "  say \"play " + s["name"] + "\" for a live sample"]
        if report.get("similar"):
            lines.append("  similar: " + ", ".join(
                f"{r['name']} ({r['city']})"
                for r in report["similar"][:5]))
        return "\n".join(lines)
    lines = [report.get("text") or "📻 radio:"]
    for s in report.get("stations") or []:
        dist = (f" · {s['distance_km']} km"
                if s.get("distance_km") is not None else "")
        lines.append(
            f"  • {s['name']} — {s['city']}, {s['country']} "
            f"({', '.join(s['genres']) or 'radio'}) "
            f"[{s['health_label']}]{dist}\n    {s['stream_url']}")
    if report.get("has_more"):
        lines.append(f"  …{report['total'] - report['count']} more "
                     "held — ask for a bigger page")
    if report.get("stations"):
        lines.append("say \"play <station name>\" to hear a live "
                     "sample, or /play station <name> for detail")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the ``radio`` tool."""
    context = registry.context

    @registry.register(
        "radio",
        description=(
            "Live radio stations indexed by place, Radio.Garden-style: "
            "action=stations takes place=<city> and optional "
            "genre=<genre> | lat=<n> lon=<n> radius_km=<n> and lists "
            "the stations for that place. action=play takes id=<station "
            "id or name> or place=<city> with optional genre=<genre> "
            "and captures a bounded live sample (45 s, 2 MB cap) of "
            "the stream, returning the sample file plus the direct "
            "stream URL — a dead stream is named and the next station "
            "in the place is tried. action=status reports how many "
            "stations the index holds and their health. action=health "
            "takes id=<station> or all=true and probes the stream(s). "
            "action=grow pulls the most-voted stations from the open "
            "radio directory into the index. action=globe returns one "
            "dot per city with its broadcaster count. action=list "
            "lists the whole index. action=search takes query=<name, "
            "place, genre or language words> and ranks matches; "
            "action=genres / action=places return the genre and "
            "country/city catalogs with counts; action=top lists "
            "most-voted; action=station takes query=<name or id> and "
            "returns the station plus similar ones. All query actions "
            "take limit/offset and label stream health honestly."
        ),
        capability=Capability.NET_OUT,
        parameters={"action": "str — stations|play|status|health|grow|globe|list|search|genres|places|top|station"},
        result_protocol="dict_ok",
    )
    def _radio_tool(**kwargs: Any) -> dict[str, Any]:
        action = str(kwargs.get("action", "stations") or "stations").lower()
        home = _home_of(context)
        store = _store_of(context)
        if action == "stations":
            lat = _float(kwargs.get("lat"))
            lon = _float(kwargs.get("lon"))
            radius = _float(kwargs.get("radius_km")) or 100.0
            place = str(kwargs.get("place", "") or "").strip()
            genre = str(kwargs.get("genre", "") or "").strip() or None
            try:
                limit = int(kwargs.get("limit", 20))
            except (TypeError, ValueError):
                limit = 20
            found = search_stations(
                store, place=place or None, genre=genre,
                lat=lat, lon=lon, radius_km=radius, limit=limit)
            return {"ok": True,
                    "stations": [s.to_dict() for s in found],
                    "count": len(found),
                    "reply": format_radio_reply(found, place=place,
                                                genre=genre or "")}
        if action == "list":
            rows = store.all()
            return {"ok": True,
                    "stations": [s.to_dict() for s in rows],
                    "count": len(rows)}
        if action == "play":
            try:
                seconds = float(kwargs.get("seconds", 45) or 45)
            except (TypeError, ValueError):
                seconds = 45.0
            ref = str(kwargs.get("id", "") or "").strip()
            if ref:
                station = _find(store, ref)
                if station is None:
                    return {"ok": False,
                            "error": f"no station matches {ref!r}"}
                return _play_one(store, station, home, seconds)
            place = str(kwargs.get("place", "") or "").strip()
            genre = str(kwargs.get("genre", "") or "").strip() or None
            if not place and not genre:
                return {"ok": False,
                        "error": "play needs id=<station> or "
                                 "place=<city>"}
            found = search_stations(store, place=place or None,
                                    genre=genre, limit=3)
            if not found:
                return {"ok": False,
                        "error": format_radio_reply([], place=place,
                                                    genre=genre or "")}
            errors: list[str] = []
            for station in found:
                result = _play_one(store, station, home, seconds)
                if result["ok"]:
                    return result
                errors.append(f"{station.name}: {result['error']}")
            return {"ok": False,
                    "error": "every station tried was down — "
                             + "; ".join(errors)}
        if action == "status":
            return {"ok": True, "count": store.count(),
                    "health": store.health_summary(),
                    "store": str(store.path)}
        if action == "health":
            ref = str(kwargs.get("id", "") or "").strip()
            if ref:
                station = _find(store, ref)
                if station is None:
                    return {"ok": False,
                            "error": f"no station matches {ref!r}"}
                result = check_station(store, station.id)
                if result is None:
                    return {"ok": False, "error": "station not found"}
                status, detail = result
                return {"ok": status == "up", "station": station.name,
                        "health": status, "detail": detail}
            return {"ok": True, **check_all(store)}
        if action == "grow":
            try:
                limit = int(kwargs.get("limit", 50))
            except (TypeError, ValueError):
                limit = 50
            return {"ok": True,
                    **grow_from_directory(store, limit=limit)}
        if action == "globe":
            return {"ok": True, "dots": globe_dots(store)}
        if action in ("search", "genres", "places", "top", "station"):
            try:
                limit = int(kwargs.get("limit", 20))
                offset = int(kwargs.get("offset", 0))
            except (TypeError, ValueError):
                return {"ok": False,
                        "error": "limit/offset must be integers"}
            return radio_query(
                action,
                query=str(kwargs.get("query", "") or "").strip(),
                limit=limit, offset=offset, store=store)
        return {"ok": False,
                "error": "unknown action — stations | play | list | "
                         "status | health | grow | globe | search | "
                         "genres | places | top | station"}
