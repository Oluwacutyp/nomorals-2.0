"""WhatsApp cost-awareness layer — cost transparency as a feature.

Every WhatsApp-facing automation must be cost-aware: message budgets,
batching, and the "is this ₦14 message worth it?" calculation built into
the agent.

Rates (Meta Nigeria billing, effective Oct 1 2026):
    - service conversation:   ~₦14 per message
    - marketing conversation: ~₦84 per message

These are module constants because Meta reprices periodically — update
RATE_SERVICE_KOBO / RATE_MARKETING_KOBO and the accounting follows.

What this gives you:
- ``CostTracker`` — per-message accounting, per-client weekly budgets
  (hard blocks + soft warnings), weekly spend reports.
- ``CostAwareSender`` — wraps ANY ``sender(phone, text) -> bool`` callable
  (this is #66's sender seam: ``CartRecovery(sender=CostAwareSender(...))``).
  Blocks when a hard budget is exceeded, batches queued updates, and
  estimates campaign cost before the owner approves.
- ``worth_it()`` — the agent's "is this message worth it?" calculation.

The transparency pitch (build-map #68): "Devon spent ₦1,240 on WhatsApp
this week and recovered ₦47,000." Nobody else shows you the bill next to
the revenue.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.paths import nm_path

_log = get_logger(__name__)

__all__ = [
    "RATE_SERVICE_KOBO",
    "RATE_MARKETING_KOBO",
    "CATEGORIES",
    "RATE_CARD_2026",
    "CostTracker",
    "CostAwareSender",
    "CampaignEstimate",
    "worth_it",
    "naira",
    "rate_card_text",
]

# ── rates (Meta Nigeria, Oct 1 2026 billing) ──────────────────────────────
# VERIFY PERIODICALLY: Meta reprices WhatsApp conversations; when they do,
# update these two constants and every report, estimate, and budget check
# follows automatically. Values are in kobo (₦14 = 1_400 kobo).
RATE_SERVICE_KOBO = 1_400      # ~₦14 per service-category message
RATE_MARKETING_KOBO = 8_400    # ~₦84 per marketing-category message

CATEGORIES = ("service", "marketing")

#: Warn the owner when a budget is this fraction consumed (soft warning).
BUDGET_WARN_FRACTION = 0.8

#: Meta's 2026 WhatsApp rate card (USD per message/conversation, Nigeria —
#: source: Africa 2026 BSP rate guides). Meta moved India to per-MESSAGE
#: billing in July 2025; conversation-based pricing holds elsewhere.
#: Marketing needs explicit opt-in + pre-approved templates. Service
#: (customer-initiated, replied within 24h) carries a 1,000/month free
#: allowance per number. The single biggest cost lever is operational:
#: maximize each opened 24h window instead of opening new ones.
RATE_CARD_2026: dict[str, dict[str, object]] = {
    "marketing": {
        "usd": 0.058, "initiated_by": "business",
        "use": "promotions, offers, cart recovery, re-engagement",
        "template_required": True,
    },
    "utility": {
        "usd": 0.016, "initiated_by": "business",
        "use": "order confirmations, shipping updates, appointment reminders",
        "template_required": True,
    },
    "authentication": {
        "usd": 0.020, "initiated_by": "business",
        "use": "OTPs, login verification, 2FA",
        "template_required": True,
    },
    "service": {
        "usd": 0.010, "initiated_by": "customer",
        "use": "customer-initiated support — replies within the 24h window",
        "template_required": False,
        "free_allowance": "1,000 conversations/number/month",
    },
}


def rate_card_text() -> str:
    """Owner-facing explanation of the 2026 WhatsApp rate card.

    Never raises. The numbers that matter: marketing costs ~6× a service
    reply, and service conversations are free within the allowance — so
    the cheapest message is the one the customer started.
    """
    lines = ["💬 WhatsApp rate card (Meta 2026, Nigeria, USD):", ""]
    for cat, info in RATE_CARD_2026.items():
        tmpl = "template required" if info.get("template_required") else "no template needed"
        lines.append(
            f"• {cat}: ${float(info['usd']):.3f} — {info['use']} ({tmpl})")
    lines += [
        "",
        "Rule of thumb: a marketing blast costs ~6× a service reply. "
        "Get the customer to message first and the 24h window is nearly free.",
    ]
    return "\n".join(lines)


def naira(kobo: int) -> str:
    """₦1,240 formatting."""
    return f"₦{kobo / 100:,.0f}"


def _rate_for(category: str) -> int:
    cat = (category or "service").strip().lower()
    if cat not in CATEGORIES:
        raise ValueError(f"unknown WhatsApp category {category!r} — {CATEGORIES}")
    return RATE_SERVICE_KOBO if cat == "service" else RATE_MARKETING_KOBO


# ── CostTracker ───────────────────────────────────────────────────────────

#: The store's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift.
_DDL = """
    CREATE TABLE IF NOT EXISTS wa_costs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT NOT NULL DEFAULT '',
        category TEXT NOT NULL DEFAULT 'service',
        cost_kobo INTEGER NOT NULL DEFAULT 0,
        client TEXT NOT NULL DEFAULT 'default',
        purpose TEXT NOT NULL DEFAULT '',
        ts REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wa_budgets (
        client TEXT PRIMARY KEY,
        amount_kobo INTEGER NOT NULL,
        hard INTEGER NOT NULL DEFAULT 1,
        updated_at REAL NOT NULL
    );
