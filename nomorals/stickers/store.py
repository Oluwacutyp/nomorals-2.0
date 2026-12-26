"""Content-addressed blob store + sqlite metadata (multi-tenant).

Layout under the NM_HOME-style ``home`` dir param::

    <home>/stickers/blobs/<sha256[:2]>/<sha256>   raw bytes, once
    <home>/stickers/stickers.db                    metadata only

Same bytes saved by ten users = one blob, ten entries (hash dedupe).
Same bytes saved twice into one pack = the existing entry returned
with ``deduped=True``.  Quotas are explicit errors, never eviction.
Deleting the last entry referencing a blob removes the blob file.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .media import sniff
from .models import (Actor, MediaMeta, NotFoundError, PermissionDeniedError,
                     Principal, PrincipalKind, QuotaExceededError, Role,
                     SourceAnnotation, Sticker, StickerConfig, StickerError,
                     default_home, new_id, sha256_hex)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS stickers (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    pack TEXT NOT NULL,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    meta_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    saved_by TEXT NOT NULL,
    source_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(scope, pack, sha256)
);
CREATE INDEX IF NOT EXISTS idx_stickers_scope ON stickers(scope, pack);
CREATE INDEX IF NOT EXISTS idx_stickers_sha ON stickers(sha256);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    scope TEXT,
    actor TEXT,
    detail_json TEXT NOT NULL
);
"""

DEFAULT_PACK = "default"


def normalize_pack(name: str | None) -> str:
    if name is not None and not isinstance(name, str):
        raise StickerError("pack name must be a string")
    pack = (name or DEFAULT_PACK).strip().lower().replace(" ", "-")
    if not pack or len(pack) > 64 or any(
            c in pack for c in "\x00/\\") or ".." in pack:
        raise StickerError("invalid pack name")
    return pack


def normalize_tags(tags: Iterable[str] | None) -> tuple[str, ...]:
    if tags is not None and (isinstance(tags, (str, bytes))
            or not isinstance(tags, Iterable)):
        raise StickerError("tags must be a list of strings")
    out: list[str] = []
    for tag in tags or ():
        if not isinstance(tag, str):
            raise StickerError("tags must be a list of strings")
        clean = tag.strip().lower().lstrip("#")
        if clean and clean not in out:
            out.append(clean)
    return tuple(out[:32])


class AuditLog:
    """Append-only audit trail (sqlite table, shared with the store)."""

    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock) -> None:
        self._conn, self._lock = conn, lock

    def record(self, event: str, *, scope: str | None = None,
               actor: str | None = None, **detail: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit(ts, event, scope, actor, detail_json)"
                " VALUES (?,?,?,?,?)",
                (time.time(), event, scope, actor,
                 json.dumps(detail, default=str)))
            self._conn.commit()

    def entries(self, *, event: str | None = None,
                limit: int = 200) -> list[dict[str, Any]]:
        if event is not None and not isinstance(event, str):
            raise StickerError("audit event must be a string")
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise StickerError("audit limit must be a positive integer")
        with self._lock:
            if event:
                rows = self._conn.execute(
                    "SELECT ts,event,scope,actor,detail_json FROM audit"
                    " WHERE event=? ORDER BY seq DESC LIMIT ?",
                    (event, limit)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT ts,event,scope,actor,detail_json FROM audit"
                    " ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [{"ts": r[0], "event": r[1], "scope": r[2], "actor": r[3],
                 "detail": json.loads(r[4])} for r in reversed(rows)]


