"""Append-only decision journal for Devon's own trading system.

One journal every trading-system pass writes to: Pass 1 records
``market_read`` snapshots here; later passes add setup, judgment and
forecast events beside them, so validation can grade decisions against
the reads they were taken from. This is the *decision* record — the
desk's own ``trading_journal.jsonl`` (orders/fills, see
:mod:`nomorals.finance.trading_desk`) stays the execution record.

Storage is a JSONL file beside the desk journal, resolved through
:func:`nomorals.finance.budgets.finance_paths` — the same pattern the
desk uses, so no storage migration is needed and the file rides the
runtime settings home. Records are plain dicts with an ``event`` kind
and a ``ts`` epoch; readers tolerate torn/corrupt lines (an append
interrupted by a crash loses at most its own record, never the file).

Corrupt-line contract (wave-14G, live-log fix — the old reader warned
once per corrupt line on *every* read, 10x in 7s, and parsed the whole
unbounded file before applying ``limit``):

* **Tail-bounded reads** — :func:`read_events` / :func:`latest_event`
  scan backwards in chunks and stop as soon as the limit (or the
  match) is satisfied. Memory is bounded by the chunk plus the
  records actually returned; the limit is applied *during* the scan,
  never after parsing an unbounded file. ``limit=None``/``0`` keeps
  the owner's unlimited semantics (still chunked, still aggregated).
* **Aggregated, rate-limited warnings** — corrupt lines met during a
  scan produce ONE warning per read naming the count and the line
  numbers, and repeat warnings for the same file state (inode, size,
  mtime) are suppressed for
  ``NM_FINANCE_JOURNAL_WARN_SUPPRESS_S`` seconds (default 600;
  ``0`` = warn on every read, owner override). A changed file warns
  again immediately — new corruption is never swallowed by the
  suppression of old corruption.
* **Quarantine / repair surface, never silent deletion** —
  :func:`inspect_journal` names every corrupt line (line, offset,
  reason, preview); :func:`quarantine_corrupt` moves corrupt lines
  byte-exact into a sidecar quarantine file before rewriting the
  journal without them; :func:`repair_journal` first tries to
  salvage each corrupt line (trailing comma, embedded JSON object,
  Python-literal dict, lossy decode) and quarantines whatever it
  cannot salvage, recording the original raw line either way;
  :func:`restore_quarantine` appends quarantined lines back.
  Owner data is preserved on every path, including aborts.
* **Autonomy bound** — quarantine/repair never lock the owner or
  Devon out of her data: the sidecar sits beside the journal with
  the journal's own permissions, every moved line is inspectable
  and restorable, and no verb deletes anything.

* **Department learning, true labels** — a corrupt-line warning and
  every quarantine/repair/restore outcome record into the finance
  department learning ledger (counts only, never record content):
  corruption is failure, a completed quarantine/repair is success.

Writer contract (wave-14L root-cause fix — quarantine is labelling /
recovery, never the fix; corrupt lines must not be *written*):

Root causes found in the old writer (``open("a")`` text mode +
``json.dumps(record, default=str)``, in-process lock only):

1. **Cross-process interleave** — 17 agent modules append here and
   the system runs many processes (groups, scheduler, hub), but the
   only lock was a per-process ``threading.Lock``. A buffered text
   writer splits a large record into several OS writes; two
   processes' chunks interleave into two corrupt lines.
2. **Non-strict JSON values** — ``allow_nan`` defaulted on, so a
   NaN/Infinity equity/spread/price was written as the bare tokens
   ``NaN``/``Infinity``: invalid JSON every strict parser rejects
   (Python's own ``json.loads`` masked it on read-back).
   ``default=str`` likewise silently stringified datetimes/Decimals/
   sets and lone-surrogate strings survived as ``\\udXXX`` escapes.
3. **Torn-tail amplification** — no fsync, so a crash could leave a
   partial last line; the *next* append then concatenated onto it,
   corrupting the new good record too. One torn line poisoned its
   successor on every crash.
4. **Rewrite race** — quarantine/repair checked file state, then
   ``os.replace``d; an append from another process landing between
   check and replace was silently overwritten (owner data loss).

The writer now: sanitizes/validates the record to strict JSON
*before* touching the file (non-finite floats, datetimes, Decimals,
sets, bytes, non-string keys, cycles and lone surrogates are
repaired to JSON-safe values and named in ``_journal_repairs`` on
the record; anything unrepairable raises :class:`JournalWriteError`
with the file untouched); appends the whole line as one
``O_APPEND`` write under the in-process lock *and* a cross-process
flock on a stable sidecar lockfile (the journal inode itself is
swapped by rewrite, so it cannot carry the lock); isolates a torn
tail with a leading newline in the same write, preserving the
partial line byte-exact for inspect/quarantine instead of merging
into it; and fdatasyncs before returning (plus a directory fsync
when the file is first created), so an acknowledged record survives
a crash and a crash loses at most the unacknowledged record. A
failed write rolls back to the exact prior size under the lock and
raises the named error — never a silent partial line. Quarantine/
repair/restore take the same cross-process lock, so a rewrite can
no longer overwrite a concurrent append. There is no rotation of
this journal; the rewrite swap is the only rename, and it fsyncs
the directory after replacing.
"""

