"""Price watchers — "track this for me" as persistent monitoring.

"Track Lagos→London flights for me" → a persistent watcher → a Duffel
price check on the scheduler → an owner-DM alert when the fare drops.
The alert payload format follows the telegram-flight-ai-assistant
pattern: route, previous→current, savings %, scarcity signal, and
[Book] [Dismiss] action buttons.

Rules:
- Scheduler-backed and persistent (SQLite). Survives restarts.
- Never spams: one alert per drop level, not one per check.
- Owner-only. Prices are advisory — booking still goes through
  #70's confirmation gate + #69's mandate.

Scheduler seam: ``ensure_schedule(scheduler)`` registers a daily cron
with action ``PRICE_WATCH_ACTION``; the host calls ``check_all()``
when that action fires.
"""

from __future__ import annotations

import re
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_path

_log = get_logger(__name__)

__all__ = [
    "PriceWatcher",
    "PriceWatch",
    "PriceAlert",
    "PricePoint",
    "PRICE_WATCH_ACTION",
    "PRICE_WATCH_JOB",
    "PRICE_WATCH_TOOL",
    "ensure_schedule",
    "check_all",
    "run_price_watch_tick_once",
    "parse_watch_request",
    "format_alert",
    "format_watches",
    "trend_stats",
    "forecast",
    "verdict_banner",
    "VERDICT_BUY",
    "VERDICT_WAIT",
    "VERDICT_WATCH",
    "NOTIFY_DROP",
    "NOTIFY_RISE",
    "NOTIFY_ANY",
]

#: Scheduler action name the host dispatches to :func:`check_all`.
PRICE_WATCH_ACTION = "price_watch_check"

#: Cron: daily price check at 07:00.
WATCH_CRON = "0 7 * * *"
PRICE_WATCH_JOB = "price watch"
PRICE_WATCH_TICK_TOOL = "__price_watch_tick__"

#: Verdicts from :func:`forecast` (Hopper-style buy-now/wait guidance).
VERDICT_BUY = "buy"
VERDICT_WAIT = "wait"
VERDICT_WATCH = "watch"

#: Alert trigger modes.
NOTIFY_DROP = "drop"
NOTIFY_RISE = "rise"
NOTIFY_ANY = "any"

