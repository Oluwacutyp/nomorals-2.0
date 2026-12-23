"""Durable commerce store: the eight dormant organs' records as one JSON file.

Layout: ``<home>/data/commerce.json`` (the /store surface points it at
Devon's home; in-memory when no path is given)::

    {"products": [<Catalog product dict>, ...],
     "payments": [<Payment.to_dict()>, ...],
     "invoices": [<Invoice.to_dict()>, ...],
     "subscriptions": [<Subscription.to_dict()>, ...],
     "disputes": [<Dispute.to_dict()>, ...],
     "tickets": [<Ticket.to_dict()>, ...],
     "shipments": [{"id", "carrier", "waybill", "order_ref", ...}, ...],
     "journal": [<JournalEntry.to_dict()>, ...],
     "unreconciled": [{"reference", "amount_minor", "reason", "ts"}, ...],
     "sales": [<Sale.to_dict()>, ...],
     "stock": [{"product_id", "qty", "threshold", "was_out", "restocked",
                "updated_ts"}, ...],
     "care_log": [{"id", "customer", "kind", "product_id", "ts"}, ...],
     "listings": [{"id", "product_id", "marketplace", "status", "title",
                   "price_minor", "url", "ts", "pack"}, ...],
     "dunning": [<dunning-attempt row>, ...]}

The persistence shape mirrors
:class:`nomorals.shows.store.ShowStore`: tolerant load (a missing file
starts empty, a bad row is skipped), atomic tmp+replace save after
every mutation. A file that is not JSON at all is QUARANTINED (renamed
to ``commerce.json.corrupt-<epoch>``) and the load RAISES — a torn or
hand-edited money store must never silently start empty and lose every
payment. The organs themselves (``payments.py``, ``catalog.py``, ...)
stay pure: they never touch this file. This store rehydrates them
from the recorded dicts and writes them back.

Stdlib only.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["CommerceStore", "default_commerce_path"]

from ..core.paths import nm_home
from . import limits


def default_commerce_path(home: Path | str | None = None) -> Path:
    """The durable commerce file under a home (``<home>/data/commerce.json``).

    With no home given, the data home (``$NM_HOME``, default
    ``~/.nomorals``) — slice 194: the old ``Path.home()`` default
    pointed at ``~/data/`` regardless of ``NM_HOME``. No caller in
    the tree depends on the old location: every production caller
    passes an explicit home.
    """
    base = Path(home) if home is not None else nm_home()
    return base / "data" / "commerce.json"


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` atomically AND durably (wave 9).

    The old tmp+replace had no fsync: a power loss could resurrect
    the previous file (or a zero-length one) despite the replace —
    for a money store that is a silent rollback of payments.  Route
    through storage's ``atomic_write_bytes`` (unique tmp, fsync,
    replace, directory fsync)."""
    from ..storage.db import atomic_write_bytes

    atomic_write_bytes(path, text.encode("utf-8"))


_SECTIONS: tuple[str, ...] = (
    "products", "payments", "invoices", "subscriptions", "disputes",
    "tickets", "shipments", "journal", "unreconciled", "dunning",
    "sales", "stock", "care_log", "listings",
)


def _is_row(section: str, row: dict[str, Any]) -> bool:
    """A stored row is well-formed enough to rehydrate, else skipped."""
    required: dict[str, tuple[str, ...]] = {
        "products": ("id", "name", "price_minor"),
        "payments": ("id", "reference", "amount_minor"),
        "invoices": ("id", "customer", "amount_minor"),
        "subscriptions": ("id", "customer", "amount_minor"),
        "disputes": ("id", "payment_reference", "amount_minor"),
        "tickets": ("id", "message"),
        "shipments": ("id", "waybill"),
        "sales": ("id", "product_id"),
        "care_log": ("id", "customer", "kind"),
        "listings": ("id", "product_id", "marketplace"),
    }
    keys = required.get(section, ("id",))
    return all(row.get(key) not in (None, "") for key in keys)


