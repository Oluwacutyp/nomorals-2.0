"""Wave 29 markets department: cycles, news, portfolio, Rich List /
Kingmakers, election hooks, buttons.  Standalone + composable.

The wave-26 engine has hourly seeded prices for six assets.  This
department is the complete market system beside it (the integrator
wires it into commands/menus; nothing here edits the engine):

* **Universe** — stocks, crypto, forex *and indices* (a tradable
  basket whose return is the weighted return of its constituents,
  so an index can never drift away from the market it measures).
  The six wave-26 asset ids keep their meaning; new ids extend.
* **Cycles** — every market class lives in a regime
  (``euphoria|bull|sideways|bear|crash``) with a seeded Markov
  transition per hour, regime drift/volatility, correlated market
  factor + idiosyncratic asset noise.  Same tenant + same seed +
  same clock = same prices on every surface, forever replayable.
* **Generated news** — regime flips, daily briefings and shock
  moves generate seeded headlines whose sentiment *actually bends*
  drift for the next day (decaying impact), novelty-deduped.  A
  brain generator may be injected; its output is validated and
  clamped, seeded generation is the floor, never a dependency.
* **Trading** — bid/ask spread, size slippage, fees, fractional
  units, limit + stop orders with escrow/reservation, dividends /
  carry / staking yield paid exactly once per day, portfolio with
  realised + unrealised PnL, allocation and concentration.
* **Rich List + Kingmakers** — published net-worth editions (cash +
  bank + portfolio + property - debt, tier, movement, main
  source) and a separate influence list (wealth percentile +
  candidate backing + endorsements + trading volume), because the
  richest member and the member who makes presidents are rarely
  the same person.
* **Election hooks** — election/referendum/tax events shock
  regimes, generate news, accept candidate backing (kingmaker
  fuel) and emit a betting-book spec the casino department opens
  verbatim.  Registered callbacks fire exactly once per op.
* **Multi-tenant, exactly-once, buttons** — state is per tenant,
  every mutation carries ``op_id`` and replays its receipt on
  redelivery, money legs carry derived op ids into an optional
  external ledger (the canonical economy), and button menus are
  tenant/member-bound, expiring, single-use for mutating actions,
  rendered for WhatsApp + Telegram + numbered text from one model.

Money is integer sparks.  Internal cash accounts make the module
operable standalone (proven in tests); pass ``ledger=`` /
``balance_fn=`` to settle against the canonical economy instead —
then internal funding is refused so there is never a second money
supply.  A failed external credit is queued as a pending payout
and retryable exactly-once; it is never silently dropped.
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import threading
import time
from typing import Any, Callable

__all__ = [
    "ASSET_UNIVERSE", "MARKET_CLASSES", "REGIMES", "MarketEngine",
    "MarketError", "asset_ids", "theoretical_spread",
]

HOUR = 3600
DAY = 86400
_MAX_STEPS = 24 * 30          # one month of hourly catch-up per call
_RECEIPT_CAP = 2000
_AUDIT_CAP = 500
_NEWS_CAP = 200
_HISTORY_CAP = 24 * 14


class MarketError(RuntimeError):
    """Malformed market call (bad tenant/member/amount shape)."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason, self.extra = reason, extra


# ── universe ─────────────────────────────────────────────────────────
# yield_pct: annual % paid daily to holders (dividend / carry /
# staking / index-fund distribution).  Wave-26 ids first, unchanged.
ASSET_UNIVERSE: tuple[dict[str, Any], ...] = (
    {"id": "DVN", "name": "Devon Coin", "market": "crypto",
     "base_price": 120.0, "volatility": 0.09, "yield_pct": 4.0},
    {"id": "ORB", "name": "Orbit Token", "market": "crypto",
     "base_price": 45.0, "volatility": 0.14, "yield_pct": 6.0},
    {"id": "LUMN", "name": "Lumen Chain", "market": "crypto",
     "base_price": 18.0, "volatility": 0.18, "yield_pct": 8.0},
    {"id": "USDX", "name": "Dollar Index", "market": "forex",
     "base_price": 100.0, "volatility": 0.015, "yield_pct": 2.0},
    {"id": "EURX", "name": "Euro Index", "market": "forex",
     "base_price": 108.0, "volatility": 0.015, "yield_pct": 1.5},
    {"id": "GBPX", "name": "Sterling Index", "market": "forex",
     "base_price": 127.0, "volatility": 0.017, "yield_pct": 2.5},
    {"id": "JPYX", "name": "Yen Index", "market": "forex",
     "base_price": 66.0, "volatility": 0.016, "yield_pct": 0.5},
    {"id": "ACME", "name": "Acme Industries", "market": "stocks",
     "base_price": 260.0, "volatility": 0.035, "yield_pct": 3.0},
    {"id": "NOVA", "name": "Nova Energy", "market": "stocks",
     "base_price": 180.0, "volatility": 0.05, "yield_pct": 2.0},
    {"id": "HELX", "name": "Helix Bio", "market": "stocks",
     "base_price": 95.0, "volatility": 0.07, "yield_pct": 0.0},
    {"id": "ATLS", "name": "Atlas Logistics", "market": "stocks",
     "base_price": 140.0, "volatility": 0.04, "yield_pct": 3.5},
    {"id": "AR50", "name": "Arena 50 Index", "market": "index",
     "base_price": 1000.0, "volatility": 0.0, "yield_pct": 2.5,
     "basket": {"ACME": 0.30, "NOVA": 0.25, "ATLS": 0.25,
                "HELX": 0.20}},
    {"id": "TECH", "name": "Tech 100 Index", "market": "index",
     "base_price": 1500.0, "volatility": 0.0, "yield_pct": 1.0,
     "basket": {"HELX": 0.40, "NOVA": 0.30, "DVN": 0.30}},
    {"id": "WRLD", "name": "World Index", "market": "index",
     "base_price": 2000.0, "volatility": 0.0, "yield_pct": 2.0,
     "basket": {"ACME": 0.25, "ATLS": 0.20, "USDX": 0.20,
                "EURX": 0.15, "DVN": 0.20}},
)
_BY_ID = {a["id"]: a for a in ASSET_UNIVERSE}
MARKET_CLASSES = ("stocks", "crypto", "forex", "index")

# drift_pct_day / vol_mult per regime; stay = hourly persistence.
REGIMES: dict[str, dict[str, Any]] = {
    "euphoria": {"drift_pct_day": 2.4, "vol_mult": 1.6,
                 "stay": 0.990, "label": "Euphoria 🚀"},
    "bull": {"drift_pct_day": 0.9, "vol_mult": 1.0,
             "stay": 0.996, "label": "Bull 🐂"},
    "sideways": {"drift_pct_day": 0.0, "vol_mult": 0.7,
                 "stay": 0.994, "label": "Sideways ↔️"},
    "bear": {"drift_pct_day": -0.9, "vol_mult": 1.2,
             "stay": 0.996, "label": "Bear 🐻"},
    "crash": {"drift_pct_day": -4.5, "vol_mult": 2.6,
              "stay": 0.985, "label": "Crash 💥"},
}
# Where a regime goes when it breaks (weights).  Euphoria breaks
# down, crashes capitulate into bear/sideways — cycles, not coin
# flips.  Index regime is derived from constituents, never rolled.
_TRANSITIONS: dict[str, tuple[tuple[str, float], ...]] = {
    "euphoria": (("bull", 5), ("sideways", 2), ("bear", 2),
                 ("crash", 1)),
    "bull": (("euphoria", 2), ("sideways", 4), ("bear", 3),
             ("crash", 0.5)),
    "sideways": (("bull", 4), ("bear", 3), ("euphoria", 1),
                 ("crash", 0.5)),
    "bear": (("sideways", 4), ("bull", 3), ("crash", 1.5),
             ("euphoria", 0.5)),
    "crash": (("bear", 5), ("sideways", 3), ("bull", 2)),
}
_ROLLED_CLASSES = ("stocks", "crypto", "forex")

