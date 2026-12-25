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
from typing import Any, Callable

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
            key: str) -> dict[str, Any] | None:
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
            [str, str, str], dict[str, Any] | None]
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

    # -- wave 42: drift report, portable bundle, history render --
    def drift_report(self, tenant: str = "") -> dict[str, Any]:
        """Every generator-drift note, named: which snapshot,
        original hash vs seen hash, when. Drift is history
        about the generator, surfaced -- never hidden."""
        rows = []
        for rec in self._records.values():
            if tenant and rec["tenant"] != _tenant(tenant):
                continue
            for note in rec.get("drift") or []:
                rows.append({
                    "kind": rec["kind"], "tenant": rec["tenant"],
                    "key": rec["key"],
                    "original_hash": rec["hash"],
                    "seen_hash": note.get("seen_hash"),
                    "seen_at": note.get("seen_at")})
        rows.sort(key=lambda r: (r["tenant"], r["kind"],
                                 r["key"], r["seen_at"] or 0))
        return {"drift_count": len(rows), "drift": rows,
                "clean": not rows}

    def export_bundle(self, tenant: str = "") -> dict[str, Any]:
        """Portable world-history bundle (one tenant or all).
        Every record re-verified against its own hash before
        export; a tampered record refuses the whole bundle by
        name instead of travelling."""
        records = []
        for rec in self._records.values():
            if tenant and rec["tenant"] != _tenant(tenant):
                continue
            if packet_hash(rec.get("packet")) != rec.get("hash"):
                raise SnapshotCorrupt(
                    f"snapshot {rec['kind']}:{rec['tenant']}:"
                    f"{rec['key']} fails its own hash; refusing "
                    "to export tampered history")
            records.append(json.loads(json.dumps(rec)))
        records.sort(key=lambda r: (r["tenant"], r["kind"],
                                    r["key"]))
        bundle = {"schema": "arena.snapshot-bundle/v1",
                  "tenant": _tenant(tenant) if tenant else "",
                  "records": records,
                  "exported_at": time.time()}
        bundle["bundle_hash"] = packet_hash(records)
        return bundle

    def import_bundle(self, bundle: dict[str, Any]
                      ) -> dict[str, Any]:
        """Import a bundle first-write-wins: identical records
        replay, conflicting records drift (original kept),
        hash-failing records refuse by name. Tenant seals are
        preserved exactly -- a bundle never re-tenants."""
        if not isinstance(bundle, dict) or \
                bundle.get("schema") != \
                "arena.snapshot-bundle/v1" or \
                not isinstance(bundle.get("records"), list):
            raise SnapshotCorrupt(
                "unknown snapshot bundle schema; refusing import")
        if bundle.get("bundle_hash") != \
                packet_hash(bundle["records"]):
            raise SnapshotCorrupt(
                "snapshot bundle hash mismatch; refusing import")
        imported = replayed = drifted = 0
        for rec in bundle["records"]:
            if packet_hash(rec.get("packet")) != rec.get("hash"):
                raise SnapshotCorrupt(
                    f"bundle record {rec.get('kind')}:"
                    f"{rec.get('tenant')}:{rec.get('key')} fails "
                    "its own hash; refusing import")
            verdict = self.record(rec["kind"], rec["tenant"],
                                  rec["key"], rec["packet"])
            if verdict["status"] == "recorded":
                imported += 1
                # Preserve original drift notes on fresh import.
                full = self._key(rec["kind"], rec["tenant"],
                                 rec["key"])
                if rec.get("drift"):
                    self._records[full]["drift"] = \
                        json.loads(json.dumps(rec["drift"]))
                    self._save()
            elif verdict["status"] == "replayed":
                replayed += 1
            else:
                drifted += 1
        return {"imported": imported, "replayed": replayed,
                "drifted": drifted,
                "total": len(bundle["records"])}

    def render_history(self, tenant: str, *,
                       limit: int = 10) -> dict[str, Any]:
        """Designed history page: newest snapshots first, drift
        named inline. Plain-text twin included for surfaces
        that cannot wear the design."""
        rows = [r for r in self.history(tenant=tenant)]
        rows.sort(key=lambda r: r["recorded_at"] or 0,
                  reverse=True)
        shown = rows[:max(1, int(limit))]
        lines = [f"📜 World history — {_tenant(tenant)} "
                 f"({len(rows)} snapshots)"]
        for r in shown:
            drift = (f" ⚠️ drift×{r['drift_count']}"
                     if r["drift_count"] else "")
            lines.append(
                f"• {r['kind']} {r['key']} "
                f"#{r['hash'][:10]}{drift}")
        if len(rows) > len(shown):
            lines.append(f"…and {len(rows) - len(shown)} earlier")
        if not rows:
            lines.append("No snapshots yet — the world renders "
                         "first, then remembers.")
        return {"tenant": _tenant(tenant), "total": len(rows),
                "shown": shown, "plain": "\n".join(lines)}

    # -- wave 43: almanac -- diff / search / on-this-day /
    #    coverage over the remembered world --
    def diff(self, tenant: str, kind: str, key_a: str,
             key_b: str) -> dict[str, Any]:
        """Field-level diff between two snapshots of one kind.
        Missing side refuses by name; identical hashes are an
        honest empty diff, never invented change."""
        a = self.get(kind, tenant, key_a)
        b = self.get(kind, tenant, key_b)
        if a is None or b is None:
            missing = [k for k, rec in
                       ((key_a, a), (key_b, b)) if rec is None]
            return {"ok": False, "error": (
                f"no {kind} snapshot for {missing} "
                f"(tenant {_tenant(tenant)})")}
        pa, pb = a.get("packet") or {}, b.get("packet") or {}
        changed, added, removed = {}, [], []
        for field in sorted(set(pa) | set(pb)):
            if field not in pa:
                added.append(field)
            elif field not in pb:
                removed.append(field)
            elif pa[field] != pb[field]:
                changed[field] = {"from": pa[field],
                                  "to": pb[field]}
        return {"ok": True, "kind": kind,
                "tenant": _tenant(tenant),
                "from_key": str(key_a), "to_key": str(key_b),
                "identical": a["hash"] == b["hash"],
                "changed": changed, "added": added,
                "removed": removed,
                "from_hash": a["hash"], "to_hash": b["hash"]}

    def search(self, tenant: str, query: str, *,
               limit: int = 20) -> dict[str, Any]:
        """Full-text search over remembered packets (tenant
        sealed): kind/key + the matched snippet, newest first.
        Empty query refuses; no match is an honest empty."""
        needle = str(query or "").strip().lower()
        if not needle:
            return {"ok": False, "error": "search query empty"}
        hits = []
        for rec in self._records.values():
            if rec["tenant"] != _tenant(tenant):
                continue
            body = json.dumps(rec.get("packet") or {},
                              ensure_ascii=False)
            idx = body.lower().find(needle)
            if idx < 0:
                continue
            start = max(0, idx - 40)
            hits.append({
                "kind": rec["kind"], "key": rec["key"],
                "hash": rec["hash"],
                "recorded_at": rec["recorded_at"],
                "snippet": body[start:idx + len(needle) + 40]})
        hits.sort(key=lambda h: h["recorded_at"] or 0,
                  reverse=True)
        return {"ok": True, "tenant": _tenant(tenant),
                "query": str(query), "total": len(hits),
                "hits": hits[:max(1, int(limit))]}

    def on_this_day(self, tenant: str, month_day: str
                    ) -> dict[str, Any]:
        """Anniversaries: snapshots whose key carries this
        MM-DD in any year (poster keys included)."""
        md = str(month_day or "").strip()
        parts = md.split("-")
        if len(parts) != 2 or not all(
                p.isdigit() for p in parts) \
                or not 1 <= int(parts[0]) <= 12 \
                or not 1 <= int(parts[1]) <= 31:
            return {"ok": False, "error": (
                "on_this_day needs MM-DD")}
        md = f"{int(parts[0]):02d}-{int(parts[1]):02d}"
        rows = [r for r in self.history(tenant=tenant)
                if f"-{md}" in r["key"]
                or r["key"].endswith(md)]
        rows.sort(key=lambda r: r["key"])
        return {"ok": True, "tenant": _tenant(tenant),
                "month_day": md, "total": len(rows),
                "snapshots": rows}

    def coverage(self, tenant: str) -> dict[str, Any]:
        """Recorded-day coverage: which days the world is
        remembered for, the gaps between first and last, and
        the longest consecutive streak. Gaps are named, never
        papered over with regenerated packets."""
        from datetime import date as _date
        from datetime import timedelta
        days = set()
        for rec in self._records.values():
            if rec["tenant"] != _tenant(tenant):
                continue
            head = str(rec["key"]).split("|")[0]
            try:
                days.add(_date.fromisoformat(head))
            except ValueError:
                continue
        if not days:
            return {"ok": True, "tenant": _tenant(tenant),
                    "recorded_days": 0, "first": None,
                    "last": None, "gaps": [],
                    "longest_streak": 0, "current_streak": 0}
        ordered = sorted(days)
        gaps, streak, longest = [], 1, 1
        for prev, cur in zip(ordered, ordered[1:]):
            delta = (cur - prev).days
            if delta == 1:
                streak += 1
                longest = max(longest, streak)
            else:
                gaps.extend(
                    (prev + timedelta(days=i)).isoformat()
                    for i in range(1, delta))
                streak = 1
        return {"ok": True, "tenant": _tenant(tenant),
                "recorded_days": len(ordered),
                "first": ordered[0].isoformat(),
                "last": ordered[-1].isoformat(),
                "gaps": gaps, "gap_count": len(gaps),
                "longest_streak": longest,
                "current_streak": streak}

    def render_almanac(self, tenant: str, *,
                       month_day: str = "") -> dict[str, Any]:
        """Designed almanac page: coverage + streaks + drift +
        on-this-day anniversaries, plain twin included."""
        cov = self.coverage(tenant)
        drift = self.drift_report(tenant)
        lines = [f"📚 World almanac — {_tenant(tenant)}"]
        if not cov["recorded_days"]:
            lines.append("No remembered days yet — the world "
                         "renders first, then remembers.")
        else:
            lines.append(
                f"Remembered {cov['recorded_days']} day(s), "
                f"{cov['first']} → {cov['last']}; longest "
                f"streak {cov['longest_streak']}d, current "
                f"{cov['current_streak']}d, "
                f"{cov['gap_count']} gap day(s) named in "
                "coverage.")
        if drift["drift_count"]:
            lines.append(
                f"⚠️ {drift['drift_count']} generator-drift "
                "note(s) — originals kept as history")
        anniversaries = None
        if month_day:
            anniversaries = self.on_this_day(tenant, month_day)
            if anniversaries.get("ok") \
                    and anniversaries["total"]:
                lines.append(
                    f"On {anniversaries['month_day']} in "
                    "world history:")
                lines += [f"• {r['kind']} {r['key']}"
                          for r in anniversaries["snapshots"]]
        return {"tenant": _tenant(tenant), "coverage": cov,
                "drift_count": drift["drift_count"],
                "anniversaries": anniversaries,
                "plain": "\n".join(lines)}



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
                      key: str) -> dict[str, Any] | None:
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
