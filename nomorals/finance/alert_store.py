"""Durable alert registry — the alert store half of finance/alerts.

Moved verbatim from :mod:`nomorals.finance.alerts` (slice 117): the
``Alert`` record, the ``KIND_*`` kinds and the JSON-file
:class:`AlertStore` use only stdlib, ``core`` (L1) and
``finance.budgets`` (L4) — the same dependencies as the sibling
stores (``BudgetStore``, ``GoalStore``, ``MandateStore``,
``RecipientStore``), all L4. The store is the ledger-facing half of
the alert organ; the evaluation/notification engine (``evaluate_alerts``,
the Notifier delivery, the scheduler hook) stays in
:mod:`nomorals.finance.alerts` at L5, and re-exports these names so
every existing importer keeps working.

This module is L4 (unpinned — the ``finance`` package layer), so the
L4 status surface (``finance.standalone``) imports the store from
here instead of from the L5 engine module.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.storeguard import StoreUnreadableError, read_json_file
from .budgets import finance_store_path

_log = get_logger("nomorals.finance")

__all__ = [
    "Alert",
    "AlertStore",
    "KIND_PRICE_ABOVE",
    "KIND_PRICE_BELOW",
    "KIND_PCT_CHANGE",
    "KIND_BUDGET_PCT",
    "KIND_FX_RATE",
    "KIND_BILL_DUE",
    "KINDS",
]

KIND_PRICE_ABOVE = "price_above"
KIND_PRICE_BELOW = "price_below"
KIND_PCT_CHANGE = "pct_change"
KIND_BUDGET_PCT = "budget_pct"
KIND_FX_RATE = "fx_rate"
#: A detected recurring charge is due within ``threshold`` days.
#: target = the charge's note pattern (from detect_recurring).
KIND_BILL_DUE = "bill_due"

KINDS = (
    KIND_PRICE_ABOVE, KIND_PRICE_BELOW, KIND_PCT_CHANGE,
    KIND_BUDGET_PCT, KIND_FX_RATE, KIND_BILL_DUE,
)


@dataclass
class Alert:
    """One watch condition."""

    id: str
    kind: str
    target: str          # symbol, category, or "USD" (fx base)
    threshold: float     # price / % / rate depending on kind
    market: str = "crypto"  # market_data market for price kinds
    note: str = ""
    one_shot: bool = True
    enabled: bool = True
    created_at: float = 0.0
    last_fired_at: float | None = None
    fire_count: int = 0
    # re-arm state: a repeating alert fires again only after the
    # condition was observed clear at least once.
    was_clear: bool = True
    # YNAB-style snooze: skip evaluation until this epoch.
    snooze_until: float | None = None
    # bill_due bookkeeping: the due date this alert last fired for, so a
    # monthly bill doesn't re-fire every 15 minutes until it's paid.
    last_due_ts: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Alert:
        kwargs = {k: data.get(k) for k in asdict(cls(
            id="", kind="", target="", threshold=0.0)).keys()}
        kwargs["id"] = str(kwargs.get("id") or "")
        kwargs["kind"] = str(kwargs.get("kind") or "")
        kwargs["target"] = str(kwargs.get("target") or "")
        try:
            kwargs["threshold"] = float(kwargs.get("threshold") or 0)
        except (TypeError, ValueError):
            kwargs["threshold"] = 0.0
        kwargs["market"] = str(kwargs.get("market") or "crypto")
        kwargs["note"] = str(kwargs.get("note") or "")
        kwargs["one_shot"] = bool(kwargs.get("one_shot", True))
        kwargs["enabled"] = bool(kwargs.get("enabled", True))
        kwargs["created_at"] = float(kwargs.get("created_at") or 0)
        kwargs["last_fired_at"] = kwargs.get("last_fired_at")
        kwargs["fire_count"] = int(kwargs.get("fire_count") or 0)
        kwargs["was_clear"] = bool(kwargs.get("was_clear", True))
        kwargs["snooze_until"] = kwargs.get("snooze_until")
        kwargs["last_due_ts"] = kwargs.get("last_due_ts")
        return cls(**kwargs)

    @property
    def snoozed(self) -> bool:
        return bool(self.snooze_until) and self.snooze_until > time.time()

    def describe(self) -> str:
        if self.kind == KIND_PRICE_ABOVE:
            return f"{self.target} above {self.threshold:,.2f}"
        if self.kind == KIND_PRICE_BELOW:
            return f"{self.target} below {self.threshold:,.2f}"
        if self.kind == KIND_PCT_CHANGE:
            return f"{self.target} moves ±{self.threshold:.1f}% in 24h"
        if self.kind == KIND_BUDGET_PCT:
            return f"{self.target} budget hits {self.threshold:.0%}"
        if self.kind == KIND_FX_RATE:
            return f"{self.target}→NGN crosses {self.threshold:,.0f}"
        if self.kind == KIND_BILL_DUE:
            return (f"{self.target} due within {self.threshold:.0f}d "
                    f"(recurring bill)")
        return f"{self.kind} {self.target} {self.threshold}"


class AlertStore:
    """Persistent alert registry. JSON file. Thread-unsafe on purpose —
    the scheduler is the only writer; chat adds go through the same
    process."""

    def __init__(self, path: str | Path | None = None,
                 settings: Any = None) -> None:
        if path is None:
            path = finance_store_path(settings, "alerts.json")
        self.path = Path(path)
        #: Set when the last _load found the file unreadable; while
        #: set, _save refuses rather than overwriting the quarantined
        #: bytes with an empty-image rewrite (data-loss family guard).
        self._unreadable: BaseException | None = None

    def _load(self) -> dict[str, dict[str, Any]]:
        # NOTE: the site label names the alert store's load, not this
        # file — it is pinned by tests/test_data_loss_family.py and
        # tests/test_finance_alerts_failures.py ("finance.alerts._load"),
        # so it stays verbatim after the move from finance.alerts.
        data, exc = read_json_file(
            self.path, site="finance.alerts._load", logger=_log)
        if exc is not None:
            self._unreadable = exc
            return {}
        if data is not None:
            # A real parse heals the flag. A missing file does NOT:
            # its absence may be our own quarantine, so only a fresh
            # instance (or a restored file) restarts this store.
            self._unreadable = None
            return data
        return {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        # getattr: embedders/tests may construct the store without
        # __init__ (path-only doubles); the flag then simply reads
        # as "not flagged".
        unreadable = getattr(self, "_unreadable", None)
        if unreadable is not None:
            raise StoreUnreadableError(
                f"alerts store {self.path} is unreadable "
                f"({unreadable}); original bytes quarantined to "
                f"{self.path.name}.corrupt — refusing to overwrite them")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, alert: Alert) -> Alert:
        data = self._load()
        data[alert.id] = alert.to_dict()
        self._save(data)
        return alert

    def remove(self, alert_id: str) -> bool:
        data = self._load()
        if alert_id not in data:
            return False
        del data[alert_id]
        self._save(data)
        return True

    def get(self, alert_id: str) -> Alert | None:
        raw = self._load().get(alert_id or "")
        if not raw:
            return None
        try:
            return Alert.from_dict(raw)
        except Exception:  # noqa: BLE001
            return None

    def list(self, *, enabled_only: bool = False) -> list[Alert]:
        out = []
        for raw in self._load().values():
            try:
                a = Alert.from_dict(raw)
            except Exception:  # noqa: BLE001
                continue
            if enabled_only and not a.enabled:
                continue
            out.append(a)
        return sorted(out, key=lambda a: a.created_at)

    def update(self, alert: Alert) -> None:
        data = self._load()
        data[alert.id] = alert.to_dict()
        self._save(data)

    def snooze(self, alert_id: str, days: float = 7.0) -> bool:
        """Pause an alert without deleting it (YNAB's snooze, generalized)."""
        a = self.get(alert_id)
        if a is None:
            return False
        a.snooze_until = time.time() + float(days) * 86400
        self.update(a)
        return True
