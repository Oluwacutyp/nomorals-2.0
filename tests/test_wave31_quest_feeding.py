"""Wave 31: core-verb quest feeding, exactly once, buttons.

Arena core verbs (checkin/daily, work, deposit, heist, club,
markets, citizen, monopoly, …) and department verbs (register,
paycheck claim, safe deposit, mine build, slots, …) feed
quests.record_event through the department hub: mutating verbs
auto-start starter + daily, progress banks out of order,
redelivery replays instead of double-counting, a crash between
verb and feed heals on the duplicate, explore dedupes per
distinct place per tenant-local day, and replies carry dynamic
claim/next-step buttons (WA list + TG keyboard + numbered).

Isolated fakes only: arena state in tmp dirs, no network.
"""
from __future__ import annotations

import os
import random
import tempfile
import unittest

TENANT = "whatsapp:120363000000@g.us"
TENANT2 = "whatsapp:120363999999@g.us"
MEMBER = "12345678901"
MEMBER2 = "10987654321"
DAY = 1767268800.0          # 2026-01-01 12:00 UTC (day window)
NIGHT = DAY + 9 * 3600      # 21:00 UTC (night window)


def _ctx(tenant=TENANT, member=MEMBER, message_id="",
         platform="whatsapp", admin=False):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform, chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind="group", sender_id=member,
        is_group_admin=admin, message_id=message_id)


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))

    def handle(self, kind, tail="", ctx=None, now=DAY, **kw):
        from nomorals.arena.binding import handle_arena_command
        return handle_arena_command(
            kind, tail, ctx or _ctx(), arena=self.arena,
            now=now, **kw)

    def menu_text(self, text, ctx=None, now=DAY):
        from nomorals.arena.binding import handle_arena_menu_text
        return handle_arena_menu_text(
            text, ctx or _ctx(), arena=self.arena, now=now)

    @property
    def hub(self):
        from nomorals.arena.departments import resolve_departments
        return resolve_departments(arena=self.arena)

    def progress(self, tenant=TENANT, member=MEMBER, now=DAY):
        return self.hub.quest_progress(tenant, member, now=now)

    def step(self, quest, step_id):
        return next(s for s in quest["steps"]
                    if s["id"] == step_id)

    def balance(self, tenant=TENANT, member=MEMBER):
        return self.arena.economy.balance(tenant, member)


