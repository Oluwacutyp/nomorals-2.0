"""Atomic JSON writes that survive a sibling process holding the file.

One shared helper for every JSON store two runtimes write (the
group store, the federation store, the ban list — all under
``data/social/``, all saved by the bot AND the userbot on one
box). The owner report 2026-12-06 was WinError 32 eight times:
the old per-store save wrote a FIXED ".tmp" then replaced it, so
a sibling's open handle made both the tmp write and the replace
fail on Windows, and the raise killed the group turn.

The discipline: a UNIQUE tmp per call (mkstemp — two processes
never share a tmp name) + flush + fsync + os.replace + directory
fsync (so the rename itself is durable), with a bounded retry
when the replace hits a held file. The lock holder releases in
milliseconds (a read or a save), so five retries over ~1.5s cover
it. A lock that never clears still raises — a save that silently
swallowed the error would lie about durability (the in-memory
data survives to the next save; the caller decides what a failed
durable write means for its turn).

Also here: :func:`file_lock`, the cross-process mutex every
load-mutate-save JSON store (and the migration runner) shares —
``flock`` on POSIX, ``msvcrt.locking`` on Windows, and an
``O_EXCL`` lockfile with stale-breaking where neither exists.
Re-entrant per thread, so nested locked sections in one process
do not self-deadlock.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

__all__ = ["atomic_write_json", "file_lock", "fsync_dir",
           "VersionConflict", "file_version"]

#: Backoff between replace retries. The holder is a sibling's
#: read or save — milliseconds, not seconds.
_RETRY_DELAYS_S = (0.05, 0.1, 0.2, 0.4, 0.8)


class VersionConflict(RuntimeError):
    """The file changed since the caller's expected version."""


def fsync_dir(path: str | os.PathLike[str]) -> None:
    """Fsync a directory so a rename inside it survives a crash.

    Best-effort: Windows cannot open a directory this way, and some
    filesystems refuse — durability there rests on the file fsync +
    atomic replace. Every leg swallows OSError (open, fsync, and
    close): a close failure must not fail a write whose payload is
    already durable.

    Canonical home (slice 64): this is the single implementation.
    ``nomorals.storage.db`` re-exports it for backwards
    compatibility — import from here in new code.
    """
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:  # noqa: BLE001 — best-effort dir fsync; the write already landed
        pass
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def file_version(path: str | Path) -> str | None:
    """Content hash identifying the file's current version (None absent)."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


# ── cross-process file lock ────────────────────────────────────────────────

_LOCK_REGISTRY: dict[str, tuple[int, int, Any]] = {}
_LOCK_REGISTRY_GUARD = threading.Lock()


@contextlib.contextmanager
def file_lock(lock_path: str | Path, *, timeout_s: float = 60.0,
              stale_s: float = 300.0) -> Iterator[None]:
    """Exclusive cross-process lock on ``lock_path`` (created if absent).

    ``timeout_s=0`` means wait forever (no cap unless the caller asks
    for one). ``stale_s`` only governs the O_EXCL fallback (neither
    flock nor msvcrt): a lockfile older than that is broken, since its
    holder is presumed dead; 0 disables stale-breaking. Re-entrant
    for the holding thread.
    """
    path = Path(lock_path)
    key = str(path.resolve()) if path.parent.exists() else str(path.absolute())
    ident = threading.get_ident()
    with _LOCK_REGISTRY_GUARD:
        held = _LOCK_REGISTRY.get(key)
        if held is not None and held[0] == ident:
            _LOCK_REGISTRY[key] = (ident, held[1] + 1, held[2])
            nested = True
        else:
            nested = False
    if nested:
        try:
            yield
        finally:
            with _LOCK_REGISTRY_GUARD:
                cur = _LOCK_REGISTRY.get(key)
                if cur is not None:
                    _LOCK_REGISTRY[key] = (cur[0], cur[1] - 1, cur[2])
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = None if not timeout_s else time.monotonic() + timeout_s
    release = _acquire(path, deadline, stale_s)
    with _LOCK_REGISTRY_GUARD:
        _LOCK_REGISTRY[key] = (ident, 1, release)
    try:
        yield
    finally:
        with _LOCK_REGISTRY_GUARD:
            _LOCK_REGISTRY.pop(key, None)
        release()


def _acquire(path: Path, deadline: float | None, stale_s: float):
    """Take the OS lock; return a release callable. Raises TimeoutError."""
    if fcntl is not None or msvcrt is not None:
        handle = open(path, "a+b")
        try:
            while True:
                try:
                    if fcntl is not None:
                        fcntl.flock(handle.fileno(),
                                    fcntl.LOCK_EX | fcntl.LOCK_NB)
                    else:  # msvcrt: lock first byte, non-blocking
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"could not acquire lock on {path} in time; "
                            "another process is probably holding it")
                    time.sleep(0.05)
        except BaseException:
            handle.close()
            raise

        def _release() -> None:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                else:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            finally:
                handle.close()
        return _release
    # Fallback: O_EXCL lockfile with stale break (holder presumed dead
    # past stale_s; the file carries pid + epoch for forensics).
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.time()}\n".encode())
            os.close(fd)
            break
        except FileExistsError:
            if stale_s:
                try:
                    age = time.time() - path.stat().st_mtime
                except OSError:
                    age = 0.0
                if age > stale_s:
                    with contextlib.suppress(OSError):
                        path.unlink()
                    continue
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(
                    f"could not acquire lock on {path} in time; "
                    "another process is probably holding it")
            time.sleep(0.05)

    def _release_excl() -> None:
        with contextlib.suppress(OSError):
            path.unlink()
    return _release_excl


def atomic_write_json(path: str | Path, payload: Any, *,
                      retries: int = 5,
                      indent: int | None = 1,
                      sort_keys: bool = False,
                      default: Any = None,
                      lock: bool = False,
                      lock_timeout_s: float = 60.0,
                      expected_version: str | None = None) -> str:
    """Write ``payload`` (any JSON value) atomically; return its version.

    Unique tmp + flush + fsync + replace + directory fsync, retrying
    a held destination. Raises the last PermissionError when the lock
    never clears. ``lock=True`` holds :func:`file_lock` on
    ``<path>.lock`` across the write (pair it with the same lock on
    the load side for load-mutate-save). ``expected_version`` (from
    :func:`file_version`, or a previous return value) makes the write
    fail with :class:`VersionConflict` if the file changed since —
    optimistic concurrency for stores that cannot hold a lock across
    the whole mutation.
    """
    target = Path(path)
    if lock:
        with file_lock(str(target) + ".lock", timeout_s=lock_timeout_s):
            return atomic_write_json(
                target, payload, retries=retries, indent=indent,
                sort_keys=sort_keys, default=default,
                expected_version=expected_version)
    if expected_version is not None \
            and file_version(target) != expected_version:
        raise VersionConflict(
            f"{target} changed since version {expected_version[:12]}…; "
            "reload and retry the mutation")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".",
                               dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=indent,
                      sort_keys=sort_keys, default=default)
            fh.flush()
            os.fsync(fh.fileno())
        version = file_version(tmp)
        last_exc: PermissionError | None = None
        for attempt in range(retries + 1):
            try:
                os.replace(tmp, target)
                break
            except PermissionError as exc:
                last_exc = exc
                if attempt >= retries:
                    raise
                time.sleep(_RETRY_DELAYS_S[
                    min(attempt, len(_RETRY_DELAYS_S) - 1)])
        else:  # pragma: no cover - the loop raises or breaks
            raise last_exc  # type: ignore[misc]
        fsync_dir(target.parent)
        return version or ""
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
