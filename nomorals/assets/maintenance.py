"""Vehicle / asset maintenance — service intervals, reminders, auditable costs.

MORE_TO_ADD gap 7. NEW module; it does not rebuild any existing organ
(``nomorals/finance/`` owns money movement/budgets; this module owns the
*asset* side: what was serviced, when, at what reading, for how much).

Universal: assets are kind-tagged (``vehicle`` / ``generator`` / ``ac`` /
``laptop`` / ``appliance`` / ``other`` built in; the owner registers any
further kind at runtime with :func:`register_kind` — unlimited, no code
change, no artificial boundary), the currency is a parameter (Nigeria
default ``₦`` — never a boundary), and every pack/country is just
metadata on the asset. No locale is special-cased.

Money: integer minor units (kobo/cents) everywhere, mirroring
``nomorals/finance/ledger.py`` — float drift is impossible by
construction. ``cost_minor`` is an ``int``; ``format_cost`` renders it
against the asset's currency symbol. Corrections are new records:
a negative ``cost_minor`` is accepted only on an explicit
``adjustment=True`` record, so an accidental negative still fails
honestly while a deliberate auditable correction is always possible.

Auditability: every cost lives in :attr:`AssetLedger.records` as a
:class:`ServiceRecord` with asset id, date, odometer reading, vendor and
receipt ref. Nothing is ever deleted or overwritten silently —
retiring an asset keeps its history; removing one archives its records
as orphans (still exported by :meth:`AssetLedger.integrity`).

Durability / recovery (wave 13): every mutation is one atomic save
(unique tmp file + fsync + ``os.replace`` + directory fsync) under a
per-ledger lock, with a ``.bak`` copy of the previous good file. A
corrupt main file is recovered from ``.bak`` when possible and is
quarantined (never silently overwritten) on the next save; every
skipped row / duplicate / orphan is reported in ``load_errors``
instead of vanishing. A failed save rolls the in-memory mutation
back and raises — the caller never believes a write landed when it
did not. Batch imports save once, not per record (no slow queue of
full-file rewrites).
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Iterable

_log = logging.getLogger(__name__)

__all__ = [
    "Asset",
    "ServiceRecord",
    "Reminder",
    "AssetLedger",
    "ASSET_KINDS",
    "DEFAULT_CURRENCY",
    "known_kinds",
    "register_kind",
]

DEFAULT_CURRENCY = "₦"

#: Built-in asset kinds. ``other`` is the escape hatch; the owner may
#: register unlimited further kinds with :func:`register_kind`.
ASSET_KINDS = ("vehicle", "generator", "ac", "laptop", "appliance", "other")

_KINDS: set[str] = set(ASSET_KINDS)
_KINDS_LOCK = threading.Lock()


def known_kinds() -> tuple[str, ...]:
    """All currently registered asset kinds, sorted."""
    with _KINDS_LOCK:
        return tuple(sorted(_KINDS))


def register_kind(kind: str) -> str:
    """Register an owner-defined asset kind (unlimited, idempotent)."""
    if not isinstance(kind, str):
        raise ValueError("asset kind must be a non-empty string")
    kind = kind.strip().lower()
    if not kind:
        raise ValueError("asset kind must be a non-empty string")
    with _KINDS_LOCK:
        _KINDS.add(kind)
    return kind


def _parse_date(value: Any) -> date | None:
    """ISO date (or ``None``) from a stored value; junk fails honestly."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("bad date value")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("bad date value") from None


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a finite number")
    if isinstance(value, str) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be a finite number")
    return out


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    return _finite(value, "value")


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("value must be an integer")
    return value


