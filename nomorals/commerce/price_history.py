"""Retail price history — CamelCamelCamel, Devon-native.

"Watch this on Amazon, tell me under $50" → a persistent price
watch → a scheduler beat journals one price point per series per
check → a drop below target (or a new low) pages the owner once,
and "price history of X" draws the chart from her own journal.

The three-series distinction is real in the data model and the
chart: Amazon watches follow ``amazon`` (the list price),
``tp_new`` (third-party new) or ``tp_used`` (third-party used);
other marketplaces have one series, named after the marketplace.
The fetcher reports what it actually observed — a series with no
observation this check is named, never invented.

Alert discipline follows the travel price-watcher idiom
(:mod:`nomorals.travel.watchers`): one alert per drop level
(``alerted_minor`` — a fresh low), a target crossing fires once,
back-in-stock fires on the out→in transition only, and a
cooldown in the alert log stops flapping repeats. A second tick
below target stays silent.

History begins the day watching begins: the chart carries the
true start date (first recorded point), never a backfilled one.
Marketplace coverage follows her shopping sources
(``integrations/naija_shopping.py`` SITES) — seeded here, never
fixed at CamelCamelCamel's 8.

The price fetcher is injected (``fetcher(product_ref,
marketplace) -> list[observation] | None``): the organ never
imports the L5 shopping engine — the tool layer
(:mod:`nomorals.tools.price_history`) and the scheduler tick
supply it. A check with no fetcher records nothing and says so.

Scheduler seam: ``ensure_price_history_job(scheduler)`` registers
a daily 07:00 cron with action ``PRICE_HISTORY_ACTION``; the host
calls :func:`run_price_history_tick_once` when that action fires.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import math
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_home, nm_path
from ..scheduler.ensure import ensure_job
from ..storage.db import Database
from . import limits

_log = get_logger(__name__)

__all__ = [
    "PriceWatch",
    "PricePoint",
    "PriceAlert",
    "ChartResult",
    "PriceHistoryStore",
    "MARKETPLACES",
    "AMAZON_SERIES",
    "SERIES_LABELS",
    "PRICE_HISTORY_ACTION",
    "PRICE_HISTORY_JOB",
    "PRICE_HISTORY_SPEC",
    "parse_price_request",
    "trend_stats",
    "format_minor",
    "format_alert",
    "format_watches",
    "format_history",
    "render_price_chart",
    "run_price_history_tick_once",
    "ensure_price_history_job",
    "check_all",
]

#: Scheduler action name the host dispatches to the tick.
PRICE_HISTORY_ACTION = "price_history_check"

#: Scheduler job name (idempotent by name).
PRICE_HISTORY_JOB = "price history tick"

#: Cron: daily price check at 07:00 — the travel-watcher idiom.
PRICE_HISTORY_SPEC = "0 7 * * *"

def _default_db_path() -> str:
    """Default price-history DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/commerce/price_history.db`` regardless of
    ``NM_HOME`` (slice 161: a default ``PriceHistoryStore()`` and the
    no-context tick read/wrote the real home even in an isolated-home
    drive). A test that reassigns ``_DEFAULT_DB`` still wins: the
    reassignment lands in the module globals and is read here first.
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("commerce", "price_history.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: Marketplace coverage — seeded from her shopping sources
#: (``integrations/naija_shopping.py`` SITES), never fixed at
#: CamelCamelCamel's 8. ``currency`` is the marketplace's own.
MARKETPLACES: dict[str, dict[str, str]] = {
    "amazon": {"name": "Amazon", "currency": "USD"},
    "jumia": {"name": "Jumia Nigeria", "currency": "NGN"},
    "konga": {"name": "Konga", "currency": "NGN"},
    "jiji": {"name": "Jiji Nigeria", "currency": "NGN"},
    "kara": {"name": "Kara Nigeria", "currency": "NGN"},
    "slot": {"name": "SLOT", "currency": "NGN"},
    "temu": {"name": "Temu", "currency": "USD"},
    "aliexpress": {"name": "AliExpress", "currency": "USD"},
    "ebay": {"name": "eBay", "currency": "USD"},
    "banggood": {"name": "Banggood", "currency": "USD"},
}

#: The three Amazon price series (CamelCamelCamel's distinction).
AMAZON_SERIES = ("amazon", "tp_new", "tp_used")

SERIES_LABELS = {
    "amazon": "Amazon",
    "tp_new": "3rd-party new",
    "tp_used": "3rd-party used",
}

#: One line colour per series, shared by both chart rungs so the
#: pixel proof means the same thing on either.
SERIES_COLORS = {
    "amazon": "#1f77b4",
    "tp_new": "#ff7f0e",
    "tp_used": "#2ca02c",
}
_FALLBACK_COLORS = ("#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
                    "#bcbd22", "#17becf")


def _clean_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _clean_minor(value: Any) -> int:
    """A stored/observed minor amount: a real int >= 0, else 0.

    Bools, strings, NaN/inf and fractional floats are garbage, not
    money — never coerced into a price (wave 186)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and math.isfinite(value) \
            and value.is_integer():
        return max(0, int(value))
    return 0


def _clean_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return default
    out = float(value)
    return out if math.isfinite(out) else default


def _clean_currency(value: Any) -> str:
    code = _clean_str(value).upper()
    return code if len(code) == 3 and code.isalpha() else ""


def _clean_stock(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return None


def _obs_minor(obs: dict[str, Any]) -> int:
    """One observation's price in minor units.

    Observations carry ``price_minor`` (minor units) or ``price``
    (major units); anything else reads as no price. Bool/string/
    NaN/inf prices are garbage, never a journalled point."""
    if not isinstance(obs, dict):
        return 0
    if "price_minor" in obs:
        return _clean_minor(obs["price_minor"])
    price = obs.get("price")
    if isinstance(price, bool) \
            or not isinstance(price, (int, float)):
        return 0
    return _to_minor(price, "")


def _series_color(series: str, index: int = 0) -> str:
    series = _clean_str(series)
    if series in SERIES_COLORS:
        return SERIES_COLORS[series]
    idx = index if isinstance(index, int) \
        and not isinstance(index, bool) else 0
    return _FALLBACK_COLORS[idx % len(_FALLBACK_COLORS)]


def _series_label(series: str, marketplace: str = "") -> str:
    series = _clean_str(series)
    marketplace = _clean_str(marketplace)
    if series in SERIES_LABELS:
        return SERIES_LABELS[series]
    if marketplace and series == marketplace:
        return MARKETPLACES.get(marketplace, {}).get("name", series)
    return series


# ── money (minor units, like the travel watcher) ──────────────────────

def _to_minor(amount: float, currency: str) -> int:
    """Major units → minor (kobo/cents). Never negative; bool,
    string, NaN and inf amounts are no price, not a crash."""
    if isinstance(amount, bool) \
            or not isinstance(amount, (int, float)) \
            or not math.isfinite(float(amount)):
        return 0
    return max(0, int(round(float(amount) * 100)))


def _fmt_minor(minor: int, currency: str = "") -> str:
    """₦450,000 / $49.99 — currency-aware, no invented symbols."""
    minor = _clean_minor(minor)
    cur = _clean_currency(currency)
    if cur == "USD":
        return f"${minor / 100:,.2f}"
    if cur == "NGN":
        return f"₦{minor / 100:,.0f}"
    if cur:
        return f"{minor / 100:,.2f} {cur}"
    return f"{minor / 100:,.2f}"


def format_minor(minor: int, currency: str = "") -> str:
    """Public money formatter: ₦450,000 / $49.99."""
    return _fmt_minor(minor, currency)


def _short_minor(minor: int, currency: str = "") -> str:
    """₦450k / $1.2k — compact form for alert lines."""
    cur = _clean_currency(currency)
    sym = "$" if cur == "USD" else "₦" if cur == "NGN" else ""
    n = _clean_minor(minor) / 100
    if n >= 1000:
        return f"{sym}{n / 1000:,.1f}k".replace(".0k", "k")
    if cur == "USD":
        return f"${n:,.2f}"
    return f"{sym}{n:,.0f}"


@dataclass
class PriceWatch:
    id: str
    product_ref: str
    marketplace: str
    series: str = "amazon"
    target_minor: int = 0  # 0 = no target, alert on any drop ≥ threshold
    threshold_pct: float = 10.0
    currency: str = ""
    last_minor: int = 0
    last_currency: str = ""
    alerted_minor: int = 0  # price level already alerted at
    last_in_stock: bool | None = None
    active: bool = True
    created_at: float = 0.0
    last_checked: float = 0.0
    cooldown_h: float = 24.0  # min hours between repeat stock alerts

    @property
    def label(self) -> str:
        market = MARKETPLACES.get(_clean_str(self.marketplace), {}) \
            .get("name", _clean_str(self.marketplace))
        return f"{_clean_str(self.product_ref)} ({market})"


@dataclass
class PricePoint:
    ts: float
    series: str
    price_minor: int
    currency: str = ""
    in_stock: bool = True


@dataclass
class PriceAlert:
    watch_id: str
    product_ref: str
    marketplace: str
    series: str
    previous_minor: int
    current_minor: int
    currency: str = ""
    kind: str = "drop"  # drop | stock
    target_minor: int = 0
    text: str = ""

    def __post_init__(self) -> None:
        if not self.text:
            self.text = format_alert(self)


@dataclass
class ChartResult:
    png: bytes
    sha256: str
    width: int
    height: int
    series: list[str]
    n_points: int
    started_at: str  # YYYY-MM-DD of the first recorded point
    rung: str  # matplotlib | pil
    title: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha256": self.sha256, "width": self.width,
            "height": self.height, "series": list(self.series),
            "n_points": self.n_points, "started_at": self.started_at,
            "rung": self.rung, "title": self.title,
            "bytes": len(self.png),
        }

# ── NL parsing ────────────────────────────────────────────────────────

_URL_RE = re.compile(r"https?://\S+")
_IATA_RE = re.compile(r"\b([A-Z]{3})\b")
_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_MARKET_RE = re.compile(
    r"\b(amazon|jumia|konga|jiji|kara|slot|temu|aliexpress|ebay|banggood"
    r"|payporte)\b", re.I)
_TARGET_RE = re.compile(
    r"(?:under|below|max|less than)\s*(₦|\$|N)?\s*([\d,.]+)\s*(k|m)?\b",
    re.I)
_SERIES_NEW_RE = re.compile(
    r"(?:third[ -]?party|3rd[ -]?party)\s+new\b", re.I)
_SERIES_USED_RE = re.compile(
    r"(?:third[ -]?party|3rd[ -]?party)\s+used\b", re.I)
_HISTORY_RE = re.compile(
    r"\bprice histor(?:y|ies)\b|\bhow (?:has|have) the price\b"
    r"|\bshow(?: me)? (?:the )?price (?:chart|graph|history)\b", re.I)
_LEAD_RE = re.compile(
    r"^(?:please\s+)?(?:watch|track|show(?: me)?|get(?: me)?|check)\b\s*",
    re.I)
_STRIP_LEAD = re.compile(
    r"^(?:the price of|price of|this|the|a|an|my)(?:\s+|$)", re.I)
_STRIP_SERIES = re.compile(
    r"^(?:third[ -]?party|3rd[ -]?party)\s+(?:new|used)\s+"
    r"(?:price of\s+)?", re.I)

_URL_HOSTS = (
    ("amazon.", "amazon"),
    ("jumia.", "jumia"),
    ("konga.", "konga"),
    ("jiji.", "jiji"),
    ("kara.", "kara"),
    ("slot.", "slot"),
    ("temu.", "temu"),
    ("aliexpress.", "aliexpress"),
    ("ebay.", "ebay"),
    ("banggood.", "banggood"),
)


def _marketplace_from_url(url: str) -> str:
    low = _clean_str(url).lower()
    for host, slug in _URL_HOSTS:
        if host in low:
            return slug
    return ""


def _marketplace_currency(marketplace: str) -> str:
    return MARKETPLACES.get(_clean_str(marketplace), {}) \
        .get("currency", "")


def _parse_target(text: str, marketplace: str
                  ) -> tuple[int, str]:
    """'under ₦200k' / 'under $50' → (minor, currency). (0, '') if none."""
    tm = _TARGET_RE.search(text if isinstance(text, str) else "")
    if tm is None:
        return 0, ""
    sym = tm.group(1) or ""
    mult = 1000 if (tm.group(3) or "").lower() == "k" else \
        1000000 if (tm.group(3) or "").lower() == "m" else 1
    try:
        amount = float(tm.group(2).replace(",", "")) * mult
    except (ValueError, OverflowError):
        return 0, ""
    if not math.isfinite(amount):
        return 0, ""
    if sym == "₦" or sym == "N":
        currency = "NGN"
    elif sym == "$":
        currency = "USD"
    else:
        currency = _marketplace_currency(marketplace)
    return _to_minor(amount, currency), currency


def _clean_product(raw: str) -> str:
    """'this iPhone 15 on Amazon' → 'iPhone 15' (best effort)."""
    text = _clean_str(raw).strip("\"'“”")
    text = _LEAD_RE.sub("", text)
    cut = len(text)
    for sep in (" on ", " under ", " below ", " for ", " tell me",
                " at ", " in "):
        idx = text.lower().find(sep)
        if 0 <= idx < cut:
            cut = idx
    text = text[:cut].strip().strip("\"'“”")
    text = _STRIP_LEAD.sub("", text).strip()
    text = _STRIP_SERIES.sub("", text).strip()
    return text


def _flight_shaped(text: str) -> bool:
    """Two IATA codes + a date = the flight watcher's shape, not ours.

    The product hook runs before the flight hook; a flight-shaped
    line must fall through to it untouched.
    """
    raw = text if isinstance(text, str) else ""
    codes = _IATA_RE.findall(raw.upper())
    return len(codes) >= 2 and bool(_DATE_RE.search(raw))


def parse_price_request(text: str) -> dict[str, Any] | None:
    """Parse a retail price-watch / price-history request.

    Returns ``{"kind": "watch"|"history", ...}`` or None when the
    text is not a retail price request. Never raises.
    """
    raw = text.strip() if isinstance(text, str) else ""
    if not raw or raw.startswith("/"):
        return None
    low = raw.lower()
    url_m = _URL_RE.search(raw)
    url = url_m.group(0).rstrip(".,)") if url_m else ""
    market_m = _MARKET_RE.search(raw)
    marketplace = (market_m.group(1).lower() if market_m else ""
                   or _marketplace_from_url(url))
    if _flight_shaped(raw):
        return None

    if _HISTORY_RE.search(raw):
        if "price" not in low and not url:
            return None
        product = ""
        if url:
            product = url
        else:
            m = re.search(r"(?:of|for)\s+(.+)$", raw, re.I)
            if m:
                product = _clean_product(m.group(1))
        return {"kind": "history", "product_ref": product,
                "marketplace": marketplace}

    if not re.search(r"\b(watch|track)\b", low):
        return None
    if ("price" not in low and not marketplace and not url
            and "under" not in low and "below" not in low):
        return None
    product = url
    if not product:
        product = _clean_product(raw)
    target_minor, currency = _parse_target(raw, marketplace)
    if _SERIES_NEW_RE.search(raw):
        series = "tp_new"
    elif _SERIES_USED_RE.search(raw):
        series = "tp_used"
    elif marketplace in MARKETPLACES:
        series = "amazon" if marketplace == "amazon" else marketplace
    else:
        series = "amazon"
    return {"kind": "watch", "product_ref": product,
            "marketplace": marketplace, "series": series,
            "target_minor": target_minor, "currency": currency}


# ── formatting + stats ────────────────────────────────────────────────

def _valid_points(points: Any) -> list[PricePoint]:
    """Journalled points that are real: finite ts, named series,
    positive minor price. Garbage rows/objects are skipped, never
    charted or averaged in (wave 186). Oldest first."""
    if not isinstance(points, (list, tuple)):
        return []
    out = []
    for point in points:
        ts = _clean_float(getattr(point, "ts", None))
        series = _clean_str(getattr(point, "series", None))
        minor = _clean_minor(getattr(point, "price_minor", None))
        if ts <= 0 or not series or minor <= 0:
            continue
        stock = _clean_stock(getattr(point, "in_stock", True))
        out.append(PricePoint(
            ts=ts, series=series, price_minor=minor,
            currency=_clean_currency(
                getattr(point, "currency", "")),
            in_stock=True if stock is None else stock))
    out.sort(key=lambda pt: pt.ts)
    return out


def format_alert(alert: PriceAlert) -> str:
    currency = _clean_currency(getattr(alert, "currency", ""))
    previous = _clean_minor(getattr(alert, "previous_minor", 0))
    current = _clean_minor(getattr(alert, "current_minor", 0))
    target = _clean_minor(getattr(alert, "target_minor", 0))
    product = _clean_str(getattr(alert, "product_ref", ""))
    prev = _short_minor(previous, currency)
    curr = _short_minor(current, currency)
    marketplace = _clean_str(getattr(alert, "marketplace", ""))
    market = MARKETPLACES.get(marketplace, {}).get(
        "name", marketplace)
    label = _series_label(getattr(alert, "series", ""))
    if getattr(alert, "kind", "") == "stock":
        lines = [
            f"📦 {product} is back in stock on {market} "
            f"({label}) — {curr}.",
        ]
        close = "Want it? Grab it before it sells out again."
    else:
        drop = 0.0
        if previous:
            drop = (previous - current) / previous * 100
        lines = [
            f"📉 {product} dropped on {market} ({label}): "
            f"{prev} → {curr} ({drop:.0f}% off).",
        ]
        close = "Want it? Buy before the price moves again."
    if target:
        lines.append(
            f"target was ≤ {_short_minor(target, currency)} ✅")
    lines.append(close)
    return "\n".join(lines)


def format_watches(watches: list[PriceWatch]) -> str:
    rows = [w for w in watches
            if isinstance(w, PriceWatch)] \
        if isinstance(watches, (list, tuple)) else []
    if not rows:
        return ("No active price watches. Try 'watch this on Amazon, "
                "tell me under $50'.")
    lines = ["👀 Active price watches:"]
    for w in rows:
        bit = f"• {w.label}"
        last = _clean_minor(w.last_minor)
        if last:
            bit += f" — {_short_minor(last, w.last_currency)}"
        else:
            bit += " — not checked yet"
        target = _clean_minor(w.target_minor)
        if target:
            bit += f" (target ≤ {_short_minor(target, w.currency)})"
        lines.append(bit)
    return "\n".join(lines)

def trend_stats(points: list[PricePoint]) -> dict[str, Any]:
    """Min/avg/max + day change from price history. Pure.

    Only real points count (bool/garbage prices never averaged);
    latest is the newest by timestamp, not list position."""
    vals = [pt.price_minor for pt in _valid_points(points)]
    if not vals:
        return {}
    stats: dict[str, Any] = {
        "n": len(vals),
        "low": min(vals),
        "high": max(vals),
        "avg": sum(vals) / len(vals),
        "latest": vals[-1],
    }
    if len(vals) >= 2:
        prev = vals[-2]
        stats["day_change_pct"] = (
            (vals[-1] - prev) / prev * 100 if prev else 0.0)
    return stats

def format_history(watch: PriceWatch, points: list[PricePoint],
                   *, chart_path: str = "") -> str:
    """Text summary for a price-history answer (chart rides beside it)."""
    valid = _valid_points(points)
    stats = trend_stats(valid)
    started = ""
    if valid:
        started = time.strftime(
            "%Y-%m-%d", time.gmtime(valid[0].ts))
    label = watch.label if isinstance(watch, PriceWatch) \
        else _clean_str(getattr(watch, "product_ref", ""))
    lines = [f"📈 Price history — {label}:"]
    if stats:
        cur = _clean_currency(getattr(watch, "last_currency", "")) \
            or _clean_currency(getattr(watch, "currency", ""))
        lines.append(
            f"low {_fmt_minor(stats['low'], cur)} · "
            f"avg {_fmt_minor(int(stats['avg']), cur)} · "
            f"high {_fmt_minor(stats['high'], cur)} · "
            f"now {_fmt_minor(stats['latest'], cur)} "
            f"({stats['n']} checks)")
        if "day_change_pct" in stats:
            d = stats["day_change_pct"]
            lines.append(f"moved {d:+.1f}% since the last check")
    else:
        lines.append("no price points yet — the first check is pending.")
    if started:
        lines.append(f"history starts {started} — the day watching "
                     f"began, nothing before it.")
    if isinstance(chart_path, str) and chart_path:
        lines.append(f"chart: {chart_path}")
    return "\n".join(lines)

# ── chart ─────────────────────────────────────────────────────────────

_CHART_W, _CHART_H = 1000, 600


def _chart_series(points: list[PricePoint]) -> dict[str, list[PricePoint]]:
    """Points grouped by series, each oldest first, empty series dropped."""
    grouped: dict[str, list[PricePoint]] = {}
    for p in _valid_points(points):
        grouped.setdefault(p.series, []).append(p)
    return {s: ps for s, ps in grouped.items() if ps}


def _hex_to_rgb(hexstr: str) -> tuple[int, int, int]:
    h = _clean_str(hexstr).lstrip("#")
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except (ValueError, IndexError):
        return (0, 0, 0)


def _stocked_chart_font(size: int):
    """A Pillow font for chart text through the typography policy
    door (the "card" context — Inter).  The charts used to draw in
    whatever Pillow happened to hand them — the bitmap default —
    which is why the owner's charts still wore the old fonts after
    the policy door landed.  A total miss falls back to Pillow's
    bitmap default and is logged as the registry miss it is; a
    chart in the wrong font beats no chart.
    """
    try:
        from ..media.typography import get_service, pil_font_for

        return pil_font_for(get_service(), "card", int(size))
    except Exception as exc:  # noqa: BLE001 - named fallback
        _log.warning("price chart: stocked font miss (%s); Pillow's "
                     "default carries the chart", exc)
        from PIL import ImageFont

        return ImageFont.load_default()


def _stocked_chart_font_path() -> str | None:
    """The stocked chart face as a FILE path (for matplotlib
    registration), or None on a miss (logged)."""
    try:
        from ..media.typography import get_service

        return str(get_service().font_library().resolve("Inter"))
    except Exception as exc:  # noqa: BLE001 - named fallback
        _log.warning("price chart: stocked font path miss (%s); "
                     "matplotlib keeps its default face", exc)
        return None


def _stocked_chart_font_context():
    """A context manager that makes matplotlib draw in the stocked
    Inter face: the file is registered with the font manager once
    (a second render does not re-add it), then the family is scoped
    to the draw — never a global rcParams leak.  A miss is a
    no-op context: the chart still renders, in the default face.
    """
    path = _stocked_chart_font_path()
    if path is None:
        return contextlib.nullcontext()
    try:
        import matplotlib
        import matplotlib.font_manager as fm

        if not any(str(entry.fname) == path
                   for entry in fm.fontManager.ttflist):
            fm.fontManager.addfont(path)
        return matplotlib.rc_context({"font.family": "Inter"})
    except Exception as exc:  # noqa: BLE001 - named fallback
        _log.warning("price chart: matplotlib font setup miss (%s); "
                     "the default face carries the chart", exc)
        return contextlib.nullcontext()


def _render_chart_matplotlib(
        points: list[PricePoint], *, title: str,
        target_minor: int, currency: str,
        started_at: str) -> ChartResult:
    import datetime

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    grouped = _chart_series(points)
    fig, ax = plt.subplots(figsize=(10, 6), dpi=100)
    try:
        with _stocked_chart_font_context():
            for idx, (series, ps) in enumerate(sorted(grouped.items())):
                dates = [datetime.datetime.fromtimestamp(p.ts)
                         for p in ps]
                prices = [p.price_minor / 100 for p in ps]
                ax.plot(dates, prices, color=_series_color(series, idx),
                        marker="o", markersize=3,
                        label=_series_label(series))
            if target_minor:
                ax.axhline(target_minor / 100, color="#d62728",
                           linestyle="--", linewidth=1.5,
                           label=f"target {_fmt_minor(target_minor, currency)}")
            ax.set_title(f"{title} — since {started_at}")
            ax.set_ylabel(f"price ({currency or 'minor'})")
            ax.grid(True, alpha=0.5, linestyle="--", linewidth=0.5)
            ax.legend(loc="best", fontsize=9)
            fig.autofmt_xdate()
            fig.tight_layout()
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=100)
            png = buf.getvalue()
    finally:
        plt.close(fig)
    if not png:
        raise ValueError("matplotlib render produced empty PNG")
    return ChartResult(
        png=png, sha256=hashlib.sha256(png).hexdigest(),
        width=_CHART_W, height=_CHART_H,
        series=sorted(grouped), n_points=len(points),
        started_at=started_at, rung="matplotlib", title=title)


def _render_chart_pil(
        points: list[PricePoint], *, title: str,
        target_minor: int, currency: str,
        started_at: str) -> ChartResult:
    from PIL import Image, ImageDraw

    grouped = _chart_series(points)
    img = Image.new("RGB", (_CHART_W, _CHART_H), "white")
    draw = ImageDraw.Draw(img)
    font = _stocked_chart_font(18)
    title_font = _stocked_chart_font(28)
    left, right, top, bottom = 80, 20, 50, 60
    plot_w = _CHART_W - left - right
    plot_h = _CHART_H - top - bottom
    all_prices = [p.price_minor for ps in grouped.values() for p in ps]
    lo = min(all_prices)
    hi = max(all_prices)
    if target_minor:
        lo = min(lo, target_minor)
        hi = max(hi, target_minor)
    span = max(hi - lo, 1)
    lo -= int(span * 0.05)
    hi += int(span * 0.05)
    span = hi - lo
    if span == 0:
        # Flat series (every point the same price, or a single
        # point): the 5% pad int-truncates to 0, so the recomputed
        # span is 0 and _y divides by zero. Pad symmetrically
        # around the level instead — 5% of the level itself, at
        # least 1 minor — so the flat line renders mid-chart.
        # Only a flat series reaches here: any non-zero hi - lo
        # survives the pad above with span > 0, so varied series
        # render exactly as before.
        pad = max(1, int(abs(hi) * 0.05))
        lo -= pad
        hi += pad
        span = hi - lo

    def _x(i: int, n: int) -> float:
        return left + (plot_w * i / max(n - 1, 1))

    def _y(minor: int) -> float:
        return top + plot_h - (plot_h * (minor - lo) / span)

    draw.text((left, 10), f"{title} — since {started_at}",
              fill="black", font=title_font)
    for row in range(5):
        gy = top + plot_h * row / 4
        val = hi - span * row / 4
        draw.line([(left, gy), (_CHART_W - right, gy)],
                  fill="#dddddd", width=1)
        draw.text((8, gy - 6), _fmt_minor(int(val), currency),
                  fill="#555555", font=font)
    n = max(len(ps) for ps in grouped.values())
    if target_minor:
        ty = _y(target_minor)
        for x0 in range(left, _CHART_W - right, 12):
            draw.line([(x0, ty), (min(x0 + 6, _CHART_W - right), ty)],
                      fill="#d62728", width=2)
        draw.text((_CHART_W - right - 180, ty - 18),
                  f"target {_fmt_minor(target_minor, currency)}",
                  fill="#d62728", font=font)
    for idx, (series, ps) in enumerate(sorted(grouped.items())):
        color = _hex_to_rgb(_series_color(series, idx))
        pts = [(_x(i, len(ps)), _y(p.price_minor))
               for i, p in enumerate(ps)]
        if len(pts) >= 2:
            draw.line(pts, fill=color, width=2)
        for x0, y0 in pts:
            draw.ellipse([x0 - 3, y0 - 3, x0 + 3, y0 + 3], fill=color)
        draw.text((left + idx * 180, _CHART_H - 30),
                  _series_label(series), fill=color, font=font)
    draw.text((left, _CHART_H - 16),
              f"{n} points · {started_at} → today",
              fill="#555555", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png = buf.getvalue()
    if not png:
        raise ValueError("PIL render produced empty PNG")
    return ChartResult(
        png=png, sha256=hashlib.sha256(png).hexdigest(),
        width=_CHART_W, height=_CHART_H,
        series=sorted(grouped), n_points=len(points),
        started_at=started_at, rung="pil", title=title)


def render_price_chart(points: list[PricePoint], *, title: str,
                       target_minor: int = 0, currency: str = "",
                       started_at: str = "") -> ChartResult:
    """Draw the price-history chart from journalled points.

    Matplotlib first (multi-series lines, target dashed line); PIL
    where matplotlib is absent. The receipt names the rung that
    served. ``started_at`` is the true start date — the first
    recorded point — and is printed on the chart itself. Raises
    ValueError when there is nothing to draw or no renderer works.
    """
    points = _valid_points(points)
    if not points:
        raise ValueError("no price points to chart")
    title = _clean_str(title) or "price history"
    target_minor = _clean_minor(target_minor)
    currency = _clean_currency(currency)
    start = _clean_str(started_at) or time.strftime(
        "%Y-%m-%d", time.gmtime(points[0].ts))
    try:
        return _render_chart_matplotlib(
            points, title=title, target_minor=target_minor,
            currency=currency, started_at=start)
    except ImportError:
        _log.debug("matplotlib absent for price chart; PIL fallback")
    return _render_chart_pil(
        points, title=title, target_minor=target_minor,
        currency=currency, started_at=start)

# ── persistence ───────────────────────────────────────────────────────

_WATCHES_DDL = """CREATE TABLE IF NOT EXISTS price_watches (
                   id TEXT PRIMARY KEY, product_ref TEXT,
                   marketplace TEXT, series TEXT,
                   target_minor INTEGER DEFAULT 0,
                   threshold_pct REAL DEFAULT 10.0,
                   currency TEXT DEFAULT '',
                   last_minor INTEGER DEFAULT 0,
                   last_currency TEXT DEFAULT '',
                   alerted_minor INTEGER DEFAULT 0,
                   last_in_stock INTEGER DEFAULT -1,
                   active INTEGER DEFAULT 1,
                   created_at REAL, last_checked REAL DEFAULT 0,
                   cooldown_h REAL DEFAULT 24.0)"""
_POINTS_DDL = """CREATE TABLE IF NOT EXISTS price_points (
                   watch_id TEXT NOT NULL, ts REAL NOT NULL,
                   series TEXT NOT NULL, price_minor INTEGER NOT NULL,
                   currency TEXT DEFAULT '',
                   in_stock INTEGER NOT NULL DEFAULT 1)"""
_ALERT_LOG_DDL = """CREATE TABLE IF NOT EXISTS price_alert_log (
                   watch_id TEXT NOT NULL, at REAL NOT NULL,
                   kind TEXT NOT NULL, minor INTEGER NOT NULL)"""
_DDL = ";\n".join((_WATCHES_DDL, _POINTS_DDL, _ALERT_LOG_DDL))


class PriceHistoryStore:
    """Persistent retail price watches + their journalled history.

    When a document store is resolved (Mongo program P5 — an
    explicit ``store`` or the boot ambient), the same API runs over
    the seam instead (registered in storage.sidecars as
    commerce-price-history): watches are documents in
    ``commerce-price-history__price_watches`` by their text id; the
    PK-less price_points / price_alert_log children ride put_raw
    with caller-shaped ids (``<watch_id>:<n>``) allocated by one
    atomic counter per table on the meta document. The file's
    existing rows are imported once, through the same mapping, at
    first construction.
    """

    def __init__(
        self,
        db_path: str = "",
        *,
        fetcher: Callable[[str, str], list[dict[str, Any]] | None] | None = None,
        sender: Callable[..., bool] | None = None,
        now: Callable[[], float] | None = None,
        store: Any = None,
    ) -> None:
        import os
        from pathlib import Path as _Path
        if db_path is not None and not isinstance(db_path, (str, _Path)):
            raise ValueError("db_path must be a string")
        for label, fn in (("fetcher", fetcher), ("sender", sender),
                          ("now", now)):
            if fn is not None and not callable(fn):
                raise ValueError(f"{label} must be callable")
        path = str(db_path).strip() if db_path else _default_db_path()
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._db = None
        self._port: Any = None
        self._fetcher = fetcher
        self._sender = sender
        self._now = now or time.time
        from ..storage.sidecars import sidecar_port

        port = sidecar_port("commerce-price-history", _DDL,
                            ("price_watches",), path, store=store)
        if port is not None:
            imported = {"price_points": 0, "price_alert_log": 0}

            def write_watches(rows: list[dict[str, Any]]) -> int:
                table = port.tables["price_watches"]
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
                for table_name in ("price_points", "price_alert_log"):
                    if int(merged.get(table_name) or 0) \
                            < imported[table_name]:
                        merged[table_name] = imported[table_name]
                if merged != doc:
                    port.store.put(port.meta_collection, "counters",
                                   merged)

            port.ensure_imported(
                {"price_watches": write_watches,
                 "price_points": _child_writer("price_points"),
                 "price_alert_log": _child_writer("price_alert_log")},
                after_import=seed_counters)
            self._port = port
            return
        # Native path through the DB agent's funnel: every write routes
        # to the write agents. Layering: commerce is L4, agents is L5,
        # so the handle is a Database opened directly (the temp_mail
        # shape), not database_for. The actor owns commits; rows come
        # back as sqlite3.Row on the Database connection itself.
        self._db = Database(path)
        self._db.executescript(_DDL)
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_pp_watch "
            "ON price_points (watch_id, ts)"
        )

    def _now_f(self) -> float:
        try:
            value = self._now()
        except Exception:  # noqa: BLE001 - a broken clock is named
            _log.debug("price history clock failed", exc_info=True)
            return time.time()
        out = _clean_float(value)
        return out if out > 0 else time.time()

    # ── CRUD ──────────────────────────────────────────────────────────

    def watch(
        self,
        product_ref: str,
        marketplace: str,
        *,
        series: str = "",
        target_minor: int = 0,
        threshold_pct: float = 10.0,
        currency: str = "",
        cooldown_hours: float = 24.0,
    ) -> PriceWatch:
        if not isinstance(product_ref, str) \
                or not product_ref.strip():
            raise ValueError("product_ref must not be empty")
        product_ref = product_ref.strip()
        if marketplace is not None \
                and not isinstance(marketplace, str):
            raise ValueError("marketplace must be a string")
        marketplace = ((marketplace or "amazon").strip().lower())
        if marketplace not in MARKETPLACES:
            raise ValueError(
                f"unknown marketplace {marketplace!r}; "
                f"known: {sorted(MARKETPLACES)}")
        if series is not None and not isinstance(series, str):
            raise ValueError("series must be a string")
        series = (series or "").strip().lower()
        if not series:
            series = ("amazon" if marketplace == "amazon"
                      else marketplace)
        if series not in AMAZON_SERIES and series != marketplace:
            raise ValueError(
                f"series must be one of {list(AMAZON_SERIES)} for "
                f"Amazon, or the marketplace slug ({marketplace!r})")
        if isinstance(target_minor, bool) \
                or not isinstance(target_minor, int) \
                or target_minor < 0:
            raise ValueError(
                "target_minor must be an integer >= 0")
        if isinstance(threshold_pct, bool) \
                or not isinstance(threshold_pct, (int, float)) \
                or not math.isfinite(float(threshold_pct)) \
                or not 0 <= float(threshold_pct) <= 100:
            raise ValueError(
                "threshold_pct must be between 0 and 100")
        if currency is not None and not isinstance(currency, str):
            raise ValueError("currency must be a string")
        if _clean_str(currency or "") \
                and not _clean_currency(currency):
            raise ValueError("currency must be a 3-letter code")
        currency = _clean_currency(currency)
        if isinstance(cooldown_hours, bool) \
                or not isinstance(cooldown_hours, (int, float)) \
                or not math.isfinite(float(cooldown_hours)) \
                or float(cooldown_hours) < 0:
            raise ValueError("cooldown_hours must be >= 0")
        w = PriceWatch(
            id="pwatch_" + uuid.uuid4().hex[:8],
            product_ref=product_ref, marketplace=marketplace,
            series=series, target_minor=target_minor,
            threshold_pct=float(threshold_pct),
            currency=currency or _marketplace_currency(marketplace),
            cooldown_h=float(cooldown_hours),
            created_at=self._now_f(),
        )
        if self._port is not None:
            self._port.tables["price_watches"].put({
                "id": w.id, "product_ref": w.product_ref,
                "marketplace": w.marketplace, "series": w.series,
                "target_minor": w.target_minor,
                "threshold_pct": w.threshold_pct,
                "currency": w.currency,
                "cooldown_h": w.cooldown_h,
                "created_at": w.created_at,
            })
            return w
        self._db.execute(
            """INSERT INTO price_watches (id, product_ref, marketplace,
               series, target_minor, threshold_pct, currency,
               cooldown_h, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (w.id, w.product_ref, w.marketplace, w.series,
             w.target_minor, w.threshold_pct, w.currency,
             w.cooldown_h, w.created_at),
        )
        return w

    def unwatch(self, watch_id: str) -> bool:
        """Drop an active watch. Already-inactive/unknown/garbage
        ids are False — never a second success (wave 186)."""
        if not isinstance(watch_id, str) or not watch_id.strip():
            return False
        watch_id = watch_id.strip()
        if self._port is not None:
            current = self.get(watch_id)
            if current is None or not current.active:
                return False
            return bool(self._port.tables["price_watches"].update(
                watch_id, {"active": 0}))
        cur = self._db.execute(
            "UPDATE price_watches SET active = 0 "
            "WHERE id = ? AND active = 1",
            (watch_id,))
        return cur.rowcount > 0

    def list_watches(self, *, active_only: bool = True
                     ) -> list[PriceWatch]:
        if not isinstance(active_only, bool):
            raise ValueError("active_only must be true or false")
        if self._port is not None:
            table = self._port.tables["price_watches"]
            rows = (table.find({"active": 1}) if active_only
                    else table.all())
            watches = [self._row_to_watch(r) for r in rows
                       if isinstance(r, dict)]
        else:
            q = "SELECT * FROM price_watches"
            if active_only:
                q += " WHERE active = 1"
            watches = [self._row_to_watch(r)
                       for r in self._db.execute(q).fetchall()]
        watches = [w for w in watches if w.id]
        if active_only:
            watches = [w for w in watches if w.active]
        watches.sort(key=lambda w: (w.created_at, w.id))
        return watches

    def get(self, watch_id: str) -> PriceWatch | None:
        if not isinstance(watch_id, str) or not watch_id.strip():
            return None
        watch_id = watch_id.strip()
        if self._port is not None:
            r = self._port.tables["price_watches"].get(watch_id)
            return self._row_to_watch(r) \
                if isinstance(r, dict) and r else None
        r = self._db.execute(
            "SELECT * FROM price_watches WHERE id = ?",
            (watch_id,)).fetchone()
        return self._row_to_watch(r) if r else None

    def find_by_product(self, query: str, marketplace: str = ""
                        ) -> list[PriceWatch]:
        """Watches whose product ref contains the query (either way)."""
        q = _clean_str(query).lower()
        if not q or (marketplace is not None
                     and not isinstance(marketplace, str)):
            return []
        market = _clean_str(marketplace).lower()
        out = []
        for w in self.list_watches():
            if market and w.marketplace != market:
                continue
            ref = w.product_ref.lower()
            if ref and (q in ref or ref in q):
                out.append(w)
        return out

    @staticmethod
    def _row_to_watch(r: Any) -> PriceWatch:
        """One stored row/document → a watch, garbage sanitized:
        NULL/text/bool numerics, string stock/active flags and
        missing keys never crash or coerce into money."""
        def val(key: str) -> Any:
            try:
                return r[key]
            except Exception:  # noqa: BLE001 - missing/corrupt key
                return None
        threshold = _clean_float(val("threshold_pct"), 10.0)
        if not 0 <= threshold <= 100:
            threshold = 10.0
        cooldown = _clean_float(val("cooldown_h"), 24.0)
        if cooldown < 0:
            cooldown = 24.0
        active_raw = val("active")
        return PriceWatch(
            id=_clean_str(val("id")),
            product_ref=_clean_str(val("product_ref")),
            marketplace=_clean_str(val("marketplace")).lower(),
            series=_clean_str(val("series")).lower(),
            target_minor=_clean_minor(val("target_minor")),
            threshold_pct=threshold,
            currency=_clean_currency(val("currency")),
            last_minor=_clean_minor(val("last_minor")),
            last_currency=_clean_currency(val("last_currency")),
            alerted_minor=_clean_minor(val("alerted_minor")),
            last_in_stock=_clean_stock(val("last_in_stock")),
            active=active_raw is True or active_raw == 1
            and not isinstance(active_raw, bool),
            created_at=max(0.0, _clean_float(val("created_at"))),
            last_checked=max(0.0, _clean_float(val("last_checked"))),
            cooldown_h=cooldown,
        )

    # ── history ───────────────────────────────────────────────────────

    def _child_docs(self, table: str,
                    watch_id: str) -> list[dict[str, Any]]:
        assert self._port is not None
        docs = [d for d in self._port.find_raw(
            table, {"watch_id": watch_id}) if isinstance(d, dict)]
        def ordinal(doc: dict[str, Any]) -> int:
            try:
                return int(str(doc.get("_id", "")).rsplit(":", 1)[1])
            except (TypeError, ValueError, IndexError):
                return 0
        docs.sort(key=ordinal)
        return docs

    def _record_point(self, watch_id: str, point: PricePoint) -> None:
        valid = _valid_points([point])
        if not valid or not _clean_str(watch_id):
            return
        point = valid[0]
        if self._port is not None:
            ordinal = self._port.next_id("price_points")
            self._port.put_raw("price_points", f"{watch_id}:{ordinal}", {
                "watch_id": watch_id, "ts": point.ts,
                "series": point.series,
                "price_minor": point.price_minor,
                "currency": point.currency,
                "in_stock": int(point.in_stock)})
            cutoff = point.ts - 120 * 86400
            for doc in self._child_docs("price_points", watch_id):
                if _clean_float(doc.get("ts")) < cutoff \
                        and doc.get("_id"):
                    self._port.store.delete(
                        "commerce-price-history__price_points",
                        doc["_id"])
            return
        # Record + prune stay atomic, as they were under the old
        # implicit transaction; the pair is adjacent and fast, so no
        # idle-transaction risk.
        with self._db.transaction():
            self._db.execute(
                "INSERT INTO price_points (watch_id, ts, series, "
                "price_minor, currency, in_stock) VALUES (?, ?, ?, ?, ?, ?)",
                (watch_id, point.ts, point.series, point.price_minor,
                 point.currency, int(point.in_stock)))
            self._db.execute(
                "DELETE FROM price_points WHERE watch_id = ?"
                " AND ts < ?", (watch_id, point.ts - 120 * 86400))

    def history(self, watch_id: str, *, days: int | None = None
                ) -> list[PricePoint]:
        """Price points for a watch, oldest first.

        ``days=None`` resolves NM_COMMERCE_PRICE_HISTORY_DAYS
        (default 60); ``days=0`` (or env 0) = all history.
        Garbage watch_id/days raise ValueError rather than faking
        an empty history; a failed store read still returns []."""
        if not isinstance(watch_id, str) or not watch_id.strip():
            raise ValueError("watch_id must be a string")
        if days is not None and (isinstance(days, bool)
                                 or not isinstance(days, int)
                                 or days < 0):
            raise ValueError("days must be an integer >= 0")
        watch_id = watch_id.strip()
        try:
            window = limits.price_history_days() if days is None \
                else (days if days > 0 else None)
            cutoff = (float("-inf") if window is None
                      else self._now_f() - window * 86400)
            if self._port is not None:
                raw = [PricePoint(
                    ts=d.get("ts"), series=d.get("series"),
                    price_minor=d.get("price_minor"),
                    currency=d.get("currency") or "",
                    in_stock=d.get("in_stock", True))
                    for d in self._child_docs("price_points",
                                              watch_id)]
            else:
                rows = self._db.execute(
                    "SELECT ts, series, price_minor, currency, "
                    "in_stock FROM price_points "
                    "WHERE watch_id = ? ORDER BY ts",
                    (watch_id,)).fetchall()
                raw = [PricePoint(
                    ts=r["ts"], series=r["series"],
                    price_minor=r["price_minor"],
                    currency=r["currency"] or "",
                    in_stock=r["in_stock"]) for r in rows]
        except Exception:  # noqa: BLE001 - history read never raises
            _log.debug("price history read failed", exc_info=True)
            return []
        return [pt for pt in _valid_points(raw) if pt.ts >= cutoff]

    def chart_for(self, watch_id: str, *, days: int | None = None
                  ) -> ChartResult | None:
        """Chart artifact from the watch's own journal, or None."""
        w = self.get(watch_id)
        if w is None:
            return None
        points = self.history(watch_id, days=days)
        if not points:
            return None
        try:
            return render_price_chart(
                points, title=w.product_ref,
                target_minor=w.target_minor,
                currency=w.last_currency or w.currency)
        except (ImportError, ValueError, OSError):
            # A failed chart is None — but only for a renderer that
            # is unavailable, an empty render, or an IO failure.
            # Anything else (a code bug — e.g. the flat-series
            # ZeroDivisionError this used to hide) now surfaces
            # instead of silently dropping the chart. The caller
            # handles None explicitly, and the hook around it never
            # eats chat, so a surfaced bug is logged, not fatal.
            _log.debug("price chart failed", exc_info=True)
            return None

    # ── checking ──────────────────────────────────────────────────────

    def _recent_alert(self, watch_id: str, kind: str, now: float,
                      cooldown_h: float) -> bool:
        cooldown_h = _clean_float(cooldown_h)
        now = _clean_float(now)
        if cooldown_h <= 0 or now <= 0 \
                or not _clean_str(watch_id) \
                or not _clean_str(kind):
            return False
        try:
            if self._port is not None:
                ats = [_clean_float(d.get("at"))
                       for d in self._child_docs(
                           "price_alert_log", watch_id)
                       if d.get("kind") == kind]
                ats = [at for at in ats if at > 0]
                latest = max(ats) if ats else None
                return bool(latest and now - latest < cooldown_h * 3600)
            row = self._db.execute(
                "SELECT MAX(at) AS at FROM price_alert_log"
                " WHERE watch_id = ? AND kind = ?",
                (watch_id, kind)).fetchone()
        except Exception:  # noqa: BLE001 - cooldowns fail open
            _log.debug("price alert cooldown read failed", exc_info=True)
            return False
        latest = _clean_float(row["at"]) if row else 0.0
        return bool(latest and now - latest < cooldown_h * 3600)

    def _log_alert(self, watch_id: str, kind: str, minor: int,
                   now: float) -> None:
        if not _clean_str(watch_id) or not _clean_str(kind):
            return
        now = _clean_float(now) or time.time()
        minor = _clean_minor(minor)
        try:
            if self._port is not None:
                ordinal = self._port.next_id("price_alert_log")
                self._port.put_raw(
                    "price_alert_log", f"{watch_id}:{ordinal}", {
                        "watch_id": watch_id, "at": now, "kind": kind,
                        "minor": minor})
                return
            self._db.execute(
                "INSERT INTO price_alert_log (watch_id, at, kind, minor)"
                " VALUES (?, ?, ?, ?)", (watch_id, now, kind, minor))
        except Exception:  # noqa: BLE001 - alert log is best effort
            _log.debug("price alert log failed", exc_info=True)

    def _update_seen(self, watch: PriceWatch, current_minor: int,
                     currency: str, in_stock: bool | None) -> None:
        fields: dict[str, Any] = {
            "last_minor": _clean_minor(current_minor),
            "last_currency": _clean_currency(currency),
        }
        stock = _clean_stock(in_stock)
        if stock is not None:
            fields["last_in_stock"] = int(stock)
        if self._port is not None:
            self._port.tables["price_watches"].update(watch.id, fields)
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        self._db.execute(
            f"UPDATE price_watches SET {sets} WHERE id = ?",
            (*fields.values(), watch.id))

    def check(self, watch: PriceWatch,
              fetcher: Callable[[str, str], list[dict[str, Any]] | None] | None = None
              ) -> dict[str, Any]:
        """Run one price check. Never raises.

        Returns ``{"ok", "watch_id", "alert", "points",
        "observed_series", "fetch_error"}``. Every observed series
        is journalled; the alert is evaluated on the watch's
        followed series only.
        """
        if not isinstance(watch, PriceWatch) \
                or not _clean_str(watch.id):
            return {"ok": False, "watch_id": "", "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": "invalid price watch"}
        now = self._now_f()
        fresh = self.get(watch.id)
        if fresh is not None:
            watch = fresh
        fetch = fetcher if fetcher is not None else self._fetcher
        # Wave 9: last_checked is written ONCE, batched with the
        # check's other writes below (it used to be its own routed
        # write before the fetch, serialising parallel checks on the
        # write agents).  Early-return paths stamp it via _stamp().
        def _stamp() -> None:
            if self._port is not None:
                self._port.tables["price_watches"].update(
                    watch.id, {"last_checked": now})
            else:
                self._db.execute(
                    "UPDATE price_watches SET last_checked = ? "
                    "WHERE id = ?", (now, watch.id))

        if fetch is not None and not callable(fetch):
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": "price fetcher is not callable"}
        if fetch is None:
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": "no price source wired — pass a "
                    "fetcher (the price_watch tool supplies one)"}
        try:
            observations = fetch(watch.product_ref, watch.marketplace)
        except Exception as exc:  # noqa: BLE001 - fetch failure is a report
            _log.debug("price fetch failed", exc_info=True)
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": f"price fetch failed: {exc}"}
        if observations is not None and not isinstance(
                observations, (list, tuple)):
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": "price source returned garbage "
                    "observations"}
        if not observations:
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": 0,
                    "fetch_error": "no price observed for this product "
                    "on this marketplace"}
        # Garbage observations (non-dict, bool/NaN/string price,
        # non-string series/currency, "false" stock flag, duplicate
        # series) are skipped and counted — never journalled as a
        # price Devon did not actually observe (wave 186).
        by_series: dict[str, PricePoint] = {}
        skipped = 0
        for obs in observations:
            if not isinstance(obs, dict):
                skipped += 1
                continue
            raw_series = obs.get("series")
            if raw_series is not None \
                    and not isinstance(raw_series, str):
                skipped += 1
                continue
            series = _clean_str(raw_series) or watch.series
            price = _obs_minor(obs)
            raw_currency = obs.get("currency")
            if price <= 0 or not series or (
                    raw_currency is not None
                    and not isinstance(raw_currency, str)):
                skipped += 1
                continue
            currency = _clean_currency(raw_currency) \
                or _clean_currency(watch.currency)
            if _clean_str(raw_currency or "") and not currency:
                skipped += 1
                continue
            stock = _clean_stock(obs.get("in_stock", True))
            if stock is None:
                skipped += 1
                continue
            if series in by_series:
                skipped += 1
            by_series[series] = PricePoint(
                ts=now, series=series, price_minor=price,
                currency=currency, in_stock=stock)
        collected = list(by_series.values())
        points = len(collected)
        observed = [pt.series for pt in collected]
        followed_pt = by_series.get(watch.series)
        followed = ({"price_minor": followed_pt.price_minor,
                     "currency": followed_pt.currency,
                     "in_stock": followed_pt.in_stock}
                    if followed_pt is not None else None)
        if not collected:
            _stamp()
            return {"ok": False, "watch_id": watch.id, "alert": None,
                    "points": 0, "observed_series": [],
                    "skipped_observations": skipped,
                    "fetch_error": "no usable price observed for "
                    "this product on this marketplace"}
        if self._port is not None:
            _stamp()
            for point in collected:
                self._record_point(watch.id, point)
        elif collected or followed is not None:
            # One transaction: points + prune + last_checked (+ seen
            # fields when the followed series was observed).
            with self._db.transaction():
                if collected:
                    self._db.executemany(
                        "INSERT INTO price_points (watch_id, ts, "
                        "series, price_minor, currency, in_stock) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        [(watch.id, pt.ts, pt.series,
                          int(pt.price_minor), pt.currency or "",
                          int(bool(pt.in_stock)))
                         for pt in collected])
                    self._db.execute(
                        "DELETE FROM price_points WHERE watch_id = ?"
                        " AND ts < ?", (watch.id, now - 120 * 86400))
                if followed is not None:
                    self._db.execute(
                        "UPDATE price_watches SET last_checked = ?, "
                        "last_minor = ?, last_currency = ?, "
                        "last_in_stock = ? WHERE id = ?",
                        (now, int(followed["price_minor"]),
                         followed["currency"] or "",
                         int(bool(followed["in_stock"])), watch.id))
                else:
                    self._db.execute(
                        "UPDATE price_watches SET last_checked = ? "
                        "WHERE id = ?", (now, watch.id))
        else:
            _stamp()
        if followed is None:
            return {"ok": True, "watch_id": watch.id, "alert": None,
                    "points": points, "observed_series": observed,
                    "skipped_observations": skipped,
                    "fetch_error": f"followed series {watch.series!r} "
                    "was not observed this check — no alert evaluated"}
        current = followed["price_minor"]
        currency = followed["currency"]
        in_stock = followed["in_stock"]
        prev_minor = _clean_minor(watch.last_minor)
        prev_stock = _clean_stock(watch.last_in_stock)
        if self._port is not None:
            self._update_seen(watch, current, currency, in_stock)
        alert: PriceAlert | None = None
        if prev_minor:
            alert = self._drop_alert(watch, prev_minor, current, currency,
                                     now)
        if alert is None and prev_stock is False and in_stock:
            alert = self._stock_alert(watch, current, currency, now)
        if alert is not None and self._sender is not None:
            with contextlib.suppress(Exception):
                self._sender(alert.text)
        return {"ok": True, "watch_id": watch.id, "alert": alert,
                "points": points, "observed_series": observed,
                "skipped_observations": skipped,
                "fetch_error": ""}

    def _drop_alert(self, watch: PriceWatch, prev_minor: int,
                    current_minor: int, currency: str, now: float
                    ) -> PriceAlert | None:
        prev_minor = _clean_minor(prev_minor)
        current_minor = _clean_minor(current_minor)
        if not prev_minor or not current_minor \
                or current_minor >= prev_minor:
            return None
        drop_pct = (prev_minor - current_minor) / prev_minor * 100
        alerted = _clean_minor(watch.alerted_minor)
        new_low = not alerted or current_minor < alerted
        threshold = _clean_float(watch.threshold_pct, 10.0)
        if not 0 <= threshold <= 100:
            threshold = 10.0
        threshold_ok = drop_pct >= threshold
        target = _clean_minor(watch.target_minor)
        target_crossed = (bool(target)
                          and current_minor <= target
                          and prev_minor > target)
        target_ok = not target or current_minor <= target
        if not ((threshold_ok or target_crossed) and new_low
                and target_ok):
            return None
        # New lows are the alert currency (one alert per drop level);
        # a second tick at the same level stays silent.
        alert = PriceAlert(
            watch_id=watch.id, product_ref=watch.product_ref,
            marketplace=watch.marketplace, series=watch.series,
            previous_minor=prev_minor, current_minor=current_minor,
            currency=currency or watch.currency,
            kind="drop", target_minor=target)
        if self._port is not None:
            self._port.tables["price_watches"].update(
                watch.id, {"alerted_minor": current_minor})
        else:
            self._db.execute(
                "UPDATE price_watches SET alerted_minor = ? WHERE id = ?",
                (current_minor, watch.id))
        self._log_alert(watch.id, "drop", current_minor, now)
        return alert

    def _stock_alert(self, watch: PriceWatch, current_minor: int,
                     currency: str, now: float) -> PriceAlert | None:
        if self._recent_alert(watch.id, "stock", now, watch.cooldown_h):
            return None
        alert = PriceAlert(
            watch_id=watch.id, product_ref=watch.product_ref,
            marketplace=watch.marketplace, series=watch.series,
            previous_minor=_clean_minor(watch.last_minor)
            or current_minor,
            current_minor=current_minor, currency=currency,
            kind="stock",
            target_minor=_clean_minor(watch.target_minor))
        self._log_alert(watch.id, "stock", current_minor, now)
        return alert

    def check_all(
        self,
        fetcher: Callable[[str, str], list[dict[str, Any]] | None] | None = None,
        *, workers: int = 8,
    ) -> list[dict[str, Any]]:
        """Check every watch in parallel lanes (wave 9).

        Fetches are network round-trips; serial checking queued every
        watch behind the slowest marketplace.  The store rides the
        thread-safe storage Database / seam locks, results keep watch
        order, one bad watch never kills the beat, and every outcome
        teaches the commerce department (no price source wired =
        denied access path, never department failure)."""
        if isinstance(workers, bool) \
                or not isinstance(workers, int) or workers < 1:
            raise ValueError("workers must be an integer >= 1")
        if fetcher is not None and not callable(fetcher):
            raise ValueError("fetcher must be callable")
        watches = self.list_watches()
        if not watches:
            return []

        def one(w: PriceWatch) -> dict[str, Any]:
            try:
                return self.check(w, fetcher)
            except Exception as exc:  # noqa: BLE001
                _log.debug("price watch check failed", exc_info=True)
                return {"ok": False, "watch_id": w.id,
                        "alert": None, "points": 0,
                        "observed_series": [],
                        "skipped_observations": 0,
                        "fetch_error": f"check failed: {exc}"}

        if len(watches) == 1 or workers <= 1:
            results = [one(w) for w in watches]
        else:
            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=min(workers, len(watches)),
                    thread_name_prefix="nm-price-history", work_kind="io") as pool:
                results = list(pool.map(one, watches))
        try:
            from .department import record_commerce_outcome
            for r in results:
                if r.get("ok"):
                    record_commerce_outcome("price_history_check", True)
                elif "no price source" in str(r.get("fetch_error")):
                    record_commerce_outcome(
                        "price_history_check", False, status="denied",
                        detail=str(r.get("fetch_error")))
                else:
                    record_commerce_outcome(
                        "price_history_check", False,
                        detail=str(r.get("fetch_error")))
        except Exception:  # noqa: BLE001
            _log.debug("price history learning failed", exc_info=True)
        return results


