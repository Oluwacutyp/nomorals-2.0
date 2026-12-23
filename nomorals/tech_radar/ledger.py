"""Durable append-only ledger for the tech radar.

Every scan, signal, evaluation, prototype, gate, proposal, assumption
flag and be-first attempt is an event.  The ledger is the memory that
makes dedupe survive restarts and makes "why did Devon adopt this?"
answerable months later.  JSONL on disk (fsync per append) or purely
in-memory when no path is given (tests, ephemeral runs).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator


class Ledger:
    def __init__(self, path: str | Path | None = None, *,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else None
        self._clock = clock
        self._lock = threading.Lock()
        self._events: list[dict[str, Any]] = []
        self._seq = 0
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                for line in self.path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # torn final write; earlier events stand
                    self._events.append(event)
                    self._seq = max(self._seq, int(event.get("seq", 0)))

    def append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            event = {"seq": self._seq, "ts": self._clock(),
                     "type": event_type, "payload": payload}
            self._events.append(event)
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event, default=str) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            return event

    def events(self, event_type: str | None = None) -> Iterator[dict[str, Any]]:
        for event in list(self._events):
            if event_type is None or event["type"] == event_type:
                yield event

    def seen_signal_keys(self) -> set[str]:
        keys: set[str] = set()
        for event in self.events("signal_seen"):
            key = event["payload"].get("dedupe_key")
            if key:
                keys.add(str(key))
        return keys

    def known_capabilities(self) -> set[str]:
        caps: set[str] = set()
        for event in self.events("signal_seen"):
            for cap in event["payload"].get("capabilities", ()):
                caps.add(str(cap).lower())
        return caps

    def __len__(self) -> int:
        return len(self._events)
