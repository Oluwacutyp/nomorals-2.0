"""Tamper-evident hash chain for the general journal/audit records.

The mechanism is the bughunter evidence-pack digest
(:mod:`nomorals.security.evidence`), promoted to its shared home: every
row of ``tool_calls`` (each tool invocation, single writer
``ToolRegistry._audit``) and ``audit_log`` (security decisions, written
through the DB-agent inbox with a direct-execute fallback) commits to
the previous row's hash, so a tampered, deleted, or reordered row breaks
the chain at the first row after it.

Design (the parts that must not drift):

* One lock (``chain_lock``) serialises every link in the process. The
  link and the write are one atomic step under it: the inbox submit is
  fire-and-forget, so the link is computed at submit time and the
  in-memory head advances when the write is accepted — and the write
  carries the next per-table chain sequence, so the write agents'
  space lands chained writes in link order (only the next sequence
  for the table is claimable), and the chain follows it. (The space
  claims by availability, not FIFO — the sequence is what keeps the
  chain ordered, not the caller waiting for the apply.)
* The head lives on the ``Database`` instance (``_hashchain_heads``),
  seeded from the last linked row on disk the first time a process
  links a table. A fresh store starts at :data:`GENESIS` honestly —
  continuity is never faked. A restart re-derives the head from disk.
* A link that cannot be made (unmigrated table, raw-SQL drop) never
  breaks the write: the row lands unlinked and ``verify_table`` counts
  it. Rows written before the chain existed are an unchained prefix,
  counted and reported, never verified as if chained.
* The digest covers a FIXED column set per table (:data:`_COVERED`).
  A later migration that adds a column must not suddenly break every
  old row's verification, so new columns join the covered set only in
  the same change that adds them.
* Verification is on demand, never per write. It streams the table
  (``iter_query_rows``) and names the first broken row: a changed field
  is a "record hash mismatch"; a ``prev`` that matches no row's hash is
  a deleted/lost row; a ``prev`` that exists but does not follow the
  previous row is a reorder.

Nothing in the digest core imports anything from ``nomorals`` — the
hashing is ``hashlib`` + ``json`` only — so every layer may use it.
(The ``register()`` tool entry imports ``Capability`` lazily, like the
evidence tools do, so importing this module never pulls the tool stack
in.)
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from typing import Any

# The bughunter evidence packs use the same genesis: a fresh chain on
# any record starts here, and the two shapes verify byte-identically.
GENESIS = "0" * 64

#: The tables whose rows are chained. Both are append-only audit records.
CHAINED_TABLES = ("tool_calls", "audit_log")

#: Payload columns the digest covers per table (plus ``prev``). A column
#: added by a later migration joins this set in the same change — never
#: silently, or every old row would verify as broken.
_COVERED: dict[str, tuple[str, ...]] = {
    "tool_calls": ("id", "actor", "tool", "capability", "decision",
                   "args_digest", "status", "duration_ms", "error",
                   "created_at"),
    "audit_log": ("id", "ts", "actor", "action", "capability",
                  "decision", "detail"),
}

_CHAIN_LOCK = threading.RLock()

#: Strict shape of the single-row INSERT ``_arrange_record`` builds.
#: Anything else (raw caller SQL, multi-row) is left unchained.
_INSERT_RE = re.compile(
    r"^(?P<head>INSERT(?: OR (?:REPLACE|IGNORE|ABORT|FAIL|ROLLBACK))?) "
    r"INTO (?P<table>\"(?:[^\"]|\"\")+\") "
    r"\((?P<cols>(?:\"(?:[^\"]|\"\")+\",? ?)+)\) "
    r"VALUES \((?P<marks>(?:\?,? ?)+)\)$")


def canonical(record: dict[str, Any]) -> bytes:
    """Canonical bytes for a record: sorted keys, tight separators."""
    if not isinstance(record, dict):
        raise TypeError("record must be a mapping")
    return json.dumps(record, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode()


def chain_digest(record: dict[str, Any], prev: str) -> str:
    """sha256 of the canonical record with the previous hash as salt.

    The record itself carries ``prev`` as a field, so the digest commits
    to it twice: once in the payload, once as the appended salt.
    """
    if not isinstance(prev, str):
        raise TypeError("prev must be a string digest")
    return hashlib.sha256(canonical(record) + prev.encode()).hexdigest()


def row_digest(table: str, fields: dict[str, Any]) -> str:
    """Digest for one chained-table row: the fixed covered set + ``prev``."""
    if not isinstance(table, str) or not table.strip():
        raise TypeError("table must be a non-empty string")
    if not isinstance(fields, dict):
        raise TypeError("fields must be a mapping")
    payload = {k: fields[k] for k in _COVERED.get(table, ()) if k in fields}
    payload["prev"] = fields.get("prev", "")
    return chain_digest(payload, fields.get("prev", ""))


def chain_lock() -> threading.RLock:
    """The process-wide chain lock. Hold it across link + write."""
    return _CHAIN_LOCK


def _quote(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _heads(db: Any) -> dict[str, str]:
    heads = getattr(db, "_hashchain_heads", None)
    if heads is None:
        heads = {}
        db._hashchain_heads = heads
    return heads


def _pending(db: Any) -> dict[str, list[tuple[str, str]]]:
    """Per-table [(hash, prev)] links made but not yet acked by a write."""
    pending = getattr(db, "_hashchain_pending", None)
    if pending is None:
        pending = {}
        db._hashchain_pending = pending
    return pending


def _gaps(db: Any) -> dict[str, list[dict[str, Any]]]:
    gaps = getattr(db, "_hashchain_gaps", None)
    if gaps is None:
        gaps = {}
        db._hashchain_gaps = gaps
    return gaps


def note_write_outcome(db: Any, table: str, hash_: str, *,
                       rowcount: int | None = None,
                       error: BaseException | None = None) -> None:
    """Ack a linked write: the head is only CONFIRMED here.

    ``_link`` advances a provisional head so the next link can chain;
    if the write then drops (fire-and-forget failure) or inserts
    nothing (INSERT OR IGNORE conflict, rowcount 0), the provisional
    head must not stand: when the failed link is the tail it is
    rolled back to its prev (next link chains to a row that exists);
    when later links already chained onto it, the gap is recorded
    (``verify_table`` reports it) instead of silently pretending the
    chain is whole.
    """
    with _CHAIN_LOCK:
        pending = _pending(db).setdefault(table, [])
        entry = next((e for e in pending if e[0] == hash_), None)
        if entry is not None:
            pending.remove(entry)
        failed = error is not None or rowcount == 0
        if not failed:
            return
        prev = entry[1] if entry is not None else None
        heads = _heads(db)
        if prev is not None and heads.get(table) == hash_ and not pending:
            heads[table] = prev
        else:
            _gaps(db).setdefault(table, []).append({
                "hash": hash_, "prev": prev,
                "why": (f"write failed: {error}" if error is not None
                        else "write inserted nothing (rowcount 0)")})


def _table_is_chained(db: Any, table: str) -> bool:
    """True once the table carries the ``prev``/``hash`` columns.

    Known-chained tables are remembered on the instance; an unknown
    table is re-probed every time, so a migration applied after the
    first write is picked up instead of cached as "not chained".
    """
    known = getattr(db, "_hashchain_tables", None)
    if known is None:
        known = set()
        db._hashchain_tables = known
    if table in known:
        return True
    try:
        cols = {str(row["name"]) for row in
                db.query(f"PRAGMA table_info({_quote(table)})")}
    except Exception:  # noqa: BLE001 - a failed probe is a missing table
        return False
    if "prev" in cols and "hash" in cols:
        known.add(table)
        return True
    return False


def _db_head(db: Any, table: str) -> str:
    """Last linked hash on disk, or GENESIS for an empty/unlinked table."""
    rows = db.query(
        f"SELECT \"hash\" FROM {_quote(table)} WHERE \"hash\" != '' "
        "ORDER BY rowid DESC LIMIT 1")
    return str(rows[0]["hash"]) if rows else GENESIS


def _link(db: Any, table: str, fields: dict[str, Any],
          ) -> tuple[dict[str, Any], str] | None:
    """Link ``fields`` to the chain head; advance the in-memory head.

    Caller holds :func:`chain_lock`. Returns ``(linked, previous_head)``
    or ``None`` when the table is not (yet) chained. The caller resets
    the head with :func:`reset_head` if the write then fails.
    """
    if not _table_is_chained(db, table):
        return None
    heads = _heads(db)
    prev = heads.get(table)
    if prev is None:
        try:
            prev = _db_head(db, table)
        except Exception:  # noqa: BLE001 - a failed head read is unlinked
            return None
    linked = dict(fields)
    linked["prev"] = prev
    linked["hash"] = row_digest(table, linked)
    heads[table] = linked["hash"]
    _pending(db).setdefault(table, []).append((linked["hash"], prev))
    return linked, prev


def reset_head(db: Any, table: str, head: str) -> None:
    """Restore a table's in-memory head (after a linked write failed)."""
    with _CHAIN_LOCK:
        _heads(db)[table] = head
        pending = _pending(db).get(table, [])
        # Drop the pending link that chained onto the restored head
        # (the failed write); earlier pending links keep their acks.
        for i in range(len(pending) - 1, -1, -1):
            if pending[i][1] == head:
                del pending[i]
                break