class DerivationTests(unittest.TestCase):
    def test_every_core_verb_derives_events_except_config(self):
        from nomorals.arena.binding import ARENA_KINDS
        from nomorals.arena.engine import (CORE_QUEST_EVENTS,
                                           quest_events_for)
        for kind in ARENA_KINDS:
            events = quest_events_for(
                kind, MEMBER, {"ok": True, "amount": 70,
                               "crew": {MEMBER: "leader"}})
            if kind == "arena_config":
                self.assertEqual(events, [])
            else:
                self.assertTrue(events, kind)
                self.assertIn(kind, CORE_QUEST_EVENTS)
        # refusals prove nothing (except proven-daily below)
        self.assertEqual(quest_events_for(
            "arena_work", MEMBER,
            {"ok": False, "reason": "cooldown"}), [])

    def test_deposit_amount_and_heist_crew_and_reads(self):
        from nomorals.arena.engine import quest_events_for
        dep = quest_events_for("arena_deposit", MEMBER,
                               {"ok": True, "amount": 137})
        self.assertEqual(
            [(e["event"], e["amount"], e["mutating"])
             for e in dep], [("deposit", 137, True)])
        go = quest_events_for(
            "arena_heist_go", MEMBER,
            {"ok": True, "crew": {MEMBER: "leader",
                                  MEMBER2: "lookout"}})
        self.assertEqual({e["member"] for e in go},
                         {MEMBER, MEMBER2})
        self.assertIn("heist", [e["event"] for e in go])
        # spray money never becomes explore amount
        spray = quest_events_for("arena_spray", MEMBER,
                                 {"ok": True, "amount": 500})
        self.assertTrue(all(e["amount"] == 1 for e in spray))
        # subverb reads inside mutating primaries stay reads
        prop = quest_events_for("arena_property", MEMBER,
                                {"ok": True}, [])
        self.assertFalse(any(e["mutating"] for e in prop))
        prop = quest_events_for("arena_property", MEMBER,
                                {"ok": True}, ["buy"])
        self.assertTrue(all(e["mutating"] for e in prop))
        markets = quest_events_for("arena_markets", MEMBER,
                                   {"ok": True})
        self.assertEqual(markets[0]["event"], "markets")
        self.assertFalse(markets[0]["mutating"])

    def test_proven_daily_refusal_derivation(self):
        from nomorals.arena.engine import quest_events_for
        events = quest_events_for(
            "arena_checkin", MEMBER,
            {"ok": False, "reason": "already_checked_in",
             "day": "2026-01-01"})
        self.assertEqual(events[0]["event"], "checkin")
        self.assertEqual(events[0]["dedupe_key"],
                         "checkin:2026-01-01")

    def test_department_derivation(self):
        from nomorals.arena.departments import (
            department_quest_events)
        ok = {"ok": True}
        events, _ = department_quest_events(
            "arena_paycheck", ["claim"], ok)
        self.assertEqual([e["event"] for e in events],
                         ["paycheck_claimed"])
        events, _ = department_quest_events(
            "arena_paycheck", [], ok)
        self.assertEqual(events, [])
        events, _ = department_quest_events(
            "arena_safe", ["deposit", "250"], ok)
        self.assertEqual((events[0]["event"],
                          events[0]["amount"]),
                         ("deposit", 250))
        events, _ = department_quest_events(
            "arena_build", ["gemmine"], ok)
        self.assertEqual(events[0]["event"], "mine")
        events, _ = department_quest_events(
            "arena_build", ["duplex"], ok)
        self.assertNotIn("mine", [e["event"] for e in events])
        events, auto = department_quest_events(
            "arena_quickstart", [], ok)
        self.assertEqual((events, auto), ([], True))
        for name in ("arena_quest", "arena_landconfig",
                     "arena_depart"):
            events, _ = department_quest_events(name, [], ok)
            self.assertEqual(events, [], name)
        events, _ = department_quest_events(
            "arena_register", [], ok)
        self.assertIn("registered", [e["event"] for e in events])
        events, _ = department_quest_events(
            "arena_slots", ["10"], {"ok": False})
        self.assertEqual(events, [])