def check_all(store: PriceHistoryStore | None = None, **kwargs: Any
              ) -> list[dict[str, Any]]:
    """Host entry point: run every active watch once."""
    if store is not None and not isinstance(store, PriceHistoryStore):
        raise ValueError("store must be a PriceHistoryStore")
    unknown = set(kwargs) - {"fetcher", "workers"}
    if unknown:
        raise ValueError(f"unknown check_all options {sorted(unknown)}")
    s = store or PriceHistoryStore()
    return s.check_all(kwargs.get("fetcher"),
                       workers=kwargs.get("workers", 8))


def run_price_history_tick_once(
        *, context: Any = None, notifier: Any = None,
        fetcher: Callable[[str, str], list[dict[str, Any]] | None] | None = None,
        now: float | None = None,
        home: Any = None) -> dict[str, Any]:
    """One price-history tick: check every active watch, publish
    what fired. Never raises. A quiet tick (no watches) makes no
    network call at all — the fetcher is only built when a watch
    exists.
    """
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or not math.isfinite(float(now))
                            or float(now) <= 0):
        return {"ok": False, "checked": 0, "alerts": 0,
                "ran_at": 0.0,
                "error": "tick failed: now must be a positive epoch"}
    if fetcher is not None and not callable(fetcher):
        return {"ok": False, "checked": 0, "alerts": 0,
                "ran_at": 0.0,
                "error": "tick failed: fetcher must be callable"}
    now_f = float(now if now is not None else time.time())
    try:
        home_path = _resolve_home(home, context)
        store = PriceHistoryStore(
            _db_path_for(home_path), fetcher=fetcher,
            now=lambda: now_f)
        results = store.check_all(fetcher)
    except Exception as exc:  # noqa: BLE001 - tick must never raise
        return {"ok": False, "checked": 0, "alerts": 0,
                "ran_at": now_f, "error": f"tick failed: {exc}"}
    fired = 0
    for result in results:
        alert = result.get("alert")
        if alert is None:
            continue
        fired += 1
        if notifier is None:
            continue
        with contextlib.suppress(Exception):
            notifier.publish(
                "price_history",
                title="price alert: "
                + _clean_str(getattr(alert, "product_ref", "")),
                body=_clean_str(getattr(alert, "text", "")))
    return {"ok": True, "checked": len(results), "alerts": fired,
            "ran_at": now_f, "error": ""}