def _default_db_path() -> str:
    """Default watches DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/travel/watches.db`` regardless of
    ``NM_HOME`` (slice 166: a default ``PriceWatcher()`` — and the
    ``/flight`` chat drive, which constructs it bare — read/wrote
    the real home even in an isolated-home drive). A test that
    reassigns ``_DEFAULT_DB`` still wins: the reassignment lands in
    the module globals and is read here first.
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("travel", "watches.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _naira(kobo: int) -> str:
    return f"₦{kobo / 100:,.0f}"


def _short(amount_kobo: int) -> str:
    """₦450,000 → '₦450k'."""
    n = amount_kobo / 100
    if n >= 1000:
        return f"₦{n / 1000:,.1f}k".replace(".0k", "k")
    return f"₦{n:,.0f}"


def _to_minor(amount: str, currency: str) -> int:
    """Decimal amount string → minor units (kobo/cents)."""
    try:
        return int(round(float(amount) * 100))
    except (TypeError, ValueError):
        return 0


@dataclass
class PriceWatch:
    id: str
    origin: str
    destination: str
    departure_date: str  # YYYY-MM-DD
    target_kobo: int = 0  # 0 = no target, alert on any drop ≥ threshold
    threshold_pct: float = 10.0
    last_kobo: int = 0
    last_currency: str = ""
    alerted_kobo: int = 0  # price level already alerted at
    active: bool = True
    created_at: float = 0.0
    last_checked: float = 0.0
    notify_on: str = NOTIFY_DROP  # drop | rise | any
    cooldown_h: float = 24.0  # min hours between repeat alerts

    @property
    def route(self) -> str:
        return f"{self.origin}→{self.destination}"


@dataclass
class PriceAlert:
    watch_id: str
    route: str
    previous_kobo: int
    current_kobo: int
    savings_pct: float
    scarcity: str = ""
    text: str = ""
    buttons: list = field(default_factory=list)
    kind: str = NOTIFY_DROP  # drop | rise
    trend_line: str = ""
    verdict: str = ""  # "🟢 BUY NOW …" banner, filled from forecast()

    def __post_init__(self) -> None:
        if not self.text:
            self.text = format_alert(self)
        if not self.buttons:
            self.buttons = [
                [("✈️ Book", f"book_flight:{self.watch_id}"),
                 ("Dismiss", f"dismiss_watch:{self.watch_id}")],
            ]


@dataclass
class PricePoint:
    date: str
    amount_kobo: int
    currency: str = ""
    cheapest: bool = False


def format_alert(alert: PriceAlert, *,
                 budget_kobo: int | None = None,
                 programs: list | None = None) -> str:
    # #75: budget line + points-vs-cash when provided.
    prev = _short(alert.previous_kobo)
    curr = _short(alert.current_kobo)
    if alert.kind == NOTIFY_RISE:
        lines = [
            f"📈 {alert.route} climbing: {prev} → {curr} "
            f"(+{alert.savings_pct:.0f}%).",
        ]
        close = "Fares are moving up — book soon if this trip matters."
    else:
        lines = [
            f"✈️ {alert.route} dropped: {prev} → {curr} "
            f"({alert.savings_pct:.0f}% off).",
        ]
        close = "Want it? Book before the fare moves again."
    if alert.trend_line:
        lines.append(alert.trend_line)
    if alert.verdict:
        lines.append(alert.verdict)
    if alert.scarcity:
        lines.append(alert.scarcity)
    if budget_kobo:
        if alert.current_kobo <= budget_kobo:
            lines.append(f"within your {_short(budget_kobo)} budget ✅")
        else:
            lines.append(
                f"over budget by "
                f"₦{(alert.current_kobo - budget_kobo) / 100:,.0f} ⚠️")
    if programs:
        from .display import points_vs_cash
        pvc = points_vs_cash(alert.current_kobo, programs)
        if pvc:
            lines.append(f"🎖️ {pvc}")
    lines.append(close)
    return "\n".join(lines)


# ── price history + Hopper-style forecast ─────────────────────────────────

def trend_stats(points: list[PricePoint]) -> dict[str, Any]:
    """Min/avg/max + 7-day moving average from price history. Pure."""
    vals = [p.amount_kobo for p in points if p.amount_kobo > 0]
    if not vals:
        return {}
    stats: dict[str, Any] = {
        "n": len(vals),
        "low": min(vals),
        "high": max(vals),
        "avg": sum(vals) / len(vals),
        "latest": vals[-1],
    }
    # 7-day moving average over the trailing points (each check ≈ daily)
    tail = vals[-7:]
    stats["avg7"] = sum(tail) / len(tail)
    if len(vals) >= 2:
        prev = vals[-2]
        stats["day_change_pct"] = (
            (vals[-1] - prev) / prev * 100 if prev else 0.0)
    return stats


def forecast(points: list[PricePoint]) -> dict[str, Any]:
    """Hopper-style buy-now/wait guidance from price history. Pure.

    Heuristic, honest about limits: airline revenue management is dynamic,
    so this is a signal, not a guarantee. Needs ≥3 points for a verdict
    beyond "watch".
    """
    stats = trend_stats(points)
    if not stats or stats["n"] < 3:
        return {"verdict": VERDICT_WATCH, "confidence": 0.0,
                "reasons": ["not enough price history yet — check back "
                            "after a few days of tracking"]}
    latest = stats["latest"]
    reasons: list[str] = []
    score = 0.0  # positive → buy, negative → wait
    # 30-day (available) low
    low = stats["low"]
    if latest <= low * 1.02:
        score += 2.0
        reasons.append(f"at/near the {_short(low)} low we've seen")
    elif latest <= stats["avg"] * 0.95:
        score += 1.0
        reasons.append(f"{(1 - latest / stats['avg']) * 100:.0f}% below "
                       f"the average ({_short(int(stats['avg']))})")
    # vs 7-day moving average
    avg7 = stats["avg7"]
    if latest >= avg7 * 1.05:
        score -= 1.5
        reasons.append(f"{(latest / avg7 - 1) * 100:.0f}% above the 7-day "
                       f"average — trending up")
    elif latest <= avg7 * 0.97:
        score += 1.0
        reasons.append("below the 7-day average — trending down")
    # day-over-day momentum
    day = stats.get("day_change_pct", 0.0)
    if day >= 5:
        score -= 0.5
        reasons.append(f"up {day:.0f}% since yesterday")
    elif day <= -5:
        score += 0.5
        reasons.append(f"down {abs(day):.0f}% since yesterday")
    if score >= 1.5:
        verdict = VERDICT_BUY
    elif score <= -1.0:
        verdict = VERDICT_WAIT
    else:
        verdict = VERDICT_WATCH
    confidence = min(0.95, 0.35 + 0.15 * abs(score))
    return {"verdict": verdict, "confidence": round(confidence, 2),
            "reasons": reasons or ["prices are flat — keep watching"],
            "stats": stats}


def verdict_banner(fc: dict[str, Any]) -> str:
    """'🟢 BUY NOW — at the 30-day low (confidence 80%)'"""
    v = fc.get("verdict", VERDICT_WATCH)
    conf = int(fc.get("confidence", 0) * 100)
    reasons = fc.get("reasons") or []
    if v == VERDICT_BUY:
        head = "🟢 BUY NOW"
    elif v == VERDICT_WAIT:
        head = "🟡 WAIT"
    else:
        head = "⚪ KEEP WATCHING"
    tail = f" ({reasons[0]})" if reasons else ""
    return f"{head}{tail} — confidence {conf}%"


_IATA_RE = re.compile(r"\b([A-Z]{3})\b")
_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_TARGET_RE = re.compile(r"(?:under|below|max)\s*[₦N]?\s*([\d,.]+)\s*k?\b", re.I)


def parse_watch_request(text: str) -> dict[str, Any] | None:
    """Parse 'track LOS LHR 2026-12-01 under 400k' → dict.

    Optional trigger mode: 'rise' watches for fare *increases*
    ("track LOS LHR 2026-12-01 rise 15%"), 'any' alerts on either move.
    Returns None when no route (two IATA codes) is found.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    codes = _IATA_RE.findall(raw.upper())
    if len(codes) < 2:
        return None
    date_m = _DATE_RE.search(raw)
    target_kobo = 0
    tm = _TARGET_RE.search(raw)
    if tm:
        has_k = "k" in tm.group(0).lower()
        try:
            target_kobo = int(
                float(tm.group(1).replace(",", ""))
                * (1000 if has_k else 1) * 100)
        except ValueError:
            target_kobo = 0
    low = raw.lower()
    notify_on = NOTIFY_DROP
    if re.search(r"\brise\b|\bincreas", low):
        notify_on = NOTIFY_RISE
    elif re.search(r"\bany\s+(move|change|direction)\b", low):
        notify_on = NOTIFY_ANY
    return {
        "origin": codes[0],
        "destination": codes[1],
        "departure_date": date_m.group(1) if date_m else "",
        "target_kobo": target_kobo,
        "notify_on": notify_on,
    }


