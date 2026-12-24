"""Arena world snapshot persistence (wave 41).

Waves 38-40 generated the living world deterministically and
named the owed leg: *festival/chronicle snapshot persistence
beyond deterministic regeneration*.  Regeneration alone cannot
prove what members actually saw: if a generator changes in a
later wave, yesterday's festival silently rewrites itself.
This store is the memory:

* :class:`SnapshotStore` -- atomic JSON (tmp + replace +
  fsync, the ClaimLedger pattern), tenant-sealed keys
  ``<kind>:<tenant>:<key>``, corrupt state refuses by name
  instead of resetting to amnesia.
* First write wins.  Re-recording the identical packet is a
  replay (``status="replayed"``); re-recording a *different*
  packet under the same key is generator drift -- the original
  snapshot stays the history of record, the drift is recorded
  beside it (both hashes, when seen) and reported, never
  silently overwritten.
* Every record carries the sha256 of the canonical packet, so
  :meth:`SnapshotStore.audit` can re-derive and compare
  without trusting the stored body, and a tampered body fails
  its own hash by name.
* :func:`snapshot_world` records one day's festival month,
  chronicle, living-day packet and poster/design packet in
  one call -- the exact packets the commands render.

No money moves here; snapshots are history, not ledger.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

__all__ = ["SnapshotStore", "SnapshotCorrupt", "snapshot_world",
           "packet_hash", "SNAPSHOT_KINDS"]

SNAPSHOT_KINDS = ("festival", "chronicle", "living_day", "poster")
_SCHEMA = "arena.snapshot/v1"


class SnapshotCorrupt(RuntimeError):
    """Stored snapshot state is unreadable -- refuse, never reset."""


def packet_hash(packet: Any) -> str:
    canonical = json.dumps(packet, sort_keys=True,
                           separators=(",", ":"),
                           ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _tenant(tenant: str) -> str:
    return str(tenant or "default").strip() or "default"


class SnapshotStore:
    """First-write-wins world history, one JSON file per arena."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._records: dict[str, dict[str, Any]] = {}
        if self.path and self.path.exists():
            try:
                raw = json.loads(self.path.read_text())
            except Exception as exc:  # noqa: BLE001 - named refusal
                raise SnapshotCorrupt(
                    f"snapshot store {self.path} is corrupt "
                    f"({exc}); refusing to reset world history") \
                    from exc
            if not isinstance(raw, dict) or \
                    raw.get("schema") != _SCHEMA or \
                    not isinstance(raw.get("records"), dict):
                raise SnapshotCorrupt(
                    f"snapshot store {self.path} has unknown "
                    "schema; refusing to reset world history")
            self._records = raw["records"]

    @property
    def persistent(self) -> bool:
        return self.path is not None

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"schema": _SCHEMA, "records": self._records},
            sort_keys=True, ensure_ascii=False)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @staticmethod
    def _key(kind: str, tenant: str, key: str) -> str:
        if kind not in SNAPSHOT_KINDS:
            raise ValueError(
                f"unknown snapshot kind {kind!r}; "
                f"kinds are {SNAPSHOT_KINDS}")
        return f"{kind}:{_tenant(tenant)}:{key}"

    def record(self, kind: str, tenant: str, key: str,
               packet: dict[str, Any]) -> dict[str, Any]:
        """Record one rendered packet; first write is history.

        Returns ``{status: recorded|replayed|drift, hash, ...}``.
        Drift keeps the original and appends a drift note --
        a generator change must never rewrite what members saw.
        """
        full = self._key(kind, tenant, str(key))
        digest = packet_hash(packet)
        existing = self._records.get(full)
        if existing is None:
            self._records[full] = {
                "kind": kind, "tenant": _tenant(tenant),
                "key": str(key), "hash": digest,
                "packet": packet, "recorded_at": time.time(),
                "drift": [],
            }
            self._save()
            return {"status": "recorded", "hash": digest,
                    "persistent": self.persistent}
        if existing.get("hash") == digest:
            return {"status": "replayed", "hash": digest,
                    "persistent": self.persistent}
        note = {"seen_hash": digest, "seen_at": time.time()}
        if note["seen_hash"] not in {
                d.get("seen_hash") for d in existing["drift"]}:
            existing["drift"].append(note)
            self._save()
        return {"status": "drift", "hash": existing["hash"],
                "seen_hash": digest,
                "persistent": self.persistent,
                "detail": "generator drift: regenerated packet "
                          "differs from the snapshot members "
                          "saw; original kept as history"}

    def get(self, kind: str, tenant: str,
            key: str) -> Optional[dict[str, Any]]:
        rec = self._records.get(self._key(kind, tenant, str(key)))
        return json.loads(json.dumps(rec)) if rec else None

    def history(self, tenant: str = "",
                kind: str = "") -> list[dict[str, Any]]:
        """Snapshot index (hashes + drift, no packet bodies)."""
        rows = []
        for rec in self._records.values():
            if tenant and rec["tenant"] != _tenant(tenant):
                continue
            if kind and rec["kind"] != kind:
                continue
            rows.append({
                "kind": rec["kind"], "tenant": rec["tenant"],
                "key": rec["key"], "hash": rec["hash"],
                "recorded_at": rec["recorded_at"],
                "drift_count": len(rec.get("drift") or []),
            })
        rows.sort(key=lambda r: (r["tenant"], r["kind"], r["key"]))
        return rows

    def audit(self, regenerate: Callable[
            [str, str, str], Optional[dict[str, Any]]]
            ) -> dict[str, Any]:
        """Re-derive every snapshot and compare hashes.

        ``regenerate(kind, tenant, key)`` returns the packet the
        current generator produces, or None when it cannot.
        Tampered bodies (stored packet != stored hash) fail by
        name before regeneration is even consulted.
        """
        ok, drifted, tampered, unregenerable = [], [], [], []
        for rec in self._records.values():
            ident = f"{rec['kind']}:{rec['tenant']}:{rec['key']}"
            if packet_hash(rec.get("packet")) != rec.get("hash"):
                tampered.append(ident)
                continue
            fresh = regenerate(rec["kind"], rec["tenant"],
                               rec["key"])
            if fresh is None:
                unregenerable.append(ident)
            elif packet_hash(fresh) == rec["hash"]:
                ok.append(ident)
            else:
                drifted.append(ident)
        return {"ok": not (drifted or tampered),
                "verified": sorted(ok),
                "drifted": sorted(drifted),
                "tampered": sorted(tampered),
                "unregenerable": sorted(unregenerable),
                "total": len(self._records)}


