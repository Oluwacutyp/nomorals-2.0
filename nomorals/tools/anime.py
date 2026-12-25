"""The ``anime`` tool: Devon looks anime/manga up herself.

This is how the brain reaches the anime organ through the tool loop
— the chat surface (``/anime`` … in ``agents/partner/runtime_anime.py``)
already drove :class:`nomorals.anime.service.AnimeService`, but she
had no registry tool to call it from plain language. One tool,
action-dispatched, over the same service the chat handler builds —
no second lookup logic, no second source list.

Actions: title | character | staff | studio | cast | episodes |
trailer | streaming | review | next | recommend | top | popular |
trending | airing | upcoming | season | random | quote | picture |
identify | favorites | genres | genre | open.

``open`` re-opens a numbered pick from the last list this tool
showed (same ``ResultCache`` shape as chat: per-kind, per chat key).
Favorites are per person (``user_key`` — the owner's key by
default, or the ``user`` param when Devon is acting for someone
she knows). The list cap is ``NM_ANIME_LIST_CAP`` on the service
(0 = unlimited, one AniList page at most per browse call).
"""

from __future__ import annotations

import os
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["build_service", "render_outcome", "register", "run_anime",
           "anime_query", "format_anime_query",
           "ANIME_QUERY_ACTIONS"]

_ACTIONS = (
    "title", "character", "staff", "studio", "cast", "episodes",
    "trailer", "streaming", "review", "next", "recommend", "top",
    "popular", "trending", "airing", "upcoming", "season", "random",
    "quote", "picture", "identify", "favorites", "genres", "genre",
    "open",
)


def _context_attr(context: Any, *names: str) -> Any:
    for name in names:
        value = getattr(context, name, None)
        if value is not None:
            return value
    return None


def _home_path(context: Any) -> str:
    settings = _context_attr(context, "settings")
    home = getattr(settings, "home_path", None) if settings else None
    return str(home) if home else ""


def build_service(context: Any) -> Any:
    """The AnimeService — the same construction chat uses.

    Transport is injectable via ``context.extras["anime_transport"]``
    (tests and the chat handler both use it); keys come from settings
    or env; the runtime-registered source registry rides along when
    the home is known. The picture pool's studio rung is chat-only
    (it needs the partner runtime's generator), so the tool's pool
    walks the network sources — a failed pool says so, never fakes
    a picture.
    """
    from ..anime import (
        AniListClient,
        ImagePoolClient,
        JikanClient,
        QuoteClient,
        TraceMoeClient,
    )
    from ..anime.favorites import FavoritesStore
    from ..anime.service import AnimeService
    from ..anime.transport import core_http_transport

    extras = _context_attr(context, "extras") or {}
    transport = extras.get("anime_transport") or core_http_transport()
    settings = _context_attr(context, "settings")
    tenor = str(getattr(settings, "tenor_api_key", "")
                or os.environ.get("NM_TENOR_API_KEY", "") or "")
    giphy = str(getattr(settings, "giphy_api_key", "")
                or os.environ.get("NM_GIPHY_API_KEY", "") or "")
    registry = None
    try:
        from ..anime.registered_sources import open_registry

        registry = open_registry(_home_path(context) or None)
    except Exception:  # noqa: BLE001 - a rung sheds
        registry = None
    db = _context_attr(context, "db")
    return AnimeService(
        anilist=AniListClient(transport),
        jikan=JikanClient(transport),
        quotes=QuoteClient(transport),
        images=ImagePoolClient(
            transport, tenor_key=tenor, giphy_key=giphy,
            registry=registry),
        trace=TraceMoeClient(transport),
        favorites=FavoritesStore(db),
    )


def render_outcome(outcome: Any) -> str:
    """An Outcome as plain text, picks appended as copyable commands."""
    from ..anime.present import present_outcome

    rendered = present_outcome(outcome)
    text = getattr(rendered, "text", None) or str(rendered)
    picks = getattr(outcome, "picks", None) or []
    if picks:
        lines = [text, "open one with:"]
        for label, command in picks:
            lines.append(f"  {label} — `{command}`")
        return "\n".join(lines)
    return text


def _chat_key(context: Any) -> str:
    extras = _context_attr(context, "extras") or {}
    return str(extras.get("anime_chat_key") or "brain")


