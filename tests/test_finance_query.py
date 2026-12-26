"""Wave-117 finance_query composition over fake rungs."""
from nomorals.tools.finance import finance_query, format_finance_query


class _MD:
    def quote(self, symbol, market="crypto"):
        return {"symbol": symbol, "price": 100.0, "currency": "USDT",
                "change_pct_24h": 1.5, "source": "binance",
                "freshness": "stale"}
    def price_source_status(self):
        return {"sources": [{"source": f"s{i}", "health": "fresh",
                "ok": i, "fail": 0, "stale": 0} for i in range(12)],
                "chains": {"crypto": ["binance"]}}
    def verify_price_sources(self):
        return {"checked": 3, "verified_live": 2}

class _Rep:
    def __init__(self, d): self._d = d
    def to_dict(self): return self._d

class _Expert:
    def analyze(self, symbol, market="crypto", timeframe="1h"):
        return _Rep({"symbol": symbol, "summary": "range"})
    def signal(self, symbol, market="crypto", timeframe="1h"):
        return _Rep({"direction": "long", "confidence": 0.7})
    def backtest(self, symbol, market="crypto", timeframe="1h", strategy="trend"):
        return _Rep({"strategy": strategy, "trades": 4})
    def macro_report(self):
        return _Rep({"bias": "dollar soft"})

def test_status_home_no_rungs():
    for a in ("status", "home"):
        out = finance_query(a)
        assert out["ok"] and "price" in out["actions"]
    assert "Finance:" in format_finance_query(finance_query("status"))

def test_price_freshness_preserved():
    out = finance_query("price", symbol="btc", market_data=_MD())
    assert out["result"]["freshness"] == "stale"
    assert "stale" in format_finance_query(out)

def test_sources_paged():
    out = finance_query("sources", limit=5, offset=5, market_data=_MD())
    page = out["sources"]
    assert [r["source"] for r in page["rows"]] == [f"s{i}" for i in range(5, 10)]
    assert (page["count"], page["total"], page["has_more"]) == (5, 12, True)

def test_expert_actions():
    e = _Expert()
    assert finance_query("analyze", symbol="BTC", expert=e)["result"]["summary"] == "range"
    assert "long" in format_finance_query(finance_query("signal", symbol="BTC", expert=e))
    assert finance_query("backtest", symbol="BTC", expert=e)["result"]["trades"] == 4
    assert finance_query("macro", expert=e)["result"]["bias"] == "dollar soft"
    assert finance_query("health", market_data=_MD())["result"]["checked"] == 3

def test_bad_input_before_network():
    for kw in ({"action": "nope"}, {"action": "price"},
               {"action": "price", "symbol": "BTC", "market": "x"},
               {"action": "signal", "symbol": "BTC", "timeframe": "7y"},
               {"action": "sources", "limit": True},
               {"action": "sources", "offset": -1}):
        out = finance_query(**kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw

def test_upstream_named():
    class Boom:
        def quote(self, symbol, market="crypto"): raise RuntimeError("all down")
    out = finance_query("price", symbol="BTC", market_data=Boom())
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "all down" in format_finance_query(out)

def test_error_dict_upstream():
    class Err:
        def quote(self, symbol, market="crypto"): return {"error": "no pair"}
    out = finance_query("price", symbol="ZZZ", market_data=Err())
    assert not out["ok"] and out["error_kind"] == "upstream"
