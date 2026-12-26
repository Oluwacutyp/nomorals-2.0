"""Tagging + artwork — the spotDL finish on a downloaded file.

After the audio lands, the track's metadata goes *into* the file
(title, artist, album, year, track number, genre) and the cover art
goes in with it, so the file is a complete song in any player — not a
bare ``video_id.mp3``.  Reads use the same mutagen door the library
already reads through; writes are new here.

Also owns the file-naming template (``{artist} - {title}`` by
default, configurable) and the sanitising that keeps a title out of
trouble as a filename on Windows and Linux.

Rungs, richest first: mutagen when installed; a pure-Python
ID3v2.4 writer/reader for MP3 (the download default — tagging a
song must not depend on an optional package being present, wave
71: a venv without mutagen left every download untagged while
ffmpeg sat right there); ffmpeg stream-copy metadata for the
other containers.  No rung fakes success: ``ok`` means the tags
were written and read back by a rung that can prove it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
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


# ── pure-Python ID3v2 rung (MP3 without mutagen) ─────────────────────

_ID3_TEXT_FRAMES = {
    "title": b"TIT2", "artist": b"TPE1", "album": b"TALB",
    "date": b"TDRC", "genre": b"TCON", "tracknumber": b"TRCK",
}
_ID3_FRAME_KEYS = {v: k for k, v in _ID3_TEXT_FRAMES.items()}
_ID3_FRAME_KEYS[b"TYER"] = "date"


def _synchsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F,
                  (n >> 7) & 0x7F, n & 0x7F])


def _unsynchsafe(raw: bytes) -> int:
    return ((raw[0] & 0x7F) << 21) | ((raw[1] & 0x7F) << 14) \
        | ((raw[2] & 0x7F) << 7) | (raw[3] & 0x7F)


def _id3_split(data: bytes) -> tuple[list[tuple[bytes, bytes]], bytes]:
    """(frames, audio) — existing ID3v2 frames + the audio after
    them.  Unparseable/absent tag: no frames, data untouched."""
    if len(data) < 10 or data[:3] != b"ID3":
        return [], data
    version = data[3]
    size = _unsynchsafe(data[6:10])
    end = min(10 + size, len(data))
    frames: list[tuple[bytes, bytes]] = []
    pos = 10
    # Extended header (v2.3 flag 0x40 / v2.4 flag 0x40): skip it.
    if data[5] & 0x40 and end - pos >= 4:
        if version >= 4:
            pos += _unsynchsafe(data[pos:pos + 4])
        else:
            pos += 4 + struct.unpack(">I", data[pos:pos + 4])[0]
    while pos + 10 <= end:
        frame_id = data[pos:pos + 4]
        if not re.fullmatch(rb"[A-Z0-9]{4}", frame_id):
            break  # padding or corruption: stop, keep what parsed
        if version >= 4:
            fsize = _unsynchsafe(data[pos + 4:pos + 8])
        else:
            fsize = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        if fsize < 0 or pos + 10 + fsize > end:
            break
        frames.append((frame_id, data[pos + 10:pos + 10 + fsize]))
        pos += 10 + fsize
    footer = 10 if (version >= 4 and data[5] & 0x10) else 0
    return frames, data[end + footer:]


def _id3_write(path: str, values: dict[str, str],
               art_bytes: bytes | None = None,
               mime: str = "image/jpeg") -> list[str]:
    """Write text frames (+ APIC) as ID3v2.4, preserving frames
    this rung does not own.  Returns the fields written."""
    data = Path(path).read_bytes()
    frames, audio = _id3_split(data)
    owned = {_ID3_TEXT_FRAMES[k] for k, v in values.items() if v}
    if art_bytes:
        owned.add(b"APIC")
    kept = [(fid, payload) for fid, payload in frames
            if fid not in owned]
    written: list[str] = []
    for key, frame_id in _ID3_TEXT_FRAMES.items():
        value = values.get(key) or ""
        if value:
            kept.append((frame_id, b"\x03" + value.encode("utf-8")))
            written.append(key)
    if art_bytes:
        apic = (b"\x03" + mime.encode("ascii", "replace") + b"\x00"
                + b"\x03" + b"Cover\x00" + art_bytes)
        kept.append((b"APIC", apic))
    body = b"".join(
        fid + _synchsafe(len(payload)) + b"\x00\x00" + payload
        for fid, payload in kept)
    blob = b"ID3\x04\x00\x00" + _synchsafe(len(body)) + body + audio
    fd, tmp = tempfile.mkstemp(
        dir=str(Path(path).parent), prefix=".tag-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return written


def _id3_read(path: str) -> dict[str, Any]:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return {}
    frames, _audio = _id3_split(data)
    out: dict[str, Any] = {}
    for frame_id, payload in frames:
        key = _ID3_FRAME_KEYS.get(frame_id)
        if not key or not payload or key in out:
            continue
        encoding, raw = payload[0], payload[1:]
        codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be",
                 3: "utf-8"}.get(encoding, "utf-8")
        text = raw.decode(codec, "replace").strip("\x00 ").strip()
        if text:
            out[key] = text.split("\x00")[0]
    return out


def _ffmpeg_tag(path: str, values: dict[str, str]) -> list[str]:
    """ffmpeg stream-copy metadata rung (non-MP3 containers)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    meta = {k: v for k, v in values.items() if v}
    if not meta:
        return []
    ext = Path(path).suffix or ".mp3"
    fd, tmp = tempfile.mkstemp(
        dir=str(Path(path).parent), prefix=".tag-", suffix=ext)
    os.close(fd)
    cmd = [ffmpeg, "-y", "-v", "error", "-i", path, "-codec", "copy"]
    for key, value in meta.items():
        name = "track" if key == "tracknumber" else key
        cmd += ["-metadata", f"{name}={value}"]
    cmd.append(tmp)
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        if proc.returncode == 0 and os.path.getsize(tmp) > 0:
            os.replace(tmp, path)
            return list(meta)
    except (OSError, subprocess.SubprocessError):
        pass
    Path(tmp).unlink(missing_ok=True)
    return []