def run_anime(context: Any, action: str = "title", query: str = "",
              kind: str = "anime", user: str = "", n: int = 0) -> str:
    """Run one anime action. The CLI and chat surfaces call this too."""
    svc = build_service(context)
    action = (action or "title").lower().strip()
    query = (query or "").strip()
    kind = (kind or "anime").lower().strip()
    chat_key = _chat_key(context)
    user_key = (user or "").strip() or "owner"

    if action == "title":
        if not query:
            return "give me a title — e.g. anime title frieren."
        return render_outcome(svc.search_title(kind, query,
                                               chat_key=chat_key))
    if action == "character":
        if not query:
            return "give me a character name — e.g. anime character gojo."
        return render_outcome(svc.search_character(query, chat_key=chat_key))
    if action == "staff":
        if not query:
            return "give me a person name — voice actors, directors."
        return render_outcome(svc.search_staff(query, chat_key=chat_key))
    if action == "studio":
        if not query:
            return "give me a studio name."
        return render_outcome(svc.search_studio(query, chat_key=chat_key))
    if action == "cast":
        if not query:
            return "give me an anime title for its cast."
        return render_outcome(svc.cast_of(query))
    if action == "episodes":
        if not query:
            return "give me an anime title for its episode list."
        return render_outcome(svc.episodes(query))
    if action == "trailer":
        if not query:
            return "give me an anime title for its trailer."
        return render_outcome(svc.trailer(query))
    if action == "streaming":
        if not query:
            return "give me an anime title for legal watch links."
        return render_outcome(svc.streaming(query))
    if action == "review":
        if not query:
            return "give me a title for scores + reviews."
        return render_outcome(svc.review(query))
    if action == "next":
        if not query:
            return "give me an anime title for its next episode."
        return render_outcome(svc.next_episode(query))
    if action == "recommend":
        if not query:
            return "give me a title to recommend more like."
        return render_outcome(svc.recommend(query, chat_key=chat_key))
    if action == "top":
        return render_outcome(svc.top(kind, chat_key=chat_key))
    if action == "popular":
        return render_outcome(svc.popular(kind, chat_key=chat_key))
    if action == "trending":
        return render_outcome(svc.trending(kind, chat_key=chat_key))
    if action == "airing":
        return render_outcome(svc.airing(chat_key=chat_key))
    if action == "upcoming":
        return render_outcome(svc.upcoming(chat_key=chat_key))
    if action == "season":
        # query: "winter 2026" / "2026" / "" (= current season)
        parts = query.split() if query else []
        year = None
        season_name = ""
        for part in parts:
            if part.isdigit():
                year = int(part)
            else:
                season_name = part
        if season_name:
            return render_outcome(
                svc.season(season_name, year, chat_key=chat_key))
        name, year = svc.current_season()
        return render_outcome(
            svc.season(name, year, chat_key=chat_key))
    if action == "random":
        if kind == "character":
            return render_outcome(svc.random_character())
        return render_outcome(svc.random_media(kind))
    if action == "quote":
        return render_outcome(svc.quote(query))
    if action == "picture":
        pool = query or "waifu"
        return render_outcome(svc.picture(pool))
    if action == "identify":
        if not query:
            return ("give me an image URL to identify — "
                    "e.g. anime identify <url>.")
        return render_outcome(svc.identify_url(query))
    if action == "genres":
        return render_outcome(svc.genres())
    if action == "genre":
        if not query:
            return "give me a genre name — anime genres lists them."
        return render_outcome(svc.genre(query, chat_key=chat_key))
    if action == "open":
        try:
            index = int(n or query or 0)
        except ValueError:
            return f"open needs a number — e.g. anime open 3, not {query!r}."
        if index < 1:
            return "open needs a number from the last list shown."
        return render_outcome(
            svc.open_result(kind, index, chat_key=chat_key))
    if action == "favorites":
        sub = (kind or "list").lower().strip()
        if sub in ("list", ""):
            return render_outcome(svc.favorites_list(user_key))
        if sub == "add":
            if not query:
                return "favorites add needs a title."
            return render_outcome(svc.favorites_add(user_key, query))
        if sub == "remove":
            if not query:
                return "favorites remove needs a title or a number."
            return render_outcome(svc.favorites_remove(user_key, query))
        if sub == "open":
            try:
                index = int(n or query or 0)
            except ValueError:
                return "favorites open needs a number."
            return render_outcome(svc.favorites_open(user_key, index))
        return (f"unknown favorites action {sub!r} — "
                "list | add <title> | remove <title|n> | open <n>")
    return (f"unknown anime action {action!r} — " + " | ".join(_ACTIONS))


