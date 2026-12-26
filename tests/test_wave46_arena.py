"""Wave 46 arena saga: generated seasonal story arc crossing
departments, player stances, NPC relationships/memory, reputation
+ generated titles, exactly-once rewards, tick hook + menu surface.
Tmp dirs + fake credit legs only; no network."""
from datetime import datetime, timezone

import pytest

from nomorals.arena import SAGA_COMMAND_INTENTS, Arena, declared_saga_commands, dispatch_saga
from nomorals.arena.config import resolve_config
from nomorals.arena.wave46_saga import (
    advance_saga,
    choose_stance,
    ensure_saga_slice,
    generate_saga,
    npc_greeting,
    npc_memory_view,
    reputation_view,
    resolve_saga_policy,
    saga_department_brief,
    saga_menu_payloads,
    saga_view,
    title_for,
)

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400.0


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def _cfg(**saga):
    cfg = resolve_config({})
    if saga:
        cfg["saga"] = saga
    return cfg


class FakeCredit:
    """Canonical-ledger stand-in: dedupes by op id, can refuse
    (earn cap) on demand.  Records every leg it was asked for."""

    def __init__(self, refuse=False):
        self.refuse = refuse
        self.paid = {}
        self.calls = []

    def __call__(self, tenant, member, amount, reason, ref, now,
                 op_id):
        self.calls.append(op_id)
        if op_id in self.paid:
            return True  # ledger replay: original receipt
        if self.refuse:
            return False
        self.paid[op_id] = (member, amount)
        return True


# ── generation: composed, seeded, tenant-shaped ──────────────────

def test_generation_is_seeded_and_crosses_departments():
    cfg = _cfg()
    a = generate_saga(T, cfg, {}, NOW, era=1)
    b = generate_saga(T, cfg, {}, NOW, era=1)
    assert a["title"] == b["title"] and a["id"] == b["id"]
    assert [c["title"] for c in a["chapters"]] == \
        [c["title"] for c in b["chapters"]]
    assert len(a["chapters"]) == 5
    depts = [c["department"] for c in a["chapters"]]
    assert len(set(depts)) >= 4  # crosses departments
    assert all(depts[i] != depts[i + 1] for i in range(4))
    assert depts[-1] in ("governance", "news")  # public finale
    titles = [c["title"] for c in a["chapters"]]
    assert len(set(titles)) == len(titles)
    for chapter in a["chapters"]:
        assert len(chapter["stances"]) == 3
        assert chapter["dilemma"] and chapter["npc_name"]
        assert chapter["reward"] > 0
    # a different tenant lives a different story
    other = generate_saga(T2, cfg, {}, NOW, era=1)
    assert other["id"] != a["id"]
    # tenant theme/regions shape the story, not a preset script
    lagos = resolve_config({"preset": "empire_wat"})
    saga = generate_saga(T, lagos, {}, NOW, era=1)
    assert saga["world"] == lagos["theme"]["world_name"]
    assert {c["region"] for c in saga["chapters"]} <= \
        set(lagos["regions"])


def test_generation_stars_the_living_cast():
    state = {"living": {
        "npcs": {f"npc-{i}": {"id": f"npc-{i}",
                              "name": f"Real Person{i}",
                              "role": "trader",
                              "role_label": "market trader",
                              "status": "active",
                              "faction": "fac-1"}
                 for i in range(8)},
        "factions": {"fac-1": {"id": "fac-1",
                               "name": "Golden Circle"}},
        "news": []}}
    saga = generate_saga(T, _cfg(), state, NOW, era=1)
    assert all(c["source"] == "living" for c in saga["cast"])
    assert {c["npc_name"] for c in saga["chapters"]} <= \
        {f"Real Person{i}" for i in range(8)}
    assert any(c["faction"] == "Golden Circle"
               for c in saga["chapters"])


def test_policy_is_clamped():
    pol = resolve_saga_policy({"saga": {"chapters": 99,
                                        "reward_base": -5,
                                        "era_chapter_days": 0}})
    assert pol["chapters"] == 9 and pol["reward_base"] == 0
    assert pol["era_chapter_days"] == 0.25
    assert resolve_saga_policy(None)["chapters"] == 5
    assert resolve_saga_policy({"saga": "junk"})["chapters"] == 5


# ── stances: once per chapter, equal pay, remembered ─────────────

