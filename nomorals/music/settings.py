"""Music settings — where the music system keeps its files and how
hard it works, with no hard caps anywhere.

Standing rule, enforced here: **no limit on downloads or library
size**.  Anything that *could* be a limit is user-configurable and
defaults to unlimited (``None``).  Concurrency is a resource knob,
not a cap on the collection.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["MusicSettings", "music_settings"]

#: Env prefix for every music setting (``NM_MUSIC_DOWNLOAD_DIR`` …).
ENV_PREFIX = "NM_MUSIC_"


@dataclass
class MusicSettings:
    """All music knobs in one place."""

    #: Where downloaded songs land (default: <home>/data/music).
    download_dir: str = ""
    #: Audio format for downloads (``mp3`` | ``m4a`` | ``flac`` | ``opus``).
    audio_format: str = "mp3"
    #: Audio quality: yt-dlp quality string (``0`` = best) or bitrate.
    audio_quality: str = "0"
    #: File-name template (see :mod:`nomorals.music.tagging`).
    filename_template: str = "{artist} - {title}"
    #: Max simultaneous downloads in a playlist run.  A resource knob,
    #: not a collection cap; 0 = adaptive (machine-sized, at least 4
    #: lanes so a playlist never crawls two-at-a-time on a big box),
    #: any positive value honoured exactly (owner override).
    max_concurrent: int = 0
    #: Max tracks per download run.  None = unlimited (the default).
    max_tracks: int | None = None
    #: Max library/download-store entries.  None = unlimited (default).
    max_library_entries: int | None = None
    #: Lyric-video quality tier: ``draft`` | ``standard`` | ``hd``.
    lyric_video_quality: str = "standard"
    #: Lyric-video renderer: ``auto`` | ``fast`` | ``python`` |
    #: ``node`` | ``shader`` | ``html`` | ``hyperframes`` |
    #: ``remotion``.  Env ``NM_LYRIC_VIDEO_RENDERER``.
    lyric_video_renderer: str = "auto"
    #: Lyric-video QA rework cap.  None = unlimited (the default).
    #: Env ``NM_LYRIC_VIDEO_MAX_REWORK``.
    lyric_video_max_rework: int | None = None
    #: Suno-compatible AI generation base URL (empty = unconfigured).
    suno_api_base: str = ""
    #: Suno-compatible API key (empty = unconfigured).
    suno_api_key: str = ""
    #: Ambiguous-title mode when no command/button says otherwise:
    #: ``popular`` (top match + alternatives shown), ``discover``
    #: (rotated pick), or ``list`` (show all, pick first).  A
    #: per-command mode word or a button always overrides this for
    #: that request; a per-chat default overrides it for that chat.
    #: Env ``NM_MUSIC_AMBIGUOUS_MODE``.
    ambiguous_mode: str = "popular"

    @classmethod
    def from_env(cls, home: str | os.PathLike[str] | None = None) -> "MusicSettings":
        """Build from the environment (``NM_MUSIC_*``), with defaults."""
        home_p = Path(home) if home else Path.home()
        get = lambda name, default="": os.environ.get(ENV_PREFIX + name, default)
        def _cap(name: str) -> int | None:
            """Owner cap: unset/invalid/<=0 = unlimited (None).

            A typo in the environment must never crash the music
            department or silently become a zero-track cap."""
            raw = get(name).strip()
            if not raw:
                return None
            try:
                value = int(float(raw))
            except (ValueError, OverflowError):
                return None
            return value if value > 0 else None

        def _concurrency() -> int:
            raw = get("MAX_CONCURRENT").strip()
            if raw:
                try:
                    value = int(float(raw))
                except (ValueError, OverflowError):
                    value = 0
                if value > 0:
                    return value
            # Adaptive sizing, capability invariant: lanes scale with
            # the machine, never below 4, never a collection cap.
            return max(4, min(16, (os.cpu_count() or 4) * 2))

        max_tracks = _cap("MAX_TRACKS")
        max_lib = _cap("MAX_LIBRARY_ENTRIES")
        max_conc = _concurrency()
        amb = (get("AMBIGUOUS_MODE", "popular") or "popular"
               ).strip().lower()
        if amb not in ("popular", "discover", "list"):
            amb = "popular"
        # NM_LYRIC_VIDEO_MAX_REWORK: unset/invalid = unlimited (None).
        raw_rework = os.environ.get("NM_LYRIC_VIDEO_MAX_REWORK", "").strip()
        try:
            parsed = float(raw_rework) if raw_rework else None
            max_rework = (max(0, int(parsed))
                          if parsed is not None
                          and math.isfinite(parsed) else None)
        except (ValueError, OverflowError):
            max_rework = None
        return cls(
            download_dir=get("DOWNLOAD_DIR") or str(home_p / "data" / "music"),
            audio_format=get("AUDIO_FORMAT", "mp3") or "mp3",
            audio_quality=get("AUDIO_QUALITY", "0") or "0",
            filename_template=get("FILENAME_TEMPLATE",
                                  "{artist} - {title}"),
            max_concurrent=max_conc,
            max_tracks=max_tracks,
            max_library_entries=max_lib,
            lyric_video_quality=get("LYRIC_VIDEO_QUALITY", "standard")
            or "standard",
            lyric_video_renderer=(
                os.environ.get("NM_LYRIC_VIDEO_RENDERER", "auto")
                or "auto"),
            lyric_video_max_rework=max_rework,
            suno_api_base=get("SUNO_API_BASE"),
            suno_api_key=get("SUNO_API_KEY"),
            ambiguous_mode=amb,
        )

    @classmethod
    def from_context(cls, context: Any = None) -> "MusicSettings":
        """Build from a Devon context (settings home) + environment."""
        home = None
        settings = getattr(context, "settings", None)
        if settings is not None:
            home = getattr(settings, "home", None) or getattr(
                settings, "home_dir", None)
        return cls.from_env(home)

    def resolve_concurrency(self) -> int:
        """Effective download lanes: owner pin wins, else adaptive."""
        if self.max_concurrent and self.max_concurrent > 0:
            return int(self.max_concurrent)
        return max(4, min(16, (os.cpu_count() or 4) * 2))

    def resolve_download_dir(self) -> Path:
        """The download directory, created on demand by the caller."""
        return Path(self.download_dir).expanduser()

    def to_dict(self) -> dict[str, Any]:
        return {
            "download_dir": self.download_dir,
            "audio_format": self.audio_format,
            "audio_quality": self.audio_quality,
            "filename_template": self.filename_template,
            "max_concurrent": self.max_concurrent,
            "max_tracks": self.max_tracks,
            "max_library_entries": self.max_library_entries,
            "lyric_video_quality": self.lyric_video_quality,
            "lyric_video_renderer": self.lyric_video_renderer,
            "lyric_video_max_rework": self.lyric_video_max_rework,
            "suno_api_base": self.suno_api_base,
            "suno_api_key": bool(self.suno_api_key),
            "ambiguous_mode": self.ambiguous_mode,
        }


def music_settings(context: Any = None) -> MusicSettings:
    """The music settings for this run."""
    return MusicSettings.from_context(context)
