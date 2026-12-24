"""Wave 54 builder A: carnival + guilds wiring.

Routes arena_carnival* / arena_guild* + arena:carnival_* /
arena:guild_* through departments/binding, persists one
CarnivalGrounds + one GuildHall per arena store, ticks
beside department ticks, publishes hooks into living news
(saga brief in), feeds proven events into guild quests, and
binds money to the canonical group ledger (carnival
wave-53 bound mode; guilds bound wave 54).  Fake legs only
unbound, labelled; no phone numbers; no network.
Control/parity/census counts are the integrator's.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TENANT = "whatsapp:120363000000@g.us"
TENANT2 = "telegram:-100999"
NOW = datetime(2026, 1, 5, 12,
               tzinfo=timezone.utc).timestamp()
DAY = 24 * 3600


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

    def handle(self, kind, tail="", ctx=None, now=NOW):
        from nomorals.arena.binding import handle_arena_command
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_command(
            kind, tail, ctx, arena=self.arena, now=now)

    def menu_text(self, text, ctx=None, now=NOW):
        from nomorals.arena.binding import (
            handle_arena_menu_text)
        if ctx is None:
            self._seq += 1
            ctx = _ctx(message_id=f"m{self._seq}")
        return handle_arena_menu_text(
            text, ctx, arena=self.arena, now=now)

    def hub(self):
        from nomorals.arena.departments import (
            resolve_departments)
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
    def test_carnival_catalog_pinned(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.carnival import (
            carnival_integrator_bundle)
        bundle = carnival_integrator_bundle()
        kinds = [e["command"] for e in bundle["catalog"]]
        self.assertEqual(len(kinds), 8)
        self.assertEqual(
            [e["command"] for e in bundle["control"]], kinds)
        self.assertEqual(list(departments.CARNIVAL_KINDS),
                         kinds)
        self.assertEqual(list(binding.CARNIVAL_KINDS), kinds)
        blurbs = {e["command"]: e["what"]
                  for e in bundle["catalog"]}
        for entry in departments.carnival_catalog_entries():
            self.assertEqual(entry["blurb"],
                             blurbs[entry["name"]])
        for kind in kinds:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
        self.assertEqual(binding.classify_arena_verb("fair"),
                         "arena_carnival")
        self.assertEqual(
            binding.classify_arena_verb("fair_games"),
            "arena_carnival_games")
        self.assertIsNone(
            binding.classify_arena_verb("carnival_nope"))

    def test_guild_catalog_pinned_and_totals(self):
        from nomorals.arena import binding, departments
        from nomorals.arena.guilds import (
            guild_integrator_bundle)
        bundle = guild_integrator_bundle()
        kinds = [e["command"] for e in bundle["catalog"]]
        self.assertEqual(len(kinds), 9)
        self.assertEqual(
            [e["command"] for e in bundle["control"]], kinds)
        self.assertEqual(list(departments.GUILD_KINDS), kinds)
        self.assertEqual(list(binding.GUILD_KINDS), kinds)
        blurbs = {e["command"]: e["what"]
                  for e in bundle["catalog"]}
        for entry in departments.guild_catalog_entries():
            self.assertEqual(entry["blurb"],
                             blurbs[entry["name"]])
        for kind in kinds:
            self.assertIn(kind, binding.ARENA_MENU_KINDS)
            self.assertEqual(
                binding.classify_arena_verb(kind[6:]), kind)
        self.assertEqual(binding.classify_arena_verb("guilds"),
                         "arena_guild")
        self.assertEqual(
            binding.classify_arena_verb("guild_pacts"),
            "arena_guild_diplomacy")
        self.assertIsNone(
            binding.classify_arena_verb("guild_nope"))
        self.assertIsNone(binding.classify_arena_verb("status"))
        # arena totals: 163 dice -> 182 (+8 carnival +9 guilds +2 motion) -> 187 (+5 saga w55) -> 196 (+9 seasonal w56) -> 203 (+7 deep w57);
        # control/parity/WA/census reconciliation is the
        # integrator's slice
        self.assertEqual(len(binding.ALL_ARENA_KINDS), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(set(binding.ALL_ARENA_KINDS)), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57
        self.assertEqual(
            len(departments.all_catalog_entries()), 203)  # +5 saga w55, +9 seasonal w56, +7 deep w57

    def test_config_policy_keys(self):
        from nomorals.arena.config import (resolve_config,
                                           validate_patch)
        cfg = resolve_config({"carnival": {"pass_fee": 100},
                              "guilds": {"dues": 50}})
        self.assertEqual(cfg["carnival"]["pass_fee"], 100)
        self.assertEqual(cfg["guilds"]["dues"], 50)
        patch = validate_patch({"carnival": {"pass_fee": 100},
                                "guilds": {"dues": 50}})
        self.assertEqual(patch["guilds"]["dues"], 50)


class DispatchTests(_ArenaCase):
    def test_every_primary_answers_with_menu_never_silent(self):
        from nomorals.arena.binding import (CARNIVAL_KINDS,
                                            GUILD_KINDS)
        self.fund()
        self.seed_treasury(20000)
        for kind in CARNIVAL_KINDS + GUILD_KINDS:
            result = self.handle(kind)
            self.assertIsNotNone(result, kind)
            self.assertTrue(result.reply.strip(), kind)
            self.assertIn("1.", result.reply, kind)
            self.assertIsNotNone(result.menu, kind)
            tg = result.result["telegram"]
            self.assertTrue(tg["keyboard"], kind)
            prefix = ("arena:carnival_"
                      if kind in CARNIVAL_KINDS
                      else "arena:guild_")
            for row in tg["keyboard"]:
                for btn in row:
                    self.assertLessEqual(
                        len(btn["callback_data"].encode()), 64)
                    # wave 55: dept_home back door rides too
                    self.assertTrue(
                        btn["callback_data"].startswith(
                            prefix)
                        or btn["callback_data"]
                        == "arena:dept_home", btn)
            self.assertTrue(result.result["bound"], kind)
            self.assertFalse(result.result["fake_legs"], kind)

    def test_verb_namespace_and_unknown(self):
        self.fund()
        result = self.handle("arena", "fair")
        self.assertEqual(result.command, "arena_carnival")
        self.assertTrue(result.ok)
        result = self.handle("arena", "guilds")
        self.assertEqual(result.command, "arena_guild")
        self.assertTrue(result.ok)
        self.assertIsNone(self.handle("arena", "status"))
        self.assertIsNone(self.handle("arena", "fair_nope"))
        self.assertIsNone(self.handle("arena_carnival_nope"))
        self.assertIsNone(self.handle("arena_guild_nope"))

    def test_carnival_numbered_button_and_native_taps(self):
        self.fund()
        self.handle("arena_carnival")
        picked = self.menu_text("1")  # 1 = pass
        self.assertEqual(picked.command,
                         "arena_carnival_pass")
        self.assertTrue(picked.ok, picked.reply)
        tap = self.menu_text("arena:carnival_stalls")
        self.assertEqual(tap.command, "arena_carnival_stalls")
        native = self.menu_text("carnival:carnival_games")
        self.assertEqual(native.command,
                         "arena_carnival_games")
        actions = native.result["menu_actions"]
        game_action = next(
            a for a in actions
            if a["id"].startswith("carnival_game_"))
        approach = self.menu_text(
            f"arena:{game_action['id']}")
        self.assertTrue(approach.ok, approach.reply)
        play_action = next(
            a for a in approach.result["menu_actions"]
            if a["id"].startswith("carnival_play_"))
        played = self.menu_text(f"arena:{play_action['id']}")
        self.assertTrue(played.ok, played.reply)
        # another member's number is not eaten (no session)
        stranger = self.menu_text(
            "1", ctx=_ctx(member="bola", message_id="s1",
                          name="Bola"))
        self.assertIsNone(stranger)

    def test_guild_numbered_button_and_native_taps(self):
        self.fund()
        self.handle("arena_guild")
        picked = self.menu_text("1")  # 1 = found a guild
        self.assertEqual(picked.command, "arena_guild_found")
        self.assertTrue(picked.ok, picked.reply)
        tap = self.menu_text("arena:guild_board")
        self.assertEqual(tap.command, "arena_guild_board")
        native = self.menu_text("guild:guild_quests")
        self.assertEqual(native.command, "arena_guild_quests")
        # dynamic contribute tap from the hall menu
        home = self.handle("arena_guild")
        contribute = next(
            a for a in home.result["menu_actions"]
            if a["id"].startswith("guild_contribute_"))
        paid = self.menu_text(f"arena:{contribute['id']}")
        self.assertTrue(paid.ok, paid.reply)
        self.assertIn("Contributed", paid.reply)

    def test_telegram_keyboards(self):
        result = self.handle(
            "arena_carnival",
            ctx=_ctx(platform="telegram", message_id="tg1"))
        self.assertEqual(result.menu["kind"],
                         "inline_keyboard")
        callbacks = [b["callback_data"]
                     for row in result.menu["keyboard"]
                     for b in row]
        self.assertIn("arena:carnival_pass", callbacks)
        result = self.handle(
            "arena_guild",
            ctx=_ctx(platform="telegram", message_id="tg2"))
        callbacks = [b["callback_data"]
                     for row in result.menu["keyboard"]
                     for b in row]
        self.assertIn("arena:guild_found", callbacks)

    def test_quest_feed_explore_banks(self):
        self.fund()
        result = self.handle("arena_carnival")
        feed = result.result.get("quest_feed") or {}
        self.assertTrue(
            any(row["source"] == "carnival"
                for row in feed.get("fed") or [])
            or feed.get("skipped"), feed)
        result = self.handle("arena_guild")
        feed = result.result.get("quest_feed") or {}
        self.assertTrue(
            any(row["source"] == "guilds"
                for row in feed.get("fed") or [])
            or feed.get("skipped"), feed)


class CanonicalLedgerTests(_ArenaCase):
    def test_carnival_pass_exactly_once_on_ledger(self):
        self.fund(amount=5000)
        self.handle("arena_carnival")
        entered = self.handle(
            "arena_carnival_pass",
            ctx=_ctx(message_id="pass-1"))
        self.assertTrue(entered.ok, entered.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 4700)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, "carnival:escrow"), 300)
        dup = self.handle(
            "arena_carnival_pass",
            ctx=_ctx(message_id="pass-1"))
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 4700)
        grounds = self.hub().carnival
        self.assertTrue(grounds.bound)
        self.assertTrue(
            grounds.audit_conservation()["ok"],
            grounds.audit_conservation())
        # insufficient canonical balance refuses in words,
        # moves nothing (no fake purse to fall back on)
        poor = self.handle(
            "arena_carnival_pass",
            ctx=_ctx(member="bola", message_id="poor-1",
                     name="Bola"))
        self.assertFalse(poor.ok)
        self.assertIn("wallet", poor.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "bola"), 0)

    def test_carnival_sponsor_treasury_funded_no_mint(self):
        self.fund(amount=10000)
        self.seed_treasury(3000)
        total_before = sum(
            self.arena.economy.balances(TENANT).values())
        result = self.handle("arena_carnival")
        self.assertTrue(result.ok)
        self.assertEqual(result.result["carnival"]["pool"],
                         3000)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT), 0)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, "carnival:escrow"), 3000)
        self.assertEqual(
            sum(self.arena.economy.balances(TENANT).values()),
            total_before)

    def test_guild_founding_contribute_exactly_once(self):
        self.fund(amount=10000)
        founded = self.handle(
            "arena_guild_found",
            ctx=_ctx(message_id="found-1"))
        self.assertTrue(founded.ok, founded.reply)
        guild = founded.result["guild"]
        # fee 1000 -> treasury, seed 2000 -> guild treasury
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 7000)
        self.assertEqual(
            self.arena.economy.treasury_balance(TENANT), 1000)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, f"guild:{guild['id']}:treasury"),
            2000)
        # legs surface redacted to roles, never member keys
        legs = founded.result["legs"]
        self.assertTrue(legs)
        self.assertTrue(all(
            leg["src"] in ("member", "guild", "escrow",
                           "treasury", "mint")
            and leg["dst"] in ("member", "guild", "escrow",
                               "treasury", "mint")
            and leg["fake"] is False for leg in legs), legs)
        dup = self.handle(
            "arena_guild_found",
            ctx=_ctx(message_id="found-1"))
        self.assertTrue(dup.duplicate)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 7000)
        paid = self.handle("arena_guild_treasury",
                           "contribute 500")
        self.assertTrue(paid.ok, paid.reply)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, f"guild:{guild['id']}:treasury"),
            2500)
        hall = self.hub().guilds
        self.assertTrue(hall.bound)
        audit = hall.audit_conservation()
        self.assertTrue(audit["ok"], audit)
        # poor stranger cannot found on a fake purse
        poor = self.handle(
            "arena_guild_found",
            ctx=_ctx(member="bola", message_id="poor-g",
                     name="Bola"))
        self.assertFalse(poor.ok)
        self.assertIn("Founding needs", poor.reply)

    def test_guild_npc_seeding_treasury_funded_no_mint(self):
        self.fund(amount=10000)
        self.seed_treasury(5000)
        total_before = sum(
            self.arena.economy.balances(TENANT).values())
        result = self.handle("arena_guild")
        self.assertTrue(result.ok)
        npc_total = sum(
            g["treasury"] for g in result.result["guilds"]
            if g["npc"])
        self.assertLessEqual(npc_total, 5000)
        self.assertEqual(
            sum(self.arena.economy.balances(TENANT).values()),
            total_before)
        audit = self.hub().guilds.audit_conservation()
        self.assertTrue(audit["ok"], audit)

    def test_guild_quest_claim_and_event_feed_pays_once(self):
        self.fund(amount=50000)
        founded = self.handle("arena_guild_found")
        self.assertTrue(founded.ok, founded.reply)
        guild_name = founded.result["guild"]["name"]
        self.handle("arena_guild", "amend open")
        self.handle("arena_guild_treasury", "contribute 10000")
        for member, name in (("bola", "Bola"),
                             ("chidi", "Chidi")):
            self.fund(member=member, amount=1000)
            joined = self.handle(
                "arena_guild_join", guild_name,
                ctx=_ctx(member=member, name=name,
                         message_id=f"join-{member}"))
            self.assertTrue(joined.ok, joined.reply)
        board = self.handle("arena_guild_quests")
        quest = next(q for q in board.result["board"]
                     if q["event"] == "explore")
        claimed = self.handle("arena_guild_quests",
                              f"claim {quest['id']}")
        self.assertTrue(claimed.ok, claimed.reply)
        escrow = self.arena.economy.balance(
            TENANT, "guild:escrow")
        self.assertEqual(escrow, quest["reward"])
        hub = self.hub()
        cap = -(-quest["target"]
                // quest["min_contributors"])
        balances_before = {
            m: self.arena.economy.balance(TENANT, m)
            for m in ("ada", "bola", "chidi")}
        summary = None
        for member in ("ada", "bola", "chidi"):
            summary = hub.feed_guild_events(
                TENANT, member,
                [{"event": "explore", "amount": cap,
                  "source": "carnival", "mutating": False}],
                base_op=f"feed-{member}", now=NOW)
            self.assertTrue(summary["fed"], summary)
        self.assertTrue(summary["completed"], summary)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, "guild:escrow"), 0)
        paid_total = sum(
            self.arena.economy.balance(TENANT, m)
            - balances_before[m]
            for m in balances_before)
        self.assertEqual(paid_total, quest["reward"])
        # duplicate feed op replays, pays nothing twice
        again = hub.feed_guild_events(
            TENANT, "chidi",
            [{"event": "explore", "amount": cap,
              "source": "carnival", "mutating": False}],
            base_op="feed-chidi", now=NOW)
        self.assertFalse(again["completed"], again)
        self.assertEqual(
            sum(self.arena.economy.balance(TENANT, m)
                - balances_before[m]
                for m in balances_before), quest["reward"])
        audit = hub.guilds.audit_conservation()
        self.assertTrue(audit["ok"], audit)

    def test_carnival_admin_gates_and_cancel_refunds(self):
        self.fund(amount=5000)
        self.handle("arena_carnival")
        self.handle("arena_carnival_pass")
        refused = self.handle("arena_carnival_advance",
                              "force")
        self.assertFalse(refused.ok)
        self.assertIn("owner/admin", refused.reply)
        refused = self.handle("arena_carnival_advance",
                              "cancel")
        self.assertFalse(refused.ok)
        cancelled = self.handle(
            "arena_carnival_advance", "cancel",
            ctx=_ctx(message_id="cx", admin=True))
        self.assertTrue(cancelled.ok, cancelled.reply)
        self.assertEqual(
            self.arena.economy.balance(TENANT, "ada"), 5000)
        self.assertEqual(
            self.arena.economy.balance(
                TENANT, "carnival:escrow"), 0)

    def test_tenant_isolation(self):
        self.fund(amount=5000)
        self.handle("arena_carnival")
        self.handle("arena_carnival_pass")
        self.handle("arena_guild_found")
        other = self.handle(
            "arena_carnival",
            ctx=_ctx(tenant=TENANT2, platform="telegram",
                     message_id="t2"))
        self.assertTrue(other.ok)
        self.assertEqual(
            other.result["carnival"]["leaderboard"], [])
        other_guild = self.handle(
            "arena_guild",
            ctx=_ctx(tenant=TENANT2, platform="telegram",
                     message_id="t3"))
        self.assertTrue(other_guild.ok)
        self.assertIsNone(other_guild.result["guild"])
        self.assertEqual(
            self.arena.economy.balance(TENANT2, "ada"), 0)


class PersistenceTickHooksTests(_ArenaCase):
    def test_grounds_and_hall_persist_per_store(self):
        self.fund()
        self.handle("arena_carnival")
        self.handle("arena_carnival_pass")
        self.handle("arena_guild_found")
        base = Path(self.arena.data_dir) / "_departments"
        self.assertTrue((base / "carnival.json").exists())
        self.assertTrue((base / "guilds.json").exists())
        from nomorals.arena.departments import DepartmentHub
        from nomorals.arena.tick_hooks import build_departments
        departments = build_departments(self.arena)
        self.assertIs(departments.carnival,
                      self.hub().carnival)
        self.assertIs(departments.guilds, self.hub().guilds)
        report = departments.binding_report()
        self.assertTrue(report["carnival_economy_shared"])
        self.assertTrue(report["guilds_economy_shared"])
        fresh = DepartmentHub(
            self.arena,
            overrides={"carnival": None, "guilds": None})
        brief = fresh.carnival.department_brief(TENANT)
        self.assertTrue(brief["active"])
        self.assertEqual(brief["leader"], "Ada")
        guild_brief = fresh.guilds.department_brief(TENANT)
        self.assertTrue(guild_brief["active"])
        self.assertGreaterEqual(guild_brief["guilds"], 1)

    def test_tick_advances_and_publishes_hooks(self):
        self.fund()
        self.seed_treasury(20000)
        opened = self.handle("arena_carnival")
        self.assertTrue(opened.ok)
        self.assertIn("news_published", opened.result)
        founded = self.handle("arena_guild_found")
        self.assertTrue(founded.ok, founded.reply)
        self.assertTrue(any(
            n["kind"] == "guild_founded"
            for n in founded.notify_pending), founded)
        result = self.arena.tick(
            TENANT, now=NOW + 13 * 3600, op_id="tick-1")
        self.assertTrue(result["hooks"]["carnival"]["ok"],
                        result["hook_errors"])
        self.assertTrue(result["hooks"]["guilds"]["ok"],
                        result["hook_errors"])
        grounds = self.hub().carnival
        edition = grounds.state["tenants"][TENANT]["current"]
        self.assertGreaterEqual(edition["slot"], 1)
        # duplicate tick advances/pays nothing twice
        again = self.arena.tick(
            TENANT, now=NOW + 13 * 3600, op_id="tick-1")
        self.assertTrue(again["hooks"]["carnival"]["ok"])
        self.assertTrue(again["hooks"]["guilds"]["ok"])
        self.assertTrue(
            grounds.audit_conservation()["ok"])
        self.assertTrue(
            self.hub().guilds.audit_conservation()["ok"])

    def test_tick_skips_unused_tenant(self):
        result = self.arena.tick(
            TENANT, now=NOW, op_id="tick-unused")
        self.assertEqual(
            result["hooks"]["carnival"]["skipped"], "no_state")
        self.assertEqual(
            result["hooks"]["guilds"]["skipped"], "no_state")

    def test_no_phone_numbers_in_replies_or_legs(self):
        phone = "2348012345678"
        self.fund(member=phone, amount=50000)
        for kind in ("arena_carnival", "arena_carnival_pass",
                     "arena_guild", "arena_guild_found",
                     "arena_guild_treasury"):
            tail = "contribute 100" \
                if kind == "arena_guild_treasury" else ""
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