def link_fields(db: Any, table: str, fields: dict[str, Any],
                ) -> tuple[dict[str, Any], str] | None:
    """Link ``fields`` for a caller that writes them itself (inbox path).

    The caller must hold :func:`chain_lock` across this call and its
    write, and call :func:`reset_head` with the returned previous head
    if the write fails. Returns ``None`` when the table is unchained.
    """
    return _link(db, table, fields)


def append_chained(db: Any, table: str, fields: dict[str, Any],
                   ) -> dict[str, Any]:
    """Insert ``fields`` into ``table``, chained when the table is.

    Returns the stored fields (with ``prev``/``hash`` when chained).
    A link that cannot be made falls back to a plain insert; an insert
    failure raises exactly as the plain ``db.insert`` would — the
    caller decides what a failed audit write means.
    """
    with _CHAIN_LOCK:
        linked = _link(db, table, fields)
        if linked is None:
            db.insert(table, fields)
            return dict(fields)
        stored, prev_head = linked
        try:
            db.insert(table, stored)  # plain INSERT: inserts or raises
        except Exception as exc:
            note_write_outcome(db, table, stored["hash"], error=exc)
            raise
        note_write_outcome(db, table, stored["hash"], rowcount=1)
        return dict(stored)


def link_arranged(db: Any, arranged: dict[str, Any],
                  ) -> tuple[dict[str, Any], str] | None:
    """Rewrite an arranged single-row INSERT to carry the chain link.

    Caller holds :func:`chain_lock` across this call and the submit.
    Returns ``(rewritten_arranged, previous_head)`` or ``None`` when
    the SQL is not the strict ``_arrange_record`` shape or the table
    is unchained — either way the caller submits the original.
    """
    sql = arranged.get("sql", "")
    match = _INSERT_RE.match(str(sql))
    if match is None:
        return None
    table = arranged.get("table", "")
    if match.group("table") != _quote(str(table)):
        return None
    cols = [c.strip()[1:-1].replace('""', '"')
            for c in match.group("cols").split(",")]
    params = arranged.get("params", ())
    if len(cols) != len(params) or "prev" in cols or "hash" in cols:
        return None
    linked = _link(db, str(table), dict(zip(cols, params, strict=True)))
    if linked is None:
        return None
    stored, prev_head = linked
    new_cols = ", ".join(_quote(c) for c in cols + ["prev", "hash"])
    new_marks = ", ".join("?" for _ in cols) + ", ?, ?"
    rewritten = dict(arranged)
    rewritten["sql"] = (f"{match.group('head')} INTO "
                        f"{_quote(str(table))} ({new_cols}) "
                        f"VALUES ({new_marks})")
    rewritten["params"] = tuple(params) + (stored["prev"], stored["hash"])
    return rewritten, prev_head


