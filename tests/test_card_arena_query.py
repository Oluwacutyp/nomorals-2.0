"""Wave 113: card_arena_query composition over the card arena organ."""
from nomorals.tools.card_arena import (card_arena_query,
                                       format_card_arena_query)


def _card(i):
    return {"card_id": f"anilist:{i}", "name": f"C{i}", "tier": 1,
            "rarity": "common", "value_coins": 40,
            "source": "AniList"}


class _Svc:
    def search(self, query, limit):
        rows = [_card(i) for i in range(6)]
        return {"ok": True, "action": "search", "query": query,
                "cards": rows[:limit], "text": "x"}

    def card(self, ref):
        return {"ok": True, "action": "card", "card": _card(40),
                "text": "C40"}

    def pack(self, player):
        return {"ok": True, "action": "pack", "player": player,
                "cards": [_card(1)], "coins_left": 400,
                "text": "pack"}

    def collection(self, player, limit):
        rows = [{**_card(i), "instance_id": f"i{i}"}
                for i in range(5)]
        return {"ok": True, "action": "collection",
                "player": player, "cards": rows[:limit],
                "total": 5, "value_coins": 200, "text": "coll"}

    def profile(self, player):
        return {"ok": True, "action": "profile", "player": player,
                "joined": True, "coins": 400, "text": "prof"}

    def trade(self, player, sub, partner, give, want, trade_id):
        if sub == "list":
            rows = [{"trade_id": f"t{i}", "give_name": "A",
                     "want_name": "B"} for i in range(3)]
            return {"ok": True, "action": "trade", "sub": "list",
                    "player": player, "trades": rows, "text": "3"}
        return {"ok": True, "action": "trade", "sub": sub,
                "trade": {"trade_id": trade_id or "t9"},
                "text": "done"}


class _Down(_Svc):
    def search(self, query, limit):
        return {"ok": False, "error_kind": "rung_failed",
                "error": "AniList down; no card invented"}

    def pack(self, player):
        return {"ok": False, "error_kind": "refused",
                "error": "not enough coins"}


def test_search_paged_probe_has_more():
    out = card_arena_query("search", query="Luffy", limit=2,
                           service=_Svc())
    assert out["ok"] and out["count"] == 2
    assert out["has_more"] is True and out["total_is_floor"] is True
    p2 = card_arena_query("search", query="Luffy", limit=2,
                          offset=4, service=_Svc())
    assert [c["name"] for c in p2["cards"]] == ["C4", "C5"]
    assert p2["has_more"] is False


def test_collection_paged_total_known():
    out = card_arena_query("collection", player="Anu", limit=2,
                           offset=4, service=_Svc())
    assert out["total"] == 5 and out["count"] == 1
    assert out["cards"][0]["instance_id"] == "i4"
    assert "1 of 5" in format_card_arena_query(out)


def test_trades_paged_and_trade_passthrough():
    out = card_arena_query("trades", player="Anu", limit=2,
                           offset=2, service=_Svc())
    assert [t["trade_id"] for t in out["trades"]] == ["t2"]
    assert "A for B" in format_card_arena_query(
        card_arena_query("trades", player="Anu", service=_Svc()))
    out = card_arena_query("trade", player="Anu", sub="accept",
                           trade_id="t1", service=_Svc())
    assert out["ok"] and out["sub"] == "accept"


def test_tiers_status_home_no_network():
    out = card_arena_query("tiers", limit=2, offset=2)
    assert out["total"] == 4 and out["has_more"] is False
    assert out["tiers"][-1]["rarity"] == "common"
    assert "legendary" in format_card_arena_query(
        card_arena_query("tiers"))
    for action in ("status", "home"):
        out = card_arena_query(action)
        assert out["ok"] and "pack" in out["actions"]
        assert out["pack_size"] == 3 and "AniList" in out["source"]


def test_card_pack_profile_passthrough():
    assert card_arena_query("card", ref="anilist:40",
                            service=_Svc())["card"]["name"] == "C40"
    assert card_arena_query("pack", player="Anu",
                            service=_Svc())["coins_left"] == 400
    assert card_arena_query("profile", player="Anu",
                            service=_Svc())["joined"] is True


def test_bad_input_before_network():
    for kwargs in ({"action": "nope"},
                   {"action": "search"},
                   {"action": "card", "ref": "luffy"},
                   {"action": "pack"},
                   {"action": "collection", "player": "  "},
                   {"action": "trade", "player": "Anu",
                    "sub": "offer"},
                   {"action": "trade", "player": "Anu",
                    "sub": "accept"},
                   {"action": "trade", "player": "Anu",
                    "sub": "steal"},
                   {"action": "tiers", "limit": True},
                   {"action": "tiers", "limit": 0},
                   {"action": "tiers", "offset": -1}):
        out = card_arena_query(service=_Svc(), **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs


def test_error_kinds_preserved():
    out = card_arena_query("search", query="x", service=_Down())
    assert not out["ok"] and out["error_kind"] == "upstream"
    out = card_arena_query("pack", player="Anu", service=_Down())
    assert not out["ok"] and out["error_kind"] == "refused"
