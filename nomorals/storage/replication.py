"""Continuous SQLite replication, Litestream-style, with no new dependencies.

Litestream's insight: a SQLite database is a single file, so continuous
replication can be dead simple — take consistent snapshots on a schedule, keep
a window of generations, ship them to cheap storage. This module implements
that pattern natively with the ``sqlite3`` backup API:

* :class:`SqliteReplicator` — snapshots a live :class:`~nomorals.storage.db.Database`
  via the online backup API (consistent while writers keep running), verifies
  each snapshot with ``PRAGMA integrity_check``, rotates old generations, and
  optionally ships every snapshot through a ``ship`` callable (e.g. upload to
  an :class:`~nomorals.storage.s3blob.S3BlobStore` — the S3 side of Litestream).
* Point-in-time recovery: ``keep`` generations of timestamped snapshots give
  "restore to last Tuesday" without keeping every snapshot forever.
* ``run_loop`` runs the whole thing on a daemon thread; RPO = the interval.

This is deliberately *not* a WAL-frame shipper: per-interval snapshots are
simpler, need no sidecar process, and at agent scale (megabytes, not
terabytes) the copy cost is negligible. The honesty trade is documented on
:meth:`SqliteReplicator.snapshot`: recovery granularity is one snapshot.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.errors import StorageError
from ..core.logging_setup import get_logger
from ..core.style import active_theme, header, kv_lines
from .atomic_write import fsync_dir
from .db import Database, atomic_write_bytes, connect_hardened

__all__ = ["SnapshotInfo", "SqliteReplicator"]

_log = get_logger(__name__)

CHUNK = 1024 * 1024
SIDECAR_SUFFIX = ".replica.json"


def _sanitize_name(name: str) -> str:
    """A replica name safe to use as a filename prefix inside
    replica_dir: no separators, no leading dots, never empty."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "-", str(name or "")).strip(".-_")
    cleaned = cleaned.replace("..", "-")
    return cleaned or "replica"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class SnapshotInfo:
    name: str
    path: str
    size: int
    sha256: str
    pages: int
    created_at: float
    source_path: str = ""
    schema_version: int = 0
    #: True when synthesized from an on-disk snapshot whose sidecar is
    #: missing/unreadable (see list_snapshots(include_orphans=True)) —
    #: metadata is recomputed from the file, not recorded at creation.
    orphan: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "size": self.size,
            "sha256": self.sha256,
            "pages": self.pages,
            "created_at": self.created_at,
            "source_path": self.source_path,
            "schema_version": self.schema_version,
            "orphan": self.orphan,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SnapshotInfo:
        return cls(
            name=data["name"],
            path=data["path"],
            size=int(data.get("size", 0)),
            sha256=data.get("sha256", ""),
            pages=int(data.get("pages", 0)),
            created_at=float(data.get("created_at", 0.0)),
            source_path=data.get("source_path", ""),
            schema_version=int(data.get("schema_version", 0)),
            orphan=bool(data.get("orphan", False)),
        )


