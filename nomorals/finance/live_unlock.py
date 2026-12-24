"""One "live is on" state for Golden Swing (Focus 2).

Two parallel live-order mechanisms used to carry two different unlocks
with different stores, phrases and scopes (census C19):

* the Exness desk — ``TradingDesk.unlock_live("I understand the risks")``,
  persisted as ``policy.live_unlocked`` in the desk state JSON;
* the Sentinel/CCXT path — ``tools/trading.live_unlock("I understand")``,
  a 24h row in the ``live_unlocks`` DB table.

Unlocking one did not unlock the other, and no single "live is on"
state existed. This module is that state. Both paths grant, check and
revoke through :class:`LiveUnlockStore`:

* **one phrase** — ``"I understand the risks"`` (the desk phrase).
  The old CCXT phrase ``"I understand"`` is still accepted during the
  transition, but the grant records it as deprecated and the result
  names the canonical phrase. A wrong phrase is refused, never guessed.
* **one TTL** — ``settings.trading.unlock_ttl_hours`` (default 24h),
  read the same way by both paths.
* **one status verb** — :meth:`LiveUnlockStore.status` (and the module
  :func:`live_status`), reporting live/not, expiry, phrase, store and
  the Focus 1 chat mode when that state exists.
* **one store object, two backends** — the ``live_unlocks`` DB table
  when a DB handle is available (the existing table, seam-aware, so
  the pinned conformance reads keep working), else a JSON file
  (``live_unlock.json``) in the finance home for DB-less desks. A
  grant written to either backend authorises both paths: ``is_live``
  checks the DB rows *and* the file, and ``revoke`` clears both, so
  there is one live state, not two stores that can disagree. The DB
  is where grants are written whenever a DB is present (every real
  path has one); the file exists only so a bare desk with no DB can
  still be unlocked, and it is never consulted when the settings
  carry no home (test stubs stay hermetic).

The Focus 1 chat mode (``demo``|``live``, ``TradingModeStore``) is the
*mode*; this is the *unlock* that authorises live inside that mode.
:func:`live_status` reports both, so ``/trade mode live`` + unlock is
one coherent story. This module imports the mode store only behind a
guard — Focus 1 has not landed yet, so on this branch the mode reads
as ``"unknown"`` until the rebase onto Focus 1 activates the wiring.

No real money moves here: granting only records that the operator
confirmed the risks. Every order still passes its own gates.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from ..core.ids import new_id
from ..core.logging_setup import get_logger
from .budgets import finance_dir

_log = get_logger("nomorals.finance.live_unlock")

#: The one canonical unlock phrase (the desk phrase). End state: this
#: is the only phrase; the legacy phrase below is transition-only.
LIVE_PHRASE = "I understand the risks"

#: The old CCXT/Sentinel phrase. Accepted during the transition and
#: recorded as deprecated on the grant; the result names LIVE_PHRASE.
LEGACY_PHRASE = "I understand"

#: Phrases that grant live, canonical first.
ACCEPTED_PHRASES = (LIVE_PHRASE, LEGACY_PHRASE)

#: Default TTL in hours when settings carry no ``unlock_ttl_hours``.
DEFAULT_TTL_HOURS = 24.0

#: File-backend record name inside the finance home.
LIVE_UNLOCK_FILE = "live_unlock.json"


def _ts() -> float:
    return time.time()


def _ttl_hours(settings: Any) -> float:
    trading = getattr(settings, "trading", None) if settings is not None else None
    try:
        ttl = float(getattr(trading, "unlock_ttl_hours", DEFAULT_TTL_HOURS)
                    if trading is not None else DEFAULT_TTL_HOURS)
    except (TypeError, ValueError):
        return DEFAULT_TTL_HOURS
    return ttl if ttl > 0 else DEFAULT_TTL_HOURS


def _live_enabled(settings: Any) -> bool:
    trading = getattr(settings, "trading", None) if settings is not None else None
    return bool(getattr(trading, "live_enabled", False)) if trading is not None else False


def validate_phrase(confirm: str) -> tuple[bool, bool]:
    """Validate an unlock phrase.

    Returns ``(canonical, deprecated)`` — ``(True, False)`` for the
    canonical phrase, ``(False, True)`` for the legacy transition
    phrase. Raises ``ValueError`` on anything else.
    """
    phrase = (confirm or "").strip().lower()
    if phrase == LIVE_PHRASE.lower():
        return True, False
    if phrase == LEGACY_PHRASE.lower():
        return False, True
    raise ValueError(
        f'refusing to unlock: pass confirm="{LIVE_PHRASE}"')


def _chat_mode(settings: Any) -> str:
    """The Focus 1 chat mode (demo|live), or "unknown" pre-Focus-1."""
    try:
        from .trading_mode import TradingModeStore
    except ImportError:
        return "unknown"
    try:
        return TradingModeStore(settings).read()
    except Exception:  # noqa: BLE001 - mode read never breaks the unlock
        return "unknown"


def _file_path(settings: Any, path: str | Path | None) -> Path | None:
    """The file-backend path, or None when it cannot be resolved.

    A settings object with no ``home_path`` (test stubs) resolves to
    the default ``~/.nomorals/finance`` home — for the file backend
    that would let a stray file leak across tests, so no-home means
    no file backend unless an explicit path is given.
    """
    if path is not None:
        return Path(path)
    if settings is None:
        return None
    if getattr(settings, "home_path", None) is None:
        return None
    try:
        return finance_dir(settings) / LIVE_UNLOCK_FILE
    except Exception:  # noqa: BLE001
        return None


def _rows(db: Any, table: str):
    """The seam-backed table for ``table`` (Mongo P3), or None."""
    from ..storage.rowstore import attached_rows
    return attached_rows(db, table)


def _note_json(note: str) -> dict[str, Any]:
    try:
        parsed = json.loads(note or "")
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _row_to_grant(row: Any) -> dict[str, Any] | None:
    """Normalise one live_unlocks row (SQL dict or seam doc) to a grant."""
    if not row:
        return None
    if isinstance(row, dict):
        get = row.get
    else:
        get = lambda k, d=None: getattr(row, k, d)  # noqa: E731
    try:
        expires_at = float(get("expires_at") or 0)
        granted_at = float(get("granted_at") or 0)
    except (TypeError, ValueError):
        return None
    note = _note_json(str(get("note") or ""))
    phrase = (get("phrase") or note.get("phrase") or "")
    grant = {
        "id": str(get("id") or ""),
        "granted_at": granted_at,
        "expires_at": expires_at,
        "phrase": str(phrase or "legacy"),
        "deprecated": bool(get("deprecated", note.get("deprecated", False))),
        "by": str(get("by") or note.get("by") or ""),
        "note": str(note.get("text") or get("note") or ""),
        "store": "db",
    }
    return grant


class LiveUnlockStore:
    """The single "live is on" state both live paths consult.

    ``db`` selects the DB backend for grants (``live_unlocks`` table);
    without a db, grants go to the JSON file in the finance home.
    ``is_live`` consults both backends when both are resolvable, so a
    grant made through either path authorises the other.
    """

    def __init__(self, settings: Any = None, db: Any = None, *,
                 path: str | Path | None = None,
                 backend: str = "auto") -> None:
        self.settings = settings
        self.db = db
        self.backend = (backend or "auto").strip().lower()
        if self.backend not in ("auto", "db", "file"):
            raise ValueError(f"backend must be auto|db|file, got {backend!r}")
        self.path = _file_path(settings, path)

    # ── backend selection ──────────────────────────────────────────

    @property
    def write_store(self) -> str:
        """Where a new grant is written: "db" when a db is present."""
        if self.backend == "file":
            return "file"
        if self.backend == "db":
            return "db"
        return "db" if self.db is not None else "file"

    # ── grant ──────────────────────────────────────────────────────

    def grant(self, confirm: str = "", *, by: str = "") -> dict[str, Any]:
        """Record a live unlock. Raises ValueError on a wrong phrase.

        Accepts the canonical phrase and, during the transition, the
        legacy CCXT phrase (recorded deprecated; the result names the
        canonical phrase for next time).
        """
        phrase = (confirm or "").strip().lower()
        if phrase not in (p.lower() for p in ACCEPTED_PHRASES):
            raise ValueError(
                f'refusing to unlock: pass confirm="{LIVE_PHRASE}"')
        canonical = phrase == LIVE_PHRASE.lower()
        ttl = _ttl_hours(self.settings) * 3600
        now = _ts()
        grant = {
            "id": new_id("unlock"),
            "granted_at": now,
            "expires_at": now + ttl,
            "phrase": LIVE_PHRASE if canonical else LEGACY_PHRASE,
            "deprecated": not canonical,
            "by": by or "",
            "note": "operator confirmed understanding",
        }
        if self.write_store == "db":
            self._grant_db(grant)
        else:
            self._grant_file(grant)
        _log.warning("live unlocked for %.1fh via %s (phrase %s)",
                     ttl / 3600, self.write_store,
                     "canonical" if canonical else "legacy-deprecated")
        out = {"ok": True, "unlock_id": grant["id"],
               "expires_at": grant["expires_at"],
               "expires_in_hours": round(ttl / 3600, 1),
               "phrase": grant["phrase"],
               "deprecated_phrase": grant["deprecated"],
               "store": self.write_store,
               "live": True}
        if grant["deprecated"]:
            out["note"] = (
                "unlock granted with the legacy phrase — next time use "
                f'confirm="{LIVE_PHRASE}"')
        else:
            out["note"] = "live unlocked — every order still needs its own gates"
        mode = _chat_mode(self.settings)
        if mode == "demo":
            out["mode_note"] = (
                "chat mode is demo — flip it with `/trade mode live` "
                "before live orders will move")
        elif mode == "unknown":
            out["mode_note"] = (
                "chat mode state not present in this checkout "
                "(Focus 1 mode switch not landed yet)")
        return out

    def _grant_db(self, grant: dict[str, Any]) -> None:
        note = json.dumps({"text": grant["note"], "phrase": grant["phrase"],
                           "deprecated": grant["deprecated"],
                           "by": grant["by"]})
        unlocks = _rows(self.db, "live_unlocks")
        if unlocks is not None:
            # Base columns only: the seam table carries exactly the
            # migrated schema; phrase/deprecated/by ride inside the
            # JSON note (see _row_to_grant).
            unlocks.put({"id": grant["id"],
                         "granted_at": grant["granted_at"],
                         "expires_at": grant["expires_at"],
                         "note": note})
            return
        self.db.execute(
            "INSERT INTO live_unlocks (id, granted_at, expires_at, note)"
            " VALUES (?,?,?,?)",
            (grant["id"], grant["granted_at"], grant["expires_at"], note))

    def _grant_file(self, grant: dict[str, Any]) -> None:
        if self.path is None:
            raise ValueError(
                "no live-unlock store available: no DB and no finance "
                "home to hold the unlock file")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {**grant, "store": "file"}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # ── read ───────────────────────────────────────────────────────

    def _live_db_grant(self) -> dict[str, Any] | None:
        if self.db is None:
            return None
        now = _ts()
        unlocks = _rows(self.db, "live_unlocks")
        if unlocks is not None:
            live = [r for r in unlocks.all()
                    if (r.get("expires_at") or 0) > now]
            if not live:
                return None
            live.sort(key=lambda r: r.get("expires_at") or 0, reverse=True)
            return _row_to_grant(live[0])
        row = self.db.query_one(
            "SELECT * FROM live_unlocks WHERE expires_at > ? "
            "ORDER BY expires_at DESC LIMIT 1", (now,))
        return _row_to_grant(row)

    def _live_file_grant(self) -> dict[str, Any] | None:
        if self.path is None or not self.path.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict):
            return None
        try:
            expires_at = float(raw.get("expires_at") or 0)
        except (TypeError, ValueError):
            return None
        if expires_at <= _ts():
            return None
        return {"id": str(raw.get("id") or ""),
                "granted_at": float(raw.get("granted_at") or 0),
                "expires_at": expires_at,
                "phrase": str(raw.get("phrase") or "legacy"),
                "deprecated": bool(raw.get("deprecated", False)),
                "by": str(raw.get("by") or ""),
                "note": str(raw.get("note") or ""),
                "store": "file"}

    def latest(self) -> dict[str, Any] | None:
        """The live grant, if any (DB preferred, file otherwise)."""
        db_grant = self._live_db_grant()
        file_grant = self._live_file_grant()
        if db_grant and file_grant:
            return (db_grant if db_grant["expires_at"] >= file_grant["expires_at"]
                    else file_grant)
        return db_grant or file_grant

    def is_live(self) -> bool:
        """True when a non-expired grant exists in either backend."""
        return self.latest() is not None

    def status(self) -> dict[str, Any]:
        """The one status verb for the live state."""
        grant = self.latest()
        mode = _chat_mode(self.settings)
        out: dict[str, Any] = {
            "live": grant is not None,
            "store": grant["store"] if grant else "none",
            "write_store": self.write_store,
            "phrase": grant["phrase"] if grant else "",
            "deprecated_phrase": bool(grant["deprecated"]) if grant else False,
            "expires_at": grant["expires_at"] if grant else None,
            "expires_in_hours": (round((grant["expires_at"] - _ts()) / 3600, 1)
                                 if grant else 0.0),
            "granted_at": grant["granted_at"] if grant else None,
            "unlock_id": grant["id"] if grant else None,
            "chat_mode": mode,
            "live_enabled": _live_enabled(self.settings),
        }
        if grant and grant["deprecated"]:
            out["note"] = (
                "granted with the legacy phrase — next unlock use "
                f'confirm="{LIVE_PHRASE}"')
        if mode == "demo":
            out["mode_note"] = (
                "chat mode is demo — live orders will not move until "
                "`/trade mode live`")
        elif mode == "unknown":
            out["mode_note"] = (
                "chat mode state not present in this checkout "
                "(Focus 1 mode switch not landed yet)")
        return out

    # ── revoke ─────────────────────────────────────────────────────

    def revoke(self, reason: str = "") -> dict[str, Any]:
        """Revoke every grant in both backends. Live goes inert."""
        had = self.latest() is not None
        if self.db is not None:
            unlocks = _rows(self.db, "live_unlocks")
            if unlocks is not None:
                unlocks.delete_where()
            else:
                self.db.execute("DELETE FROM live_unlocks")
        if self.path is not None:
            try:
                self.path.unlink()
            except OSError:
                pass
        _log.warning("live unlock revoked (%s)", reason or "operator kill")
        return {"ok": True, "had_grant": had,
                "reason": reason or "operator kill"}


# ── module conveniences ──────────────────────────────────────────────

def live_store(settings: Any = None, db: Any = None, *,
               path: str | Path | None = None) -> LiveUnlockStore:
    """The unified live-unlock store for a settings/db pair."""
    return LiveUnlockStore(settings, db, path=path)


def grant_live(confirm: str = "", settings: Any = None, db: Any = None,
               *, by: str = "") -> dict[str, Any]:
    """Grant live. See :meth:`LiveUnlockStore.grant`."""
    return LiveUnlockStore(settings, db).grant(confirm, by=by)


def live_is_on(settings: Any = None, db: Any = None, *,
               path: str | Path | None = None) -> bool:
    """True when a non-expired live grant exists."""
    return LiveUnlockStore(settings, db, path=path).is_live()


def live_status(settings: Any = None, db: Any = None, *,
                path: str | Path | None = None) -> dict[str, Any]:
    """The one status verb for the live state."""
    return LiveUnlockStore(settings, db, path=path).status()


def revoke_live(reason: str = "", settings: Any = None, db: Any = None,
                *, path: str | Path | None = None) -> dict[str, Any]:
    """Revoke every live grant. See :meth:`LiveUnlockStore.revoke`."""
    return LiveUnlockStore(settings, db, path=path).revoke(reason)


# ── shared journal fold (one journal family) ─────────────────────────

def desk_journal_path(settings: Any = None) -> Path:
    """Path of the desk's JSONL journal (the shared live journal)."""
    from .budgets import finance_paths
    _, budgets_path = finance_paths(settings)
    return Path(budgets_path).parent / "trading_journal.jsonl"