@dataclass
class Asset:
    """One maintainable asset.

    ``interval_km`` / ``interval_days`` are the service schedule: a service
    is due when EITHER threshold is crossed (whichever comes first).
    Either may be ``None`` (e.g. a laptop has no odometer → time-only).
    ``status`` is ``active`` / ``retired`` (retired assets keep history
    but stop generating reminders). ``metadata`` is owner-extensible
    free-form state (serial numbers, location, warranty, …).
    """

    name: str
    kind: str = "other"
    currency: str = DEFAULT_CURRENCY
    pack: str = "NG"
    purchase_date: date | None = None
    odometer_km: float = 0.0
    interval_km: float | None = None
    interval_days: int | None = None
    last_service_date: date | None = None
    last_service_km: float = 0.0
    notes: str = ""
    status: str = "active"
    metadata: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("asset name must be a non-empty string")
        self.name = self.name.strip()
        if not isinstance(self.kind, str):
            raise ValueError("asset kind must be a string")
        self.kind = self.kind.strip().lower()
        for _f in ("currency","pack","notes","status","id"):
            if not isinstance(getattr(self,_f), str):
                raise ValueError(f"asset {_f} must be a string")
        with _KINDS_LOCK:
            known = self.kind in _KINDS
        if not known:
            raise ValueError(
                f"unknown asset kind {self.kind!r}; use one of "
                f"{ASSET_KINDS}, 'other', or register_kind({self.kind!r})")
        if self.status not in ("active", "retired"):
            raise ValueError(
                f"asset status must be active|retired, got {self.status!r}")
        if self.interval_km is not None:
            self.interval_km = _finite(self.interval_km, "interval_km")
            if self.interval_km <= 0:
                raise ValueError("interval_km must be positive")
        if self.interval_days is not None:
            if isinstance(self.interval_days, bool):
                raise ValueError("interval_days must be a positive integer")
            if not isinstance(self.interval_days, int):
                raise ValueError("interval_days must be a positive integer")
            self.interval_days = self.interval_days
            if self.interval_days <= 0:
                raise ValueError("interval_days must be positive")
        self.odometer_km = _finite(self.odometer_km, "odometer_km")
        self.last_service_km = _finite(self.last_service_km,
                                       "last_service_km")
        if self.odometer_km < 0:
            raise ValueError("odometer_km must not be negative")
        if self.last_service_km < 0:
            raise ValueError("last_service_km must not be negative")
        if not isinstance(self.metadata, dict):
            raise ValueError("asset metadata must be an object")

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON shape (dates as ISO strings, ``None`` stays ``None``)."""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "currency": self.currency,
            "pack": self.pack,
            "purchase_date": self.purchase_date.isoformat() if self.purchase_date else None,
            "odometer_km": self.odometer_km,
            "interval_km": self.interval_km,
            "interval_days": self.interval_days,
            "last_service_date": self.last_service_date.isoformat() if self.last_service_date else None,
            "last_service_km": self.last_service_km,
            "notes": self.notes,
            "status": self.status,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> Asset:
        """Rebuild from :meth:`to_dict`; a missing/ill-typed name fails honestly."""
        if not isinstance(row, dict):
            raise ValueError(f"bad asset row: not an object: {row!r}")
        name = row.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"bad asset row: no name in {row!r}")
        kind = str(row.get("kind", "other")).strip().lower() or "other"
        # A kind registered by the owner in a previous process must not
        # make its own durable ledger unloadable: loading registers it.
        register_kind(kind)
        metadata = row.get("metadata") or {}
        return cls(
            id=str(row["id"]) if row.get("id") else uuid.uuid4().hex[:12],
            name=name,
            kind=kind,
            currency=str(row.get("currency", DEFAULT_CURRENCY)),
            pack=str(row.get("pack", "NG")),
            purchase_date=_parse_date(row.get("purchase_date")),
            odometer_km=_finite(row.get("odometer_km", 0.0), "odometer_km"),
            interval_km=_as_float(row.get("interval_km")),
            interval_days=_as_int(row.get("interval_days")),
            last_service_date=_parse_date(row.get("last_service_date")),
            last_service_km=_finite(row.get("last_service_km", 0.0),
                                    "last_service_km"),
            notes=str(row.get("notes", "")),
            status=str(row.get("status", "active")),
            metadata=dict(metadata) if isinstance(metadata, dict) else (_ for _ in ()).throw(ValueError("bad asset row: metadata must be an object")),
        )


@dataclass(frozen=True)
class ServiceRecord:
    """One auditable service event — the ledger entry for a cost."""

    asset_id: str
    service_date: date
    description: str
    cost_minor: int = 0
    odometer_km: float | None = None
    vendor: str = ""
    receipt_ref: str = ""
    adjustment: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self) -> None:
        if not str(self.asset_id or "").strip():
            raise ValueError("service record needs an asset_id")
        if not isinstance(self.service_date, date):
            raise ValueError("service_date must be a date")
        if isinstance(self.cost_minor, bool) or not isinstance(
                self.cost_minor, int):
            # Accept integral floats from JSON-ish callers, refuse drift.
            if isinstance(self.cost_minor, float) \
                    and self.cost_minor.is_integer():
                object.__setattr__(self, "cost_minor", int(self.cost_minor))
            else:
                raise ValueError("cost_minor must be an integer (minor units)")
        if self.cost_minor < 0 and not self.adjustment:
            raise ValueError(
                "cost_minor must not be negative "
                "(pass adjustment=True for an auditable correction)")
        if self.odometer_km is not None:
            km = _finite(self.odometer_km, "odometer_km")
            if km < 0:
                raise ValueError("odometer_km must not be negative")
            object.__setattr__(self, "odometer_km", km)

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON shape (date as an ISO string)."""
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "service_date": self.service_date.isoformat(),
            "description": self.description,
            "cost_minor": self.cost_minor,
            "odometer_km": self.odometer_km,
            "vendor": self.vendor,
            "receipt_ref": self.receipt_ref,
            "adjustment": self.adjustment,
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> ServiceRecord:
        """Rebuild from :meth:`to_dict`; a bad/missing date fails honestly."""
        if not isinstance(row, dict):
            raise ValueError(f"bad service record row: not an object: {row!r}")
        service_date = _parse_date(row.get("service_date"))
        if service_date is None:
            raise ValueError(f"bad service record row: no service_date in {row!r}")
        if not row.get("asset_id"):
            raise ValueError(f"bad service record row: no asset_id in {row!r}")
        cost = row.get("cost_minor", 0)
        if isinstance(cost, bool):
            raise ValueError("bad service record row: boolean cost_minor")
        return cls(
            id=str(row["id"]) if row.get("id") else uuid.uuid4().hex[:12],
            asset_id=str(row["asset_id"]),
            service_date=service_date,
            description=str(row.get("description", "")),
            cost_minor=cost if isinstance(cost,int) and not isinstance(cost,bool) else (_ for _ in ()).throw(ValueError("bad service record row: cost_minor must be integer")),
            odometer_km=_as_float(row.get("odometer_km")),
            vendor=str(row.get("vendor", "")),
            receipt_ref=str(row.get("receipt_ref", "")),
            adjustment=row.get("adjustment", False) if isinstance(row.get("adjustment", False), bool) else (_ for _ in ()).throw(ValueError("bad service record row: adjustment must be boolean")),
        )