def verify_rows(rows: Any, table: str | None = None, *,
                prev_exists: Any = None) -> dict[str, Any]:
    """Re-derive the chain over ``rows`` in order; name the first break.

    ``rows`` may be any iterable (streamed — nothing accumulates).
    Unchained rows (empty prev/hash) are skipped without moving the
    running hash, so a legacy prefix never reads as tampering — they
    are counted, split into prefix vs after-the-chain-started
    (``unchained_nonprefix`` + ``warning``: an unchained row in the
    middle is reported, never silently "intact"), and the chained
    rows around them must still link head to tail.

    Deleted-vs-reordered naming needs to know whether a ``prev``
    exists anywhere: for a list input that set is built from the
    list; for a stream pass ``prev_exists(hash) -> bool`` (one SQL
    lookup, only on a break). Without either, the why says so.
    """
    materialized = rows if isinstance(rows, list) else None
    hashes = ({str(r.get("hash")) for r in materialized if r.get("hash")}
              if materialized is not None else None)
    running = GENESIS
    chained = unchained = prefix = records = 0
    for pos, row in enumerate(rows, start=1):
        records = pos
        prev = str(row.get("prev") or "")
        claimed = str(row.get("hash") or "")
        if not prev and not claimed:
            unchained += 1
            if chained == 0:
                prefix += 1
            continue
        if prev != running:
            exists = None
            if hashes is not None:
                exists = prev in hashes
            elif prev_exists is not None:
                try:
                    exists = bool(prev_exists(prev))
                except Exception:  # noqa: BLE001 - naming only
                    exists = None
            if exists is False:
                why = ("prev hash not found in table — a row may have "
                       "been deleted or lost")
            elif exists:
                why = ("prev hash does not follow the previous row — "
                       "rows may have been reordered")
            else:
                why = ("prev hash does not follow the previous row — "
                       "a row may have been deleted, lost, or reordered")
            return _broken(records, pos, row, why, chained, unchained,
                           prefix, running)
        if table is not None:
            payload = {k: row[k] for k in _COVERED.get(table, ())
                       if k in row}
            payload["prev"] = prev
            expected = chain_digest(payload, prev)
        else:
            expected = chain_digest(
                {k: v for k, v in row.items() if k != "hash"}, prev)
        if expected != claimed:
            return _broken(records, pos, row,
                           "record hash mismatch — a field was changed "
                           "after the row was written",
                           chained, unchained, prefix, running)
        chained += 1
        running = claimed
    nonprefix = unchained - prefix
    return {"state": "intact", "records": records, "chained": chained,
            "unchained": unchained, "unchained_prefix": prefix,
            "unchained_nonprefix": nonprefix,
            "warning": (f"{nonprefix} unchained row(s) after the chain "
                        "started — written unlinked, not verified"
                        if nonprefix else ""),
            "broken_at": None, "broken_row_id": None, "why": "",
            "head": running}


