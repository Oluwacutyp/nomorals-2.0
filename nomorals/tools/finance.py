"""finance — agent tools for market analysis via FinancialExpert.

Wraps the FinancialExpert agent module so LLM agents and chat have a
finance tool surface (previously only the ``nm finance`` CLI existed).
Uses dynamic import to respect layering (tools L4 must not statically
import agents L5).
"""

from __future__ import annotations

import functools
import importlib
import inspect
from typing import Any

__all__ = ["register"]


def _expert_class() -> Any:
    """Dynamically load FinancialExpert (layering-safe)."""
    mod = importlib.import_module("nomorals.agents.financial_expert")
    return mod.FinancialExpert


def _bind_price_store(context: Any, md: Any) -> None:
    """Bind the price layer's learned state to the context's KV
    store (Pass #91) — the same lazy, best-effort discipline the
    media registry uses: a context without a database keeps the
    price state memory-only, exactly as before.  Never raises."""
    try:
        db = getattr(context, "db", None) if context is not None else None
        if db is None:
            return
        from ..storage.kv import KVStore

        md.bind_price_source_store(KVStore(db))
    except Exception:  # noqa: BLE001 - persistence is an enhancement
        pass


def _wants_context(fn: Any) -> bool:
    """True when ``fn`` declares a required leading ``context`` param.

    The finance tool family (this module's market tools and the whole
    ``nomorals.finance.tools`` package) is written context-first:
    ``def finance_alert(context, action=..., ...)``. But registry
    dispatch (``ToolRegistry._call_inner``) invokes ``spec.fn(**kwargs)``
    and NEVER supplies a context argument — the registry's documented
    convention (see ``tools/autonomy.py``) is that a dispatched tool
    closes over ``registry.context`` instead of receiving it. A
    context-first function registered raw therefore dies on every call
    with ``TypeError: ... missing 1 required positional argument:
    'context'`` — which is exactly how the scheduled "finance alerts"
    and "finance digest" jobs failed on every run (Pass #75).
    """
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return False
    positional = [p for p in params if p.kind in (
        inspect.Parameter.POSITIONAL_ONLY,
        inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    return bool(positional and positional[0].name == "context"
                and positional[0].default is inspect.Parameter.empty)


class _ContextBoundRegistry:
    """Registry view binding the registry's context into context-first
    tool functions at registration time.

    Wraps each registered function that declares a required leading
    ``context`` parameter so it receives ``registry.context``
    resolved at call time — the equivalent of the closure-over-context
    pattern the scheduler bridge tools (``pulse``, ``briefing``, the
    ``__*_`` tools) are written with. Declared parameter metadata is
    untouched: the family's ``parameters=`` dicts never listed
    ``context`` (it is dispatcher-supplied), so a bound function's
    effective signature now matches its declared schema. Functions
    without a leading context parameter register unchanged.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.context = getattr(inner, "context", None)

    def _bind(self, fn: Any) -> Any:
        if fn is not None and _wants_context(fn):
            inner = self._inner

            @functools.wraps(fn)
            def _bound(*args: Any, **kwargs: Any) -> Any:
                # Resolve the context at CALL time, not registration
                # time: registry.context is the per-call copy when
                # one is live (loop_ctx turn_text/chat_key ride it,
                # profile-runtime Track B), so a finance tool sees
                # THIS turn's context. Binding the shared context
                # once at registration made loop_ctx invisible —
                # finance_send's money-intent gate read an empty
                # turn_text on every real turn (wave-21 suite queue).
                return fn(inner.context, *args, **kwargs)

            return _bound
        return fn

    def register(self, name: str, fn: Any = None, **meta: Any) -> Any:
        if fn is not None:
            return self._inner.register(name, self._bind(fn), **meta)
        decorator = self._inner.register(name, **meta)

        def _registering(func: Any) -> Any:
            return decorator(self._bind(func))

        return _registering

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def register(registry: Any) -> None:
    # Bind the app context into the context-first finance family (this
    # module's tools + the nomorals.finance.tools package below) — see
    # _ContextBoundRegistry. Without this, every registry dispatch of a
    # finance tool raised TypeError and the scheduled finance jobs
    # failed on every run.
    registry = _ContextBoundRegistry(registry)
    @registry.register(
        "finance_price",
        description=(
            "Get the current live price for a symbol — USE THIS for every "
            "price query (do NOT fetch price API URLs directly; many "
            "well-known endpoints like CoinDesk v1 are retired). "
            "Args: symbol (e.g. BTC, XAUUSD, AAPL), market (crypto|forex|stock, default crypto). "
            "Built-in fallback chain: Binance → CoinGecko (crypto), "
            "Yahoo → Stooq (stocks), Frankfurter (forex)."
        ),
        capability="network",
        parameters={
            "symbol": "str — trading symbol (e.g. BTC, XAUUSD)",
            "market": "str — crypto|forex|stock (default crypto)",
        },
    )
    def finance_price(context: Any, symbol: str, market: str = "crypto") -> dict[str, Any]:
        import importlib
        md = importlib.import_module("nomorals.integrations.market_data")
        _bind_price_store(context, md)
        return md.quote(symbol, market=market)

    @registry.register(
        "price_sources",
        description=(
            "Price/market-data source health (pass #91, the open-"
            "sources law applied to prices): the quote providers "
            "(Binance/Kraken/Coinbase/CoinGecko, Yahoo/Stooq, "
            "Frankfurter/open.er-api/ECB, gold-api, plus the keyed "
            "TwelveData/AlphaVantage/Finnhub upgrades) learn from "
            "real fetch outcomes — fresh / stale (a stale quote is "
            "its own evidence class) / failed / blocked / "
            "rate-limited / no-result counts, learned health and "
            "chain order. action=status | health (run the price "
            "health loop: one bounded real quote probe per keyless "
            "provider; keyed providers are never probed — quota)."
        ),
        capability="network",
        parameters={
            "action": "str — status|health (default status)",
        },
    )
    def price_sources(context: Any, *, action: str = "status") -> dict[str, Any]:
        import importlib
        md = importlib.import_module("nomorals.integrations.market_data")
        _bind_price_store(context, md)
        act = (action or "status").strip().lower()
        if act == "health":
            return md.verify_price_sources()
        if act == "status":
            return md.price_source_status()
        return {"error": f"unknown action {act!r} — status|health"}

    @registry.register(
        "finance_analyze",
        description=(
            "Analyze a symbol: regime, indicators, trade idea. "
            "Args: symbol (e.g. BTC/USDT), market (crypto|stock|forex), "
            "timeframe (e.g. 1h, 1d)."
        ),
        capability="network",
        parameters={
            "symbol": "str — trading symbol",
            "market": "str — crypto|stock|forex (default crypto)",
            "timeframe": "str — bar timeframe (default 1h)",
        },
    )
    def finance_analyze(context: Any, symbol: str, market: str = "crypto",
                        timeframe: str = "1h") -> dict[str, Any]:
        expert = _expert_class()(context)
        report = expert.analyze(symbol, market=market, timeframe=timeframe)
        return report.to_dict() if hasattr(report, "to_dict") else {"result": str(report)}

    @registry.register(
        "finance_signal",
        description=(
            "Get a trading signal for a symbol (long/short/neutral with "
            "confidence). Args: symbol, market, timeframe."
        ),
        capability="network",
        parameters={
            "symbol": "str — crypto|stock|forex (default crypto)",
            "timeframe": "str — bar timeframe (default 1h)",
        },
    )
    def finance_signal(context: Any, symbol: str, market: str = "crypto",
                       timeframe: str = "1h") -> dict[str, Any]:
        expert = _expert_class()(context)
        sig = expert.signal(symbol, market=market, timeframe=timeframe)
        return sig.to_dict() if hasattr(sig, "to_dict") else {"result": str(sig)}

    @registry.register(
        "finance_backtest",
        description=(
            "Backtest a strategy on historical data. Args: symbol, market, "
            "timeframe, strategy name."
        ),
        capability="network",
        parameters={
            "symbol": "str — trading symbol",
            "market": "str — crypto|stock|forex (default crypto)",
            "timeframe": "str — bar timeframe (default 1h)",
            "strategy": "str — strategy name (default trend)",
        },
    )
    def finance_backtest(context: Any, symbol: str, market: str = "crypto",
                         timeframe: str = "1h",
                         strategy: str = "trend") -> dict[str, Any]:
        expert = _expert_class()(context)
        summary = expert.backtest(symbol, market=market, timeframe=timeframe,
                                  strategy=strategy)
        return summary.to_dict() if hasattr(summary, "to_dict") else {"result": str(summary)}

    @registry.register(
        "currency_convert",
        description=(
            "Convert an amount between currencies — USE THIS for every "
            "currency conversion (do NOT fetch FX API URLs directly; "
            "do NOT do the arithmetic from a remembered rate). "
            "Args: amount (number, e.g. 100), from_currency (e.g. USD), "
            "to_currency (e.g. NGN). Fiat and crypto (BTC, ETH…) both "
            "work. Free keyless rates (ExchangeRate-API first, "
            "fawazahmed0 for crypto), cached up to 24 h; a stale cached "
            "rate is labelled approximate, never served silently. "
            "Returns the converted amount, the rate, its source and "
            "rate date, and a plain-text answer."
        ),
        capability="network",
        parameters={
            "amount": "float — amount to convert (e.g. 100)",
            "from_currency": "str — source currency code (e.g. USD)",
            "to_currency": "str — target currency code (e.g. NGN)",
        },
    )
    def currency_convert(amount: float, from_currency: str,
                         to_currency: str) -> dict[str, Any]:
        from ..finance.fx_rates import FxUnavailable, convert_amount

        try:
            conv = convert_amount(float(amount), str(from_currency),
                                  str(to_currency))
        except FxUnavailable as exc:
            return {"error": str(exc), "amount": amount,
                    "from": from_currency, "to": to_currency}
        except (TypeError, ValueError) as exc:
            return {"error": f"bad conversion request: {exc}",
                    "amount": amount, "from": from_currency,
                    "to": to_currency}
        return conv.to_dict()

    @registry.register(
        "finance_macro",
        description=(
            "The live macro wind for gold/trading: DXY (dollar index) "
            "and US10Y (10-year yield) latest values with timestamps "
            "and sources, the trinity bias, plus the desk equity curve "
            "from the trading journal. Use it before answering any "
            "macro question — never quote DXY/US10Y from memory. "
            "A missing leg is reported as missing, never invented."
        ),
        capability="network",
        parameters={},
    )
    def finance_macro(context: Any) -> dict[str, Any]:
        expert = _expert_class()(context)
        report = expert.macro_report()
        return report.to_dict() if hasattr(report, "to_dict") else {
            "result": str(report)}

    @registry.register(
        "finance_journal",
        description=(
            "Trading-journal integrity verbs (wave-14G): action "
            "inspect|quarantine|repair|restore|equity. Inspect is a "
            "read-only audit naming every corrupt line; quarantine/"
            "repair move corrupt lines to a sidecar (nothing is ever "
            "deleted, owner data preserved byte-exact); restore "
            "appends a quarantine sidecar back (needs "
            "quarantine_path); equity returns the desk equity curve. "
            "limit=0 means unbounded (owner override)."
        ),
        capability="fs.write",
        parameters={
            "action": "str — inspect|quarantine|repair|restore|equity",
            "quarantine_path": "str — sidecar path for restore",
            "limit": "int — corrupt entries / equity points bound (0=all)",
            "include_repaired": "bool — restore repaired entries too",
        },
    )
    def finance_journal(context: Any, action: str = "inspect",
                        quarantine_path: str = "",
                        limit: int | None = None,
                        include_repaired: bool = False) -> dict[str, Any]:
        from ..finance import trading_journal as tj

        settings = getattr(context, "settings", None)
        verb = (action or "inspect").strip().lower()
        if verb == "inspect":
            return tj.inspect_journal(
                settings=settings,
                limit=100 if limit is None else limit)
        if verb == "quarantine":
            return tj.quarantine_corrupt(settings=settings)
        if verb == "repair":
            return tj.repair_journal(settings=settings)
        if verb == "restore":
            if not quarantine_path:
                return {"ok": False, "verb": "restore",
                        "error": "quarantine_path is required"}
            return tj.restore_quarantine(
                quarantine_path, settings=settings,
                include_repaired=include_repaired)
        if verb == "equity":
            return {"ok": True, "verb": "equity",
                    **tj.equity_curve(
                        settings=settings,
                        limit=500 if limit is None else limit)}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["inspect", "quarantine", "repair",
                            "restore", "equity"]}

    # Expense tracking + conversational budgeting (Naira-first). Lives in
    # nomorals/finance/; registered here alongside the market tools.
    from ..finance.tools import register as _register_finance_tools

    _register_finance_tools(registry)
