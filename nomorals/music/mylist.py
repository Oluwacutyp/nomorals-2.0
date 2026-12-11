"""Personal lists — "this is my list".

The owner replies a command to ANY song message they like and it
goes into their own list: reply ``/save`` (or ``/mylist add``) to a
played track, a search result, or a list entry.  ``/mylist`` shows
it; ``/mylist remove`` (by reply, or by number) takes a track out.

Lists are PER USER, not per group — my list is mine even when I
save from a group chat.  A group may have its own shared list
separately (a ``group:<chat_key>`` user key), but it is never
mixed into the personal one.  Unlimited: no cap on list size.

A saved entry carries the FULL track identity (artist + title +
source + match evidence + preview URL + file path when it exists),
so a saved repost still resolves later — the entry is the song,
not the message it was saved from.

Also here, because they all orbit the list:

* **Preview before saving** — a track about to be saved (or
  before a blind download from a bare title) can be heard first:
  a preview clip where the source offers one (Deezer / iTunes /
  Spotify 30s preview), or the first seconds of the matched audio
  — with Save / Skip buttons, so nothing lands in the list
  unheard.
* **Shuffle** — ``/mylist shuffle`` plays the list shuffled, a
  REAL shuffle: no repeats until the list is exhausted.  The deck
  is persisted per user, and the "heard it" memory (the per-user
  recent plays in :mod:`nomorals.music.ambiguous`) keeps a fresh
  deck from replaying what just played.
* **Play similar** lives in :mod:`nomorals.music.ambiguous`
  (``find_similar``); this module's ``preview_for`` and the
  track-message registry below are what the chat handlers call.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .track import Track, track_key

__all__ = [
    "PersonalListStore", "ShuffleDeck", "preview_for",
    "format_mylist", "TrackMessageRegistry",
]

#: How long a bot-sent track message stays resolvable for a
#: reply-to command (a day — the same TTL as the version-button
#: records).  After that the reply says so honestly and names the
#: button alternative.
TRACK_MESSAGE_TTL = 86400.0

#: Preview clip length, seconds.
PREVIEW_SECONDS = 30


class PersonalListStore:
    """Per-user personal lists, one JSON file, unlimited size.

    ``data/music/mylists.json``: ``{user_key: [entry, …]}``.  An
    entry is the full track dict plus ``saved_at``, the match
    evidence, and the chat it was saved from.  Thread-safe, never
    raises.
    """

    def __init__(self, store_path: str | os.PathLike[str]) -> None:
        self.path = Path(store_path)
        self._lock = threading.Lock()
        self._lists: dict[str, list[dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._lists = {
                    str(k): [dict(e) for e in v if isinstance(e, dict)]
                    for k, v in data.items() if isinstance(v, list)}
        except Exception:
            self._lists = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._lists, indent=2,
                                      ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            pass

    @staticmethod
    def _entry(track: Any, *, evidence: dict[str, Any] | None = None,
               origin_chat: str = "", origin: str = "reply"
               ) -> dict[str, Any]:
        if isinstance(track, Track):
            data = track.to_dict()
        elif isinstance(track, dict):
            data = dict(track)
            # A Track.to_dict-shaped entry already carries its
            # fields; a bare candidate dict is normalised through
            # Track so the entry always has the full identity.
            data = Track.from_dict(data).to_dict()
        else:
            data = Track(
                title=str(getattr(track, "title", "") or ""),
                artist=str(getattr(track, "artist", "") or "")).to_dict()
        return {
            "track": data,
            "saved_at": time.time(),
            "evidence": dict(evidence or {}),
            "origin_chat": origin_chat or "",
            "origin": origin or "reply",
        }

    def add(self, user_key: str, track: Any, *,
            evidence: dict[str, Any] | None = None,
            origin_chat: str = "", origin: str = "reply"
            ) -> tuple[dict[str, Any] | None, bool]:
        """Add ``track`` to ``user_key``'s list.

        Returns ``(entry, added)`` — ``added`` is False when the
        track was already there (the existing entry is returned,
        not a duplicate).  Never raises; (None, False) on a bad
        user key or an empty track.
        """
        if not user_key or track is None:
            return None, False
        try:
            entry = self._entry(track, evidence=evidence,
                                origin_chat=origin_chat, origin=origin)
            key = track_key(entry["track"].get("title", ""),
                            entry["track"].get("artist", ""))
            if not key.strip():
                return None, False
            with self._lock:
                entries = self._lists.setdefault(str(user_key), [])
                for existing in entries:
                    t = existing.get("track") or {}
                    if track_key(str(t.get("title", "")),
                                 str(t.get("artist", ""))) == key:
                        return existing, False
                entries.append(entry)
                self._save()
                return entry, True
        except Exception:
            return None, False

    def remove(self, user_key: str, *,
               key: str = "", index: int | None = None) -> bool:
        """Remove by track key or by 1-based list number."""
        if not user_key:
            return False
        with self._lock:
            entries = self._lists.get(str(user_key)) or []
            before = len(entries)
            if index is not None:
                try:
                    idx = int(index) - 1
                except (TypeError, ValueError):
                    return False
                if 0 <= idx < len(entries):
                    del entries[idx]
            elif key:
                # ``key`` is already a track key ("artist :: title")
                # — compare it directly, never re-derive it (a
                # re-derive would swap title and artist).
                entries = [e for e in entries
                           if track_key(
                               str((e.get("track") or {}).get("title", "")),
                               str((e.get("track") or {}).get("artist", "")))
                           != key]
                self._lists[str(user_key)] = entries
            if len(entries) != before:
                self._save()
                return True
            return False

    def remove_by_track(self, user_key: str, track: Any) -> bool:
        """Remove the entry for ``track`` (by its identity)."""
        if isinstance(track, Track):
            key = track.key
        elif isinstance(track, dict):
            key = track_key(str(track.get("title", "")),
                            str(track.get("artist", "")))
        else:
            key = track_key(str(getattr(track, "title", "") or ""),
                            str(getattr(track, "artist", "") or ""))
        return self.remove(user_key, key=key)

    def list(self, user_key: str) -> list[dict[str, Any]]:
        """The user's entries, in save order."""
        with self._lock:
            return [dict(e) for e in
                    self._lists.get(str(user_key) or "", [])]

    def get(self, user_key: str, index: int) -> dict[str, Any] | None:
        """Entry number ``index`` (1-based), or None."""
        try:
            entries = self.list(user_key)
            idx = int(index) - 1
            return entries[idx] if 0 <= idx < len(entries) else None
        except (TypeError, ValueError):
            return None

    def count(self, user_key: str) -> int:
        return len(self.list(user_key))

    @classmethod
    def default(cls, home: str | os.PathLike[str] | None = None
                ) -> "PersonalListStore":
        """The store for a home dir (``$NM_HOME`` or ``~``)."""
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME", "") or Path.home())
        return cls(base / "data" / "music" / "mylists.json")


