"""Free-caps: living world/economy cage caps removed or dynamic.

Owner order: system should be free. Cage caps (worlds, entities,
steps, page size, order/bulk/inventory/clan/upgrade size caps)
default unlimited or scaled; anti-farm mint invariants (faucet,
assassin loot, kidnap ransom) stay named and bounded.
"""
from nomorals.tools import living_economy as econ
from nomorals.tools.living_world import living_world


def test_worlds_and_entities_uncapped_by_default(tmp_path):
    store = str(tmp_path / "w.json")
    for i in range(70):  # old MAX_WORLDS was 64
        r = living_world(action="create", world=f"w{i}",
                         _store_path=store)
        assert r["ok"], r
    for i in range(300):  # old MAX_ENTITIES was 256
        r = living_world(action="spawn", world="w0", entity=f"e{i}",
                         _store_path=store)
        assert r["ok"], r


def test_steps_and_limit_beyond_old_caps(tmp_path):
    store = str(tmp_path / "w.json")
    assert living_world(action="create", world="a",
                        _store_path=store)["ok"]
    r = living_world(action="tick", world="a", steps=500,
                     _store_path=store)
    assert r["ok"], r  # old MAX_STEPS was 100
    r = living_world(action="feed", world="a", limit=500,
                     _store_path=store)
    assert r["ok"], r  # old page limit was 100


def test_economy_cage_caps_raised_or_free():
    assert econ.MAX_BULK_QTY >= 10_000
    assert econ.MAX_INVENTORY_PER_ITEM >= 100_000
    assert econ.MAX_UNIT_QTY >= 100_000
    assert econ.CLAN_MAX_MEMBERS >= 10_000
    assert econ.ALLIANCE_MAX_CLANS >= 1_000
    assert econ.BUSINESS_MAX_PER_SLUG >= 1_000
    assert econ.UPGRADE_MAX_LEVEL >= 100
    assert econ.PETROLEUM_RIG_CAP_PER_COUNTRY >= 1_000
    assert econ.MAX_ORDER_NGN >= 5_000_000_000
    assert econ.MAX_LEVERAGE >= 20


def test_antifarm_invariants_stay_named_and_bounded():
    # Mint faucets stay bounded: removing them farms infinite money.
    assert 0 < econ.FAUCET_CAP_NGN_DAY <= 1_000_000
    assert econ.ASSASSIN_MAX_LOSS_PCT_NET <= 25
    for tier in econ.ASSASSIN_TIERS.values():
        assert tier["loot_cap_ngn"] < tier["cost_ngn"]
    assert econ.KIDNAP_RANSOM_CAP_NGN * \
        econ.KIDNAP_RANSOM_RECEIVED_PCT // 100 < econ.KIDNAP_COST_NGN


def test_knob_can_recap_worlds(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_LIVING_WORLD_MAX_WORLDS", "2")
    store = str(tmp_path / "w.json")
    assert living_world(action="create", world="a",
                        _store_path=store)["ok"]
    assert living_world(action="create", world="b",
                        _store_path=store)["ok"]
    r = living_world(action="create", world="c", _store_path=store)
    assert not r["ok"] and "NM_LIVING_WORLD_MAX_WORLDS" in r["error"]
