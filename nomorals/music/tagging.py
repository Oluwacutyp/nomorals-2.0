"""Tagging + artwork — the spotDL finish on a downloaded file.

After the audio lands, the track's metadata goes *into* the file
(title, artist, album, year, track number, genre) and the cover art
goes in with it, so the file is a complete song in any player — not a
bare ``video_id.mp3``.  Reads use the same mutagen door the library
already reads through; writes are new here.

Also owns the file-naming template (``{artist} - {title}`` by
default, configurable) and the sanitising that keeps a title out of
trouble as a filename on Windows and Linux.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .track import Track

__all__ = [
    "DEFAULT_FILENAME_TEMPLATE", "filename_for", "sanitize_filename",
    "tag_file", "read_tags", "embed_art",
]

#: spotDL-style default: ``Artist - Title.mp3``.
DEFAULT_FILENAME_TEMPLATE = "{artist} - {title}"

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name: str, *, max_len: int = 180) -> str:
    """Make ``name`` safe as one path component on Windows and Linux."""
    text = _UNSAFE.sub("", (name or "").strip())
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        text = "untitled"
    if len(text) > max_len:
        text = text[:max_len].rstrip(" .") or "untitled"
    if text.upper() in {"CON", "PRN", "AUX", "NUL", "COM1", "LPT1"}:
        text = text + "_"
    return text


def filename_for(track: Track, template: str = DEFAULT_FILENAME_TEMPLATE,
                 *, ext: str = "mp3") -> str:
    """The file name for ``track`` under ``template`` (no directory)."""
    fields = {
        "artist": track.artist or "Unknown Artist",
        "title": track.title or "Unknown Title",
        "album": track.album or "Unknown Album",
        "year": track.year or "",
        "track": f"{track.track_no:02d}" if track.track_no else "",
    }
    try:
        name = template.format(**fields)
    except (KeyError, IndexError, ValueError):
        name = f"{fields['artist']} - {fields['title']}"
    name = re.sub(r"\s+", " ", name).strip(" -")
    return sanitize_filename(name) + "." + (ext or "mp3").lstrip(".")


def _mutagen():
    try:
        import mutagen  # type: ignore[import-not-found]
        return mutagen
    except Exception:
        return None


def read_tags(path: str | os.PathLike[str]) -> dict[str, Any]:
    """The tags on ``path`` (mutagen easy interface), or {}."""
    mutagen = _mutagen()
    if mutagen is None:
        return {}
    try:
        audio = mutagen.File(str(path), easy=True)
    except Exception:
        return {}
    if audio is None:
        return {}
    out: dict[str, Any] = {}
    for key in ("title", "artist", "album", "date", "genre",
                "tracknumber"):
        values = audio.get(key)
        if values:
            out[key] = values[0]
    return out


def embed_art(path: str | os.PathLike[str], art_bytes: bytes,
              *, mime: str = "image/jpeg") -> bool:
    """Embed cover art into ``path``.  True when it landed."""
    mutagen = _mutagen()
    if mutagen is None or not art_bytes:
        return False
    p = str(path)
    try:
        from mutagen.id3 import APIC, ID3  # type: ignore[import-not-found]
        from mutagen.mp4 import MP4Cover  # type: ignore[import-not-found]
        from mutagen.flac import Picture  # type: ignore[import-not-found]
        if p.lower().endswith(".mp3"):
            tags = ID3(p)
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime=mime, type=3,
                          desc="Cover", data=art_bytes))
            tags.save(p)
            return True
        audio = mutagen.File(p)
        if audio is None:
            return False
        if p.lower().endswith((".m4a", ".mp4")):
            fmt = ("FORMAT_JPEG" if "jpeg" in mime.lower()
                   else "FORMAT_PNG")
            audio["covr"] = [MP4Cover(
                art_bytes,
                imageformat=getattr(MP4Cover, fmt, MP4Cover.FORMAT_JPEG))]
            audio.save()
            return True
        if p.lower().endswith(".flac"):
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.data = art_bytes
            audio.clear_pictures()
            audio.add_picture(pic)
            audio.save()
            return True
        return False
    except Exception:
        return False


def tag_file(path: str | os.PathLike[str], track: Track,
             *, art_bytes: bytes | None = None) -> dict[str, Any]:
    """Write ``track``'s metadata (and art) into ``path``.

    Returns ``{"ok": bool, "tagged": [fields], "art": bool,
    "reason": str}`` — never raises, never pretends: without mutagen
    there is nothing to write with, and the caller says so.
    """
    p = str(path)
    if not os.path.isfile(p):
        return {"ok": False, "tagged": [], "art": False,
                "reason": f"no such file: {path}"}
    mutagen = _mutagen()
    if mutagen is None:
        return {"ok": False, "tagged": [], "art": False,
                "reason": "mutagen is not installed — tags not written"}
    tagged: list[str] = []
    try:
        audio = mutagen.File(p, easy=True)
        if audio is None:
            return {"ok": False, "tagged": [], "art": False,
                    "reason": "mutagen cannot open this file"}
        values = {
            "title": track.title, "artist": track.artist,
            "album": track.album, "date": track.year,
            "genre": track.genre,
            "tracknumber": str(track.track_no) if track.track_no else "",
        }
        for key, value in values.items():
            if value:
                audio[key] = value
                tagged.append(key)
        audio.save()
    except Exception as exc:  # noqa: BLE001 - honest failure
        return {"ok": False, "tagged": tagged, "art": False,
                "reason": f"tag write failed: {exc}"}
    art = False
    if art_bytes:
        art = embed_art(p, art_bytes)
    return {"ok": True, "tagged": tagged, "art": art, "reason": ""}