def test_choose_stance_exactly_once_and_equal_pay():
    cfg, state, credit = _cfg(), {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    first = choose_stance(state, T, cfg, "111", "1", NOW,
                          credit=credit)
    assert first["ok"] and first["payout_status"] == "paid"
    # replay with a different stance: recorded choice stands,
    # no second leg, no reputation double-count
    replay = choose_stance(state, T, cfg, "111", "3", NOW,
                           credit=credit)
    assert replay["duplicate"] and replay["stance"] == \
        first["stance"]
    assert len(credit.paid) == 1
    rep = reputation_view(state, cfg, "111")
    assert rep["stances"] == 1
    # every stance pays the same: no pay-to-win choice
    amounts = set()
    for member, ref in (("222", "2"), ("333", "3")):
        out = choose_stance(state, T, cfg, member, ref, NOW,
                            credit=credit)
        amounts.add(out["reward"])
    assert amounts == {first["reward"]}
    # bad stance / bad member refused by name
    assert choose_stance(state, T, cfg, "444", "9", NOW,
                         credit=credit)["reason"] == "bad_stance"
    assert choose_stance(state, T, cfg, "group", "1", NOW,
                         credit=credit)["reason"] == "bad_member"


def test_earn_cap_refusal_parks_and_tick_retries():
    cfg, state = _cfg(), {}
    credit = FakeCredit(refuse=True)
    advance_saga(state, T, cfg, NOW, credit=credit)
    out = choose_stance(state, T, cfg, "111", "1", NOW,
                        credit=credit)
    assert out["payout_status"] == "pending"
    slice_ = ensure_saga_slice(state)
    assert len(slice_["pending_payouts"]) == 1
    op_id = slice_["pending_payouts"][0]["op_id"]
    # cap lifts: the tick settles the same op id, exactly once
    credit.refuse = False
    settled = advance_saga(state, T, cfg, NOW + 3600, credit=credit)
    assert settled["settled_payouts"][0]["op_id"] == op_id
    assert slice_["pending_payouts"] == []
    again = advance_saga(state, T, cfg, NOW + 7200, credit=credit)
    assert again["settled_payouts"] == []
    assert list(credit.paid) == [op_id]


def test_npc_memory_warmth_grudge_and_repair():
    cfg, state, credit = _cfg(), {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    saga = ensure_saga_slice(state)["current"]
    chapter = saga["chapters"][0]
    favoured = max(chapter["stances"],
                   key=lambda s: s["npc_warmth"])
    crossed = min(chapter["stances"],
                  key=lambda s: s["npc_warmth"])
    friend = choose_stance(state, T, cfg, "111", favoured["id"],
                           NOW, credit=credit)
    assert friend["npc"]["warmth"] == 3
    greet = npc_greeting(state, chapter["npc_id"],
                         chapter["npc_name"], "111")
    assert "haven't forgotten" in greet or "My friend" in greet
    foe = choose_stance(state, T, cfg, "222", crossed["id"], NOW,
                        credit=credit)
    assert foe["npc"]["warmth"] < 0 and foe["npc"]["grudges"] == 1
    cold = npc_greeting(state, chapter["npc_id"],
                        chapter["npc_name"], "222")
    assert "I remember" in cold
    stranger = npc_greeting(state, chapter["npc_id"],
                            chapter["npc_name"], "999")
    assert "new face" in stranger
    view = npc_memory_view(state, "111")
    assert view["people"][0]["memories"][0]["text"].startswith(
        "you chose to")
    # warmth decays by days away; grudges do not decay on a timer
    advance_saga(state, T, cfg, NOW + 2 * DAY, credit=credit)
    people = {p["name"]: p for p in
              npc_memory_view(state, "222")["people"]}
    assert people[chapter["npc_name"]]["grudges"] == 1
    friend_now = npc_memory_view(state, "111")["people"][0]
    assert friend_now["warmth"] == 1  # 3 - 2 days


# ── reputation + generated titles ────────────────────────────────

def test_titles_are_generated_from_axis_tier_and_place():
    cfg = _cfg()
    assert title_for({"civic": 0, "market": 0, "shadow": 0,
                      "heart": 0}, cfg)["title"] == "Newcomer"
    broker = title_for({"market": 12}, cfg, region="South")
    assert broker["title"] == "Broker of South"
    assert broker["next"]["points_needed"] == 8
    legend = title_for({"heart": 40}, cfg)
    assert legend["title"].startswith("Legendary Champion of")
    infamous = title_for({"shadow": -12}, cfg, region="North")
    assert infamous["title"] == "Knife of North"
    # progression through play: stances earn titles into history
    state, credit = {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    saga = ensure_saga_slice(state)["current"]
    for i, chapter in enumerate(saga["chapters"]):
        at = NOW + i * 2 * DAY
        advance_saga(state, T, cfg, at, credit=credit)
        # always the most market-heavy stance available
        stance = max(chapter["stances"],
                     key=lambda s: s["deltas"].get("market", 0))
        out = choose_stance(state, T, cfg, "111", stance["id"],
                            at, credit=credit)
        assert out["ok"], out
    rep = reputation_view(state, cfg, "111")
    assert rep["stances"] == 5 and rep["renown"] >= 15
    assert rep["titles_earned"]  # crossed at least one tier
    assert rep["rank"] == 1


# ── lifecycle: close bends world, finale from aggregate ──────────

def test_chapter_close_news_culture_and_finale():
    cfg = _cfg()
    state = {"living": {"npcs": {}, "factions": {}, "news": [],
                        "stats": {"news_published": 0}}}
    credit = FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    saga = ensure_saga_slice(state)["current"]
    # whole room takes stance 1 in every chapter
    for i in range(5):
        at = NOW + i * 2 * DAY
        advance_saga(state, T, cfg, at, credit=credit)
        for member in ("111", "222"):
            out = choose_stance(state, T, cfg, member, "1", at,
                                credit=credit)
            assert out["ok"], out
    end = advance_saga(state, T, cfg, NOW + 10 * DAY,
                       credit=credit)
    kinds = [e["kind"] for e in end["events"]]
    assert "saga_finale" in kinds
    slice_ = ensure_saga_slice(state)
    assert slice_["current"] is None
    history = slice_["history"]
    assert len(history) == 1
    assert history[0]["outcome"]["participation"] == 10
    assert history[0]["outcome"]["kind"] in (
        "reform", "prosperity", "shadow_ascendancy",
        "peoples_triumph")
    # finale regulars: commemorative title + bonus leg, once
    rep = reputation_view(state, cfg, "111")
    assert rep["commemorative"] and rep["sagas"] == 1
    finale_ops = [op for op in credit.paid if ":finale:" in op]
    assert len(finale_ops) == 2
    # chapter closes made the living news + bent culture, bounded
    assert any(n["kind"] == "saga"
               for n in state["living"]["news"])
    weights = state["culture"]["weights"]
    assert weights and all(0.2 <= w <= 3.0
                           for w in weights.values())
    # replaying the finale moment advances nothing twice
    replay = advance_saga(state, T, cfg, NOW + 10 * DAY,
                          credit=credit)
    assert "saga_finale" not in [e["kind"]
                                 for e in replay["events"]]
    assert len([op for op in credit.paid
                if ":finale:" in op]) == 2


def test_quiet_finale_and_catchup_digest():
    cfg, state, credit = _cfg(), {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    # nobody plays; return after the whole era
    out = advance_saga(state, T, cfg, NOW + 11 * DAY,
                       credit=credit)
    saga_notes = [n for n in out["notify"]
                  if n["kind"] == "arena_saga"]
    # one digest + finale, not a chapter-by-chapter flood
    assert len(saga_notes) <= 2
    assert any("While you were away" in n["text"]
               for n in saga_notes)
    history = ensure_saga_slice(state)["history"]
    assert history[0]["outcome"]["kind"] == "quiet"


def test_department_brief_read_seam():
    cfg, state, credit = _cfg(), {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    saga = ensure_saga_slice(state)["current"]
    dept = saga["chapters"][0]["department"]
    brief = saga_department_brief(state, dept)
    assert brief["active"] and brief["leaning"] is None
    choose_stance(state, T, cfg, "111", "2", NOW, credit=credit)
    brief = saga_department_brief(state, dept)
    assert brief["stances_taken"] == 1 and brief["leaning"]
    other = next(d for d in ("quests", "markets", "land")
                 if d != dept)
    assert saga_department_brief(state, other)["active"] is False


# ── arena integration: tick hook, dispatch, menus, isolation ─────

def test_tick_hook_genesis_and_duplicate_slot(arena):
    out = arena.tick(T, now=NOW, slot=100)
    assert out["hooks"]["saga"]["ok"]
    assert not out["hook_errors"]
    kinds = [e["kind"] for e in out["events"]]
    assert "saga_started" in kinds
    assert "saga_chapter_opened" in kinds
    saga_notes = [n for n in out["notify"]
                  if n["kind"] == "arena_saga"]
    assert len(saga_notes) == 2
    assert all(n["event_key"].startswith("arena:saga:")
               for n in saga_notes)
    dup = arena.tick(T, now=NOW + 60, slot=100)
    assert dup["hooks"]["saga"]["duplicate"]
    assert not [e for e in dup["events"]
                if e["kind"].startswith("saga_")]
    assert not [n for n in dup["notify"]
                if n["kind"] == "arena_saga"]


def test_dispatch_surface_money_and_menus(arena):
    arena.tick(T, now=NOW, slot=200)
    view = dispatch_saga(arena, T, "111", "", now=NOW)
    assert view["ok"] and "chapter 1/5" in view["plain"]
    actions = view["menu"]["actions"]
    assert [a["id"] for a in actions[:3]] == [
        "saga_choose_1", "saga_choose_2", "saga_choose_3"]
    assert "Reply with a number" in view["menu"]["numbered"]
    assert view["menu"]["whatsapp"] and view["menu"]["telegram"]
    before = arena.economy.balance(T, "111")
    chose = dispatch_saga(arena, T, "111", "choose", ["1"],
                          op_id="saga-c1", now=NOW)
    assert chose["ok"] and chose["payout_status"] == "paid"
    assert arena.economy.balance(T, "111") == \
        before + chose["reward"]
    # receipt replay + fresh-op replay both pay nothing twice
    for op in ("saga-c1", "saga-c2"):
        again = dispatch_saga(arena, T, "111", "choose", ["2"],
                              op_id=op, now=NOW)
        assert again["duplicate"]
    assert arena.economy.balance(T, "111") == \
        before + chose["reward"]
    rep = dispatch_saga(arena, T, "111", "rep", now=NOW)
    assert "renown" in rep["plain"]
    npc = dispatch_saga(arena, T, "111", "npc", now=NOW)
    assert "🧠" in npc["plain"]
    hist = dispatch_saga(arena, T, "111", "history", now=NOW)
    assert hist["ok"]
    bad = dispatch_saga(arena, T, "111", "dance", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_verb"
    # declared intents are data the integrator can route
    names = {c["name"] for c in declared_saga_commands()}
    assert names == {c["name"] for c in SAGA_COMMAND_INTENTS}
    assert "arena_saga_choose" in names


def test_season_bound_saga_resolves_with_season(arena):
    arena.start_season(T, "boss", "group_admin", now=NOW)
    arena.tick(T, now=NOW + 60, slot=300)
    view = dispatch_saga(arena, T, "111", "", now=NOW + 120)
    assert view["view"]["season_number"] == 1
    chose = dispatch_saga(arena, T, "111", "choose", ["1"],
                          op_id="season-c1", now=NOW + 120)
    assert chose["ok"]
    # season closes in the core; next tick finales the saga and
    # an era saga takes over — the world never stops living
    arena.close_season(T, "boss", "group_admin", now=NOW + DAY)
    out = arena.tick(T, now=NOW + DAY + 60, slot=301)
    kinds = [e["kind"] for e in out["events"]]
    assert "saga_finale" in kinds and "saga_started" in kinds
    hist = dispatch_saga(arena, T, "111", "history",
                         now=NOW + DAY + 120)
    assert hist["result"]["history"][0]["season_number"] == 1


def test_tenant_isolation(arena):
    arena.tick(T, now=NOW, slot=400)
    arena.tick(T2, now=NOW, slot=400)
    dispatch_saga(arena, T, "111", "choose", ["1"],
                  op_id="iso-1", now=NOW)
    rep_other = dispatch_saga(arena, T2, "111", "rep", now=NOW)
    assert rep_other["result"]["stances"] == 0
    npc_other = dispatch_saga(arena, T2, "111", "npc", now=NOW)
    assert "Nobody" in npc_other["plain"]
    view_a = dispatch_saga(arena, T, "111", "", now=NOW)["view"]
    view_b = dispatch_saga(arena, T2, "111", "", now=NOW)["view"]
    assert view_a["saga"] != view_b["saga"]


def test_menu_payloads_bounded():
    cfg, state, credit = _cfg(), {}, FakeCredit()
    advance_saga(state, T, cfg, NOW, credit=credit)
    view = saga_view(state, cfg, "111", NOW)
    payloads = saga_menu_payloads(view)
    assert len(payloads["actions"]) <= 10  # WA list bound
    for action in payloads["actions"]:
        assert len(f"arena:{action['id']}".encode()) <= 64
