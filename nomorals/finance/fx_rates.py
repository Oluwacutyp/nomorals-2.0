"""Free, keyless FX rates for the /fx converter (and the brain tool).

One rate source for the whole system — the chat command
(:func:`nomorals.finance.commands.control_fx`), the ``currency_convert``
brain tool and ``nm fx`` all convert through here, never through a
parallel fetcher.

Endpoint order (all free, no key — verified live 2026-12-12, see
``docs/FX_CONVERT.md``):

1. Primary — ``https://open.er-api.com/v6/latest/{BASE}`` (166
   currencies incl. NGN; self-describing update times; the terms ask
   for an attribution link — the docs carry it).
2. Fallback 1 — ``https://api.exchangerate-api.com/v4/latest/{BASE}``
   (same provider/data on an older path).
3. Fallback 2 — fawazahmed0 via jsDelivr
   (``https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{base}.json``,
   mirror ``https://latest.currency-api.pages.dev/v1/currencies/{base}.json``;
   339 currencies incl. crypto, lowercase keys, usually a day behind).
4. Fallback 3 — ``https://api.exchangerate.fun/latest?base={BASE}``
   (172 currencies).

Deliberately NOT used: Frankfurter/ECB (no NGN — Frankfurter v1 is
ECB-only ~30 currencies, v2's tested path 404s) and every keyed
provider.

Rules:

* Fetch once per base currency and convert as
  ``amount * rate[to]`` from that single table — never one HTTP call
  per pair. (Cross rates between two non-base currencies go through
  the ``from`` currency's own table, so the same rule holds.)
* Cache up to 24 h — honoring er-api's ``time_next_update_utc`` when
  present. The cache lives in memory and on disk
  (``fx_cache.json`` in the finance dir), so a restart does not lose
  the last-known rates.
* On total failure of all endpoints, fail soft: serve the last cached
  rate, stamped with its date and labelled approximate — never error
  without a cached answer when one exists. With no cache at all, say
  honestly that rates are unavailable.
* Every answer carries its source + rate date, e.g.
  ``1 USD = ₦1,384.44 · ExchangeRate-API, 12 Dec 2026``. Answers
  served from a stale cache, or from a fallback endpoint whose data
  is a day old, are labelled approximate.
* Crypto codes (BTC etc.) only exist in the fawazahmed0 table — the
  chain falls through to it automatically and the answer names that
  source.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

#: Attribution the open.er-api terms require (docs carry the link too).
ER_API_ATTRIBUTION = "https://www.exchangerate-api.com"

#: 24 h ceiling when no next-update is given. The live value is
#: env-driven (``NM_FINANCE_FX_CACHE_TTL_S``, 0 = cache forever).
CACHE_TTL_S = 24 * 3600


def _fx_cache_ttl_s() -> float:
    """Effective FX cache TTL (``NM_FINANCE_FX_CACHE_TTL_S``; 0 = forever)."""
    from .limits import fx_cache_ttl_s

    return fx_cache_ttl_s()
HTTP_TIMEOUT_S = 8.0

#: Major fiat codes shown by ``/fx list`` when no rate table has ever
#: been fetched (the full list comes from the live table instead).
COMMON_CURRENCIES = [
    "USD", "EUR", "GBP", "NGN", "JPY", "CHF", "CAD", "AUD", "NZD",
    "CNY", "INR", "ZAR", "KES", "GHS", "XOF", "XAF", "EGP", "MAD",
    "AED", "SAR", "TRY", "RUB", "BRL", "MXN", "KRW", "SGD", "HKD",
    "SEK", "NOK", "DKK", "PLN", "CZK", "ILS", "THB", "IDR", "PHP",
    "VND", "PKR", "BDT", "BTC", "ETH",
]

#: Currency symbols for display (fiat first; unknown codes print bare).
CURRENCY_SYMBOLS = {
    "NGN": "₦", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥",
    "CNY": "¥", "INR": "₹", "KRW": "₩", "RUB": "₽", "THB": "฿",
    "ILS": "₪", "PHP": "₱", "VND": "₫", "BRL": "R$", "ZAR": "R",
    "TRY": "₺", "PLN": "zł", "CZK": "Kč", "HKD": "HK$", "AUD": "A$",
    "CAD": "C$", "NZD": "NZ$", "SGD": "S$", "AED": "د.إ", "SAR": "﷼",
    "EGP": "E£", "KES": "KSh", "GHS": "₵", "BTC": "₿", "ETH": "Ξ",
}

_AMOUNT_SUFFIXES = {"k": 1_000.0, "m": 1_000_000.0, "b": 1_000_000_000.0}

#: Well-known codes longer than the ISO 3 letters (mostly crypto).
#: A 3-letter code is always accepted at parse time — an unknown one
#: fails honestly at conversion ("no rate for …"). Longer tokens are
#: only codes when they are on this list, so free text like
#: "hello world" is usage, not a conversion request.
KNOWN_LONG_CODES = {
    "DOGE", "USDT", "USDC", "XRP", "SOL", "ADA", "BNB", "LTC", "DOT",
    "DAI", "TRX", "SHIB", "WBTC", "AVAX", "LINK", "ATOM", "XMR",
    "NEAR", "MATIC", "PEPE",
}


def _valid_code(code: str) -> bool:
    return len(code) == 3 or code.upper() in KNOWN_LONG_CODES

_RE_AMOUNT = re.compile(
    r"^(?P<num>\d+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?)"
    r"(?P<suffix>[kKmMbB])?$")
_RE_FX_CONVERT = re.compile(
    r"^\s*(?P<amount>\S+)\s+(?P<from>[A-Za-z]{2,6})\s+"
    r"(?:(?:to|in|=>|->)\s+)?(?P<to>[A-Za-z]{2,6})\s*$")
_RE_FX_RATE = re.compile(
    r"^\s*(?P<from>[A-Za-z]{2,6})\s+(?:(?:to|in|=>|->)\s+)?"
    r"(?P<to>[A-Za-z]{2,6})\s*$")


class FxUnavailable(Exception):
    """No endpoint answered and no cached rate exists for the pair."""


@dataclass
class RatesTable:
    """One base currency's rate table from one endpoint."""

    base: str
    rates: dict[str, float]  # UPPER code -> units of that currency per 1 base
    source: str              # display name, e.g. "ExchangeRate-API"
    rate_date: str = ""      # display date, e.g. "12 Dec 2026"
    next_update: float | None = None  # epoch seconds, when known
    fetched_at: float = field(default_factory=time.time)

    def fresh(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        if self.next_update is not None:
            return now < self.next_update
        ttl = _fx_cache_ttl_s()
        return ttl == 0 or (now - self.fetched_at) < ttl

    def to_dict(self) -> dict[str, Any]:
        return {"base": self.base, "rates": self.rates,
                "source": self.source, "rate_date": self.rate_date,
                "next_update": self.next_update,
                "fetched_at": self.fetched_at}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RatesTable":
        return cls(base=str(data["base"]).upper(),
                   rates={str(k).upper(): float(v)
                          for k, v in data.get("rates", {}).items()},
                   source=str(data.get("source", "")),
                   rate_date=str(data.get("rate_date", "")),
                   next_update=data.get("next_update"),
                   fetched_at=float(data.get("fetched_at", 0.0)))


@dataclass
class Conversion:
    """One answered conversion (or rate-only lookup)."""

    amount: float
    from_code: str
    to_code: str
    result: float
    rate: float            # units of to_code per 1 from_code
    source: str
    rate_date: str = ""
    approximate: bool = False  # stale cache, or a day-old fallback table
    cached: bool = False       # served from cache, not a fresh fetch
    cached_date: str = ""      # rate date of the cached table, when cached

    @property
    def inverse(self) -> float:
        return 1.0 / self.rate if self.rate else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"amount": self.amount, "from": self.from_code,
                "to": self.to_code, "result": self.result,
                "rate": self.rate, "inverse_rate": self.inverse,
                "source": self.source, "rate_date": self.rate_date,
                "approximate": self.approximate, "cached": self.cached,
                "cached_date": self.cached_date,
                "text": render_conversion(self)}