def _broken(records: int, pos: int, row: dict[str, Any],
            why: str, chained: int, unchained: int, prefix: int,
            running: str) -> dict[str, Any]:
    return {"state": "broken", "records": records, "chained": chained,
            "unchained": unchained, "unchained_prefix": prefix,
            "unchained_nonprefix": unchained - prefix,
            "warning": "",
            "broken_at": pos,
            "broken_row_id": row.get("id") if isinstance(row, dict) else None,
            "why": why, "head": running}


def verify_table(db: Any, table: str) -> dict[str, Any]:
    """Verify a chained table on disk; streams, so it stays cheap.

    Rows are consumed batch-by-batch from ``iter_query_rows`` —
    neither all rows nor all hashes accumulate. Recorded write gaps
    (dropped fire-and-forget links, see :func:`note_write_outcome`)
    are reported in ``gaps`` and make the verdict not-ok upstream.
    """
    def _stream():
        for batch in db.iter_query_rows(
                f"SELECT * FROM {_quote(table)} ORDER BY rowid"):
            for r in batch:
                yield dict(r)

    def _prev_exists(hash_: str) -> bool:
        rows = db.query(
            f'SELECT 1 AS x FROM {_quote(table)} WHERE "hash" = ? LIMIT 1',
            (hash_,))
        return bool(rows)

    try:
        out = verify_rows(_stream(), table, prev_exists=_prev_exists)
    except Exception as exc:  # noqa: BLE001 - a missing table is a state, not a crash
        return {"state": "missing", "records": 0, "chained": 0,
                "unchained": 0, "unchained_prefix": 0,
                "unchained_nonprefix": 0, "warning": "",
                "gaps": list(_gaps(db).get(table, [])),
                "broken_at": None, "broken_row_id": None,
                "why": f"could not read table {table!r}: {exc}",
                "head": GENESIS, "table": table}
    out["table"] = table
    out["gaps"] = list(_gaps(db).get(table, []))
    if out["gaps"] and out["state"] == "intact":
        out["warning"] = (out.get("warning") or
                          f"{len(out['gaps'])} dropped chained write(s) "
                          "recorded as gaps")
    return out


def register(registry: Any) -> None:
    """Register the ``audit_verify`` tool on the audit surface."""
    from ..core.policy import Capability

    context = registry.context
    db = getattr(context, "db", None) if context is not None else None

    @registry.register(
        "audit_verify",
        description="Re-derive the hash chain on a journal/audit table "
                    "(tool_calls or audit_log); reports the first broken "
                    "row, or the head hash when the chain is intact.",
        capability=Capability.DB_READ,
        parameters={"table": "str — tool_calls (default) or audit_log"},
        # The result's "ok" is domain data (chain verdict), not the
        # dict_ok failure protocol: an unknown table is a reported
        # result the caller reads, not a tool failure.
        result_protocol="raw",
    )
    def audit_verify(table: str = "tool_calls") -> dict[str, Any]:
        if table not in CHAINED_TABLES:
            return {"ok": False, "error": "unknown chained table "
                    f"{table!r}; chained tables are "
                    + ", ".join(CHAINED_TABLES)}
        if db is None:
            return {"ok": False, "error": "no database on the context"}
        out = verify_table(db, table)
        out["ok"] = (out["state"] == "intact"
                     and not out.get("unchained_nonprefix")
                     and not out.get("gaps"))
        return out
