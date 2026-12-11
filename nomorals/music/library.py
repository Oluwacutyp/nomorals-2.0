"""The downloads registry — what the music system has fetched, where
it lives, and how it got there.

A small JSON store under the home dir (``data/music/downloads.json``):
no migration, no schema to brick, human-readable when something goes
wrong.  One record per downloaded track: the track identity, the file,
the source it was matched from, the match score, and the receipt
(when, with what, what was tagged).  Unbounded by default — the
standing no-caps rule; ``max_entries`` is a user-configurable trim,
off unless set.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .track import Track, track_key

__all__ = ["DownloadStore", "DownloadRecord"]


class DownloadRecord:
    """One downloaded track's receipt."""

    def __init__(self, track: Track, path: str, *,
                 matched_from: str = "", match_score: float = 0.0,
                 match_source: str = "", tagged: bool = False,
                 art: bool = False, downloaded_at: float = 0.0) -> None:
        self.track = track
        self.path = path
        self.matched_from = matched_from
        self.match_score = match_score
        self.match_source = match_source
        self.tagged = tagged
        self.art = art
        self.downloaded_at = downloaded_at or time.time()

    def to_dict(self) -> dict[str, Any]:
        data = self.track.to_dict()
        data.update({
            "path": self.path, "matched_from": self.matched_from,
            "match_score": self.match_score,
            "match_source": self.match_source, "tagged": self.tagged,
            "art": self.art, "downloaded_at": self.downloaded_at,
        })
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DownloadRecord":
        track = Track.from_dict(data)
        return cls(
            track, str(data.get("path", "")),
            matched_from=str(data.get("matched_from", "")),
            match_score=float(data.get("match_score", 0.0) or 0.0),
            match_source=str(data.get("match_source", "")),
            tagged=bool(data.get("tagged", False)),
            art=bool(data.get("art", False)),
            downloaded_at=float(data.get("downloaded_at", 0.0) or 0.0))


class DownloadStore:
    """JSON-backed registry of downloaded tracks (thread-safe)."""

    def __init__(self, store_path: str | os.PathLike[str],
                 *, max_entries: int | None = None) -> None:
        self.path = Path(store_path)
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._records: list[DownloadRecord] = []
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._records = [DownloadRecord.from_dict(row)
                             for row in data if isinstance(row, dict)]
        except Exception:
            self._records = []

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                [r.to_dict() for r in self._records],
                indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            pass

    def add(self, record: DownloadRecord) -> None:
        """Record a download (replaces any earlier record for the file)."""
        with self._lock:
            self._records = [r for r in self._records
                             if r.path != record.path]
            self._records.append(record)
            if (self.max_entries is not None
                    and len(self._records) > self.max_entries):
                self._records = self._records[-self.max_entries:]
            self._save()

    def remove(self, path: str) -> bool:
        with self._lock:
            before = len(self._records)
            self._records = [r for r in self._records if r.path != path]
            if len(self._records) != before:
                self._save()
                return True
            return False

    def all(self) -> list[DownloadRecord]:
        with self._lock:
            return list(self._records)

    def find(self, title: str, artist: str = "") -> list[DownloadRecord]:
        """Downloads whose track matches ``title``/``artist``."""
        key = track_key(title, artist)
        with self._lock:
            return [r for r in self._records if r.track.key == key
                    or (not artist and r.track.title.lower()
                        == title.lower())]

    def by_path(self, path: str) -> DownloadRecord | None:
        with self._lock:
            for r in self._records:
                if r.path == path:
                    return r
        return None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = len(self._records)
            tagged = sum(1 for r in self._records if r.tagged)
            by_source: dict[str, int] = {}
            for r in self._records:
                by_source[r.track.source] = \
                    by_source.get(r.track.source, 0) + 1
        return {"downloads": total, "tagged": tagged,
                "by_source": by_source}

    @classmethod
    def default(cls, home: str | os.PathLike[str] | None = None,
                *, max_entries: int | None = None) -> "DownloadStore":
        """The store for a home dir (``$NM_HOME`` or ``~``)."""
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME", "") or Path.home())
        return cls(base / "data" / "music" / "downloads.json",
                   max_entries=max_entries)
