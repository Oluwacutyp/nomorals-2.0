"""Cached per-file source facts for package-wide audits.

Several audits (env-key readers, package reachability, orphan
handlers, …) need facts from every Python file in the package —
~4,000 files / 94 MB.  Parsing all of it per audit, per process,
made single tests eat whole suite-chunk budgets (wave 67: the
env-key audit alone exceeded 300 s wall under load).

This module is the shared bargain, modelled on ``.pyc`` caching:
per-file facts are cached on disk keyed by (size, mtime_ns) with a
content-hash revalidation when the stat changed, so a repeat audit
stats files instead of parsing them.  The cache is an optimisation
only — a missing/corrupt cache is a cold scan, and every entry is
revalidated against the file before use.  Facts must be small and
JSON-serialisable; the extractor decides what an audit needs.

Wave 68 hardening, from the two timeout chunks' slow leaves
(66 test files still ran their own uncached ``rglob`` audits):

* **Negative entries are cached.**  A file the prefilter rejects,
  or whose extractor returns ``None``, used to be re-read in full
  on every audit just to reject it again — for a narrow audit
  that is most of the 94 MB, every time.  ``None`` facts are now
  stored (and excluded from the result), so a warm audit only
  stats.
* **Entries are root-scoped and writes merge.**  The same cache
  file serves the repo, campaign snapshots and scratch copies;
  keying by relative path alone let one root's audit evict (or
  collide with) another's, and parallel writers (the nested
  infrastructure suites share one cache home) replaced each
  other's entries wholesale.  Keys now carry a root fingerprint,
  and the write path re-reads and merges under a short lock, so
  concurrent audits accumulate instead of thrashing.
* **The parsed cache is memoised in-process** keyed by the cache
  file's (mtime_ns, size): repeat audits in one process do not
  re-parse a multi-MB JSON index each call.
* :func:`python_files` is the shared tree walk (``os.scandir``
  with pruned ``__pycache__``/``.git``) replacing per-audit
  ``Path.rglob`` walks, and :func:`cached_word_presence` is the
  two-phase word-index shape several guards hand-rolled (derive
  candidate names from a first cached pass, then ask which files
  mention them — without caching every identifier in the tree).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = ["cached_file_facts", "cached_word_counts",
           "cached_word_presence",
           "cache_dir", "python_files"]


def cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache")
    return Path(root) / "nomorals"


def python_files(root: Path,
                 skip_parts: Iterable[str] = ("__pycache__", ".git")
                 ) -> list[Path]:
    """Sorted ``*.py`` files under ``root``, pruned walk.

    ``Path.rglob`` stats its way through ``__pycache__`` and
    ``.git`` too; this walk prunes skipped directories before
    descending and never follows symlinks, so the listing costs
    one ``scandir`` per real directory.
    """
    skip = set(skip_parts)
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        for name in filenames:
            if name.endswith(".py"):
                out.append(Path(dirpath) / name)
    return sorted(out)


def _root_id(root: Path) -> str:
    try:
        resolved = str(root.resolve())
    except OSError:
        resolved = str(root)
    return hashlib.sha256(resolved.encode()).hexdigest()[:16]


# Parsed cache JSON, memoised per cache file: path -> (mtime_ns,
# size, entries).  Validated against the file stat on every use,
# so a writer in another process is picked up immediately.
_LOADED: dict[str, tuple[int, int, dict]] = {}

_ENTRY_KEY_RE = re.compile(r"^[0-9a-f]{16}:")


def _load_cache(cache_path: Path) -> dict[str, list]:
    try:
        stat = cache_path.stat()
    except OSError:
        return {}
    memo = _LOADED.get(str(cache_path))
    if memo is not None and memo[0] == stat.st_mtime_ns \
            and memo[1] == stat.st_size:
        return memo[2]
    try:
        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    _LOADED[str(cache_path)] = (stat.st_mtime_ns, stat.st_size, loaded)
    return loaded


def _store_cache(cache_path: Path, root_id: str,
                 fresh: dict[str, list]) -> None:
    """Merge ``fresh`` (this root's entries) into the cache file.

    Other roots' (and subset audits') entries survive.  The merge runs
    under a short exclusive lockfile so parallel audits sharing a
    cache home accumulate entries instead of last-writer-wins
    evicting each other; if the lock cannot be had quickly the
    write is skipped — the cache is an optimisation, never a
    correctness dependency, and blocking an audit on it would
    trade the disease for the cure.
    """
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    lock_path = cache_path.with_name(cache_path.name + ".lock")
    lock_fd = None
    deadline = time.monotonic() + 2.0
    while True:
        try:
            lock_fd = os.open(lock_path,
                              os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            # A crashed writer leaves its lock behind; steal a
            # lock that is clearly stale rather than never
            # writing again.
            try:
                if time.time() - lock_path.stat().st_mtime > 30:
                    lock_path.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)
        except OSError:
            return
    try:
        # Merge, never prune by absence: an audit may visit a
        # subset of a root's files (one module, one package), and
        # its absence from this call says nothing about the rest.
        # Stale entries are harmless — every hit is revalidated
        # against the file's stat/content before use.
        merged = {
            key: entry for key, entry in _load_cache(cache_path).items()
            if _ENTRY_KEY_RE.match(key)
        }
        merged.update(fresh)
        tmp = cache_path.with_name(
            f"{cache_path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(merged), encoding="utf-8")
        os.replace(tmp, cache_path)
        try:
            stat = cache_path.stat()
            _LOADED[str(cache_path)] = (
                stat.st_mtime_ns, stat.st_size, merged)
        except OSError:
            _LOADED.pop(str(cache_path), None)
    except OSError:
        pass
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        try:
            lock_path.unlink()
        except OSError:
            pass


def cached_file_facts(
    name: str,
    root: Path,
    paths: Iterable[Path],
    *,
    prefilter: "re.Pattern[bytes] | None",
    extract: Callable[[Path, bytes], Any],
) -> dict[str, Any]:
    """Facts per file (keyed by path relative to ``root``).

    ``prefilter`` is a bytes regex a file must match to be worth
    extracting (files that cannot contribute facts are skipped
    without parsing); ``extract(path, raw)`` returns JSON-able
    facts or ``None`` for "no facts in this content".  Both kinds
    of ``None`` are cached as negative entries, so a warm audit
    stats files instead of re-reading them to reject them again.
    ``name`` namespaces the on-disk cache — bump it when the
    extractor's meaning changes.
    """
    cache_path = cache_dir() / f"source-index-{name}-v1.json"
    root_id = _root_id(root)
    cache = _load_cache(cache_path)

    fresh: dict[str, list] = {}
    facts: dict[str, Any] = {}
    dirty = False
    for path in paths:
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = str(path)
        key = f"{root_id}:{rel}"
        entry = cache.get(key)
        try:
            stat = path.stat()
        except OSError:
            continue
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[0] == stat.st_size \
                and entry[1] == stat.st_mtime_ns:
            fresh[key] = entry
            if entry[3] is not None:
                facts[rel] = entry[3]
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        digest = hashlib.sha256(raw).hexdigest()
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[2] == digest:
            found = entry[3]
        elif prefilter is not None and not prefilter.search(raw):
            found = None
        else:
            found = extract(path, raw)
        dirty = True
        fresh[key] = [stat.st_size, stat.st_mtime_ns, digest, found]
        if found is not None:
            facts[rel] = found

    if dirty:
        _store_cache(cache_path, root_id, fresh)
    return facts


def cached_word_counts(
    name: str,
    root: Path,
    paths: Iterable[Path],
    words: Iterable[str],
) -> dict[str, dict[str, int]]:
    """Occurrences of each of ``words`` as a whole identifier, per file.

    The two-phase guard shape: a first cached pass derives a
    candidate name set (dead constants, removed classes, …), then
    this answers "mentioned anywhere else, how often?" without
    building (or caching) a full identifier index of the tree.
    The word set is hashed into the cache namespace, so a changed
    candidate set can never be served facts extracted for a
    different one.  Returns ``{relative path: {word: count}}``
    for files mentioning at least one word.
    """
    wanted = sorted(set(words))
    if not wanted:
        return {}
    digest = hashlib.sha256(
        "\0".join(wanted).encode()).hexdigest()[:12]
    wanted_bytes = {w.encode() for w in wanted}
    ident_re = re.compile(rb"[A-Za-z_][A-Za-z0-9_]*")

    def extract(_path: Path, raw: bytes) -> dict[str, int] | None:
        # One identifier pass intersected with the candidate set.
        # An alternation regex over hundreds of candidate names
        # was measured slower than the uncached word index it
        # replaced (wave 68 cold scan); this is the same single
        # C-speed pass the hand-rolled guards used, and the
        # result (including negatives) is cached, so warm audits
        # only stat.
        counts: dict[str, int] = {}
        for word in ident_re.findall(raw):
            if word in wanted_bytes:
                name = word.decode()
                counts[name] = counts.get(name, 0) + 1
        return counts or None

    return cached_file_facts(
        f"{name}-words-{digest}", root, paths,
        prefilter=None, extract=extract)


def cached_word_presence(
    name: str,
    root: Path,
    paths: Iterable[Path],
    words: Iterable[str],
) -> dict[str, list[str]]:
    """Which of ``words`` each file mentions (see counts variant)."""
    return {rel: sorted(counts) for rel, counts in
            cached_word_counts(name, root, paths, words).items()}