def format_mylist(entries: list[dict[str, Any]], *,
                  owner_name: str = "") -> str:
    """The list as numbered text — rows stay plain ASCII ``1. …``
    so the adapters can derive tappable buttons from them, like
    the pick-list rows."""
    if not entries:
        return ("your list is empty — reply /save to any song "
                "message to add it here.")
    head = f"🎵 {owner_name + '’s ' if owner_name else 'your '}list " \
           f"({len(entries)} track{'s' if len(entries) != 1 else ''}):"
    lines = [head]
    for i, entry in enumerate(entries, 1):
        t = entry.get("track") or {}
        title = str(t.get("title") or "untitled").strip()
        artist = str(t.get("artist") or "").strip()
        dur = float(t.get("duration_s") or 0)
        when = ""
        if dur > 0:
            mins, secs = divmod(int(dur), 60)
            when = f" ({mins}:{secs:02d})"
        src = str(t.get("source") or "")
        who = f" — {artist}" if artist else ""
        tag = f" [{src}]" if src else ""
        lines.append(f"{i}. {title}{who}{when}{tag}")
    return "\n".join(lines)


class ShuffleDeck:
    """A real shuffle: no repeats until the list is exhausted.

    The deck is the user's list order shuffled once and popped one
    track at a time, persisted per user (``data/music/
    mylist_shuffle.json``) so a restart does not reshuffle
    mid-list.  When the deck runs out it reshuffles — skipping the
    keys the "heard it" memory says just played, so a fresh deck
    does not open with the song that just closed the last one.
    Never raises.
    """

    def __init__(self, store_path: str | os.PathLike[str]) -> None:
        self.path = Path(store_path)
        self._lock = threading.Lock()
        self._decks: dict[str, list[str]] = {}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._decks = {
                    str(k): [str(x) for x in v if isinstance(x, str)]
                    for k, v in data.items() if isinstance(v, list)}
        except Exception:
            self._decks = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._decks, indent=2,
                                      ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            pass

    @staticmethod
    def _key_of(entry: dict[str, Any]) -> str:
        t = entry.get("track") or {}
        return track_key(str(t.get("title", "")),
                         str(t.get("artist", "")))

    def next_track(self, user_key: str,
                   entries: list[dict[str, Any]], *,
                   heard_keys: list[str] | None = None,
                   rng: random.Random | None = None
                   ) -> dict[str, Any] | None:
        """The next entry in the user's shuffle, or None when the
        list is empty.  ``heard_keys`` is the "heard it" memory —
        keys just played, skipped when a fresh deck is built."""
        if not user_key or not entries:
            return None
        rng = rng or random.Random()
        with self._lock:
            keys = [self._key_of(e) for e in entries]
            by_key = {k: e for k, e in zip(keys, entries)}
            deck = [k for k in self._decks.get(str(user_key), [])
                    if k in by_key]
            if not deck:
                heard = {str(k) for k in (heard_keys or [])}
                fresh = [k for k in keys if k not in heard]
                if not fresh:
                    fresh = list(keys)
                rng.shuffle(fresh)
                deck = fresh
            nxt = deck.pop(0)
            self._decks[str(user_key)] = deck
            self._save()
            return by_key.get(nxt)

    def remaining(self, user_key: str) -> int:
        with self._lock:
            return len(self._decks.get(str(user_key) or "", []))

    def reset(self, user_key: str) -> None:
        with self._lock:
            self._decks.pop(str(user_key), None)
            self._save()

    @classmethod
    def default(cls, home: str | os.PathLike[str] | None = None
                ) -> "ShuffleDeck":
        """The deck store for a home dir (``$NM_HOME`` or ``~``)."""
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME", "") or Path.home())
        return cls(base / "data" / "music" / "mylist_shuffle.json")


