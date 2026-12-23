"""Monthly per-category budgets + status + weekly digest.

All money stays in integer kobo. Budgets are keyed by "YYYY-MM" so a fresh
month starts clean.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .ledger import CATEGORIES, Ledger, format_naira
from .limits import apply_max
from .style import bar, current_theme, pct_color, status_dot

_log = get_logger("nomorals.finance")

DEFAULT_CURRENCY = "₦"

#: At 80% of budget → warning; at 100% → over.
WARN_THRESHOLD = 0.8
OVER_THRESHOLD = 1.0


def month_key(ts: float | None = None) -> str:
    """'2026-10' for the given (or current) timestamp, local time."""
    dt = datetime.fromtimestamp(time.time() if ts is None else ts).astimezone()
    return dt.strftime("%Y-%m")


@dataclass
class BudgetStatus:
    category: str
    month: str
    budgeted_kobo: int
    spent_kobo: int

    @property
    def remaining_kobo(self) -> int:
        return self.budgeted_kobo - self.spent_kobo

    @property
    def pct_used(self) -> float:
        if self.budgeted_kobo <= 0:
            return 0.0
        return self.spent_kobo / self.budgeted_kobo

    @property
    def state(self) -> str:
        if self.pct_used >= OVER_THRESHOLD:
            return "over"
        if self.pct_used >= WARN_THRESHOLD:
            return "warning"
        return "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "month": self.month,
            "budgeted_kobo": self.budgeted_kobo,
            "spent_kobo": self.spent_kobo,
            "remaining_kobo": self.remaining_kobo,
            "pct_used": round(self.pct_used, 3),
            "state": self.state,
        }


class BudgetStore:
    """Monthly budgets per category, JSON file. Thread-safe."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            path = Path.home() / ".nomorals" / "finance" / "budgets.json"
        self.path = Path(path)
        self._lock = threading.RLock()

    def _load(self) -> dict[str, dict[str, int]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    str(m): {str(c): int(v) for c, v in cats.items()}
                    for m, cats in data.items()
                    if isinstance(cats, dict)
                }
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            _log.debug("budgets._load failed", exc_info=True)
        return {}

    def _save(self, data: dict[str, dict[str, int]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def set_budget(
        self, category: str, amount_kobo: int, month: str | None = None
    ) -> None:
        if amount_kobo <= 0:
            raise ValueError("budget amount must be positive")
        category = category.strip().lower()
        month = month or month_key()
        with self._lock:
            data = self._load()
            data.setdefault(month, {})[category] = int(amount_kobo)
            self._save(data)
        _log.debug("budget set: %s %s %s", month, category,
                   format_naira(int(amount_kobo)))

    def get_budget(self, category: str, month: str | None = None) -> int | None:
        month = month or month_key()
        with self._lock:
            return self._load().get(month, {}).get(category.strip().lower())

    def list_budgets(self, month: str | None = None) -> dict[str, int]:
        month = month or month_key()
        with self._lock:
            return dict(self._load().get(month, {}))

    def copy_forward(self, from_month: str | None = None,
                     to_month: str | None = None) -> dict[str, int]:
        """Clone one month's budgets into another (Actual's Quick Budget).

        Defaults: last month → this month. Returns the copied budgets.
        """
        now = month_key()
        if to_month is None:
            to_month = now
        if from_month is None:
            year, mon = (int(x) for x in now.split("-", 1))
            if mon == 1:
                from_month = f"{year - 1}-12"
            else:
                from_month = f"{year}-{mon - 1:02d}"
        with self._lock:
            data = self._load()
            src = dict(data.get(from_month, {}))
            if not src:
                return {}
            data.setdefault(to_month, {}).update(src)
            self._save(data)
        _log.info("budgets copied %s → %s (%d categories)",
                  from_month, to_month, len(src))
        return src

    def delete_budget(self, category: str,
                      month: str | None = None) -> bool:
        """Remove one category's budget. Returns False when absent."""
        month = month or month_key()
        category = category.strip().lower()
        with self._lock:
            data = self._load()
            if category not in data.get(month, {}):
                return False
            del data[month][category]
            self._save(data)
        return True


def _month_bounds(month: str) -> tuple[float, float]:
    """(start_ts, end_ts) for a 'YYYY-MM' key, local time."""
    year, mon = (int(x) for x in month.split("-", 1))
    start = datetime(year, mon, 1).astimezone()
    if mon == 12:
        end = datetime(year + 1, 1, 1).astimezone()
    else:
        end = datetime(year, mon + 1, 1).astimezone()
    return start.timestamp(), end.timestamp()


def budget_status(
    ledger: Ledger,
    budgets: BudgetStore,
    month: str | None = None,
    currency: str = DEFAULT_CURRENCY,
) -> list[BudgetStatus]:
    """Per-category status for the month: budgeted, spent, remaining, % used."""
    month = month or month_key()
    start, end = _month_bounds(month)
    statuses: list[BudgetStatus] = []
    for category, budgeted in budgets.list_budgets(month).items():
        spent = ledger.total_spent(since=start, until=end, category=category)
        statuses.append(BudgetStatus(
            category=category, month=month,
            budgeted_kobo=budgeted, spent_kobo=spent,
        ))
    statuses.sort(key=lambda s: s.pct_used, reverse=True)
    return statuses


def overspend_alerts(
    statuses: list[BudgetStatus],
    warn_threshold: float = WARN_THRESHOLD,
    over_threshold: float = OVER_THRESHOLD,
) -> list[dict[str, Any]]:
    """Categories at warning/over level, worst first."""
    alerts = []
    for s in statuses:
        if s.pct_used >= over_threshold:
            level = "over"
        elif s.pct_used >= warn_threshold:
            level = "warning"
        else:
            continue
        alerts.append({"category": s.category, "level": level,
                       "pct_used": round(s.pct_used, 2),
                       "spent_kobo": s.spent_kobo,
                       "budgeted_kobo": s.budgeted_kobo})
    alerts.sort(key=lambda a: a["pct_used"], reverse=True)
    return alerts


def budget_pace(status: BudgetStatus,
                now: float | None = None) -> dict[str, Any]:
    """Pace check: are you spending faster than the month is passing?

    YNAB's "underfunded" idea, generalized — compares % of budget used
    against % of month elapsed and projects the month-end landing.
    """
    now = time.time() if now is None else now
    start, end = _month_bounds(status.month)
    elapsed = max(0.0, min(1.0, (now - start) / (end - start)))
    expected_kobo = status.budgeted_kobo * elapsed
    projected_kobo = (status.spent_kobo / elapsed) if elapsed > 0 else 0
    if status.budgeted_kobo <= 0:
        verdict = "no budget"
    elif elapsed <= 0:
        verdict = "month not started"
    elif status.pct_used > elapsed * 1.15:
        verdict = "behind pace"
    elif status.pct_used < elapsed * 0.7:
        verdict = "ahead of pace"
    else:
        verdict = "on pace"
    return {
        "month_elapsed_pct": round(elapsed, 3),
        "expected_spent_kobo": int(expected_kobo),
        "projected_month_end_kobo": int(projected_kobo),
        "verdict": verdict,
    }


def suggested_budgets(ledger: Ledger, months: int = 3,
                      now: float | None = None) -> dict[str, int]:
    """Starter budgets from history: per-category monthly average.

    Actual Budget's "average" Quick Budget preset — a real answer to
    "what should my budgets be?" instead of guessing.
    """
    now = time.time() if now is None else now
    totals: dict[str, int] = {}
    dt = datetime.fromtimestamp(now).astimezone().replace(day=1)
    for _ in range(max(1, months)):
        year, mon = dt.year, dt.month
        start = datetime(year, mon, 1).astimezone().timestamp()
        end = (datetime(year + 1, 1, 1).astimezone().timestamp()
               if mon == 12 else
               datetime(year, mon + 1, 1).astimezone().timestamp())
        for t in ledger.transactions(since=start, until=min(end, now),
                                     kind="spend"):
            totals[t.category] = totals.get(t.category, 0) + t.amount_kobo
        dt = dt.replace(year=year - 1, month=12) if mon == 1 else \
            dt.replace(month=mon - 1)
    # Round up to the nearest ₦500 — budgets should be round numbers.
    return {cat: int(-(-total // months // 50000) * 50000)
            for cat, total in totals.items() if total > 0}


def fifty_thirty_twenty(income_kobo: int) -> dict[str, int]:
    """50/30/20 starter split: needs / wants / savings from monthly income."""
    return {
        "needs": int(income_kobo * 0.5),
        "wants": int(income_kobo * 0.3),
        "savings": int(income_kobo * 0.2),
    }


def render_budget_grid(statuses: list[BudgetStatus], month: str,
                       theme: str | None = None,
                       now: float | None = None) -> str:
    """The envelope view: progress bars, pace flags, per-day remaining."""
    th = current_theme(theme)
    now = time.time() if now is None else now
    lines = [th.paint(f"{th.money_bag} budgets — {month}", th.bold)]
    if not statuses:
        return "\n".join(lines + ["  no budgets set — /budget set food 50k"])
    start, end = _month_bounds(month)
    days_left = max(0.0, (end - now) / 86400)
    for s in statuses:
        pace = budget_pace(s, now=now)
        verdict = pace["verdict"]
        vcolor = (th.bad if verdict == "behind pace"
                  else th.good if verdict in ("ahead of pace", "on pace")
                  else th.dim)
        per_day = ""
        if s.remaining_kobo > 0 and days_left > 0:
            per_day = (f" · {format_naira(int(s.remaining_kobo / days_left))}"
                       f"/day left")
        lines.append(
            f"  {status_dot(s.state, th)} {s.category}: "
            f"{bar(s.pct_used, theme=th)} {pct_color(s.pct_used, th)} "
            f"({format_naira(s.spent_kobo)} / "
            f"{format_naira(s.budgeted_kobo)})"
            f"{th.paint(f' · {verdict}', vcolor)}{per_day}")
    return "\n".join(lines)


def weekly_digest(
    ledger: Ledger,
    budgets: BudgetStore,
    now: float | None = None,
    currency: str = DEFAULT_CURRENCY,
) -> str:
    """Human-readable weekly summary: totals, top categories, budget flags."""
    now = time.time() if now is None else now
    week_ago = now - 7 * 86400
    two_weeks_ago = now - 14 * 86400

    spent = ledger.total_spent(since=week_ago, until=now)
    prev = ledger.total_spent(since=two_weeks_ago, until=week_ago)
    income = ledger.total_income(since=week_ago, until=now)

    lines = ["💰 weekly money digest"]
    lines.append(f"spent this week: {format_naira(spent, currency)}")
    if prev > 0:
        delta = spent - prev
        pct = abs(delta) / prev * 100
        direction = "up" if delta > 0 else "down"
        lines.append(
            f"vs last week ({format_naira(prev, currency)}): "
            f"{direction} {pct:.0f}%")
    if income:
        lines.append(f"income this week: {format_naira(income, currency)}")

    # Top categories this week.
    by_cat: dict[str, int] = {}
    for t in ledger.transactions(since=week_ago, until=now, kind="spend"):
        by_cat[t.category] = by_cat.get(t.category, 0) + t.amount_kobo
    top = apply_max(sorted(by_cat.items(), key=lambda kv: kv[1],
                           reverse=True), "NM_FINANCE_TOP_N")
    if top:
        lines.append("top categories:")
        for cat, amt in top:
            lines.append(f"  • {cat}: {format_naira(amt, currency)}")

    # Budget flags for the current month.
    statuses = budget_status(ledger, budgets, month_key(now), currency)
    alerts = overspend_alerts(statuses)
    if alerts:
        lines.append("budget flags:")
        for a in alerts:
            if a["level"] == "over":
                times = a["spent_kobo"] / a["budgeted_kobo"] if a["budgeted_kobo"] else 0
                lines.append(
                    f"  ⚠️ over on {a['category']}: "
                    f"{format_naira(a['spent_kobo'], currency)} "
                    f"of {format_naira(a['budgeted_kobo'], currency)} "
                    f"budget ({times:.1f}x)")
            else:
                lines.append(
                    f"  • {a['category']} at {a['pct_used']:.0%} of budget "
                    f"({format_naira(a['spent_kobo'], currency)} / "
                    f"{format_naira(a['budgeted_kobo'], currency)})")
    elif statuses:
        lines.append("all budgets on track ✅")

    return "\n".join(lines)


def finance_dir(settings: Any = None) -> Path:
    """The one finance data directory, honoring the settings home.

    Every store (ledger, budgets, alerts, goals, mandates,
    recipients, journals, ...) lives here.  Callers that hold a
    context/settings must derive store paths from this — a store
    constructed with no path falls back to ``~/.nomorals/finance``,
    which is a different directory when the runtime home differs
    (the pre-census split-brain).
    """
    if settings is not None:
        home = getattr(settings, "home_path", None)
        if home is not None:
            return Path(home) / "finance"
    return Path.home() / ".nomorals" / "finance"


def finance_store_path(settings: Any, filename: str) -> Path:
    """Path of one finance store file inside :func:`finance_dir`."""
    return finance_dir(settings) / filename


def finance_paths(settings: Any = None) -> tuple[Path, Path]:
    """(ledger_path, budgets_path) honoring the runtime settings home."""
    base = finance_dir(settings)
    return base / "ledger.jsonl", base / "budgets.json"


__all__ = [
    'DEFAULT_CURRENCY',
    'WARN_THRESHOLD',
    'OVER_THRESHOLD',
    'month_key',
    'BudgetStatus',
    'BudgetStore',
    'budget_status',
    'overspend_alerts',
    'budget_pace',
    'suggested_budgets',
    'fifty_thirty_twenty',
    'render_budget_grid',
    'weekly_digest',
    'finance_dir',
    'finance_store_path',
    'finance_paths',
]