# --- Wave-114 query composition ------------------------------------
# The anime organ had chat + brain-tool surfaces but no composed
# query/endpoint surface like waves 83-113: paged lines/picks over
# the same AnimeService outcomes, no-network status/home naming the
# read actions and the stateful/media actions that stay on chat
# (favorites/open/picture/identify), validation before any network,
# outcome failures classified not_found vs upstream, AniList/Jikan
# provenance named, plain-words rendering for TG/WA parity.

ANIME_QUERY_ACTIONS = (
    "title", "character", "staff", "studio", "cast", "episodes",
    "trailer", "streaming", "review", "next", "recommend", "top",
    "popular", "trending", "airing", "upcoming", "season", "random",
    "quote", "genres", "genre", "status", "home")
_ANIME_QUERY_SOURCE = ("AniList catalogue with MyAnimeList (Jikan) "
                       "cross-check; quotes/image pools named on "
                       "their own outcomes")
_ANIME_NEEDS_QUERY = frozenset({
    "title", "character", "staff", "studio", "cast", "episodes",
    "trailer", "streaming", "review", "next", "recommend", "genre"})
_ANIME_KINDS = ("anime", "manga", "character")


def _aqerr(message: str, kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind}


def _aqint(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _aqpage(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows),
                  "limit": limit, "offset": offset}


def _anime_outcome(svc: Any, action: str, query: str, kind: str,
                   chat_key: str) -> Any:
    if action == "title":
        return svc.search_title(kind, query, chat_key=chat_key)
    if action == "character":
        return svc.search_character(query, chat_key=chat_key)
    if action == "staff":
        return svc.search_staff(query, chat_key=chat_key)
    if action == "studio":
        return svc.search_studio(query, chat_key=chat_key)
    if action == "cast":
        return svc.cast_of(query)
    if action == "episodes":
        return svc.episodes(query)
    if action == "trailer":
        return svc.trailer(query)
    if action == "streaming":
        return svc.streaming(query)
    if action == "review":
        return svc.review(query)
    if action == "next":
        return svc.next_episode(query)
    if action == "recommend":
        return svc.recommend(query, chat_key=chat_key)
    if action == "top":
        return svc.top(kind, chat_key=chat_key)
    if action == "popular":
        return svc.popular(kind, chat_key=chat_key)
    if action == "trending":
        return svc.trending(kind, chat_key=chat_key)
    if action == "airing":
        return svc.airing(chat_key=chat_key)
    if action == "upcoming":
        return svc.upcoming(chat_key=chat_key)
    if action == "season":
        parts = query.split() if query else []
        year, season_name = None, ""
        for part in parts:
            if part.isdigit():
                year = int(part)
            else:
                season_name = part
        if not season_name:
            season_name, year = svc.current_season()
        return svc.season(season_name, year, chat_key=chat_key)
    if action == "random":
        if kind == "character":
            return svc.random_character()
        return svc.random_media(kind)
    if action == "quote":
        return svc.quote(query)
    if action == "genres":
        return svc.genres()
    return svc.genre(query, chat_key=chat_key)