class SqliteReplicator:
    """Snapshot-based continuous replication for a SQLite database.

        replicator = SqliteReplicator(db, "data/replicas", keep=7,
                                      ship=lambda p: s3.put_file(p, move=False))
        replicator.replicate_once()          # snapshot + rotate + ship
        # …or run forever on a daemon thread:
        replicator.run_loop(60, should_stop=stop_event.is_set)
    """

    def __init__(
        self,
        db: Database,
        replica_dir: str | os.PathLike[str],
        *,
        name: str = "replica",
        keep: int = 7,
        ship: Callable[[Path], None] | None = None,
        compress: bool = False,
    ) -> None:
        self.db = db
        self.replica_dir = Path(replica_dir).expanduser()
        self.replica_dir.mkdir(parents=True, exist_ok=True)
        # The name becomes a filename prefix: sanitize it so a name
        # like "../../etc/x" or "a/b" can never escape replica_dir.
        self.name = _sanitize_name(name)
        #: Generations to keep; <= 0 means keep everything (unlimited),
        #: never delete-all.
        self.keep = int(keep)
        self.ship = ship
        #: Gzip snapshots (bandwidth is the phone's scarcest resource; the
        #: snapshot stays a plain .db when False).
        self.compress = compress
        self.stats = {"snapshots": 0, "rotated": 0, "shipped": 0, "errors": 0}

    # ── snapshots ──────────────────────────────────────────────────────────
    def snapshot(self) -> SnapshotInfo:
        """Take a consistent snapshot of the live database.

        Uses the SQLite online backup API (never ``shutil.copy`` on a live
        WAL database), checkpoints first so the snapshot is self-contained,
        then verifies the copy with ``PRAGMA integrity_check`` before it is
        accepted. Recovery granularity is one snapshot: RPO = snapshot
        interval.
        """
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        # Reserve a unique identity with O_EXCL before writing any
        # bytes: two snapshots in the same second (or two processes)
        # can never alias one path while both sidecars claim it.
        target: Path | None = None
        for _ in range(100):
            candidate = self.replica_dir / (
                f"{self.name}-{stamp}-{secrets.token_hex(3)}.db")
            try:
                fd = os.open(candidate,
                             os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                continue
            os.close(fd)
            target = candidate
            break
        if target is None:
            raise StorageError(
                f"cannot reserve a unique replica snapshot name for "
                f"{self.name!r}")
        try:
            with contextlib.suppress(StorageError):  # not WAL; nothing to do
                self.db.checkpoint("TRUNCATE")
            source = self.db._connection()  # noqa: SLF001 - same-process snapshot
            destination = connect_hardened(target, isolation_level=None)
            try:
                source.backup(destination, pages=0)
            finally:
                destination.close()

            if self.compress:
                import gzip

                gz_target = target.with_suffix(target.suffix + ".gz")
                # Compress to a unique tmp, fsync, atomic-replace onto
                # the reserved identity's .gz name.
                fd, tmp = tempfile.mkstemp(
                    prefix=gz_target.name + ".tmp-",
                    dir=str(self.replica_dir))
                try:
                    with os.fdopen(fd, "wb") as raw, gzip.GzipFile(
                            filename="", mode="wb", fileobj=raw,
                            compresslevel=6) as dst, \
                            target.open("rb") as src:
                        shutil.copyfileobj(src, dst, CHUNK)
                        dst.flush()
                        raw.flush()
                        os.fsync(raw.fileno())
                    os.replace(tmp, gz_target)
                    fsync_dir(self.replica_dir)
                except BaseException:
                    with contextlib.suppress(OSError):
                        os.unlink(tmp)
                    raise
                target.unlink()
                target = gz_target

            info = self._describe(target)
            sidecar = target.with_suffix(target.suffix + SIDECAR_SUFFIX)
            atomic_write_bytes(
                sidecar,
                json.dumps(info.to_dict(), indent=2).encode("utf-8"))
        except BaseException:
            # A failed snapshot leaves no phantom generation behind.
            target.unlink(missing_ok=True)
            Path(str(target) + SIDECAR_SUFFIX).unlink(missing_ok=True)
            raise
        self.stats["snapshots"] += 1
        _log.info("replica snapshot: %s (%d bytes, %d pages)", info.name, info.size, info.pages)
        return info

    def _describe(self, target: Path) -> SnapshotInfo:
        import gzip
        import tempfile

        check_path = target
        tmpdir: Path | None = None
        if target.suffix == ".gz":
            tmpdir = Path(tempfile.mkdtemp(prefix="nm-replica-"))
            check_path = tmpdir / target.name[:-3]  # strip ".gz"
            with gzip.open(target, "rb") as src, check_path.open("wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
        try:
            pages = 0
            schema_version = 0
            conn = connect_hardened(
                check_path, readonly=True, isolation_level=None)
            try:
                result = conn.execute("PRAGMA integrity_check").fetchone()
                if result is None or result[0] != "ok":
                    raise StorageError(f"replica snapshot failed integrity_check: {result}")
                pages = int(conn.execute("PRAGMA page_count").fetchone()[0])
                try:
                    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
                    schema_version = int(row[0] or 0)
                except sqlite3.Error:
                    schema_version = 0
            finally:
                conn.close()
        finally:
            if tmpdir is not None:
                shutil.rmtree(tmpdir, ignore_errors=True)
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            while chunk := handle.read(CHUNK):
                digest.update(chunk)
        return SnapshotInfo(
            name=target.name,
            path=str(target),
            size=target.stat().st_size,
            sha256=digest.hexdigest(),
            pages=pages,
            created_at=time.time(),
            source_path=str(self.db.path) if self.db.path else ":memory:",
            schema_version=schema_version,
        )

    # ── listing / rotation ─────────────────────────────────────────────────
    def list_snapshots(
        self, *, include_orphans: bool = False,
    ) -> list[SnapshotInfo]:
        """Snapshots on disk that still have a valid sidecar, oldest first.

        With ``include_orphans=True``, snapshot files whose sidecar is
        missing or unreadable are included too, synthesized from the
        file itself and flagged ``orphan=True`` — an orphaned snapshot
        is still a recovery point and must be visible, not silently
        skipped. (Default off: a snapshot being written right now has
        no sidecar yet and is not yet a generation.)
        """
        out: list[SnapshotInfo] = []
        seen: set[str] = set()
        for sidecar in sorted(self.replica_dir.glob(f"{self.name}-*{SIDECAR_SUFFIX}")):
            target = Path(str(sidecar)[: -len(SIDECAR_SUFFIX)])
            if not target.is_file():
                continue
            try:
                info = SnapshotInfo.from_dict(
                    json.loads(sidecar.read_text(encoding="utf-8"))
                )
            except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
                _log.warning("unreadable replica sidecar: %s", sidecar.name)
                continue
            info.path = str(target)
            seen.add(target.name)
            out.append(info)
        if include_orphans:
            for target in sorted(self.replica_dir.glob(f"{self.name}-*.db*")):
                if target.name.endswith(SIDECAR_SUFFIX):
                    continue
                if target.name in seen or not target.is_file():
                    continue
                if not (target.name.endswith(".db")
                        or target.name.endswith(".db.gz")):
                    continue
                try:
                    stat = target.stat()
                    if stat.st_size == 0:
                        continue  # in-progress reservation
                    out.append(SnapshotInfo(
                        name=target.name,
                        path=str(target),
                        size=stat.st_size,
                        sha256=_sha256_file(target),
                        pages=0,
                        created_at=stat.st_mtime,
                        orphan=True,
                    ))
                except OSError:
                    continue
        return sorted(out, key=lambda s: s.created_at)

    def list_orphans(self) -> list[dict[str, Any]]:
        """Orphaned replica artifacts, for status/operator visibility.

        ``{"kind": "snapshot", ...}`` = snapshot file with a missing
        or unreadable sidecar; ``{"kind": "sidecar", ...}`` = sidecar
        whose snapshot file is gone. Neither is deleted implicitly —
        visibility first, the operator (or rotation) decides.
        """
        orphans: list[dict[str, Any]] = []
        valid = {s.name for s in self.list_snapshots()}
        for target in sorted(self.replica_dir.glob(f"{self.name}-*.db*")):
            if target.name.endswith(SIDECAR_SUFFIX):
                snapshot = Path(str(target)[: -len(SIDECAR_SUFFIX)])
                if not snapshot.is_file():
                    orphans.append({
                        "kind": "sidecar", "name": target.name,
                        "path": str(target),
                        "reason": "snapshot file missing",
                    })
                continue
            if not (target.name.endswith(".db")
                    or target.name.endswith(".db.gz")):
                continue
            if target.is_file() and target.name not in valid:
                try:
                    if target.stat().st_size == 0:
                        continue
                except OSError:
                    continue
                sidecar = Path(str(target) + SIDECAR_SUFFIX)
                orphans.append({
                    "kind": "snapshot", "name": target.name,
                    "path": str(target),
                    "reason": ("sidecar unreadable" if sidecar.is_file()
                               else "sidecar missing"),
                })
        return orphans

    def latest(self) -> SnapshotInfo | None:
        snapshots = self.list_snapshots()
        return snapshots[-1] if snapshots else None

    def rotate(self) -> list[str]:
        """Delete the oldest snapshots beyond ``keep``. Returns removed names.

        ``keep <= 0`` keeps everything (unlimited), never delete-all.
        """
        if self.keep <= 0:
            return []
        snapshots = self.list_snapshots()
        if len(snapshots) <= self.keep:
            return []
        removed: list[str] = []
        for info in snapshots[: len(snapshots) - self.keep]:
            Path(info.path).unlink(missing_ok=True)
            Path(info.path + SIDECAR_SUFFIX).unlink(missing_ok=True)
            removed.append(info.name)
        if removed:
            self.stats["rotated"] += len(removed)
            _log.info("rotated %d old replica snapshots", len(removed))
        return removed

    # ── restore ────────────────────────────────────────────────────────────
    def restore(
        self,
        snapshot: SnapshotInfo | str | os.PathLike[str] | None = None,
        *,
        target: str | os.PathLike[str] | None = None,
        safety_copy: bool = True,
    ) -> Path:
        """Restore a snapshot to ``target`` (default: ``<name>.restored.db``).

        Verify-before-publish: the snapshot's SHA-256 must match its
        sidecar (when recorded), the payload is staged beside the
        destination and must pass ``PRAGMA integrity_check`` there,
        and only then is it atomically ``os.replace``d into place.
        Any failure leaves the previous target untouched and raises —
        a corrupt snapshot is never published over a live database.
        Stale ``-wal``/``-shm``/``-journal`` sidecars of the previous
        file generation are removed at publication so they can never
        replay into the restored database. Decompresses gzipped
        snapshots transparently. With ``safety_copy=True`` (default)
        an existing target is first preserved as
        ``<target>.pre-restore-<stamp>-<rand>`` through the SQLite
        backup API (capturing committed WAL content a plain copy
        would lose; a non-database target is copied byte-for-byte,
        sidecars included).
        """
        if snapshot is None:
            snapshot = self.latest()
            if snapshot is None:
                raise StorageError("no replica snapshots available")
        if isinstance(snapshot, (str, os.PathLike)):
            wanted = Path(str(snapshot)).name
            matches = [s for s in self.list_snapshots(include_orphans=True)
                       if s.name == wanted]
            if not matches:
                raise StorageError(f"replica snapshot not found: {snapshot}")
            snapshot = matches[-1]
        source = Path(snapshot.path)
        if not source.is_file():
            raise StorageError(f"replica snapshot missing on disk: {source}")
        destination = Path(target) if target else self.replica_dir / f"{self.name}.restored.db"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.resolve() == source.resolve():
            raise StorageError(
                "restore target is the snapshot itself; refusing to "
                "overwrite the recovery point")
        if snapshot.sha256 and not snapshot.orphan:
            actual = _sha256_file(source)
            if actual != snapshot.sha256:
                raise StorageError(
                    f"restore refused: replica snapshot {snapshot.name} "
                    f"checksum mismatch (sidecar {snapshot.sha256[:12]}…, "
                    f"disk {actual[:12]}…)")
        fd, tmp = tempfile.mkstemp(
            prefix=f".restore-{destination.name}-",
            dir=str(destination.parent))
        staged = Path(tmp)
        try:
            with os.fdopen(fd, "wb") as dst:
                if source.suffix == ".gz":
                    import gzip

                    with gzip.open(source, "rb") as src:
                        shutil.copyfileobj(src, dst, CHUNK)
                else:
                    with source.open("rb") as src:
                        shutil.copyfileobj(src, dst, CHUNK)
                dst.flush()
                os.fsync(dst.fileno())
            conn = connect_hardened(
                staged, readonly=True, isolation_level=None)
            try:
                result = conn.execute("PRAGMA integrity_check").fetchone()
            finally:
                conn.close()
            if result is None or result[0] != "ok":
                raise StorageError(
                    f"restore refused: staged replica {snapshot.name} "
                    f"failed integrity_check: {result}")
            if destination.exists() and safety_copy:
                spare = self._safety_copy(destination)
                _log.info("pre-restore safety copy: %s", spare)
            os.replace(staged, destination)
            for suffix in ("-wal", "-shm", "-journal"):
                Path(f"{destination}{suffix}").unlink(missing_ok=True)
            fsync_dir(destination.parent)
        except BaseException:
            staged.unlink(missing_ok=True)
            raise
        _log.info("restored replica %s -> %s", snapshot.name, destination)
        return destination

    def _safety_copy(self, destination: Path) -> Path:
        """Preserve the pre-restore target beside it, via the backup
        API when it opens as a database (WAL-committed rows included),
        else byte-for-byte with its sidecars."""
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        spare = destination.with_name(
            f"{destination.name}.pre-restore-{stamp}-{secrets.token_hex(3)}")
        try:
            source = connect_hardened(
                destination, readonly=True, isolation_level=None)
            try:
                out = connect_hardened(spare, isolation_level=None)
                try:
                    source.backup(out)
                finally:
                    out.close()
            finally:
                source.close()
        except sqlite3.Error:
            spare.unlink(missing_ok=True)
            shutil.copy2(destination, spare)
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{destination}{suffix}")
                if sidecar.is_file():
                    shutil.copy2(sidecar, Path(f"{spare}{suffix}"))
        return spare

    def restore_at(
        self,
        timestamp: float,
        *,
        target: str | os.PathLike[str] | None = None,
        safety_copy: bool = True,
    ) -> Path:
        """Point-in-time restore: the newest snapshot at or before ``timestamp``.

        Honest PITR at snapshot granularity (the documented trade of this
        module): recovery point = the last snapshot before ``timestamp``,
        so RPO = the snapshot interval.
        """
        candidates = [
            s for s in self.list_snapshots() if s.created_at <= timestamp
        ]
        if not candidates:
            raise StorageError(
                f"no replica snapshot at or before "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(timestamp))}"
            )
        return self.restore(candidates[-1], target=target,
                            safety_copy=safety_copy)

    def lag_seconds(self) -> float | None:
        """Seconds since the last snapshot (the current RPO). None if never."""
        latest = self.latest()
        if latest is None:
            return None
        return max(0.0, time.time() - latest.created_at)

    def verify_all(self, *, workers: int = 8) -> dict[str, list[str]]:
        """Integrity-check every snapshot generation. ``{}`` = all healthy.

        Generations hash/probe in parallel (wave 9); a verifier raising
        is that generation's problem, reported, never fatal."""
        snapshots = self.list_snapshots()
        if not snapshots:
            return {}
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        def check(info: Any) -> tuple[str, list[str]]:
            try:
                return info.name, self._verify_snapshot(info)
            except Exception as exc:  # noqa: BLE001
                return info.name, [f"verify raised: "
                                   f"{type(exc).__name__}: {exc}"]

        report: dict[str, list[str]] = {}
        with ThreadPoolExecutor(
                max_workers=max(1, min(int(workers), len(snapshots))),
                thread_name_prefix="nm-replica-verify", work_kind="unknown") as pool:
            for name, problems in pool.map(check, snapshots):
                if problems:
                    report[name] = problems
        return report

    def _verify_snapshot(self, info: SnapshotInfo) -> list[str]:
        import gzip
        import tempfile

        source = Path(info.path)
        if not source.is_file():
            return [f"snapshot file missing: {info.path}"]
        digest = hashlib.sha256()
        with source.open("rb") as handle:
            while chunk := handle.read(CHUNK):
                digest.update(chunk)
        problems: list[str] = []
        if info.sha256 and digest.hexdigest() != info.sha256:
            problems.append("sha256 mismatch with sidecar")
            return problems
        tmpdir = Path(tempfile.mkdtemp(prefix="nm-replica-verify-"))
        try:
            # Plain snapshots are probed in place, read-only (never
            # created/checkpointed by the probe); gzipped ones are
            # decompressed to a scratch file first.
            check_path = source
            if source.suffix == ".gz":
                check_path = tmpdir / "check.db"
                try:
                    with gzip.open(source, "rb") as src, check_path.open("wb") as dst:
                        shutil.copyfileobj(src, dst, CHUNK)
                except (gzip.BadGzipFile, EOFError, OSError) as exc:
                    return [f"cannot decompress snapshot: {exc}"]
            try:
                conn = connect_hardened(
                    check_path, readonly=True, isolation_level=None)
                try:
                    result = conn.execute("PRAGMA integrity_check").fetchone()
                    if result is None or result[0] != "ok":
                        problems.append(f"integrity_check failed: {result}")
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                problems.append(f"cannot open snapshot: {exc}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return problems

    def status(self, theme: Any = None) -> str:
        """One-screen replication overview through the shared style layer."""
        theme = theme or active_theme()
        snapshots = self.list_snapshots()
        lag = self.lag_seconds()
        lag_str = f"{lag:.0f}s" if lag is not None else "never"
        latest_name = snapshots[-1].name if snapshots else "–"
        return "\n".join([
            header("replication", theme=theme),
            *kv_lines(
                {
                    "replica dir": str(self.replica_dir),
                    "generations": len(snapshots),
                    "bytes": sum(s.size for s in snapshots),
                    "latest": latest_name,
                    "lag (RPO)": lag_str,
                    "keep": self.keep if self.keep > 0 else "unlimited",
                    "orphans": len(self.list_orphans()),
                    "compressed": self.compress,
                    "snapshots": self.stats["snapshots"],
                    "shipped": self.stats["shipped"],
                    "errors": self.stats["errors"],
                },
                theme=theme,
            ),
        ])

    # ── shipping ───────────────────────────────────────────────────────────
    def _ship(self, info: SnapshotInfo) -> None:
        if self.ship is None:
            return
        try:
            self.ship(Path(info.path))
        except Exception as exc:
            self.stats["errors"] += 1
            _log.error("replica ship failed for %s: %s", info.name, exc)
            raise StorageError(f"replica ship failed for {info.name}: {exc}") from exc
        self.stats["shipped"] += 1

    # ── one-shot & loop ────────────────────────────────────────────────────
    def replicate_once(self) -> SnapshotInfo:
        """Snapshot, rotate old generations, and ship the new snapshot."""
        info = self.snapshot()
        self.rotate()
        self._ship(info)
        return info

    def run_loop(
        self,
        interval_seconds: float,
        *,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        """Blocking loop; intended to run on a daemon thread."""
        interval = max(1.0, float(interval_seconds))
        while should_stop is None or not should_stop():
            try:
                self.replicate_once()
            except Exception as exc:  # noqa: BLE001 - a replicator must never die
                self.stats["errors"] += 1
                _log.error("replication cycle failed: %s", exc)
            waited = 0.0
            while waited < interval:
                if should_stop is not None and should_stop():
                    return
                time.sleep(min(5.0, interval - waited))
                waited += 5.0

    def stats_snapshot(self) -> dict[str, Any]:
        snapshots = self.list_snapshots()
        return {
            **self.stats,
            "generations": len(snapshots),
            "bytes": sum(s.size for s in snapshots),
            "latest": snapshots[-1].to_dict() if snapshots else None,
            "replica_dir": str(self.replica_dir),
            "keep": self.keep,
            "orphans": self.list_orphans(),
        }