class QuickstartProgressTests(_Case):
    def test_quickstart_buttons_drive_the_whole_starter(self):
        opened = self.handle("arena_quickstart",
                             ctx=_ctx(message_id="qs-1"))
        self.assertTrue(opened.ok)
        actions = opened.result["menu_actions"]
        self.assertEqual(actions[0]["id"], "quest_claim")
        self.assertEqual(actions[1]["id"], "checkin")
        self.assertIsNotNone(opened.menu)  # WA list render
        self.assertIn("1. 🎁 Claim", opened.reply)
        # tap the check-in button: core verb + quest feed
        leaf = self.menu_text("arena:checkin",
                              ctx=_ctx(message_id="tap-1"),
                              now=DAY + 60)
        self.assertEqual(leaf.command, "arena_checkin")
        self.assertIn("Claimable now", leaf.reply)
        self.assertEqual(
            leaf.result["menu_actions"][1]["id"], "work")
        # numbered claim pick pays starter (+ any daily) once
        before = self.balance()
        claimable = self.progress()["claimable_total"]
        self.assertGreater(claimable, 0)
        picked = self.menu_text("1", ctx=_ctx(message_id="tap-2"),
                                now=DAY + 120)
        self.assertEqual(picked.command, "arena_quest")
        self.assertEqual(self.balance() - before, claimable)
        # duplicate pick message id stands down entirely
        dup = self.menu_text("1", ctx=_ctx(message_id="tap-2"),
                             now=DAY + 180)
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")
        self.assertEqual(self.balance() - before, claimable)

    def test_telegram_buttons_carry_quest_actions(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-tg",
                             platform="telegram"))
        leaf = self.handle(
            "arena_checkin",
            ctx=_ctx(message_id="c-tg", platform="telegram"),
            now=DAY + 60)
        callbacks = [b["callback_data"]
                     for row in leaf.menu["keyboard"] for b in row]
        self.assertIn("arena:quest_claim", callbacks)
        self.assertIn("arena:work", callbacks)

    def test_core_verbs_before_quickstart_bank_out_of_order(self):
        # no quickstart: first mutating verb auto-starts quests
        checkin = self.handle("arena_checkin",
                              ctx=_ctx(message_id="c-1"))
        feed = checkin.result["quest_feed"]
        self.assertEqual(
            {a["quest"] for a in feed["auto_started"]},
            {"starter", "daily"})
        self.handle("arena_work", ctx=_ctx(message_id="w-1"),
                    now=DAY + 60)
        self.handle("arena_deposit", "all",
                    ctx=_ctx(message_id="d-1"), now=DAY + 120)
        self.handle("arena_markets", ctx=_ctx(message_id="m-1"),
                    now=DAY + 180)
        progress = self.progress(now=DAY + 180)
        starter = progress["starter"]
        for done in ("checkin", "work", "explore"):
            self.assertEqual(
                self.step(starter, done)["progress"], 1, done)
        self.assertGreater(
            self.step(starter, "deposit")["progress"], 0)
        self.assertEqual(progress["next_step"], "register")
        # quickstart afterwards banks register, pays welcome,
        # and the claim sweep pays every step + bonus once
        before = self.balance()
        qs = self.handle("arena_quickstart",
                         ctx=_ctx(message_id="qs-late"),
                         now=DAY + 240)
        self.assertTrue(qs.ok)
        self.assertGreater(self.balance(), before)
        # starter flavour repaired to the registered region
        starter = self.progress(now=DAY + 240)["starter"]
        self.assertEqual(starter["region"],
                         qs.result["registration"]["region"])
        self.assertNotIn("your state", starter["title"])
        # welcome bonus funds the rest of the deposit step
        self.handle("arena_deposit", "all",
                    ctx=_ctx(message_id="d-late"), now=DAY + 270)
        claim = self.handle("arena_quest", "claim",
                            ctx=_ctx(message_id="claim-1"),
                            now=DAY + 300)
        self.assertTrue(claim.ok, claim.reply)
        self.assertGreater(claim.result["bonus_paid"], 0)
        again = self.handle("arena_quest", "claim",
                            ctx=_ctx(message_id="claim-2"),
                            now=DAY + 360)
        self.assertFalse(again.ok)
        self.assertEqual(again.result["reason"],
                         "nothing_to_claim")

    def test_reads_never_auto_start_but_bank_explore(self):
        read = self.handle("arena_markets",
                           ctx=_ctx(message_id="m-read"))
        self.assertEqual(
            read.result["quest_feed"]["skipped"][0]["reason"],
            "no_active_quest")
        self.assertIsNone(self.progress()["starter"])
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-2"), now=DAY + 60)
        self.handle("arena_markets", ctx=_ctx(message_id="m-2"),
                    now=DAY + 120)
        starter = self.progress(now=DAY + 120)["starter"]
        self.assertEqual(
            self.step(starter, "explore")["progress"], 1)


