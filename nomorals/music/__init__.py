"""Music — the universal music system, built to stand alone.

Every piece of NoMorals' music lives behind this package, at a depth
where each piece could be its own project:

* :mod:`nomorals.music.track` — the canonical track model.
* :mod:`nomorals.music.search` — unified search across Spotify,
  SoundCloud, YouTube and the local library.
* :mod:`nomorals.music.match` — YouTube match scoring (the spotDL
  heart: is this upload *that* song?).
* :mod:`nomorals.music.download` — downloading: tracks and whole
  Spotify playlists, matched, extracted, tagged.
* :mod:`nomorals.music.tagging` — metadata + cover art written into
  the file; file-name templates.
* :mod:`nomorals.music.library` — the downloads registry.
* :mod:`nomorals.music.variants` — song versions (reverb, nightcore,
  slowed, sped up, 8D …), source-first or rendered locally by DSP,
  cached, openly extensible.
* :mod:`nomorals.music.lyrics_write` — original lyrics written by the
  model in any language, when no source has the song.
* :mod:`nomorals.music.maker` — making music: the local composer,
  text → MIDI, and the Suno-compatible AI door.
* :mod:`nomorals.music.lyric_video` — lyric video as a production
  team: lyrics, timing, lighting, typography, performer, rendering,
  QA — departments in parallel, streaming render, fast path, QA gate.
* :mod:`nomorals.music.settings` — settings, with no hard caps.

The older machinery is reused, not duplicated: the Spotify /
SoundCloud / YouTube connectors, the playback engine, the library,
the composer, the DSP in :mod:`nomorals.audio.dsp`, and the motion
studio all plug in through the departments above.

Exports are lazy (PEP 562) so importing one department never drags
in the whole crew — the play path imports only ``variants``, the
lyric path only ``lyrics_write``.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "Track", "UnifiedSearch", "SearchResult", "unified_search",
    "score_candidate", "best_match",
    "DownloadStore", "DownloadRecord",
    "list_variants", "render_variant",
    "write_lyrics", "lyrics_for",
    "LyricVideoPipeline", "build_lyric_video",
    "PerformerDept", "PerformerState", "ShaderDept", "HtmlCanvasDept",
    "MusicSettings", "music_settings",
]

_LAZY: dict[str, tuple[str, str]] = {
    "Track": ("nomorals.music.track", "Track"),
    "UnifiedSearch": ("nomorals.music.search", "UnifiedSearch"),
    "SearchResult": ("nomorals.music.search", "SearchResult"),
    "unified_search": ("nomorals.music.search", "unified_search"),
    "score_candidate": ("nomorals.music.match", "score_candidate"),
    "best_match": ("nomorals.music.match", "best_match"),
    "DownloadStore": ("nomorals.music.library", "DownloadStore"),
    "DownloadRecord": ("nomorals.music.library", "DownloadRecord"),
    "list_variants": ("nomorals.music.variants", "list_variants"),
    "render_variant": ("nomorals.music.variants", "render_variant"),
    "write_lyrics": ("nomorals.music.lyrics_write", "write_lyrics"),
    "lyrics_for": ("nomorals.music.lyrics_write", "lyrics_for"),
    "LyricVideoPipeline": ("nomorals.music.lyric_video",
                           "LyricVideoPipeline"),
    "build_lyric_video": ("nomorals.music.lyric_video",
                          "build_lyric_video"),
    "PerformerDept": ("nomorals.music.lyric_video", "PerformerDept"),
    "PerformerState": ("nomorals.music.lyric_video", "PerformerState"),
    "ShaderDept": ("nomorals.music.lyric_video", "ShaderDept"),
    "HtmlCanvasDept": ("nomorals.music.lyric_video", "HtmlCanvasDept"),
    "MusicSettings": ("nomorals.music.settings", "MusicSettings"),
    "music_settings": ("nomorals.music.settings", "music_settings"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib
    module = importlib.import_module(target[0])
    return getattr(module, target[1])