def anime_query(action: str = "status", *, query: str = "",
                kind: str = "anime", limit: Any = 10,
                offset: Any = 0, service: Any = None,
                context: Any = None,
                chat_key: str = "endpoint") -> dict[str, Any]:
    """Compose the anime organ. ``service`` injectable for tests."""
    action = str(action or "").strip().lower()
    if action not in ANIME_QUERY_ACTIONS:
        return _aqerr(f"unknown action {action!r} — one of "
                      f"{', '.join(ANIME_QUERY_ACTIONS)}")
    try:
        limit = _aqint("limit", limit)
        offset = _aqint("offset", offset)
    except ValueError as exc:
        return _aqerr(str(exc))
    if not 1 <= limit <= 100 or offset < 0:
        return _aqerr("limit must be 1..100 and offset >= 0")
    kind = str(kind or "anime").strip().lower()
    if kind not in _ANIME_KINDS:
        return _aqerr(f"kind must be one of {', '.join(_ANIME_KINDS)}")
    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(ANIME_QUERY_ACTIONS),
                "kinds": list(_ANIME_KINDS),
                "chat_only": ["favorites", "open", "picture",
                              "identify"],
                "source": _ANIME_QUERY_SOURCE}
    query = str(query or "").strip()
    if action in _ANIME_NEEDS_QUERY and not query:
        return _aqerr(f"query is required for {action} — "
                      "which title or name?")
    if action == "season" and query:
        seasons = {"winter", "spring", "summer", "fall", "autumn"}
        words = [p.lower() for p in query.split()
                 if not p.isdigit()]
        if words and words[0] not in seasons:
            return _aqerr("season must be winter|spring|summer|fall"
                          " with an optional year")
    svc = service if service is not None else build_service(context)
    outcome = _anime_outcome(svc, action, query, kind, chat_key)
    if not getattr(outcome, "ok", False):
        error = str(getattr(outcome, "error", "") or
                    "anime lookup failed")
        lowered = error.lower()
        kind_err = ("not_found" if ("no " in lowered
                                    or "nothing" in lowered
                                    or "not found" in lowered)
                    else "upstream")
        return _aqerr(error, kind=kind_err)
    lines = [str(line) for line in
             (getattr(outcome, "lines", None) or [])]
    page, meta = _aqpage(lines, limit, offset)
    picks = [{"label": str(label), "command": str(command)}
             for label, command in
             (getattr(outcome, "picks", None) or [])]
    pick_page, pick_meta = _aqpage(picks, limit, offset)
    return {"ok": True, "action": action, "kind": kind,
            "title": str(getattr(outcome, "title", "") or ""),
            "icon": str(getattr(outcome, "icon", "") or ""),
            "lines": page, **meta,
            "picks": pick_page,
            "picks_total": pick_meta["total"],
            "picks_has_more": pick_meta["has_more"],
            "stats": {str(k): v for k, v in
                      (getattr(outcome, "stats", None) or [])},
            "image_url": str(getattr(outcome, "image_url", "")
                             or ""),
            "note": str(getattr(outcome, "note", "") or ""),
            "text": render_outcome(outcome),
            "source": _ANIME_QUERY_SOURCE}


def format_anime_query(out: dict[str, Any]) -> str:
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "that didn't work")
    if out.get("action") in ("status", "home"):
        return (f"Anime: {', '.join(out.get('actions', []))} — "
                f"{out.get('source', '')}")
    lines = []
    if out.get("title"):
        lines.append(f"{out.get('icon', '')} {out['title']}".strip())
    lines += [f"  {line}" for line in out.get("lines", [])]
    if out.get("has_more"):
        lines.append(f"  … {out.get('count', 0)} of "
                     f"{out.get('total', 0)} lines, ask for more")
    lines += [f"  {p['label']} — `{p['command']}`"
              for p in out.get("picks", [])]
    if out.get("note"):
        lines.append(str(out["note"]))
    return "\n".join(lines) or str(out.get("text") or "")


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "anime",
        description=(
            "Anime & manga lookup (AniList + MyAnimeList cross-check). "
            "Actions: title <title> (record, score, episodes, studio), "
            "character <name>, staff <name>, studio <name>, cast <title>, "
            "episodes <title>, trailer <title>, streaming <title> (legal "
            "watch links), review <title>, next <title> (next episode), "
            "recommend <title>, top|popular|trending, airing, upcoming, "
            "season [name year], random, quote [title], picture [pool], "
            "identify <image url> (reverse image ID), favorites "
            "(list|add|remove|open), genres, genre <name>, open <n> "
            "(re-open a numbered pick from the last list). kind=anime|"
            "manga picks the catalogue; user= names whose favorites."
        ),
        capability="anime.lookup",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "query": "str — title, name, url, or season words",
            "kind": "str — anime|manga|character (default anime)",
            "user": "str — whose favorites (default owner)",
            "n": "int — number for open",
        },
    )
    def anime(action: str = "title", query: str = "", kind: str = "anime",
              user: str = "", n: int = 0) -> str:
        return run_anime(context, action=action, query=query,
                         kind=kind, user=user, n=n)
    return None