def preview_for(track: Any, *, downloader: Any = None,
                seconds: int = PREVIEW_SECONDS) -> dict[str, Any]:
    """The preview for ``track`` — hear it before saving it.

    A preview clip where the source offers one (the track's
    ``preview_url`` — Deezer / iTunes / Spotify 30s preview) wins:
    no download needed.  Otherwise the first ``seconds`` of the
    matched audio — the file when the track is already downloaded,
    or fetched through ``downloader`` (a ``MusicDownloader``) and
    trimmed with ffmpeg when one is available.  Returns
    ``{"ok", "kind", "url"|"path", "reason"}`` — ``kind`` is
    ``"preview_url"`` or ``"clip"``.  Never raises.
    """
    try:
        if isinstance(track, Track):
            data = track.to_dict()
        elif isinstance(track, dict):
            data = dict(track)
        else:
            data = {"title": str(getattr(track, "title", "") or ""),
                    "artist": str(getattr(track, "artist", "") or ""),
                    "preview_url": str(
                        getattr(track, "preview_url", "") or ""),
                    "path": str(getattr(track, "path", "") or "")}
        preview_url = str(data.get("preview_url") or "")
        if preview_url:
            return {"ok": True, "kind": "preview_url",
                    "url": preview_url, "path": "", "reason": ""}
        path = str(data.get("path") or "")
        if not path and downloader is not None:
            try:
                res = downloader.download_track(Track.from_dict(data))
                if res is not None and getattr(res, "ok", False):
                    path = str(getattr(res, "path", "") or "")
            except Exception:
                path = ""
        if path and os.path.isfile(path):
            clip = _trim_clip(path, seconds=seconds)
            if clip:
                return {"ok": True, "kind": "clip", "url": "",
                        "path": clip, "reason": ""}
            return {"ok": True, "kind": "clip", "url": "",
                    "path": path,
                    "reason": "full file — no ffmpeg to trim a clip"}
        return {"ok": False, "kind": "", "url": "", "path": "",
                "reason": "no preview for this track — no source "
                          "preview and no audio file to clip from"}
    except Exception as exc:  # noqa: BLE001 - preview never breaks save
        return {"ok": False, "kind": "", "url": "", "path": "",
                "reason": f"preview failed: {exc}"}