def snapshot_world(store: SnapshotStore, tenant: str, *,
                   day: date | None = None,
                   member: str = "") -> dict[str, Any]:
    """Record the day's festival, chronicle, living day, poster.

    The same generators the commands render -- what is stored
    is byte-for-byte what members were shown.
    """
    from .festival import generate_festival_month, world_chronicle
    from .today import living_day_packet, poster_packet

    day = day or date.today()
    festival = generate_festival_month(
        tenant, year=day.year, month=day.month)
    chronicle = world_chronicle(tenant, day=day)
    # Member is presentation, not world state: snapshot the
    # shared packet so audit regeneration is exact.
    living = living_day_packet(tenant, day=day)
    poster = poster_packet(tenant, day=day)
    return {
        "tenant": _tenant(tenant), "day": day.isoformat(),
        "festival": store.record(
            "festival", tenant,
            f"{day.year:04d}-{day.month:02d}", festival),
        "chronicle": store.record(
            "chronicle", tenant, day.isoformat(), chronicle),
        "living_day": store.record(
            "living_day", tenant, day.isoformat(), living),
        "poster": store.record(
            "poster", tenant,
            f"{day.isoformat()}|{poster['headline']}", poster),
        "persistent": store.persistent,
    }


def regenerate_packet(kind: str, tenant: str,
                      key: str) -> Optional[dict[str, Any]]:
    """The audit regenerator for the four snapshot kinds."""
    from .festival import generate_festival_month, world_chronicle
    from .today import living_day_packet, poster_packet

    try:
        if kind == "festival":
            year, month = key.split("-")
            return generate_festival_month(
                tenant, year=int(year), month=int(month))
        if kind == "poster":
            day_s, _, headline = key.partition("|")
            return poster_packet(
                tenant, text=headline or "The Arena",
                day=date.fromisoformat(day_s))
        day = date.fromisoformat(key)
        if kind == "chronicle":
            return world_chronicle(tenant, day=day)
        if kind == "living_day":
            # Member is presentation, not world state: the
            # stored packet may carry a member greeting, so a
            # memberless regeneration can honestly drift.
            return living_day_packet(tenant, day=day)
    except Exception:  # noqa: BLE001 - audit names it unregenerable
        return None
    return None