#: The store's own DDL — the native path executes these statements
#: and the seam mapping is derived from them, so the two can never
#: drift. The ALTERs are the additive migration for older DBs; on the
#: seam they only shape the derived mapping (final shape).
_WATCHES_DDL = """CREATE TABLE IF NOT EXISTS watches (
                   id TEXT PRIMARY KEY, origin TEXT, destination TEXT,
                   departure_date TEXT, target_kobo INTEGER DEFAULT 0,
                   threshold_pct REAL DEFAULT 10.0,
                   last_kobo INTEGER DEFAULT 0, last_currency TEXT DEFAULT '',
                   alerted_kobo INTEGER DEFAULT 0,
                   active INTEGER DEFAULT 1,
                   created_at REAL, last_checked REAL DEFAULT 0)"""
_WATCHES_ALTERS = (
    "ALTER TABLE watches ADD COLUMN notify_on TEXT DEFAULT 'drop'",
    "ALTER TABLE watches ADD COLUMN cooldown_h REAL DEFAULT 24.0",
)
_PRICE_HISTORY_DDL = """CREATE TABLE IF NOT EXISTS price_history (
                   watch_id TEXT NOT NULL, checked_at REAL NOT NULL,
                   kobo INTEGER NOT NULL, currency TEXT DEFAULT '')"""
_ALERT_LOG_DDL = """CREATE TABLE IF NOT EXISTS alert_log (
                   watch_id TEXT NOT NULL, at REAL NOT NULL,
                   kind TEXT NOT NULL, kobo INTEGER NOT NULL)"""
_DDL = ";\n".join((_WATCHES_DDL, *_WATCHES_ALTERS, _PRICE_HISTORY_DDL,
                   _ALERT_LOG_DDL))