from __future__ import annotations

import ast
import base64
import contextlib
import datetime
import decimal
import enum
import json
import logging
import math
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

from ..core.filelock import lock_exclusive_nb, unlock
from .budgets import finance_paths
from .limits import effective_limit

_log = logging.getLogger(__name__)

JOURNAL_FILENAME = "trading_system_journal.jsonl"

#: Reverse-scan chunk. Owner-overridable; a record larger than one
#: chunk is still found (the scan keeps walking), just more slowly.
_CHUNK_ENV = "NM_FINANCE_JOURNAL_CHUNK_BYTES"
_WARN_SUPPRESS_ENV = "NM_FINANCE_JOURNAL_WARN_SUPPRESS_S"
_DEFAULT_WARN_SUPPRESS_S = 600.0

# Per-path in-process locks: appends never interleave with a
# quarantine/repair rewrite from this process. Cross-process safety
# is the file-state check before the atomic replace (see _rewrite).
_locks_guard = threading.Lock()
_path_locks: dict[str, threading.Lock] = {}

# (resolved path, inode, size, mtime_ns) -> monotonic last warned.
_warn_state: dict[tuple[str, int, int, int], float] = {}
_warn_lock = threading.Lock()


def journal_path(settings: Any = None) -> Path:
    """The system journal path (beside the desk's order journal)."""
    _ledger_path, budgets_path = finance_paths(settings)
    return Path(budgets_path).parent / JOURNAL_FILENAME


def _resolve(settings: Any, path: str | Path | None) -> Path:
    return Path(path) if path is not None else journal_path(settings)


def _path_lock(target: Path) -> threading.Lock:
    key = str(target.resolve()) if target.parent.exists() else str(target)
    with _locks_guard:
        lock = _path_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _path_locks[key] = lock
        return lock


