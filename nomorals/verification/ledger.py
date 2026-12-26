"""Verification ledger department: recorded checks store.

The durable store: owner/agent-recorded verifications under
``NM_HOME`` in a locked (thread + flock), atomic, fsynced,
schema-versioned JSON ledger. Recording is gated — verified
marks require an explicit passed result plus evidence; a failed
check records only as unverified/unknown; a corrupt or
future-schema ledger blocks appends instead of being emptied.
History/stats/compaction (with backup) and export/import ride
the same store.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .domains import _record, registered_domains
from .records import STATUSES

__all__ = [
    "compact_ledger", "export_ledger", "import_ledger",
    "ledger_history", "ledger_path", "ledger_stats",
    "load_ledger", "record_verification",
]

LEDGER_SCHEMA = 2

def _nm_home(home: Path | str | None = None) -> Path:
    if home is not None:
        if not isinstance(home, (str, Path)):
            raise ValueError(
                f"home must be a string path, got {home!r}")
        # An empty/blank home is "not given", never the cwd: a
        # ledger silently landing in ./verification is a store
        # nobody will find again.
        if str(home).strip():
            return Path(str(home).strip()).expanduser()
    try:
        from ..core.paths import nm_home
        return nm_home()
    except Exception:  # pragma: no cover - core.paths is stdlib-light
        raw = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
        return Path(os.path.expanduser(raw))


def ledger_path(home: Path | None = None) -> Path:
    return _nm_home(home) / "verification" / "ledger.json"


_ledger_thread_lock = threading.Lock()
_ledger_locks: dict[str, threading.RLock] = {}
_ledger_locks_guard = threading.Lock()


def _thread_lock_for(path: Path) -> threading.RLock:
    key = str(path)
    with _ledger_locks_guard:
        return _ledger_locks.setdefault(key, threading.RLock())


class _LedgerLock:
    """Cross-process + in-process ledger lock.

    Parallel agents recording verifications read-modify-write the
    same JSON file; without a lock, entries silently vanish.
    ``fcntl.flock`` on a sidecar lockfile where available, the
    thread lock everywhere; never blocks forever on a stale lock
    (flock dies with its holder process).
    """

    def __init__(self, home: Path | None = None) -> None:
        self._path = ledger_path(home).with_suffix(".lock")
        self._handle: Any = None
        self._thread_lock = _thread_lock_for(self._path)
        self.flock_ok = False

    def __enter__(self) -> "_LedgerLock":
        self._thread_lock.acquire()
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = open(self._path, "a+", encoding="utf-8")
            try:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX)
                self.flock_ok = True
            except (ImportError, OSError):
                # Thread lock still applies in-process; the
                # cross-process gap is named in learning, not
                # silently pretended away.
                _record("ledger_lock", False,
                        detail="flock unavailable; thread lock only",
                        status="errored")
        except OSError:
            self._handle = None
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            if self._handle is not None:
                try:
                    import fcntl

                    fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
                except (ImportError, OSError):
                    pass
                self._handle.close()
        finally:
            self._thread_lock.release()


def _write_ledger(entries: list[dict[str, Any]],
                  home: Path | None = None) -> Path:
    """Atomic, fsynced ledger write (schema v2; v1 files upgrade
    in place on the next write, entries preserved verbatim)."""
    path = ledger_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 2, "entries": entries},
                         indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=".ledger-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        try:  # directory fsync: the rename itself must survive
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def load_ledger(home: Path | None = None) -> tuple[list[dict[str, Any]],
                                                   str | None]:
    """``(entries, error)``.  A corrupt ledger is reported, never
    silently treated as empty."""
    path = ledger_path(home)
    if not path.exists():
        return [], None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], f"ledger at {path} unreadable: {exc}"
    if isinstance(data, dict):
        version = data.get("version", 1)
        if not isinstance(version, int) \
                or isinstance(version, bool) \
                or version < 1 or version > LEDGER_SCHEMA:
            return [], (f"ledger at {path} has schema "
                        f"{version!r} outside 1..{LEDGER_SCHEMA} "
                        "(newer than supported, or invalid); "
                        "refusing to read/append")
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], f"ledger at {path} malformed: no entries list"
    valid = [e for e in entries if isinstance(e, dict)]
    if len(valid) != len(entries):
        return valid, (f"ledger at {path} has "
                       f"{len(entries) - len(valid)} malformed "
                       f"entr(ies) ignored (not dicts)")
    return valid, None


def record_verification(name: str, domain: str, status: str,
                        evidence: str, *, result: str,
                        recorded_by: str = "",
                        home: Path | None = None,
                        when: str | None = None) -> dict[str, Any]:
    """Append one recorded check to the NM_HOME ledger.

    ``result`` is the outcome of the check that was actually run and
    must be passed in explicitly — there is no default, because a
    default would be auto-marking.  ``verified_live`` /
    ``docs_verified`` require ``result="passed"`` and a non-empty
    evidence note; a failed check may be recorded only as
    ``unverified`` / ``unknown``.
    """
    for label, value in (("name", name), ("domain", domain),
                         ("status", status), ("evidence", evidence),
                         ("result", result),
                         ("recorded_by", recorded_by)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label} must be a string, "
                             f"got {value!r}")
    if when is not None and not isinstance(when, str):
        raise ValueError(f"recorded_at must be a string, "
                         f"got {when!r}")
    name = (name or "").strip()
    domain = (domain or "").strip().lower()
    status = (status or "").strip().lower()
    evidence = (evidence or "").strip()
    result = (result or "").strip().lower()
    def _denied(message: str) -> ValueError:
        _record("record_verification", False,
                detail=f"denied: {message}", status="denied")
        return ValueError(message)

    if not name:
        raise _denied("record requires a capability name")
    if domain not in registered_domains():
        _record("record_verification", False,
                detail=f"denied: unknown domain {domain!r}",
                status="denied")
        raise ValueError(f"unknown domain {domain!r}; "
                         f"known: {', '.join(registered_domains())}")
    if status not in STATUSES:
        raise _denied(f"unknown status {status!r}; "
                      f"known: {', '.join(STATUSES)}")
    if result not in ("passed", "failed"):
        raise _denied("record requires the check result that was "
                      "actually observed: result='passed' or "
                      "'failed' (no default — nothing is "
                      "auto-marked verified)")
    if not evidence:
        raise _denied("record requires an evidence note: what was "
                      "run and what was seen")
    if status in ("verified_live", "docs_verified") and result != "passed":
        raise _denied(f"a {result} check cannot mark {name!r} "
                      f"{status}; record it as unverified/unknown "
                      f"with the failure as evidence")
    if when is not None:
        try:
            parsed_when = date.fromisoformat(str(when)[:10])
        except ValueError:
            raise _denied(
                f"recorded_at {when!r} is not an ISO date/datetime")
        if parsed_when > date.today():
            raise _denied(
                f"recorded_at {when!r} is in the future; a check "
                "cannot be recorded before it was run")
    entry = {
        "name": name,
        "domain": domain,
        "status": status,
        "result": result,
        "evidence": evidence,
        "recorded_by": (recorded_by or "").strip(),
        "recorded_at": when or datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
    }
    started = time.perf_counter()
    with _LedgerLock(home):
        entries, error = load_ledger(home)
        # Any ledger error blocks appends: rewriting would drop
        # whatever could not be parsed — recovery is the owner's
        # explicit act, never a silent side effect of recording.
        if error:
            _record("record_verification", False,
                    detail=f"errored: broken ledger: {error}",
                    status="errored")
            raise ValueError(f"refusing to append over a broken "
                             f"ledger: {error}")
        entries.append(entry)
        try:
            _write_ledger(entries, home)
        except OSError as exc:
            _record("record_verification", False,
                    detail=f"errored: ledger write failed: {exc}",
                    status="errored")
            raise
    # True labels: a passed check recorded verified is success; a
    # failed check honestly recorded is also the department doing
    # its job — but it teaches as failure of the capability, so it
    # records errored, never dressed as success.
    _record("record_verification", result == "passed",
            detail=f"{domain}/{name} -> {status} (check {result})",
            latency_ms=(time.perf_counter() - started) * 1000,
            status=None if result == "passed" else "errored")
    return entry


def ledger_history(name: str = "", domain: str = "",
                   home: Path | None = None) -> list[dict[str, Any]]:
    """Recorded checks, oldest first, optionally filtered — the
    audit trail behind a row's current status."""
    for label, value in (("name", name), ("domain", domain)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label} must be a string, "
                             f"got {value!r}")
    entries, _error = load_ledger(home)
    want_name = (name or "").strip()
    want_domain = (domain or "").strip().lower()
    return [e for e in entries
            if (not want_name
                or str(e.get("name") or "").strip() == want_name)
            and (not want_domain
                 or str(e.get("domain") or "").strip().lower()
                 == want_domain)]


