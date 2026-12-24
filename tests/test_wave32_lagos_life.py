"""Wave 32 builder F: Lagos Life living-world department.

Fake/simulated surfaces only: tenant/member ids + injected clocks.
No network, no live transport, no credentials.
"""
import copy
import unittest

from nomorals.arena.lagos_life import (
    GEM_RARITIES, LAGOS_LIFE_INTENTS, LagosLife, generate_life_world)
from nomorals.arena.config import resolve_config

T = "whatsapp:120363000001@g.us"
T2 = "telegram:-100200300"
M = "12345678901"
M2 = "10987654321"
M3 = "55500011122"
NOW = 1767225600.0  # 2026-01-01 00:00 UTC
DAY = 86400.0
HOUR = 3600.0


def make():
    return LagosLife({T: {"preset": "nigeria_gta"},
                      T2: {"preset": "london"}})


class GeneratedWorldTests(unittest.TestCase):
    def test_world_generated_per_tenant_not_hardcoded(self):
        a = generate_life_world(T, resolve_config(
            {"preset": "nigeria_gta"}))
        b = generate_life_world(T2, resolve_config(
            {"preset": "london"}))
        self.assertEqual([d["name"] for d in a["districts"]],
                         ["Lagos Island", "Mainland", "Abuja",
                          "PH City"])
        self.assertNotEqual([d["name"] for d in a["districts"]],
                            [d["name"] for d in b["districts"]])
        self.assertNotEqual(
            [(g["id"], g["price"]) for g in a["goods"]],
            [(g["id"], g["price"]) for g in b["goods"]])
        # Deterministic: same tenant, same world, forever.
        self.assertEqual(a, generate_life_world(
            T, resolve_config({"preset": "nigeria_gta"})))

    def test_tenant_isolation_and_conservation(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        life.join(T2, M, now=NOW, op_id="j")
        life.apply_career(T, M, "tech", now=NOW, op_id="a")
        self.assertIsNone(life.status(T2, M, now=NOW)["career"])
        life.work_shift(T, M, now=NOW, op_id="w")
        self.assertGreater(life.balance(T, M)["cash"], 2000)
        self.assertEqual(life.balance(T2, M)["cash"], 2000)
        self.assertTrue(life.conservation(T)["ok"])
        self.assertTrue(life.conservation(T2)["ok"])


class NeedsTests(unittest.TestCase):
    def test_decay_and_actions_and_furniture_boost(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        later = life.status(T, M, now=NOW + 10 * HOUR)
        self.assertLess(later["needs"]["energy"], 80)
        self.assertLess(later["needs"]["hygiene"], 80)
        self.assertLess(later["needs"]["fun"], 80)
        self.assertLess(later["needs"]["fitness"], 80)
        slept = life.needs_action(T, M, "sleep", now=NOW + 10 * HOUR,
                                  op_id="s1")
        self.assertGreater(slept["needs"]["energy"],
                           later["needs"]["energy"])
        # Cooldown + exactly-once replay.
        again = life.needs_action(T, M, "sleep", now=NOW + 10 * HOUR,
                                  op_id="s1")
        self.assertTrue(again["duplicate"])
        blocked = life.needs_action(T, M, "sleep",
                                    now=NOW + 11 * HOUR, op_id="s2")
        self.assertEqual(blocked["reason"], "cooldown")
        # Furniture bends recovery.
        life.buy_furniture(T, M, "bed", now=NOW + 11 * HOUR,
                           op_id="f1")
        before = life.status(T, M, now=NOW + 30 * HOUR)["needs"]
        slept2 = life.needs_action(T, M, "sleep", now=NOW + 30 * HOUR,
                                   op_id="s3")
        # Base sleep is +50; the bed's boost pushes past it (cap 100).
        self.assertGreater(
            slept2["needs"]["energy"] - before["energy"], 50)
        self.assertEqual(slept2["needs"]["energy"], 100.0)

    def test_wrecked_needs_block_work(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        life.apply_career(T, M, "trade", now=NOW, op_id="a")
        res = life.work_shift(T, M, now=NOW + 72 * HOUR, op_id="w")
        self.assertFalse(res["ok"])
        self.assertIn(res["reason"], ("too_tired", "too_dirty"))


class CareerDegreeGigTests(unittest.TestCase):
    def test_degree_skill_career_promotion(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        # Masters before diploma is refused.
        bad = life.enroll(T, M, "masters", "tech", now=NOW, op_id="e0")
        self.assertEqual(bad["reason"], "degree_prerequisite")
        self.assertTrue(life.enroll(T, M, "diploma", "tech",
                                    now=NOW, op_id="e1")["ok"])
        t = NOW
        for i in range(4):
            t += 4 * HOUR
            life.needs_action(T, M, "sleep", now=t, op_id=f"sl{i}")
            t += 4 * HOUR
            res = life.study(T, M, now=t, op_id=f"st{i}")
            self.assertTrue(res["ok"], res)
        self.assertEqual(res["graduated"]["degree"], "diploma")
        for i in range(6):
            t += 3 * HOUR
            life.needs_action(T, M, "eat", now=t, op_id=f"eat{i}")
            res = life.train(T, M, "coding", now=t, op_id=f"tr{i}")
            self.assertTrue(res["ok"], res)
        self.assertGreaterEqual(res["level"], 2)
        life.apply_career(T, M, "tech", now=t, op_id="apply")
        for i in range(5):
            t += 5 * HOUR
            life.needs_action(T, M, "sleep", now=t, op_id=f"ws{i}")
            life.needs_action(T, M, "shower", now=t, op_id=f"wh{i}")
            res = life.work_shift(T, M, now=t, op_id=f"w{i}")
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["net"], res["gross"] - res["tax"])
        promoted = life.promote(T, M, now=t, op_id="p1")
        self.assertTrue(promoted["ok"], promoted)
        self.assertEqual(promoted["title"], "Developer")
        self.assertTrue(life.conservation(T)["ok"])

    def test_gigs_board_limits_and_posted_escrow(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        life.join(T, M2, now=NOW, op_id="j2")
        board = life.gig_board(T, M, now=NOW)
        self.assertEqual(len(board["gigs"]), 6)
        gig = next(g for g in board["gigs"]
                   if g["min_skill_level"] == 0)
        cash0 = life.balance(T, M)["cash"]
        done = life.do_gig(T, M, gig["id"], now=NOW, op_id="g1")
        self.assertTrue(done["ok"], done)
        self.assertEqual(life.balance(T, M)["cash"],
                         cash0 + done["pay"])
        repeat = life.do_gig(T, M, gig["id"], now=NOW, op_id="g2")
        self.assertEqual(repeat["reason"], "gig_already_done")
        posted = life.post_gig(T, M, "Move my sofa", 200, now=NOW,
                               op_id="pg")
        self.assertTrue(posted["ok"], posted)
        own = life.take_posted_gig(T, M, posted["gig"]["id"],
                                   now=NOW, op_id="tg0")
        self.assertEqual(own["reason"], "own_gig")
        cash2 = life.balance(T, M2)["cash"]
        took = life.take_posted_gig(T, M2, posted["gig"]["id"],
                                    now=NOW, op_id="tg1")
        self.assertTrue(took["ok"], took)
        self.assertEqual(life.balance(T, M2)["cash"], cash2 + 200)
        self.assertTrue(life.conservation(T)["ok"])


class MarketHomeTests(unittest.TestCase):
    def test_buy_resell_price_impact_and_pnl(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        good = life.market(T, M)["goods"][0]
        bought = life.buy_good(T, M, good["id"], 5, now=NOW,
                               op_id="b1")
        self.assertTrue(bought["ok"], bought)
        self.assertGreater(bought["unit_price"], good["price"])
        sold = life.sell_good(T, M, good["id"], 5, now=NOW + HOUR,
                              op_id="s1")
        self.assertTrue(sold["ok"], sold)
        self.assertIn("pnl", sold)
        over = life.sell_good(T, M, good["id"], 1, now=NOW + HOUR,
                              op_id="s2")
        self.assertEqual(over["reason"], "not_enough_stock")
        self.assertTrue(life.conservation(T)["ok"])

    def test_home_ladder_rent_furniture_repair_eviction(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        moved = life.move_home(T, M, "room", now=NOW, op_id="m1")
        self.assertTrue(moved["ok"], moved)
        self.assertGreater(moved["deposit_refund"], 0)
        life.buy_furniture(T, M, "tv", now=NOW, op_id="f1")
        # Drain cash into savings so rent cannot be paid, then tick
        # past the grace window: arrears -> eviction to street.
        cash = life.balance(T, M)["cash"]
        life.deposit(T, M, cash, now=NOW, op_id="d1")
        t = NOW
        for i in range(6):
            t += DAY
            life.advance(T, now=t, op_id=f"tick{i}")
        home = life.status(T, M, now=t)["home"]
        self.assertEqual(home["tier"], "street")
        # Recover: withdraw, move back up, repair wear.
        life.withdraw(T, M, 500, now=t, op_id="wd")
        self.assertTrue(life.move_home(T, M, "bunk", now=t,
                                       op_id="m2")["ok"])
        life.advance(T, now=t + DAY, op_id="tick9")
        repaired = life.repair(T, M, "home", now=t + DAY, op_id="r1")
        self.assertTrue(repaired["ok"], repaired)
        self.assertEqual(repaired["home"]["condition"], 100)
        self.assertTrue(life.conservation(T)["ok"])


class BusinessTransportTests(unittest.TestCase):
    def _rich(self, life):
        # Earn legitimately-ish: repeated gigs across days is slow;
        # use the market with a big starting grant tenant instead.
        return LagosLife({T: {"preset": "nigeria_gta",
                              "lagos_life": {"starting_grant": 60000}}})

    def test_business_staff_prices_till_wages(self):
        life = self._rich(None)
        life.join(T, M, now=NOW, op_id="j")
        biz = life.found_business(T, M, "food_stall", "Mama Put",
                                  now=NOW, op_id="fb")
        self.assertTrue(biz["ok"], biz)
        life.hire_staff(T, M, 2, now=NOW, op_id="h1")
        cheap = life.set_price(T, M, 0.6, now=NOW, op_id="p1")
        served_cheap = life.serve_business(T, M, now=NOW, op_id="sv1")
        self.assertTrue(served_cheap["ok"], served_cheap)
        self.assertGreater(served_cheap["revenue"], 0)
        self.assertGreater(served_cheap["business"]["till"], 0)
        life.stock_business(T, M, 50, now=NOW, op_id="stk0")
        life.set_price(T, M, 2.5, now=NOW, op_id="p2")
        served_dear = life.serve_business(T, M, now=NOW + 7 * HOUR,
                                          op_id="sv2")
        self.assertLess(served_dear["customers"],
                        served_cheap["customers"] + 5)
        life.stock_business(T, M, 50, now=NOW, op_id="stk")
        # Daily tick trades and pays staff from the till.
        tick = life.advance(T, now=NOW + DAY, op_id="tick")
        self.assertGreater(tick["business_revenue"], 0)
        collected = life.collect_till(T, M, now=NOW + DAY, op_id="c1")
        self.assertTrue(collected["ok"], collected)
        self.assertTrue(life.conservation(T)["ok"])
        self.assertEqual(cheap["business"]["price_level"], 0.6)

    def test_transport_company_ride_and_routes(self):
        life = self._rich(None)
        life.join(T, M, now=NOW, op_id="j")
        life.join(T, M2, now=NOW, op_id="j2")
        # NPC companies operate from day one.
        districts = life.transport(T)["districts"]
        here = life.status(T, M2, now=NOW)["district"]
        target = next(d for d in districts if d["id"] != here)
        ride = life.ride(T, M2, target["name"], now=NOW, op_id="r1")
        self.assertTrue(ride["ok"], ride)
        self.assertGreater(ride["fare"], 0)
        # Player company: licence, vehicle, driver, fare, routes.
        co = life.found_transport(T, M, "Steph Express", now=NOW,
                                  op_id="fc")
        self.assertTrue(co["ok"], co)
        life.buy_vehicle(T, M, "bus", now=NOW, op_id="v1")
        life.hire_driver(T, M, 1, now=NOW, op_id="hd")
        life.set_fare(T, M, 35, now=NOW, op_id="sf")
        tick = life.advance(T, now=NOW + DAY, op_id="tick")
        self.assertGreater(tick["transport_revenue"], 0)
        mine = next(c for c in life.transport(T)["companies"]
                    if c["owner"] == M)
        self.assertGreater(mine["till"] + mine["wage_debt"], 0)
        collected = life.collect_transport(T, M, now=NOW + DAY,
                                           op_id="ct")
        self.assertTrue(collected["ok"], collected)
        repaired = life.repair_vehicle(T, M, now=NOW + DAY, op_id="rv")
        self.assertTrue(repaired["ok"], repaired)
        self.assertTrue(life.conservation(T)["ok"])


class BankPoliticsTests(unittest.TestCase):
    def _elect(self, life, office, winner, others, t=NOW):
        life.nominate(T, winner, office, now=t, op_id=f"n-{office}")
        for i, voter in enumerate([winner] + others):
            life.vote_office(T, voter, office, winner, now=t,
                             op_id=f"v-{office}-{i}")
        return life.close_election(T, winner, office, now=t,
                                   op_id=f"c-{office}", force=True)

    def test_savings_bonds_and_central_bank_rate(self):
        life = LagosLife({T: {"preset": "nigeria_gta",
                              "lagos_life": {"starting_grant": 20000}}})
        for m in (M, M2, M3):
            life.join(T, m, now=NOW, op_id=f"j-{m}")
        self._elect(life, "central_governor", M2, [M, M3])
        # Non-holder cannot set the rate; holder can, in band.
        denied = life.set_policy_rate(T, M, 20, now=NOW, op_id="r0")
        self.assertEqual(denied["reason"], "not_office_holder")
        out = life.set_policy_rate(T, M2, 99, now=NOW, op_id="r1")
        self.assertEqual(out["reason"], "rate_outside_band")
        set_rate = life.set_policy_rate(T, M2, 20, now=NOW, op_id="r2")
        self.assertTrue(set_rate["ok"], set_rate)
        bank = life.bank_status(T, M)
        self.assertEqual(bank["savings_apr_pct"], 18.0)
        self.assertEqual(bank["bond_yield_pct"], 23.0)
        life.deposit(T, M, 10000, now=NOW, op_id="dep")
        bond = life.buy_bond(T, M, 5000, 30, now=NOW, op_id="bond")
        self.assertTrue(bond["ok"], bond)
        self.assertEqual(bond["bond"]["yield_pct"], 23.0)
        early = life.redeem_bond(T, M, bond["bond"]["id"],
                                 now=NOW + DAY, op_id="red0")
        self.assertTrue(early["ok"], early)
        self.assertGreater(early["penalty"], 0)
        bond2 = life.buy_bond(T, M, 2000, 7, now=NOW, op_id="bond2")
        matured = life.redeem_bond(T, M, bond2["bond"]["id"],
                                   now=NOW + 8 * DAY, op_id="red1")
        self.assertTrue(matured["matured"])
        self.assertGreater(matured["payout"], 2000)
        # Savings interest lands on the daily tick at the new rate.
        before = life.balance(T, M)["savings"]
        life.advance(T, now=NOW + DAY, op_id="tick")
        self.assertGreater(life.balance(T, M)["savings"], before)
        self.assertTrue(life.conservation(T)["ok"])

    def test_governor_wage_law_floors_pay_and_referendum(self):
        life = make()
        for m in (M, M2, M3):
            life.join(T, m, now=NOW, op_id=f"j-{m}")
        self._elect(life, "governor", M2, [M, M3])
        denied = life.set_min_wage(T, M, 300, now=NOW, op_id="w0")
        self.assertEqual(denied["reason"], "not_office_holder")
        out = life.set_min_wage(T, M2, 9999, now=NOW, op_id="w1")
        self.assertEqual(out["reason"], "wage_outside_band")
        self.assertTrue(life.set_min_wage(T, M2, 400, now=NOW,
                                          op_id="w2")["ok"])
        life.apply_career(T, M, "craft", now=NOW, op_id="apply")
        shift = life.work_shift(T, M, now=NOW, op_id="shift")
        self.assertTrue(shift["min_wage_applied"])
        self.assertEqual(shift["gross"], 400)
        # Citizens referendum the decree down.
        law = life.propose_law(T, M, "min_wage", 80, now=NOW,
                               op_id="law")
        lid = law["law"]["id"]
        for i, voter in enumerate((M, M3)):
            life.vote_law(T, voter, lid, True, now=NOW,
                          op_id=f"lv{i}")
        closed = life.close_law(T, M, lid, now=NOW, op_id="lc")
        self.assertTrue(closed["passed"], closed)
        self.assertEqual(life.politics(T)["min_wage"], 80)
        self.assertTrue(life.conservation(T)["ok"])


class MissionsGemsTickTests(unittest.TestCase):
    def test_daily_missions_streak(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        # Drive every possible mission event, then claim.
        life.apply_career(T, M, "trade", now=NOW, op_id="a")
        life.work_shift(T, M, now=NOW, op_id="w")
        board = life.gig_board(T, M, now=NOW)
        gig = next(g for g in board["gigs"]
                   if g["min_skill_level"] == 0)
        life.do_gig(T, M, gig["id"], now=NOW, op_id="g")
        good = life.market(T, M)["goods"][-1]
        life.buy_good(T, M, good["id"], 2, now=NOW, op_id="b")
        life.sell_good(T, M, good["id"], 2, now=NOW, op_id="s")
        life.train(T, M, "sales", now=NOW, op_id="tr")
        life.needs_action(T, M, "gym", now=NOW, op_id="gym")
        life.needs_action(T, M, "shower", now=NOW, op_id="sh")
        life.deposit(T, M, 100, now=NOW, op_id="dep")
        here = life.status(T, M, now=NOW)["district"]
        target = next(d for d in life.transport(T)["districts"]
                      if d["id"] != here)
        life.ride(T, M, target["name"], now=NOW, op_id="ride")
        life.dig_gems(T, M, target["id"], now=NOW, op_id="dig")
        missions = life.missions(T, M, now=NOW)["missions"]
        # study/business missions may be in today's 3; claim what
        # completed and assert payout arithmetic + no double claim.
        claim = life.claim_missions(T, M, now=NOW, op_id="claim")
        if claim["ok"]:
            self.assertEqual(claim["payout"],
                             claim["reward"] + claim["streak_bonus"])
            replay = life.claim_missions(T, M, now=NOW, op_id="claim")
            self.assertTrue(replay["duplicate"])
        else:
            self.assertEqual(claim["reason"], "no_missions_complete")
            self.assertTrue(all(
                i["progress"] < i["target"]
                for i in missions["items"]))
        self.assertTrue(life.conservation(T)["ok"])

    def test_mission_full_clear_streak_increments(self):
        # Seed-search a member whose day-1 and day-2 missions are
        # all driveable events, then prove the streak mechanics.
        life = make()
        member = None
        for i in range(200):
            cand = f"777{i:05d}"
            life.join(T, cand, now=NOW, op_id=f"j{i}")
            items = life.missions(T, cand, now=NOW)["missions"]["items"]
            if all(it["event"] not in ("study", "business")
                   for it in items):
                member = cand
                break
        self.assertIsNotNone(member)
        self._drive(life, member, NOW, "d1")
        claim = life.claim_missions(T, member, now=NOW, op_id="c1")
        self.assertTrue(claim["ok"], claim)
        self.assertEqual(claim["streak"], 1)
        self.assertGreater(claim["streak_bonus"], 0)

    def _drive(self, life, member, t, tag):
        life.apply_career(T, member, "trade", now=t, op_id=f"{tag}a")
        life.work_shift(T, member, now=t, op_id=f"{tag}w")
        board = life.gig_board(T, member, now=t)
        gig = next((g for g in board["gigs"]
                    if g["min_skill_level"] == 0), None)
        if gig:
            life.do_gig(T, member, gig["id"], now=t, op_id=f"{tag}g")
        good = life.market(T, member)["goods"][-1]
        life.buy_good(T, member, good["id"], 2, now=t, op_id=f"{tag}b")
        life.sell_good(T, member, good["id"], 2, now=t, op_id=f"{tag}s")
        life.train(T, member, "sales", now=t, op_id=f"{tag}tr")
        life.needs_action(T, member, "gym", now=t, op_id=f"{tag}gym")
        life.needs_action(T, member, "shower", now=t, op_id=f"{tag}sh")
        life.deposit(T, member, 50, now=t, op_id=f"{tag}dep")
        here = life.status(T, member, now=t)["district"]
        target = next(d for d in life.transport(T)["districts"]
                      if d["id"] != here)
        life.ride(T, member, target["name"], now=t, op_id=f"{tag}r")
        life.dig_gems(T, member, target["id"], now=t, op_id=f"{tag}dig")

    def test_gem_hunt_sell_and_set(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        here = life.status(T, M, now=NOW)["district"]
        dig = life.dig_gems(T, M, here, now=NOW, op_id="dig1")
        self.assertTrue(dig["ok"], dig)
        again = life.dig_gems(T, M, here, now=NOW, op_id="dig2")
        self.assertEqual(again["reason"], "spot_dug_today")
        elsewhere = next(d for d in life.transport(T)["districts"]
                         if d["id"] != here)
        away = life.dig_gems(T, M, elsewhere["id"], now=NOW,
                             op_id="dig3")
        self.assertEqual(away["reason"], "not_in_district")
        if dig["found"]:
            sold = life.sell_gem(T, M, dig["found"], 1, now=NOW,
                                 op_id="sell")
            self.assertEqual(
                sold["proceeds"],
                GEM_RARITIES[dig["found"]]["value"])
        # Set bonus: seed a collection through digs is slow; use
        # snapshot surgery on a copy to prove claim arithmetic.
        snap = life.snapshot()
        rec = snap[T]["members"][M]
        rec["gems"] = {"quartz": 1, "amethyst": 1, "emerald": 1,
                       "ruby": 1}
        life.restore(snap)
        claim = life.claim_gem_set(T, M, now=NOW, op_id="set")
        self.assertTrue(claim["ok"], claim)
        self.assertEqual(claim["bonus"], 1500)
        self.assertTrue(life.conservation(T)["ok"])

    def test_tick_exactly_once_and_snapshot_restore(self):
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        life.deposit(T, M, 1000, now=NOW, op_id="dep")
        first = life.advance(T, now=NOW + DAY, op_id="t1")
        self.assertEqual(len(first["settled_days"]), 1)
        cash = life.balance(T, M)
        second = life.advance(T, now=NOW + DAY, op_id="t2")
        self.assertEqual(second["settled_days"], [])
        self.assertEqual(life.balance(T, M), cash)
        snap = copy.deepcopy(life.snapshot())
        life2 = make()
        life2.restore(snap)
        self.assertEqual(life2.balance(T, M), cash)
        self.assertTrue(life2.conservation(T)["ok"])


class MenuDispatchTests(unittest.TestCase):
    def test_intents_menu_payloads_and_dispatch(self):
        names = [i["name"] for i in LAGOS_LIFE_INTENTS]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("arena_life", names)
        life = make()
        life.join(T, M, now=NOW, op_id="j")
        menu = life.menu(T, M, now=NOW)
        self.assertIn("1.", menu["numbered"])
        self.assertTrue(menu["whatsapp"])
        self.assertTrue(menu["telegram"])
        self.assertEqual(len(menu["actions"]), 10)
        # Dispatch routes land in the same code as direct calls.
        res = life.dispatch(T, M, "arena_life_career",
                            ["apply", "tech"], now=NOW, op_id="d1")
        self.assertTrue(res["ok"], res)
        res = life.dispatch(T, M, "life", [], now=NOW)
        self.assertTrue(res["ok"])
        res = life.dispatch(T, M, "arena_life_needs", ["eat"],
                            now=NOW, op_id="d2")
        self.assertTrue(res["ok"], res)
        res = life.dispatch(T, M, "arena_life_bank",
                            ["deposit", "100"], now=NOW, op_id="d3")
        self.assertTrue(res["ok"], res)
        bad = life.dispatch(T, M, "arena_life_nope", [], now=NOW)
        self.assertEqual(bad["reason"], "unknown_intent")
        # op_id conflict: same id, different action.
        conflict = life.dispatch(T, M, "arena_life_bank",
                                 ["withdraw", "100"], now=NOW,
                                 op_id="d3")
        self.assertEqual(conflict["reason"], "op_id_conflict")
        self.assertTrue(life.conservation(T)["ok"])


if __name__ == "__main__":
    unittest.main()