# ── date helpers ─────────────────────────────────────────────────────

def _fmt_date(value: str | float | None) -> str:
    """'2026-12-12' / epoch / er-api UTC string -> '12 Dec 2026'."""
    if value is None or value == "":
        return ""
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
        else:
            text = str(value).strip()
            for fmt in ("%Y-%m-%d", "%a, %d %b %Y %H:%M:%S %z",
                        "%a, %d %b %Y %H:%M:%S +0000"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                return text  # unparseable — show it raw, never blank it
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%d %b %Y")
    except (ValueError, OverflowError, OSError):
        return str(value)


def _rate_date_is_old(rate_date: str) -> bool:
    """True when a '12 Dec 2026' rate date is before today (UTC) —
    a day-old fallback table is approximate; a same-day one is not."""
    if not rate_date:
        return False
    try:
        day = datetime.strptime(rate_date, "%d %b %Y").date()
    except ValueError:
        return False
    return day < datetime.now(timezone.utc).date()


def _parse_epoch(value: str | float | None) -> float | None:
    """er-api 'Sat, 12 Dec 2026 00:02:32 +0000' -> epoch seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        dt = datetime.strptime(str(value).strip(),
                               "%a, %d %b %Y %H:%M:%S %z")
        return dt.timestamp()
    except ValueError:
        return None


# ── endpoint fetchers (each returns a RatesTable or raises) ──────────

def _http_json(url: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_er_api(base: str, timeout: float) -> RatesTable:
    payload = _http_json(f"https://open.er-api.com/v6/latest/{base}", timeout)
    if payload.get("result") != "success":
        raise ValueError(f"er-api result={payload.get('result')!r}")
    rates = {str(k).upper(): float(v)
             for k, v in payload["rates"].items() if float(v) > 0}
    return RatesTable(base=base, rates=rates, source="ExchangeRate-API",
                      rate_date=_fmt_date(payload.get("time_last_update_utc")),
                      next_update=_parse_epoch(
                          payload.get("time_next_update_utc")))


def _fetch_v4(base: str, timeout: float) -> RatesTable:
    payload = _http_json(
        f"https://api.exchangerate-api.com/v4/latest/{base}", timeout)
    rates = {str(k).upper(): float(v)
             for k, v in payload["rates"].items() if float(v) > 0}
    return RatesTable(base=base, rates=rates, source="ExchangeRate-API (v4)",
                      rate_date=_fmt_date(payload.get("date")))


def _fetch_fawaz(base: str, timeout: float) -> RatesTable:
    low = base.lower()
    urls = (
        f"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest"
        f"/v1/currencies/{low}.json",
        f"https://latest.currency-api.pages.dev/v1/currencies/{low}.json",
    )
    last_exc: Exception | None = None
    for url in urls:
        try:
            payload = _http_json(url, timeout)
            rates = {str(k).upper(): float(v)
                     for k, v in payload[low].items() if float(v) > 0}
            return RatesTable(base=base, rates=rates,
                              source="fawazahmed0 currency-api",
                              rate_date=_fmt_date(payload.get("date")))
        except Exception as exc:  # noqa: BLE001 - try the mirror next
            last_exc = exc
    raise ValueError(f"fawazahmed0 failed: {last_exc}")


def _fetch_fun(base: str, timeout: float) -> RatesTable:
    payload = _http_json(
        f"https://api.exchangerate.fun/latest?base={base}", timeout)
    rates = {str(k).upper(): float(v)
             for k, v in payload["rates"].items() if float(v) > 0}
    return RatesTable(base=base, rates=rates,
                      source="exchangerate.fun",
                      rate_date=_fmt_date(payload.get("timestamp")))


#: The fallback order. Each entry is (display-order, fetcher).
_ENDPOINTS = (_fetch_er_api, _fetch_v4, _fetch_fawaz, _fetch_fun)


# ── parsing / formatting ─────────────────────────────────────────────

def parse_amount(text: str) -> float | None:
    """'100' | '1,000' | '5k' | '3.2m' | '2b' -> float, else None."""
    m = _RE_AMOUNT.match((text or "").strip())
    if not m:
        return None
    try:
        value = float(m.group("num").replace(",", ""))
    except ValueError:
        return None
    suffix = (m.group("suffix") or "").lower()
    if suffix:
        value *= _AMOUNT_SUFFIXES[suffix]
    return value if value > 0 else None


def parse_fx_tail(tail: str) -> dict[str, Any] | None:
    """Parse an /fx tail into a request dict, or None when unparsable.

    Returns {"amount": float|None, "from": str, "to": str} — amount None
    means a rate-only lookup — or {"list": True} for ``/fx list``.
    """
    tail = (tail or "").strip()
    if not tail:
        return None
    if tail.lower() in ("list", "currencies", "codes"):
        return {"list": True}
    m = _RE_FX_CONVERT.match(tail)
    if m:
        amount = parse_amount(m.group("amount"))
        if amount is None:
            return None
        from_code, to_code = m.group("from").upper(), m.group("to").upper()
        if not (_valid_code(from_code) and _valid_code(to_code)):
            return None
        return {"amount": amount, "from": from_code, "to": to_code}
    m = _RE_FX_RATE.match(tail)
    if m:
        from_code, to_code = m.group("from").upper(), m.group("to").upper()
        if not (_valid_code(from_code) and _valid_code(to_code)):
            return None
        return {"amount": None, "from": from_code, "to": to_code}
    return None


def format_money(amount: float, code: str) -> str:
    """'₦138,444' / '$100' / '₿0.00234' — symbol + grouped digits."""
    symbol = CURRENCY_SYMBOLS.get(code.upper(), "")
    if abs(amount) >= 1:
        text = f"{amount:,.2f}".rstrip("0").rstrip(".")
    elif amount == 0:
        text = "0"
    else:
        text = f"{amount:.8f}".rstrip("0").rstrip(".")
    return f"{symbol}{text}" if symbol else f"{text} {code.upper()}"


def render_conversion(conv: Conversion) -> str:
    """One plain-text answer (WhatsApp-safe: no HTML, no markdown)."""
    if conv.amount and conv.amount != 1:
        head = (f"{format_money(conv.amount, conv.from_code)} = "
                f"{format_money(conv.result, conv.to_code)}")
    else:
        head = (f"1 {conv.from_code} = "
                f"{format_money(conv.rate, conv.to_code)}")
    lines = [head,
             f"1 {conv.from_code} = {format_money(conv.rate, conv.to_code)}"
             f"  ·  1 {conv.to_code} = "
             f"{format_money(conv.inverse, conv.from_code)}"]
    tag = f"· {conv.source}"
    if conv.rate_date:
        tag += f", {conv.rate_date}"
    if conv.approximate and conv.cached:
        stamp = conv.cached_date or conv.rate_date
        lines.append(f"approximate — last known rate"
                     f"{f' ({stamp})' if stamp else ''}; "
                     f"live rates unavailable {tag}")
    elif conv.approximate:
        lines.append(f"approximate — source data is a day old {tag}")
    else:
        lines.append(tag)
    return "\n".join(lines)


FX_USAGE = ("usage: /fx <amount> <FROM> [to] <TO>  ·  /fx <FROM> <TO> "
            "(rate only)  ·  /fx list\n"
            "e.g. /fx 100 USD to NGN  ·  /fx 250 EUR GBP  ·  /fx USD NGN\n"
            "amounts take k/m/b suffixes: /fx 5k USD to NGN")


# ── the rate source ──────────────────────────────────────────────────

def default_cache_path() -> Path:
    """Disk cache home — the same ``~/.nomorals/finance`` the other
    finance stores default to when no settings home is given."""
    return Path.home() / ".nomorals" / "finance" / "fx_cache.json"


class FxRates:
    """Cached, fallback-ordered FX tables with soft failure."""

    def __init__(self, cache_path: Path | None = None,
                 timeout: float = HTTP_TIMEOUT_S,
                 fetcher: Any = None) -> None:
        self.cache_path = cache_path if cache_path is not None \
            else default_cache_path()
        self.timeout = timeout
        self._fetch_one = fetcher  # tests inject a fake endpoint chain
        self._memory: dict[str, RatesTable] = {}
        self._disk_loaded = False
        # Parallel convert_many / hedged fetches share this source:
        # cache load/save/mutation is lock-guarded, fetching is not
        # (no serial queue behind one slow endpoint).
        self._cache_lock = threading.RLock()

    # -- cache ------------------------------------------------------

    def _load_disk(self) -> None:
        with self._cache_lock:
            self._load_disk_locked()

    def _load_disk_locked(self) -> None:
        if self._disk_loaded:
            return
        self._disk_loaded = True
        try:
            if self.cache_path and self.cache_path.is_file():
                data = json.loads(self.cache_path.read_text("utf-8"))
                for base, raw in data.get("tables", {}).items():
                    try:
                        self._memory[str(base).upper()] = \
                            RatesTable.from_dict(raw)
                    except (KeyError, TypeError, ValueError):
                        continue
        except Exception as exc:  # noqa: BLE001 - a bad cache never blocks
            _log.debug("fx cache load failed: %s", exc)

    def _save_disk(self) -> None:
        if not self.cache_path:
            return
        with self._cache_lock:
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                payload = {"tables": {b: t.to_dict()
                                      for b, t in self._memory.items()}}
                # Atomic unique-tmp replace: parallel savers never
                # interleave a torn cache file.
                tmp = self.cache_path.with_name(
                    f".{self.cache_path.name}.tmp-{os.getpid()}-"
                    f"{threading.get_ident()}")
                tmp.write_text(json.dumps(payload), encoding="utf-8")
                tmp.replace(self.cache_path)
            except Exception as exc:  # noqa: BLE001 - best-effort
                _log.debug("fx cache save failed: %s", exc)

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._memory.clear()
            self._disk_loaded = True

    # -- fetching ---------------------------------------------------

    def _fetch_table(self, base: str, target: str | None = None
                     ) -> RatesTable:
        """Fastest endpoint whose table holds ``target`` (or any table
        when ``target`` is None); a table that fetched fine but lacks
        the target — er-api has no BTC — does not stop the chain, it
        just becomes the candidate returned when no endpoint holds the
        target at all. Raises FxUnavailable when nothing answers."""
        if self._fetch_one is not None:
            return self._fetch_one(base)
        # Hedged racing (wave 11B): the serial fallback chain made
        # a slow primary (8 s timeout) queue every conversion
        # behind it before fallback 1 even started.  Now the next
        # endpoint starts after a hedge delay
        # (NM_FINANCE_FX_HEDGE_MS, default 350; 0 = race all at
        # once, huge = effectively serial — owner's call) or
        # immediately when the previous one fails / lacks target.
        # First table holding the target wins; semantics otherwise
        # identical (candidate lacking target, honest failure).
        try:
            hedge_s = max(0.0, float(
                os.environ.get("NM_FINANCE_FX_HEDGE_MS") or 350)) / 1000.0
        except ValueError:
            hedge_s = 0.35
        from concurrent.futures import FIRST_COMPLETED, wait

        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        candidate: RatesTable | None = None
        candidate_idx = len(_ENDPOINTS)
        last_exc: Exception | None = None
        pool = ThreadPoolExecutor(max_workers=len(_ENDPOINTS),
                                  thread_name_prefix="nm-fx", work_kind="io")
        try:
            pending: dict[Any, int] = {}
            next_idx = 0

            def launch() -> None:
                nonlocal next_idx
                if next_idx < len(_ENDPOINTS):
                    fetch = _ENDPOINTS[next_idx]
                    pending[pool.submit(fetch, base, self.timeout)] = \
                        next_idx
                    next_idx += 1

            launch()
            while pending:
                done, _ = wait(pending, timeout=hedge_s,
                               return_when=FIRST_COMPLETED)
                if not done:
                    launch()  # hedge: primary is slow, race the next
                    continue
                for fut in done:
                    idx = pending.pop(fut)
                    try:
                        table = fut.result()
                    except (urllib.error.URLError,
                            urllib.error.HTTPError, ValueError,
                            KeyError, TypeError, OSError) as exc:
                        last_exc = exc
                        _log.debug("fx endpoint %s failed for %s: %s",
                                   getattr(_ENDPOINTS[idx], "__name__",
                                           _ENDPOINTS[idx]), base, exc)
                        launch()
                        continue
                    if target is None or target in table.rates:
                        return table
                    if idx < candidate_idx:
                        candidate, candidate_idx = table, idx
                    launch()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if candidate is not None:
            return candidate
        raise FxUnavailable(
            f"all FX endpoints failed for {base}: {last_exc}")

    def rates_for(self, base: str, target: str | None = None
                  ) -> tuple[RatesTable, bool]:
        """(table, from_cache) for ``base``; ``target`` narrows the hit.

        Fresh cache wins; otherwise endpoints are tried in order until
        one returns a table holding ``target``. On total failure the
        last cached table is served stale (``from_cache=True``); with
        no cache at all, FxUnavailable.
        """
        base = base.upper()
        target = target.upper() if target else None
        self._load_disk()
        cached = self._memory.get(base)
        if cached is not None and cached.fresh() and (
                target is None or target in cached.rates):
            return cached, False
        try:
            table = self._fetch_table(base, target)
        except FxUnavailable:
            table = None
        except Exception as exc:  # noqa: BLE001 - a fake fetcher may raise
            _log.debug("fx fetch failed for %s: %s", base, exc)
            table = None
        if table is not None and (
                target is None or target in table.rates):
            with self._cache_lock:
                self._memory[base] = table
            self._save_disk()
            return table, False
        if cached is not None and (
                target is None or target in cached.rates):
            _log.warning("fx live fetch failed for %s; serving cached "
                         "rate dated %s", base, cached.rate_date)
            return cached, True
        if table is not None:
            # A table exists for the base but not the target: the pair
            # is genuinely unsupported, not a network failure.
            raise FxUnavailable(
                f"no rate for {base} -> {target}: {target} is not "
                f"listed by the rate sources")
        raise FxUnavailable(
            f"exchange rates unavailable for {base} right now — "
            f"all endpoints failed and no cached rate exists")

    # -- conversion ---------------------------------------------------

    def convert(self, amount: float, from_code: str, to_code: str
                ) -> Conversion:
        from_code, to_code = from_code.upper(), to_code.upper()
        if from_code == to_code:
            return Conversion(amount=amount, from_code=from_code,
                              to_code=to_code, result=amount, rate=1.0,
                              source="identity", rate_date="")
        table, from_cache = self.rates_for(from_code, target=to_code)
        rate = table.rates[to_code]
        approx = from_cache or _rate_date_is_old(table.rate_date)
        return Conversion(amount=amount, from_code=from_code,
                          to_code=to_code, result=amount * rate, rate=rate,
                          source=table.source, rate_date=table.rate_date,
                          approximate=approx, cached=from_cache,
                          cached_date=table.rate_date if from_cache else "")

    def rate(self, from_code: str, to_code: str) -> Conversion:
        return self.convert(1.0, from_code, to_code)

    def convert_many(self, requests, *, workers: int | None = None,
                     owner: bool = False) -> list:
        """Convert many (amount, from, to) in parallel lanes.

        Distinct bases fetch concurrently (same base shares the
        cache); order preserved; one bad pair yields
        ``{"ok": False, "error": ...}`` in its slot, never sinks
        the batch.  ``workers``/``NM_FINANCE_WORKERS`` size lanes,
        ``0`` = unlimited; ``owner=True`` rides the reserved lane.
        """
        seq = [tuple(r) for r in requests]
        if not seq:
            return []
        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
        _ex = PriorityLaneExecutor(workers=(len(seq) if workers == 0 else workers or 8), interactive_reserve=1, work_kind="unknown")
        try:
            _futs = [_ex.submit((lambda r=r: self.convert(float(r[0]), str(r[1]), str(r[2]))),
                                priority=INTERACTIVE if owner else STANDARD,
                                key=f"fx:{str(r[1]).upper()}") for r in seq]
            out=[]
            for _f in _futs:
                try:
                    out.append(_f.result())
                except Exception as _e:
                    out.append({"ok": False, "error": str(_e)})
            return out
        finally:
            _ex.shutdown(wait=False)

    def list_currencies(self) -> list[str]:
        """Known codes: the freshest fetched table; when nothing has
        ever been fetched, one live USD fetch (then cached); when
        that fails too, the common set — never an error."""
        self._load_disk()
        best: RatesTable | None = None
        for table in self._memory.values():
            if best is None or table.fetched_at > best.fetched_at:
                best = table
        if best is not None and best.rates:
            return sorted(best.rates)
        try:
            table, _ = self.rates_for("USD")
            if table.rates:
                return sorted(table.rates)
        except FxUnavailable:
            pass
        return sorted(COMMON_CURRENCIES)


#: Process-wide default source (disk cache under ~/.nomorals/finance).
_default: FxRates | None = None


def default_source(cache_path: Path | None = None) -> FxRates:
    global _default
    if _default is None or cache_path is not None:
        _default = FxRates(cache_path=cache_path)
    return _default


def convert_amount(amount: float, from_code: str, to_code: str,
                   source: FxRates | None = None) -> Conversion:
    return (source or default_source()).convert(amount, from_code, to_code)


def get_rate(from_code: str, to_code: str,
             source: FxRates | None = None) -> Conversion:
    return (source or default_source()).rate(from_code, to_code)


def list_currencies(source: FxRates | None = None) -> list[str]:
    return (source or default_source()).list_currencies()


__all__ = [
    'ER_API_ATTRIBUTION',
    'CACHE_TTL_S',
    'HTTP_TIMEOUT_S',
    'COMMON_CURRENCIES',
    'CURRENCY_SYMBOLS',
    'KNOWN_LONG_CODES',
    'FxUnavailable',
    'RatesTable',
    'Conversion',
    'parse_amount',
    'parse_fx_tail',
    'format_money',
    'render_conversion',
    'FX_USAGE',
    'default_cache_path',
    'FxRates',
    'default_source',
    'convert_amount',
    'get_rate',
    'list_currencies',
]
