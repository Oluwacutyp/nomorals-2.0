"""CharacterStore: JSON persistence for character agents.

Wave-10 corporation fixes:
- Filename derivation used to sanitise + truncate ids at 32 chars,
  so distinct ids (``x*40+AAAA`` vs ``x*40+BBBB``, or ids differing
  only in punctuation) collided onto one file and silently
  overwrote each other. Paths are now hash-suffixed and collision-
  proof; reads fall back to the legacy path so existing banks load.
- ``all()`` held the store lock for the whole serial load, blocking
  saves/deletes behind a full bank scan. Loading now runs parallel
  on lanes outside the lock, order preserved, corrupt files
  isolated and reported via :meth:`CharacterStore.corrupt_files`.
- ``import_all`` reloaded the whole bank per row (O(n^2)) and
  counted rows created/overwritten before the save that could
  fail. It now indexes names once and counts only landed saves,
  with an honest ``failed`` count.
- Saves write a unique tmp file per writer, so two store instances
  on one directory cannot tear each other's writes.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from ..core.paths import nm_home
from .character import Character
from .failures import record_failure

__all__ = ["CharacterStore", "default_character_dir"]


def default_character_dir() -> Path:
    """Default bank directory (``NOMORALS_DATA_DIR`` or NM home)."""
    base = os.environ.get("NOMORALS_DATA_DIR") or str(nm_home())
    return Path(base) / "characters"


class CharacterStore:
    """Durable character bank: one JSON file per character."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.dir = Path(data_dir or default_character_dir())
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._learn_store: Any | None = None
        self._corrupt: list[str] = []

    def _attach_learn(self, char: Character) -> Character:
        """Bind the learn handle so every store-loaded character
        journals its lines in every runtime path. Lazy: creating the
        handle performs no I/O (the journal loads on first use), and
        one LearnStore is shared per CharacterStore so handles share
        the journal cache. Never raises into load paths."""
        try:
            from .learn import LearnStore, attach
            if self._learn_store is None:
                self._learn_store = LearnStore(self.dir)
            attach(char, store=self._learn_store)
        except Exception as e:
            record_failure("store.attach_learn", e)
        return char

    def _legacy_path(self, char_id: str) -> Path:
        safe = "".join(c for c in char_id if c.isalnum() or c in "-_")[:32]
        return self.dir / f"{safe}.json"

    def _path(self, char_id: str) -> Path:
        """Collision-proof path: readable prefix + id hash suffix.

        Two ids that sanitise/truncate to the same legacy name now
        land in different files; an empty/punctuation-only id still
        gets a real filename instead of ``.json``.
        """
        raw = str(char_id or "")
        safe = "".join(c for c in raw if c.isalnum() or c in "-_")[:24]
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return self.dir / f"{safe or 'char'}-{digest}.json"

    def _existing_path(self, char_id: str) -> Path | None:
        """New path if present, else the legacy path (old banks)."""
        path = self._path(char_id)
        if path.exists():
            return path
        legacy = self._legacy_path(char_id)
        return legacy if legacy.exists() else None

    def save(self, char: Character) -> None:
        """Atomically persist one character (unique tmp per writer)."""
        payload = json.dumps(char.to_dict(), indent=1)
        target = self._path(char.id)
        with self._lock:
            tmp = target.with_name(
                f".{target.name}.{os.getpid()}."
                f"{threading.get_ident()}.tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(target)
            # A legacy file for the same id would shadow nothing now
            # (new path wins on read), but remove it so the bank
            # never carries two copies of one character.
            legacy = self._legacy_path(char.id)
            if legacy != target and legacy.exists():
                try:
                    # Only remove if it really is this character.
                    old = json.loads(legacy.read_text("utf-8"))
                    if isinstance(old, dict) and old.get("id") == char.id:
                        legacy.unlink()
                except Exception as e:  # noqa: BLE001 - best effort
                    record_failure("store.save:legacy_cleanup", e)

    def _load_file(self, path: Path) -> Character | None:
        try:
            return self._attach_learn(
                Character.from_dict(json.loads(path.read_text("utf-8"))))
        except Exception as e:
            record_failure("store.load_file", e)
            with self._lock:
                if path.name not in self._corrupt:
                    self._corrupt.append(path.name)
            return None

    def corrupt_files(self) -> list[str]:
        """Bank files that failed to load (quarantine candidates)."""
        with self._lock:
            return list(self._corrupt)

    def get(self, char_id: str) -> Character | None:
        """Load one character by id (legacy-path fallback included)."""
        path = self._existing_path(char_id)
        if path is None:
            return None
        return self._load_file(path)

    def get_by_name(self, name: str) -> Character | None:
        """Load one character by exact name (case-insensitive)."""
        low = (name or "").strip().lower()
        for c in self.all():
            if c.name.lower() == low:
                return c
        return None

    def all(self) -> list[Character]:
        """Whole bank, filename order, loaded in parallel.

        The lock is held only to snapshot the file list; parsing
        runs on lanes so saves/deletes never queue behind a scan.
        Corrupt files are skipped, recorded, and listed by
        :meth:`corrupt_files` — never silently vanished.
        """
        with self._lock:
            paths = [p for p in sorted(self.dir.glob("*.json"))
                     if not p.name.startswith("_")]
        if len(paths) <= 4:
            loaded = [self._load_file(p) for p in paths]
        else:
            from ..core.lanes import PriorityLaneExecutor
            workers = min(16, max(4, len(paths)))
            with PriorityLaneExecutor(
                    workers=workers,
                    interactive_reserve=1,
                    aging_s=5.0,
                    thread_name_prefix="nm-characters-store",
                    work_kind="io") as pool:  # file read + parse waits
                futures = [pool.submit(self._load_file, p, key=p.name)
                           for p in paths]
                loaded = [f.result() for f in futures]
        # Dedupe by id: a legacy + new copy of one character (crash
        # between save and cleanup) must not double-cast. New-path
        # files sort after legacy names only sometimes, so prefer
        # the hash-suffixed path explicitly.
        by_id: dict[str, Character] = {}
        order: list[str] = []
        for path, char in zip(paths, loaded):
            if char is None:
                continue
            if char.id not in by_id:
                by_id[char.id] = char
                order.append(char.id)
            elif path == self._path(char.id):
                by_id[char.id] = char
        return [by_id[cid] for cid in order]

    def delete(self, char_id: str) -> bool:
        """Delete a character (both new and legacy files)."""
        removed = False
        with self._lock:
            for path in {self._path(char_id),
                         self._legacy_path(char_id)}:
                if path.exists():
                    # Legacy name may belong to a colliding id: only
                    # unlink it if it really holds this character.
                    if path == self._legacy_path(char_id) \
                            and path != self._path(char_id):
                        try:
                            old = json.loads(path.read_text("utf-8"))
                            if not (isinstance(old, dict)
                                    and old.get("id") == char_id):
                                continue
                        except Exception:  # noqa: BLE001 - corrupt
                            continue
                    path.unlink()
                    removed = True
        return removed

    def find(self, *, role: str = "", trait: str = "",
             skill: str = "", min_value: float = 0.5,
             name_contains: str = "") -> list[Character]:
        """Query the bank without loading everything into the caller:
        by role, by trait/skill strength, or by name fragment."""
        out = []
        for c in self.all():
            if role and role not in (c.roles or []):
                continue
            if trait and float(c.persona.get(trait, 0.0)) < min_value:
                continue
            if skill and float(c.skills.get(skill, 0.0)) < min_value:
                continue
            if name_contains and name_contains.lower() not in c.name.lower():
                continue
            out.append(c)
        return out

    def export_all(self) -> list[dict[str, Any]]:
        """Whole bank as plain dicts — for backups, migration, inspection."""
        return [c.to_dict() for c in self.all()]

    def import_all(self, dicts: list[dict[str, Any]],
                   overwrite: bool = False) -> dict[str, int]:
        """Restore from export_all(). Skips existing names unless
        ``overwrite``. Returns honest counts: a row counts only
        after its save lands; parse/save failures count ``failed``.

        Names are indexed once (the old version reloaded the whole
        bank for every row — O(n^2) on a real restore).
        """
        stats = {"created": 0, "skipped": 0, "overwritten": 0,
                 "failed": 0}
        by_name = {c.name.lower(): c for c in self.all()}
        for d in dicts or []:
            try:
                c = Character.from_dict(d)
            except Exception as e:
                record_failure("store.import_all:from_dict", e)
                stats["failed"] += 1
                continue
            existing = by_name.get(c.name.lower())
            if existing and not overwrite:
                stats["skipped"] += 1
                continue
            try:
                if existing and existing.id != c.id:
                    self.delete(existing.id)
                self.save(c)
            except Exception as e:
                record_failure("store.import_all:save", e)
                stats["failed"] += 1
                continue
            stats["overwritten" if existing else "created"] += 1
            by_name[c.name.lower()] = c
        return stats