"""


class CostTracker:
    """Per-message WhatsApp accounting.

    SQLite-backed, never raises. Budgets are weekly (rolling 7 days):
    ``set_budget(client, amount_kobo)`` then ``check_budget(client)`` tells
    you whether sends may continue.

    A budget is *hard* by default — exceeding it blocks sends. Pass
    ``hard=False`` for a soft budget that warns instead of blocking.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as social-whatsapp-cost):
    budgets are documents in ``social-whatsapp-cost__wa_budgets``; the
    AUTOINCREMENT cost ledger rides ``put_raw`` with ids allocated by
    the port's atomic counter. The file's existing rows are imported
    once, through the same mapping, at first construction.
    """

    def __init__(
        self,
        db_path: str = "",
        *,
        now: Callable[[], float] | None = None,
        store: Any = None,
    ) -> None:
        import os
        # Slice 165: the old inline expanduser froze
        # ``~/.nomorals/whatsapp_cost.db`` regardless of NM_HOME, so
        # importing nomorals.marketing.send (which constructs a bare
        # CostTracker) created the DB under the current home. The
        # seam reads NM_HOME at call time.
        path = db_path or str(nm_path("whatsapp_cost.db"))
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        except Exception:  # noqa: BLE001
            pass
        self.db_path = path
        self._now = now or time.time
        self._db: Any = None  # ThreadLocalSQLite (organ_connection)
        self._port: Any = None
        self._imported_max_cost = 0
        from ..storage.sidecars import sidecar_port
        port = sidecar_port("social-whatsapp-cost", _DDL, ("wa_budgets",),
                            path, store=store)
        if port is not None:
            self._import_into(port)
            self._port = port
            return
        # Thread-local hardened connection (the organ_connection
        # shape): sends arrive on scheduler/group lanes, and a bare
        # sqlite3.connect is bound to its creating thread — every
        # cross-thread track()/check_budget() died with
        # ProgrammingError, silently swallowed, so cart-recovery
        # sends went out untracked and hard budgets never blocked.
        from ..storage.db import organ_connection

        self._db = organ_connection(path)
        self._db.row_factory = sqlite3.Row
        self._init_schema()

    def _import_into(self, port: Any) -> None:
        """The one-time lazy file import (see SidecarPort): budgets go
        through their RowTable; cost rows keep their file ids via
        put_raw, and the id counter is seeded from the imported
        maximum so seam-allocated ids continue the file's sequence."""

        def write_budgets(rows: list[dict[str, Any]]) -> int:
            table = port.tables["wa_budgets"]
            for row in rows:
                table.put(row)
            return len(rows)

        def write_costs(rows: list[dict[str, Any]]) -> int:
            for row in rows:
                cid = int(row["id"])
                self._imported_max_cost = max(self._imported_max_cost, cid)
                port.put_raw("wa_costs", str(cid), {
                    "id": cid, "phone": row["phone"],
                    "category": row["category"],
                    "cost_kobo": row["cost_kobo"], "client": row["client"],
                    "purpose": row["purpose"], "ts": row["ts"]})
            return len(rows)

        def seed_counter(_counts: dict[str, int]) -> None:
            doc = port.store.get(port.meta_collection, "counters") or {}
            if int(doc.get("wa_costs") or 0) < self._imported_max_cost:
                port.store.put(port.meta_collection, "counters", {
                    **doc, "wa_costs": self._imported_max_cost})

        port.ensure_imported(
            {"wa_budgets": write_budgets, "wa_costs": write_costs},
            after_import=seed_counter)

    def _init_schema(self) -> None:
        try:
            self._db.executescript(_DDL)
            self._db.commit()
        except Exception:  # noqa: BLE001 — accounting must never break sends
            _log.debug("cost schema init failed", exc_info=True)

    # ── accounting ──

    def track(
        self,
        phone: str,
        category: str,
        *,
        client: str = "default",
        purpose: str = "",
    ) -> int | None:
        """Record one message. Returns the cost in kobo, or None when
        the write didn't land — the ledger's unknown value (the same
        convention spent_since uses), never a phantom 0 that reads as
        "no spend". Never raises."""
        try:
            cost = _rate_for(category)
            if self._port is not None:
                cid = self._port.next_id("wa_costs")
                self._port.put_raw("wa_costs", str(cid), {
                    "id": cid, "phone": phone or "",
                    "category": (category or "service").lower(),
                    "cost_kobo": cost, "client": client or "default",
                    "purpose": purpose or "", "ts": self._now()})
                return cost
            self._db.execute(
                """INSERT INTO wa_costs
                   (phone, category, cost_kobo, client, purpose, ts)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (phone or "", (category or "service").lower(), cost,
                 client or "default", purpose or "", self._now()),
            )
            self._db.commit()
            return cost
        except ValueError:
            raise  # unknown category is a caller bug — surface it
        except Exception:  # noqa: BLE001
            _log.debug("cost track failed", exc_info=True)
            return None

    def spent_since(
        self, since: float, *, client: str = "default"
    ) -> int | None:
        """Kobo spent since a timestamp. Never raises.

        None when the cost ledger can't be read.
        """
        try:
            if self._port is not None:
                rows = self._port.find_raw(
                    "wa_costs", {"client": client or "default"})
                return sum(int(r["cost_kobo"] or 0) for r in rows
                           if float(r["ts"]) >= since)
            row = self._db.execute(
                """SELECT COALESCE(SUM(cost_kobo), 0) AS t FROM wa_costs
                   WHERE ts >= ? AND client = ?""",
                (since, client or "default"),
            ).fetchone()
            return int(row["t"] or 0)
        except Exception as exc:  # noqa: BLE001
            _log.debug("spent_since failed", exc_info=True)
            return None

    def spent_week(self, *, client: str = "default") -> int | None:
        """Kobo spent in the rolling 7 days. Never raises.

        None when the cost ledger can't be read.
        """
        return self.spent_since(self._now() - 7 * 86400, client=client)

    def project_monthly(self, *, client: str = "default") -> dict[str, object]:
        """Project this month's spend from the current run-rate.

        Takes kobo spent in the last 7 days, annualizes to 30 days, and
        compares against the weekly budget (×4.33). Returns
        {"spent_7d_kobo", "projected_30d_kobo", "budget_monthly_kobo",
        "on_track"} — "on_track" is False when the projection blows the
        budget. Never raises.
        """
        try:
            spent_7d = self.spent_week(client=client)
            if spent_7d is None:
                return {"spent_7d_kobo": 0, "projected_30d_kobo": 0,
                        "budget_monthly_kobo": 0, "on_track": True,
                        "summary": "projection unavailable"}
            projected = int(spent_7d / 7 * 30)
            budget = self.get_budget(client)
            budget_monthly = int((budget or {}).get("amount_kobo") or 0) * 433 // 100
            on_track = (not budget_monthly) or projected <= budget_monthly
            return {
                "spent_7d_kobo": spent_7d,
                "projected_30d_kobo": projected,
                "budget_monthly_kobo": budget_monthly,
                "on_track": on_track,
                "summary": (
                    f"on pace for {naira(projected)}/month"
                    + ("" if on_track else
                       f" — OVER the {naira(budget_monthly)}/month budget")
                ),
            }
        except Exception:  # noqa: BLE001
            return {"spent_7d_kobo": 0, "projected_30d_kobo": 0,
                    "budget_monthly_kobo": 0, "on_track": True,
                    "summary": "projection unavailable"}

    def message_count(self, *, client: str = "default") -> int | None:
        """Messages sent in the rolling 7 days. Never raises.

        None when the cost ledger can't be read.
        """
        try:
            if self._port is not None:
                since = self._now() - 7 * 86400
                rows = self._port.find_raw(
                    "wa_costs", {"client": client or "default"})
                return sum(1 for r in rows if float(r["ts"]) >= since)
            row = self._db.execute(
                """SELECT COUNT(*) AS n FROM wa_costs
                   WHERE ts >= ? AND client = ?""",
                (self._now() - 7 * 86400, client or "default"),
            ).fetchone()
            return int(row["n"] or 0)
        except Exception as exc:  # noqa: BLE001
            _log.debug("message_count failed", exc_info=True)
            return None

    # ── budgets ──

    def set_budget(
        self, client: str, amount_kobo: int, *, hard: bool = True
    ) -> None:
        """Set a weekly budget for a client. Never raises."""
        try:
            if self._port is not None:
                self._port.tables["wa_budgets"].put({
                    "client": client or "default",
                    "amount_kobo": int(amount_kobo or 0),
                    "hard": 1 if hard else 0, "updated_at": self._now()})
                return
            self._db.execute(
                """INSERT OR REPLACE INTO wa_budgets
                   (client, amount_kobo, hard, updated_at)
                   VALUES (?, ?, ?, ?)""",
                (client or "default", int(amount_kobo or 0),
                 1 if hard else 0, self._now()),
            )
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.debug("set_budget failed", exc_info=True)

    def get_budget(self, client: str = "default") -> dict[str, Any] | None:
        """The budget row, or None when no budget is set. Never raises."""
        try:
            if self._port is not None:
                row = self._port.tables["wa_budgets"].get(
                    client or "default")
                if row is None:
                    return None
                return {
                    "client": row["client"],
                    "amount_kobo": int(row["amount_kobo"] or 0),
                    "hard": bool(row["hard"]),
                }
            row = self._db.execute(
                "SELECT * FROM wa_budgets WHERE client = ?",
                (client or "default",),
            ).fetchone()
            if row is None:
                return None
            return {
                "client": row["client"],
                "amount_kobo": int(row["amount_kobo"] or 0),
                "hard": bool(row["hard"]),
            }
        except Exception:  # noqa: BLE001
            return None

    def check_budget(
        self, client: str = "default"
    ) -> tuple[bool, int, int]:
        """(may_send, spent_kobo, budget_kobo).

        No budget set → (True, spent, 0): unlimited.
        Hard budget exceeded → (False, spent, budget): BLOCK.
        Soft budget exceeded → (True, spent, budget): warn, don't block.
        Never raises.
        """
        try:
            budget = self.get_budget(client)
            spent = self.spent_week(client=client)
            if spent is None:
                _log.debug(
                    "check_budget: spend data unavailable for %r", client)
                if budget is None:
                    return True, 0, 0
                amount_unknown = int(budget["amount_kobo"] or 0)
                return (
                    (False if budget["hard"] else True),
                    0, amount_unknown,
                )
            if budget is None:
                return True, spent, 0
            amount = int(budget["amount_kobo"] or 0)
            if spent >= amount:
                return (False if budget["hard"] else True), spent, amount
            return True, spent, amount
        except Exception:  # noqa: BLE001
            return True, 0, 0  # fail open on accounting errors, never block

    def budget_warning(self, client: str = "default") -> str:
        """Soft warning text when a budget is nearly consumed. '' when fine."""
        try:
            budget = self.get_budget(client)
            if budget is None:
                return ""
            amount = int(budget["amount_kobo"] or 0)
            if amount <= 0:
                return ""
            spent = self.spent_week(client=client)
            if spent is None:
                return (
                    "⚠️ WhatsApp spend data unavailable — "
                    "the cost ledger couldn't be read."
                )
            if spent >= amount * BUDGET_WARN_FRACTION:
                return (
                    f"⚠️ WhatsApp budget {naira(spent)} of {naira(amount)} "
                    f"used for '{client}' this week."
                )
            return ""
        except Exception:  # noqa: BLE001
            return ""

    # ── reports ──

    def weekly_spend(self, *, client: str = "default") -> str:
        """'Devon spent ₦1,240 on WhatsApp this week.' Never raises."""
        spent = self.spent_week(client=client)
        n = self.message_count(client=client)
        if spent is None or n is None:
            return (
                "💸 WhatsApp spend data unavailable — "
                "the cost ledger couldn't be read."
            )
        return (
            f"💸 Devon spent {naira(spent)} on WhatsApp this week "
            f"({n} message{'s' if n != 1 else ''})."
        )

    def spend_vs_revenue(
        self, recovered_kobo: int, *, client: str = "default"
    ) -> str:
        """Cost transparency next to revenue: the #68 pitch.

        'Devon spent ₦1,240 on WhatsApp this week and recovered ₦47,000.'
        Pass #66's ``recovered_kobo_7d`` from ``CartRecovery.stats()``.
        Never raises.
        """
        spent = self.spent_week(client=client)
        if spent is None:
            return (
                "WhatsApp spend data unavailable — the cost ledger "
                "couldn't be read, so there's no honest "
                "return-on-spend figure."
            )
        roi = (recovered_kobo / spent) if spent > 0 else 0.0
        line = (
            f"Devon spent {naira(spent)} on WhatsApp this week "
            f"and recovered {naira(int(recovered_kobo or 0))}."
        )
        if spent > 0 and recovered_kobo > 0:
            line += f" That's a {roi:.0f}× return on messaging spend."
        return line


# ── campaign estimates ──────────────────────────────────────────────────


@dataclass
class CampaignEstimate:
    count: int
    category: str
    per_message_kobo: int
    total_kobo: int
    within_budget: bool = True
    budget_kobo: int = 0
    client: str = "default"

    @property
    def text(self) -> str:
        return (
            f"this campaign will cost {naira(self.total_kobo)} "
            f"for {self.count} customer{'s' if self.count != 1 else ''} "
            f"({self.category}, {naira(self.per_message_kobo)} each)"
        )


# ── CostAwareSender ─────────────────────────────────────────────────────


class CostAwareSender:
    """Wraps any ``sender(phone, text) -> bool`` with cost-awareness.

    This is the seam #66 was built for::

        tracker = CostTracker()
        aware = CostAwareSender(default_whatsapp_sender, tracker=tracker,
                                client="suyaspot", category="marketing")
        recovery = CartRecovery(db_path=..., sender=aware)

    - Blocks sends when a HARD budget is exceeded (returns False, logs why).
    - Tracks the cost of every successful send.
    - ``queue()`` / ``flush()`` batch multiple updates to the same
      recipient into one message.
    - ``estimate_campaign()`` prices a broadcast before the owner approves.
    """

    def __init__(
        self,
        sender: Callable[[str, str], bool],
        *,
        tracker: CostTracker | None = None,
        db_path: str = "",
        client: str = "default",
        category: str = "marketing",
        purpose: str = "",
    ) -> None:
        self.sender = sender
        self.tracker = tracker or CostTracker(db_path)
        self.client = client or "default"
        self.category = (category or "marketing").lower()
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r} — {CATEGORIES}")
        self.purpose = purpose or ""
        self._batch: dict[str, list[str]] = {}

    def __call__(self, phone: str, text: str) -> bool:
        """Send one message, cost-aware. Never raises."""
        try:
            may_send, spent, budget = self.tracker.check_budget(self.client)
            if not may_send:
                _log.warning(
                    "WhatsApp send BLOCKED for '%s': budget %s spent of %s",
                    self.client, naira(spent), naira(budget),
                )
                return False
            ok = bool(self.sender(phone, text))
            if ok:
                self.tracker.track(
                    phone, self.category,
                    client=self.client, purpose=self.purpose,
                )
            return ok
        except Exception:  # noqa: BLE001 — the seam must never raise
            _log.debug("cost-aware send failed", exc_info=True)
            return False

    # ── campaigns ──

    def estimate_campaign(
        self, count: int, category: str | None = None
    ) -> CampaignEstimate:
        """Price a broadcast before the owner approves it.

        Returns a CampaignEstimate whose ``.text`` reads like:
        'this campaign will cost ₦8,400 for 100 customers'.
        """
        cat = (category or self.category).lower()
        per = _rate_for(cat)
        total = int(count or 0) * per
        may_send, spent, budget = self.tracker.check_budget(self.client)
        within = budget == 0 or (spent + total) < budget
        return CampaignEstimate(
            count=int(count or 0), category=cat,
            per_message_kobo=per, total_kobo=total,
            within_budget=within, budget_kobo=budget,
            client=self.client,
        )

    def request_campaign_approval(
        self,
        estimate: CampaignEstimate,
        approval_fn: Callable[[CampaignEstimate], bool] | None = None,
    ) -> bool:
        """Owner gate: returns True only when the owner approves.

        ``approval_fn`` receives the estimate and returns True/False.
        No approval_fn → returns False (fail closed: never send a priced
        campaign without an explicit yes).
        """
        try:
            if approval_fn is None:
                _log.info("campaign needs owner approval: %s", estimate.text)
                return False
            return bool(approval_fn(estimate))
        except Exception:  # noqa: BLE001
            _log.debug("campaign approval failed", exc_info=True)
            return False

    # ── batching ──

    def queue(self, phone: str, text: str) -> None:
        """Stage an update; ``flush()`` combines per-recipient updates."""
        if phone and text:
            self._batch.setdefault(phone, []).append(text)

    def flush(self) -> int:
        """Send all queued updates, one combined message per recipient.

        Returns the number of messages actually sent. Never raises.
        """
        sent = 0
        try:
            for phone, texts in list(self._batch.items()):
                combined = "\n\n".join(texts)
                if self(phone, combined):
                    sent += 1
            return sent
        except Exception:  # noqa: BLE001
            _log.debug("batch flush failed", exc_info=True)
            return sent
        finally:
            self._batch.clear()

    @property
    def queued(self) -> int:
        return sum(len(v) for v in self._batch.values())


# ── agent integration ───────────────────────────────────────────────────


def worth_it(
    expected_value_kobo: int,
    cost_kobo: int,
    *,
    min_roi: float = 2.0,
) -> bool:
    """The "is this ₦14 message worth it?" calculation.

    ``expected_value_kobo`` is the expected return — e.g. for cart
    recovery, ``cart_total_kobo * recovery_probability`` (≈0.30 for the
    25–35% WhatsApp recovery rate). Sends when the expected value clears
    ``min_roi`` × the cost (default: expected ≥ 2× cost).

    Example: a ₦84 marketing message chasing a ₦47,000 cart at 30%
    recovery → expected ₦14,100 — obviously worth it.
    """
    try:
        expected = int(expected_value_kobo or 0)
        cost = int(cost_kobo or 0)
        if cost <= 0:
            return expected > 0
        return expected >= cost * float(min_roi or 0)
    except Exception:  # noqa: BLE001
        return False
