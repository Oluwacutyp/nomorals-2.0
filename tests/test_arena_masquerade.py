"""Masquerade ball department: generated masked night with
dance chemistry, whispered clues, unmasking guesses, favour
gifts, quest, finale reveal, hidden honour stages and
learning, composed behind the existing carnival door.
Tenant isolation, exactly-once, conserved money, anti-farm
caps, buttons on every reply incl. refusals, masks-only
privacy, no phone numbers.  Fake legs only (plus a fake
canonical ledger for the bound path); no network."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from nomorals.arena.carnival import CarnivalGrounds
from nomorals.arena.masquerade import (
    DANCE_STYLES,
    HONOUR_LINES,
    MasqueradeError,
    MasqueradeHall,
    audit_masquerade,
    generate_masquerade,
    learning_weights,
    masquerade_integrator_bundle,
    resolve_masquerade_policy,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc).timestamp()
HOUR = 3600
PHONE = "+2348012345678"
CFG = {"masquerade": {"duration_hours": 24, "round_hours": 8,
                      "rest_hours": 2, "entry_fee": 250,
                      "sponsor_seed": 6_000},
       "timezone": "Africa/Lagos", "locale": "en-NG"}
STYLE_FOR = {"bold": "daring", "graceful": "graceful",
             "witty": "witty"}


def assert_buttons(r):
    assert r["whatsapp"]["kind"] in ("buttons", "list")
    assert r["telegram"]["keyboard"]
    assert "1." in r["numbered"]
    assert r["actions"]
    for row in r["telegram"]["keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64


@pytest.fixture()
def hall():
    h = MasqueradeHall()
    for i, name in enumerate(("Ada", "Bola", "Chidi")):
        h.grant(T, name.lower(), 100_000, name=name,
                op_id=f"g{i}", now=NOW)
    h.view(T, "ada", now=NOW, cfg=CFG)
    return h


def edition(h, tenant=T):
    return h.state["tenants"][tenant]["current"]


def entered(h, member="ada", name="Ada", tenant=T, now=NOW):
    r = h.enter(tenant, member, name=name,
                op_id=f"enter-{tenant}-{member}", now=now)
    assert r["ok"], r["reply"]
    return r


# ── generation ───────────────────────────────────────────────────

def test_generated_not_preset_and_reproducible():
    a = generate_masquerade(T, 1, NOW, cfg=CFG)
    b = generate_masquerade(T, 1, NOW, cfg=CFG)
    other = generate_masquerade(T2, 1, NOW, cfg=CFG)
    edition2 = generate_masquerade(T, 2, NOW, cfg=CFG,
                                   past_names=[a["name"]])
    assert a == b
    assert a["fingerprint"] != other["fingerprint"]
    assert edition2["name"] != a["name"]
    assert a["theme"] in ("Neon Empire", "Royal Ledger",
                          "Lagos Pop")
    assert a["clock"]["timezone"] == "Africa/Lagos"
    assert a["clock"]["locale"] == "en-NG"
    assert len(a["guests"]) == 8 and len(a["houses"]) == 4
    masks = [g["mask"] for g in a["guests"]]
    assert len(set(masks)) == len(masks)
    assert a["rounds_total"] == 3
    assert a["quest"]["bonus"] == 500


def test_theme_rotation_covers_all_three():
    themes = set()
    for day in range(21):
        moment = datetime(2026, 12, 1, 12,
                          tzinfo=timezone.utc) + \
            timedelta(days=day)
        themes.add(generate_masquerade(
            T, 1, moment.timestamp(), cfg=CFG)["theme"])
    assert themes == {"Neon Empire", "Royal Ledger",
                      "Lagos Pop"}


def test_context_briefs_bend_genesis():
    spec = generate_masquerade(
        T, 1, NOW, cfg=CFG,
        context={
            "guild": {"top_guild": "Velvet Arcade Guild"},
            "tournament": {"champion": "Champion Bola"},
            "seasonal": {"observance": "Christmas Eve"},
            "carnival": {"mood": 88},
            "saga": {"active": True,
                     "title": "The Ninth Lantern"}})
    house_names = [h["name"] for h in spec["houses"]]
    assert "Velvet Arcade Guild" in house_names
    assert spec["guests"][0]["guest_of_honour"]
    assert spec["champion_guest"] == "Champion Bola"
    assert "Christmas Eve" in spec["frame"]
    assert spec["starting_warmth"] == 88
    assert "Ninth Lantern" in spec["finale_twist"]


def test_policy_clamped_and_learning_floored():
    pol = resolve_masquerade_policy({"masquerade": {
        "guest_count": 99, "entry_fee": -5,
        "max_guesses": 0, "round_hours": 999,
        "duration_hours": 10}})
    assert pol["guest_count"] == 10
    assert pol["entry_fee"] == 0
    assert pol["max_guesses"] == 1
    assert pol["round_hours"] <= pol["duration_hours"]
    weights = learning_weights({
        "styles": {"daring": {"plays": 100}},
        "entries": 50, "editions_learned": 1})
    assert weights["style_weights"]["daring"] == 500
    assert weights["style_weights"]["witty"] == 100
    assert 9_000 <= weights["fee_bps"] <= 11_500


def test_bad_timezone_labelled_fallback():
    spec = generate_masquerade(
        T, 1, NOW, cfg={"timezone": "Nowhere/Special"})
    assert spec["clock"]["timezone"] == "UTC"
    assert spec["clock"]["timezone_fallback"] is True


# ── play loop ────────────────────────────────────────────────────

def test_entry_mask_and_pool(hall):
    r = entered(hall)
    assert_buttons(r)
    assert r["mask"].startswith("the ")
    assert edition(hall)["pool"] == 6_250
    assert hall.balance(T, "ada")["wallet"] == 99_750
    assert r["legs"][0]["src"] == "member"
    assert r["legs"][0]["dst"] == "escrow"
    assert r["legs"][0]["fake"] is True
    assert "First Mask" in r["honours"]
    again = hall.enter(T, "ada", op_id="enter-again", now=NOW)
    assert again["ok"] and "already" in again["reply"]
    assert edition(hall)["pool"] == 6_250
    assert hall.audit_conservation()["ok"]


def test_play_requires_entry_with_buttons(hall):
    guest = edition(hall)["guests"][0]
    r = hall.dance(T, "bola", guest["id"], "daring",
                   op_id="d0", now=NOW)
    assert not r["ok"] and r["reason"] == "entry_required"
    assert_buttons(r)
    assert any(a["id"] == "carnival_ball_enter"
               for a in r["actions"])


def test_whisper_clues_in_order_then_exhausted(hall):
    entered(hall)
    guest = edition(hall)["guests"][0]
    seen = []
    for i in range(3):
        r = hall.whisper(T, "ada", guest["id"],
                         op_id=f"w{i}", now=NOW)
        assert r["ok"], r["reply"]
        seen.append(r["reply"])
    assert guest["mask"] in seen[0]
    house = next(h for h in edition(hall)["houses"]
                 if h["id"] == guest["house_id"])
    assert house["motto"] in seen[1]
    assert guest["wish"] in seen[2]
    # cap is 3/round: the fourth whisper is refused, with menu
    r = hall.whisper(T, "ada", guest["id"], op_id="w3",
                     now=NOW)
    assert not r["ok"] and r["reason"] == "whisper_cap"
    assert_buttons(r)


def test_dance_chemistry_and_caps(hall):
    entered(hall)
    guest = edition(hall)["guests"][0]
    style = STYLE_FOR[guest["temperament"]]
    r = hall.dance(T, "ada", guest["id"], style,
                   op_id="d1", now=NOW)
    assert r["ok"] and r["matched"] and r["chemistry"] >= 2
    assert_buttons(r)
    wrong = next(s for s in DANCE_STYLES if s != style)
    r2 = hall.dance(T, "ada", guest["id"], wrong,
                    op_id="d2", now=NOW)
    assert r2["ok"] and not r2["matched"]
    assert r2["chemistry"] < r["chemistry"]
    hall.dance(T, "ada", guest["id"], style, op_id="d3",
               now=NOW)
    capped = hall.dance(T, "ada", guest["id"], style,
                        op_id="d4", now=NOW)
    assert not capped["ok"]
    assert capped["reason"] == "dance_cap"
    bad = hall.dance(T, "ada", guest["id"], "flailing",
                     op_id="d5", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_style"


def test_guess_right_wrong_and_cap(hall):
    entered(hall)
    ed = edition(hall)
    guest, guest2 = ed["guests"][0], ed["guests"][1]
    right = next(h for h in ed["houses"]
                 if h["id"] == guest["house_id"])
    wrong = next(h for h in ed["houses"]
                 if h["id"] != guest2["house_id"])
    r = hall.guess(T, "ada", guest2["id"], wrong["name"],
                   op_id="gu0", now=NOW)
    assert r["ok"] and r["correct"] is False
    r = hall.guess(T, "ada", guest["id"], right["name"],
                   op_id="gu1", now=NOW)
    assert r["ok"] and r["correct"] is True
    assert "First Unmasking" in r["honours"]
    assert r["hooks"][0]["department"] == "masquerade"
    again = hall.guess(T, "ada", guest["id"], right["name"],
                       op_id="gu2", now=NOW)
    assert not again["ok"]
    assert again["reason"] == "already_unmasked"
    unknown = hall.guess(T, "ada", guest2["id"],
                         "House Nowhere", op_id="gu3", now=NOW)
    assert not unknown["ok"]
    assert unknown["reason"] == "unknown_house"
    assert_buttons(unknown)


def test_gift_favour_to_treasury_and_caps(hall):
    entered(hall)
    guest = edition(hall)["guests"][0]
    before = hall.state["tenants"][T]["treasury"]
    r = hall.gift(T, "ada", guest["id"], 100, op_id="gf1",
                  now=NOW)
    assert r["ok"] and r["chemistry"] == 1
    assert hall.state["tenants"][T]["treasury"] == before + 100
    assert r["legs"][0]["dst"] == "treasury"
    small = hall.gift(T, "ada", guest["id"], 1, op_id="gf2",
                      now=NOW)
    assert not small["ok"]
    assert small["reason"] == "gift_too_small"
    big = hall.gift(T, "ada", guest["id"], 5_000, op_id="gf3",
                    now=NOW)
    assert not big["ok"] and big["reason"] == "gift_cap"
    assert hall.audit_conservation()["ok"]


def test_quest_bonus_from_pool_once(hall):
    entered(hall)
    ed = edition(hall)
    q = ed["quest"]
    # satisfy the generated quest honestly
    guests = ed["guests"]
    dances = 0
    round_no = 0
    attempt = 0
    while dances < q["dances"]:
        attempt += 1
        assert attempt < 20, "quest dances never completed"
        guest = guests[dances % len(guests)]
        r = hall.dance(T, "ada", guest["id"],
                       STYLE_FOR[guest["temperament"]],
                       op_id=f"qd{attempt}", now=NOW)
        if not r["ok"]:
            round_no += 1
            hall.advance(T, now=NOW + round_no * 8 * HOUR,
                         member="ada", op_id=f"qa{round_no}")
            continue
        dances += 1
    for i in range(q["whispers"]):
        guest = guests[i % len(guests)]
        r = hall.whisper(T, "ada", guest["id"],
                         op_id=f"qw{i}", now=NOW)
        if not r["ok"]:
            hall.advance(T, now=NOW + 16 * HOUR, member="ada",
                         op_id="qa-w")
            hall.whisper(T, "ada", guest["id"],
                         op_id=f"qw{i}b", now=NOW)
    guest = guests[0]
    house = next(h for h in ed["houses"]
                 if h["id"] == guest["house_id"])
    if not guest["unmasked_by"]:
        hall.guess(T, "ada", guest["id"], house["name"],
                   op_id="qg", now=NOW)
    pool_before = edition(hall)["pool"]
    r = hall.quest(T, "ada", op_id="quest1", now=NOW)
    assert r["ok"] and r["bonus"] == q["bonus"], r["reply"]
    assert edition(hall)["pool"] == pool_before - q["bonus"]
    again = hall.quest(T, "ada", op_id="quest2", now=NOW)
    assert "Already claimed" in again["reply"]
    assert hall.audit_conservation()["ok"]


def test_finale_reveal_crown_and_exact_pool(hall):
    entered(hall)
    entered(hall, "bola", "Bola")
    guest = edition(hall)["guests"][0]
    hall.dance(T, "ada", guest["id"],
               STYLE_FOR[guest["temperament"]], op_id="fd",
               now=NOW)
    house = next(h for h in edition(hall)["houses"]
                 if h["id"] == guest["house_id"])
    hall.guess(T, "ada", guest["id"], house["name"],
               op_id="fg", now=NOW)
    r = hall.advance(T, now=NOW + 25 * HOUR, member="ada",
                     op_id="fin")
    assert r["ok"] and "closed" in r["reply"]
    ed = edition(hall)
    assert ed["status"] == "closed" and ed["pool"] == 0
    assert ed["sovereign"]
    assert ed["revealed"][0]["name"]
    assert ed["revealed"][0]["house"]
    # public view now reveals, board carries masks + history
    board = hall.board(T, "ada", now=NOW + 25 * HOUR)
    assert ed["name"] in board["reply"]
    assert hall.audit_conservation()["ok"]
    # learning recorded for the next edition
    learn = hall.state["tenants"][T]["learning"]
    assert learn["editions_learned"] == 1
    assert learn["entries"] == 2


def test_cancel_refunds_admin_only(hall):
    entered(hall)
    refused = hall.cancel(T, role="member", member="ada",
                          op_id="c0", now=NOW)
    assert not refused["ok"]
    assert refused["reason"] == "admin_only"
    assert_buttons(refused)
    wallet_before = hall.balance(T, "ada")["wallet"]
    r = hall.cancel(T, role="admin", member="ada",
                    op_id="c1", now=NOW)
    assert r["ok"] and r["refunded"] == 250
    assert hall.balance(T, "ada")["wallet"] == \
        wallet_before + 250
    assert edition(hall)["pool"] == 0
    assert hall.audit_conservation()["ok"]


def test_exactly_once_duplicate_ops(hall):
    entered(hall)
    guest = edition(hall)["guests"][0]
    style = STYLE_FOR[guest["temperament"]]
    first = hall.dance(T, "ada", guest["id"], style,
                       op_id="dup", now=NOW)
    second = hall.dance(T, "ada", guest["id"], style,
                        op_id="dup", now=NOW)
    assert second["duplicate"] is True
    assert second["score"] == first["score"]
    assert hall.balance(T, "ada")["career"]["dances"] == 1
    gift1 = hall.gift(T, "ada", guest["id"], 100,
                      op_id="dup-gift", now=NOW)
    wallet = hall.balance(T, "ada")["wallet"]
    gift2 = hall.gift(T, "ada", guest["id"], 100,
                      op_id="dup-gift", now=NOW)
    assert gift2["duplicate"] is True
    assert hall.balance(T, "ada")["wallet"] == wallet
    assert gift1["legs"] and gift2["legs"] == gift1["legs"]


def test_privacy_masks_only_no_phones(hall):
    hall.grant(T, PHONE, 100_000, name=f"Eve {PHONE}",
               op_id="gp", now=NOW)
    r = hall.enter(T, PHONE, name=f"Eve {PHONE}",
                   op_id="ep", now=NOW)
    assert PHONE not in r["reply"]
    assert "Eve" not in r["reply"]
    board = hall.board(T, "ada", now=NOW)
    assert PHONE not in board["reply"]
    assert "Eve" not in board["reply"]
    public = hall.view(T, "ada", now=NOW)["ball"]
    blob = json.dumps(public)
    assert PHONE not in blob
    for guest in edition(hall)["guests"]:
        assert guest["npc_name"] not in blob
    assert audit_masquerade(hall)["privacy_ok"]


def test_tenant_isolation(hall):
    entered(hall)
    hall.grant(T2, "ada", 50_000, name="Ada", op_id="g-t2",
               now=NOW)
    view2 = hall.view(T2, "ada", now=NOW, cfg=CFG)
    assert view2["ball"]["id"] != edition(hall)["id"]
    assert not (view2["ball"]["me"] or {}).get("entered")
    assert hall.balance(T2, "ada")["wallet"] == 50_000
    assert hall.audit_conservation()["ok"]


def test_dispatch_buttons_and_numbered(hall):
    r = hall.dispatch(T, "ada", "carnival_ball", now=NOW,
                      name="Ada")
    assert r["ok"] and assert_buttons(r) is None
    r = hall.dispatch(T, "ada", "carnival_ball_enter",
                      op_id="de", now=NOW, name="Ada")
    assert r["ok"]
    r = hall.dispatch(T, "ada", "carnival_ball_guests",
                      now=NOW, name="Ada")
    assert any(a["id"].startswith("carnival_ball_dance_guest-")
               for a in r["actions"])
    guest_action = r["actions"][0]["id"]
    r = hall.dispatch(T, "ada", guest_action, now=NOW,
                      name="Ada")
    assert any(a["id"].endswith("_daring")
               for a in r["actions"])
    style_action = r["actions"][0]["id"]
    r = hall.dispatch(T, "ada", style_action, op_id="dd",
                      now=NOW, name="Ada")
    assert r["ok"]
    # numbered pick against the live session
    r = hall.dispatch(T, "ada", "carnival_ball_guess",
                      now=NOW, name="Ada")
    r = hall.dispatch(T, "ada", "1", now=NOW, name="Ada")
    assert r["ok"]
    assert any("is House" in a["label"] or "is " in a["label"]
               for a in r["actions"])
    bad = hall.dispatch(T, "ada", "ball_frobnicate", now=NOW)
    assert not bad["ok"] and bad["reason"] == "bad_verb"
    assert_buttons(bad)


def test_hidden_honour_stages_advance(hall):
    entered(hall)
    # stage thresholds exist beyond the first, unlisted in
    # any public reply
    assert len(HONOUR_LINES["unmaskings"]) == 4
    board = hall.board(T, "bola", now=NOW)
    assert "Veil Piercer" not in board["reply"]
    mine = hall.board(T, "ada", now=NOW)
    assert "First Mask" in mine["reply"]


def test_insufficient_entry_refused(hall):
    hall.grant(T, "poor", 10, name="Poor", op_id="gpoor",
               now=NOW)
    r = hall.enter(T, "poor", op_id="epoor", now=NOW)
    assert not r["ok"] and r["reason"] == "insufficient"
    assert_buttons(r)
    with pytest.raises(MasqueradeError):
        hall.grant(T, "poor", 0, op_id="gzero", now=NOW)


# ── carnival composition ─────────────────────────────────────────

def test_carnival_door_dispatch_and_purse_mirror():
    g = CarnivalGrounds()
    g.grant(T, "ada", 100_000, name="Ada", op_id="cg",
            now=NOW)
    view = g.view(T, "ada", now=NOW)
    assert any(a["id"] == "carnival_ball"
               for a in view["actions"])
    r = g.dispatch(T, "ada", "carnival_ball", now=NOW,
                   name="Ada")
    assert r["ok"] and "Masquerade" in r["reply"]
    assert_buttons(r)
    r = g.dispatch(T, "ada", "carnival_ball_enter",
                   op_id="ce", now=NOW, name="Ada")
    assert r["ok"], r["reply"]
    # unbound purse mirrored: both books agree and conserve
    assert g.balance(T, "ada")["wallet"] == 99_750
    hall = g.masquerade_hall(T)
    assert hall.balance(T, "ada")["wallet"] == 99_750
    assert g.audit_conservation()["ok"]
    assert hall.audit_conservation()["ok"]
    # numbered picks resolve the ball menu via carnival
    r = g.dispatch(T, "ada", "carnival_ball_whisper",
                   now=NOW, name="Ada")
    r = g.dispatch(T, "ada", "1", op_id="cw", now=NOW,
                   name="Ada")
    assert r["ok"] and "confides" in r["reply"]
    # brief seam carries the ball, masks only
    brief = g.department_brief(T)
    assert brief["masquerade"]["active"] is True
    assert brief["masquerade"]["leader_mask"]
    # snapshot carries the ball inside the carnival tenant
    restored = CarnivalGrounds.restore(g.snapshot())
    assert restored.masquerade_hall(T).department_brief(
        T)["active"] is True


def test_bundle_zero_new_primaries():
    bundle = masquerade_integrator_bundle()
    assert bundle["primaries_added"] == 0
    assert bundle["action_namespace"] == "carnival_ball_*"
    assert bundle["command"] == "arena_carnival"
    audit = audit_masquerade()
    assert audit["primaries_added"] == 0
    assert audit["conservation"]["ok"]


# ── bound canonical ledger ───────────────────────────────────────

class FakeEconomy:
    """The GroupEconomy surface the hall binds to, with op-id
    dedupe exactly like the canonical ledger."""

    def __init__(self):
        self.balances = {}
        self.ops = set()
        self.moves = []

    def balance(self, tenant, member):
        return self.balances.get((tenant, member), 0)

    def treasury_balance(self, tenant):
        return self.balance(tenant, "")

    def is_verified(self, tenant, member):
        return True

    def verify_member(self, tenant, member):
        pass

    def is_pseudo_member(self, member):
        return ":" in str(member)

    def award(self, tenant, member, amount, reason, ref=None,
              now=None, op_id=None):
        if op_id in self.ops:
            return {"duplicate": True}
        self.ops.add(op_id)
        self.balances[(tenant, member)] = \
            self.balance(tenant, member) + amount
        return {"ok": True}

    def _move(self, tenant, src, dst, amount, kind, reason,
              now=None, op_id=None):
        if op_id in self.ops:
            return True
        if self.balance(tenant, src) < amount:
            return False
        self.ops.add(op_id)
        self.moves.append((src, dst, amount, op_id))
        self.balances[(tenant, src)] = \
            self.balance(tenant, src) - amount
        self.balances[(tenant, dst)] = \
            self.balance(tenant, dst) + amount
        return True


def test_bound_economy_legs_exactly_once():
    eco = FakeEconomy()
    eco.balances[(T, "")] = 50_000
    eco.balances[(T, "ada")] = 100_000
    g = CarnivalGrounds(economy=eco)
    g.view(T, "ada", now=NOW)
    r = g.dispatch(T, "ada", "carnival_ball", now=NOW,
                   name="Ada")
    assert r["ok"]
    assert eco.balance(T, "masquerade:escrow") == 6_000
    assert r["legs"][0]["fake"] is False
    assert r["legs"][0]["op_id"].startswith("arena:masquerade:")
    r = g.dispatch(T, "ada", "carnival_ball_enter",
                   op_id="be", now=NOW, name="Ada")
    assert r["ok"]
    assert eco.balance(T, "ada") == 99_750
    assert eco.balance(T, "masquerade:escrow") == 6_250
    # retry of the same tap: exactly once on the ledger
    r2 = g.dispatch(T, "ada", "carnival_ball_enter",
                    op_id="be", now=NOW, name="Ada")
    assert r2["duplicate"] is True
    assert eco.balance(T, "ada") == 99_750
    hall = g.masquerade_hall(T)
    assert hall.bound
    assert hall.audit_conservation()["ok"]
