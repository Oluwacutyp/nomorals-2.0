"""Session recording / replay for console sessions.

Records every console event (command, output, mission action, alert, …)
as an ordered, JSON-serializable entry so a session can be saved to
disk and replayed later — for debugging, demos, and audit.

Events are plain dicts: ``{seq, ts, kind, payload}``. ``seq`` is a
per-recorder monotonic counter assigned at record time, so replay order
is exactly record order even if two events share a timestamp.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator


class SessionRecorder:
    """Append-only event log with ordered replay + JSON persistence."""

    def __init__(self, *, clock: Callable[[], float] | None = None,
                 max_events: int | None = None) -> None:
        """``max_events`` bounds retained history (owner override
        ``NM_CONSOLE_RECORDING_MAX``, 0 = unlimited); oldest events
        age out and the drop is counted, never silent."""
        self._clock = clock or time.time
        self._events: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self._seq = 0
        self._dropped = 0
        if max_events is None:
            raw = (os.environ.get("NM_CONSOLE_RECORDING_MAX")
                   or "").strip()
            try:
                max_events = int(raw) if raw else 10000
            except ValueError:
                max_events = 10000
        self._max_events = int(max_events)

    # ── record ──

    def record_event(self, kind: str, payload: Any = None,
                     *, ts: float | None = None) -> dict[str, Any]:
        """Append one event; returns the stored entry (with seq/ts)."""
        with self._lock:
            entry = {
                "seq": self._seq,
                "ts": self._clock() if ts is None else float(ts),
                "kind": str(kind),
                "payload": payload,
            }
            self._seq += 1
            self._events.append(entry)
            if self._max_events > 0:
                while len(self._events) > self._max_events:
                    self._events.pop(0)
                    self._dropped += 1
            return dict(entry)

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)

    # ── replay ──

    def replay(self, *, from_seq: int = 0,
               kind: str | None = None) -> Iterator[dict[str, Any]]:
        """Yield stored events in record order (copies, never live refs)."""
        with self._lock:
            snapshot = list(self._events)
        for entry in snapshot:
            if entry["seq"] < from_seq:
                continue
            if kind is not None and entry["kind"] != kind:
                continue
            yield dict(entry)

    def events(self, *, kind: str | None = None) -> list[dict[str, Any]]:
        """All retained events in record order (copies)."""
        return list(self.replay(kind=kind))

    def stats(self) -> dict[str, Any]:
        """Recorder posture: retained/dropped/next seq/bound."""
        with self._lock:
            return {"retained": len(self._events),
                    "dropped": self._dropped,
                    "next_seq": self._seq,
                    "max_events": self._max_events}

    def clear(self) -> None:
        """Drop retained events and restart sequencing."""
        with self._lock:
            self._events.clear()
            self._seq = 0
            self._dropped = 0

    # ── persistence ──

    def dumps(self) -> str:
        """Retained events as JSON (the save/load shape)."""
        with self._lock:
            return json.dumps(self._events, default=str)

    def loads(self, data: str) -> None:
        """Replace contents with events decoded from ``dumps()`` output."""
        rows = json.loads(data)
        if not isinstance(rows, list):
            raise ValueError("recording JSON must be a list of events")
        with self._lock:
            self._events = [dict(r) for r in rows]
            self._seq = max((int(r.get("seq", 0)) for r in rows), default=-1) + 1

    def save(self, path: str | Path) -> Path:
        """Persist atomically (tmp + fsync + replace): a crash
        mid-save never leaves a torn recording."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(
            f".{target.name}.{uuid.uuid4().hex[:12]}.tmp")
        try:
            with tmp.open("w", encoding="utf-8") as fh:
                fh.write(self.dumps())
                fh.flush()
                os.fsync(fh.fileno())
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
        return target

    @classmethod
    def load(cls, path: str | Path, *,
             clock: Callable[[], float] | None = None) -> "SessionRecorder":
        """Load a saved recording (replay-ready)."""
        rec = cls(clock=clock)
        rec.loads(Path(path).read_text(encoding="utf-8"))
        return rec


__all__ = ["SessionRecorder"]