def _ffprobe_read(path: str) -> dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format_tags",
             "-of", "json", path],
            capture_output=True, text=True, timeout=60)
        tags = (json.loads(proc.stdout or "{}")
                .get("format", {}).get("tags", {}))
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    out: dict[str, Any] = {}
    for key in ("title", "artist", "album", "date", "genre",
                "tracknumber"):
        value = tags.get(key) or tags.get(
            "track" if key == "tracknumber" else key.upper())
        if value:
            out[key] = str(value)
    return out


def read_tags(path: str | os.PathLike[str]) -> dict[str, Any]:
    """The tags on ``path``: mutagen, else the ID3 reader, else
    ffprobe — {} only when no rung can read any."""
    mutagen = _mutagen()
    if mutagen is not None:
        try:
            audio = mutagen.File(str(path), easy=True)
        except Exception:
            audio = None
        if audio is not None:
            out: dict[str, Any] = {}
            for key in ("title", "artist", "album", "date", "genre",
                        "tracknumber"):
                values = audio.get(key)
                if values:
                    out[key] = values[0]
            if out:
                return out
    p = str(path)
    if p.lower().endswith(".mp3"):
        out = _id3_read(p)
        if out:
            return out
    return _ffprobe_read(p)


def embed_art(path: str | os.PathLike[str], art_bytes: bytes,
              *, mime: str = "image/jpeg") -> bool:
    """Embed cover art into ``path``.  True when it landed."""
    if not art_bytes:
        return False
    p = str(path)
    mutagen = _mutagen()
    if mutagen is None:
        # MP3 art is an APIC frame — the ID3 rung embeds the exact
        # bytes (ffmpeg would try to decode the image first and
        # refuse art it cannot parse, which is not its call).
        if p.lower().endswith(".mp3") and os.path.isfile(p):
            try:
                _id3_write(p, {}, art_bytes=art_bytes, mime=mime)
                return True
            except OSError:
                return False
        return False
    try:
        from mutagen.flac import Picture  # type: ignore[import-not-found]
        from mutagen.id3 import APIC, ID3  # type: ignore[import-not-found]
        from mutagen.mp4 import MP4Cover  # type: ignore[import-not-found]
        if p.lower().endswith(".mp3"):
            try:
                tags = ID3(p)
            except Exception:  # no ID3 header yet: start one
                tags = ID3()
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
    "reason": str}`` — never raises, never pretends.  Rungs:
    mutagen, then pure-Python ID3 for MP3, then ffmpeg metadata;
    a rung that cannot write falls through to the next, and
    ``ok`` is only claimed after the tags read back.
    """
    p = str(path)
    if not os.path.isfile(p):
        return {"ok": False, "tagged": [], "art": False,
                "reason": f"no such file: {path}"}
    values = {
        "title": track.title, "artist": track.artist,
        "album": track.album, "date": track.year,
        "genre": track.genre,
        "tracknumber": str(track.track_no) if track.track_no else "",
    }
    tagged: list[str] = []
    errors: list[str] = []
    mutagen = _mutagen()
    if mutagen is not None:
        try:
            audio = mutagen.File(p, easy=True)
            if audio is None:
                raise ValueError("mutagen cannot open this file")
            if getattr(audio, "tags", None) is None:
                audio.add_tags()
            for key, value in values.items():
                if value:
                    audio[key] = value
                    tagged.append(key)
            audio.save()
        except Exception as exc:  # noqa: BLE001 - fall to next rung
            errors.append(f"mutagen: {exc}")
            tagged = []
    if not tagged and p.lower().endswith(".mp3"):
        try:
            tagged = _id3_write(p, values)
        except OSError as exc:
            errors.append(f"id3: {exc}")
    if not tagged:
        tagged = _ffmpeg_tag(p, values)
        if not tagged:
            errors.append("ffmpeg: no metadata rung landed")
    if not tagged:
        return {"ok": False, "tagged": [], "art": False,
                "reason": "tag write failed: " + "; ".join(errors)}
    art = False
    if art_bytes:
        art = embed_art(p, art_bytes)
    # Read-back proof: the title we claim must be in the file.
    if values["title"] and read_tags(p).get("title") != values["title"]:
        return {"ok": False, "tagged": tagged, "art": art,
                "reason": "tags written but title did not read back"}
    return {"ok": True, "tagged": tagged, "art": art, "reason": ""}
