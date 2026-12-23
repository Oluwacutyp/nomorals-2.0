"""Tool registrations for the music system (``music_search``,
``music_download``, ``music_variants``, ``music_lyrics``,
``music_lyric_video``).

Follows the house pattern (see :mod:`nomorals.media.library`):
one ``register(registry)`` attaching thin tool functions that build
the department objects and return plain dicts.  Nothing here talks
to the network directly — the departments do.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "music_search",
        description=(
            "Unified music search: one query across Spotify, SoundCloud, "
            "YouTube and the local library, plus the wired external "
            "sources (MP3.pm, Audius, ccMixter, IMSLP, Archive.org, "
            "Jamendo, Mixcloud, Radio Browser and more — see "
            "docs/MUSIC_SOURCES.md), merged and ranked. "
            "query=<text> [limit=<n>] [sources=<comma list>]."
        ),
        capability=Capability.NET_OUT,
    )
    def music_search(query: str = "", limit: int = 10,
                     sources: str = "") -> dict[str, Any]:
        from .search import UnifiedSearch, default_sources
        wanted = [s.strip() for s in sources.split(",") if s.strip()] \
            or None
        result = UnifiedSearch(default_sources(context)).search(
            query, limit=limit, sources=wanted)
        try:
            from .department import record_music_outcome
            record_music_outcome(
                "search", bool(result.tracks),
                detail=(f"tracks={len(result.tracks)} "
                        f"errors={len(result.errors or {})}"),
                status=None if result.tracks else "errored")
        except Exception:  # noqa: BLE001 - learning is fail-open
            pass
        return {"query": result.query,
                "tracks": [t.to_dict() for t in result.tracks],
                "per_source": result.per_source,
                "errors": result.errors}

    @registry.register(
        "music_download",
        description=(
            "Download songs: a Spotify track/playlist, a search query, or "
            "a URL — matched on YouTube, tagged with metadata + cover "
            "art, recorded in the downloads registry. "
            "action=track (track=<title> [artist=<name>] [url=<url>]) | "
            "playlist (playlist=<spotify playlist url/id>) | "
            "list (track=<title> [artist=<name>]: ranked candidates "
            "with match evidence, no download — used when no "
            "candidate is confident enough to download blindly). "
            "No cap on track count unless max_tracks is set."
        ),
        capability=Capability.NET_OUT,
    )
    def music_download(action: str = "track", track: str = "",
                       artist: str = "", url: str = "",
                       playlist: str = "", mode: str = "") -> dict[str, Any]:
        from .download import MusicDownloader
        from .track import Track, parse_artist_title
        dl = MusicDownloader(context=context)
        if action == "playlist":
            out = dl.download_playlist(playlist or url)
            return {"action": "playlist", "total": out.total,
                    "downloaded": [o.describe() for o in out.downloaded],
                    "failed": [o.describe() for o in out.failed],
                    "reason": out.reason}
        if not track and url:
            track = url
        art, title = parse_artist_title(track)
        t = Track(title=title or track, artist=artist or art,
                  url=url if url.startswith("http") else "")
        if action == "list":
            # Ranked candidates with match evidence — no download.
            ranked = dl.resolve_candidates(t)
            return {"action": "list", "track": t.display,
                    "candidates": [r.evidence() for r in ranked]}
        res = dl.download_track(
            t, url=url if url.startswith("http") else "",
            ambiguous_mode=mode)
        return {"action": "track", "ok": res.ok, "track": t.display,
                "path": res.path, "match_score": res.match_score,
                "tagged": res.tagged, "art": res.art,
                "reason": res.reason,
                "candidates": res.candidates,
                "discovery_pick": res.discovery_pick,
                "mode": res.mode}

    @registry.register(
        "music_mylist",
        description=(
            "The personal list (per user, unlimited): reply /save to "
            "any song message to add it; /mylist shows it. "
            "action=add (title=<t> [artist=<a>] [user=<user key>]) | "
            "list (user=<user key>) | remove (user=<user key> "
            "[index=<n>] [title=<t> artist=<a>]) | shuffle "
            "(user=<user key>: next track, no repeats until the list "
            "is exhausted) | play (user=<user key>: the list in "
            "order) | preview (title=<t> [artist=<a>]: the 30s "
            "preview clip or first seconds of the audio) | similar "
            "(title=<t> [artist=<a>]: one track like it). "
            "Saved entries carry the full track identity + match "
            "evidence, so a saved repost still resolves later."
        ),
        capability=Capability.NET_OUT,
    )
    def music_mylist(action: str = "list", user: str = "",
                     title: str = "", artist: str = "",
                     index: int = 0) -> dict[str, Any]:
        from .ambiguous import RecentPlays, find_similar
        from .mylist import PersonalListStore, ShuffleDeck, preview_for
        from .search import UnifiedSearch, default_sources
        from .track import Track
        home = getattr(getattr(context, "settings", None), "home",
                       None) if context is not None else None
        store = PersonalListStore.default(home)
        user_key = (user or "").strip()
        if action == "add":
            if not user_key:
                return {"action": "add", "ok": False,
                        "reason": "no user key — lists are per user"}
            entry, added = store.add(
                user_key, Track(title=title, artist=artist))
            return {"action": "add", "ok": added,
                    "track": f"{title} — {artist}" if artist else title,
                    "count": store.count(user_key),
                    "reason": "" if added else "already in your list"}
        if action == "remove":
            if not user_key:
                return {"action": "remove", "ok": False,
                        "reason": "no user key — lists are per user"}
            if index:
                ok = store.remove(user_key, index=int(index))
            else:
                ok = store.remove_by_track(
                    user_key, Track(title=title, artist=artist))
            return {"action": "remove", "ok": ok,
                    "count": store.count(user_key)}
        if action in ("shuffle", "play"):
            if not user_key:
                return {"action": action, "ok": False,
                        "reason": "no user key — lists are per user"}
            entries = store.list(user_key)
            if action == "play":
                return {"action": "play", "ok": bool(entries),
                        "tracks": [e["track"] for e in entries]}
            memory = RecentPlays.default(home)
            heard = memory.recent_keys_for_user(user_key)
            nxt = ShuffleDeck.default(home).next_track(
                user_key, entries, heard_keys=heard)
            if nxt is None:
                return {"action": "shuffle", "ok": False,
                        "reason": "your list is empty"}
            memory.record_user(user_key, nxt["track"])
            return {"action": "shuffle", "ok": True,
                    "track": nxt["track"],
                    "remaining": ShuffleDeck.default(home).remaining(
                        user_key)}
        if action == "preview":
            res = preview_for(Track(title=title, artist=artist))
            return {"action": "preview", **res}
        if action == "similar":
            track = Track(title=title, artist=artist)
            found = UnifiedSearch(default_sources(context)).search(
                track.search_query, limit=10).tracks
            choice = find_similar(track, found)
            picked = choice.picked
            return {"action": "similar",
                    "track": picked.to_dict() if picked is not None
                             and isinstance(picked, Track) else None,
                    "reason": choice.reason,
                    "alternatives": choice.alternatives}
        entries = store.list(user_key) if user_key else []
        return {"action": "list", "user": user_key,
                "count": len(entries),
                "tracks": [e["track"] for e in entries]}

    @registry.register(
        "music_album",
        description=(
            "Play L — a random album from an artist, every track. "
            "action=pick (artist=<name> [order=in-order|shuffled] "
            "[prefer_full=true|false] [variant=<reverb|slowed|…>]) | "
            "list (artist=<name>: every album, for choosing). "
            "Album metadata comes from iTunes + Deezer + MusicBrainz "
            "+ TheAudioDB (Discogs when configured); the pick never "
            "repeats the last album for the artist, and the memory "
            "persists across restarts.  Tracks are returned in album "
            "order unless order=shuffled."
        ),
        capability=Capability.NET_OUT,
    )
    def music_album(action: str = "pick", artist: str = "",
                    order: str = "in-order", prefer_full: bool = True,
                    variant: str = "") -> dict[str, Any]:
        from ...media.play_album import (
            find_album_for_artist, list_albums)
        if action == "list":
            albums = list_albums(artist)
            return {"action": "list", "artist": artist,
                    "albums": [{"title": a.title, "artist": a.artist,
                                "source": a.source, "kind": a.kind,
                                "track_count": a.track_count}
                               for a in albums]}
        result = find_album_for_artist(
            artist, order=order, prefer_full=prefer_full)
        if result.error or result.album is None:
            return {"action": "pick", "ok": False,
                    "error": result.error or "no album found"}
        return {"action": "pick", "ok": True,
                "album": {"title": result.album.title,
                          "artist": result.album.artist,
                          "source": result.album.source,
                          "kind": result.album.kind},
                "tracks": [{"number": t.number, "title": t.title}
                           for t in result.tracks],
                "order": order, "variant": variant}

    @registry.register(
        "music_variants",
        description=(
            "Song versions: list the versions, or render one locally "
            "from an audio file with the DSP chain (reverb, nightcore, "
            "slowed, sped up, slowed+reverb, daycore, vaporwave, echo, "
            "bass boost, 8D). action=list | render (audio=<file> "
            "variant=<name> [out_dir=<dir>]). Renders are cached."
        ),
        capability=Capability.FS_READ,
    )
    def music_variants(action: str = "list", audio: str = "",
                       variant: str = "", out_dir: str = "") -> dict[str, Any]:
        from .variants import list_variants, render_variant
        if action == "render":
            res = render_variant(audio, variant,
                                 out_dir=out_dir or None)
            return {"action": "render", **res}
        return {"action": "list",
                "variants": [
                    {"key": v.key, "label": v.label,
                     "description": v.description,
                     "search": v.search}
                    for v in list_variants()]}

    @registry.register(
        "music_lyrics",
        description=(
            "Lyrics for a song: fetched first from the lyric sources, "
            "written originally by the model (in any language) when no "
            "source has the song. action=fetch | write. "
            "title=<song> [artist=<name>] [language=<name>] "
            "(language is only used when writing). Written lyrics are "
            "labelled as written, never passed off as the artist's."
        ),
        capability=Capability.NET_OUT,
    )
    def music_lyrics(action: str = "fetch", title: str = "",
                     artist: str = "", language: str = "") -> dict[str, Any]:
        from .lyrics_write import lyrics_for
        res = lyrics_for(title, artist, language=language,
                         context=context,
                         allow_write=(action == "write"))
        return {"action": action, **res}

    @registry.register(
        "music_lyric_video",
        description=(
            "Lyric video through the production-team pipeline: lyrics "
            "department, timing, lighting, typography, performer, "
            "rendering (python frame pipe or fast ffmpeg drawtext), QA "
            "gate with rework. audio=<file> title=<song> "
            "[artist=<name>] [quality=draft|standard|hd] "
            "[lighting=neon|midnight|sunset|forest|mono] "
            "[typography=karaoke|neon|minimal|bold] [performer=true] "
            "[language=<name>] "
            "[backend=auto|fast|python|node|shader|html|hyperframes|remotion] "
            "[max_rework=<n>] (0 = unlimited, the default). "
            "Backends: fast (ffmpeg drawtext, simple videos), python "
            "(full crew, streaming frames), node (JavaScript visuals + "
            "ffmpeg), shader (GLSL plasma field), html (HTML/canvas "
            "scene file; capture needs headless Chromium), hyperframes "
            "(HTML composition, headless Chromium), remotion (React "
            "composition, headless Chromium). auto also honours "
            "NM_LYRIC_VIDEO_RENDERER."
        ),
        capability=Capability.NET_OUT,
    )
    def music_lyric_video(audio: str = "", title: str = "",
                          artist: str = "", quality: str = "standard",
                          lighting: str = "neon",
                          typography: str = "karaoke",
                          performer: bool = False,
                          language: str = "",
                          backend: str = "auto",
                          max_rework: int | None = None
                          ) -> dict[str, Any]:
        from .lyric_video import build_lyric_video
        try:
            path, record = build_lyric_video(
                audio, title, artist, quality=quality, lighting=lighting,
                typography=typography, performer=performer,
                language=language, context=context, backend=backend,
                max_rework=max_rework)
        except Exception as exc:  # noqa: BLE001 - honest failure
            try:
                from .department import record_music_outcome
                record_music_outcome("lyric_video", False,
                                     detail=str(exc)[:200],
                                     status="errored")
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False, "path": "", "reason": str(exc)}
        try:
            from .department import record_music_outcome
            record_music_outcome("lyric_video", True,
                                 detail=f"backend={backend}")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "path": path, **record}

    # -- endless radio (ported from feat/listening-party, 2026-12-11) --
    @registry.register(
        "music_radio",
        description=(
            "Endless radio on the shared per-chat station (the same "
            "station the listening party's auto-DJ uses): one seed "
            "song, and it keeps picking similar songs. "
            "command=<seed song> | skip | like | different | stop | "
            "status [chat_id=<chat>]. Returns the current track, "
            "direction, and how many this chat has heard. Audio "
            "delivery is the chat layer's job — this tool only "
            "drives the station."
        ),
        capability=Capability.NET_OUT,
    )
    def music_radio(command: str = "", chat_id: str = "") -> dict[str, Any]:
        from .radio import parse_radio_command, shared_radio_manager

        cmd = parse_radio_command("radio " + (command or "").strip())
        if not cmd.ok:
            return {"ok": False, "action": cmd.action,
                    "reason": cmd.reason or "not a radio command"}
        station = shared_radio_manager().station_for(chat_id or "default")
        if cmd.action == "status":
            return {"ok": True, "action": "status",
                    "playing": station.playing,
                    "current": station.current.display
                    if station.current else "",
                    "direction": station.direction,
                    "heard": len(station.history),
                    "theme": station.theme,
                    "text": station.now_playing_text()}
        if cmd.action == "stop":
            was = station.playing
            station.stop()
            return {"ok": True, "action": "stop", "was_playing": was}
        if cmd.action in ("like", "different"):
            if not station.playing:
                return {"ok": False, "action": cmd.action,
                        "reason": "radio is off"}
            station.steer(cmd.action)
            track = station.next_track()
            return {"ok": track is not None, "action": cmd.action,
                    "current": track.display if track else "",
                    "direction": station.direction,
                    "heard": len(station.history)}
        if cmd.action == "skip":
            if not station.playing:
                return {"ok": False, "action": "skip",
                        "reason": "radio is off"}
            track = station.skip()
            return {"ok": track is not None, "action": "skip",
                    "current": track.display if track else "",
                    "direction": station.direction,
                    "heard": len(station.history)}
        track = station.start(cmd.seed)
        if track is None:
            return {"ok": False, "action": "start",
                    "reason": f"couldn't find {cmd.seed!r}"}
        return {"ok": True, "action": "start",
                "current": track.display, "seed": track.display,
                "direction": station.direction,
                "heard": len(station.history)}
