"""Wave 56 builder A: living seasonal wiring.

Routes arena_seasonal* / arena_christmas_eve +
arena:seasonal_* / arena:christmas_eve / seasonal:* through
departments/binding, persists one SeasonalGrounds per arena
store, ticks beside department ticks (tenant-local day),
publishes hooks into living news, feeds proven carnival
plays / quest claims into hidden achievements, and posts
join/random reward legs through the canonical group ledger
(treasury-funded, exactly once, pending-labelled when the
treasury is short — never minted).  The Christmas Eve
Carnival stays a labelled fake-leg preview.  No phone
numbers; no network.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

TENANT = "whatsapp:120363000000@g.us"
TENANT2 = "telegram:-100999"
# 2026-12-24 17:00 UTC = 18:00 Lagos, Christmas Eve peak
NOW = datetime(2026, 12, 24, 17,
               tzinfo=timezone.utc).timestamp()
DAY = 24 * 3600
NG_PATCH = {"locale": "en-NG", "timezone": "Africa/Lagos",
            "seasonal": {"traditions": ["civic", "christian",
                                        "islamic"]}}


def _ctx(tenant=TENANT, member="ada", message_id="",
         platform="whatsapp", admin=False, owner=False,
         name="Ada"):
    from nomorals.arena.binding import ArenaCommandContext
    return ArenaCommandContext(
        platform=platform,
        chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind="group",
        sender_id=member, sender_name=name,
        is_group_admin=admin, is_group_owner=owner,
        message_id=message_id)


class _ArenaCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from nomorals.arena.engine import Arena
        self.arena = Arena(
            data_dir=os.path.join(self._tmp.name, "a"),
            economy_dir=os.path.join(self._tmp.name, "e"))
        self._seq = 0
        out = self.arena.configure(
            TENANT, "ada", "group_admin", dict(NG_PATCH),
            now=NOW, op_id="cfg-ng")
        self.assertTrue(out.get("ok"), out)

    def handle(self, kind, tail="", ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_command
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_command(
            kind, tail, ctx, arena=self.arena, now=now)

    def menu_text(self, text, ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_menu_text
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_menu_text(
            text, ctx, arena=self.arena, now=now)

    def hub(self):
        from nomorals.arena.departments import resolve_departments
        return resolve_departments(arena=self.arena)

    def fund(self, member="ada", amount=50000, tenant=TENANT):
        self.arena.economy.verify_member(tenant, member)
        self.arena.economy.award(
            tenant, member, amount, "test seed",
            op_id=f"seed:{tenant}:{member}")

    def seed_treasury(self, amount, member="ada",
                      tenant=TENANT):
        self.arena.economy.contribute_treasury(
            tenant, member, amount,
            op_id=f"treasury-seed:{tenant}:{amount}")


class CatalogPinningTests(_ArenaCase):
    def test_seasonal_catalog_pinned(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.seasonal import seasonal_integrator_bundle
        from nomorals.social.chat import control, parity, wa_routes
        bundle = seasonal_integrator_bundle()
        kinds = [e["command"] for e in bundle["catalog"]]
        self.assertEqual(len(kinds), 16)  # 9 w56 + 7 deep w57
        self.assertEqual(
            [e["command"] for e in bundle["control"]], kinds)
        self.assertEqual(list(departments.SEASONAL_KINDS),
                         kinds)
        self.assertEqual(list(binding.SEASONAL_KINDS), kinds)
        self.assertEqual(
            list(control.ARENA_SEASONAL_COMMANDS), kinds)
        self.assertEqual(
            list(wa_routes.ARENA_WA_SEASONAL_COMMANDS), kinds)
        self.assertEqual(
            set(parity.ARENA_SEASONAL_KINDS), set(kinds))
        blurbs = {e["command"]: e["what"]
                  for e in bundle["catalog"]}
        for entry in departments.seasonal_catalog_entries():
            self.assertEqual(entry["blurb"],
                             blurbs[entry["name"]])
        for kind in kinds:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertIn(kind, control.ARENA_MENU_COMMANDS)
            self.assertIn(
                kind, wa_routes.ARENA_WA_MENU_COMMANDS)
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertTrue(
                control.caller_may_run(kind, False))
        self.assertEqual(
            binding.classify_arena_verb("seasonal"),
            "arena_seasonal")
        self.assertEqual(
            binding.classify_arena_verb("holidays"),
            "arena_seasonal_calendar")
        self.assertEqual(
            binding.classify_arena_verb("christmas_eve"),
            "arena_christmas_eve")
        for verb in ("arc", "combo", "personal", "economy",
                     "countdown", "chain", "traditions"):
            self.assertEqual(
                binding.classify_arena_verb(
                    f"seasonal_{verb}"),
                f"arena_seasonal_{verb}")
        self.assertIsNone(
            binding.classify_arena_verb("seasonal_nope"))
        self.assertIsNone(binding.classify_arena_verb("status"))
        # arena totals: 187 saga w55 -> 196 (+9 seasonal w56) -> 203 (+7 deep w57) -> 211 (+2 armoury/hire, +1 canary, +5 empire hub/index) -> 511 (+300 floor)
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 511)  # +2 armoury/hire, +1 canary, +5 empire hub/index, +300 floor
        self.assertEqual(
            len(set(binding.ALL_ARENA_KINDS)), 511)  # +2 armoury/hire, +1 canary, +5 empire hub/index, +300 floor
        self.assertEqual(
            len(departments.all_catalog_entries()), 211)  # +2 armoury/hire, +1 canary, +5 empire hub/index (floor excluded)
        self.assertEqual(len(control.ARENA_ALL_COMMANDS), 511)  # +2 armoury/hire, +1 canary, +5 empire hub/index, +300 floor
        self.assertEqual(len(parity.ARENA_ALL_KINDS), 511)  # +2 armoury/hire, +1 canary, +5 empire hub/index, +300 floor
        self.assertEqual(
            len(wa_routes.ARENA_WA_ALL_COMMANDS), 511)  # +2 armoury/hire, +1 canary, +5 empire hub/index, +300 floor

    def test_config_policy_key(self):
        from nomorals.arena.config import resolve_config, validate_patch
        cfg = resolve_config(
            {"seasonal": {"traditions": ["christian"]}})
        self.assertEqual(
            cfg["seasonal"]["traditions"], ["christian"])
        patch = validate_patch(
            {"seasonal": {"traditions": ["islamic"]}})
        self.assertEqual(
            patch["seasonal"]["traditions"], ["islamic"])

    def test_callback_gate_and_parity_cells(self):
        from nomorals.social.chat import control, parity
        self.assertTrue(control.callback_may_run(
            "arena:seasonal_join_christmas_eve"))
        self.assertTrue(control.callback_may_run(
            "arena:christmas_eve"))
        self.assertTrue(control.callback_may_run(
            "seasonal:seasonal_board"))
        # dynamic family prefix passes the adapter gate like
        # carnival_/guild_; the grounds refuse unknown ids
        # in words at dispatch (dynamic tap gate test below)
        self.assertTrue(control.callback_may_run(
            "arena:seasonal_join_nope_fest"))
        matrix = parity.build_matrix()
        for command in ("arena_seasonal",
                        "arena_christmas_eve"):
            self.assertEqual(
                matrix.cell(command, "telegram-public")
                .verdict, parity.Verdict.WORKS)
            self.assertIn(
                matrix.cell(command, "whatsapp-group")
                .verdict,
                (parity.Verdict.WORKS,
                 parity.Verdict.DEGRADED))


class DispatchTests(_ArenaCase):
    def test_every_primary_answers_with_menu_never_silent(self):
        from nomorals.arena.binding import SEASONAL_KINDS
        for kind in SEASONAL_KINDS:
            result = self.handle(kind)
            self.assertIsNotNone(result, kind)
            self.assertTrue(result.reply.strip(), kind)
            self.assertIn("1.", result.reply, kind)
            self.assertIsNotNone(result.menu, kind)
            tg = result.result["telegram"]
            self.assertTrue(tg["keyboard"], kind)
            for row in tg["keyboard"]:
                for btn in row:
                    self.assertLessEqual(
                        len(btn["callback_data"].encode()), 64)
                    callback = btn["callback_data"]
                    # menu pagination nav (arena:menuPage<n>)
                    # is a live page turn, not a seasonal leaf:
                    # unlocked Wear titles push the Living
                    # Year menu past one page.  It is allowed
                    # only when tapping it opens that page.
                    if callback.startswith("arena:menuPage") \
                            and callback[14:].isdigit():
                        page = self.menu_text(callback)
                        self.assertIsNotNone(page, btn)
                        self.assertTrue(page.ok, page.reply)
                        self.assertIn(
                            f"({callback[14:]}/", page.reply)
                        continue
                    self.assertTrue(
                        callback.startswith("arena:seasonal_")
                        or callback in (
                            "arena:christmas_eve",
                            "arena:dept_home"), btn)
            wa = result.result["whatsapp"]
            self.assertTrue(
                wa.get("buttons") or wa.get("rows"), kind)
            # discord/web parity renders ride the result
            self.assertTrue(result.result["discord"], kind)
            self.assertTrue(result.result["web"], kind)
        # christmas eve preview is honestly fake-legged
        eve = self.handle("arena_christmas_eve", "2026")
        self.assertTrue(eve.ok, eve.reply)
        self.assertFalse(eve.result["bound"])
        self.assertTrue(eve.result["fake_legs"])
        self.assertIn("Preview", eve.reply)
        self.assertTrue(eve.result["proof"]["preview"])
        self.assertNotIn(TENANT, json.dumps(
            eve.result["proof"]))

    def test_verb_namespace_nested_and_unknown(self):
        result = self.handle("arena", "seasonal")
        self.assertEqual(result.command, "arena_seasonal")
        self.assertTrue(result.ok, result.reply)
        self.assertIn("Christmas Eve", result.reply)
        result = self.handle("arena", "seasonal calendar")
        self.assertEqual(result.command,
                         "arena_seasonal_calendar")
        result = self.handle("arena", "holidays all")
        self.assertEqual(result.command,
                         "arena_seasonal_calendar")
        self.assertGreater(
            result.result["calendar"]["count"], 50)
        result = self.handle("arena", "christmas_eve 2026")
        self.assertEqual(result.command,
                         "arena_christmas_eve")
        self.assertIsNone(self.handle("arena", "status"))
        self.assertIsNone(self.handle("arena", "seasonal_nope"))
        self.assertIsNone(
            self.handle("arena_seasonal_nope"))

    def test_numbered_dynamic_and_native_taps(self):
        self.fund()
        self.seed_treasury(20000)
        home = self.handle("arena_seasonal")
        actions = home.result["menu_actions"]
        join_action = next(
            a for a in actions
            if a["id"] == "seasonal_join_christmas_eve")
        self.assertIn("Christmas Eve", join_action["label"])
        picked = self.menu_text("2")  # 2 = join live observance
        self.assertEqual(picked.command,
                         "arena_seasonal_join")
        self.assertTrue(picked.ok, picked.reply)
        tap = self.menu_text("arena:seasonal_board")
        self.assertEqual(tap.command, "arena_seasonal_board")
        self.assertIn("Ada", tap.reply)
        native = self.menu_text("seasonal:seasonal_next")
        self.assertEqual(native.command,
                         "arena_seasonal_next")
        dynamic = self.menu_text(
            "arena:seasonal_join_christmas_eve",
            ctx=_ctx(member="bola", message_id="dyn-1",
                     name="Bola"))
        self.assertTrue(dynamic.ok, dynamic.reply)
        # unknown dynamic id refuses with buttons, no state
        bogus = self.menu_text(
            "arena:seasonal_join_nope_fest",
            ctx=_ctx(member="chidi", message_id="dyn-2",
                     name="Chidi"))
        self.assertFalse(bogus.ok)
        self.assertIn("1.", bogus.reply)
        self.assertIsNotNone(bogus.menu)
        # another member's number is not eaten (no session)
        stranger = self.menu_text(
            "1", ctx=_ctx(member="dara", message_id="s1",
                          name="Dara"))
        self.assertIsNone(stranger)

    def test_telegram_keyboards_and_world_door(self):
        result = self.handle(
            "arena_seasonal",
            ctx=_ctx(platform="telegram", message_id="tg1"))
        self.assertEqual(result.menu["kind"],
                         "inline_keyboard")
        callbacks = [b["callback_data"]
                     for row in result.menu["keyboard"]
                     for b in row]
        self.assertIn("arena:seasonal_join_christmas_eve",
                      callbacks)
        self.assertIn("arena:christmas_eve", callbacks)
        # world menu door reaches seasonal in two taps
        self.handle("arena_home")
        world = self.menu_text("arena:world_menu")
        self.assertIsNotNone(world)
        door = self.menu_text("arena:seasonal")
        self.assertEqual(door.command, "arena_seasonal")
        self.assertTrue(door.ok, door.reply)

    def test_refusals_carry_buttons(self):
        refused = self.handle("arena_seasonal_titles",
                              "equip Heart of the Fair")
        self.assertFalse(refused.ok)
        self.assertIn("1.", refused.reply)
        self.assertIsNotNone(refused.menu)
        # guessing a hidden title confirms nothing
        self.assertNotIn("Heart of the Fair", refused.reply)
        usage = self.handle("arena_seasonal", "bogusverb")
        self.assertFalse(usage.ok)
        self.assertIn("1.", usage.reply)
        self.assertIsNotNone(usage.menu)


class CanonicalLedgerTests(_ArenaCase):
    def test_join_reward_exactly_once_on_ledger(self):
        self.fund(amount=50000)
        self.seed_treasury(20000)
        total_before = sum(
            self.arena.economy.balances(TENANT).values())
        joined = self.handle(
            "arena_seasonal_join", "christmas_eve",
            ctx=_ctx(message_id="join-1"))
        self.assertTrue(joined.ok, joined.reply)
        self.assertTrue(joined.result["bound"])
        self.assertFalse(joined.result["fake_legs"])
        legs = joined.result["legs"]
        self.assertTrue(legs)
        self.assertTrue(all(
            leg["src"] == "treasury"
            and leg["dst"] == "member"
            and leg["fake"] is False for leg in legs), legs)
        reward = sum(leg["amount"] for leg in legs)
        self.assertGreater(reward, 0)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"),
            50000 - 20000 + reward)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT),
            20000 - reward)
        self.assertEqual(
            sum(self.arena.economy.balances(TENANT).values()),
            total_before)
        # redelivery stands down, pays nothing twice
        dup = self.handle(
            "arena_seasonal_join", "christmas_eve",
            ctx=_ctx(message_id="join-1"))
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT),
            20000 - reward)
        # second join (new message) refuses, moves nothing
        again = self.handle(
            "arena_seasonal_join", "christmas_eve",
            ctx=_ctx(message_id="join-2"))
        self.assertFalse(again.ok)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT),
            20000 - reward)
        # hidden honours unlocked by the eve join
        titles = self.handle("arena_seasonal_titles")
        self.assertIn("Christmas Eve Founder", titles.reply)
        equip = next(
            a for a in titles.result["menu_actions"]
            if a["id"].startswith("seasonal_equip_"))
        worn = self.menu_text(f"arena:{equip['id']}")
        self.assertTrue(worn.ok, worn.reply)

    def test_random_reward_and_pending_when_treasury_short(self):
        # empty treasury: points bank, leg pending + labelled,
        # nothing minted
        claimed = self.handle(
            "arena_seasonal_random",
            ctx=_ctx(message_id="rand-1"))
        self.assertTrue(claimed.ok, claimed.reply)
        self.assertFalse(claimed.result["bound"])
        self.assertTrue(claimed.result["pending_legs"])
        self.assertIn("pending", claimed.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 0)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT), 0)
        again = self.handle(
            "arena_seasonal_random",
            ctx=_ctx(message_id="rand-2"))
        self.assertFalse(again.ok)
        # funded treasury pays the next member canonically
        self.fund(amount=10000)
        self.seed_treasury(5000)
        paid = self.handle(
            "arena_seasonal_random",
            ctx=_ctx(member="bola", message_id="rand-3",
                     name="Bola"))
        self.assertTrue(paid.ok, paid.reply)
        self.assertTrue(paid.result["bound"])
        reward = sum(leg["amount"]
                     for leg in paid.result["legs"])
        self.assertEqual(
            self.arena.economy.balance(TENANT, "bola"),
            reward)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT),
            5000 - reward)

    def test_admin_force_tick_stranger_refused(self):
        refused = self.handle("arena_seasonal", "tick")
        self.assertFalse(refused.ok)
        self.assertIn("owner/admin", refused.reply)
        self.assertIn("1.", refused.reply)
        forced = self.handle(
            "arena_seasonal", "tick",
            ctx=_ctx(message_id="tick-admin", admin=True))
        self.assertTrue(forced.ok, forced.reply)
        self.assertIn("Christmas Eve", forced.reply)
        # strangers still view/join freely
        view = self.handle(
            "arena_seasonal",
            ctx=_ctx(member="bola", message_id="v1",
                     name="Bola"))
        self.assertTrue(view.ok)

    def test_tenant_isolation(self):
        self.fund(amount=5000)
        self.seed_treasury(5000)
        self.handle("arena_seasonal_join", "christmas_eve")
        other = self.handle(
            "arena_seasonal_board",
            ctx=_ctx(tenant=TENANT2, platform="telegram",
                     message_id="t2"))
        self.assertTrue(other.ok)
        self.assertEqual(other.result["board"], [])
        self.assertEqual(
            self.arena.economy.balance(TENANT2, "ada"), 0)


class PersistenceTickFeedTests(_ArenaCase):
    def test_grounds_persist_per_store(self):
        self.fund(amount=5000)
        self.seed_treasury(5000)
        self.handle("arena_seasonal_join", "christmas_eve")
        base = Path(self.arena.data_dir) / "_departments"
        self.assertTrue((base / "seasonal.json").exists())
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.tick_hooks import build_departments
        departments = build_departments(self.arena)
        self.assertIs(departments.seasonal,
                      self.hub().seasonal)
        report = departments.binding_report()
        self.assertTrue(report["seasonal_bound"])
        self.assertTrue(report["seasonal_snapshot_seam"])
        self.assertTrue(
            report["seasonal_no_standalone_purse"])
        fresh = DepartmentHub(
            self.arena, overrides={"seasonal": None})
        brief = fresh.seasonal.department_brief(TENANT)
        self.assertEqual(brief["department"], "seasonal")
        self.assertEqual(brief["stats"]["joins"], 1)

    def test_tick_lane_and_skip_unused(self):
        unused = self.arena.tick(
            TENANT2, now=NOW, op_id="tick-unused")
        self.assertEqual(
            unused["hooks"]["seasonal"]["skipped"],
            "no_state")
        self.handle("arena_seasonal")
        result = self.arena.tick(
            TENANT, now=NOW, op_id="tick-1")
        self.assertTrue(result["hooks"]["seasonal"]["ok"],
                        result["hook_errors"])
        grounds = self.hub().seasonal
        self.assertEqual(
            grounds.state["tenants"][TENANT]
            ["last_tick_date"], "2026-12-24")
        # same tenant-local day again: duplicate, no re-notify
        again = self.arena.tick(
            TENANT, now=NOW + 3600, op_id="tick-2")
        self.assertTrue(again["hooks"]["seasonal"]["ok"])
        self.assertTrue(
            again["hooks"]["seasonal"]["duplicate"])
        # three days later: catch-up digest names the eve
        later = self.arena.tick(
            TENANT, now=NOW + 3 * DAY, op_id="tick-3")
        self.assertTrue(later["hooks"]["seasonal"]["ok"],
                        later["hook_errors"])
        events = [e for e in later["events"]
                  if e.get("department") == "seasonal"]
        self.assertTrue(events, later["events"])
        self.assertIn("christmas_day",
                      events[0]["missed"]
                      + events[0]["live"])

    def test_carnival_play_feeds_hidden_achievement(self):
        self.fund(amount=50000)
        self.seed_treasury(20000)
        self.handle("arena_carnival")
        bought = self.handle("arena_carnival_pass")
        self.assertTrue(bought.ok, bought.reply)
        games = self.handle("arena_carnival_games")
        actions = games.result["menu_actions"]
        game_action = next(
            a for a in actions
            if a["id"].startswith("carnival_game_"))
        approach = self.menu_text(
            f"arena:{game_action['id']}")
        play_action = next(
            a for a in approach.result["menu_actions"]
            if a["id"].startswith("carnival_play_"))
        played = self.menu_text(
            f"arena:{play_action['id']}")
        self.assertTrue(played.ok, played.reply)
        feed = played.result.get("seasonal_feed") or {}
        self.assertTrue(feed.get("ok"), feed)
        self.assertEqual(feed.get("kind"), "carnival_plays")
        grounds = self.hub().seasonal
        record = grounds.state["tenants"][TENANT][
            "members"]["ada"]
        self.assertEqual(
            record["stats"]["carnival_plays"], 1)
        # a view feeds nothing
        self.handle("arena_carnival_games")
        self.assertEqual(
            record["stats"]["carnival_plays"], 1)

    def test_no_phone_numbers_in_replies_or_legs(self):
        phone = "2348012345678"
        self.fund(member=phone, amount=50000)
        self.arena.economy.contribute_treasury(
            TENANT, phone, 5000, op_id="treasury-phone")
        for kind, tail in (
                ("arena_seasonal", ""),
                ("arena_seasonal_join", "christmas_eve"),
                ("arena_seasonal_random", ""),
                ("arena_seasonal_titles", ""),
                ("arena_seasonal_board", ""),
                ("arena_christmas_eve", "2026")):
            result = self.handle(
                kind, tail,
                ctx=_ctx(member=phone, name=phone,
                         message_id=f"p-{kind}"))
            self.assertNotIn(phone, result.reply, kind)
            self.assertNotIn(
                phone,
                json.dumps(result.result.get("legs") or []),
                kind)


if __name__ == "__main__":
    unittest.main()