def _chunk_bytes() -> int:
    raw = (os.environ.get(_CHUNK_ENV) or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return 65536


def _warn_suppress_s() -> float:
    raw = (os.environ.get(_WARN_SUPPRESS_ENV) or "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return _DEFAULT_WARN_SUPPRESS_S


def _learn(action: str, success: bool, *, detail: str = "",
           status: str | None = None) -> None:
    """Finance department learning record; fail-open, counts only."""
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception as exc:  # noqa: BLE001 - learning never breaks reads
        _log.debug("trading_journal learning record unavailable: %s", exc)


# ── writer: strict serialization + atomic locked append ─────────────

class JournalWriteError(ValueError, OSError):
    """A journal record could not be written without corrupting it.

    Raised *instead of* writing: unserializable/unrepairable record,
    lock timeout, or an OS write/fsync failure (rolled back to the
    exact prior file size). The journal on disk is never left with
    a partial or non-strict-JSON line by this writer.
    """


_MAX_DEPTH = 64
_LOCK_TIMEOUT_S = 60.0


def _clean_str(text: str, path: str, repairs: list[str]) -> str:
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:  # lone surrogates from external feeds
        repairs.append(f"{path}: lone surrogates replaced")
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _sanitize(value: Any, path: str, repairs: list[str],
              seen: set[int], depth: int) -> Any:
    """JSON-safe copy of ``value``; every repair named in ``repairs``.

    Strict-JSON only: non-finite floats become ``None`` (a NaN
    equity is *no observation*, never the bare ``NaN`` token);
    datetime/Decimal/Enum/Path/UUID/bytes/set/tuple/dataclass-like
    values become their explicit JSON forms instead of the old
    silent ``default=str``; cycles and over-deep nesting become
    ``None`` rather than crashing the append or the encoder.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        repairs.append(f"{path}: non-finite float -> null")
        return None
    if isinstance(value, str):
        return _clean_str(value, path, repairs)
    if depth > _MAX_DEPTH:
        repairs.append(f"{path}: nesting deeper than {_MAX_DEPTH} -> null")
        return None
    if isinstance(value, enum.Enum):
        return _sanitize(value.value, path, repairs, seen, depth + 1)
    if isinstance(value, (datetime.datetime, datetime.date,
                          datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        as_float = float(value)
        if math.isfinite(as_float):
            return as_float
        repairs.append(f"{path}: non-finite Decimal -> null")
        return None
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (Path, os.PathLike)):
        return _clean_str(os.fspath(value), path, repairs)
    if isinstance(value, (bytes, bytearray)):
        repairs.append(f"{path}: bytes decoded lossy")
        return bytes(value).decode("utf-8", errors="replace")
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        ident = id(value)
        if ident in seen:
            repairs.append(f"{path}: circular reference -> null")
            return None
        seen.add(ident)
        try:
            if isinstance(value, dict):
                out: dict[str, Any] = {}
                for key, item in value.items():
                    if isinstance(key, str):
                        clean_key = _clean_str(key, path, repairs)
                    elif key is None or isinstance(key, (bool, int)):
                        clean_key = str(key).lower() if isinstance(
                            key, bool) or key is None else str(key)
                        repairs.append(
                            f"{path}: non-string key {key!r} -> "
                            f"{clean_key!r}")
                    elif isinstance(key, float) and math.isfinite(key):
                        clean_key = repr(key)
                        repairs.append(
                            f"{path}: non-string key {key!r} -> "
                            f"{clean_key!r}")
                    else:
                        clean_key = _clean_str(str(key), path, repairs)
                        repairs.append(
                            f"{path}: non-string key -> {clean_key!r}")
                    out[clean_key] = _sanitize(
                        item, f"{path}.{clean_key}" if path else clean_key,
                        repairs, seen, depth + 1)
                return out
            items = sorted(value, key=repr) if isinstance(
                value, (set, frozenset)) else value
            if isinstance(value, (set, frozenset)):
                repairs.append(f"{path}: set -> list")
            return [_sanitize(item, f"{path}[{i}]", repairs, seen,
                              depth + 1)
                    for i, item in enumerate(items)]
        finally:
            seen.discard(ident)
    # Last resort (the old default=str), but explicit and checked:
    # an object whose str() raises is unrepairable — named error,
    # file untouched — never a half-written line.
    try:
        text = str(value)
    except Exception as exc:
        raise JournalWriteError(
            f"journal record field {path or '<root>'!r} of type "
            f"{type(value).__name__} is not serializable and cannot "
            f"be repaired: {exc}") from exc
    repairs.append(f"{path}: {type(value).__name__} -> string")
    return _clean_str(text, path, repairs)


def _strict_line(record: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
    """``(clean_record, line_bytes)`` proven strict JSON, or raise.

    Sanitizes, dumps with ``allow_nan=False``, then round-trips
    through a strict parser (``parse_constant`` raising) so what
    lands on disk is exactly what any strict JSON reader accepts.
    """
    repairs: list[str] = []
    clean = _sanitize(record, "", repairs, set(), 0)
    if not isinstance(clean, dict):  # pragma: no cover - record is dict
        raise JournalWriteError("journal record is not an object")
    if repairs:
        key = ("_journal_repairs" if "_journal_repairs" not in clean
               else "_journal_write_repairs")
        clean[key] = repairs
    try:
        text = json.dumps(clean, allow_nan=False, ensure_ascii=False,
                          separators=(",", ":"))
        parsed = json.loads(
            text, parse_constant=_reject_constant)
    except (ValueError, TypeError, RecursionError) as exc:
        raise JournalWriteError(
            f"journal record failed strict-JSON validation, "
            f"nothing written: {exc}") from exc
    if not isinstance(parsed, dict):
        raise JournalWriteError(
            "journal record failed strict-JSON validation, "
            "nothing written: not an object")
    return clean, (text + "\n").encode("utf-8")


def _reject_constant(token: str) -> Any:
    raise ValueError(f"non-strict JSON constant {token!r}")


@contextlib.contextmanager
def _journal_write_lock(target: Path) -> Iterator[None]:
    """In-process lock + cross-process flock on a stable sidecar.

    The lockfile (``<journal>.lock``) is never renamed, unlike the
    journal itself (quarantine/repair swap its inode), so appends,
    rewrites and restores from *any* process mutually exclude.
    Blocking with a named timeout: a wedged holder surfaces as
    :class:`JournalWriteError`, never as an unlocked write.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    with _path_lock(target):
        lock_path = target.with_name(target.name + ".lock")
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise JournalWriteError(
                f"cannot open journal lock {lock_path}: {exc}") from exc
        try:
            deadline = time.monotonic() + _LOCK_TIMEOUT_S
            while not lock_exclusive_nb(fd):
                if time.monotonic() >= deadline:
                    raise JournalWriteError(
                        f"journal lock timeout after "
                        f"{_LOCK_TIMEOUT_S:.0f}s on {lock_path}; "
                        f"record not written")
                time.sleep(0.005)
            try:
                yield
            finally:
                unlock(fd)
        finally:
            os.close(fd)


def _fsync_dir(directory: Path) -> None:
    """Best-effort directory fsync (creation/rename durability)."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_append_bytes(target: Path, payload: bytes) -> None:
    """Append ``payload`` (newline-terminated) atomically, durably.

    One ``O_APPEND`` write under the write lock; a torn tail (last
    byte not ``\\n`` — a crash-partial line, preserved byte-exact)
    is isolated by a leading newline in the same write so this
    record never merges into it. fdatasync before returning; on
    any OS error the file is rolled back to its exact prior size
    under the lock and :class:`JournalWriteError` is raised.
    """
    if not payload.endswith(b"\n"):
        payload += b"\n"
    with _journal_write_lock(target):
        created = not target.exists()
        try:
            # O_RDWR: the torn-tail check preads the last byte.
            fd = os.open(target, os.O_RDWR | os.O_CREAT | os.O_APPEND,
                         0o600)
        except OSError as exc:
            raise JournalWriteError(
                f"cannot open journal {target}: {exc}") from exc
        try:
            size = os.fstat(fd).st_size
            data = payload
            if size > 0 and os.pread(fd, 1, size - 1) != b"\n":
                data = b"\n" + payload  # isolate the torn tail
            try:
                written = 0
                while written < len(data):
                    written += os.write(fd, data[written:])
                if hasattr(os, "fdatasync"):
                    os.fdatasync(fd)
                else:  # pragma: no cover - non-POSIX
                    os.fsync(fd)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    os.ftruncate(fd, size)  # exact prior state
                raise JournalWriteError(
                    f"journal append to {target} failed and was "
                    f"rolled back: {exc}") from exc
        finally:
            os.close(fd)
        if created:
            _fsync_dir(target.parent)


def _append_record(target: Path,
                   record: dict[str, Any]) -> dict[str, Any]:
    """Validate-then-append one record; returns it as written.

    Shared by :func:`append_event` and the desk's order journal
    (``trading_desk._journal``) so both finance journals get the
    same root-cause writer, not two drifting copies.
    """
    clean, line = _strict_line(record)
    _atomic_append_bytes(target, line)
    return clean


# ── line classification ──────────────────────────────────────────────

def _classify(raw: bytes) -> tuple[str, Any]:
    """``(kind, value)`` for one raw line.

    kind: ``blank`` | ``record`` (value = dict) | ``corrupt``
    (value = reason: ``invalid_utf8`` | ``invalid_json`` |
    ``not_a_record``). A JSON line that is not an object is corrupt,
    not silently dropped — the journal's records are dicts, and a
    bare ``[1,2]`` / ``"x"`` line is damage the owner should see in
    inspect, not history that quietly vanishes.
    """
    line = raw.strip()
    if not line:
        return "blank", None
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError:
        return "corrupt", "invalid_utf8"
    try:
        # Strict: a bare NaN/Infinity token (written by the pre-14L
        # writer) is invalid JSON, honestly labelled corrupt here
        # instead of masked by Python's lenient default parser.
        rec = json.loads(text, parse_constant=_reject_constant)
    except ValueError:
        return "corrupt", "invalid_json"
    if not isinstance(rec, dict):
        return "corrupt", "not_a_record"
    return "record", rec


def _iter_lines_reverse(fh: Any, size: int) -> Iterator[tuple[int, bytes]]:
    """Yield ``(offset, raw_line)`` newest first, chunked backwards.

    Bounded memory: one chunk plus the longest single line. The
    caller stops iterating the moment its limit/match is satisfied —
    the rest of the file is never read, let alone parsed.
    """
    chunk = _chunk_bytes()
    pos = size
    leftover = b""
    leftover_offset = size
    while pos > 0:
        step = min(chunk, pos)
        pos -= step
        fh.seek(pos)
        data = fh.read(step) + leftover
        parts = data.split(b"\n")
        offsets: list[int] = []
        offset = pos
        for part in parts:
            offsets.append(offset)
            offset += len(part) + 1
        for i in range(len(parts) - 1, 0, -1):
            yield offsets[i], parts[i]
        leftover = parts[0]
        leftover_offset = offsets[0]
    if size > 0:
        yield leftover_offset, leftover


def _line_numbers(target: Path, offsets: list[int]) -> list[int]:
    """1-based line numbers for byte offsets (one chunked pass).

    Only computed when a warning/inspect actually needs them, and
    the warning path is rate-limited per file state, so the common
    read never pays for this.
    """
    if not offsets:
        return []
    wanted = sorted(set(offsets))
    numbers: dict[int, int] = {}
    line = 1
    pos = 0
    idx = 0
    with target.open("rb") as fh:
        while idx < len(wanted):
            block = fh.read(_chunk_bytes())
            if not block:
                break
            block_end = pos + len(block)
            while idx < len(wanted) and wanted[idx] < block_end:
                off = wanted[idx]
                numbers[off] = line + block[:off - pos].count(b"\n")
                idx += 1
            line += block.count(b"\n")
            pos = block_end
    for off in wanted[idx:]:
        numbers[off] = line
    return [numbers[off] for off in offsets]


def _note_corrupt(target: Path, corrupt_offsets: list[int],
                  *, context: str) -> None:
    """One aggregated warning per read, rate-limited per file state."""
    if not corrupt_offsets:
        return
    try:
        st = target.stat()
        state = (str(target), st.st_ino, st.st_size, st.st_mtime_ns)
    except OSError:
        state = (str(target), 0, 0, 0)
    suppress = _warn_suppress_s()
    now = time.monotonic()
    with _warn_lock:
        last = _warn_state.get(state)
        if suppress > 0 and last is not None and now - last < suppress:
            _log.debug(
                "trading_journal: %d corrupt line(s) in %s during %s "
                "(warning suppressed for unchanged file state)",
                len(corrupt_offsets), target.name, context)
            return
        _warn_state[state] = now
        if len(_warn_state) > 128:  # bounded bookkeeping
            for old in sorted(_warn_state, key=_warn_state.get)[:-64]:
                del _warn_state[old]
    try:
        lines = sorted(_line_numbers(target, corrupt_offsets))
    except OSError:
        lines = []
    shown = lines[:20]
    suffix = f" (+{len(lines) - 20} more)" if len(lines) > 20 else ""
    _log.warning(
        "trading_journal: skipping %d corrupt line(s) in %s during %s "
        "at line(s) %s%s — inspect/quarantine/repair via "
        "inspect_journal/quarantine_corrupt/repair_journal; "
        "nothing was deleted",
        len(corrupt_offsets), target.name, context,
        ", ".join(str(n) for n in shown) or "?", suffix)
    _learn("trading_journal_corrupt_lines", False, status="errored",
           detail=f"corrupt={len(corrupt_offsets)} context={context}")


# ── append / read ────────────────────────────────────────────────────

def append_event(event: str, *, settings: Any = None,
                 path: str | Path | None = None,
                 **fields: Any) -> dict[str, Any]:
    """Append one event record; returns the record as written.

    Strict-JSON validated before the file is touched (repairs named
    in ``_journal_repairs``; unrepairable raises
    :class:`JournalWriteError`, file untouched), then one atomic
    ``O_APPEND`` write under the in-process + cross-process lock,
    torn-tail isolated, fdatasynced before returning. See the
    module docstring's writer contract.
    """
    record: dict[str, Any] = {"event": str(event), "ts": time.time()}
    record.update(fields)
    return _append_record(_resolve(settings, path), record)


def _read_events_report(*, limit: int | None, event: str | None,
                        settings: Any,
                        path: str | Path | None,
                        context: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    target = _resolve(settings, path)
    report: dict[str, Any] = {"corrupt_skipped": 0, "scanned_lines": 0,
                              "path": str(target)}
    if not target.exists():
        return [], report
    effective = effective_limit(limit, "NM_FINANCE_JOURNAL_MAX")
    records: list[dict[str, Any]] = []  # newest first while scanning
    corrupt_offsets: list[int] = []
    with target.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        for offset, raw in _iter_lines_reverse(fh, size):
            report["scanned_lines"] += 1
            kind, value = _classify(raw)
            if kind == "blank":
                continue
            if kind == "corrupt":
                corrupt_offsets.append(offset)
                continue
            if event is not None and value.get("event") != event:
                continue
            records.append(value)
            if effective is not None and len(records) >= effective:
                break  # limit applied during the scan — tail only
    report["corrupt_skipped"] = len(corrupt_offsets)
    _note_corrupt(target, corrupt_offsets, context=context)
    return records, report


def read_events(*, limit: int | None = 50, event: str | None = None,
                settings: Any = None,
                path: str | Path | None = None) -> list[dict[str, Any]]:
    """Journal records, newest first; ``event`` filters by kind.

    Tail-bounded: scans backwards and stops at ``limit`` matching
    records (``limit=None``/``0`` = everything the owner's
    ``NM_FINANCE_JOURNAL_MAX`` cap allows, still chunked). Missing
    file reads as empty. Corrupt lines in the scanned window are
    skipped with one aggregated, rate-limited warning naming their
    line numbers — never one warning per line per read, and never
    silently treated as history.
    """
    records, _report = _read_events_report(
        limit=limit, event=event, settings=settings, path=path,
        context="read_events")
    return records


def latest_event(event: str, *, settings: Any = None,
                 path: str | Path | None = None) -> dict[str, Any] | None:
    """The newest record of one event kind, or None.

    Scans the journal from the end (newest first) and stops at the
    first match — it never parses the whole file. The journal is
    append-only and time-ordered, so the newest record of a kind is
    the first match from the end. Callers that only need the latest
    record (e.g. the pipeline tick's already-ran check) must use
    this, not :func:`read_events` with ``limit=0``: that parses every
    line of an unbounded file on every call, and the parse cost grows
    with the journal (the 2026-11-14 trading-pipeline timeout spent
    ~15s in ``json.loads`` on this path alone).
    """
    target = _resolve(settings, path)
    if not target.exists():
        return None
    corrupt_offsets: list[int] = []
    found: dict[str, Any] | None = None
    with target.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        for offset, raw in _iter_lines_reverse(fh, size):
            kind, value = _classify(raw)
            if kind == "corrupt":
                corrupt_offsets.append(offset)
                continue
            if kind == "record" and value.get("event") == event:
                found = value
                break
    _note_corrupt(target, corrupt_offsets, context="latest_event")
    return found


def equity_curve(*, limit: int | None = 500, settings: Any = None,
                 path: str | Path | None = None) -> dict[str, Any]:
    """The desk's equity curve from the journal, oldest first.

    Reads ``equity_observation`` records (written by the execution
    desk on every risk check — see ``agents/execution.py``) and
    returns ``{"points", "last", "last_ts", "count",
    "corrupt_skipped"}``. The read is tail-bounded by ``limit``
    matching observations, so a huge journal costs the tail, not
    the file. A missing journal reads as empty — never an error,
    never invented equity. Records without a numeric ``equity`` are
    skipped; corrupt lines in the scanned window are counted in
    ``corrupt_skipped`` (and warned about, aggregated) rather than
    silently vanishing from the curve's provenance.
    """
    records, report = _read_events_report(
        limit=limit, event="equity_observation", settings=settings,
        path=path, context="equity_curve")
    points: list[float] = []
    last_ts: float | None = None
    for rec in reversed(records):  # read is newest-first
        try:
            value = float(rec.get("equity"))
        except (TypeError, ValueError):
            continue
        if value != value:  # NaN is not an observation
            continue
        points.append(value)
        last_ts = rec.get("ts")
    try:
        last_ts = float(last_ts) if last_ts is not None else None
    except (TypeError, ValueError):
        last_ts = None
    return {
        "points": points,
        "last": points[-1] if points else None,
        "last_ts": last_ts,
        "count": len(points),
        "corrupt_skipped": report["corrupt_skipped"],
    }


# ── inspect / quarantine / repair / restore ─────────────────────────

def inspect_journal(*, settings: Any = None,
                    path: str | Path | None = None,
                    limit: int | None = 100) -> dict[str, Any]:
    """Full streaming audit: every corrupt line named, nothing moved.

    ``limit`` bounds the corrupt entries returned (``None``/``0`` =
    all, owner override); counts are always exact. Each entry:
    ``{line, offset, bytes, reason, preview}``.
    """
    target = _resolve(settings, path)
    out: dict[str, Any] = {
        "ok": True, "path": str(target), "exists": target.exists(),
        "bytes": 0, "total_lines": 0, "valid": 0, "blank": 0,
        "corrupt_count": 0, "corrupt": [],
    }
    if not target.exists():
        return out
    cap = None if (limit is None or limit <= 0) else int(limit)
    offset = 0
    with target.open("rb") as fh:
        for lineno, raw in enumerate(fh, start=1):
            line_offset = offset
            offset += len(raw)
            out["total_lines"] += 1
            kind, value = _classify(raw)
            if kind == "blank":
                out["blank"] += 1
            elif kind == "record":
                out["valid"] += 1
            else:
                out["corrupt_count"] += 1
                if cap is None or len(out["corrupt"]) < cap:
                    out["corrupt"].append({
                        "line": lineno,
                        "offset": line_offset,
                        "bytes": len(raw.rstrip(b"\r\n")),
                        "reason": value,
                        "preview": raw.decode(
                            "utf-8", errors="replace").strip()[:200],
                    })
    out["bytes"] = offset
    out["corrupt_shown"] = len(out["corrupt"])
    return out


def _salvage(raw: bytes) -> dict[str, Any] | None:
    """Best-effort record recovery from one corrupt line, or None.

    Strategies, in order: lossy UTF-8 decode; trailing-comma strip;
    outermost ``{...}`` extraction (torn writes often leave a whole
    object beside debris); Python-literal dict (single quotes).
    Only a dict counts — a salvaged non-record is still corrupt.
    """
    text = raw.decode("utf-8", errors="replace").strip()
    candidates = [text, text.rstrip(",")]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
        candidates.append(text[start:end + 1].rstrip(","))
    for candidate in candidates:
        try:
            # Lenient here only: a pre-14L NaN/Infinity token salvages
            # to null (the writer's repair), then _rewrite strict-
            # dumps it — repair never re-writes non-strict JSON.
            rec = json.loads(candidate,
                             parse_constant=lambda _tok: None)
        except ValueError:
            continue
        if isinstance(rec, dict):
            return rec
    if 0 <= start < end:
        try:
            rec = ast.literal_eval(text[start:end + 1])
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            rec = None
        if isinstance(rec, dict):
            return {str(k): v for k, v in rec.items()}
    return None


def _quarantine_entry(*, line: int, offset: int, raw: bytes,
                      reason: str, disposition: str,
                      source: Path) -> dict[str, Any]:
    """One sidecar record preserving the original line byte-exact.

    ``raw`` when the line is valid UTF-8, else ``raw_b64`` — restore
    reproduces the exact bytes either way.
    """
    entry: dict[str, Any] = {
        "line": line, "offset": offset, "reason": reason,
        "disposition": disposition, "source": str(source),
        "quarantined_at": time.time(),
    }
    try:
        entry["raw"] = raw.decode("utf-8")
    except UnicodeDecodeError:
        entry["raw_b64"] = base64.b64encode(raw).decode("ascii")
    return entry


def _rewrite(*, settings: Any, path: str | Path | None,
             repair: bool) -> dict[str, Any]:
    """Shared quarantine/repair rewrite. See module docstring.

    Streaming and bounded-memory: valid lines copy byte-exact to a
    temp journal, corrupt lines stream to a temp sidecar. The
    sidecar is made durable (fsync + rename) BEFORE the journal is
    atomically replaced, and the source file state is re-checked
    before the replace — if a non-cooperating writer changed the
    file meanwhile, the rewrite aborts with the journal untouched
    (retry the verb), so no owner data is ever lost or silently
    deleted. Cooperating writers cannot race it at all: the whole
    rewrite holds the same cross-process write lock as appends
    (wave-14L — previously an append from another process landing
    between the state check and the replace was overwritten).
    """
    verb = "repair" if repair else "quarantine"
    target = _resolve(settings, path)
    if not target.exists():
        return {"ok": False, "verb": verb, "path": str(target),
                "error": "journal does not exist"}
    counts = {"total_lines": 0, "valid": 0, "blank": 0,
              "corrupt": 0, "repaired": 0, "quarantined": 0}
    tmp_journal = tmp_sidecar = sidecar = None
    try:
        with _journal_write_lock(target):
            before = target.stat()
            # Unique per attempt: second+pid collided for same-second
            # rewrites after pid reuse / rapid retries.
            stamp = (f"{int(time.time())}-{os.getpid()}-"
                     f"{os.urandom(4).hex()}")
            tmp_journal = target.with_name(f".{target.name}.tmp-{stamp}")
            tmp_sidecar = target.with_name(f".{target.name}.quarantine-{stamp}")
            sidecar = target.with_name(
                f"{target.name}.quarantine-{stamp}.jsonl")
            try:
                offset = 0
                with target.open("rb") as src, \
                        tmp_journal.open("wb") as dst, \
                        tmp_sidecar.open("w", encoding="utf-8") as side:
                    for lineno, raw in enumerate(src, start=1):
                        line_offset = offset
                        offset += len(raw)
                        counts["total_lines"] += 1
                        kind, value = _classify(raw)
                        if kind in ("blank", "record"):
                            counts["blank" if kind == "blank" else "valid"] += 1
                            dst.write(raw if raw.endswith(b"\n")
                                      else raw + b"\n")
                            continue
                        counts["corrupt"] += 1
                        salvaged = _salvage(raw) if repair else None
                        if salvaged is not None:
                            counts["repaired"] += 1
                            disposition = "repaired"
                            # Strict writer: salvaged NaN/etc is
                            # repaired, never re-written non-strict.
                            _clean, line = _strict_line(salvaged)
                            dst.write(line)
                        else:
                            counts["quarantined"] += 1
                            disposition = "quarantined"
                        entry = _quarantine_entry(
                            line=lineno, offset=line_offset,
                            raw=raw.rstrip(b"\r\n"), reason=str(value),
                            disposition=disposition, source=target)
                        side.write(_strict_line(entry)[1].decode("utf-8"))
                    dst.flush()
                    os.fsync(dst.fileno())
                    side.flush()
                    os.fsync(side.fileno())
                if counts["corrupt"] == 0:
                    tmp_journal.unlink(missing_ok=True)
                    tmp_sidecar.unlink(missing_ok=True)
                    return {"ok": True, "verb": verb, "path": str(target),
                            "changed": False, "quarantine_path": None,
                            **counts}
                after = target.stat()
                if (after.st_ino, after.st_size, after.st_mtime_ns) != (
                        before.st_ino, before.st_size, before.st_mtime_ns):
                    tmp_journal.unlink(missing_ok=True)
                    tmp_sidecar.unlink(missing_ok=True)
                    _learn(f"trading_journal_{verb}", False,
                           status="stale",
                           detail="aborted: journal changed during rewrite")
                    return {"ok": False, "verb": verb, "path": str(target),
                            "changed": False, "quarantine_path": None,
                            "error": "journal changed during rewrite; "
                                     "nothing moved — retry the verb",
                            **counts}
                try:
                    # Journal and sidecar keep the owner's own mode:
                    # quarantine must never lock the owner/Devon out of
                    # her data (autonomy bound).
                    os.chmod(tmp_journal, before.st_mode & 0o777)
                    os.chmod(tmp_sidecar, before.st_mode & 0o777)
                except OSError:
                    pass
                # Preservation first, then the journal swap.
                os.replace(tmp_sidecar, sidecar)
                os.replace(tmp_journal, target)
                _fsync_dir(target.parent)  # rename durability
            except OSError as exc:
                tmp_journal.unlink(missing_ok=True)
                tmp_sidecar.unlink(missing_ok=True)
                _learn(f"trading_journal_{verb}", False, status="errored",
                       detail=f"errored: {type(exc).__name__}")
                return {"ok": False, "verb": verb, "path": str(target),
                        "changed": False, "error": str(exc), **counts}
    except OSError as exc:  # lock timeout / stat failure pre-rewrite
        for tmp in (tmp_journal, tmp_sidecar):
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        _learn(f"trading_journal_{verb}", False, status="errored",
               detail=f"errored: {type(exc).__name__}")
        return {"ok": False, "verb": verb, "path": str(target),
                "changed": False, "error": str(exc), **counts}
    _learn(f"trading_journal_{verb}", True,
           detail=(f"corrupt={counts['corrupt']} "
                   f"repaired={counts['repaired']} "
                   f"quarantined={counts['quarantined']}"))
    return {"ok": True, "verb": verb, "path": str(target),
            "changed": True, "quarantine_path": str(sidecar), **counts}


def quarantine_corrupt(*, settings: Any = None,
                       path: str | Path | None = None) -> dict[str, Any]:
    """Move every corrupt line to a sidecar quarantine file.

    The journal is rewritten with valid/blank lines byte-exact; the
    corrupt lines survive byte-exact in the returned
    ``quarantine_path`` sidecar (restore with
    :func:`restore_quarantine`). No corrupt lines = no-op.
    """
    return _rewrite(settings=settings, path=path, repair=False)


def repair_journal(*, settings: Any = None,
                   path: str | Path | None = None) -> dict[str, Any]:
    """Salvage what can be salvaged; quarantine the rest.

    Each corrupt line gets the :func:`_salvage` strategies; a
    salvaged record is written back as clean JSON and its original
    raw line is preserved in the sidecar with
    ``disposition="repaired"``. Unsalvageable lines are quarantined
    exactly as in :func:`quarantine_corrupt`. Nothing is deleted.
    """
    return _rewrite(settings=settings, path=path, repair=True)


def restore_quarantine(quarantine_path: str | Path, *,
                       settings: Any = None,
                       path: str | Path | None = None,
                       include_repaired: bool = False) -> dict[str, Any]:
    """Append quarantined lines back onto the journal (round-trip).

    Restored lines land at the end in their original relative order
    (their original positions are recorded in the sidecar, not
    re-inserted — the journal is append-only). Repaired entries are
    skipped unless ``include_repaired`` (their record already lives
    in the journal; restoring would duplicate it).
    """
    target = _resolve(settings, path)
    sidecar = Path(quarantine_path)
    if not sidecar.exists():
        return {"ok": False, "verb": "restore", "path": str(target),
                "error": f"quarantine file does not exist: {sidecar}"}
    restored = 0
    skipped = 0
    payload = bytearray()
    with sidecar.open("r", encoding="utf-8") as src:
        for line in src:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                skipped += 1
                continue
            if not isinstance(entry, dict) or (
                    entry.get("disposition") == "repaired"
                    and not include_repaired):
                skipped += 1
                continue
            if "raw_b64" in entry:
                raw = base64.b64decode(str(entry["raw_b64"]))
            else:
                raw = str(entry.get("raw") or "").encode("utf-8")
            payload += raw.rstrip(b"\r\n") + b"\n"
            restored += 1
    if payload:
        # Same atomic locked append as the writer (wave-14L): one
        # O_APPEND write, torn tail isolated, fdatasynced — a
        # restore can no longer interleave with a concurrent
        # append or merge into a crash-partial line.
        try:
            _atomic_append_bytes(target, bytes(payload))
        except JournalWriteError as exc:
            _learn("trading_journal_restore", False, status="errored",
                   detail=f"errored: {type(exc).__name__}")
            return {"ok": False, "verb": "restore",
                    "path": str(target),
                    "quarantine_path": str(sidecar),
                    "error": str(exc), "restored": 0,
                    "skipped": skipped}
    _learn("trading_journal_restore", True,
           detail=f"restored={restored} skipped={skipped}")
    return {"ok": True, "verb": "restore", "path": str(target),
            "quarantine_path": str(sidecar), "restored": restored,
            "skipped": skipped, "appended_at_end": True}


__all__ = [
    'JOURNAL_FILENAME',
    'JournalWriteError',
    'journal_path',
    'append_event',
    'read_events',
    'latest_event',
    'equity_curve',
    'inspect_journal',
    'quarantine_corrupt',
    'repair_journal',
    'restore_quarantine',
]