_NEWS: dict[str, tuple[tuple[str, str, float], ...]] = {
    # regime -> (headline, body, sentiment -1..1)
    "euphoria": (
        ("{market} mania: queues form as prices melt up",
         "FOMO is the only strategy anyone will admit to.", 0.9),
        ("Analysts raise every {market} target, again",
         "The word 'bubble' is banned from the trading floor.", 0.8),
    ),
    "bull": (
        ("{market} bulls in control as buyers step in",
         "Dips are being bought before they finish forming.", 0.6),
        ("Strong earnings season lifts {market}",
         "Guidance raised across the board.", 0.55),
    ),
    "sideways": (
        ("{market} drifts as traders wait for a catalyst",
         "Volume thins; ranges hold.", 0.0),
        ("{market} range-bound into the weekend",
         "Neither bulls nor bears will commit.", 0.05),
    ),
    "bear": (
        ("{market} bears press as rallies get sold",
         "Every bounce meets a wall of sellers.", -0.6),
        ("Profit warnings darken {market} outlook",
         "Guidance cut; defensive names outperform.", -0.55),
    ),
    "crash": (
        ("{market} crash: circuit breakers trip twice",
         "Panic selling; liquidity vanishes at the open.", -1.0),
        ("Margin calls cascade through {market}",
         "Forced sellers do not negotiate.", -0.95),
    ),
}
_SHOCK_NEWS = (
    ("{asset} {direction} {pct}% in an hour on heavy volume",
     "Desks scramble to explain a move nobody positioned for."),
    ("Whale wallet moves {asset}; {direction} {pct}%",
     "On-chain watchers sound the alarm."),
    ("{asset} halts, reopens {direction} {pct}%",
     "The order book is a rumor at this point."),
)
_ELECTION_NEWS = {
    "election_opened": ("Election called for {office}",
                        "Markets price in campaign promises.", 0.1),
    "winner_declared": ("{winner} wins {office}",
                        "Certainty rallies; honeymoon pricing.", 0.5),
    "referendum_passed": ("Referendum passes: {kind}",
                          "The new law reprices everything.", -0.2),
    "referendum_failed": ("Referendum fails: {kind}",
                          "Status quo wins; relief rally.", 0.25),
    "tax_change": ("Tax rate moves to {rate}%",
                   "After-tax returns get recalculated live.", -0.3),
}

_DEFAULT_CFG: dict[str, Any] = {
    "fee_pct": 1.0, "spread_pct": 0.4, "min_trade": 10,
    "enabled_markets": list(MARKET_CLASSES),
    "currency": "✦", "order_ttl_hours": 72,
    "news_impact_pct": 1.5,     # max |drift| a headline adds /day
}
_CFG_BOUNDS = {"fee_pct": (0.0, 25.0), "spread_pct": (0.0, 10.0),
               "min_trade": (1, 100000), "order_ttl_hours": (1, 720),
               "news_impact_pct": (0.0, 10.0)}


def asset_ids(market: str | None = None) -> list[str]:
    return [a["id"] for a in ASSET_UNIVERSE
            if market is None or a["market"] == market]


def theoretical_spread(cfg: dict[str, Any], asset: dict[str, Any],
                       notional: float) -> float:
    """Spread+slippage fraction for a trade of ``notional``."""
    base = float(cfg["spread_pct"]) / 100.0
    impact = min(0.05, float(asset["volatility"] or 0.03)
                 * math.sqrt(max(0.0, notional) / 100_000.0))
    return base + impact


