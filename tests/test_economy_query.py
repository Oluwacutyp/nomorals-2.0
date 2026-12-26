"""Wave 179: economy parity composition."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.storage.db import Database
from nomorals.tools import economy as econ_tool
from nomorals.tools.economy import (economy_is_write, economy_query,
                                    format_economy_query)

KEY = "telegram-bot:-1001234567"


def _ctx(tmp_path):
    db = Database(":memory:")
    db.migrate()
    return SimpleNamespace(
        db=db, settings=SimpleNamespace(
            workspace_dir=str(tmp_path))), db


def _surface(ctx):
    return econ_tool._surface(ctx)


def test_catalogue_paged_nothing_touched(tmp_path):
    seen = []
    for offset in range(0, 18, 6):
        out = economy_query("actions", limit=6, offset=offset)
        assert out["ok"] and out["total"] == 18
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 18
    assert "pay" in out["post_only"]
    assert economy_is_write("buy") and economy_is_write("convert")
    assert not economy_is_write("balance")
    assert not economy_is_write("welcome")
    assert economy_is_write("welcome", "intro")
    assert "Economy actions:" in format_economy_query(
        economy_query("status", limit=3))
    assert "Provenance:" in format_economy_query(
        economy_query("status"))
    assert not economy_query("nope")["ok"]
    assert economy_query("balance")["error_kind"] == "unavailable"
    assert list(tmp_path.iterdir()) == []


def test_validation_before_touch(tmp_path):
    ctx, _db = _ctx(tmp_path)
    bad = [
        ("buy", {}), ("use", {"item": 3}),
        ("claim", {"group": "g"}),
        ("pay", {"group": "g", "target": "t", "amount": 0}),
        ("pay", {"group": "g", "target": "t", "amount": True}),
        ("pay", {"group": "g", "target": "t", "amount": 1.5}),
        ("convert", {"group": "g", "direction": "sideways",
                     "amount": 5}),
        ("convert", {"group": "g", "direction": "game",
                     "amount": -5}),
        ("welcome", {}), ("referral", {}), ("motw", {}),
        ("addbot", {"item": "everything", "bot": "devonbot"}),
        ("actions", {"limit": True}),
        ("actions", {"offset": -1}),
    ]
    for act, kw in bad:
        out = economy_query(act, context=ctx, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            (act, kw, out)
    assert list(tmp_path.iterdir()) == []


def test_balance_shop_buy_use_roundtrip(tmp_path):
    ctx, db = _ctx(tmp_path)
    from nomorals.games.engine import GameEngine
    eng = GameEngine(ctx, send=lambda chat, text: None)
    ctx._economy_query_holder = SimpleNamespace(
        context=ctx, _games_engine=eng)
    econ_tool.devon_earn(eng.store, db, 500, "seed")
    bal = economy_query("balance", context=ctx)
    assert bal["ok"] and bal["coins"] == 500, bal
    shop = economy_query("shop", context=ctx, limit=3, offset=3)
    assert shop["ok"] and shop["count"] == 3 and shop["has_more"]
    from nomorals.games.economy import dynamic_price
    expected = dynamic_price(80, db)
    buy = economy_query("buy", context=ctx, item="hint_scroll")
    assert buy["ok"] and buy["balance"] == 500 - expected, buy
    use = economy_query("use", context=ctx, item="hint_scroll")
    assert use["ok"] and use["remaining"] == 0, use
    again = economy_query("use", context=ctx, item="hint_scroll")
    assert not again["ok"] and again["error_kind"] == "refused"
    broke = economy_query("buy", context=ctx, item="keycard")
    assert not broke["ok"] and broke["error_kind"] == "refused"
    assert economy_query("balance", context=ctx)["coins"] == \
        500 - expected
    wallet = economy_query("wallet", context=ctx)
    assert wallet["ok"] and wallet["player"] == "devon:devon"


def test_group_quests_claim_pay(tmp_path):
    ctx, _db = _ctx(tmp_path)
    surface = _surface(ctx)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="hi")
    econ = surface.economy
    for _i in range(3):
        econ.record_activity(KEY, "55", "helpful_answer",
                             now=time.time())
    # seed sparks directly through the ledger organ
    econ.award(KEY, "55", 200, "seed") \
        if hasattr(econ, "award") else None
    quests = economy_query("quests", context=ctx, group=KEY,
                           player="telegram:55", limit=2)
    assert quests["ok"] and quests["count"] == 2, quests
    assert quests["total"] >= 2 and quests["has_more"]
    claim = economy_query("claim", context=ctx, group=KEY,
                          player="telegram:55", quest="helpful_3")
    assert claim["ok"] and claim["amount"] == 30, claim
    dup = economy_query("claim", context=ctx, group=KEY,
                        player="telegram:55", quest="helpful_3")
    assert not dup["ok"] and dup["error_kind"] == "refused"
    before = econ.balance(KEY, "55")
    pay = economy_query("pay", context=ctx, group=KEY,
                        player="telegram:55", target="77", amount=10)
    assert pay["ok"], pay
    assert econ.balance(KEY, "55") == before - 10
    ghost = economy_query("pay", context=ctx, group="no-such-group",
                          player="telegram:55", target="77",
                          amount=10)
    assert ghost["error_kind"] == "not_found"
    nobody = economy_query("pay", context=ctx, group=KEY,
                           player="telegram:55", target="ghost",
                           amount=10)
    assert nobody["error_kind"] == "not_found"


def test_gems_convert_and_growth_reads(tmp_path):
    ctx, db = _ctx(tmp_path)
    surface = _surface(ctx)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    from nomorals.games import economy as game_econ
    game_econ.grant_gems(db, econ_tool.DEVON_PLAYER_KEY, 10,
                         reason="test")
    surface.estate.credit_gems(KEY, "devon", 50, source="rent",
                               reason="test")
    gems = economy_query("gems", context=ctx, group=KEY)
    assert gems["ok"] and "game 💎" in gems["note"], gems
    conv = economy_query("convert", context=ctx, group=KEY,
                         direction="game_to_estate", amount=2)
    assert conv["ok"] and conv["estate_credited"] == 20, conv
    welcome = economy_query("welcome", context=ctx, group=KEY,
                            player="telegram:55", limit=2)
    assert welcome["ok"] and welcome["count"] == 2, welcome
    ref = economy_query("referral", context=ctx, group=KEY,
                        player="telegram:55")
    assert ref["ok"] and ref["code"], ref
    motw = economy_query("motw", context=ctx, group=KEY)
    assert motw["ok"], motw
    directory = economy_query("directory", context=ctx, limit=5)
    assert directory["ok"] and "total" in directory
    addbot = economy_query("addbot", context=ctx, bot="devonbot",
                           item="minimal")
    assert addbot["ok"] and "t.me/devonbot" in addbot["link"]


def test_organ_garbage_root_fixes(tmp_path):
    ctx, _db = _ctx(tmp_path)
    surface = _surface(ctx)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="hi")
    captured = {}

    class _Cap:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    econ_tool.register(_Cap())
    fn = captured["economy"]
    before = surface.economy.balance(KEY, "77")
    # bool/float amounts used to truncate to a real payment
    for amount in (True, 1.5, "10"):
        out = fn(action="pay", group=KEY, player="telegram:55",
                 target="77", amount=amount)
        assert not out["ok"] and "whole number" in out["error"], out
        out = fn(action="convert", group=KEY,
                 direction="game_to_estate", amount=amount)
        assert not out["ok"] and "whole number" in out["error"], out
    assert surface.economy.balance(KEY, "77") == before


def test_endpoint_reads_and_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_economy(
        req({"action": "actions", "limit": "5", "offset": "5"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 5 and out["total"] == 18
    with pytest.raises(HttpError) as exc:
        svc.h_devon_economy(req({"action": "pay", "group": "g",
                                 "target": "t", "amount": "5"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        svc.h_devon_economy(req({"action": "balance"}))
    assert exc.value.status == 503  # no db yet, never created
    assert not (tmp_path / "nomorals.db").exists()
    with pytest.raises(HttpError) as exc:
        svc.h_devon_economy(req(
            body={"action": "addbot", "bot": "devonbot",
                  "item": "bogus"}, command="POST"))
    assert exc.value.status == 400
