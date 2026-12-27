"""Wave 124: deals_query composition over marketplace organ."""
from nomorals.tools.deals import deals_query, format_deals_query


class _Row:
    def __init__(self, i): self.i = i
    def to_dict(self):
        return {"title": f"phone {self.i}", "price": 1000 + self.i,
                "site": "jumia"}


class _Engine:
    async def scan_category(self, query, sites=None, max_price=None):
        return [_Row(i) for i in range(12)]
    async def get_steals(self, threshold=70, limit=20):
        return [_Row(i) for i in range(limit)]
    def list_watchlists(self, user_id):
        return [{"product_url": "https://x/1", "target_price": 5}]


def test_status_and_sites_paged():
    out = deals_query("status")
    assert out["ok"] and "jumia" in out["sites"]
    assert "Deals ready" in format_deals_query(out)
    p1 = deals_query("sites", limit=4)
    p2 = deals_query("sites", limit=4, offset=4)
    assert p1["has_more"] and not set(p1["sites"]) & set(p2["sites"])
    assert p1["total"] == 10


def test_scan_paged_no_repeat():
    eng = _Engine()
    p1 = deals_query("scan", query="phone", limit=5, engine=eng)
    p2 = deals_query("scan", query="phone", limit=5, offset=5,
                     engine=eng)
    t1 = {r["title"] for r in p1["results"]}
    t2 = {r["title"] for r in p2["results"]}
    assert len(t1) == 5 and not t1 & t2 and p1["has_more"]
    assert "phone 0" in format_deals_query(p1)


def test_steals_and_watchlist():
    eng = _Engine()
    out = deals_query("steals", limit=3, engine=eng)
    assert out["ok"] and out["count"] == 3
    wl = deals_query("watchlist", user_id="ada", engine=eng)
    assert wl["ok"] and wl["count"] == 1


def test_validation_before_network():
    assert deals_query("nope")["error_kind"] == "bad_input"
    assert not deals_query("scan")["ok"]
    assert not deals_query("scan", query="x", sites=["nope"])["ok"]
    assert not deals_query("sites", limit=True)["ok"]
    assert not deals_query("sites", limit=0)["ok"]
    assert not deals_query("track", url="https://x")["ok"]
    assert not deals_query("watchlist")["ok"]
    assert not deals_query("price_history")["ok"]


def test_sites_string_form():
    eng = _Engine()
    out = deals_query("scan", query="phone", sites="jumia,konga",
                      limit=2, engine=eng)
    assert out["ok"] and out["count"] == 2


def test_upstream_named_not_faked():
    class Boom:
        async def scan_category(self, *a, **k):
            raise RuntimeError("market down")
    out = deals_query("scan", query="phone", engine=Boom())
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "market down" in out["error"]


def test_legacy_deals_shape_kept():
    import asyncio

    from nomorals.tools.deals import deals
    out = asyncio.run(deals("scan", query="phone", _engine=_Engine()))
    assert out["results_count"] == 12 and len(out["results"]) == 12