class PriceWatcher:
    """Persistent flight-price watchers backed by Duffel + the scheduler.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as travel-watchers):
    watches are documents in ``travel-watchers__watches`` by their
    text id; the PK-less price_history / alert_log children ride
    put_raw in ``__price_history`` / ``__alert_log`` with
    caller-shaped ids (``<watch_id>:<n>``) allocated by one atomic
    counter per table on the meta document, seeded by the lazy
    import. The file's existing rows are imported once, through the
    same mapping, at first construction.
    """

    def __init__(
        self,
        db_path: str = "",
        *,
        duffel: Any = None,
        sender: Callable[..., bool] | None = None,
        now: Callable[[], float] | None = None,
        store: Any = None,
    ) -> None:
        import os
        path = db_path or _default_db_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._db = None
        self._port: Any = None
        self._duffel = duffel
        self._sender = sender
        self._now = now or time.time
        from ..storage.sidecars import sidecar_port

        port = sidecar_port("travel-watchers", _DDL, ("watches",),
                            path, store=store)
        if port is not None:
            imported = {"price_history": 0, "alert_log": 0}

            def write_watches(rows: list[dict[str, Any]]) -> int:
                table = port.tables["watches"]
                for row in rows:
                    table.put(row)
                return len(rows)

            def _child_writer(table_name: str):
                def write(rows: list[dict[str, Any]]) -> int:
                    ordinals: dict[str, int] = {}
                    for row in rows:
                        watch_id = str(row["watch_id"])
                        ordinal = ordinals.get(watch_id, 0)
                        ordinals[watch_id] = ordinal + 1
                        port.put_raw(table_name,
                                     f"{watch_id}:{ordinal}", dict(row))
                    imported[table_name] = len(rows)
                    return len(rows)
                return write

            def seed_counters(_counts: dict[str, int]) -> None:
                doc = port.store.get(port.meta_collection,
                                     "counters") or {}
                merged = dict(doc)
                for table_name in ("price_history", "alert_log"):
                    if int(merged.get(table_name) or 0) \
                            < imported[table_name]:
                        merged[table_name] = imported[table_name]
                if merged != doc:
                    port.store.put(port.meta_collection, "counters",
                                   merged)

            port.ensure_imported(
                {"watches": write_watches,
                 "price_history": _child_writer("price_history"),
                 "alert_log": _child_writer("alert_log")},
                after_import=seed_counters)
            self._port = port
            return
        # Wave 9: thread-local hardened connection (WAL +
        # busy_timeout) — a bare raw connect crashed
        # cross-thread and locked under parallel groups.
        from ..storage.db import organ_connection
        self._db = organ_connection(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute(_WATCHES_DDL)
        # additive migration for older DBs
        for _ddl in _WATCHES_ALTERS:
            try:
                self._db.execute(_ddl)
            except Exception:  # noqa: BLE001 — column already there
                pass
        # price history: every check writes a point → trends + forecast
        self._db.execute(_PRICE_HISTORY_DDL)
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_ph_watch "
            "ON price_history (watch_id, checked_at)"
        )
        # alert log: cooldown enforcement per trigger
        self._db.execute(_ALERT_LOG_DDL)
        self._db.commit()

    # ── CRUD ──────────────────────────────────────────────────────────

    def watch(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        *,
        target_kobo: int = 0,
        threshold_pct: float = 10.0,
        notify_on: str = NOTIFY_DROP,
        cooldown_hours: float = 24.0,
    ) -> PriceWatch:
        origin = (origin or "").upper().strip()
        destination = (destination or "").upper().strip()
        if not (re.fullmatch(r"[A-Z]{3}", origin)
                and re.fullmatch(r"[A-Z]{3}", destination)):
            raise ValueError("origin/destination must be 3-letter IATA codes")
        if not _DATE_RE.fullmatch(departure_date or ""):
            raise ValueError("departure_date must be YYYY-MM-DD")
        notify_on = (notify_on or NOTIFY_DROP).lower()
        if notify_on not in (NOTIFY_DROP, NOTIFY_RISE, NOTIFY_ANY):
            raise ValueError("notify_on must be drop | rise | any")
        w = PriceWatch(
            id="watch_" + uuid.uuid4().hex[:8],
            origin=origin, destination=destination,
            departure_date=departure_date,
            target_kobo=max(0, int(target_kobo or 0)),
            threshold_pct=float(threshold_pct or 10.0),
            notify_on=notify_on,
            cooldown_h=float(cooldown_hours or 24.0),
            created_at=self._now(),
        )
        if self._port is not None:
            self._port.tables["watches"].put({
                "id": w.id, "origin": w.origin,
                "destination": w.destination,
                "departure_date": w.departure_date,
                "target_kobo": w.target_kobo,
                "threshold_pct": w.threshold_pct,
                "notify_on": w.notify_on, "cooldown_h": w.cooldown_h,
                "created_at": w.created_at,
            })
            return w
        self._db.execute(
            """INSERT INTO watches (id, origin, destination, departure_date,
               target_kobo, threshold_pct, notify_on, cooldown_h, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (w.id, w.origin, w.destination, w.departure_date,
             w.target_kobo, w.threshold_pct, w.notify_on, w.cooldown_h,
             w.created_at),
        )
        self._db.commit()
        return w

    def unwatch(self, watch_id: str) -> bool:
        if self._port is not None:
            # The port's update() reports success even when no row
            # matched — check existence first so a second unwatch
            # (or a typo) honestly reports "no such watch". An
            # already-inactive watch is gone too, not removable.
            existing = self.get(watch_id)
            if existing is None or not existing.active:
                return False
            return bool(self._port.tables["watches"].update(
                watch_id, {"active": 0}))
        cur = self._db.execute(
            "UPDATE watches SET active = 0 WHERE id = ? AND active = 1",
            (watch_id,))
        self._db.commit()
        return cur.rowcount > 0

    def list_watches(self, *, active_only: bool = True) -> list[PriceWatch]:
        if self._port is not None:
            table = self._port.tables["watches"]
            rows = table.find({"active": 1}) if active_only else table.all()
            rows.sort(key=lambda r: (r["created_at"] or 0))
            return [self._row_to_watch(r) for r in rows]
        q = "SELECT * FROM watches"
        if active_only:
            q += " WHERE active = 1"
        q += " ORDER BY created_at"
        return [self._row_to_watch(r) for r in self._db.execute(q).fetchall()]

    def get(self, watch_id: str) -> PriceWatch | None:
        if self._port is not None:
            r = self._port.tables["watches"].get(watch_id)
            return self._row_to_watch(r) if r else None
        r = self._db.execute(
            "SELECT * FROM watches WHERE id = ?", (watch_id,)).fetchone()
        return self._row_to_watch(r) if r else None

    @staticmethod
    def _row_to_watch(r: Any) -> PriceWatch:
        cols = set(r.keys())
        return PriceWatch(
            id=r["id"], origin=r["origin"], destination=r["destination"],
            departure_date=r["departure_date"], target_kobo=r["target_kobo"],
            threshold_pct=r["threshold_pct"], last_kobo=r["last_kobo"],
            last_currency=r["last_currency"] or "",
            alerted_kobo=r["alerted_kobo"], active=bool(r["active"]),
            created_at=r["created_at"], last_checked=r["last_checked"],
            notify_on=r["notify_on"] if "notify_on" in cols else NOTIFY_DROP,
            cooldown_h=(r["cooldown_h"] if "cooldown_h" in cols
                        else 24.0),
        )

    # ── checking ──────────────────────────────────────────────────────

    def _duffel_client(self) -> Any:
        if self._duffel is not None:
            return self._duffel
        try:
            from ..connectors.registry import get_connector
            return get_connector("duffel")
        except Exception:  # noqa: BLE001
            return None

    def _cheapest(self, origin: str, destination: str,
                  date: str) -> tuple[int, str, Any] | None:
        """Cheapest current fare → (minor, currency, offer) or None."""
        client = self._duffel_client()
        if client is None:
            return None
        try:
            offers = client.search_offers(origin, destination, date)
        except Exception:  # noqa: BLE001
            _log.debug("watcher search failed", exc_info=True)
            return None
        if not offers:
            return None
        best = min(
            (o for o in offers
             if _to_minor(o.total_amount, o.total_currency) > 0),
            key=lambda o: _to_minor(o.total_amount, o.total_currency),
            default=None,
        )
        if best is None:
            return None
        return (_to_minor(best.total_amount, best.total_currency),
                best.total_currency, best)

    @staticmethod
    def _scarcity(offer: Any) -> str:
        try:
            raw = offer.raw or {}
            svcs = raw.get("available_services") or []
            if isinstance(svcs, list) and 0 < len(svcs) <= 5:
                return (f"Only {len(svcs)} seat{'s' if len(svcs) != 1 else ''} "
                        f"left at this fare.")
        except Exception:  # noqa: BLE001
            pass
        return ""

    # ── price history (trends + forecast) ─────────────────────────────

    def _child_docs(self, table: str,
                    watch_id: str) -> list[dict[str, Any]]:
        """One watch's PK-less child docs, in insertion order.

        Child ids are ``<watch_id>:<n>``; ordering by the numeric
        suffix is the native rowid order (ids are unique per watch,
        allocated monotonically — see the constructor).
        """
        assert self._port is not None
        docs = self._port.find_raw(table, {"watch_id": watch_id})
        docs.sort(key=lambda d: int(str(d["_id"]).rsplit(":", 1)[1]))
        return docs

    def _record_point(self, watch_id: str, kobo: int, currency: str,
                      now: float) -> None:
        if self._port is not None:
            ordinal = self._port.next_id("price_history")
            self._port.put_raw("price_history", f"{watch_id}:{ordinal}", {
                "watch_id": watch_id, "checked_at": now,
                "kobo": int(kobo), "currency": currency or ""})
            # prune: keep 120 days so the table stays small
            cutoff = now - 120 * 86400
            for doc in self._child_docs("price_history", watch_id):
                if doc["checked_at"] < cutoff:
                    self._port.store.delete(
                        "travel-watchers__price_history", doc["_id"])
            return
        self._db.execute(
            "INSERT INTO price_history (watch_id, checked_at, kobo, currency)"
            " VALUES (?, ?, ?, ?)",
            (watch_id, now, int(kobo), currency or ""))
        # prune: keep 120 days so the table stays small
        self._db.execute(
            "DELETE FROM price_history WHERE watch_id = ?"
            " AND checked_at < ?", (watch_id, now - 120 * 86400))

    def history(self, watch_id: str, *, days: int = 60) -> list[PricePoint]:
        """Price points for a watch, oldest first. Never raises."""
        try:
            cutoff = self._now() - days * 86400
            if self._port is not None:
                docs = [d for d in self._child_docs("price_history",
                                                    watch_id)
                        if d["checked_at"] >= cutoff]
                docs.sort(key=lambda d: d["checked_at"])
                return [PricePoint(
                    date=time.strftime("%Y-%m-%d",
                                       time.gmtime(d["checked_at"])),
                    amount_kobo=d["kobo"], currency=d["currency"] or "")
                    for d in docs]
            rows = self._db.execute(
                "SELECT checked_at, kobo, currency FROM price_history"
                " WHERE watch_id = ? AND checked_at >= ?"
                " ORDER BY checked_at",
                (watch_id, cutoff)).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [PricePoint(
            date=time.strftime("%Y-%m-%d", time.gmtime(r["checked_at"])),
            amount_kobo=r["kobo"], currency=r["currency"] or "")
            for r in rows]

    def watch_forecast(self, watch_id: str) -> dict[str, Any]:
        """Buy-now/wait verdict for a watch from its price history."""
        return forecast(self.history(watch_id))

    def _recent_alert(self, watch_id: str, kind: str, now: float,
                      cooldown_h: float) -> bool:
        if cooldown_h <= 0:
            return False
        try:
            if self._port is not None:
                ats = [d["at"] for d in self._child_docs("alert_log",
                                                          watch_id)
                       if d["kind"] == kind]
                latest = max(ats) if ats else None
                return bool(latest and now - latest < cooldown_h * 3600)
            row = self._db.execute(
                "SELECT MAX(at) AS at FROM alert_log"
                " WHERE watch_id = ? AND kind = ?",
                (watch_id, kind)).fetchone()
        except Exception:  # noqa: BLE001
            return False
        return bool(row and row["at"]
                    and now - row["at"] < cooldown_h * 3600)

    def _log_alert(self, watch_id: str, kind: str, kobo: int,
                   now: float) -> None:
        try:
            if self._port is not None:
                ordinal = self._port.next_id("alert_log")
                self._port.put_raw(
                    "alert_log", f"{watch_id}:{ordinal}", {
                        "watch_id": watch_id, "at": now, "kind": kind,
                        "kobo": int(kobo)})
                return
            self._db.execute(
                "INSERT INTO alert_log (watch_id, at, kind, kobo)"
                " VALUES (?, ?, ?, ?)", (watch_id, now, kind, int(kobo)))
        except Exception:  # noqa: BLE001
            pass

    def check(self, watch: PriceWatch) -> PriceAlert | None:
        """Run one price check. Returns an alert on a qualifying move.

        Every successful check writes a price-history point (drives the
        buy-now/wait forecast). Triggers: drop (default), rise, or any —
        plus cooldowns so a bouncing fare doesn't spam.
        """
        now = self._now()
        # refresh: the caller may hold a stale object across checks
        fresh = self.get(watch.id)
        if fresh is not None:
            watch = fresh
        got = self._cheapest(watch.origin, watch.destination,
                             watch.departure_date)
        if self._port is not None:
            self._port.tables["watches"].update(
                watch.id, {"last_checked": now})
        else:
            self._db.execute(
                "UPDATE watches SET last_checked = ? WHERE id = ?",
                (now, watch.id))
        if got is None:
            if self._port is None:
                self._db.commit()
            return None
        current_kobo, currency, offer = got
        prev_kobo = watch.last_kobo or current_kobo
        self._record_point(watch.id, current_kobo, currency, now)
        if self._port is not None:
            self._port.tables["watches"].update(
                watch.id, {"last_kobo": current_kobo,
                           "last_currency": currency})
        else:
            self._db.execute(
                """UPDATE watches SET last_kobo = ?, last_currency = ?
                   WHERE id = ?""",
                (current_kobo, currency, watch.id))
            self._db.commit()

        # trend line + forecast banner for whichever alert fires
        points = self.history(watch.id)
        fc = forecast(points)
        trend_line = ""
        stats = fc.get("stats") or {}
        if stats:
            trend_line = (
                f"📉 low {_short(stats['low'])} · 7d avg "
                f"{_short(int(stats['avg7']))} · now "
                f"{_short(current_kobo)}")
        verdict = verdict_banner(fc) if stats.get("n", 0) >= 3 else ""

        alert = None
        if watch.last_kobo:
            if current_kobo < watch.last_kobo and watch.notify_on in (
                    NOTIFY_DROP, NOTIFY_ANY):
                alert = self._drop_alert(watch, current_kobo, now, offer,
                                         trend_line, verdict)
            elif current_kobo > watch.last_kobo and watch.notify_on in (
                    NOTIFY_RISE, NOTIFY_ANY):
                alert = self._rise_alert(watch, current_kobo, now, offer,
                                         trend_line, verdict)
        if alert is not None and self._sender is not None:
            try:
                self._sender(alert.text, buttons=alert.buttons)
            except Exception:  # noqa: BLE001
                _log.debug("watcher alert send failed", exc_info=True)
        return alert

    def _drop_alert(self, watch: PriceWatch, current_kobo: int, now: float,
                    offer: Any, trend_line: str,
                    verdict: str) -> PriceAlert | None:
        drop_pct = (watch.last_kobo - current_kobo) / watch.last_kobo * 100
        new_low = (not watch.alerted_kobo
                   or current_kobo < watch.alerted_kobo)
        threshold_ok = drop_pct >= watch.threshold_pct
        target_crossed = (watch.target_kobo
                          and current_kobo <= watch.target_kobo
                          and watch.last_kobo > watch.target_kobo)
        target_ok = (not watch.target_kobo
                     or current_kobo <= watch.target_kobo)
        if not ((threshold_ok or target_crossed) and new_low and target_ok):
            return None
        # new lows are the alert currency in drop mode (one alert per drop
        # level); cooldowns apply to rise alerts, not fresh lows.
        alert = PriceAlert(
            watch_id=watch.id, route=watch.route,
            previous_kobo=watch.last_kobo,
            current_kobo=current_kobo,
            savings_pct=drop_pct,
            scarcity=self._scarcity(offer),
            kind=NOTIFY_DROP,
            trend_line=trend_line,
            verdict=verdict,
        )
        if self._port is not None:
            self._port.tables["watches"].update(
                watch.id, {"alerted_kobo": current_kobo})
        else:
            self._db.execute(
                "UPDATE watches SET alerted_kobo = ? WHERE id = ?",
                (current_kobo, watch.id))
        self._log_alert(watch.id, NOTIFY_DROP, current_kobo, now)
        if self._port is None:
            self._db.commit()
        return alert

    def _rise_alert(self, watch: PriceWatch, current_kobo: int, now: float,
                    offer: Any, trend_line: str,
                    verdict: str) -> PriceAlert | None:
        rise_pct = (current_kobo - watch.last_kobo) / watch.last_kobo * 100
        new_high = (not watch.alerted_kobo
                    or current_kobo > watch.alerted_kobo)
        if not (rise_pct >= watch.threshold_pct and new_high):
            return None
        if self._recent_alert(watch.id, NOTIFY_RISE, now, watch.cooldown_h):
            return None
        alert = PriceAlert(
            watch_id=watch.id, route=watch.route,
            previous_kobo=watch.last_kobo,
            current_kobo=current_kobo,
            savings_pct=rise_pct,
            scarcity=self._scarcity(offer),
            kind=NOTIFY_RISE,
            trend_line=trend_line,
            verdict=verdict,
        )
        if self._port is not None:
            self._port.tables["watches"].update(
                watch.id, {"alerted_kobo": current_kobo})
        else:
            self._db.execute(
                "UPDATE watches SET alerted_kobo = ? WHERE id = ?",
                (current_kobo, watch.id))
        self._log_alert(watch.id, NOTIFY_RISE, current_kobo, now)
        if self._port is None:
            self._db.commit()
        return alert

    def check_all(self, *, workers: int = 8) -> list[PriceAlert]:
        """Check every watch in parallel lanes (wave 9).

        Fare fetches are network round-trips and the store now rides
        a thread-local hardened connection, so watches no longer
        queue behind the slowest route.  Alert order follows watch
        order; one bad watch never kills the sweep; outcomes teach
        the travel department under true labels."""
        watches = self.list_watches()
        if not watches:
            return []

        def one(w: PriceWatch) -> tuple[PriceAlert | None, bool]:
            try:
                return self.check(w), True
            except Exception:  # noqa: BLE001
                _log.debug("watcher check failed", exc_info=True)
                return None, False

        if len(watches) == 1 or workers <= 1:
            outcomes = [one(w) for w in watches]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=min(int(workers), len(watches)),
                    thread_name_prefix="nm-travel-watch") as pool:
                outcomes = list(pool.map(one, watches))
        try:
            from .department import record_travel_outcome
            for _alert, ok in outcomes:
                record_travel_outcome("price_watch_check", ok,
                                      status=None if ok else "errored")
        except Exception:  # noqa: BLE001
            _log.debug("travel learning failed", exc_info=True)
        return [a for a, _ok in outcomes if a is not None]

    # ── date grid ─────────────────────────────────────────────────────

    def price_grid(
        self,
        origin: str,
        destination: str,
        dates: list[str],
    ) -> list[PricePoint]:
        """Cheapest fare per date; the minimum is flagged cheapest."""
        # Wave 9: dates fetch in parallel (network-bound); order kept.
        def one(d: str) -> PricePoint | None:
            got = self._cheapest(origin.upper(), destination.upper(), d)
            if got is None:
                return None
            minor, currency, _offer = got
            return PricePoint(date=d, amount_kobo=minor, currency=currency)

        if len(dates) <= 1:
            fetched = [one(d) for d in dates]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=min(8, len(dates)),
                    thread_name_prefix="nm-price-grid") as pool:
                fetched = list(pool.map(one, dates))
        points = [pt for pt in fetched if pt is not None]
        if points:
            best = min(points, key=lambda p: p.amount_kobo)
            best.cheapest = True
        return points

    def format_grid(self, origin: str, destination: str,
                    points: list[PricePoint]) -> str:
        if not points:
            return f"no fares found for {origin}→{destination}."
        lines = [f"📅 {origin}→{destination} fares:"]
        best = next((p for p in points if p.cheapest), None)
        for p in points:
            mark = " ⭐ cheapest" if p.cheapest else ""
            lines.append(f"• {p.date}: {_short(p.amount_kobo)}{mark}")
        if best:
            lines.append(f"Leave {best.date}, save "
                         f"{_naira(max(p.amount_kobo for p in points) - best.amount_kobo)} "
                         f"vs the priciest day.")
        return "\n".join(lines)

    # ── watch list (/showwatches) ─────────────────────────────────────

    def format_watches(self, watches: list[PriceWatch] | None = None
                       ) -> str:
        """One line per watch: route, date, last fare, trend, verdict."""
        watches = self.list_watches() if watches is None else watches
        if not watches:
            return ("No active price watches. "
                    "Try `track LOS LHR 2026-12-01 under 400k`.")
        lines = ["👀 Active price watches:"]
        for w in watches:
            bit = f"• {w.route} {w.departure_date or 'flexible'}"
            if w.last_kobo:
                bit += f" — {_short(w.last_kobo)}"
                fc = forecast(self.history(w.id))
                v = fc.get("verdict")
                if v == VERDICT_BUY:
                    bit += " 🟢 buy now"
                elif v == VERDICT_WAIT:
                    bit += " 🟡 wait"
                elif v == VERDICT_WATCH:
                    bit += " ⚪ watching"
            else:
                bit += " — not checked yet"
            if w.target_kobo:
                bit += f" (target ≤ {_short(w.target_kobo)})"
            if w.notify_on != NOTIFY_DROP:
                bit += f" [{w.notify_on}]"
            lines.append(bit)
        return "\n".join(lines)


def check_all(watcher: PriceWatcher | None = None, **kwargs: Any) -> list[PriceAlert]:
    """Host entry point: run every active watcher once."""
    w = watcher or PriceWatcher()
    return w.check_all()


def run_price_watch_once(context: Any = None, *,
                         sender: Any = None) -> dict[str, Any]:
    """One price-watch sweep: every active watcher checked, alerts
    delivered via ``sender`` when given, always returned."""
    alerts = check_all()
    texts = [a.text or format_alert(a) for a in alerts]
    if sender is not None:
        for text in texts:
            sender(text)
    return {"ok": True, "alerts": texts, "count": len(texts)}


def run_price_watch_tick_once(*, context: Any = None,
                              notifier: Any = None,
                              watcher: PriceWatcher | None = None
                              ) -> dict[str, Any]:
    """One daily price-watch run: check every active watcher, publish
    one owner note per alert.  Never raises; a run with no fare
    provider answering reports ``alerts: 0`` with the reason named
    instead of inventing prices.  ``watcher`` is injectable so the
    tick is testable without touching the production store."""
    watcher = watcher if watcher is not None else PriceWatcher()
    watched = watcher.list_watches()
    alerts = watcher.check_all()
    published = 0
    for alert in alerts:
        if notifier is None:
            continue
        try:
            notifier.publish(
                "price_watch",
                title=f"✈️ fare drop: {alert.route}",
                body=format_alert(alert))
            published += 1
        except Exception:  # noqa: BLE001 - one bad publish never kills the tick
            _log.debug("price watch publish failed", exc_info=True)
    return {"ok": True, "watched": len(watched),
            "alerts": len(alerts), "published": published}


#: The agents-scheduler job name + the tick tool it dispatches to
#: (the flight-track shape: ``scheduler.add(name, spec, "tool",
#: {"tool": TOOL})`` — the tick tool lives in tools/autonomy.py
#: beside ``__flight_track_tick__``).
PRICE_WATCH_TOOL = PRICE_WATCH_TICK_TOOL


def ensure_schedule(scheduler: Any, *, context: Any = None,
                    spec: str = WATCH_CRON) -> bool:
    """Register the daily price-watch job. Idempotent by name.

    The seam used to be doubly dead: it was never called in
    production, AND it was written against the DB scheduler's
    ``schedule_cron`` — the runtime's scheduler (``agents``) has
    no such method, so the call would have failed silently even
    if wired.  This version follows the flight-track shape the
    runtime actually runs: ``scheduler.add`` with a ``tool``
    payload naming the ``__price_watch_tick__`` tool (registered
    in ``tools/autonomy.py`` beside ``__flight_track_tick__``),
    a stale spec replaced, a matching job returned untouched.
    A scheduler that only speaks the DB shape
    (``schedule_cron`` + ``register_action``) gets the cron row
    AND its action handler — the old code registered the row
    with no handler, so the job fired into the void.  Returns
    True when a job was (or is already) registered.
    """
    if scheduler is None:
        return False
    import contextlib

    add = getattr(scheduler, "add", None)
    if callable(add):
        try:
            # Slice 43: the scheduler stores the canonical spec
            # ("cron 0 7 * * *") while WATCH_CRON is the bare cron
            # expression ("0 7 * * *") — a plain == here never
            # matched, so every boot removed and re-added the job
            # under a new id (registrar churn). Compare canonically,
            # the same equivalence the scheduler's own ensure_job
            # uses; a genuinely different spec is still replaced.
            from ..scheduler.ensure import specs_equivalent

            for job in scheduler.list_jobs() or []:
                if isinstance(job, dict):
                    name, job_spec, job_id = (job.get("name"),
                                              job.get("spec"),
                                              job.get("id"))
                else:
                    name = getattr(job, "name", None)
                    job_spec = getattr(job, "spec", None)
                    job_id = getattr(job, "id", None)
                if name != PRICE_WATCH_JOB:
                    continue
                if specs_equivalent(job_spec, spec):
                    return True
                with contextlib.suppress(Exception):
                    scheduler.remove(job_id)
                break
            scheduler.add(PRICE_WATCH_JOB, spec, "tool",
                          {"tool": PRICE_WATCH_TOOL, "args": {}},
                          routine=True)
            return True
        except Exception:  # noqa: BLE001 - best-effort registration
            _log.debug("ensure_schedule failed", exc_info=True)
            return False
    # DB-scheduler shape: cron row + action handler, both halves.
    try:
        from ..scheduler.ensure import ensure_job, is_canonical_scheduler

        if is_canonical_scheduler(scheduler):
            ensure_job(scheduler, PRICE_WATCH_JOB,
                       f"cron {WATCH_CRON}", "tool",
                       {"tool": PRICE_WATCH_TICK_TOOL, "args": {}},
                       routine=True)
            return True
        import asyncio

        register = getattr(scheduler, "register_action", None)
        if callable(register):
            def _handler(**parameters: Any) -> dict[str, Any]:
                from ..agents.notifier import Notifier

                note = None
                if context is not None:
                    try:
                        note = Notifier(context)
                    except Exception:  # noqa: BLE001 - publish is best-effort
                        note = None
                return run_price_watch_tick_once(context=context,
                                                 notifier=note)

            try:
                register(PRICE_WATCH_ACTION, _handler)
            except Exception:  # noqa: BLE001 - a scheduler without actions
                _log.debug("price watch action not registered",
                           exc_info=True)

        async def _ensure() -> bool:
            jobs = []
            try:
                jobs = scheduler.list_jobs()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
            for j in jobs or []:
                params = getattr(j, "parameters", {}) or {}
                if getattr(j, "action", "") == PRICE_WATCH_ACTION:
                    return True
            await scheduler.schedule_cron(
                task_id="price-watch-daily",
                cron_expr=WATCH_CRON,
                action=PRICE_WATCH_ACTION,
                parameters={},
            )
            return True

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            # called from async context — schedule as a task and assume ok
            loop.create_task(_ensure())
            return True
        return asyncio.run(_ensure())
    except Exception:  # noqa: BLE001
        _log.debug("ensure_schedule failed", exc_info=True)
        return False