class ExactlyOnceTests(_Case):
    def test_duplicate_message_counts_once_everywhere(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-3"))
        first = self.handle("arena_checkin",
                            ctx=_ctx(message_id="c-dup"),
                            now=DAY + 60)
        balance = self.balance()
        second = self.handle("arena_checkin",
                             ctx=_ctx(message_id="c-dup"),
                             now=DAY + 120)
        self.assertTrue(second.duplicate)
        self.assertEqual(second.reply, "")
        self.assertEqual(self.balance(), balance)
        feed = second.result["quest_feed"]
        self.assertTrue(feed["fed"][0]["duplicate"])
        starter = self.progress(now=DAY + 120)["starter"]
        self.assertEqual(
            self.step(starter, "checkin")["progress"], 1)
        self.assertTrue(first.ok)

    def test_crash_between_verb_and_feed_heals_on_redelivery(self):
        from nomorals.arena.binding import _op_id
        ctx = _ctx(message_id="c-crash")
        # core verb ran and receipted; process died before feed
        self.arena.checkin(TENANT, MEMBER, now=DAY,
                           op_id=_op_id(ctx, "arena_checkin"))
        self.assertIsNone(self.progress()["starter"])
        redelivered = self.handle("arena_checkin", ctx=ctx,
                                  now=DAY + 60)
        self.assertTrue(redelivered.duplicate)
        self.assertEqual(redelivered.reply, "")
        starter = self.progress(now=DAY + 60)["starter"]
        self.assertEqual(
            self.step(starter, "checkin")["progress"], 1)

    def test_no_message_id_repeats_are_legitimate(self):
        self.handle("arena_quickstart", ctx=_ctx(message_id="qs-4"))
        self.handle("arena_checkin", ctx=_ctx(message_id="c-4"),
                    now=DAY + 60)
        self.handle("arena_deposit", "10", ctx=_ctx(),
                    now=DAY + 120)
        self.handle("arena_deposit", "15", ctx=_ctx(),
                    now=DAY + 180)
        starter = self.progress(now=DAY + 180)["starter"]
        self.assertEqual(
            self.step(starter, "deposit")["progress"], 25)

    def test_explore_dedupes_per_place_per_day(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-5"))
        self.handle("arena_markets", ctx=_ctx(message_id="m-a"),
                    now=DAY + 60)
        again = self.handle("arena_markets",
                            ctx=_ctx(message_id="m-b"),
                            now=DAY + 120)
        self.assertEqual(
            again.result["quest_feed"]["skipped"][0]["reason"],
            "already_explored_today")
        other = self.handle("arena_gov",
                            ctx=_ctx(message_id="g-a"),
                            now=DAY + 180)
        fed_sources = [f["source"] for f in
                       other.result["quest_feed"]["fed"]]
        self.assertIn("gov", fed_sources)

    def test_proven_daily_refusal_banks_checkin_once(self):
        # checked in outside the binding (no feed at all)
        self.arena.checkin(TENANT, MEMBER, now=DAY, op_id="raw-1")
        refused = self.handle("arena_checkin",
                              ctx=_ctx(message_id="c-late"),
                              now=DAY + 60)
        self.assertFalse(refused.ok)
        self.assertEqual(refused.result["reason"],
                         "already_checked_in")
        starter = self.progress(now=DAY + 60)["starter"]
        self.assertEqual(
            self.step(starter, "checkin")["progress"], 1)
        # a second refusal replays the dedupe-key feed receipt
        refused2 = self.handle("arena_checkin",
                               ctx=_ctx(message_id="c-late-2"),
                               now=DAY + 120)
        self.assertTrue(
            refused2.result["quest_feed"]["fed"][0]["duplicate"])


class DepartmentFeedingTests(_Case):
    def test_register_alone_banks_registered(self):
        out = self.handle("arena_register",
                          ctx=_ctx(message_id="reg-1"))
        self.assertTrue(out.ok, out.reply)
        starter = self.progress()["starter"]
        self.assertEqual(
            self.step(starter, "register")["progress"], 1)
        self.assertEqual(out.result["menu_actions"][0]["id"],
                         "quest_claim")

    def test_safe_deposit_and_paycheck_claim_feed(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-6"))
        self.handle("arena_checkin", ctx=_ctx(message_id="c-6"),
                    now=DAY + 60)
        safe = self.handle("arena_safe", "deposit 10",
                           ctx=_ctx(message_id="safe-1"),
                           now=DAY + 120)
        self.assertTrue(safe.ok, safe.reply)
        starter = self.progress(now=DAY + 120)["starter"]
        self.assertEqual(
            self.step(starter, "deposit")["progress"], 10)
        # careers shift accrues; paycheck claim feeds the daily
        self.hub.careers.work_shift(TENANT, MEMBER, now=DAY + 180,
                                    op_id="shift-6")
        pay = self.handle("arena_paycheck", "claim",
                          ctx=_ctx(message_id="pay-1"),
                          now=DAY + 240)
        self.assertTrue(pay.ok, pay.reply)
        self.assertEqual(
            pay.result["quest_feed"]["fed"][0]["event"],
            "paycheck_claimed")
        daily = self.progress(now=DAY + 240)["daily"]
        for step in daily["steps"]:
            if step["event"] == "paycheck_claimed":
                self.assertEqual(step["progress"], 1)

    def test_heist_feeds_every_crew_member(self):
        leader, crew = "11111111111", "12222222222"
        self.handle("arena_quickstart",
                    ctx=_ctx(member=leader, message_id="qs-h"),
                    now=DAY)
        start = self.handle(
            "arena_heist_start",
            ctx=_ctx(member=leader, message_id="h-1"), now=NIGHT)
        self.assertTrue(start.ok, start.reply)
        # crew member never quickstarted: joining auto-starts
        join = self.handle(
            "arena_heist_join",
            ctx=_ctx(member=crew, message_id="h-2"),
            now=NIGHT + 60)
        self.assertTrue(join.ok, join.reply)
        crew_progress = self.progress(member=crew, now=NIGHT + 60)
        self.assertIsNotNone(crew_progress["starter"])
        self.assertEqual(
            self.step(crew_progress["starter"],
                      "explore")["progress"], 1)
        go = self.handle(
            "arena_heist_go",
            ctx=_ctx(member=leader, message_id="h-3"),
            now=NIGHT + 120, rng=random.Random(3))
        self.assertTrue(go.ok, go.reply)
        fed_members = {f["member"] for f in
                       go.result["quest_feed"]["fed"]
                       if f["event"] == "heist"}
        self.assertEqual(fed_members, {leader, crew})

    def test_claim_sweep_pays_daily_and_starter_once(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-7"))
        self.handle("arena_checkin", ctx=_ctx(message_id="c-7"),
                    now=DAY + 60)
        self.handle("arena_work", ctx=_ctx(message_id="w-7"),
                    now=DAY + 120)
        claimable = self.progress(now=DAY + 120)["claimable"]
        self.assertTrue(any(c["quest"] == "starter"
                            for c in claimable))
        before = self.balance()
        claim = self.handle("arena_quest", "claim",
                            ctx=_ctx(message_id="claim-7"),
                            now=DAY + 180)
        self.assertTrue(claim.ok, claim.reply)
        self.assertEqual(
            self.balance() - before,
            sum(c["reward"] for c in claimable))
        dup = self.handle("arena_quest", "claim",
                          ctx=_ctx(message_id="claim-7"),
                          now=DAY + 240)
        self.assertTrue(dup.duplicate)
        self.assertEqual(
            self.balance() - before,
            sum(c["reward"] for c in claimable))


class MenuPrecedenceTests(_Case):
    def test_most_recent_menu_claims_the_number(self):
        self.handle("arena_home", ctx=_ctx(message_id="home-1"),
                    now=DAY)
        self.handle("arena_quest", ctx=_ctx(message_id="q-1"),
                    now=DAY + 60)
        # quest menu is newest: 2 = daily quest, not core wallet
        picked = self.menu_text("2", ctx=_ctx(message_id="pick-1"),
                                now=DAY + 120)
        self.assertEqual(picked.command, "arena_quest")
        # core home reopened newest: 2 = wallet again
        self.handle("arena_home", ctx=_ctx(message_id="home-2"),
                    now=DAY + 180)
        picked = self.menu_text("2", ctx=_ctx(message_id="pick-2"),
                                now=DAY + 240)
        # core wallet submenu opened (menu-to-menu leaf)
        self.assertEqual(picked.result.get("opened_menu"),
                         "wallet")
        # ordinary chat and out-of-range numbers never eaten
        self.assertIsNone(self.menu_text(
            "hello everyone", ctx=_ctx(message_id="chat-1"),
            now=DAY + 300))
        self.assertIsNone(self.menu_text(
            "99", ctx=_ctx(message_id="chat-2"), now=DAY + 300))
        # another member's number is not claimed by either menu
        self.assertIsNone(self.menu_text(
            "1", ctx=_ctx(member=MEMBER2, message_id="pick-x"),
            now=DAY + 300))


class TenantTests(_Case):
    def test_tenant_isolation_and_preset_regions(self):
        self.handle("arena_checkin", ctx=_ctx(message_id="c-a"))
        other = self.handle(
            "arena_checkin",
            ctx=_ctx(tenant=TENANT2, message_id="c-b"))
        self.assertTrue(other.ok)
        a = self.progress(TENANT, MEMBER)["starter"]
        b = self.progress(TENANT2, MEMBER)["starter"]
        self.assertEqual(self.step(a, "checkin")["progress"], 1)
        self.assertEqual(self.step(b, "checkin")["progress"], 1)
        # tenant preset drives quickstart regions (multi-tenant,
        # never hardcoded): Septorch WAT preset, fresh member
        self.handle("arena_config", "preset=septorch_wat",
                    ctx=_ctx(tenant=TENANT2, message_id="cfg-1",
                             admin=True), now=DAY + 60)
        qs = self.handle(
            "arena_quickstart",
            ctx=_ctx(tenant=TENANT2, member=MEMBER2,
                     message_id="qs-wat"), now=DAY + 120)
        self.assertTrue(qs.ok, qs.reply)
        region = qs.result["registration"]["region"]
        self.assertIn(region, ("Lagos", "Abuja", "Kano",
                               "Port Harcourt"))
        self.assertEqual(qs.result["quest"]["region"], region)

    def test_progress_and_explore_seen_survive_new_hub(self):
        self.handle("arena_quickstart",
                    ctx=_ctx(message_id="qs-8"))
        self.handle("arena_markets", ctx=_ctx(message_id="m-8"),
                    now=DAY + 60)
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.engine import Arena
        arena2 = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        hub2 = DepartmentHub(arena2)
        progress = hub2.quest_progress(TENANT, MEMBER, now=DAY + 120)
        self.assertEqual(
            self.step(progress["starter"], "explore")["progress"],
            1)
        summary = hub2.feed_quest_events(
            TENANT, MEMBER,
            [{"event": "explore", "amount": 1, "source": "markets",
              "mutating": False}],
            base_op="after-restart", now=DAY + 180)
        self.assertEqual(summary["skipped"][0]["reason"],
                         "already_explored_today")

    def test_auto_claim_policy_pays_on_completion(self):
        hub = self.hub
        original = hub._tenant_cfg

        def cfg_with_auto_claim(tenant):
            cfg = dict(original(tenant) or {})
            cfg["quests"] = {"auto_claim": True}
            return cfg
        hub._tenant_cfg = cfg_with_auto_claim
        from nomorals.arena.binding import handle_arena_command
        out = handle_arena_command(
            "arena_checkin", "", _ctx(message_id="c-auto"),
            arena=self.arena, departments=hub, now=DAY)
        self.assertTrue(out.ok, out.reply)
        settlements = out.result["quest_feed"]["settlements"]
        self.assertTrue(any(s["total"] > 0 for s in settlements))
        starter = self.progress()["starter"]
        self.assertTrue(
            self.step(starter, "checkin")["claimed"])


if __name__ == "__main__":
    unittest.main()
