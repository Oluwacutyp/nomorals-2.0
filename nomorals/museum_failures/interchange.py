"""Museum failures interchange department: export/import/ack.

Move the ledger between machines and runs without losing truth:
schema-versioned export bundles (failures + ever-count +
acknowledgements), import with optional dedup and malformed-row
accounting, and the acknowledgement workflow (the owner marks a
fingerprint seen; it stays in the ledger and in every report,
flagged — acknowledgement is never deletion or suppression).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable

from . import state as _s
from .ledger import export_failures
from .model import FAILURE_SCHEMA, Failure
from .state import DEPARTMENT, _ensure_loaded, record_outcome
from .writer import _mark_dirty, flush

__all__ = [
    "acknowledge", "acknowledged", "export_bundle",
    "import_failures", "unacknowledge",
]

BUNDLE_SCHEMA = 1


def acknowledge(fingerprint: str) -> dict[str, Any]:
    """Mark a fingerprint seen by the owner (never deletes it)."""
    if not isinstance(fingerprint, str):
        raise TypeError("fingerprint must be a string")
    fp = fingerprint.strip()
    if not fp:
        raise ValueError("acknowledge needs a fingerprint")
    with _s._lock:
        _ensure_loaded()
        known = any(f.fingerprint == fp for f in _s._ledger)
        _s._acknowledged[fp] = time.time()
    record_outcome("acknowledge", True,
                   detail=f"fingerprint={fp} known={known}")
    return {"department": DEPARTMENT, "fingerprint": fp,
            "acknowledged": True, "known_in_ledger": known}


def unacknowledge(fingerprint: str) -> bool:
    """Clear an acknowledgement; returns whether one existed."""
    if not isinstance(fingerprint, str):
        raise TypeError("fingerprint must be a string")
    with _s._lock:
        existed = _s._acknowledged.pop(fingerprint, None)
    return existed is not None


def acknowledged() -> dict[str, float]:
    """Acknowledged fingerprints -> acknowledgement time."""
    with _s._lock:
        return dict(_s._acknowledged)


def export_bundle(path: str | None = None, *,
                  limit: int | None = None) -> dict[str, Any]:
    """Schema-versioned export bundle, optionally written to disk.

    The write is atomic (tmp + replace + fsync) and the bundle
    carries the ever-count and acknowledgements alongside the
    failures, so an import elsewhere restores the whole truth.
    """
    if path is not None and not isinstance(path, (str, os.PathLike)):
        raise TypeError("path must be a path string or None")
    if isinstance(path, str) and not path.strip():
        raise ValueError("path must not be blank")
    if limit is not None and (isinstance(limit, bool)
                              or not isinstance(limit, int)):
        raise TypeError("limit must be an int or None")
    with _s._lock:
        _ensure_loaded()
        total = _s._total
        acks = dict(_s._acknowledged)
    bundle: dict[str, Any] = {
        "schema": BUNDLE_SCHEMA,
        "failure_schema": FAILURE_SCHEMA,
        "department": DEPARTMENT,
        "exported_at": time.time(),
        "total_ever": total,
        "acknowledged": acks,
        "failures": export_failures(limit),
    }
    if path:
        target = Path(path).expanduser()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.tmp-{os.getpid()}")
            tmp.write_text(json.dumps(bundle, indent=2,
                                      sort_keys=True),
                           encoding="utf-8")
            with open(tmp, "r+b") as handle:
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        except OSError as exc:
            record_outcome("export_bundle", False,
                           detail=f"errored: {exc}", status="errored")
            raise
        bundle["path"] = str(target)
    record_outcome("export_bundle", True,
                   detail=f"failures={len(bundle['failures'])}")
    return bundle


def import_failures(rows: Iterable[dict[str, Any]], *,
                    dedup: bool = True,
                    total_ever: int | None = None,
                    ) -> dict[str, Any]:
    """Import failure rows (export shape) into the ledger.

    Malformed rows are counted and skipped, never fatal. With
    ``dedup`` (default), rows already present by
    (ts, site, type, message) are not double-counted — importing
    the same bundle twice is a no-op. Imported failures do not
    re-teach department learning as new failures; the import
    itself records one true outcome.
    """
    if isinstance(rows, (str, dict)):
        raise TypeError("rows must be an iterable of failure "
                        "objects, not a bare string or object")
    if not isinstance(dedup, bool):
        raise TypeError("dedup must be a boolean")
    if total_ever is not None and (isinstance(total_ever, bool)
                                   or not isinstance(total_ever, int)
                                   or total_ever < 0):
        raise TypeError("total_ever must be an int >= 0 or None")
    imported = skipped_malformed = skipped_duplicate = 0
    with _s._lock:
        _ensure_loaded()
        seen = {(f.ts, f.site, f.exc_type, f.message)
                for f in _s._ledger} if dedup else set()
        fresh: list[Failure] = []
        for row in rows:
            failure = Failure.from_dict(row) \
                if isinstance(row, dict) else None
            if failure is None:
                skipped_malformed += 1
                continue
            key = (failure.ts, failure.site, failure.exc_type,
                   failure.message)
            if dedup and key in seen:
                skipped_duplicate += 1
                continue
            seen.add(key)
            fresh.append(failure)
        # Ledger order is chronological; imported rows merge in.
        _s._ledger.extend(fresh)
        merged = sorted(_s._ledger, key=lambda f: f.ts)
        _s._ledger.clear()
        _s._ledger.extend(merged)
        cap = _s._max_failures()
        if cap > 0:
            while len(_s._ledger) > cap:
                _s._ledger.popleft()
        imported = len(fresh)
        _s._total += imported
        if total_ever is not None:
            _s._total = max(_s._total, total_ever)
        total = _s._total
    if imported:
        _mark_dirty()
        flush(timeout=10.0)
    record_outcome(
        "import_failures", skipped_malformed == 0,
        detail=f"imported={imported} malformed={skipped_malformed} "
               f"duplicates={skipped_duplicate}",
        status=None if skipped_malformed == 0 else "errored")
    return {"department": DEPARTMENT, "imported": imported,
            "skipped_malformed": skipped_malformed,
            "skipped_duplicate": skipped_duplicate,
            "total_ever": total}