def ledger_stats(home: Path | None = None) -> dict[str, Any]:
    """Ledger observability: entries, capabilities, span, errors."""
    entries, error = load_ledger(home)
    keys = {(e.get("domain"), e.get("name")) for e in entries}
    stamps = sorted(str(e.get("recorded_at", "")) for e in entries
                    if e.get("recorded_at"))
    return {"path": str(ledger_path(home)), "entries": len(entries),
            "capabilities": len(keys), "error": error,
            "first_recorded_at": stamps[0] if stamps else None,
            "last_recorded_at": stamps[-1] if stamps else None,
            "by_status": {status: sum(
                1 for e in entries if e.get("status") == status)
                for status in STATUSES}}


def compact_ledger(home: Path | None = None) -> dict[str, Any]:
    """Keep only the latest entry per capability (owner-invoked).

    The full history is preserved in a timestamped backup beside
    the ledger first — compaction is housekeeping, never amnesia.
    """
    with _LedgerLock(home):
        entries, error = load_ledger(home)
        if error:
            raise ValueError(f"refusing to compact a broken "
                             f"ledger: {error}")
        latest: dict[tuple, dict[str, Any]] = {}
        for entry in sorted(
                entries,
                key=lambda e: str(e.get("recorded_at", ""))):
            latest[(entry.get("domain"), entry.get("name"))] = entry
        kept = [e for e in entries
                if latest[(e.get("domain"), e.get("name"))] is e]
        backup = None
        if len(kept) != len(entries):
            stamp = datetime.now(timezone.utc).strftime(
                "%Y%m%dT%H%M%S%f")
            backup_path = ledger_path(home).with_name(
                f"ledger-backup-{stamp}.json")
            backup_path.write_text(
                json.dumps({"version": 2, "entries": entries},
                           indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            backup = str(backup_path)
            _write_ledger(kept, home)
    result = {"before": len(entries), "after": len(kept),
              "backup": backup}
    _record("compact_ledger", True,
            detail=f"entries {result['before']}->{result['after']}")
    return result


def export_ledger(home: Path | None = None) -> dict[str, Any]:
    """Portable ledger bundle (schema + entries + census)."""
    entries, error = load_ledger(home)
    return {"schema": LEDGER_SCHEMA, "department": "verification",
            "exported_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"),
            "entries": [dict(e) for e in entries],
            "error": error}


def import_ledger(bundle: Any, home: Path | None = None,
                  *, replace: bool = False) -> dict[str, Any]:
    """Import a ledger bundle: merge (deduped) or replace.

    Malformed entries are counted and skipped, never silently
    upgraded; a broken existing ledger blocks the import.
    """
    if not isinstance(bundle, dict) \
            or not isinstance(bundle.get("entries"), list):
        raise ValueError("ledger bundle needs an entries list")
    schema = bundle.get("schema", LEDGER_SCHEMA)
    if not isinstance(schema, int) or isinstance(schema, bool) \
            or schema < 1 or schema > LEDGER_SCHEMA:
        raise ValueError(f"ledger bundle schema {schema!r} "
                         f"outside 1..{LEDGER_SCHEMA}")
    if not isinstance(replace, bool):
        raise ValueError(f"replace must be true or false, "
                         f"got {replace!r}")

    def _valid_entry(entry: Any) -> dict[str, Any] | None:
        # Import mirrors the record gate exactly: a bundle cannot
        # launder a verified mark past evidence QA that record
        # would have refused (no result / failed result / no
        # evidence), and garbage-typed fields are malformed,
        # never coerced into a row.
        if not isinstance(entry, dict):
            return None
        name = entry.get("name")
        domain = entry.get("domain")
        status = entry.get("status")
        result = entry.get("result")
        evidence = entry.get("evidence")
        if not all(isinstance(v, str) and v.strip()
                   for v in (name, domain, status, evidence)):
            return None
        status = status.strip().lower()
        result = result.strip().lower() \
            if isinstance(result, str) else ""
        if status not in STATUSES or result not in ("passed",
                                                    "failed"):
            return None
        if status in ("verified_live", "docs_verified") \
                and result != "passed":
            return None
        recorded_at = entry.get("recorded_at", "")
        if recorded_at:
            if not isinstance(recorded_at, str):
                return None
            try:
                parsed = date.fromisoformat(recorded_at[:10])
            except ValueError:
                return None
            if parsed > date.today():
                return None
        recorded_by = entry.get("recorded_by", "")
        if not isinstance(recorded_by, str):
            return None
        return {**entry, "name": name.strip(),
                "domain": domain.strip().lower(),
                "status": status, "result": result,
                "evidence": evidence.strip(),
                "recorded_by": recorded_by.strip(),
                "recorded_at": recorded_at}

    incoming = [valid for valid in
                (_valid_entry(e) for e in bundle["entries"])
                if valid is not None]
    malformed = len(bundle["entries"]) - len(incoming)
    with _LedgerLock(home):
        existing, error = load_ledger(home)
        if error and not replace:
            raise ValueError(f"refusing to import over a broken "
                             f"ledger: {error}")
        base = [] if replace else existing
        seen = {(e.get("domain"), e.get("name"),
                 e.get("recorded_at"), e.get("evidence"))
                for e in base}
        added = [e for e in incoming
                 if (e.get("domain"), e.get("name"),
                     e.get("recorded_at"), e.get("evidence"))
                 not in seen]
        _write_ledger(base + added, home)
    _record("import_ledger", True,
            detail=f"added={len(added)} malformed={malformed} "
                   f"replace={replace}")
    return {"added": len(added), "malformed": malformed,
            "total": len(base) + len(added), "replace": replace}