class CommerceStore:
    """Commerce records, durable JSON, one atomic file."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._data: dict[str, list[dict[str, Any]]] = {
            section: [] for section in _SECTIONS}
        #: Unknown top-level keys from a newer/older writer, preserved
        #: verbatim on save (wave 9: they used to be silently dropped
        #: on the first mutation — forward-compat data loss).
        self._unknown: dict[str, Any] = {}
        #: Rows skipped by tolerant load, counted per section and
        #: surfaced via :meth:`load_report` instead of vanishing.
        self._dropped: dict[str, int] = {}
        self._batch_depth = 0
        self._batch_dirty = False
        if self.path is not None:
            self._load()

    # ── load / save ────────────────────────────────────────────────

    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            bad = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                os.replace(self.path, bad)
            except OSError:
                bad = self.path
            raise ValueError(
                f"commerce store is corrupt — quarantined to {bad}: {exc}"
            ) from exc
        if not isinstance(raw, dict):
            raise ValueError(
                f"commerce store must hold an object, found "
                f"{type(raw).__name__}")
        self._unknown = {k: v for k, v in raw.items()
                         if k not in _SECTIONS}
        for section in _SECTIONS:
            rows = raw.get(section, []) or []
            if not isinstance(rows, list):
                self._dropped[section] = 1
                rows = []
            kept = []
            for row in rows:
                if not isinstance(row, dict):
                    self._dropped[section] = \
                        self._dropped.get(section, 0) + 1
                    continue
                # Journal/unreconciled rows key on reference, not id.
                if section in ("journal", "unreconciled"):
                    if row.get("payment_reference") or row.get("reference"):
                        kept.append(dict(row))
                    continue
                # Stock rows key on product_id, not id.
                if section == "stock":
                    if row.get("product_id"):
                        kept.append(dict(row))
                    continue
                if _is_row(section, row):
                    kept.append(dict(row))
            dropped = len(rows) - len(kept)
            if dropped:
                self._dropped[section] = max(
                    self._dropped.get(section, 0), dropped)
            self._data[section] = kept

    def load_report(self) -> dict[str, Any]:
        """Honest load accounting: kept/dropped rows, unknown keys."""
        with self._lock:
            return {
                "path": str(self.path) if self.path else None,
                "sections": {s: len(self._data[s]) for s in _SECTIONS},
                "dropped_rows": dict(self._dropped),
                "unknown_keys_preserved": sorted(self._unknown),
            }

    def _save(self) -> None:
        if self._batch_depth > 0:
            # Inside batch(): one durable write at the end, not one
            # whole-file rewrite per record (dunning paid two per
            # subscription; sales recording was O(n^2) in file size).
            self._batch_dirty = True
            return
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {**self._unknown,
                   **{section: list(rows)
                      for section, rows in self._data.items()}}
        _atomic_write_text(
            self.path, json.dumps(payload, indent=2, sort_keys=True))

    def batch(self) -> Any:
        """Context manager: defer the durable write to one flush.

        Mutations inside apply in memory immediately (reads see them);
        the file is written once on exit — including on exception, so
        a half-finished tick's completed charges are never stranded
        only in RAM.  Nesting is counted."""
        store = self

        class _Batch:
            def __enter__(self) -> CommerceStore:
                with store._lock:
                    store._batch_depth += 1
                return store

            def __exit__(self, *exc: object) -> None:
                with store._lock:
                    store._batch_depth = max(0, store._batch_depth - 1)
                    if store._batch_depth == 0 and store._batch_dirty:
                        store._batch_dirty = False
                        store._save()

        return _Batch()

    def record_many(self, section: str, rows: list[dict[str, Any]],
                    *, key: str = "id") -> int:
        """Upsert many rows into ``section`` with ONE save.

        Keyed upsert (later row wins, order of first appearance kept
        for existing rows; new rows append in input order)."""
        if section not in _SECTIONS:
            raise ValueError(f"unknown commerce section {section!r}")
        with self._lock, self.batch():
            existing = {str(r.get(key)): i
                        for i, r in enumerate(self._data[section])}
            for row in rows:
                entry = dict(row)
                k = str(entry.get(key) or "")
                if not k:
                    raise ValueError(f"{section} row needs {key}")
                if k in existing:
                    self._data[section][existing[k]] = entry
                else:
                    existing[k] = len(self._data[section])
                    self._data[section].append(entry)
            self._save()
        return len(rows)

    def _rows(self, section: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._data[section]]

    def _set(self, section: str, rows: list[dict[str, Any]]) -> None:
        with self._lock:
            self._data[section] = [dict(row) for row in rows]
            self._save()

    # ── catalog ────────────────────────────────────────────────────

    def catalog(self) -> Any:
        """A :class:`Catalog` over the stored products."""
        from .catalog import Catalog

        return Catalog(self._rows("products"))

    def save_catalog(self, catalog: Any) -> None:
        self._set("products", catalog.list())

    # ── payments ───────────────────────────────────────────────────

    def gateway(self, *, http: Any = None, keys: Any = None,
                now: Any = None) -> Any:
        """A :class:`PaymentGateway` rehydrated from the stored records.

        ``now`` (a ``() -> float`` clock) is forwarded to the gateway —
        the dunning driver runs its ticks against an injected clock in
        tests; production passes none and gets ``time.time``.
        """
        from .payments import Dispute, Invoice, Payment, PaymentGateway, Subscription

        gw = PaymentGateway(keys=keys, http=http, now=now)
        gw.payments = [Payment(**row) for row in self._rows("payments")]
        gw.invoices = [Invoice(**row) for row in self._rows("invoices")]
        gw.subscriptions = [Subscription(**row)
                            for row in self._rows("subscriptions")]
        gw.disputes = [Dispute(**row) for row in self._rows("disputes")]
        return gw

    def save_gateway(self, gateway: Any) -> None:
        with self._lock:
            self._data["payments"] = [p.to_dict()
                                      for p in gateway.payments]
            self._data["invoices"] = [i.to_dict()
                                      for i in gateway.invoices]
            self._data["subscriptions"] = [s.to_dict()
                                           for s in gateway.subscriptions]
            self._data["disputes"] = [d.to_dict()
                                      for d in gateway.disputes]
            self._save()

    # ── dunning journal ──────────────────────────────────────────────

    def record_dunning_attempt(self, row: dict[str, Any]) -> dict[str, Any]:
        """Append one dunning-attempt row (outcome per subscription).

        A row needs an ``id`` (the dunning section's only required key);
        the driver writes ``subscription_id``, ``customer``, ``provider``,
        ``amount_minor``, ``currency``, ``outcome`` (``charged`` |
        ``failed_retry`` | ``past_due`` | ``skipped_no_key`` |
        ``skipped_bad_record``), ``attempt``, ``reference``, ``reason``
        and ``ts``. The journal is the money trail: a retry is never
        silent, a skipped subscription is never dropped.
        """
        entry = dict(row)
        if not str(entry.get("id") or "").strip():
            raise ValueError("dunning attempt needs an id")
        with self._lock:
            rows = [r for r in self._data["dunning"]
                    if str(r.get("id")) != str(entry["id"])]
            rows.append(entry)
            self._data["dunning"] = rows
            self._save()
            return dict(entry)

    def list_dunning_attempts(self, *,
                              limit: int | None = None) -> list[dict[str, Any]]:
        """Most recent dunning attempts first.

        ``limit=None`` resolves NM_COMMERCE_DUNNING_JOURNAL_LIMIT
        (protective default 50); ``limit=0`` (or env 0) = all rows.
        """
        rows = self._rows("dunning")
        rows.sort(key=lambda r: float(r.get("ts") or 0.0), reverse=True)
        effective = limits.dunning_journal_limit() if limit is None \
            else (int(limit) if int(limit) > 0 else None)
        return rows if effective is None else rows[:effective]

    # ── support ────────────────────────────────────────────────────

    def inbox(self) -> Any:
        """A :class:`SupportInbox` rehydrated from the stored tickets."""
        from .support import SupportInbox, Ticket

        inbox = SupportInbox()
        inbox.tickets = [Ticket(**row) for row in self._rows("tickets")]
        return inbox

    def save_inbox(self, inbox: Any) -> None:
        self._set("tickets", [t.to_dict() for t in inbox.tickets])

    # ── shipments ──────────────────────────────────────────────────

    def record_shipment(self, shipment: dict[str, Any]) -> dict[str, Any]:
        """Store a shipment row (carrier + waybill + order ref)."""
        row = dict(shipment)
        if not str(row.get("id") or "").strip():
            raise ValueError("shipment needs an id")
        if not str(row.get("waybill") or "").strip():
            raise ValueError("shipment needs a waybill")
        with self._lock:
            rows = [r for r in self._data["shipments"]
                    if str(r.get("id")) != str(row["id"])]
            rows.append(row)
            self._data["shipments"] = rows
            self._save()
            return dict(row)

    def list_shipments(self) -> list[dict[str, Any]]:
        return self._rows("shipments")

    def find_shipment(self, carrier: str, waybill: str) -> dict[str, Any] | None:
        for row in self._rows("shipments"):
            if (str(row.get("carrier", "")).lower()
                    == (carrier or "").strip().lower()
                    and str(row.get("waybill", "")).strip()
                    == (waybill or "").strip()):
                return dict(row)
        return None

    # ── reconciliation journal ─────────────────────────────────────

    def reconciler(self, *, ledger: Any = None,
                   ledger_path: str | Path | None = None) -> Any:
        """A :class:`Reconciler` with the stored journal restored.

        The reconciler's own ``journal`` / ``unreconciled`` / ``_seen_refs``
        are rebuilt from the stored rows, so a duplicate reference is
        still rejected after a restart and entries keep their ids.
        """
        from .reconciliation import JournalEntry, Reconciler

        rec = Reconciler(ledger=ledger, ledger_path=ledger_path)
        rec.journal = [JournalEntry(**row)
                       for row in self._rows("journal")]
        rec.unreconciled = self._rows("unreconciled")
        rec._seen_refs = {str(e.payment_reference) for e in rec.journal}
        return rec

    def save_reconciler(self, reconciler: Any) -> None:
        with self._lock:
            self._data["journal"] = [e.to_dict()
                                     for e in reconciler.journal]
            self._data["unreconciled"] = [dict(u)
                                          for u in reconciler.unreconciled]
            self._save()

    # ── sales (what-sold analytics) ──────────────────────────────────

    def record_sale(self, sale: Any) -> dict[str, Any]:
        """Append one product-level sale row (Sale or dict)."""
        row = sale.to_dict() if hasattr(sale, "to_dict") else dict(sale)
        if not str(row.get("id") or "").strip():
            raise ValueError("sale needs an id")
        if not str(row.get("product_id") or "").strip():
            raise ValueError("sale needs a product_id")
        with self._lock:
            rows = [r for r in self._data["sales"]
                    if str(r.get("id")) != str(row["id"])]
            rows.append(row)
            self._data["sales"] = rows
            self._save()
            return dict(row)

    def list_sales(self) -> list[dict[str, Any]]:
        rows = self._rows("sales")
        rows.sort(key=lambda r: float(r.get("ts") or 0.0))
        return rows

    # ── counted stock ────────────────────────────────────────────────

    def set_stock_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """Upsert one counted-stock row (keyed by product_id)."""
        entry = dict(row)
        if not str(entry.get("product_id") or "").strip():
            raise ValueError("stock row needs a product_id")
        with self._lock:
            rows = [r for r in self._data["stock"]
                    if str(r.get("product_id"))
                    != str(entry["product_id"])]
            rows.append(entry)
            self._data["stock"] = rows
            self._save()
            return dict(entry)

    def list_stock_rows(self) -> list[dict[str, Any]]:
        return self._rows("stock")

    def get_stock_row(self, product_id: str) -> dict[str, Any] | None:
        for row in self._rows("stock"):
            if str(row.get("product_id")) == str(product_id):
                return dict(row)
        return None

    # ── loyalty care log ─────────────────────────────────────────────

    def record_care(self, row: dict[str, Any]) -> dict[str, Any]:
        """Append one sent care-message log row (cap enforcement reads it)."""
        entry = dict(row)
        if not str(entry.get("id") or "").strip():
            raise ValueError("care row needs an id")
        if not str(entry.get("customer") or "").strip():
            raise ValueError("care row needs a customer")
        with self._lock:
            rows = [r for r in self._data["care_log"]
                    if str(r.get("id")) != str(entry["id"])]
            rows.append(entry)
            self._data["care_log"] = rows
            self._save()
            return dict(entry)

    def list_care(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        """Most recent care rows first.

        ``limit=None`` resolves NM_COMMERCE_CARE_LOG_LIMIT (protective
        default 100); ``limit=0`` (or env 0) = all rows.
        """
        rows = self._rows("care_log")
        rows.sort(key=lambda r: float(r.get("ts") or 0.0), reverse=True)
        effective = limits.care_log_limit() if limit is None \
            else (int(limit) if int(limit) > 0 else None)
        return rows if effective is None else rows[:effective]

    # ── marketplace listings ─────────────────────────────────────────

    def record_listing(self, row: dict[str, Any]) -> dict[str, Any]:
        """Upsert one marketplace listing row (keyed by id)."""
        entry = dict(row)
        if not str(entry.get("id") or "").strip():
            raise ValueError("listing needs an id")
        if not str(entry.get("product_id") or "").strip():
            raise ValueError("listing needs a product_id")
        with self._lock:
            rows = [r for r in self._data["listings"]
                    if str(r.get("id")) != str(entry["id"])]
            rows.append(entry)
            self._data["listings"] = rows
            self._save()
            return dict(entry)

    def list_listings(self) -> list[dict[str, Any]]:
        rows = self._rows("listings")
        rows.sort(key=lambda r: float(r.get("ts") or 0.0))
        return rows
