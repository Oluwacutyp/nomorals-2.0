"""The label catalogue — every original the label has, kept and searchable.

The playback library catalogues FETCHED songs; composed songs used to
persist as flat ``*.mid`` files and per-song manifests with nothing
collecting them. The catalogue is the label's shelf: one JSON store
with every original, its state (draft / finished / shipped /
shelved), its scores, and where its audio and manifest live. A&R
reads it to pick the single; the chat list reads it to answer
"what has the label made?".

Writes are atomic (tmp + replace) so a crash mid-record never leaves
a torn store. The path resolves like the taste store: the context's
workspace ``.nomorals/label/catalogue.json`` when one is given, else
``~/.nomorals/label/catalogue.json``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = ["LabelCatalogue", "catalogue_path"]

STATES = ("draft", "finished", "shipped", "shelved")
_FILENAME = "catalogue.json"


def catalogue_path(context: Any = None) -> Path:
    """Where the catalogue lives. Never raises."""
    try:
        settings = getattr(context, "settings", None)
        root = (str(getattr(settings, "workspace_dir", "") or "")).strip()
        if root and os.path.isdir(root):
            return Path(root) / ".nomorals" / "label" / _FILENAME
    except Exception:  # noqa: BLE001
        pass
    return Path(os.path.expanduser("~")) / ".nomorals" / "label" / _FILENAME


class LabelCatalogue:
    """One JSON store of label originals. Upsert by id; search by
    text, style, state, tone."""

    def __init__(self, path: Any = "") -> None:
        self.path = Path(str(path)) if path else catalogue_path()

    # ── storage ──

    def _load(self) -> list[dict[str, Any]]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
            entries = raw.get("entries", []) if isinstance(raw, dict) else []
            return [e for e in entries if isinstance(e, dict)]
        except (OSError, ValueError):
            return []

    def _save(self, entries: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "entries": entries}, fh, indent=2,
                      ensure_ascii=False)
        os.replace(tmp, self.path)

    # ── entries ──

    def record(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Upsert one entry by id. A re-record updates, never
        duplicates. Returns the stored entry."""
        entry = dict(entry)
        entry_id = str(entry.get("id") or "").strip()
        if not entry_id:
            raise ValueError("catalogue entry needs an id")
        state = str(entry.get("state") or "draft")
        if state not in STATES:
            raise ValueError(f"unknown catalogue state {state!r} — {STATES}")
        now = datetime.now(
            timezone.utc  # noqa: UP017 — datetime.UTC needs the
            # datetime MODULE; this file imports the datetime CLASS,
            # where the UTC alias does not exist (AttributeError).
        ).isoformat(timespec="seconds")
        entries = self._load()
        for i, e in enumerate(entries):
            if str(e.get("id")) == entry_id:
                merged = dict(e)
                merged.update(entry)
                merged["updated_at"] = now
                entries[i] = merged
                self._save(entries)
                return merged
        entry["created_at"] = now
        entry["updated_at"] = now
        entries.append(entry)
        self._save(entries)
        return entry

    def get(self, entry_id: str) -> dict[str, Any] | None:
        for e in self._load():
            if str(e.get("id")) == str(entry_id):
                return e
        return None

    def list_all(self) -> list[dict[str, Any]]:
        return self._load()

    def search(self, text: str = "", *, style: str = "",
               state: str = "", tone: str = "", tag: str = "") -> list[dict[str, Any]]:
        """Substring over title / topic / style / genre tags, plus
        exact filters. Empty text matches everything (a list is a
        search with no query). ``tag`` matches one listener tag
        exactly (genre is tagged by feel — "emo Afro" finds the
        track the owner heard that way)."""
        q = (text or "").strip().lower()
        out = []
        for e in self._load():
            if style and (e.get("style") or "").lower() != style.lower():
                continue
            if state and (e.get("state") or "") != state:
                continue
            if tone and (e.get("tone") or "").lower() != tone.lower():
                continue
            if tag and tag.lower() not in [
                    str(t).lower() for t in (e.get("genre_tags") or [])]:
                continue
            if q:
                hay = " ".join(str(e.get(k, "") or "")
                               for k in ("title", "topic", "style")).lower()
                hay += " " + " ".join(
                    str(t) for t in (e.get("genre_tags") or [])).lower()
                if q not in hay:
                    continue
            out.append(e)
        return out

    def set_state(self, entry_id: str, state: str) -> dict[str, Any]:
        """Move an entry to a new state. Bad state → ValueError;
        unknown id → KeyError."""
        if state not in STATES:
            raise ValueError(f"unknown catalogue state {state!r} — {STATES}")
        entries = self._load()
        for i, e in enumerate(entries):
            if str(e.get("id")) == str(entry_id):
                e["state"] = state
                e["updated_at"] = datetime.now(
                    timezone.utc  # noqa: UP017 — see above: the UTC
                    # alias lives on the datetime module, not the
                    # class this file imports.
                ).isoformat(timespec="seconds")
                entries[i] = e
                self._save(entries)
                return e
        raise KeyError(f"no catalogue entry {entry_id!r}")

    def stats(self) -> dict[str, Any]:
        """Counts by state + totals — the shelf at a glance."""
        entries = self._load()
        by_state = {s: 0 for s in STATES}
        for e in entries:
            by_state[str(e.get("state") or "draft")] = (
                by_state.get(str(e.get("state") or "draft"), 0) + 1)
        return {"total": len(entries), "by_state": by_state,
                "singles": sum(1 for e in entries if e.get("single"))}