def _seeded(*parts: Any) -> random.Random:
    digest = hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _check_id(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200:
        raise MarketError(f"bad {what}")
    return text


def _check_amount(value: Any) -> int:
    if isinstance(value, bool) or int(value) != value \
            or int(value) <= 0:
        raise MarketError("amount must be a positive integer")
    return int(value)


class MarketEngine:
    """One markets department over many tenants.

    ``seed`` salts every deterministic stream (prices, regimes,
    news, button nonces): two engines with the same seed replay
    identically, which is how tests and audits prove fairness.
    ``ledger(tenant, member, delta, op_id, reason) -> bool`` and
    ``balance_fn(tenant, member) -> int`` bind the canonical
    economy; ``news_generator(context) -> dict`` is the optional
    brain hook.  All state is JSON-safe: ``export_state`` /
    ``import_state`` round-trip a tenant for persistence.
    """

    def __init__(self, *, seed: str = "nomorals-markets-v29",
                 ledger: Callable[..., bool] | None = None,
                 balance_fn: Callable[..., int] | None = None,
                 news_generator: Callable[..., Any] | None = None
                 ) -> None:
        self._seed = str(seed)
        self._ledger = ledger
        self._balance_fn = balance_fn
        self._news_generator = news_generator
        self._hooks: list[Callable[[dict[str, Any]], Any]] = []
        self._tenants: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    # ── state plumbing ───────────────────────────────────────────
    def _state(self, tenant: str, now: float) -> dict[str, Any]:
        tenant = _check_id(tenant, "tenant")
        state = self._tenants.get(tenant)
        if state is None:
            bucket = int(now // HOUR)
            state = {
                "tenant": tenant, "config": {},
                "cash": {}, "holdings": {}, "volume": {},
                "bucket": bucket, "last_yield_day": bucket // 24,
                "prices": {a["id"]: {"price": float(a["base_price"]),
                                     "history": []}
                           for a in ASSET_UNIVERSE},
                "regimes": {m: {"regime": "sideways",
                                "since_bucket": bucket,
                                "impact_pct_day": 0.0,
                                "impact_until": bucket}
                            for m in _ROLLED_CLASSES},
                "shocks": [], "news": [], "orders": {},
                "backing": {}, "campaign_funds": {},
                "lists": {"edition": 0, "rich_list": [],
                          "kingmakers": [], "prev_networth": {}},
                "receipts": {}, "audit": [], "sessions": {},
                "pending_payouts": [], "counters": {"order": 0,
                                                    "news": 0,
                                                    "session": 0},
            }
            self._tenants[tenant] = state
        return state

    def _cfg(self, state: dict[str, Any]) -> dict[str, Any]:
        cfg = copy.deepcopy(_DEFAULT_CFG)
        cfg.update(copy.deepcopy(state["config"]))
        return cfg

    def export_state(self, tenant: str) -> dict[str, Any]:
        with self._lock:
            state = self._tenants.get(_check_id(tenant, "tenant"))
            return copy.deepcopy(state) if state else {}

    def import_state(self, tenant: str,
                     state: dict[str, Any]) -> None:
        tenant = _check_id(tenant, "tenant")
        if not isinstance(state, dict) or \
                state.get("tenant") not in (None, tenant):
            raise MarketError("state tenant mismatch")
        state = copy.deepcopy(state)
        # Wave-50 naming: pre-rename stored rich-list key
        lists = state.get("lists")
        if isinstance(lists, dict) and "forbes" in lists:
            lists.setdefault("rich_list", lists.pop("forbes"))
            lists.pop("forbes", None)
        with self._lock:
            self._tenants[tenant] = state

    def known_tenants(self) -> list[str]:
        return sorted(self._tenants)

    def register_hook(self, fn: Callable[[dict[str, Any]], Any]
                      ) -> None:
        """Election/backing/list events fire here, exactly once."""
        self._hooks.append(fn)

    def _fire(self, event: dict[str, Any]) -> list[str]:
        errors = []
        for fn in self._hooks:
            try:
                fn(copy.deepcopy(event))
            except Exception as exc:  # hook failure never rolls back
                errors.append(f"{type(exc).__name__}: {exc}")
        return errors

    def _audit(self, state, kind, actor, detail, now):
        state["audit"].append({"at": now, "kind": kind,
                               "actor": actor, "detail": detail})
        del state["audit"][:-_AUDIT_CAP]

    def _run(self, tenant: str, op_id: str, now: float | None,
             fn: Callable[..., dict[str, Any]]) -> dict[str, Any]:
        """Serialized, receipt-idempotent mutation (engine law)."""
        tenant = _check_id(tenant, "tenant")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            if op_id and op_id in state["receipts"]:
                replay = copy.deepcopy(state["receipts"][op_id])
                replay["duplicate"] = True
                return replay
            try:
                result = fn(state, self._cfg(state), moment,
                            str(op_id or f"auto-{id(fn)}-{moment}"))
            except _Refuse as refuse:
                result = {"ok": False, "reason": refuse.reason,
                          **refuse.extra}
            result.setdefault("ok", True)
            if op_id:
                state["receipts"][op_id] = copy.deepcopy(result)
                while len(state["receipts"]) > _RECEIPT_CAP:
                    state["receipts"].pop(
                        next(iter(state["receipts"])))
            return result

    # ── money legs ───────────────────────────────────────────────
    def balance(self, tenant: str, member: str) -> int:
        member = _check_id(member, "member")
        if self._balance_fn is not None:
            return int(self._balance_fn(tenant, member))
        with self._lock:
            state = self._tenants.get(_check_id(tenant, "tenant"))
            return int((state or {}).get("cash", {}).get(member, 0))

    def _debit(self, state, member, amount, op, reason) -> None:
        if amount <= 0:
            return
        if self._ledger is not None:
            if not self._ledger(state["tenant"], member, -amount,
                                op, reason):
                raise _Refuse("insufficient_funds",
                              balance=self.balance(state["tenant"],
                                                   member),
                              needed=amount)
            return
        cash = int(state["cash"].get(member, 0))
        if amount > cash:
            raise _Refuse("insufficient_funds", balance=cash,
                          needed=amount)
        state["cash"][member] = cash - amount

    def _credit(self, state, member, amount, op, reason, now) -> bool:
        """Credit, or queue a pending payout.  Never drop money."""
        if amount <= 0:
            return True
        if self._ledger is not None:
            if self._ledger(state["tenant"], member, amount, op,
                            reason):
                return True
            state["pending_payouts"].append(
                {"member": member, "amount": amount, "op_id": op,
                 "reason": reason, "queued_at": now})
            self._audit(state, "payout_pending", member,
                        f"amount={amount} op={op}", now)
            return False
        state["cash"][member] = int(
            state["cash"].get(member, 0)) + amount
        return True

    def retry_pending(self, tenant: str, *, now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            paid, still = [], []
            for item in state["pending_payouts"]:
                ok = self._ledger is None or self._ledger(
                    state["tenant"], item["member"], item["amount"],
                    item["op_id"], item["reason"])
                (paid if ok else still).append(item)
            state["pending_payouts"] = still
            return {"ok": True, "paid": paid, "pending": still}
        return self._run(tenant, op_id, now, fn)

    def fund(self, tenant: str, member: str, amount: int, *,
             now=None, op_id="", reason="deposit"):
        """Internal-ledger deposit (standalone mode only)."""
        member = _check_id(member, "member")
        amount = _check_amount(amount)
        if self._ledger is not None:
            raise MarketError(
                "external ledger bound: fund via the economy, "
                "never a second money supply")

        def fn(state, cfg, moment, base_op):
            self._credit(state, member, amount, base_op + ":fund",
                         reason, moment)
            return {"ok": True, "member": member,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    def configure(self, tenant: str, actor: str, role: str,
                  patch: dict[str, Any], *, now=None, op_id=""):
        """Tenant principals only; system owner is not one."""
        if role not in ("group_owner", "group_admin"):
            return {"ok": False, "reason": "not_tenant_admin",
                    "role": role}
        clean: dict[str, Any] = {}
        for key, value in (patch or {}).items():
            if key in _CFG_BOUNDS:
                lo, hi = _CFG_BOUNDS[key]
                if not lo <= float(value) <= hi:
                    return {"ok": False, "reason": "config_bounds",
                            "key": key, "bounds": [lo, hi]}
                clean[key] = float(value) if key.endswith("_pct") \
                    else int(value)
            elif key == "enabled_markets":
                bad = [m for m in value if m not in MARKET_CLASSES]
                if bad or not value:
                    return {"ok": False, "reason": "bad_markets",
                            "bad": bad}
                clean[key] = list(dict.fromkeys(value))
            elif key == "currency":
                clean[key] = str(value)[:8] or "✦"
            else:
                return {"ok": False, "reason": "unknown_config",
                        "key": key}

        def fn(state, cfg, moment, base_op):
            state["config"].update(clean)
            self._audit(state, "configure", actor, str(clean),
                        moment)
            return {"ok": True, "config": self._cfg(state)}
        return self._run(tenant, op_id, now, fn)

    # ── cycles + news ────────────────────────────────────────────
    def _index_regime(self, state) -> str:
        """Index regime = the regime its basket mostly lives in."""
        votes: dict[str, float] = {}
        for asset in ASSET_UNIVERSE:
            if asset["market"] != "index":
                continue
            for constituent, weight in asset["basket"].items():
                regime = state["regimes"][
                    _BY_ID[constituent]["market"]]["regime"] \
                    if _BY_ID[constituent]["market"] in _ROLLED_CLASSES \
                    else "sideways"
                votes[regime] = votes.get(regime, 0) + weight
        return max(votes, key=votes.get) if votes else "sideways"

    def _make_news(self, state, cfg, *, market, regime, bucket,
                   kind, asset_id="", pct=0.0, extra=None):
        """Seeded headline (brain may override, clamped).  The
        sentiment bends that market's drift for the next day."""
        rng = _seeded(self._seed, state["tenant"], "news", market,
                      bucket, kind, asset_id)
        if kind == "shock":
            headline, body = _SHOCK_NEWS[rng.randrange(
                len(_SHOCK_NEWS))]
            direction = "surges" if pct >= 0 else "dives"
            headline = headline.format(
                asset=asset_id, direction=direction,
                pct=f"{abs(pct):.1f}")
            sentiment = max(-1.0, min(1.0, pct / 10.0))
        elif kind == "election":
            headline, body, sentiment = _ELECTION_NEWS[
                (extra or {})["event_kind"]]
            headline = headline.format(**{
                k: (extra or {}).get(k, "") for k in
                ("office", "winner", "kind", "rate")})
        else:
            headline, body, sentiment = _NEWS[regime][
                rng.randrange(len(_NEWS[regime]))]
            headline = headline.format(market=market.title())
        if self._news_generator is not None:
            try:
                candidate = self._news_generator({
                    "tenant": state["tenant"], "market": market,
                    "regime": regime, "kind": kind,
                    "asset": asset_id, "pct": pct,
                    "seed_headline": headline})
                if isinstance(candidate, dict) and \
                        str(candidate.get("headline") or "").strip():
                    headline = str(candidate["headline"])[:160]
                    body = str(candidate.get("body") or body)[:400]
                    sentiment = max(-1.0, min(1.0, float(
                        candidate.get("sentiment", sentiment))))
            except Exception:
                pass  # seeded floor; a brain outage is not an outage
        recent = {n["headline"] for n in state["news"][-20:]}
        if headline in recent and kind == "daily":
            return None
        state["counters"]["news"] += 1
        item = {"id": f"news-{state['counters']['news']}",
                "at_bucket": bucket, "market": market,
                "regime": regime, "kind": kind, "asset": asset_id,
                "headline": headline, "body": body,
                "sentiment": round(sentiment, 3)}
        state["news"].append(item)
        del state["news"][:-_NEWS_CAP]
        if market in _ROLLED_CLASSES:
            slot = state["regimes"][market]
            slot["impact_pct_day"] = round(
                sentiment * float(cfg["news_impact_pct"]), 4)
            slot["impact_until"] = bucket + 24
        return item

    def _advance(self, state, cfg, now: float) -> dict[str, Any]:
        """Hourly seeded walk to ``now``: regimes flip, news lands,
        orders fill, yield pays.  Bounded catch-up; lag reported."""
        target = int(now // HOUR)
        steps = min(max(0, target - state["bucket"]), _MAX_STEPS)
        filled, news_made = [], []
        start_bucket = state["bucket"]
        for step in range(1, steps + 1):
            bucket = start_bucket + step
            # regime transitions first: the cycle leads the price
            for market in _ROLLED_CLASSES:
                slot = state["regimes"][market]
                rng = _seeded(self._seed, state["tenant"], market,
                              bucket, "regime")
                if rng.random() > REGIMES[slot["regime"]]["stay"]:
                    options = _TRANSITIONS[slot["regime"]]
                    total = sum(w for _, w in options)
                    pick, acc = rng.random() * total, 0.0
                    for name, weight in options:
                        acc += weight
                        if pick <= acc:
                            slot["regime"] = name
                            break
                    slot["since_bucket"] = bucket
                    item = self._make_news(
                        state, cfg, market=market,
                        regime=slot["regime"], bucket=bucket,
                        kind="regime_flip")
                    if item:
                        news_made.append(item)
                elif bucket % 24 == 12 and rng.random() < 0.34:
                    item = self._make_news(
                        state, cfg, market=market,
                        regime=slot["regime"], bucket=bucket,
                        kind="daily")
                    if item:
                        news_made.append(item)
            # correlated factor per class + idiosyncratic per asset
            returns: dict[str, float] = {}
            factors: dict[str, float] = {}
            for market in _ROLLED_CLASSES:
                slot = state["regimes"][market]
                regime = REGIMES[slot["regime"]]
                drift = regime["drift_pct_day"] / 100.0 / 24.0
                if bucket <= slot["impact_until"]:
                    drift += slot["impact_pct_day"] / 100.0 / 24.0
                for shock in state["shocks"]:
                    if shock["market"] in (market, "all") and \
                            bucket <= shock["until_bucket"]:
                        drift += shock["drift_pct_day"] / 100.0 / 24.0
                rng = _seeded(self._seed, state["tenant"], market,
                              bucket, "factor")
                # factor vols are daily; hourly = daily/sqrt(24)
                vol = {"stocks": 0.015, "crypto": 0.04,
                       "forex": 0.005}[market] \
                    * regime["vol_mult"] / math.sqrt(24)
                factors[market] = rng.gauss(drift, vol)
            for asset in ASSET_UNIVERSE:
                if asset["market"] == "index":
                    continue
                rng = _seeded(self._seed, state["tenant"],
                              asset["id"], bucket)
                slot = state["regimes"][asset["market"]]
                vol = float(asset["volatility"]) * \
                    REGIMES[slot["regime"]]["vol_mult"] \
                    / math.sqrt(24)
                # mean reversion to the anchor keeps a game market
                # playable for seasons: no death spiral to zero, no
                # permanent moon.  Forex anchors hardest.
                kappa = {"stocks": 0.01, "crypto": 0.015,
                         "forex": 0.05}[asset["market"]]
                anchor = float(state["prices"][asset["id"]]["price"])
                reversion = kappa * math.log(
                    float(asset["base_price"]) / anchor) / 24.0
                returns[asset["id"]] = factors[asset["market"]] \
                    + reversion + rng.gauss(0.0, vol)
            for asset in ASSET_UNIVERSE:
                if asset["market"] == "index":
                    returns[asset["id"]] = sum(
                        returns[c] * w
                        for c, w in asset["basket"].items())
            for asset in ASSET_UNIVERSE:
                book = state["prices"][asset["id"]]
                old = float(book["price"])
                book["price"] = round(max(0.01, old * (
                    1.0 + max(-0.6, min(0.6, returns[asset["id"]])))),
                    4)
                if bucket % 6 == 0:
                    book["history"].append(
                        {"bucket": bucket, "price": book["price"]})
                    del book["history"][:-_HISTORY_CAP]
                pct = (book["price"] / old - 1.0) * 100.0 \
                    if old else 0.0
                recent_shock = any(
                    n["kind"] == "shock" and n["asset"] == asset["id"]
                    and bucket - n["at_bucket"] < 24
                    for n in state["news"][-30:])
                if abs(pct) >= 8.0 and asset["market"] != "index" \
                        and not recent_shock:
                    item = self._make_news(
                        state, cfg, market=asset["market"],
                        regime=state["regimes"][asset["market"]]
                        ["regime"], bucket=bucket, kind="shock",
                        asset_id=asset["id"], pct=pct)
                    if item:
                        news_made.append(item)
            state["bucket"] = bucket
            filled.extend(self._fill_orders(state, cfg, bucket))
            day = bucket // 24
            if day > state["last_yield_day"]:
                state["last_yield_day"] = day
                self._pay_yield(state, cfg, day, now)
            state["shocks"] = [s for s in state["shocks"]
                               if s["until_bucket"] >= bucket]
        return {"steps": steps,
                "lag_buckets": max(0, target - state["bucket"]),
                "filled_orders": filled, "news": news_made}

    def _pay_yield(self, state, cfg, day: int, now: float):
        """Dividend/carry/staking, once per tenant-day, derived
        op ids so a replayed advance can never pay twice."""
        for member, holdings in list(state["holdings"].items()):
            for asset_id, holding in holdings.items():
                asset = _BY_ID[asset_id]
                rate = float(asset["yield_pct"]) / 100.0 / 365.0
                if rate <= 0 or float(holding["units"]) <= 0:
                    continue
                amount = int(float(holding["units"])
                             * float(state["prices"][asset_id]
                                     ["price"]) * rate)
                if amount > 0:
                    self._credit(
                        state, member, amount,
                        f"yield:{state['tenant']}:{day}:{asset_id}"
                        f":{member}", f"{asset_id} yield", now)

    def tick(self, tenant: str, *, now=None, op_id=""):
        """Scheduler entry: advance cycles/news/orders/yield."""
        def fn(state, cfg, moment, base_op):
            advanced = self._advance(state, cfg, moment)
            return {"ok": True, **advanced,
                    "regimes": self._regime_view(state),
                    "notify": [{"member": "group",
                                "kind": "market_news",
                                "text": f"📰 {n['headline']}",
                                "key": f"mkt:news:{tenant}:{n['id']}"}
                               for n in advanced["news"]]}
        return self._run(tenant, op_id, now, fn)

    def _regime_view(self, state) -> dict[str, Any]:
        view = {}
        for market in _ROLLED_CLASSES:
            slot = state["regimes"][market]
            view[market] = {
                "regime": slot["regime"],
                "label": REGIMES[slot["regime"]]["label"],
                "since_bucket": slot["since_bucket"],
                "drift_pct_day": REGIMES[slot["regime"]]
                ["drift_pct_day"],
                "news_impact_pct_day": slot["impact_pct_day"]
                if state["bucket"] <= slot["impact_until"] else 0.0}
        index_regime = self._index_regime(state)
        view["index"] = {"regime": index_regime,
                         "label": REGIMES[index_regime]["label"],
                         "derived_from_basket": True}
        return view

    def quote(self, tenant: str, *, market: str | None = None,
              now=None) -> dict[str, Any]:
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            cfg = self._cfg(state)
            advanced = self._advance(state, cfg, moment)
            rows = []
            for asset in ASSET_UNIVERSE:
                if market and asset["market"] != market:
                    continue
                price = float(state["prices"][asset["id"]]["price"])
                history = state["prices"][asset["id"]]["history"]
                day_ago = next((h["price"] for h in reversed(history)
                                if h["bucket"] <= state["bucket"] - 24),
                               history[0]["price"] if history
                               else price)
                spread = theoretical_spread(cfg, asset, 1000)
                rows.append({
                    **{k: asset[k] for k in
                       ("id", "name", "market", "yield_pct")},
                    "price": price,
                    "bid": round(price * (1 - spread / 2), 4),
                    "ask": round(price * (1 + spread / 2), 4),
                    "change_24h_pct": round(
                        (price / day_ago - 1) * 100, 2)
                    if day_ago else 0.0,
                    "enabled": asset["market"]
                    in cfg["enabled_markets"]})
            return {"ok": True, "assets": rows,
                    "regimes": self._regime_view(state),
                    "fee_pct": cfg["fee_pct"],
                    "spread_pct": cfg["spread_pct"],
                    "currency": cfg["currency"],
                    "lag_buckets": advanced["lag_buckets"],
                    "news": state["news"][-5:]}

    def news_feed(self, tenant: str, *, limit: int = 10,
                  now=None) -> dict[str, Any]:
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            self._advance(state, self._cfg(state), moment)
            return {"ok": True,
                    "news": copy.deepcopy(
                        state["news"][-max(1, limit):][::-1]),
                    "regimes": self._regime_view(state)}

    # ── trading ──────────────────────────────────────────────────
    def _asset(self, cfg, asset_id: str) -> dict[str, Any]:
        asset = _BY_ID.get(str(asset_id or "").upper())
        if asset is None:
            raise _Refuse("unknown_asset", asset=asset_id,
                          assets=asset_ids())
        if asset["market"] not in cfg["enabled_markets"]:
            raise _Refuse("market_disabled", market=asset["market"])
        return asset

    def _reserved(self, state, member, asset_id) -> float:
        return sum(float(o["units"]) for o in state["orders"].values()
                   if o["member"] == member
                   and o["asset"] == asset_id
                   and o["side"] == "sell"
                   and o["status"] == "open")

    def _execute_buy(self, state, cfg, member, asset, units, now,
                     base_op, escrow=0):
        price = float(state["prices"][asset["id"]]["price"])
        notional = price * units
        eff = price * (1 + theoretical_spread(cfg, asset, notional)
                       / 2)
        cost = int(round(eff * units))
        fee = int(cost * float(cfg["fee_pct"]) // 100)
        due = cost + fee - escrow
        if due > 0:
            self._debit(state, member, due, base_op + ":buy",
                        f"buy {asset['id']}")
        elif due < 0:
            self._credit(state, member, -due, base_op + ":refund",
                         "order escrow refund", now)
        holding = state["holdings"].setdefault(member, {}).setdefault(
            asset["id"], {"units": 0.0, "avg_cost": 0.0,
                          "realized_pnl": 0})
        total = float(holding["units"]) + units
        holding["avg_cost"] = (float(holding["avg_cost"])
                               * float(holding["units"])
                               + eff * units) / total
        holding["units"] = round(total, 6)
        state["volume"][member] = int(
            state["volume"].get(member, 0)) + cost
        self._audit(state, "buy", member,
                    f"{asset['id']} units={units} cost={cost}", now)
        return {"asset": asset["id"], "units": units,
                "price": round(eff, 4), "mid_price": price,
                "cost": cost, "fee": fee,
                "holding": copy.deepcopy(holding)}

    def _execute_sell(self, state, cfg, member, asset, units, now,
                      base_op):
        holding = (state["holdings"].get(member) or {}).get(
            asset["id"]) or {}
        available = float(holding.get("units") or 0) \
            - self._reserved(state, member, asset["id"])
        if units > available + 1e-9:
            raise _Refuse("insufficient_units",
                          available=round(max(0.0, available), 6),
                          holding=copy.deepcopy(holding))
        price = float(state["prices"][asset["id"]]["price"])
        eff = price * (1 - theoretical_spread(
            cfg, asset, price * units) / 2)
        gross = int(round(eff * units))
        fee = int(gross * float(cfg["fee_pct"]) // 100)
        proceeds = gross - fee
        realized = int(round((eff - float(
            holding.get("avg_cost") or eff)) * units))
        self._credit(state, member, proceeds, base_op + ":sell",
                     f"sell {asset['id']}", now)
        record = state["holdings"][member][asset["id"]]
        record["units"] = round(float(record["units"]) - units, 6)
        record["realized_pnl"] = int(
            record.get("realized_pnl") or 0) + realized
        if record["units"] <= 0:
            realized_total = record["realized_pnl"]
            del state["holdings"][member][asset["id"]]
            record = {"units": 0.0, "avg_cost": 0.0,
                      "realized_pnl": realized_total}
        state["volume"][member] = int(
            state["volume"].get(member, 0)) + gross
        self._audit(state, "sell", member,
                    f"{asset['id']} units={units} "
                    f"proceeds={proceeds}", now)
        return {"asset": asset["id"], "units": units,
                "price": round(eff, 4), "mid_price": price,
                "proceeds": proceeds, "fee": fee,
                "realized_pnl": realized,
                "holding": copy.deepcopy(record)}

    def _check_units(self, cfg, asset, units, price):
        units = float(units)
        if not math.isfinite(units) or units <= 0:
            raise _Refuse("bad_units")
        if price * units < float(cfg["min_trade"]):
            raise _Refuse("below_min_trade",
                          min_trade=cfg["min_trade"],
                          notional=round(price * units, 2))
        return round(units, 6)

    def buy(self, tenant, member, asset_id, units=None, *,
            spend=None, now=None, op_id=""):
        """Market buy by units, or by ``spend`` sparks of budget."""
        member = _check_id(member, "member")

        def fn(state, cfg, moment, base_op):
            self._advance(state, cfg, moment)
            asset = self._asset(cfg, asset_id)
            price = float(state["prices"][asset["id"]]["price"])
            qty = units
            if qty is None:
                budget = _check_amount(spend)
                qty = budget / (price * (1 + float(cfg["fee_pct"])
                                         / 100))
            qty = self._check_units(cfg, asset, qty, price)
            result = self._execute_buy(state, cfg, member, asset,
                                       qty, moment, base_op)
            return {"ok": True, **result,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    def sell(self, tenant, member, asset_id, units=None, *,
             sell_all=False, now=None, op_id=""):
        member = _check_id(member, "member")

        def fn(state, cfg, moment, base_op):
            self._advance(state, cfg, moment)
            asset = self._asset(cfg, asset_id)
            price = float(state["prices"][asset["id"]]["price"])
            qty = units
            if sell_all:
                holding = (state["holdings"].get(member) or {}).get(
                    asset["id"]) or {}
                qty = float(holding.get("units") or 0) \
                    - self._reserved(state, member, asset["id"])
            qty = self._check_units(cfg, asset, qty, price)
            result = self._execute_sell(state, cfg, member, asset,
                                        qty, moment, base_op)
            return {"ok": True, **result,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    # limit / stop orders with escrow + reservation
    def place_order(self, tenant, member, asset_id, side, kind,
                    units, trigger_price, *, now=None, op_id=""):
        member = _check_id(member, "member")
        if side not in ("buy", "sell") or kind not in ("limit",
                                                       "stop"):
            return {"ok": False, "reason": "bad_order",
                    "detail": "side buy|sell, kind limit|stop"}
        if kind == "stop" and side != "sell":
            return {"ok": False, "reason": "bad_order",
                    "detail": "stop orders protect a holding: sell"}

        def fn(state, cfg, moment, base_op):
            self._advance(state, cfg, moment)
            asset = self._asset(cfg, asset_id)
            price = float(state["prices"][asset["id"]]["price"])
            qty = self._check_units(cfg, asset, units, price)
            trigger = float(trigger_price)
            if not math.isfinite(trigger) or trigger <= 0:
                raise _Refuse("bad_trigger")
            escrow = 0
            if side == "buy":
                escrow = int(math.ceil(trigger * qty * (
                    1 + float(cfg["fee_pct"]) / 100
                    + theoretical_spread(cfg, asset,
                                         trigger * qty))))
                self._debit(state, member, escrow,
                            base_op + ":escrow",
                            f"limit buy escrow {asset['id']}")
            else:
                holding = (state["holdings"].get(member) or {}).get(
                    asset["id"]) or {}
                available = float(holding.get("units") or 0) \
                    - self._reserved(state, member, asset["id"])
                if qty > available + 1e-9:
                    raise _Refuse("insufficient_units",
                                  available=round(
                                      max(0.0, available), 6))
            state["counters"]["order"] += 1
            order = {"id": f"ord-{state['counters']['order']}",
                     "member": member, "asset": asset["id"],
                     "side": side, "kind": kind, "units": qty,
                     "trigger": trigger, "escrow": escrow,
                     "status": "open", "created_at": moment,
                     "expires_bucket": state["bucket"]
                     + int(cfg["order_ttl_hours"])}
            state["orders"][order["id"]] = order
            return {"ok": True, "order": copy.deepcopy(order)}
        return self._run(tenant, op_id, now, fn)

    def cancel_order(self, tenant, member, order_id, *, now=None,
                     op_id=""):
        member = _check_id(member, "member")

        def fn(state, cfg, moment, base_op):
            order = state["orders"].get(str(order_id))
            if not order or order["member"] != member \
                    or order["status"] != "open":
                raise _Refuse("unknown_order", order=order_id)
            order["status"] = "cancelled"
            if order["escrow"]:
                self._credit(state, member, order["escrow"],
                             base_op + ":escrow_refund",
                             "order cancelled", moment)
            return {"ok": True, "order": copy.deepcopy(order)}
        return self._run(tenant, op_id, now, fn)

    def orders(self, tenant, member, *, now=None):
        member = _check_id(member, "member")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            self._advance(state, self._cfg(state), moment)
            return {"ok": True, "orders": [
                copy.deepcopy(o) for o in state["orders"].values()
                if o["member"] == member and o["status"] == "open"]}

    def _fill_orders(self, state, cfg, bucket) -> list[dict]:
        filled = []
        for order in list(state["orders"].values()):
            if order["status"] != "open":
                continue
            if bucket > order["expires_bucket"]:
                order["status"] = "expired"
                if order["escrow"]:
                    self._credit(state, order["member"],
                                 order["escrow"],
                                 f"order-expire:{order['id']}",
                                 "order expired", bucket * HOUR)
                continue
            price = float(state["prices"][order["asset"]]["price"])
            hit = (order["side"] == "buy"
                   and price <= order["trigger"]) or \
                (order["side"] == "sell"
                 and order["kind"] == "limit"
                 and price >= order["trigger"]) or \
                (order["side"] == "sell"
                 and order["kind"] == "stop"
                 and price <= order["trigger"])
            if not hit:
                continue
            # release this order's own reservation before executing
            order["status"] = "filled"
            base_op = f"order-fill:{state['tenant']}:{order['id']}"
            try:
                if order["side"] == "buy":
                    result = self._execute_buy(
                        state, cfg, order["member"],
                        _BY_ID[order["asset"]], order["units"],
                        bucket * HOUR, base_op,
                        escrow=order["escrow"])
                else:
                    result = self._execute_sell(
                        state, cfg, order["member"],
                        _BY_ID[order["asset"]], order["units"],
                        bucket * HOUR, base_op)
            except _Refuse as refuse:
                order["status"] = "failed"
                result = {"reason": refuse.reason}
                if order["escrow"]:
                    self._credit(state, order["member"],
                                 order["escrow"],
                                 base_op + ":escrow_refund",
                                 "order failed", bucket * HOUR)
            filled.append({"order": copy.deepcopy(order),
                           "result": result,
                           "notify": [{
                               "member": order["member"],
                               "kind": "market_order",
                               "text": f"📈 Order {order['id']} "
                                       f"{order['status']}: "
                                       f"{order['side']} "
                                       f"{order['units']} "
                                       f"{order['asset']}",
                               "key": f"mkt:order:{order['id']}"}]})
        return filled

    # ── portfolio / net worth ────────────────────────────────────
    def portfolio(self, tenant, member, *, now=None):
        member = _check_id(member, "member")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            cfg = self._cfg(state)
            self._advance(state, cfg, moment)
            rows, value, cost_total, realized = [], 0.0, 0.0, 0
            for asset_id, holding in sorted(
                    (state["holdings"].get(member) or {}).items()):
                price = float(state["prices"][asset_id]["price"])
                units = float(holding["units"])
                row_value, row_cost = price * units, \
                    float(holding["avg_cost"]) * units
                rows.append({
                    "asset": asset_id,
                    "market": _BY_ID[asset_id]["market"],
                    "units": units,
                    "avg_cost": round(float(holding["avg_cost"]), 4),
                    "price": price, "value": round(row_value, 2),
                    "pnl": round(row_value - row_cost, 2),
                    "pnl_pct": round((row_value / row_cost - 1)
                                     * 100, 2) if row_cost else 0.0,
                    "reserved_units": round(self._reserved(
                        state, member, asset_id), 6)})
                value += row_value
                cost_total += row_cost
                realized += int(holding.get("realized_pnl") or 0)
            for row in rows:
                row["allocation_pct"] = round(
                    row["value"] / value * 100, 1) if value else 0.0
            cash = self.balance(tenant, member)
            return {"ok": True, "member": member, "holdings": rows,
                    "value": round(value, 2),
                    "cost": round(cost_total, 2),
                    "unrealized_pnl": round(value - cost_total, 2),
                    "realized_pnl": realized, "cash": cash,
                    "net_worth": int(round(value)) + cash,
                    "concentration_pct": max(
                        (r["allocation_pct"] for r in rows),
                        default=0.0),
                    "diversification": len(rows)}

    def net_worth(self, tenant, member, *, external=None, now=None):
        """Cash + portfolio + integrator-supplied bank/property/
        wallet minus debt.  One definition, used by both lists."""
        external = external or {}
        pf = self.portfolio(tenant, member, now=now)
        parts = {"cash": pf["cash"],
                 "portfolio": int(round(pf["value"])),
                 "bank": int(external.get("bank") or 0),
                 "property": int(external.get("property") or 0),
                 "wallet": int(external.get("wallet") or 0),
                 "casino": int(external.get("casino") or 0),
                 "debt": -int(external.get("debt") or 0)}
        return {"member": member, "net_worth": sum(parts.values()),
                "parts": parts,
                "main_source": max(parts, key=parts.get)}

    _TIERS = ((1_000_000, "Tycoon 👑"), (250_000, "Magnate 💎"),
              (50_000, "Baron 🏰"), (10_000, "Merchant 🧾"),
              (1_000, "Trader 📈"), (0, "Hustler 🌱"))

    def publish_lists(self, tenant, *, externals=None, limit=20,
                      now=None, op_id=""):
        """Publish a Rich List edition + Kingmakers list.  Movement is
        measured against the previous edition, never invented."""
        externals = externals or {}

        def fn(state, cfg, moment, base_op):
            self._advance(state, cfg, moment)
            members = set(state["cash"]) | set(state["holdings"]) \
                | set(externals)
            reports = [self.net_worth(tenant, m,
                                      external=externals.get(m),
                                      now=moment)
                       for m in members]
            total = sum(max(0, r["net_worth"]) for r in reports) or 1
            prev = state["lists"]["prev_networth"]
            ranked = sorted(reports,
                            key=lambda r: -r["net_worth"])
            rich_list = []
            for i, report in enumerate(ranked[:max(1, limit)]):
                tier = next(label for floor, label in self._TIERS
                            if report["net_worth"] >= floor)
                rich_list.append({
                    "rank": i + 1, "member": report["member"],
                    "net_worth": report["net_worth"], "tier": tier,
                    "parts": report["parts"],
                    "main_source": report["main_source"],
                    "share_pct": round(max(0, report["net_worth"])
                                       / total * 100, 2),
                    "movement": (report["net_worth"]
                                 - prev[report["member"]])
                    if report["member"] in prev else None})
            # Kingmakers: influence, not just money.
            wealth_rank = {r["member"]: i for i, r in
                           enumerate(ranked)}
            kingmakers = []
            for report in reports:
                member = report["member"]
                ext = externals.get(member) or {}
                backing = sum((state["backing"].get(member)
                               or {}).values())
                volume = int(state["volume"].get(member, 0))
                endorsements = int(ext.get("endorsements") or 0)
                percentile = 1.0 - (wealth_rank[member]
                                    / max(1, len(ranked) - 1)) \
                    if len(ranked) > 1 else 1.0
                components = {
                    "wealth": round(40 * percentile, 1),
                    "backing": round(min(30.0, 10 * math.log10(
                        1 + backing / 100.0)), 1),
                    "endorsements": round(min(15.0,
                                              endorsements * 3.0), 1),
                    "volume": round(min(15.0, 5 * math.log10(
                        1 + volume / 100.0)), 1),
                }
                kingmakers.append({
                    "member": member,
                    "score": round(sum(components.values()), 1),
                    "components": components,
                    "backing_total": backing,
                    "net_worth": report["net_worth"],
                    "office": ext.get("office")})
            kingmakers.sort(key=lambda r: -r["score"])
            for i, row in enumerate(kingmakers):
                row["rank"] = i + 1
            state["lists"] = {
                "edition": state["lists"]["edition"] + 1,
                "published_at": moment, "rich_list": rich_list,
                "kingmakers": kingmakers[:max(1, limit)],
                "prev_networth": {r["member"]: r["net_worth"]
                                  for r in reports}}
            self._audit(state, "publish_lists", "",
                        f"edition={state['lists']['edition']}",
                        moment)
            result = {"ok": True,
                      "edition": state["lists"]["edition"],
                      "rich_list": rich_list,
                      "kingmakers": state["lists"]["kingmakers"]}
            result["hook_errors"] = self._fire(
                {"kind": "lists_published", "tenant": tenant,
                 "edition": result["edition"]})
            return result
        return self._run(tenant, op_id, now, fn)

    def lists(self, tenant, *, now=None):
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            return {"ok": True, **copy.deepcopy(
                {k: state["lists"][k] for k in
                 ("edition", "rich_list", "kingmakers")})}

    # ── elections integration ────────────────────────────────────
    def back_candidate(self, tenant, member, candidate, amount, *,
                       office="president", now=None, op_id=""):
        """Kingmaker fuel: real sparks into a campaign fund."""
        member = _check_id(member, "member")
        candidate = _check_id(candidate, "candidate")
        amount = _check_amount(amount)

        def fn(state, cfg, moment, base_op):
            self._debit(state, member, amount, base_op + ":backing",
                        f"back {candidate}")
            mine = state["backing"].setdefault(member, {})
            key = f"{office}:{candidate}"
            mine[key] = int(mine.get(key, 0)) + amount
            state["campaign_funds"][key] = int(
                state["campaign_funds"].get(key, 0)) + amount
            self._audit(state, "backing", member,
                        f"{key} amount={amount}", moment)
            result = {"ok": True, "member": member,
                      "candidate": candidate, "office": office,
                      "amount": amount,
                      "campaign_fund": state["campaign_funds"][key],
                      "balance": self.balance(tenant, member)}
            result["hook_errors"] = self._fire(
                {"kind": "candidate_backed", "tenant": tenant,
                 **{k: result[k] for k in
                    ("member", "candidate", "office", "amount")}})
            return result
        return self._run(tenant, op_id, now, fn)

    def apply_election_event(self, tenant, event, *, now=None,
                             op_id=""):
        """Hook the governance department calls on election life:
        opened / nominated / winner / referendum / tax.  Shocks
        regimes, generates news, and on open emits the betting
        spec (fair probabilities from campaign backing) that
        ``CasinoEngine.open_election_book`` consumes verbatim."""
        event = dict(event or {})
        kind = str(event.get("kind") or "")
        if kind not in ("election_opened", "candidate_nominated",
                        "winner_declared", "referendum_passed",
                        "referendum_failed", "tax_change"):
            return {"ok": False, "reason": "unknown_election_event",
                    "kind": kind}

        def fn(state, cfg, moment, base_op):
            self._advance(state, cfg, moment)
            bucket = state["bucket"]
            shocks = {
                "election_opened": [("stocks", 0.2, 72),
                                    ("forex", -0.1, 72)],
                "candidate_nominated": [("stocks", 0.1, 24)],
                "winner_declared": [("stocks", 1.2, 96),
                                    ("crypto", 0.8, 96),
                                    ("forex", 0.3, 96)],
                "referendum_passed": [("stocks", -0.6, 72)],
                "referendum_failed": [("stocks", 0.5, 48)],
                "tax_change": [("stocks", -0.8, 120)],
            }[kind]
            for market, drift, hours in shocks:
                state["shocks"].append({
                    "market": market, "drift_pct_day": drift,
                    "until_bucket": bucket + hours,
                    "source": kind})
            news = None
            if kind in _ELECTION_NEWS:
                news = self._make_news(
                    state, cfg, market="stocks",
                    regime=state["regimes"]["stocks"]["regime"],
                    bucket=bucket, kind="election",
                    extra={"event_kind": kind,
                           "office": event.get("office", "office"),
                           "winner": event.get("winner", ""),
                           "kind": event.get("law_kind", ""),
                           "rate": event.get("rate_pct", "")})
            spec = None
            if kind == "election_opened":
                office = str(event.get("office") or "president")
                candidates = [str(c) for c in
                              event.get("candidates") or []]
                funds = {c: int(state["campaign_funds"].get(
                    f"{office}:{c}", 0)) for c in candidates}
                total = sum(funds.values())
                # backing informs, never dictates: 50% prior
                probs = {c: (0.5 / max(1, len(candidates))
                             + 0.5 * (funds[c] / total
                                      if total else
                                      1 / max(1, len(candidates))))
                         for c in candidates}
                spec = {"book_id": f"election:{event.get('id') or office}",
                        "title": f"{office} election",
                        "category": "election", "office": office,
                        "outcomes": [{"id": c, "label": c,
                                      "prob": round(probs[c], 4)}
                                     for c in candidates],
                        "closes_at": event.get("voting_ends")}
            result = {"ok": True, "kind": kind, "shocks": [
                {"market": m, "drift_pct_day": d, "hours": h}
                for m, d, h in shocks], "news": news,
                "betting_spec": spec}
            result["hook_errors"] = self._fire(
                {"kind": "election_event", "tenant": tenant,
                 "event": event})
            return result
        return self._run(tenant, op_id, now, fn)

    # ── buttons (multi-tenant, exactly-once) ─────────────────────
    def menu(self, tenant, member, view="home", *, now=None):
        """One model -> WhatsApp buttons/list, Telegram keyboard,
        numbered text.  Payloads are bound to tenant+member and
        expire; mutating actions are single-use."""
        member = _check_id(member, "member")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            cfg = self._cfg(state)
            self._advance(state, cfg, moment)
            actions, lines = self._menu_content(
                state, cfg, tenant, member, view, moment)
            state["counters"]["session"] += 1
            token = hashlib.sha256(
                f"{self._seed}|{tenant}|{member}|{view}|"
                f"{state['counters']['session']}".encode()
            ).hexdigest()[:24]
            state["sessions"][token] = {
                "member": member, "view": view,
                "expires_at": moment + 1800,
                "actions": [a["id"] for a in actions],
                "consumed": []}
            # bounded sessions, oldest out
            while len(state["sessions"]) > 500:
                state["sessions"].pop(next(iter(state["sessions"])))
            for action in actions:
                action["payload"] = f"mkt:{token}:{action['id']}"
            numbered = "\n".join(
                [f"📈 Markets — {view}"] + lines + [""] +
                [f"{i + 1}. {a['label']}"
                 for i, a in enumerate(actions)])
            wa = ({"kind": "buttons", "buttons": [
                      {"id": a["payload"], "title": a["label"][:20]}
                      for a in actions]}
                  if len(actions) <= 3 else
                  {"kind": "list", "button_text": "Markets",
                   "rows": [{"id": a["payload"],
                             "title": a["label"][:24]}
                            for a in actions[:10]]})
            keyboard, row = [], []
            for action in actions:
                if len(action["payload"].encode()) > 64:
                    continue
                row.append({"text": action["label"],
                            "callback_data": action["payload"]})
                if len(row) == 2:
                    keyboard.append(row)
                    row = []
            if row:
                keyboard.append(row)
            return {"ok": True, "view": view, "token": token,
                    "text": numbered, "actions": actions,
                    "whatsapp": {**wa, "text": numbered},
                    "telegram": {"kind": "inline_keyboard",
                                 "text": numbered,
                                 "keyboard": keyboard},
                    "expires_at": moment + 1800}

    def _menu_content(self, state, cfg, tenant, member, view,
                      moment):
        if view == "forbes":  # pre-rename delivered button
            view = "rich_list"
        cur = cfg["currency"]
        if view.startswith("trade:"):
            asset_id = view.split(":", 1)[1].upper()
            asset = _BY_ID.get(asset_id)
            if asset is None:
                view = "home"
            else:
                price = float(state["prices"][asset_id]["price"])
                lines = [f"{asset['name']} ({asset_id}) "
                         f"{cur}{price:,.2f}",
                         f"Regime: {self._regime_view(state)[asset['market']]['label']}",
                         f"Fee {cfg['fee_pct']}% · spread "
                         f"{cfg['spread_pct']}% · yield "
                         f"{asset['yield_pct']}%/yr"]
                actions = [
                    {"id": f"buy:{asset_id}:100",
                     "label": f"Buy {cur}100", "mutating": True},
                    {"id": f"buy:{asset_id}:500",
                     "label": f"Buy {cur}500", "mutating": True},
                    {"id": f"sellall:{asset_id}",
                     "label": "Sell all", "mutating": True},
                    {"id": "view:portfolio", "label": "Portfolio"},
                    {"id": "view:home", "label": "⬅ Markets"}]
                return actions, lines
        if view == "portfolio":
            pf = self.portfolio(tenant, member, now=moment)
            lines = [f"Cash {cur}{pf['cash']:,} · holdings "
                     f"{cur}{pf['value']:,.0f} · PnL "
                     f"{pf['unrealized_pnl']:+,.0f}"]
            lines += [f"{r['asset']} {r['units']} @ "
                      f"{r['price']:,.2f} ({r['pnl_pct']:+.1f}%)"
                      for r in pf["holdings"][:6]] or ["No holdings"]
            return ([{"id": "view:home", "label": "⬅ Markets"},
                     {"id": "view:rich_list", "label": "Rich List"}],
                    lines)
        if view in ("rich_list", "kingmakers"):
            rows = state["lists"][view]
            lines = [f"Edition {state['lists']['edition']}"] + [
                (f"#{r['rank']} {r['member']} {cur}"
                 f"{r['net_worth']:,} {r.get('tier', '')}"
                 if view == "rich_list" else
                 f"#{r['rank']} {r['member']} influence "
                 f"{r['score']}")
                for r in rows[:8]] or ["Not published yet"]
            return ([{"id": "view:home", "label": "⬅ Markets"}],
                    lines)
        if view == "news":
            lines = [f"📰 {n['headline']}"
                     for n in state["news"][-6:]][::-1] \
                or ["No headlines yet"]
            return ([{"id": "view:home", "label": "⬅ Markets"}],
                    lines)
        # home: regime board + top movers + navigation
        regimes = self._regime_view(state)
        lines = [f"{m.title()}: {r['label']}"
                 for m, r in regimes.items()]
        top = sorted(ASSET_UNIVERSE,
                     key=lambda a: -abs(
                         float(state["prices"][a["id"]]["price"])
                         / a["base_price"] - 1))[:3]
        lines += [f"{a['id']} {cur}"
                  f"{state['prices'][a['id']]['price']:,.2f}"
                  for a in top]
        actions = [{"id": f"view:trade:{a['id']}",
                    "label": f"Trade {a['id']}"} for a in top]
        actions += [{"id": "view:portfolio", "label": "Portfolio"},
                    {"id": "view:news", "label": "News"},
                    {"id": "view:rich_list", "label": "Rich List"},
                    {"id": "view:kingmakers",
                     "label": "Kingmakers"}]
        return actions[:10], lines

    def handle_button(self, tenant, member, payload, *, now=None,
                      op_id=""):
        """Resolve a tap.  Tenant/member/expiry bound; a mutating
        action fires once per button instance, and ``op_id``
        (platform message id) makes redelivery replay the receipt."""
        member = _check_id(member, "member")
        parts = str(payload or "").split(":", 2)
        if len(parts) != 3 or parts[0] != "mkt":
            return {"ok": False, "reason": "not_market_button"}
        _, token, action = parts
        moment = float(now if now is not None else time.time())

        def fn(state, cfg, moment_, base_op):
            session = state["sessions"].get(token)
            if session is None:
                raise _Refuse("unknown_button")
            if session["member"] != member:
                raise _Refuse("button_not_yours")
            if moment_ > session["expires_at"]:
                raise _Refuse("button_expired")
            if action not in session["actions"]:
                raise _Refuse("unknown_action", action=action)
            mutating = action.startswith(("buy:", "sellall:"))
            if mutating and action in session["consumed"]:
                raise _Refuse("button_already_used", action=action)
            if action.startswith("view:"):
                return {"ok": True, "action": action,
                        "menu": self.menu(tenant, member,
                                          action[5:], now=moment_)}
            if action.startswith("buy:"):
                _, asset_id, spend = action.split(":")
                result = self.buy(tenant, member, asset_id,
                                  spend=int(spend), now=moment_,
                                  op_id=base_op + ":btn-buy")
            elif action.startswith("sellall:"):
                result = self.sell(tenant, member,
                                   action.split(":", 1)[1],
                                   sell_all=True, now=moment_,
                                   op_id=base_op + ":btn-sell")
            else:
                raise _Refuse("unknown_action", action=action)
            if result.get("ok"):
                session["consumed"].append(action)
            return {"ok": result.get("ok", False), "action": action,
                    "result": result}
        return self._run(tenant, op_id, moment, fn)

    def handle_numbered(self, tenant, member, token, number, *,
                        now=None, op_id=""):
        """Numbered-text fallback resolves against the live menu."""
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant, moment)
            session = state["sessions"].get(str(token))
            if session is None or session["member"] != member:
                return {"ok": False, "reason": "unknown_button"}
            idx = int(number) - 1
            if not 0 <= idx < len(session["actions"]):
                return {"ok": False, "reason": "bad_number"}
            payload = f"mkt:{token}:{session['actions'][idx]}"
        return self.handle_button(tenant, member, payload, now=now,
                                  op_id=op_id)

    def audit_log(self, tenant, *, limit=50):
        with self._lock:
            state = self._tenants.get(_check_id(tenant, "tenant"))
            return {"ok": True, "audit": copy.deepcopy(
                (state or {}).get("audit", [])[-limit:])}
