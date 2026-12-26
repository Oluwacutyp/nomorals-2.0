"""Durable sink for the subsystem failure ledgers (pass #141).

One shared organ: every ``failures.py`` ring ledger binds a :class:`Store`
for its subsystem namespace, and the ledger writes through to it.
Stdlib only, plus ``core.limits`` (itself stdlib-only, importing
nothing from ``nomorals``), so it is safe to import from any layer
(L1, imported downward).

Design notes:
- Store format is one JSON document per subsystem namespace:
  ``{"version": 1, "total": <ever-recorded>, "entries": [...]}``.
  ``total`` preserves ``failure_count()`` semantics across restarts
  (the ring alone cannot, once the cap drops old entries).
- Home resolution mirrors the app's data-home convention: the
  ``NM_HOME`` environment override first (the config layer honors it),
  else ``~/.nomorals`` — the ``Settings.home`` default. A custom home
  configured only via the ``.env`` file is NOT honored here: replicating
  ``.env`` merging would force the config layer into 26 leaf modules.
  The path is resolved fresh on every operation (never cached), so
  tests can redirect stores with ``NM_HOME`` after import.
- Writes are atomic (temporary file in the same directory +
  ``os.replace``), pruned to the ring cap on every write (default
  unlimited; ``NM_CORE_FAILURES_MAX_ENTRIES`` sets a finite cap,
  and best-effort: a failed write bumps :func:`write_failures` and
  returns ``False`` — it never raises and never records into a ledger
  (no recursion). The latest failure cause is retained via
  :func:`last_error` for diagnostics, not as a ledger entry. Protections are the default umask, the same as the
  app's other plain state files; failure records hold site + exception
  text, the same exposure class as logs, so no encryption is added
  that the rest of the app does not have.
- Load strategy: lazy on first access (first record or first read),
  one-shot per process, under the caller's lock. No import-time I/O,
  no startup cost, no import failure mode; write-through after load
  keeps disk in sync. A fresh process reloads exactly once.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]
from .limits import env_limit, tail

__all__ = ["Store", "MAX_ENTRIES", "home_dir", "store_path", "write_failures",
           "last_error"]

#: Default entries kept per namespace: 0 = unlimited (no silent
#: dropping). ``NM_CORE_FAILURES_MAX_ENTRIES`` (read at call time)
#: sets a finite cap; an explicit ``max_entries`` ctor arg wins.
MAX_ENTRIES = 0
_VERSION = 1
_DIRNAME = "failures"

_write_failures = 0
_write_failures_lock = threading.Lock()
_last_error: str | None = None


def _note_error(err: BaseException) -> None:
    """Retain the latest store failure cause for diagnostics.

    This is the deliberate trace for best-effort degradation: it is a
    module-level diagnostic string, never a ledger entry, so recording
    a store failure can never recurse into the ledgers themselves.
    """
    global _last_error
    try:
        text = str(err)
    except Exception as _inner:
        text = f"<unprintable {type(_inner).__name__}>"
    _last_error = f"{type(err).__name__}: {text}"


def last_error() -> str | None:
    """Latest store failure cause, or ``None`` if none has occurred."""
    return _last_error
_tmp_counter = 0


def _next_tmp_suffix() -> str:
    global _tmp_counter
    with _write_failures_lock:
        _tmp_counter += 1
        return f"{os.getpid()}-{threading.get_ident()}-{_tmp_counter}"


def write_failures() -> int:
    """How many store writes have failed since process start (diagnostic only)."""
    with _write_failures_lock:
        return _write_failures


def home_dir(home: str | Path | None = None) -> Path:
    """Data home: explicit *home*, else ``NM_HOME``, else ``~/.nomorals``.

    An explicit home is how a context-bound caller (the media
    downloader, whose context settings carry the tenant's home)
    keeps its ledger in that home instead of the process-global
    one — two contexts must not condemn each other's links.
    """
    if home is not None and str(home).strip():
        return Path(str(home).strip()).expanduser()
    # A blank NM_HOME is no home, never the working directory.
    raw = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(raw).expanduser()


def _sanitize(namespace: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in namespace)
    return cleaned.strip(".") or "default"


def store_path(namespace: str,
               home: str | Path | None = None) -> Path:
    """File holding ``namespace``'s persisted ledger."""
    return home_dir(home) / _DIRNAME / (_sanitize(namespace) + ".json")


def _coerce_entry(row: object) -> dict | None:
    if not isinstance(row, dict):
        return None
    try:
        ts = float(row["ts"])
        site = str(row["site"])
        exc_type = str(row["exc_type"])
        message = str(row["message"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"ts": ts, "site": site, "exc_type": exc_type, "message": message}


@contextlib.contextmanager
def _cross_process_lock(path: Path, timeout_s: float = 10.0) -> Iterator[bool]:
    """Best-effort cross-process mutex beside ``path``; yields held-or-not.

    flock on POSIX, msvcrt on Windows, O_EXCL lockfile (stale-broken
    after 60s) elsewhere. Never raises and never hangs the ledger:
    on timeout it yields False and the caller proceeds unlocked —
    a degraded write beats a wedged failure path.
    """
    lock_path = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + timeout_s
    handle = None
    excl = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        if fcntl is not None or msvcrt is not None:
            handle = open(lock_path, "a+b")
            while True:
                try:
                    if fcntl is not None:
                        fcntl.flock(handle.fileno(),
                                    fcntl.LOCK_EX | fcntl.LOCK_NB)
                    else:
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        handle.close()
                        handle = None
                        break
                    time.sleep(0.02)
        else:  # pragma: no cover - neither flock nor msvcrt
            while True:
                try:
                    fd = os.open(str(lock_path),
                                 os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.close(fd)
                    excl = True
                    break
                except FileExistsError:
                    try:
                        if time.time() - lock_path.stat().st_mtime > 60:
                            lock_path.unlink()
                            continue
                    except OSError:
                        pass
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.02)
    except Exception as _err:  # noqa: BLE001 - lock is best-effort
        _note_error(_err)
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.close()
            handle = None
    try:
        yield handle is not None or excl
    finally:
        if handle is not None:
            with contextlib.suppress(Exception):
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                else:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            with contextlib.suppress(Exception):
                handle.close()
        if excl:
            with contextlib.suppress(OSError):
                lock_path.unlink()


class Store:
    """Durable sink for one subsystem ledger. Construction does no I/O."""

    def __init__(self, namespace: str,
                 max_entries: int | None = None,
                 home: str | Path | None = None) -> None:
        self.namespace = namespace
        # Explicit data home (context-bound callers); None keeps
        # the NM_HOME-resolved process home, resolved per call.
        self.home = home
        # None = resolve from env at call time; an explicit value
        # (0/negative = unlimited) is fixed for this store.
        self._max_entries_arg = (
            None if max_entries is None
            else max(0, int(max_entries)))

    @property
    def max_entries(self) -> int:
        """Entries kept; 0 = unlimited. Env-resolved unless pinned."""
        if self._max_entries_arg is not None:
            return self._max_entries_arg
        return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", MAX_ENTRIES)

    def path(self) -> Path:
        """Store file for this namespace (resolved fresh every call)."""
        return store_path(self.namespace, self.home)

    def load(self) -> tuple[list[dict], int]:
        """``(entries, total)`` from disk; ``([], 0)`` on missing/corrupt/any error.

        Never raises. Malformed entries are skipped; ``total`` never
        undercounts the returned ring.
        """
        try:
            raw = self.path().read_text(encoding="utf-8")
            doc = json.loads(raw)
        except Exception as _err:
            _note_error(_err)
            return [], 0
        if not isinstance(doc, dict):
            return [], 0
        entries = []
        for row in doc.get("entries", []):
            entry = _coerce_entry(row)
            if entry is not None:
                entries.append(entry)
        entries = tail(entries, self.max_entries)
        try:
            total = int(doc.get("total", len(entries)))
        except (TypeError, ValueError):
            total = len(entries)
        return entries, max(total, len(entries))

    def save(self, entries: list[dict], total: int) -> bool:
        """Atomically persist ``entries`` (pruned to the cap) + ``total``.

        Never raises: on any error the write is abandoned, the failure
        counter bumps, and ``False`` returns. The temporary file lives
        in the same directory so ``os.replace`` is atomic on every
        platform; a concurrent reader never sees a torn document.
        """
        kept = []
        for row in tail(entries, self.max_entries):
            entry = _coerce_entry(row)
            if entry is not None:
                kept.append(entry)
        try:
            total_int = int(total)
        except (TypeError, ValueError):
            total_int = len(kept)
        tmp = None
        try:
            # Path resolution lives INSIDE the try: home_dir() calls
            # expanduser(), which can raise (no home, mocked home,
            # broken env). save() never raises — a resolution
            # failure is a write failure like any other.
            path = self.path()
            path.parent.mkdir(parents=True, exist_ok=True)
            # Multi-process lost-update guard: hold the cross-process
            # lock across reload-merge-write, and merge any entries a
            # sibling process wrote since this process loaded — the
            # caller's ring alone would silently erase them.
            with _cross_process_lock(path):
                disk_entries, disk_total = (
                    self.load() if path.exists() else ([], 0))
                seen = {(e["ts"], e["site"], e["exc_type"], e["message"])
                        for e in kept}
                merged = kept + [
                    e for e in disk_entries
                    if (e["ts"], e["site"], e["exc_type"], e["message"])
                    not in seen]
                merged.sort(key=lambda e: e["ts"])
                merged = merged[-self.max_entries:]
                doc = {"version": _VERSION,
                       "total": max(total_int, disk_total, len(merged)),
                       "entries": merged}
                tmp = path.with_name(f".{path.name}.tmp-{_next_tmp_suffix()}")
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh)
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())
                    except OSError as _err:
                        _note_error(_err)
                os.replace(tmp, path)
                tmp = None
                try:  # directory fsync: the rename itself durable
                    dir_fd = os.open(str(path.parent), os.O_RDONLY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except OSError as _err:
                    _note_error(_err)
            return True
        except Exception as _err:
            _note_error(_err)
            global _write_failures
            with _write_failures_lock:
                _write_failures += 1
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception as _unlink_err:
                    _note_error(_unlink_err)
            return False

    def clear(self) -> None:
        """Best-effort delete of the store file. Never raises."""
        try:
            path = self.path()
            with _cross_process_lock(path):
                path.unlink(missing_ok=True)
        except Exception as _err:
            _note_error(_err)