def _resolve_home(home: Any, context: Any) -> str:
    """Home seam: explicit str/Path home, else the context
    settings home/home_path, else NM_HOME at call time. Garbage
    types (42, objects) never become a relative directory named
    after their repr (wave 186)."""
    from pathlib import Path as _Path
    for candidate in (home,):
        if isinstance(candidate, (str, _Path)) \
                and str(candidate).strip():
            return str(candidate).strip()
    settings = getattr(context, "settings", None) if context else None
    for candidate in (getattr(settings, "home", None),
                      getattr(settings, "home_path", None)):
        if isinstance(candidate, (str, _Path)) \
                and str(candidate).strip():
            return str(candidate).strip()
    return str(nm_home())


def _db_path_for(home: str) -> str:
    import os
    from pathlib import Path as _Path
    if not isinstance(home, (str, _Path)) or not str(home).strip():
        raise ValueError("home must be a string")
    return os.path.join(os.path.expanduser(str(home).strip()),
                        "commerce", "price_history.db")


def _store_present(home: str) -> bool:
    """True when a price-history store already exists for ``home``
    (its DB file, or a resolved document-store backend) — reads
    on a fresh home answer empty without creating anything."""
    import os
    try:
        if os.path.isfile(_db_path_for(home)):
            return True
    except (ValueError, OSError):
        return False
    try:
        from ..storage.docstore import ambient_document_store
        return ambient_document_store() is not None
    except Exception:  # noqa: BLE001 - presence check never raises
        _log.debug("price history ambient check failed",
                   exc_info=True)
        return False

def ensure_price_history_job(scheduler: Any, *,
                             spec: str = PRICE_HISTORY_SPEC
                             ) -> Any | None:
    """Register the daily price-history job; idempotent by name.

    A job with the same name but a stale spec is replaced; a job
    that already matches is returned untouched. Best-effort — a
    scheduler that cannot store the job returns None rather than
    raising.
    """
    if scheduler is None or not isinstance(spec, str) \
            or not spec.strip():
        return None
    try:
        return ensure_job(scheduler,
            PRICE_HISTORY_JOB, spec, "tool",
            {"tool": "__price_history_tick__", "args": {}}, routine=True)
    except Exception:  # noqa: BLE001 - job registration is best effort
        _log.debug("price history job not registered", exc_info=True)
        return None
