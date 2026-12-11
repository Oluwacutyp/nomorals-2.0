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
            "YouTube and the local library, merged and ranked. "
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
            "playlist (playlist=<spotify playlist url/id>). No cap on "
            "track count unless max_tracks is set."
        ),
        capability=Capability.NET_OUT,
    )
    def music_download(action: str = "track", track: str = "",
                       artist: str = "", url: str = "",
                       playlist: str = "") -> dict[str, Any]:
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
        res = dl.download_track(t, url=url if url.startswith("http") else "")
        return {"action": "track", "ok": res.ok, "track": t.display,
                "path": res.path, "match_score": res.match_score,
                "tagged": res.tagged, "art": res.art,
                "reason": res.reason}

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
            "[language=<name>] [backend=auto|fast|python|node|shader|html]. "
            "Backends: fast (ffmpeg drawtext, simple videos), python "
            "(full crew, streaming frames), node (JavaScript visuals + "
            "ffmpeg), shader (GLSL plasma field), html (HTML/canvas "
            "scene file; capture needs headless Chromium)."
        ),
        capability=Capability.NET_OUT,
    )
    def music_lyric_video(audio: str = "", title: str = "",
                          artist: str = "", quality: str = "standard",
                          lighting: str = "neon",
                          typography: str = "karaoke",
                          performer: bool = False,
                          language: str = "",
                          backend: str = "auto") -> dict[str, Any]:
        from .lyric_video import build_lyric_video
        try:
            path, record = build_lyric_video(
                audio, title, artist, quality=quality, lighting=lighting,
                typography=typography, performer=performer,
                language=language, context=context, backend=backend)
        except Exception as exc:  # noqa: BLE001 - honest failure
            return {"ok": False, "path": "", "reason": str(exc)}
        return {"ok": True, "path": path, **record}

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