def fold_live_orders(settings: Any = None, db: Any = None, *,
                     journal_path: str | Path | None = None,
                     limit: int | None = None) -> list[dict[str, Any]]:
    """One audit fold over the shared live journal — both brokers.

    Reads the desk JSONL journal (Exness desk records + CCXT live
    records, same record family) and, when a db is given, the legacy
    ``trade_journal`` rows (old CCXT fills/kills, still read, never
    re-written). Returns normalised records, newest first, each with
    ``ts, event, broker, exchange, account_id, mode, instrument,
    side, volume, price, order_id, reason``. A record the fold cannot
    parse is skipped, never invented.
    """
    path = (Path(journal_path) if journal_path is not None
            else desk_journal_path(settings))
    out: list[dict[str, Any]] = []
    # No explicit path and no home_path on settings means no finance
    # home to read — never fall back to the default home here (test
    # stubs stay hermetic; real settings always carry a home).
    read_jsonl = not (journal_path is None and settings is not None
                      and getattr(settings, "home_path", None) is None)
    if read_jsonl and path.exists():
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            event = str(rec.get("event") or "")
            if event not in ("live_open", "live_order", "live_close",
                             "live_order_attempt", "live_order_refused",
                             "live_open_attempt", "live_unlocked", "kill",
                             "live_partial_close"):
                continue
            out.append({
                "ts": float(rec.get("ts") or 0),
                "event": event,
                "broker": str(rec.get("broker") or "exness"),
                "exchange": str(rec.get("exchange") or ""),
                "account_id": str(rec.get("account_id") or ""),
                "mode": str(rec.get("mode") or ""),
                "instrument": str(rec.get("instrument") or ""),
                "side": str(rec.get("side") or ""),
                "volume": rec.get("volume"),
                "price": rec.get("entry", rec.get("price")),
                "order_id": str(rec.get("order_id") or
                                rec.get("position_id") or ""),
                "reason": str(rec.get("reason") or rec.get("note") or ""),
                "equity_after": rec.get("equity_after"),
            })
    if db is not None:
        try:
            rows = db.query(
                "SELECT id, ts, kind, symbol, side, size, price, order_id,"
                " reason, meta_json FROM trade_journal WHERE kind='live'"
                " ORDER BY ts DESC")
        except Exception:  # noqa: BLE001 - legacy read is best effort
            rows = []
        for r in rows or []:
            try:
                meta = json.loads(r["meta_json"] or "{}")
            except (ValueError, TypeError):
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            out.append({
                "ts": float(r["ts"] or 0),
                "event": "live_order_legacy",
                "broker": str(meta.get("broker") or "ccxt"),
                "exchange": str(meta.get("exchange") or ""),
                "account_id": str(meta.get("account_id") or ""),
                "mode": "live",
                "instrument": str(r["symbol"] or ""),
                "side": str(r["side"] or ""),
                "volume": r["size"],
                "price": r["price"],
                "order_id": str(r["order_id"] or ""),
                "reason": str(r["reason"] or ""),
                "legacy_id": str(r["id"] or ""),
            })
    out.sort(key=lambda r: r["ts"], reverse=True)
    if limit is not None and limit > 0:
        out = out[:limit]
    return out


__all__ = [
    "LIVE_PHRASE",
    "LEGACY_PHRASE",
    "ACCEPTED_PHRASES",
    "DEFAULT_TTL_HOURS",
    "LIVE_UNLOCK_FILE",
    "LiveUnlockStore",
    "live_store",
    "validate_phrase",
    "grant_live",
    "live_is_on",
    "live_status",
    "revoke_live",
    "desk_journal_path",
    "fold_live_orders",
]
