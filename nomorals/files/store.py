"""The FileStore — where files live, by shelf.

Shelves are real directories under ``<home>/data/files/<shelf>/``.
A file is shelved by moving it there (atomic rename on one
filesystem, copy + unlink across them); nothing is ever "shelved"
in a database while the bytes sit somewhere else. The downloads
directory (``<home>/data/downloads`` — where Devon already fetches
files) is the intake: files are seen there, then shelved into the
store. Packs live in ``<root>/packs``.

Corporation depth (wave: department completeness): a durable
index (``.files-index.json``, schema-versioned, atomic publish,
corrupt-index quarantine + rebuild, legacy migration) powers
parallel scan/hash/index lanes, search, duplicate detection and
integrity verification. Lane width is profile-aware with an
unlimited owner override (see :mod:`nomorals.files.department`);
capability is invariant — every profile gets the same index,
search, dedupe and verify, only width adapts. Moves are atomic
with copy-verify-rollback across filesystems, so a failed shelve
never leaves a half-copied file or loses the original.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .file import File, FileError, resolve
from .kinds import kind_for

__all__ = ["FileStore", "INDEX_NAME", "INDEX_SCHEMA"]

_log = logging.getLogger(__name__)

#: Durable index file inside the store root (never shelved/indexed).
INDEX_NAME = ".files-index.json"
INDEX_SCHEMA = "nomorals.files.index/v1"


class FileStore:
    """Shelves over one root. ``root`` is explicit in tests; in
    production it resolves from ``context.settings``."""

    def __init__(self, context: Any, root: str | Path | None = None
                 ) -> None:
        self.context = context
        if root is not None:
            self.root = Path(root)
        else:
            settings = getattr(context, "settings", None)
            if settings is None or not hasattr(settings, "resolve"):
                raise FileError(
                    "FileStore needs a context with settings.resolve "
                    "or an explicit root")
            self.root = Path(settings.resolve("data/files"))
        self.root.mkdir(parents=True, exist_ok=True)
        self._stats_lock = threading.Lock()
        self._stats: dict[str, int] = {}
        self._last_scan: dict[str, Any] = {}

    # ── roots ────────────────────────────────────────────────────────
    @property
    def packs_dir(self) -> Path:
        d = self.root / "packs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def downloads_dir(self) -> Path | None:
        settings = getattr(self.context, "settings", None)
        if settings is None or not hasattr(settings, "resolve"):
            return None
        return Path(settings.resolve("data/downloads"))

    # ── shelves ──────────────────────────────────────────────────────
    def shelf_dir(self, shelf: str) -> Path:
        name = (shelf or "").strip().strip("/")
        if not name or ".." in Path(name).parts or "/" in name:
            raise FileError(
                f"shelf {shelf!r} is not a plain shelf name")
        return self.root / name

    def shelves(self, *, workers: int | None = None
                ) -> list[dict[str, Any]]:
        """Every shelf that holds files, with counts and bytes.

        Shelves are statted on parallel lanes (one lane per shelf);
        output order stays alphabetical however lanes finish.
        """
        from .department import parallel_map

        try:
            dirs = sorted(d for d in self.root.iterdir()
                          if d.is_dir())
        except OSError:
            return []

        def _one(d: Path) -> dict[str, Any]:
            files = [f for f in d.iterdir()
                     if f.is_file() and f.name != INDEX_NAME]
            total = 0
            for f in files:
                try:
                    total += f.stat().st_size
                except OSError:
                    continue
            return {"shelf": d.name, "files": len(files),
                    "bytes": total, "path": str(d)}

        return parallel_map(_one, dirs, workers=workers)

    def shelf(self, name: str) -> list[File]:
        """Every file on one shelf, as Files."""
        d = self.shelf_dir(name)
        if not d.is_dir():
            raise FileError(f"no shelf {name!r} in the file store")
        files = []
        for p in sorted(d.iterdir()):
            if p.is_file():
                files.append(File(p, shelf=d.name))
        return files

    def downloads(self) -> list[File]:
        """The intake: every file Devon fetched, as Files (read-only
        view — shelving moves them into the store)."""
        d = self.downloads_dir
        if d is None or not d.is_dir():
            return []
        files = []
        try:
            found = sorted(f for f in d.rglob("*") if f.is_file())
        except OSError:
            return []
        from .department import parallel_map

        def _one(p: Path) -> File:
            kind, shelf = kind_for(p)
            return File(p, kind=kind, shelf=shelf,
                        provenance={"intake": "downloads"})

        return parallel_map(_one, found)

    # ── moves ────────────────────────────────────────────────────────
    def _bump(self, key: str, by: int = 1) -> None:
        with self._stats_lock:
            self._stats[key] = self._stats.get(key, 0) + by

    @staticmethod
    def _move_atomic(src: Path, dest: Path) -> None:
        """Move ``src`` to ``dest`` atomically, with recovery.

        Same-filesystem rename first. Across filesystems: copy to a
        temp file beside the destination, verify size, rename into
        place, then unlink the original — a failure at any step
        rolls the temp away and leaves the original untouched
        (never a half-copied destination, never a lost source).
        """
        try:
            os.replace(src, dest)
            return
        except OSError:
            pass
        fd, tmp_name = tempfile.mkstemp(
            dir=str(dest.parent), prefix=".files-move-", suffix=".tmp")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            shutil.copy2(src, tmp)
            if tmp.stat().st_size != src.stat().st_size:
                raise FileError(
                    f"copy of {src.name} truncated "
                    f"({tmp.stat().st_size} != {src.stat().st_size} B) "
                    "— original kept")
            os.replace(tmp, dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        os.unlink(src)

    def shelve(self, ref: str, shelf: str = "") -> File:
        """Move a resolved file onto a shelf (its kind's shelf when
        none is named). The file's new home is the returned File;
        the old path stops existing."""
        f = resolve(self.context, ref)
        if f.is_archive_member:
            raise FileError(
                "an archive member cannot be shelved — unpack the "
                "archive first, then shelve the file")
        target_shelf = (shelf or "").strip() or f.shelf
        dest_dir = self.shelf_dir(target_shelf)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f.name
        if dest.resolve() == f.path.resolve():
            return File(dest, kind=f.kind, shelf=target_shelf,
                        provenance={"ref": ref, "tool": "files",
                                    "shelved": True})
        if dest.exists():
            raise FileError(
                f"shelf {target_shelf!r} already holds {f.name!r}")
        self._move_atomic(f.path, dest)
        self._bump("shelved")
        return File(dest, kind=f.kind, shelf=target_shelf,
                    provenance={"ref": ref, "tool": "files",
                                "shelved": True})

    def unshelve(self, ref: str, dest: str = "") -> File:
        """Move a shelved file back out — to ``dest`` (a directory),
        or to the downloads intake when none is given."""
        f = resolve(self.context, ref)
        if f.is_archive_member:
            raise FileError(
                "an archive member cannot be unshelved")
        if dest:
            target_dir = Path(os.path.expanduser(dest))
            if not target_dir.is_absolute():
                from ..tools.filesystem import safe_path

                target_dir = safe_path(self.context, dest)
            target_dir.mkdir(parents=True, exist_ok=True)
        else:
            target_dir = self.downloads_dir
            if target_dir is None:
                raise FileError("no downloads intake to unshelve to")
            target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f.name
        if target.resolve() == f.path.resolve():
            return f
        if target.exists():
            raise FileError(f"{target_dir} already holds {f.name!r}")
        self._move_atomic(f.path, target)
        self._bump("unshelved")
        return File(target, kind=f.kind, shelf=f.shelf,
                    provenance={"ref": ref, "tool": "files",
                                "unshelved": True})

    def all_files(self, *, cap: int = 500) -> list[File]:
        """Every shelved file, for the exhibitor. Capped, with the
        cap named by the caller — a census never silently drops the
        tail."""
        try:
            found = sorted(f for f in self.root.rglob("*")
                           if f.is_file() and f.name != INDEX_NAME
                           and not f.name.startswith(".files-"))
        except OSError:
            return []
        from .department import parallel_map

        def _one(p: Path) -> File:
            kind, _shelf = kind_for(p)
            return File(p, kind=kind, shelf=p.parent.name,
                        provenance={"store": str(self.root)})

        return parallel_map(_one, found[:cap])

    # ── durable index: parallel scan/hash, search, dedupe, verify ──
    @property
    def index_path(self) -> Path:
        return self.root / INDEX_NAME

    def load_index(self) -> dict[str, Any] | None:
        """The persisted index, or None when absent/unreadable.

        Recovery: a corrupt index is quarantined beside itself
        (``.files-index.json.corrupt-<ts>``) and reported in the
        returned ``recovery`` list with empty entries, so the next
        scan rebuilds from the bytes — the store never trusts a
        torn index and never loses the evidence. A legacy
        ``{"files": [...]}`` shape is migrated to the v1 schema.
        """
        path = self.index_path
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            quarantine = path.with_name(
                f"{INDEX_NAME}.corrupt-{int(time.time())}")
            try:
                os.replace(path, quarantine)
            except OSError:
                quarantine = path
            _log.warning("files index corrupt (%s); quarantined to %s",
                         exc, quarantine)
            self._bump("index_recoveries")
            return {"schema": INDEX_SCHEMA, "entries": {},
                    "recovery": [f"corrupt index quarantined to "
                                 f"{quarantine.name}: {exc}"]}
        if isinstance(raw, dict) and isinstance(raw.get("files"), list):
            entries = {}
            for row in raw["files"]:  # legacy migration
                if isinstance(row, dict) and row.get("path"):
                    entries[str(row["path"])] = row
            return {"schema": INDEX_SCHEMA, "entries": entries,
                    "recovery": ["migrated legacy index shape to v1"]}
        if not isinstance(raw, dict) \
                or not isinstance(raw.get("entries"), dict):
            return {"schema": INDEX_SCHEMA, "entries": {},
                    "recovery": ["index shape unrecognised; rebuild"]}
        raw.setdefault("schema", INDEX_SCHEMA)
        raw.setdefault("recovery", [])
        return raw

    def _persist_index(self, index: dict[str, Any]) -> None:
        """Atomic publish: temp file in-root, fsync, rename."""
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.root), prefix=".files-index-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(index, fh, indent=1, sort_keys=True,
                          ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.index_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def _collect_paths(self) -> list[Path]:
        try:
            return sorted(
                f for f in self.root.rglob("*")
                if f.is_file() and f.name != INDEX_NAME
                and not f.name.startswith(".files-")
                and ".corrupt-" not in f.name)
        except OSError:
            return []

    def scan_index(self, *, workers: int | None = None,
                   hash_files: bool = True, persist: bool = True,
                   ) -> dict[str, Any]:
        """Parallel scan/hash/index over every shelf.

        Hash lanes run concurrently (width from the profile-aware
        tune / owner override); a file whose size+mtime match the
        persisted index reuses its hash (cache), so re-scans are
        near-instant and only changed bytes re-hash. One unreadable
        file is an error row, never a failed scan. Output order is
        path-sorted however lanes finish.
        """
        from .department import parallel_map, resolve_workers

        started = time.perf_counter()
        previous = self.load_index() or {}
        cached = previous.get("entries") or {}
        paths = self._collect_paths()
        width = resolve_workers(workers, items=len(paths) or 1)

        def _one(p: Path) -> dict[str, Any]:
            rel = p.relative_to(self.root).as_posix()
            try:
                st = p.stat()
            except OSError as exc:
                return {"path": rel, "ok": False, "error": str(exc)}
            kind, _shelf = kind_for(p)
            entry: dict[str, Any] = {
                "path": rel, "name": p.name,
                "shelf": p.parent.relative_to(self.root).as_posix()
                if p.parent != self.root else "",
                "kind": kind, "size": st.st_size,
                "mtime_ns": st.st_mtime_ns, "sha256": "",
                "cache_hit": False, "ok": True,
            }
            if hash_files:
                old = cached.get(rel) or {}
                if old.get("sha256") and old.get("size") == st.st_size \
                        and old.get("mtime_ns") == st.st_mtime_ns:
                    entry["sha256"] = old["sha256"]
                    entry["cache_hit"] = True
                else:
                    entry["sha256"] = File(p).hash()
                    if not entry["sha256"]:
                        entry["ok"] = False
                        entry["error"] = "unreadable for hashing"
            return entry

        rows = parallel_map(_one, paths, workers=width)
        entries = {r["path"]: {k: v for k, v in r.items()
                               if k not in ("ok", "cache_hit")}
                   for r in rows}
        errors = [{"path": r["path"], "error": r.get("error", "")}
                  for r in rows if not r.get("ok")]
        index = {
            "schema": INDEX_SCHEMA,
            "generated_at": time.time(),
            "root": str(self.root),
            "entries": entries,
            "recovery": previous.get("recovery", []),
        }
        if persist:
            self._persist_index(index)
        elapsed = time.perf_counter() - started
        self._bump("scans")
        self._bump("scan_errors", len(errors))
        self._last_scan = {
            "at": index["generated_at"], "entries": len(entries),
            "workers": width, "elapsed_s": round(elapsed, 4),
            "cache_hits": sum(1 for r in rows if r.get("cache_hit")),
            "errors": len(errors),
        }
        return {**index, "workers": width,
                "elapsed_s": round(elapsed, 4),
                "cache_hits": self._last_scan["cache_hits"],
                "errors": errors, "persisted": persist}

    def search(self, query: str, *, kind: str = "", shelf: str = "",
               limit: int = 0, workers: int | None = None,
               ) -> dict[str, Any]:
        """Search the index by name/kind/shelf/hash-prefix.

        Uses the persisted index when present (fast path, age
        reported honestly); otherwise builds it on parallel lanes
        first. ``limit=0`` is unlimited — the owner is never capped.
        """
        index = self.load_index()
        source = "index"
        if index is None or not index.get("entries"):
            index = self.scan_index(workers=workers)
            source = "fresh-scan"
        needle = (query or "").strip().casefold()
        hits = []
        for rel, entry in sorted((index.get("entries") or {}).items()):
            if kind and entry.get("kind") != kind:
                continue
            if shelf and entry.get("shelf") != shelf:
                continue
            hay = " ".join(str(entry.get(k, "")) for k in
                           ("name", "kind", "shelf", "path")).casefold()
            if needle and needle not in hay \
                    and not str(entry.get("sha256", "")).startswith(needle):
                continue
            hits.append(entry)
        total = len(hits)
        if limit and limit > 0:
            hits = hits[:limit]
        self._bump("searches")
        return {"query": query, "count": total, "returned": len(hits),
                "source": source,
                "index_age_s": round(time.time()
                                     - float(index.get("generated_at")
                                             or time.time()), 1),
                "files": hits}

    def duplicates(self, *, workers: int | None = None) -> dict[str, Any]:
        """Exact-duplicate groups by content hash (parallel scan)."""
        index = self.scan_index(workers=workers)
        by_hash: dict[str, list[dict[str, Any]]] = {}
        for entry in (index.get("entries") or {}).values():
            if entry.get("sha256") and entry.get("size"):
                by_hash.setdefault(entry["sha256"], []).append(entry)
        groups = []
        for digest, rows in sorted(by_hash.items()):
            if len(rows) < 2:
                continue
            size = int(rows[0].get("size") or 0)
            groups.append({
                "sha256": digest, "size": size, "count": len(rows),
                "reclaimable_bytes": size * (len(rows) - 1),
                "paths": sorted(r["path"] for r in rows),
            })
        groups.sort(key=lambda g: -g["reclaimable_bytes"])
        self._bump("dedupe_runs")
        return {"groups": groups, "group_count": len(groups),
                "reclaimable_bytes": sum(g["reclaimable_bytes"]
                                         for g in groups),
                "workers": index["workers"]}

    def verify(self, *, workers: int | None = None,
               rehash: bool = True) -> dict[str, Any]:
        """Integrity audit: index vs bytes on disk, parallel lanes.

        Reports missing (indexed, gone), changed (size/mtime/hash
        drift), and extra (on disk, unindexed) honestly; ``ok``
        only when all three are empty. With no index yet, builds
        one and verifies against it (a fresh index verifies clean
        by construction, and says so via ``built_index``).
        """
        from .department import parallel_map, resolve_workers

        index = self.load_index()
        built = False
        if index is None or (not index.get("entries")
                             and index.get("recovery")):
            index = self.scan_index(workers=workers)
            built = True
        entries = index.get("entries") or {}
        on_disk = {p.relative_to(self.root).as_posix(): p
                   for p in self._collect_paths()}
        missing = sorted(set(entries) - set(on_disk))
        extra = sorted(set(on_disk) - set(entries))

        def _check(rel: str) -> dict[str, Any] | None:
            entry, p = entries[rel], on_disk[rel]
            try:
                st = p.stat()
            except OSError as exc:
                return {"path": rel, "problem": f"unreadable: {exc}"}
            if st.st_size != entry.get("size"):
                return {"path": rel, "problem": "size changed",
                        "indexed": entry.get("size"),
                        "actual": st.st_size}
            if rehash and entry.get("sha256"):
                digest = File(p).hash()
                if digest != entry["sha256"]:
                    return {"path": rel, "problem": "sha256 mismatch",
                            "indexed": entry["sha256"], "actual": digest}
            elif st.st_mtime_ns != entry.get("mtime_ns"):
                return {"path": rel, "problem": "mtime changed"}
            return None

        common = sorted(set(entries) & set(on_disk))
        width = resolve_workers(workers, items=len(common) or 1)
        changed = [r for r in parallel_map(_check, common, workers=width)
                   if r is not None]
        self._bump("verifies")
        ok = not missing and not extra and not changed
        return {"ok": ok, "built_index": built,
                "checked": len(common), "missing": missing,
                "extra": extra, "changed": changed,
                "workers": width,
                "recovery": index.get("recovery", [])}

    def stats(self) -> dict[str, Any]:
        """Store metrics/health: shelves, counters, last scan."""
        shelves = self.shelves()
        with self._stats_lock:
            counters = dict(self._stats)
        return {
            "root": str(self.root),
            "shelves": shelves,
            "files": sum(s["files"] for s in shelves),
            "bytes": sum(s["bytes"] for s in shelves),
            "counters": counters,
            "last_scan": dict(self._last_scan),
            "index_present": self.index_path.is_file(),
        }