def _trim_clip(path: str, *, seconds: int = PREVIEW_SECONDS
               ) -> str:
    """First ``seconds`` of ``path`` via ffmpeg, or "" when ffmpeg
    is missing / the trim fails.  The clip sits next to the source
    as ``{stem}-preview.{ext}`` and is reused on a second ask."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return ""
    src = Path(path)
    dest = src.with_name(f"{src.stem}-preview{src.suffix}")
    if dest.is_file():
        return str(dest)
    try:
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(src),
             "-t", str(max(1, int(seconds))), "-c", "copy",
             str(dest)],
            capture_output=True, timeout=120)
        if proc.returncode == 0 and dest.is_file():
            return str(dest)
        # Stream copy fails on some containers — re-encode once.
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(src),
             "-t", str(max(1, int(seconds))), str(dest)],
            capture_output=True, timeout=180)
        if proc.returncode == 0 and dest.is_file():
            return str(dest)
    except Exception:
        pass
    try:
        if dest.is_file():
            dest.unlink()
    except Exception:
        pass
    return ""


class TrackMessageRegistry:
    """Which track a bot-sent message was: the reply-to resolver.

    When the bot sends a track (played song, search result, list
    entry), the chat handler registers ``(chat_key, message_id) →
    track`` here.  A reply command (``/save``, ``/mylist add``,
    ``/mylist remove``, ``/mylist preview``, ``/mylist similar``)
    looks the replied-to message up and gets the full track
    identity — artist + title + source + match evidence — without
    re-deriving anything from chat history.  In-memory, like the
    version-button records (a restart forgets it; the reply then
    says so honestly and names the button alternative).  Never
    raises.
    """

    _by_key: dict[tuple[str, str], tuple[dict[str, Any], float]] = {}
    _lock = threading.Lock()

    @classmethod
    def register(cls, chat_key: str, message_id: str,
                 track: Any, *, ttl: float = TRACK_MESSAGE_TTL) -> None:
        if not chat_key or not message_id or track is None:
            return
        try:
            if isinstance(track, Track):
                data = track.to_dict()
            elif isinstance(track, dict):
                data = dict(track)
            else:
                data = {"title": str(getattr(track, "title", "") or ""),
                        "artist": str(getattr(track, "artist", "") or "")}
            with cls._lock:
                cls._by_key[(str(chat_key), str(message_id))] = (
                    data, time.time() + ttl)
                cls._prune_locked()
        except Exception:
            pass

    @classmethod
    def lookup(cls, chat_key: str,
               message_id: str) -> dict[str, Any] | None:
        if not chat_key or not message_id:
            return None
        try:
            with cls._lock:
                cls._prune_locked()
                hit = cls._by_key.get((str(chat_key), str(message_id)))
                if hit is None:
                    return None
                data, _exp = hit
                return dict(data)
        except Exception:
            return None

    @classmethod
    def _prune_locked(cls) -> None:
        now = time.time()
        dead = [k for k, (_d, exp) in cls._by_key.items()
                if exp <= now]
        for k in dead:
            cls._by_key.pop(k, None)