@dataclass(frozen=True)
class Reminder:
    """A due / upcoming service reminder for one asset."""

    asset_id: str
    asset_name: str
    reason: str  # "km" | "time" | "km+time"
    overdue: bool
    detail: str
    due_km: float | None = None
    due_date: date | None = None
    days_overdue: int = 0
    km_overdue: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON shape."""
        return {
            "asset_id": self.asset_id, "asset_name": self.asset_name,
            "reason": self.reason, "overdue": self.overdue,
            "detail": self.detail, "due_km": self.due_km,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "days_overdue": self.days_overdue,
            "km_overdue": self.km_overdue,
        }


class AssetLedger:
    """Registry of assets + their full service/cost history.

    JSON-backed when a ``path`` is given (the /assets surface stores it
    at ``<home>/data/assets.json``); in-memory when it is not. Load is
    tolerant but honest: a missing file starts empty, a corrupt file
    recovers from ``<path>.bak`` when that parses, bad rows are skipped
    and named in :attr:`load_errors`, duplicate ids keep the first row
    and are reported, and records for unknown assets are retained as
    :attr:`orphaned_records` (audit trail), never silently dropped.
    Saves are atomic (unique tmp + fsync + replace) under a lock; a
    failed save rolls back and raises.
    """

    def __init__(self, path: str | None = None) -> None:
        self.path = path
        self.assets: dict[str, Asset] = {}
        self.records: list[ServiceRecord] = []
        self.orphaned_records: list[ServiceRecord] = []
        self.load_errors: list[str] = []
        self.recovered_from_backup = False
        self._corrupt_main = False
        self._lock = threading.RLock()
        if path:
            self._load()

    # ── persistence ──────────────────────────────────────────────
    def _read_file(self, path: str) -> dict[str, Any]:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            raise ValueError("ledger file is not a JSON object")
        return raw

    def _load(self) -> None:
        assert self.path
        raw: dict[str, Any] | None = None
        try:
            raw = self._read_file(self.path)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            self._corrupt_main = True
            self.load_errors.append(
                f"main ledger unreadable ({exc}); trying backup")
            try:
                raw = self._read_file(self.path + ".bak")
                self.recovered_from_backup = True
                self.load_errors.append("recovered from .bak backup")
            except (OSError, ValueError) as bak_exc:
                self.load_errors.append(
                    f"backup also unreadable ({bak_exc}); starting empty, "
                    "corrupt file quarantined on next save")
                return
        assert raw is not None
        for row in raw.get("assets") or []:
            try:
                asset = Asset.from_dict(row)
            except (TypeError, ValueError) as exc:
                self.load_errors.append(f"skipped asset row: {exc}")
                continue
            if asset.id in self.assets:
                self.load_errors.append(
                    f"duplicate asset id {asset.id!r} skipped (first wins)")
                continue
            self.assets[asset.id] = asset
        seen_records: set[str] = set()
        for row in raw.get("records") or []:
            try:
                record = ServiceRecord.from_dict(row)
            except (TypeError, ValueError, KeyError) as exc:
                self.load_errors.append(f"skipped service row: {exc}")
                continue
            if record.id in seen_records:
                self.load_errors.append(
                    f"duplicate service record id {record.id!r} skipped")
                continue
            seen_records.add(record.id)
            if record.asset_id not in self.assets:
                self.orphaned_records.append(record)
                self.load_errors.append(
                    f"orphaned service record {record.id!r} "
                    f"(unknown asset {record.asset_id!r}) retained")
                continue
            self.records.append(record)

    def _snapshot(self) -> tuple[dict[str, Asset], list[ServiceRecord],
                                 list[ServiceRecord]]:
        return (dict(self.assets), list(self.records),
                list(self.orphaned_records))

    def _restore(self, snap: tuple[dict[str, Asset], list[ServiceRecord],
                                   list[ServiceRecord]]) -> None:
        self.assets, self.records, self.orphaned_records = snap

    def _save(self) -> None:
        """Atomic durable save; raises OSError (never silent)."""
        if not self.path:
            return
        parent = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(parent, exist_ok=True)
        if self._corrupt_main and os.path.exists(self.path):
            # Quarantine the corrupt original before replacing it —
            # recovery evidence is never destroyed by a later save.
            quarantine = f"{self.path}.corrupt-{int(time.time())}"
            try:
                shutil.copyfile(self.path, quarantine)
            except OSError:
                _log.warning("assets: could not quarantine %s", self.path)
            self._corrupt_main = False
        payload = json.dumps(
            {"assets": [a.to_dict() for a in self.assets.values()],
             "records": [r.to_dict() for r in
                         self.records + self.orphaned_records]},
            ensure_ascii=False)
        fd, tmp = tempfile.mkstemp(dir=parent, prefix=".assets-",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            if os.path.exists(self.path) and not self.recovered_from_backup:
                try:
                    shutil.copyfile(self.path, self.path + ".bak")
                except OSError:
                    pass  # backup is best-effort; main write is the truth
            os.replace(tmp, self.path)
            self.recovered_from_backup = False
            try:
                dir_fd = os.open(parent, os.O_RDONLY)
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

    def _mutate(self, fn: Any) -> Any:
        """Run ``fn`` under the lock; roll back if the save fails."""
        with self._lock:
            snap = self._snapshot()
            # Asset objects are mutable; snapshot their dicts too so a
            # failed save cannot leave half-updated last-service state.
            asset_state = {aid: a.to_dict()
                           for aid, a in self.assets.items()}
            try:
                result = fn()
                self._save()
            except BaseException:
                self._restore(snap)
                for aid, row in asset_state.items():
                    if aid in self.assets:
                        restored = Asset.from_dict(row)
                        self.assets[aid].__dict__.update(restored.__dict__)
                raise
            return result

    # -- assets ---------------------------------------------------------
    def add_asset(self, asset: Asset) -> Asset:
        """Register one asset durably (duplicate id refused)."""
        def _add() -> Asset:
            if asset.id in self.assets:
                raise ValueError(f"asset {asset.id!r} already registered")
            self.assets[asset.id] = asset
            return asset
        return self._mutate(_add)

    def add_assets(self, assets: Iterable[Asset]) -> list[Asset]:
        """Register many assets with ONE save (batch lane, no rewrite queue)."""
        batch = list(assets)
        def _add() -> list[Asset]:
            seen: set[str] = set()
            for asset in batch:
                if asset.id in self.assets or asset.id in seen:
                    raise ValueError(
                        f"asset {asset.id!r} already registered")
                seen.add(asset.id)
            for asset in batch:
                self.assets[asset.id] = asset
            return batch
        return self._mutate(_add)

    def get_asset(self, asset_id: str) -> Asset:
        """One asset by id (unknown id fails honestly)."""
        try:
            return self.assets[asset_id]
        except KeyError:
            raise ValueError(f"unknown asset {asset_id!r}") from None

    def resolve_asset(self, ref: str) -> Asset | None:
        """Exact id, else unique id-prefix / exact name, else None."""
        ref = (ref or "").strip()
        if not ref:
            return None
        if ref in self.assets:
            return self.assets[ref]
        matches = [a for aid, a in self.assets.items()
                   if aid.startswith(ref)]
        if len(matches) == 1:
            return matches[0]
        by_name = [a for a in self.assets.values()
                   if a.name.lower() == ref.lower()]
        return by_name[0] if len(by_name) == 1 else None

    def list_assets(self, *, kind: str | None = None,
                    status: str | None = None,
                    search: str = "") -> list[Asset]:
        """Assets filtered by kind/status/free-text, name-sorted."""
        needle = (search or "").strip().lower()
        out = []
        for asset in self.assets.values():
            if kind and asset.kind != kind.lower():
                continue
            if status and asset.status != status:
                continue
            if needle and needle not in " ".join(
                    [asset.name, asset.kind, asset.notes,
                     str(asset.metadata)]).lower():
                continue
            out.append(asset)
        return sorted(out, key=lambda a: a.name.lower())

    def update_asset(self, asset_id: str, **fields: Any) -> Asset:
        """Validated partial update (id immutable), one atomic save."""
        if "id" in fields:
            raise ValueError("asset id is immutable")
        def _update() -> Asset:
            current = self.get_asset(asset_id)
            updated = replace(current, **fields)
            self.assets[asset_id] = updated
            return updated
        return self._mutate(_update)

    def retire_asset(self, asset_id: str, *, retired: bool = True) -> Asset:
        """Retire/reactivate: history kept, reminders stop/start."""
        return self.update_asset(
            asset_id, status="retired" if retired else "active")

    def remove_asset(self, asset_id: str) -> Asset:
        """Remove an asset; its records become retained orphans (audit)."""
        def _remove() -> Asset:
            asset = self.get_asset(asset_id)
            del self.assets[asset_id]
            keep: list[ServiceRecord] = []
            for record in self.records:
                if record.asset_id == asset_id:
                    self.orphaned_records.append(record)
                else:
                    keep.append(record)
            self.records = keep
            return asset
        return self._mutate(_remove)

    # -- service logging --------------------------------------------------
    def _apply_record(self, record: ServiceRecord) -> None:
        asset = self.get_asset(record.asset_id)
        if any(r.id == record.id
               for r in self.records + self.orphaned_records):
            raise ValueError(
                f"service record {record.id!r} already logged")
        if record.odometer_km is not None:
            # Odometer must not go backwards relative to services on or
            # before this date (a backdated historical entry is fine).
            prior = [r.odometer_km for r in self.records
                     if r.asset_id == record.asset_id
                     and r.odometer_km is not None
                     and r.service_date <= record.service_date]
            if prior and record.odometer_km < max(prior):
                raise ValueError("odometer reading went backwards")
            if record.odometer_km < asset.last_service_km \
                    and (asset.last_service_date is None
                         or record.service_date >= asset.last_service_date):
                raise ValueError("odometer reading went backwards")
        self.records.append(record)
        # Last-service state follows the LATEST service, so logging a
        # backdated record never regresses the schedule.
        latest = max(
            (r for r in self.records if r.asset_id == record.asset_id),
            key=lambda r: (r.service_date, r.odometer_km or 0.0))
        asset.last_service_date = latest.service_date
        if latest.odometer_km is not None:
            asset.last_service_km = latest.odometer_km
        if record.odometer_km is not None:
            asset.odometer_km = max(asset.odometer_km, record.odometer_km)

    def log_service(self, record: ServiceRecord) -> ServiceRecord:
        """Append a service record; updates the asset's last-service state.

        The record is appended, never mutated — the ledger is the audit
        trail. Validation runs BEFORE the append, so a refused record
        leaves no trace (in memory or on disk); a failed save rolls back.
        """
        return self._mutate(lambda: (self._apply_record(record), record)[1])

    def log_services(self, records: Iterable[ServiceRecord]
                     ) -> list[ServiceRecord]:
        """Append many records with ONE save; all-or-nothing."""
        batch = list(records)
        def _log() -> list[ServiceRecord]:
            for record in batch:
                self._apply_record(record)
            return batch
        return self._mutate(_log)

    def history(self, asset_id: str, *, since: date | None = None,
                until: date | None = None, vendor: str = ""
                ) -> list[ServiceRecord]:
        """Service history for one asset, chronological, filterable."""
        self.get_asset(asset_id)
        out = [r for r in self.records if r.asset_id == asset_id
               and (since is None or r.service_date >= since)
               and (until is None or r.service_date <= until)
               and (not vendor or vendor.lower() in r.vendor.lower())]
        return sorted(out, key=lambda r: (r.service_date, r.id))

    # -- reminders / forecast ----------------------------------------------
    def due_reminders(
        self,
        as_of: date,
        *,
        current_km: dict[str, float] | None = None,
        upcoming_days: int = 14,
        upcoming_km_fraction: float = 0.1,
        include_retired: bool = False,
    ) -> list[Reminder]:
        """Reminders for services due now or within ``upcoming_days``.

        Fires when the km threshold OR the time threshold is crossed
        (whichever first) — never requires both. A never-serviced asset
        schedules from its purchase date. ``due_date`` is the actual
        calendar due date (baseline + interval). Overdue reminders sort
        first, most overdue first, so nothing urgent hides in a list.
        """
        if isinstance(upcoming_days, bool) or int(upcoming_days) < 0:
            raise ValueError("upcoming_days must be >= 0")
        upcoming_days = int(upcoming_days)
        current_km = current_km or {}
        out: list[Reminder] = []
        with self._lock:
            assets = list(self.assets.values())
        for asset in assets:
            if asset.status == "retired" and not include_retired:
                continue
            km_now = _finite(current_km.get(asset.id, asset.odometer_km),
                             "current_km")
            if km_now < 0:
                raise ValueError("current_km must not be negative")
            baseline = asset.last_service_date or asset.purchase_date
            due_date = (baseline + timedelta(days=asset.interval_days)
                        if baseline is not None
                        and asset.interval_days is not None else None)
            days_since = ((as_of - baseline).days
                          if baseline is not None else None)
            km_since = km_now - asset.last_service_km
            km_due = (asset.interval_km is not None
                      and km_since >= asset.interval_km)
            km_soon = (
                asset.interval_km is not None and not km_due
                and km_since >= asset.interval_km
                * (1.0 - max(0.0, min(1.0, upcoming_km_fraction))))
            time_due = (asset.interval_days is not None
                        and days_since is not None
                        and days_since >= asset.interval_days)
            time_soon = (
                asset.interval_days is not None and days_since is not None
                and not time_due
                and days_since >= asset.interval_days - upcoming_days)
            if km_due and time_due:
                reason, overdue = "km+time", True
            elif km_due:
                reason, overdue = "km", True
            elif time_due:
                reason, overdue = "time", True
            elif km_soon or time_soon:
                reason = ("km" if km_soon and not time_soon else
                          "time" if time_soon and not km_soon else "km+time")
                overdue = False
            else:
                continue
            due_km = (asset.last_service_km + asset.interval_km
                      if asset.interval_km is not None else None)
            days_overdue = (max(0, days_since - asset.interval_days)
                            if time_due and days_since is not None
                            and asset.interval_days is not None else 0)
            km_overdue = (max(0.0, km_since - asset.interval_km)
                          if km_due and asset.interval_km is not None
                          else 0.0)
            out.append(Reminder(
                asset_id=asset.id, asset_name=asset.name, reason=reason,
                overdue=overdue,
                detail=(
                    f"{asset.name}: service "
                    f"{'OVERDUE' if overdue else 'due soon'} "
                    f"({reason}; {km_now:.0f} km, last service "
                    f"{asset.last_service_date}, due {due_date})"),
                due_km=due_km, due_date=due_date,
                days_overdue=days_overdue, km_overdue=km_overdue))
        out.sort(key=lambda r: (not r.overdue, -r.days_overdue,
                                -r.km_overdue, r.asset_name.lower()))
        return out

    def forecast(self, asset_id: str, *, as_of: date | None = None,
                 current_km: float | None = None,
                 km_per_day: float | None = None) -> dict[str, Any]:
        """Next-service forecast: due date/km + projected km due date."""
        asset = self.get_asset(asset_id)
        as_of = as_of or date.today()
        km_now = _finite(asset.odometer_km if current_km is None
                         else current_km, "current_km")
        baseline = asset.last_service_date or asset.purchase_date
        due_date = (baseline + timedelta(days=asset.interval_days)
                    if baseline is not None
                    and asset.interval_days is not None else None)
        due_km = (asset.last_service_km + asset.interval_km
                  if asset.interval_km is not None else None)
        projected_km_date = None
        if due_km is not None and km_per_day:
            rate = _finite(km_per_day, "km_per_day")
            if rate <= 0:
                raise ValueError("km_per_day must be positive")
            days_left = max(0.0, (due_km - km_now) / rate)
            projected_km_date = as_of + timedelta(days=math.ceil(days_left))
        candidates = [d for d in (due_date, projected_km_date) if d]
        return {
            "asset_id": asset.id, "asset_name": asset.name,
            "as_of": as_of.isoformat(), "current_km": km_now,
            "due_date": due_date.isoformat() if due_date else None,
            "due_km": due_km,
            "km_remaining": (due_km - km_now if due_km is not None
                             else None),
            "days_remaining": ((due_date - as_of).days
                               if due_date else None),
            "projected_km_due_date": (projected_km_date.isoformat()
                                      if projected_km_date else None),
            "next_due_date": (min(candidates).isoformat()
                              if candidates else None),
            "overdue": bool(
                (due_date and as_of >= due_date)
                or (due_km is not None and km_now >= due_km)),
        }

    # -- costs / audit ------------------------------------------------------
    def total_cost(self, asset_id: str, *, currency: str | None = None) -> int:
        """Total minor-unit cost for one asset (all records, auditable).

        ``currency`` is checked, never silently ignored: asking for a
        total in a currency the asset does not use fails honestly
        instead of returning a mislabelled number.
        """
        asset = self.get_asset(asset_id)
        if currency is not None and currency != asset.currency:
            raise ValueError(
                f"asset {asset_id!r} costs are in {asset.currency!r}, "
                f"not {currency!r}; no FX conversion is invented here")
        return sum(r.cost_minor for r in self.records
                   if r.asset_id == asset_id)

    def total_cost_all(self) -> dict[str, int]:
        """Total minor-unit cost per asset id."""
        totals: dict[str, int] = {}
        for r in self.records:
            totals[r.asset_id] = totals.get(r.asset_id, 0) + r.cost_minor
        return totals

    def summary(self) -> dict[str, Any]:
        """Fleet summary: counts + cost by kind/currency/vendor/month."""
        by_kind: dict[str, dict[str, int]] = {}
        by_currency: dict[str, int] = {}
        by_vendor: dict[str, int] = {}
        by_month: dict[str, int] = {}
        for asset in self.assets.values():
            row = by_kind.setdefault(
                asset.kind, {"assets": 0, "cost_minor": 0})
            row["assets"] += 1
        for record in self.records:
            asset = self.assets.get(record.asset_id)
            if asset is not None:
                by_kind[asset.kind]["cost_minor"] += record.cost_minor
                by_currency[asset.currency] = (
                    by_currency.get(asset.currency, 0) + record.cost_minor)
            if record.vendor:
                by_vendor[record.vendor] = (
                    by_vendor.get(record.vendor, 0) + record.cost_minor)
            month = record.service_date.isoformat()[:7]
            by_month[month] = by_month.get(month, 0) + record.cost_minor
        return {
            "assets": len(self.assets),
            "active": sum(1 for a in self.assets.values()
                          if a.status == "active"),
            "retired": sum(1 for a in self.assets.values()
                           if a.status == "retired"),
            "records": len(self.records),
            "orphaned_records": len(self.orphaned_records),
            "by_kind": by_kind, "by_currency": by_currency,
            "by_vendor": by_vendor, "by_month": dict(sorted(by_month.items())),
            "load_errors": list(self.load_errors),
            "recovered_from_backup": self.recovered_from_backup,
        }

    def integrity(self) -> dict[str, Any]:
        """Audit the ledger: orphans, duplicates, odometer regressions,
        last-service drift vs the records (the audit trail is truth)."""
        problems: list[str] = list(self.load_errors)
        seen: set[str] = set()
        for record in self.records + self.orphaned_records:
            if record.id in seen:
                problems.append(f"duplicate record id {record.id!r}")
            seen.add(record.id)
        for record in self.orphaned_records:
            problems.append(
                f"orphaned record {record.id!r} for unknown asset "
                f"{record.asset_id!r}")
        for asset in self.assets.values():
            rows = sorted(
                (r for r in self.records if r.asset_id == asset.id),
                key=lambda r: r.service_date)
            readings = [r.odometer_km for r in rows
                        if r.odometer_km is not None]
            if readings != sorted(readings):
                problems.append(
                    f"asset {asset.id!r} odometer regresses in history")
            if rows and asset.last_service_date != rows[-1].service_date:
                problems.append(
                    f"asset {asset.id!r} last_service_date "
                    f"{asset.last_service_date} != latest record "
                    f"{rows[-1].service_date} (repair() resyncs)")
        return {"ok": not problems, "problems": problems,
                "assets": len(self.assets), "records": len(self.records),
                "orphaned_records": len(self.orphaned_records)}

    def repair(self) -> dict[str, Any]:
        """Resync last-service state from the records; one atomic save."""
        def _repair() -> dict[str, Any]:
            fixed = 0
            for asset in self.assets.values():
                rows = [r for r in self.records
                        if r.asset_id == asset.id]
                if not rows:
                    continue
                latest = max(rows, key=lambda r: (
                    r.service_date, r.odometer_km or 0.0))
                if asset.last_service_date != latest.service_date:
                    asset.last_service_date = latest.service_date
                    fixed += 1
                if latest.odometer_km is not None:
                    asset.last_service_km = latest.odometer_km
                    asset.odometer_km = max(asset.odometer_km,
                                            latest.odometer_km)
            return {"ok": True, "fixed": fixed}
        return self._mutate(_repair)

    def export_dict(self) -> dict[str, Any]:
        """Full snapshot (assets + records + orphans) as plain dicts."""
        return {
            "assets": [a.to_dict() for a in self.assets.values()],
            "records": [r.to_dict() for r in
                        self.records + self.orphaned_records],
        }

    def import_dict(self, payload: dict[str, Any], *,
                    replace_existing: bool = False) -> dict[str, Any]:
        """Import a snapshot; merge by id (existing wins) or replace."""
        if not isinstance(payload, dict):
            raise ValueError("import payload must be an object")
        assets = [Asset.from_dict(r) for r in payload.get("assets") or []]
        records = [ServiceRecord.from_dict(r)
                   for r in payload.get("records") or []]
        def _import() -> dict[str, Any]:
            added_assets = added_records = skipped = 0
            if replace_existing:
                self.assets.clear()
                self.records.clear()
                self.orphaned_records.clear()
            for asset in assets:
                if asset.id in self.assets:
                    skipped += 1
                    continue
                self.assets[asset.id] = asset
                added_assets += 1
            known_ids = {r.id for r in
                         self.records + self.orphaned_records}
            for record in records:
                if record.id in known_ids:
                    skipped += 1
                    continue
                known_ids.add(record.id)
                if record.asset_id in self.assets:
                    self.records.append(record)
                else:
                    self.orphaned_records.append(record)
                added_records += 1
            return {"ok": True, "added_assets": added_assets,
                    "added_records": added_records, "skipped": skipped}
        return self._mutate(_import)

    def export_ledger(self) -> list[dict[str, Any]]:
        """Full audit export: every cost record as plain dicts."""
        return [
            {
                "id": r.id,
                "asset_id": r.asset_id,
                "asset_name": self.assets[r.asset_id].name if r.asset_id in self.assets else "?",
                "date": r.service_date.isoformat(),
                "description": r.description,
                "cost_minor": r.cost_minor,
                "odometer_km": r.odometer_km,
                "vendor": r.vendor,
                "receipt_ref": r.receipt_ref,
                "adjustment": r.adjustment,
            }
            for r in self.records
        ]

    @staticmethod
    def format_cost(cost_minor: int, currency: str = DEFAULT_CURRENCY) -> str:
        """Render integer minor units as ``₦12,500.00``-style text."""
        sign = "-" if cost_minor < 0 else ""
        return f"{sign}{currency}{abs(cost_minor) / 100:,.2f}"
