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

__all__ = ["build_service", "render_outcome", "register", "run_anime"]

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