class StickerStore:
    """Multi-tenant sticker collections over a CAS blob store."""

    def __init__(self, home: Path | str | None = None,
                 config: StickerConfig | None = None) -> None:
        self.home = Path(home) if home is not None else default_home()
        self.root = self.home / "stickers"
        self.blob_dir = self.root / "blobs"
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self.config = config or StickerConfig()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.root / "stickers.db"),
                                     check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self.audit = AuditLog(self._conn, self._lock)

    # -- blobs ------------------------------------------------------
    def blob_path(self, sha256: str) -> Path:
        if not isinstance(sha256, str) or len(sha256) != 64 or any(
                c not in "0123456789abcdef" for c in sha256):
            raise StickerError("blob reference is not valid")
        return self.blob_dir / sha256[:2] / sha256

    def read_blob(self, sha256: str) -> bytes:
        path = self.blob_path(sha256)
        if not path.exists():
            raise NotFoundError("blob missing from store")
        return path.read_bytes()

    def _write_blob(self, sha256: str, data: bytes) -> None:
        path = self.blob_path(sha256)
        if path.exists():
            return  # hash dedupe: bytes already stored exactly once
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)  # atomic publish

    # -- authorization ----------------------------------------------
    @staticmethod
    def _authorize(principal: Principal, actor: Actor, action: str,
                   saved_by: str | None = None) -> None:
        """Not owner-only: any user owns their collection; group/channel
        collections are shared by members, curated by admins, and an
        entry's saver can always delete their own save."""
        if actor.is_system_owner or actor.role is Role.OWNER:
            return
        if principal.kind is PrincipalKind.USER:
            if actor.id == principal.id:
                return
            raise PermissionDeniedError(
                f"actor may not {action} in this collection")
        # group / channel tenant
        if action in ("save", "list", "react"):
            return  # any member of the surface
        if action == "delete" and (actor.role is Role.ADMIN
                                   or (saved_by and actor.id == saved_by)):
            return
        raise PermissionDeniedError(
            f"actor may not {action} in this collection")

    # -- CRUD ---------------------------------------------------------
    def save(self, principal: Principal, actor: Actor, data: bytes, *,
             name: str = "", pack: str | None = None,
             tags: Iterable[str] | None = None,
             source: SourceAnnotation | None = None) -> Sticker:
        if not isinstance(data, (bytes, bytearray)):
            raise StickerError("sticker data must be bytes")
        data = bytes(data)
        if not isinstance(name, str):
            raise StickerError("sticker name must be a string")
        if not data:
            raise StickerError("cannot save an empty sticker")
        if len(data) > self.config.max_blob_bytes:
            raise QuotaExceededError(principal.scope, "bytes",
                                     self.config.max_blob_bytes, 0, len(data))
        self._authorize(principal, actor, "save")
        pack = normalize_pack(pack)
        sha = sha256_hex(data)
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM stickers WHERE scope=? AND pack=? AND sha256=?",
                (principal.scope, pack, sha)).fetchone()
            if existing:
                sticker = self.get(principal, existing[0])
                sticker.deduped = True
                return sticker
            count, total = self._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM stickers"
                " WHERE scope=?", (principal.scope,)).fetchone()
            if count + 1 > self.config.max_items_per_collection:
                raise QuotaExceededError(
                    principal.scope, "items",
                    self.config.max_items_per_collection, count, count + 1)
            if total + len(data) > self.config.max_bytes_per_collection:
                raise QuotaExceededError(
                    principal.scope, "bytes",
                    self.config.max_bytes_per_collection, total,
                    total + len(data))
            meta = sniff(data)
            self._write_blob(sha, data)
            sticker = Sticker(
                id=new_id("stk"), scope=principal.scope, pack=pack,
                name=(name or sha[:8]).strip()[:80], sha256=sha,
                size=len(data), meta=meta, tags=normalize_tags(tags),
                saved_by=actor.id, source=source or SourceAnnotation())
            self._conn.execute(
                "INSERT INTO stickers VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sticker.id, sticker.scope, sticker.pack, sticker.name,
                 sticker.sha256, sticker.size,
                 json.dumps(vars(meta)), json.dumps(list(sticker.tags)),
                 sticker.saved_by, json.dumps(sticker.source.to_dict()),
                 sticker.created_at))
            self._conn.commit()
        self.audit.record("sticker_saved", scope=principal.scope,
                          actor=actor.id, sticker_id=sticker.id,
                          pack=pack, sha256=sha, size=len(data),
                          format=meta.format, animated=meta.animated,
                          source=sticker.source.to_dict())
        return sticker

    def _row_to_sticker(self, row: tuple) -> Sticker:
        meta = MediaMeta(**json.loads(row[6]))
        return Sticker(id=row[0], scope=row[1], pack=row[2], name=row[3],
                       sha256=row[4], size=row[5], meta=meta,
                       tags=tuple(json.loads(row[7])), saved_by=row[8],
                       source=SourceAnnotation.from_dict(json.loads(row[9])),
                       created_at=row[10])

    _COLS = ("id,scope,pack,name,sha256,size,meta_json,tags_json,"
             "saved_by,source_json,created_at")

    def get(self, principal: Principal, sticker_id: str) -> Sticker:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {self._COLS} FROM stickers WHERE scope=? AND id=?",
                (principal.scope, sticker_id)).fetchone()
        if row is None:
            raise NotFoundError("sticker not found in this collection")
        return self._row_to_sticker(row)

    def find(self, principal: Principal, ref: str) -> Sticker:
        """Resolve by id, exact name, or sha256 prefix within scope.

        An exact id wins; a name/prefix matching several stickers is
        named ambiguous, never silently the first. LIKE wildcards in
        the ref are literal, not a match-everything pattern."""
        if not isinstance(ref, str) or not ref.strip() or len(ref) > 128:
            raise StickerError("sticker ref is not valid")
        ref = ref.strip()
        escaped = (ref.lower().replace("\\", "\\\\")
                   .replace("%", "\\%").replace("_", "\\_"))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {self._COLS} FROM stickers WHERE scope=? AND"
                " (id=? OR name=? OR sha256 LIKE ? ESCAPE '\\')"
                " ORDER BY created_at",
                (principal.scope, ref, ref, escaped + "%")).fetchall()
        if not rows:
            raise NotFoundError("sticker not found in this collection")
        exact = [r for r in rows if r[0] == ref]
        if exact:
            return self._row_to_sticker(exact[0])
        if len(rows) > 1:
            raise StickerError(
                "sticker ref is ambiguous; use the sticker id")
        return self._row_to_sticker(rows[0])

    def list(self, principal: Principal, actor: Actor, *,
             pack: str | None = None, query: str | None = None,
             tag: str | None = None, animated: bool | None = None,
             limit: int = 200) -> list[Sticker]:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise StickerError("limit must be a positive integer")
        if animated is not None and not isinstance(animated, bool):
            raise StickerError("animated must be a boolean")
        for label, value in (("query", query), ("tag", tag)):
            if value is not None and not isinstance(value, str):
                raise StickerError(f"{label} must be a string")
        self._authorize(principal, actor, "list")
        sql = f"SELECT {self._COLS} FROM stickers WHERE scope=?"
        params: list[Any] = [principal.scope]
        if pack:
            sql += " AND pack=?"
            params.append(normalize_pack(pack))
        sql += " ORDER BY created_at LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        stickers = [self._row_to_sticker(r) for r in rows]
        if tag:
            wanted = normalize_tags([tag])
            stickers = [s for s in stickers if wanted and wanted[0] in s.tags]
        if animated is not None:
            stickers = [s for s in stickers if s.meta.animated is animated]
        if query:
            q = query.lower()
            stickers = [s for s in stickers
                        if q in s.name.lower() or q in s.pack
                        or any(q in t for t in s.tags)]
        return stickers

    def packs(self, principal: Principal, actor: Actor) -> list[dict[str, Any]]:
        self._authorize(principal, actor, "list")
        with self._lock:
            rows = self._conn.execute(
                "SELECT pack, COUNT(*), COALESCE(SUM(size),0) FROM stickers"
                " WHERE scope=? GROUP BY pack ORDER BY pack",
                (principal.scope,)).fetchall()
        return [{"pack": r[0], "items": r[1], "bytes": r[2]} for r in rows]

    def delete(self, principal: Principal, actor: Actor, ref: str) -> Sticker:
        sticker = self.find(principal, ref)
        self._authorize(principal, actor, "delete", saved_by=sticker.saved_by)
        with self._lock:
            self._conn.execute("DELETE FROM stickers WHERE id=?", (sticker.id,))
            refs = self._conn.execute(
                "SELECT COUNT(*) FROM stickers WHERE sha256=?",
                (sticker.sha256,)).fetchone()[0]
            self._conn.commit()
            if refs == 0:
                self.blob_path(sticker.sha256).unlink(missing_ok=True)
        self.audit.record("sticker_deleted", scope=principal.scope,
                          actor=actor.id, sticker_id=sticker.id,
                          sha256=sticker.sha256, blob_removed=refs == 0)
        return sticker

    def usage(self, principal: Principal) -> dict[str, int]:
        with self._lock:
            count, total = self._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM stickers"
                " WHERE scope=?", (principal.scope,)).fetchone()
        return {"items": count, "bytes": total,
                "max_items": self.config.max_items_per_collection,
                "max_bytes": self.config.max_bytes_per_collection}

    def close(self) -> None:
        with self._lock:
            self._conn.close()
