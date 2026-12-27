"""Wave 26 arena: living-world economy/governance vs living-world-class.

Fake transport only; isolated tmp dirs; no network; no phone
numbers (member ids are synthetic).  Deterministic clocks/RNG.
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena import (
    PRESETS,
    Arena,
    build_menu,
    declared_commands,
    parse_reply,
    render_numbered,
    render_telegram,
    render_whatsapp,
)
from nomorals.arena.config import format_money, resolve_config
from nomorals.arena.events import calendar_anchors, novelty_score, validate_candidate

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"


def ts(day=5, hour=12, minute=0, month=1, year=2026):
    return datetime(year, month, day, hour, minute,
                    tzinfo=timezone.utc).timestamp()


DAY = ts(hour=12)      # default tenant: day 08-20 UTC
NIGHT = ts(hour=23)    # default tenant: night 20-08 UTC


class StubRng:
    def __init__(self, randoms=(0.0,), uniform_value=None,
                 dice=(1, 2)):
        self._randoms = list(randoms)
        self._uniform = uniform_value
        self._dice = list(dice)

    def random(self):
        return self._randoms.pop(0) if self._randoms else 0.0

    def uniform(self, lo, hi):
        return self._uniform if self._uniform is not None \
            else (lo + hi) / 2

    def randint(self, lo, hi):
        return self._dice.pop(0) if self._dice else lo

    def randrange(self, n):
        return 0


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


_counter = [0]


def fund(arena, tenant, member, amount):
    _counter[0] += 1
    arena.economy.verify_member(tenant, member)
    entry = arena.economy.award(
        tenant, member, amount, "test fund", ref="test",
        now=DAY, op_id=f"fund-{_counter[0]}")
    assert entry is not None


def admin_config(arena, patch, tenant=T):
    out = arena.configure(tenant, "boss", "group_admin", patch,
                          now=DAY)
    assert out["ok"], out
    return out


# ── presets / config / tenancy ───────────────────────────────────

def test_global_presets_not_nigeria_hardcoded(arena):
    assert {"empire_wat", "nigeria_gta", "london", "new_york",
            "tokyo", "dubai", "sao_paulo", "mumbai",
            "fantasy_realm", "cyberpunk"} <= set(PRESETS)
    zones = {resolve_config({"preset": p})["timezone"]
             for p in PRESETS}
    assert len(zones) >= 7  # genuinely global clocks
    wat = resolve_config({"preset": "empire_wat"})
    assert wat["timezone"] == "Africa/Lagos"
    assert wat["day_window"] == ["06:00", "23:00"]
    assert wat["theme"]["enforcement"] == "EFCC"
    fantasy = resolve_config({"preset": "fantasy_realm"})
    assert fantasy["theme"]["president_title"] == "High King"
    assert format_money(wat, 1234567) == "₦1,234,567"
    assert format_money(fantasy, 500) == "500 ◈"
    dubai = resolve_config({"preset": "dubai"})
    assert format_money(dubai, 500).endswith("د.إ")


def test_config_admin_only_and_validated(arena):
    assert arena.configure(T, "ada", "member",
                           {"timezone": "Europe/London"},
                           now=DAY)["reason"] == "not_admin"
    # system owner is NOT a tenant principal
    assert arena.configure(T, "owner", "system_owner",
                           {"timezone": "Europe/London"},
                           now=DAY)["reason"] == "not_admin"
    bad = arena.configure(T, "boss", "group_admin",
                          {"timezone": "Mars/Olympus"}, now=DAY)
    assert bad["reason"] == "bad_config"
    bad = arena.configure(T, "boss", "group_admin",
                          {"nonsense": 1}, now=DAY)
    assert bad["reason"] == "bad_config"
    ok = admin_config(arena, {"preset": "london",
                              "day_window": ["09:00", "17:00"]})
    assert ok["config"]["timezone"] == "Europe/London"
    assert ok["config"]["day_window"] == ["09:00", "17:00"]
    # tenant isolation: other tenant untouched
    assert arena.config(T2)["config"]["timezone"] == "UTC"
    audit = arena.audit_log(T, "boss", "group_admin")
    assert audit["ok"] and audit["audit"]
    assert not arena.audit_log(T, "ada", "member")["ok"]


def test_clock_per_tenant_timezone_and_windows(arena):
    admin_config(arena, {"preset": "empire_wat"})
    admin_config(arena, {"preset": "new_york"}, tenant=T2)
    moment = ts(hour=22, minute=30)  # 23:30 Lagos, 17:30 New York
    lagos = arena.clock(T, now=moment)
    ny = arena.clock(T2, now=moment)
    assert lagos["is_night"] and not lagos["is_day"]
    assert ny["is_day"] and not ny["is_night"]
    assert lagos["next_transition_ts"] > moment
    # overlapping windows = both phases live (24h city)
    admin_config(arena, {"day_window": ["00:00", "00:00"],
                         "night_window": ["00:00", "00:00"]},
                 tenant=T2)
    both = arena.clock(T2, now=moment)
    assert both["is_day"] and both["is_night"]


# ── check-in streaks ─────────────────────────────────────────────

def test_checkin_exactly_once_canonical_and_streak(arena):
    first = arena.checkin(T, "111@s.whatsapp.net", now=DAY,
                          op_id="ci-1")
    assert first["ok"] and first["streak"] == 1
    # same person, other spelling, same tenant-local day
    again = arena.checkin(T, "+111", now=DAY + 3600, op_id="ci-2")
    assert again["reason"] == "already_checked_in"
    # receipt replay of the original op
    replay = arena.checkin(T, "111", now=DAY, op_id="ci-1")
    assert replay["duplicate"] and replay["amount"] == \
        first["amount"]
    day2 = arena.checkin(T, "111", now=DAY + 86400, op_id="ci-3")
    assert day2["streak"] == 2
    assert day2["amount"] > first["amount"]


def test_checkin_freeze_and_milestone(arena):
    # streak to 7 -> milestone + freeze earned
    for i in range(7):
        out = arena.checkin(T, "ada", now=DAY + i * 86400,
                            op_id=f"streak-{i}")
        assert out["ok"], out
    assert out["streak"] == 7 and out["milestone"] == 100
    assert out["freeze_earned"] and out["freezes"] == 1
    # skip a day: freeze saves the streak
    out = arena.checkin(T, "ada", now=DAY + 8 * 86400,
                        op_id="streak-skip")
    assert out["ok"] and out["streak"] == 8
    assert out["freezes_used"] == 1 and out["freezes"] == 0
    # skip again with no freeze: reset
    out = arena.checkin(T, "ada", now=DAY + 10 * 86400,
                        op_id="streak-reset")
    assert out["streak"] == 1


def test_checkin_tenant_local_day_boundary(arena):
    admin_config(arena, {"preset": "empire_wat"})  # UTC+1
    # 23:30 UTC = 00:30 next day in Lagos
    late = ts(hour=23, minute=30)
    out = arena.checkin(T, "ada", now=late, op_id="tz-1")
    assert out["day"] == "2026-01-06"
    out2 = arena.checkin(T2, "ada", now=late, op_id="tz-2")
    assert out2["day"] == "2026-01-05"  # UTC tenant still Jan 5


# ── work / jobs ──────────────────────────────────────────────────

def test_work_day_gate_cooldown_tax_promotion(arena):
    night = arena.work(T, "ada", now=NIGHT)
    assert night["reason"] == "closed" and night["phase"] == "day"
    out = arena.work(T, "ada", now=DAY, op_id="w1")
    assert out["ok"] and out["gross"] == 30
    assert out["tax"] == 1  # 5% withheld to treasury
    assert out["net"] == 29
    assert arena.economy.treasury_balance(T) == 1
    cool = arena.work(T, "ada", now=DAY + 600)
    assert cool["reason"] == "cooldown"
    locked = arena.work(T, "ada", "ceo", now=DAY + 7200)
    assert locked["reason"] == "job_locked"
    # grind to promotion (5 shifts -> shop assistant)
    moment = DAY
    for i in range(4):
        moment += 3601
        out = arena.work(T, "ada", now=moment, op_id=f"w{i + 2}")
        assert out["ok"], out
    assert out["promoted"] and out["new_job"]["id"] == \
        "shop_assistant"
    jobs = arena.jobs(T, "ada", now=moment)
    assert jobs["current"]["id"] == "shop_assistant"
    assert jobs["shifts"] == 5


# ── wallet / bank / dirty money ──────────────────────────────────

def test_deposit_clean_only_interest_once(arena):
    fund(arena, T, "ada", 1000)
    # make 300 dirty via hustle-shaped state: rob loot path is
    # covered elsewhere; here launder gate needs dirty balance
    out = arena.deposit(T, "ada", 400, now=DAY, op_id="dep-1")
    assert out["ok"] and out["bank"] == 400
    replay = arena.deposit(T, "ada", 400, now=DAY, op_id="dep-1")
    assert replay["duplicate"]
    assert arena.wallet(T, "ada", now=DAY)["bank"] == 400
    interest = arena.claim_interest(T, "ada", now=DAY,
                                    op_id="int-1")
    assert interest["ok"] and interest["amount"] == 2  # 0.5%
    again = arena.claim_interest(T, "ada", now=DAY + 60,
                                 op_id="int-2")
    assert again["reason"] == "already_claimed"
    wd = arena.withdraw(T, "ada", None, now=DAY, op_id="wd-1")
    assert wd["ok"] and wd["bank"] == 0


def _make_dirty(arena, member="ada", amount=500):
    """Hustle at night with a lucky RNG until dirty >= amount."""
    fund(arena, T, member, 2000)
    admin_config(arena, {"hustle": {"base": 300}})
    moment = NIGHT
    for i in range(30):
        out = arena.hustle(T, member, rng=StubRng([0.99], 1.6),
                           now=moment, op_id=f"hustle-{member}-{i}")
        assert out["ok"] and not out["busted"], out
        moment += 2 * 3600 + 60
        if arena.wallet(T, member, now=moment)["dirty"] >= amount:
            return moment
    raise AssertionError("could not make dirty money")


def test_dirty_cannot_deposit_launder_heat(arena):
    moment = _make_dirty(arena)
    wallet = arena.wallet(T, "ada", now=moment)
    assert wallet["dirty"] >= 500 and wallet["heat"] > 0
    too_much = arena.deposit(T, "ada", wallet["clean"] + 1,
                             now=moment)
    assert too_much["reason"] == "dirty_money"
    heat_before = wallet["heat"]
    out = arena.launder(T, "ada", 400, now=moment + 60,
                        op_id="launder-1")
    assert out["ok"] and out["fee"] == 60  # 15%
    assert out["cleaned"] == 340
    assert out["heat"] > heat_before
    after = arena.wallet(T, "ada", now=moment + 60)
    assert after["dirty"] == wallet["dirty"] - 400
    # heat decays with time
    later = arena.wallet(T, "ada", now=moment + 20 * 3600)
    assert later["heat"] < after["heat"]


def test_snitch_raid_and_reward(arena):
    moment = _make_dirty(arena, member="target")
    fund(arena, T, "snitcher", 500)
    dirty_before = arena.wallet(T, "target", now=moment)["dirty"]
    out = arena.snitch(T, "snitcher", "target",
                       rng=StubRng([0.0]), now=moment,
                       op_id="snitch-1")
    assert out["ok"] and out["raided"] and out["fee"] == 40
    assert out["seized"] == int(dirty_before * 0.6)
    assert out["reward"] == int(out["seized"] * 0.15)
    target_wallet = arena.wallet(T, "target", now=moment)
    assert target_wallet["dirty"] < dirty_before
    assert target_wallet["jail_until"] > moment
    # jailed target cannot work/hustle
    assert arena.hustle(T, "target", now=moment + 60,
                        rng=StubRng([0.99]))["reason"] in (
        "jailed", "closed")
    # raid odds rise with heat
    odds_hot = arena.wallet(T, "target", now=moment)[
        "raid_odds_pct"]
    assert odds_hot > 2


def test_rob_shield_and_bank_safety(arena):
    fund(arena, T, "victim", 1000)
    arena.deposit(T, "victim", 800, now=DAY, op_id="v-dep")
    fund(arena, T, "robber", 100)
    out = arena.rob(T, "robber", "victim",
                    rng=StubRng([0.0], 25), now=NIGHT,
                    op_id="rob-1")
    assert out["ok"] and out["success"]
    assert out["loot"] == 50  # 25% of 200 wallet, bank untouched
    assert arena.wallet(T, "victim", now=NIGHT)["bank"] == 800
    assert arena.wallet(T, "robber", now=NIGHT)["dirty"] == 50
    # shield cuts loot
    fund(arena, T, "victim2", 1000)
    arena.buy_shield(T, "victim2", now=DAY, op_id="shield-1")
    fund(arena, T, "victim2", 120)  # wallet back to 1000
    out = arena.rob(T, "robber", "victim2",
                    rng=StubRng([0.0], 20), now=NIGHT + 4 * 3600,
                    op_id="rob-2")
    assert out["shielded"] and out["loot"] == 80  # 200 - 60%


# ── nightlife ────────────────────────────────────────────────────

def test_nightlife_club_bottle_party_spray(arena):
    fund(arena, T, "host", 3000)
    fund(arena, T, "guest", 500)
    assert arena.enter_club(T, "host", now=DAY)["reason"] == \
        "closed"
    entry = arena.enter_club(T, "host", now=NIGHT, op_id="club-1")
    assert entry["ok"] and entry["fee"] == 30
    assert arena.enter_club(T, "host", now=NIGHT + 60)[
        "already_in"]
    bottle = arena.buy_bottle(T, "host", "gold_label", now=NIGHT,
                              op_id="bottle-1")
    assert bottle["ok"] and bottle["prestige"] == 8
    party = arena.host_party(T, "host", now=NIGHT, op_id="party-1")
    assert party["ok"]
    arena.enter_club(T, "guest", now=NIGHT, op_id="club-2")
    joined = arena.join_party(T, "guest", party["party_id"],
                              now=NIGHT, op_id="join-1")
    assert joined["ok"] and "guest" in joined["guests"]
    guest_before = arena.wallet(T, "guest", now=NIGHT)["wallet"]
    spray = arena.spray(T, "host", 300, now=NIGHT, op_id="spray-1")
    assert spray["ok"] and spray["shares"] == {"guest": 200}
    assert spray["to_house"] == 100  # recipient cap anti-farm
    assert spray["prestige_gained"] > 6  # bottle spray bonus
    assert arena.wallet(T, "guest", now=NIGHT)["wallet"] == \
        guest_before + 200
    replay = arena.spray(T, "host", 300, now=NIGHT,
                         op_id="spray-1")
    assert replay["duplicate"]


def test_hustle_bust_and_daily_cap(arena):
    admin_config(arena, {"daily_caps": {"hustle": 100},
                         "hustle": {"cooldown_h": 1}})
    bust = arena.hustle(T, "ada", rng=StubRng([0.0]),
                        now=ts(hour=20), op_id="h-bust")
    assert bust["busted"] and bust["earned"] == 0
    out = arena.hustle(T, "ada", rng=StubRng([0.99], 1.6),
                       now=ts(hour=21), op_id="h-1")
    assert out["earned"] == 88  # 55*1.6 under cap
    out = arena.hustle(T, "ada", rng=StubRng([0.99], 1.6),
                       now=ts(hour=22), op_id="h-2")
    assert out["earned"] == 12 and out["capped"]  # cap remainder
    out = arena.hustle(T, "ada", rng=StubRng([0.99], 1.6),
                       now=ts(hour=23), op_id="h-3")
    assert out["reason"] == "daily_cap"


def test_heist_coop_roles_success_and_bust(arena):
    for member in ("leader", "driver", "hacker"):
        fund(arena, T, member, 1000)
    start = arena.heist_start(T, "leader", "casino_vault",
                              "leader", now=NIGHT, op_id="heist-1")
    assert start["ok"]
    hid = start["heist_id"]
    early = arena.heist_go(T, "leader", hid, rng=StubRng([0.0]),
                           now=NIGHT)
    assert early["reason"] == "crew_too_small"
    arena.heist_join(T, "driver", hid, "driver", now=NIGHT,
                     op_id="hj-1")
    arena.heist_join(T, "hacker", hid, "hacker", now=NIGHT,
                     op_id="hj-2")
    not_leader = arena.heist_go(T, "driver", hid,
                                rng=StubRng([0.0]), now=NIGHT)
    assert not_leader["reason"] == "leader_only"
    out = arena.heist_go(T, "leader", hid,
                         rng=StubRng([0.0], 1.0), now=NIGHT,
                         op_id="heist-go-1")
    assert out["ok"] and out["success"]
    assert out["shares"]["leader"] > out["shares"]["driver"]
    assert arena.wallet(T, "leader", now=NIGHT)["dirty"] == \
        out["shares"]["leader"]
    again = arena.heist_go(T, "leader", hid, rng=StubRng([0.0]),
                           now=NIGHT, op_id="heist-go-2")
    assert again["reason"] == "heist_closed"
    # bust path: fine + jail
    start2 = arena.heist_start(T, "driver", "corner_store",
                               "leader", now=NIGHT + 7 * 3600,
                               op_id="heist-2")
    out2 = arena.heist_go(T, "driver", start2["heist_id"],
                          rng=StubRng([0.99], 1.0),
                          now=NIGHT + 7 * 3600, op_id="heist-go-3")
    assert out2["ok"] and not out2["success"]
    assert arena.wallet(T, "driver",
                        now=NIGHT + 7 * 3600)["jail_until"] > \
        NIGHT + 7 * 3600


# ── seasons ──────────────────────────────────────────────────────

def test_season_lifecycle_rewards_archive_reset(arena):
    start = arena.start_season(T, "boss", "group_admin",
                               "Season 3", now=DAY, op_id="s-1")
    assert start["ok"] and start["season"]["number"] == 1
    assert arena.start_season(T, "boss", "group_admin",
                              now=DAY)["reason"] == "season_active"
    arena.checkin(T, "ada", now=DAY, op_id="s-ci-1")
    arena.work(T, "ada", now=DAY, op_id="s-w-1")
    arena.checkin(T, "bola", now=DAY, op_id="s-ci-2")
    board = arena.leaderboard(T, now=DAY)
    assert board["leaderboard"][0]["member"] == "ada"
    ada_before = arena.wallet(T, "ada", now=DAY)["wallet"]
    closed = arena.close_season(T, "boss", "group_admin",
                                now=DAY + 3600, op_id="s-close")
    assert closed["ok"]
    assert closed["archive"]["rewards"][0]["reward"] == 1000
    assert arena.wallet(T, "ada", now=DAY)["wallet"] == \
        ada_before + 1000
    # scores reset, archive kept, next season auto-opened
    board2 = arena.leaderboard(T, now=DAY + 3600)
    assert board2["season"]["number"] == 2
    assert board2["leaderboard"] == []
    assert board2["archive"][-1]["name"] == "Season 3"
    status = arena.status(T, "ada", now=DAY + 3600)
    assert status["season_score"] == 0


# ── markets / property / passport ────────────────────────────────

def test_markets_24_7_buy_sell_portfolio(arena):
    fund(arena, T, "ada", 5000)
    prices = arena.markets(T, now=NIGHT)  # night: still open
    assert prices["ok"] and len(prices["assets"]) == 6
    buy = arena.buy_asset(T, "ada", "DVN", 2, now=NIGHT,
                          op_id="buy-1")
    assert buy["ok"] and buy["cost"] > 0
    later = NIGHT + 5 * 3600
    sell = arena.sell_asset(T, "ada", "DVN", 1, now=later,
                            op_id="sell-1")
    assert sell["ok"] and sell["proceeds"] > 0
    portfolio = arena.portfolio(T, "ada", now=later)
    assert portfolio["holdings"][0]["units"] == 1
    too_many = arena.sell_asset(T, "ada", "DVN", 99, now=later)
    assert too_many["reason"] == "insufficient_units"
    # deterministic price across instances/surfaces
    assert arena.markets(T, now=later)["assets"] == \
        arena.markets(T, now=later)["assets"]


def test_property_rent_daily(arena):
    fund(arena, T, "ada", 5000)
    buy = arena.buy_property(T, "ada", "studio", now=DAY,
                             op_id="prop-1")
    assert buy["ok"]
    rent = arena.claim_rent(T, "ada", now=DAY, op_id="rent-1")
    assert rent["ok"] and rent["gross"] == 25
    assert rent["upkeep"] == 3 and rent["net"] < 22
    assert arena.claim_rent(T, "ada", now=DAY + 60)["reason"] == \
        "already_claimed"
    sell = arena.sell_property(T, "ada", buy["property"]["id"],
                               now=DAY + 86400, op_id="prop-sell")
    assert sell["proceeds"] == 560  # 70% of 800


def test_passport_visa_daytime_and_forex_gate(arena):
    admin_config(arena, {"preset": "empire_wat"})
    fund(arena, T, "ada", 2000)
    # 23:30 UTC = 00:30 Lagos: office closed
    closed = arena.apply_passport(T, "ada", now=ts(hour=23,
                                                   minute=30))
    assert closed["reason"] == "closed"
    forex = arena.buy_asset(T, "ada", "USDX", 1, now=DAY)
    assert forex["reason"] == "passport_required"
    passport = arena.apply_passport(T, "ada", now=DAY,
                                    op_id="pass-1")
    assert passport["ok"] and passport["passport"]["number"]
    visa = arena.apply_visa(T, "ada", "Aurora Isles", now=DAY,
                            op_id="visa-1")
    assert visa["ok"]
    assert arena.apply_visa(T, "ada", "Narnia",
                            now=DAY)["reason"] == \
        "unknown_destination"
    buy = arena.buy_asset(T, "ada", "USDX", 1, now=DAY,
                          op_id="fx-1")
    assert buy["ok"]


# ── governance ───────────────────────────────────────────────────

def _citizens(arena, names=("ada", "bola", "chidi", "dara"),
              region="North"):
    for name in names:
        out = arena.register_citizen(T, name, region, now=DAY,
                                     op_id=f"cit-{name}")
        assert out["ok"], out


def _elect_president(arena, winner="ada"):
    _citizens(arena)
    arena.open_election(T, "boss", "group_admin", "president",
                        now=DAY, op_id="el-open")
    arena.nominate(T, "ada", "president", now=DAY, op_id="nom-1")
    arena.nominate(T, "bola", "president", now=DAY, op_id="nom-2")
    voting = DAY + 13 * 3600  # nomination 12h, then voting
    arena.vote(T, "chidi", "president", winner, now=voting,
               op_id="vote-1")
    arena.vote(T, "dara", "president", winner, now=voting,
               op_id="vote-2")
    arena.vote(T, "bola", "president", "bola", now=voting,
               op_id="vote-3")
    close_at = DAY + 37 * 3600
    closed = arena.close_election(T, "president", now=close_at,
                                  op_id="el-close")
    assert closed["ok"] and closed["winner"] == winner, closed
    return close_at


def test_election_office_term_and_powers(arena):
    close_at = _elect_president(arena)
    offices = arena.offices(T, now=close_at)
    president = next(o for o in offices["offices"]
                     if o["office"] == "president")
    assert president["holder"] == "ada"
    assert president["term_end"] > close_at
    # president declares a tax holiday; work pays untaxed
    holiday = arena.president_tax_holiday(T, "ada", 3,
                                          now=close_at,
                                          op_id="holiday-1")
    assert holiday["ok"]
    work = arena.work(T, "chidi", now=close_at + 86400,
                      op_id="w-holiday")
    # close_at+1d is 01:00 UTC next day -> night; use midday
    work = arena.work(T, "chidi", now=ts(day=8, hour=12),
                      op_id="w-holiday-2")
    assert work["ok"] and work["tax"] == 0
    # non-president cannot
    assert arena.president_tax_holiday(
        T, "bola", 3, now=close_at)["reason"] == \
        "not_office_holder"
    # pardon clears heat/jail
    fund(arena, T, "chidi", 100)
    pardon = arena.pardon(T, "ada", "chidi", now=close_at,
                          op_id="pardon-1")
    assert pardon["ok"] and pardon["heat"] == 0


def test_referendum_council_barred_law_effects(arena):
    close_at = _elect_president(arena)
    proposal = arena.propose_referendum(
        T, "bola", "tax_rate", {"rate_pct": 10}, now=close_at,
        op_id="ref-1")
    assert proposal["ok"]
    ref_id = proposal["referendum"]["id"]
    # president = council: barred from referendum voting
    barred = arena.referendum_vote(T, "ada", ref_id, True,
                                   now=close_at)
    assert barred["reason"] == "council_barred"
    # citizens decide
    for name in ("bola", "chidi", "dara"):
        out = arena.referendum_vote(T, name, ref_id, True,
                                    now=close_at,
                                    op_id=f"ref-vote-{name}")
        assert out["ok"], out
    closed = arena.close_referendum(
        T, ref_id, now=close_at + 25 * 3600, op_id="ref-close")
    assert closed["passed"] and closed["law"]["kind"] == \
        "tax_rate"
    assert arena.offices(T, now=close_at + 25 * 3600)[
        "tax_rate_pct"] == 10
    # out-of-bounds tax law refused at proposal
    bad = arena.propose_referendum(T, "bola", "tax_rate",
                                   {"rate_pct": 99}, now=close_at)
    assert bad["reason"] == "tax_out_of_bounds"


def test_governor_regional_tax_and_recall(arena):
    _citizens(arena)
    arena.open_election(T, "boss", "group_admin",
                        "governor:North", now=DAY, op_id="gov-el")
    arena.nominate(T, "ada", "governor:North", now=DAY,
                   op_id="gov-nom")
    # wrong-region nomination refused
    arena.register_citizen(T, "emeka", "South", now=DAY,
                           op_id="cit-emeka")
    wrong = arena.nominate(T, "emeka", "governor:North", now=DAY)
    assert wrong["reason"] == "wrong_region"
    voting = DAY + 13 * 3600
    arena.vote(T, "bola", "governor:North", "ada", now=voting,
               op_id="gov-vote")
    closed = arena.close_election(T, "governor:North",
                                  now=DAY + 37 * 3600,
                                  op_id="gov-close")
    assert closed["winner"] == "ada"
    tax = arena.governor_tax(T, "ada", 2, now=DAY + 40 * 3600,
                             op_id="gov-tax")
    assert tax["ok"]
    work = arena.work(T, "chidi", now=ts(day=8, hour=12),
                      op_id="w-govtax")
    assert work["tax"] == 2  # (5+2)% of 30 = 2
    assert arena.governor_tax(T, "ada", 99,
                              now=DAY + 40 * 3600)["reason"] == \
        "tax_out_of_bounds"
    # recall referendum removes the governor
    proposal = arena.propose_referendum(
        T, "bola", "recall", {"office": "governor:North"},
        now=DAY + 40 * 3600, op_id="recall-1")
    ref_id = proposal["referendum"]["id"]
    for name in ("bola", "chidi", "dara"):
        arena.referendum_vote(T, name, ref_id, True,
                              now=DAY + 40 * 3600,
                              op_id=f"recall-vote-{name}")
    closed = arena.close_referendum(
        T, ref_id, now=DAY + 66 * 3600, op_id="recall-close")
    assert closed["passed"]
    offices = arena.offices(T, now=DAY + 66 * 3600)
    gov = next(o for o in offices["offices"]
               if o["office"] == "governor:North")
    assert gov["holder"] is None


def test_tick_closes_and_auto_opens_elections(arena):
    _citizens(arena)
    out = arena.tick(T, now=DAY, op_id="tick-1")
    kinds = [e["kind"] for e in out["events"]]
    assert "election_opened" in kinds  # vacant offices, citizens
    assert "event_started" in kinds    # living daily event
    offices = arena.offices(T, now=DAY)
    assert offices["elections"]


# ── board ─────────────────────────────────────────────────────

def test_board_game_flow(arena):
    fund(arena, T, "ada", 1000)
    fund(arena, T, "bola", 1000)
    game = arena.board_create(T, "ada", now=NIGHT,
                                 op_id="mono-1")
    gid = game["game_id"]
    arena.board_join(T, "bola", gid, now=NIGHT, op_id="mono-2")
    started = arena.board_start(T, "ada", gid, now=NIGHT,
                                   op_id="mono-3")
    assert started["ok"] and started["turn"] == "ada"
    # ada rolls 1+2 -> Whitechapel (buyable)
    roll = arena.board_roll(T, "ada", gid,
                               rng=StubRng(dice=[1, 2]), now=NIGHT,
                               op_id="mono-roll-1")
    assert roll["ok"] and roll["pending_buy"] == 3
    assert arena.board_roll(T, "bola", gid,
                               rng=StubRng(dice=[1, 1]),
                               now=NIGHT)["reason"] == \
        "not_your_turn"
    buy = arena.board_buy(T, "ada", gid, now=NIGHT,
                             op_id="mono-buy-1")
    assert buy["bought"] and buy["player"]["cash"] == 1440
    # bola rolls onto ada's tile -> rent
    roll2 = arena.board_roll(T, "bola", gid,
                                rng=StubRng(dice=[1, 2]),
                                now=NIGHT, op_id="mono-roll-2")
    assert any("rent" in e for e in roll2["events"])
    state = arena.board_state(T, gid, now=NIGHT)
    assert "Board" in state["board_text"]
    # build refused without full set
    build = arena.board_build(T, "ada", gid, 3, now=NIGHT)
    assert build["reason"] == "set_incomplete"


def test_board_bankruptcy_prize(arena, tmp_path):
    fund(arena, T, "ada", 1000)
    fund(arena, T, "bola", 1000)
    gid = arena.board_create(T, "ada", now=DAY,
                                op_id="mb-1")["game_id"]
    arena.board_join(T, "bola", gid, now=DAY, op_id="mb-2")
    arena.board_start(T, "ada", gid, now=DAY, op_id="mb-3")
    # white-box: drain ada's game cash, then land on income tax
    import json

    from nomorals.community.department import safe_group_stem
    path = tmp_path / "arena" / safe_group_stem(T) / "arena.json"
    state = json.loads(path.read_text())
    state["board_games"][gid]["players"]["ada"]["cash"] = 50
    state["board_games"][gid]["players"]["ada"]["pos"] = 2
    path.write_text(json.dumps(state))
    ada_before = arena.wallet(T, "bola", now=DAY)["wallet"]
    roll = arena.board_roll(T, "ada", gid,
                               rng=StubRng(dice=[1, 1]), now=DAY,
                               op_id="mb-roll")
    assert roll["outcome"]["winner"] == "bola"
    assert roll["outcome"]["prize"] == 200  # both entry fees
    assert arena.wallet(T, "bola", now=DAY)["wallet"] == \
        ada_before + 200


# ── menus ────────────────────────────────────────────────────────

def test_button_menus_wa_tg_numbered(arena):
    opened = arena.open_menu(T, "ada", "home", now=NIGHT,
                             op_id="menu-1")
    assert opened["ok"]
    assert opened["whatsapp"]["kind"] == "list"
    assert len(opened["whatsapp"]["rows"]) <= 10
    assert opened["telegram"]["kind"] == "inline_keyboard"
    for row in opened["telegram"]["keyboard"]:
        for button in row:
            assert len(button["callback_data"].encode()) <= 64
    assert "1." in opened["numbered"]
    # bare number resolves against the live session
    reply = arena.handle_menu_reply(T, "ada", "1", now=NIGHT,
                                    op_id="menu-reply-1")
    assert reply["action"] == "checkin"
    assert reply["command"] == "arena_checkin"
    # button payload opens a submenu
    opened2 = arena.open_menu(T, "ada", "home", now=NIGHT,
                              op_id="menu-2")
    reply2 = arena.handle_menu_reply(T, "ada", "arena:night_menu",
                                     now=NIGHT, op_id="menu-reply-2")
    assert reply2["opened_menu"] == "night_menu"
    assert "Hustle" in reply2["numbered"]
    # expired session refused
    expired = arena.handle_menu_reply(T, "ada", "1",
                                      now=NIGHT + 3600)
    assert expired["reason"] == "menu_expired"
    # model-level renders
    menu = build_menu("wallet", {"dirty_name": "dirty cash"})
    assert render_whatsapp(menu)["kind"] == "list"
    # wave 281 Treasury Card: quick actions lead the wallet
    # menu; legacy delivered-button ids still resolve
    assert parse_reply("1", menu) == "deposit_all"
    assert parse_reply("arena:deposit", menu) == "deposit_all"
    assert "dirty cash" in render_numbered(menu)
    assert render_telegram(menu)["keyboard"]
    commands = declared_commands()
    assert len(commands) >= 40
    assert {c["name"] for c in commands} >= {
        "arena_checkin", "arena_work", "arena_club",
        "arena_heist_go", "arena_board", "arena_referendum",
        "arena_passport", "arena_config"}


# ── generative living-world events ───────────────────────────────

def test_events_generated_daily_novel_and_cultural(arena):
    admin_config(arena, {"preset": "empire_wat"})
    admin_config(arena, {"preset": "fantasy_realm"}, tenant=T2)
    titles = []
    for i in range(14):
        out = arena.tick(T, now=DAY + i * 86400, op_id=f"ev-{i}")
        started = [e for e in out["events"]
                   if e["kind"] == "event_started"
                   and e["event"]["scope"] == "daily"]
        assert len(started) == 1, out
        titles.append(started[0]["event"]["title"])
    assert len(set(titles)) == len(titles)  # no repeats
    # different culture -> different world
    other = arena.tick(T2, now=DAY, op_id="ev-other")
    other_title = next(e["event"]["title"] for e in other["events"]
                       if e["kind"] == "event_started")
    assert other_title not in titles
    living = arena.living_events(T, now=DAY + 13 * 86400)
    assert living["culture"]["world"] == "The Arena"
    assert living["active"]


def test_event_lifecycle_resolve_learn_effects(arena):
    out = arena.tick(T, now=DAY, op_id="life-1")
    event = next(e["event"] for e in out["events"]
                 if e["kind"] == "event_started")
    assert event["status"] == "active" and event["effects"]
    # activity during the event, then resolve next day
    arena.checkin(T, "ada", now=DAY, op_id="life-ci")
    arena.work(T, "ada", now=DAY, op_id="life-w")
    out2 = arena.tick(T, now=DAY + 86400, op_id="life-2")
    resolved = [e for e in out2["events"]
                if e["kind"] == "event_resolved"]
    assert resolved and "outcome" in resolved[0]
    living = arena.living_events(T, now=DAY + 86400)
    assert living["culture"]["resolved_events"] >= 1
    assert living["culture"]["weights"]  # learned


def test_event_generator_injection_clamped_and_novelty(arena):
    def fake_generator(context):
        assert context["culture"]["world"]
        assert context["allowed_effects"]
        return {"title": "The Moon Market Awakens",
                "body": "Traders howl at prices.",
                "kind": "boom",
                "effects": {"work_pay_mult": 99,  # clamped
                            "drift_crypto_pct": 5,
                            "evil_effect": 1000}}  # dropped
    out = arena.generate_event_now(
        T, "boss", "group_admin", generator=fake_generator,
        now=DAY, op_id="gen-1")
    assert out["ok"]
    event = out["event"]
    assert event["source"] == "generator"
    assert event["effects"]["work_pay_mult"] == 2.0
    assert "evil_effect" not in event["effects"]
    # work pay actually bends under the active event
    work = arena.work(T, "ada", now=DAY, op_id="gen-w")
    assert work["gross"] == 60  # 30 * 2.0
    # same generator again: repeat rejected -> seeded fallback
    out2 = arena.generate_event_now(
        T, "boss", "group_admin", generator=fake_generator,
        now=DAY + 3600, op_id="gen-2")
    assert out2["event"]["source"] == "seeded"
    assert out2["event"]["title"] != event["title"]
    # malformed generator output falls back too
    out3 = arena.generate_event_now(
        T, "boss", "group_admin",
        generator=lambda ctx: {"nonsense": True},
        now=DAY + 7200, op_id="gen-3")
    assert out3["event"]["source"] == "seeded"
    assert validate_candidate({"title": "", "effects": {}}) \
        is None
    assert novelty_score(
        {"title": event["title"], "kind": "boom",
         "effects": event["effects"]}, [event]) == 0.0


def test_event_calendar_anchors(arena):
    anchors = calendar_anchors(2026, "en-NG")
    names = {a["name"] for a in anchors}
    assert "Independence Day" in names and "New Year" in names
    # New Year's Day generation is anchor-amplified
    new_year = ts(day=1, month=1, hour=12)
    out = arena.tick(T, now=new_year, op_id="anchor-1")
    event = next(e["event"] for e in out["events"]
                 if e["kind"] == "event_started")
    assert event["anchor"] == "New Year"
    assert "New Year" in event["title"]


def test_seasonal_event_generated_with_season(arena):
    arena.start_season(T, "boss", "group_admin", "Season 9",
                       now=DAY, op_id="se-1")
    out = arena.tick(T, now=DAY, op_id="se-tick")
    scopes = {e["event"]["scope"] for e in out["events"]
              if e["kind"] == "event_started"}
    assert scopes == {"daily", "seasonal"}


# ── notifications exactly-once ───────────────────────────────────

def test_notification_delivery_exactly_once(arena):
    from nomorals.social.chat.notification_ledger import NotificationLedger
    ledger = NotificationLedger(":memory:")
    sent = []

    def transport(person, text):
        sent.append((person, text))
        return f"msg-{len(sent)}"

    intents = [{"member": "ada", "kind": "arena_event",
                "text": "hello", "event_key": "arena:event:x"}]
    first = Arena.deliver_notifications(intents, ledger, transport,
                                        now=DAY)
    second = Arena.deliver_notifications(intents, ledger,
                                         transport, now=DAY)
    assert first[0]["delivered"] and not second[0]["delivered"]
    assert second[0]["suppressed"]
    assert len(sent) == 1
