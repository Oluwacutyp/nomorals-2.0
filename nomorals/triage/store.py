"""Durable triage store (autocraft port).

One JSON file under ``<home>/triage/triage.json`` — the same shape
as the ticket relay's store: atomic save (tmp + replace), one row
per mirrored item keyed ``owner/repo#number``, tracked repos,
duplicate groups, decisions and a write audit. The write audit is
the exactly-once half of autocraft's Act: every GitHub write is
recorded right after it happens, so a crash or retry never repeats
a comment or a close.

Department-grade state (wave 6): thread-safe for the parallel
pipeline lanes (one RLock per store; different stores never wait
on each other), schema-versioned with migration (v1 files gain
``schema_version`` on load), and corrupt-file recovery — a file
that will not parse is preserved as a ``.corrupt-<ts>`` backup and
flagged via ``recovered_from_corruption`` instead of silently
blanking the mirror, decisions and write audit.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["SCHEMA_VERSION", "triage_path", "item_key", "text_hash",
           "TriageStore"]

#: Store schema version. v1 = pre-wave-6 files (no version key);
#: migration is additive and happens on load.
SCHEMA_VERSION = 2


def _store_locked(fn):
    """Serialise store access across pipeline lanes."""
    import functools

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)

    return wrapper


def triage_path(settings: Any = None) -> Path:
    """The triage store path, honoring the runtime settings home."""
    if settings is not None:
        home = getattr(settings, "home_path", None)
        # Blank home never means the working directory.
        if home is not None and str(home).strip():
            return Path(str(home).strip()).expanduser() / "triage" / "triage.json"
    env_home = (os.environ.get("NM_HOME") or "").strip() or \
        (os.environ.get("NOMORALS_HOME") or "").strip()
    base = Path(env_home).expanduser() if env_home else \
        Path.home() / ".nomorals"
    return base / "triage" / "triage.json"


def item_key(repo: str, number: int) -> str:
    return f"{repo}#{int(number)}"


def text_hash(title: str, body: str) -> str:
    return hashlib.sha256(
        f"{title or ''}\n{body or ''}".encode()).hexdigest()


def _blank() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "repos": [],
        "items": {},
        "groups": [],
        "candidates": [],
        "decisions": [],
        "writes": [],
        "ruled_out": [],
        "next_decision": 1,
    }


class TriageStore:
    """A JSON-backed mirror + triage state for tracked repos."""

    def __init__(self, path: Path | str) -> None:
        self._lock = threading.RLock()
        self.path = Path(path)
        self.data: dict[str, Any] = _blank()
        self.recovered_from_corruption = False
        self.corrupt_backup: str | None = None
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text())
                if not isinstance(loaded, dict):
                    raise ValueError("triage store is not a JSON object")
                # Wrong-shaped fields are corruption, not data:
                # a bare-string repos would char-split on read.
                if not (isinstance(loaded.get("repos", []), list)
                        and all(isinstance(r, str)
                                for r in loaded.get("repos", []))
                        and isinstance(loaded.get("items", {}), dict)
                        and all(isinstance(loaded.get(k, []), list)
                                for k in ("groups", "candidates",
                                          "decisions", "writes",
                                          "ruled_out"))
                        and not isinstance(
                            loaded.get("next_decision", 1), bool)
                        and isinstance(
                            loaded.get("next_decision", 1), int)):
                    raise ValueError("triage store shape is damaged")
            except (ValueError, OSError):
                # Recovery: preserve the corrupt bytes for forensics,
                # flag it, start from a blank schema — never a
                # silent blank that looks like an empty backlog.
                self.recovered_from_corruption = True
                try:
                    backup = self.path.with_name(
                        f"{self.path.name}.corrupt-{int(time.time())}")
                    self.path.replace(backup)
                    self.corrupt_backup = str(backup)
                except OSError:
                    self.corrupt_backup = None
                loaded = {}
            merged = _blank()
            merged.update(loaded)
            # Migration: pre-versioning files gain the current
            # schema_version; unknown future keys are preserved.
            if isinstance(merged.get("schema_version"), bool) or \
                    not isinstance(merged.get("schema_version"), int):
                merged["schema_version"] = SCHEMA_VERSION
            self.data = merged

    @property
    def schema_version(self) -> int:
        """The loaded store schema version (migration target)."""
        try:
            return int(self.data.get("schema_version")
                       or SCHEMA_VERSION)
        except (TypeError, ValueError):
            return SCHEMA_VERSION

    def status(self) -> dict[str, Any]:
        """Store status for the department doctor/metrics surface."""
        with self._lock:
            return {"path": str(self.path),
                    "schema_version": self.schema_version,
                    "recovered_from_corruption":
                        self.recovered_from_corruption,
                    "corrupt_backup": self.corrupt_backup,
                    "repos": len(self.data.get("repos", [])),
                    "items": len(self.data.get("items", {})),
                    "decisions": len(self.data.get("decisions", [])),
                    "writes": len(self.data.get("writes", []))}

    @_store_locked
    def save(self) -> None:
        """Atomic save (tmp + replace) under the store lock."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f"{self.path.name}.tmp-{threading.get_ident()}")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True))
        tmp.replace(self.path)

    # ── repos ──────────────────────────────────────────────────────
    @_store_locked
    def track(self, repo: str) -> bool:
        repo = (repo or "").strip()
        if not repo or repo in self.data["repos"]:
            return False
        self.data["repos"].append(repo)
        self.save()
        return True

    @_store_locked
    def untrack(self, repo: str) -> bool:
        if repo not in self.data["repos"]:
            return False
        self.data["repos"].remove(repo)
        self.save()
        return True

    @_store_locked
    def tracked(self) -> list[str]:
        return list(self.data["repos"])

    # ── items ──────────────────────────────────────────────────────
    @_store_locked
    def upsert_item(self, item: dict[str, Any]) -> str:
        """Insert or refresh a mirrored item.

        Returns ``new`` / ``updated`` / ``unchanged`` — a changed
        title/body (``text_hash``) is what re-opens classification.
        """
        key = item_key(str(item.get("repo", "")),
                       int(item.get("number", 0)))
        row = dict(item)
        row["key"] = key
        row["text_hash"] = text_hash(str(item.get("title", "")),
                                     str(item.get("body", "")))
        old = self.data["items"].get(key)
        if old is None:
            self.data["items"][key] = row
            self.save()
            return "new"
        if old.get("text_hash") != row["text_hash"]:
            merged = dict(old)
            merged.update(row)
            self.data["items"][key] = merged
            self.save()
            return "updated"
        merged = dict(old)
        for field in ("state", "labels", "comments", "reactions",
                      "author_association", "updated_at"):
            if field in row:
                merged[field] = row[field]
        self.data["items"][key] = merged
        self.save()
        return "unchanged"

    @_store_locked
    def get_item(self, key: str) -> dict[str, Any] | None:
        row = self.data["items"].get(key)
        return dict(row) if row is not None else None

    @_store_locked
    def items_for(self, repo: str, *,
                  state: str | None = None) -> list[dict[str, Any]]:
        out = [dict(row) for row in self.data["items"].values()
               if row.get("repo") == repo
               and (state is None or row.get("state") == state)]
        out.sort(key=lambda row: int(row.get("number", 0)))
        return out

    @_store_locked
    def set_classification(self, key: str,
                           classification: dict[str, Any]) -> None:
        row = self.data["items"].get(key)
        if row is None:
            return
        row.update({
            "type": classification.get("type"),
            "type_source": classification.get("source"),
            "type_confidence": classification.get("confidence"),
            "security": classification.get("security"),
            "needs_decision": classification.get("needs_decision"),
            "priority": classification.get("priority"),
            "reach": classification.get("reach"),
            "work_rank": classification.get("work_rank"),
        })
        self.save()

    # ── duplicate candidates + groups ──────────────────────────────
    @_store_locked
    def record_candidates(
            self, pairs: list[dict[str, Any]]) -> None:
        for pair in pairs:
            self.data["candidates"].append(dict(pair))
        self.save()

    @_store_locked
    def candidates(self, *, status: str | None = None
                   ) -> list[dict[str, Any]]:
        out = [dict(c) for c in self.data["candidates"]]
        if status is not None:
            out = [c for c in out if c.get("status") == status]
        return out

    @_store_locked
    def add_group(self, group: dict[str, Any]) -> dict[str, Any]:
        row = dict(group)
        self.data["groups"].append(row)
        self.save()
        return row

    @_store_locked
    def groups(self) -> list[dict[str, Any]]:
        return [dict(g) for g in self.data["groups"]]

    @_store_locked
    def ruled_out_pairs(self) -> frozenset[tuple[str, str]]:
        return frozenset(
            tuple(p) for p in self.data.get("ruled_out", []))

    @_store_locked
    def rule_out(self, key_a: str, key_b: str) -> None:
        pair = [key_a, key_b]
        if pair not in self.data["ruled_out"]:
            self.data["ruled_out"].append(pair)
            self.save()

    # ── decisions ──────────────────────────────────────────────────
    @_store_locked
    def add_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        row = dict(decision)
        number = int(self.data.get("next_decision", 1))
        row.setdefault("id", f"dec-{number:04d}")
        self.data["next_decision"] = number + 1
        row.setdefault("status", "open")
        # Timestamped so the department stale-decision audit can
        # tell silence-past-its-life (stale=failure) from fresh.
        row.setdefault("created_at", time.time())
        self.data["decisions"].append(row)
        self.save()
        return dict(row)

    @_store_locked
    def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        for row in self.data["decisions"]:
            if row.get("id") == decision_id:
                return dict(row)
        return None

    @_store_locked
    def decisions(self, *, status: str | None = None,
                  repo: str | None = None) -> list[dict[str, Any]]:
        out = [dict(d) for d in self.data["decisions"]]
        if status is not None:
            out = [d for d in out if d.get("status") == status]
        if repo is not None:
            out = [d for d in out
                   if d.get("repo") == repo
                   or any(str(m).startswith(repo + "#")
                          for m in d.get("members", []))]
        return out

    @_store_locked
    def update_decision(self, decision_id: str,
                        **fields: Any) -> dict[str, Any] | None:
        for row in self.data["decisions"]:
            if row.get("id") == decision_id:
                row.update(fields)
                self.save()
                return dict(row)
        return None

    # ── write audit ────────────────────────────────────────────────
    @_store_locked
    def record_write(self, entry: dict[str, Any]) -> None:
        self.data["writes"].append(dict(entry))
        self.save()

    @_store_locked
    def already_written(self, key: str) -> bool:
        return any(w.get("key") == key for w in self.data["writes"])
