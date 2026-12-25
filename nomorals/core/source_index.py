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
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = ["cached_file_facts", "cache_dir"]


def cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache")
    return Path(root) / "nomorals"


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
    facts or ``None`` to skip the file.  ``name`` namespaces the
    on-disk cache — bump it when the extractor's meaning changes.
    """
    cache_path = cache_dir() / f"source-index-{name}-v1.json"
    cache: dict[str, list] = {}
    try:
        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            cache = loaded
    except (OSError, ValueError):
        cache = {}

    fresh: dict[str, list] = {}
    facts: dict[str, Any] = {}
    dirty = False
    for path in paths:
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = str(path)
        entry = cache.get(rel)
        try:
            stat = path.stat()
        except OSError:
            continue
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[0] == stat.st_size \
                and entry[1] == stat.st_mtime_ns:
            fresh[rel] = entry
            facts[rel] = entry[3]
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if prefilter is not None and not prefilter.search(raw):
            continue
        digest = hashlib.sha256(raw).hexdigest()
        if isinstance(entry, list) and len(entry) == 4 \
                and entry[2] == digest:
            found = entry[3]
        else:
            found = extract(path, raw)
            if found is None:
                continue
        dirty = True
        fresh[rel] = [stat.st_size, stat.st_mtime_ns, digest, found]
        facts[rel] = found

    if set(fresh) != set(cache):
        dirty = True
    if dirty:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_name(
                f"{cache_path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(fresh), encoding="utf-8")
            os.replace(tmp, cache_path)
        except OSError:
            pass
    return facts
