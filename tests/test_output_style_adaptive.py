"""Outputs get style + adaptive buttons; normal chats do not get restyled.

Owner correction (2026-10-17): style was meant for OUTPUTS — the
results that are not normal chats. These tests pin:

* the presentation layer's rendering of outputs — header + divider +
  structured body, never a raw JSON blob, clean truncation (the old
  ``core.output_style.render_output`` was deleted in audit R3-62; its
  discipline lives in ``social/chat/present.py`` + ``core/tool_render``);
* ``social.chat.adaptive_buttons`` — buttons derived from the output
  (kind + content), never the stale Retry/Expand/Next set, never a
  button for an unrelated command, never a dead button (every
  callback resolves in CONTROL_COMMANDS and fits the 47-byte budget);
* the scheduler / tool-reply / api paths render human-readable
  output (no ``{"...": ...}`` blobs);
* the Notifier attaches adaptive buttons (or explicit none) to pushes;
* the Telegram adapter never inherits buttons from a stale command.

Pass-5 test-truth repairs (2026-11-06), both verdicts test-wrong /
production-right:
* TestAdapterNoStaleButtons built the adapter via __new__ and seeded
  only the attributes known when the class was written. The Bot Hub
  sweep (3185435) later added ``_nav_edit`` to TelegramBotAdapter —
  set unconditionally in __init__ and consumed by send(); every
  production construction uses the real constructor (two_bots /
  chat/__init__), so the AttributeError existed only in this fixture.
  The fixture now seeds ``_nav_edit`` like its sibling attributes.
* test_tool_reply_no_raw_json pinned render_output's lowercase
  ``count: 3`` line, but _tool_reply's rendering converged onto the
  presentation layer in Formatting F7 (e48ba77): tool_result_doc +
  canonical_text, title-cased keys ("Count: 3"). The test's named
  intent — never a raw JSON blob — is unchanged and still asserted.
"""

import unittest


class TestAdaptiveButtons(unittest.TestCase):
    def _all_callbacks_valid(self, kb):
        from nomorals.social.chat.control import CONTROL_COMMANDS

        for row in kb or []:
            for _label, data in row:
                kind = (data or "").lstrip("/").split(None, 1)[0].lower()
                self.assertIn(kind, CONTROL_COMMANDS,
                              f"dead button callback: {data!r}")
                self.assertLessEqual(len(data.encode("utf-8")), 47)

    def test_scheduled_memory_consolidation(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        kb = adaptive_buttons_for(
            output_kind="scheduled",
            payload={"job": "memory-consolidation", "ok": True})
        flat = {label: data for row in kb for label, data in row}
        # Memory-system actions (NOT /memory — that is a game).
        self.assertEqual(flat["🧠 Recall"], "recall")
        self.assertEqual(flat["📋 Memories"], "memories")
        self.assertEqual(flat["📋 Jobs"], "schedule list")
        self.assertEqual(flat["🔁 Re-run"],
                         "schedule run memory-consolidation")
        self.assertNotIn("⏭️ Next", flat)
        self.assertNotIn("🔍 Expand", flat)
        self._all_callbacks_valid(kb)

    def test_scheduled_other_job(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        # A FAILED run keeps the job strip: Re-run is the content's
        # action on a job that just failed (lane 25 — the strip is
        # no longer a default footer on success content).
        kb = adaptive_buttons_for(
            output_kind="scheduled",
            payload={"job": "nightly-backup", "ok": False})
        flat = {label: data for row in kb for label, data in row}
        self.assertEqual(flat["🔁 Re-run"], "schedule run nightly-backup")
        self.assertEqual(flat["📋 Jobs"], "schedule list")
        self._all_callbacks_valid(kb)

    def test_scheduled_success_content_gets_no_strip(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        self.assertIsNone(adaptive_buttons_for(
            output_kind="scheduled",
            payload={"job": "nightly-backup", "ok": True}))

    def test_search_buttons_use_the_query(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        kb = adaptive_buttons_for(output_kind="search",
                                  payload={"query": "cats"})
        flat = {label: data for row in kb for label, data in row}
        self.assertEqual(flat["💾 Save query"], "remember cats")
        self.assertEqual(flat["🔬 Deep research"], "searchdeep cats")
        self.assertEqual(flat["🔁 Search again"], "search cats")
        self._all_callbacks_valid(kb)

    def test_search_without_query_gets_none(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        self.assertIsNone(adaptive_buttons_for(output_kind="search",
                                               payload={}))

    def test_game_without_declared_actions_gets_family_nav(self):
        # Hardcoded-buttons S1+S2 fix: a game payload that declares
        # no actions earns NO *rematch* keyboard from the kind
        # handler — the old Rematch {game} / Next / Leaderboard
        # fallback stamped "Rematch skill" on a skill learn and
        # "Rematch profile" on a profile. The rematch naming now
        # lives in the settle pattern (see
        # test_text_game_result_via_patterns, and the named-game
        # cases in test_hardcoded_buttons_fix).
        #
        # SUPERSEDED (slice 48): the kind handler's None no longer
        # means "no keyboard at all". The wide-buttons ship
        # (d200cac, 2026-12-11) answers a game-kind output that
        # declares no actions and matches no content pattern with
        # the game FAMILY's own navigation — Games / Leaderboard /
        # Home — pinned by
        # test_contextual_buttons_live.test_game_family_fallback_never_ships_buttonless
        # ("a game-kind output never ships buttonless"). The
        # family strip is the game family's own views, not a
        # rematch stamped on the wrong thing, so this test now
        # pins the family navigation instead of None.
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        kb = adaptive_buttons_for(output_kind="game",
                                  payload={"game": "trivia"})
        self.assertEqual(
            kb,
            [[("🎮 Games", "game list"),
              ("🏆 Leaderboard", "game leaderboard")],
             [("🏠 Home", "menu")]])
        self._all_callbacks_valid(kb)
        self.assertEqual(adaptive_buttons_for(
            output_kind="game", payload={"game": "trivia"},
            text="Alice — level 1"),
            [[("🎮 Games", "game list"),
              ("🏆 Leaderboard", "game leaderboard")],
             [("🏠 Home", "menu")]])

    def test_command_result_gets_no_retry_strip(self):
        # Lane 4 (button audit F1): the retry-only origin fallback is
        # deleted — a bare command result earns no keyboard at all.
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        self.assertIsNone(adaptive_buttons_for(
            output_kind="command", origin_command="/game trivia"))

    def test_tool_result_without_origin_gets_none(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        self.assertIsNone(adaptive_buttons_for(output_kind="tool"))
        self.assertIsNone(adaptive_buttons_for(
            output_kind="tool", origin_command=""))

    def test_text_game_result_via_patterns(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        kb = adaptive_buttons_for(
            text="The House wins — points and coins credited")
        flat = {label: data for row in kb for label, data in row}
        self.assertEqual(flat["🔁 Rematch"], "game rematch")
        self._all_callbacks_valid(kb)

    def test_plain_text_gets_none(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        self.assertIsNone(adaptive_buttons_for(text="just chatting"))
        self.assertIsNone(adaptive_buttons_for(text="✅ done"))
        self.assertIsNone(adaptive_buttons_for(text=""))

    def test_over_budget_button_omitted_not_truncated(self):
        from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

        long_query = "x" * 60  # "remember <query>" exceeds 47 bytes
        kb = adaptive_buttons_for(output_kind="search",
                                  payload={"query": long_query})
        flat = {label: data for row in kb for label, data in row} if kb else {}
        # Over-budget entries are dropped; the keyboard never carries
        # a truncated query that would run the wrong query.
        for data in flat.values():
            self.assertLessEqual(len(data.encode("utf-8")), 47)
            self.assertNotIn("xxxx", data)
        self._all_callbacks_valid(kb)


class TestRenderedOutputs(unittest.TestCase):
    def test_scheduler_run_tool_no_raw_json(self):
        from unittest.mock import MagicMock

        from nomorals.agents.scheduler import Scheduler

        sched = Scheduler.__new__(Scheduler)
        ctx = MagicMock()
        outcome = MagicMock()
        outcome.ok = True
        outcome.value = {"mode": "additive", "episodes": 1, "ok": True}
        ctx.tools.call.return_value = outcome
        sched.context = ctx
        out = sched._run_tool({"tool": "memory", "args": {}})
        self.assertIn("mode: additive", out)
        self.assertNotIn('{"mode"', out)
        self.assertNotIn('"mode":', out)

    def test_tool_reply_no_raw_json(self):
        from unittest.mock import MagicMock

        from nomorals.agents.partner.runtime import PartnerRuntime

        rt = PartnerRuntime.__new__(PartnerRuntime)
        ctx = MagicMock()
        outcome = MagicMock()
        outcome.ok = True
        outcome.value = {"count": 3, "items": ["a", "b"]}
        ctx.tools.call.return_value = outcome
        rt.context = ctx
        rt._ref_from_key = MagicMock(return_value=MagicMock(platform="telegram"))
        rt._send_long_checked = MagicMock(
            # Format sweep phase 3: _tool_reply passes title= /
            # frame_title= now — the mock must accept them, as the
            # real _send_long_checked does.
            side_effect=lambda _p, _c, text, **_kw: text)
        out = rt._tool_reply("probe", "telegram:1")
        # Canonical presentation dialect (F7): title-cased keys, the
        # values inline — and still never a raw JSON blob.
        self.assertIn("Count: 3", out)
        self.assertIn("a, b", out)
        self.assertNotIn('{"count"', out)
        self.assertNotIn('"count":', out)


class TestNotifierAdaptiveButtons(unittest.TestCase):
    def _notifier(self, gateway):
        from unittest.mock import MagicMock

        from nomorals.agents.notifier import Notifier

        ctx = MagicMock()
        ctx.db = None
        n = Notifier.__new__(Notifier)
        n.context = ctx
        n.db = None
        n.gateway = gateway
        n.settings = MagicMock()
        n.settings.partner.owner_chats = "telegram-bot:123"
        # Destination validation (2026-12-06): a push target is
        # refused unless its chat id IS one of the owner's own user
        # ids. The fixture's target is the owner's own DM
        # (telegram-bot:123), so seed his own user id — without it
        # the MagicMock auto-creates owner_sender_ids as a mock
        # whose str() becomes a bogus owner id and every push is
        # refused as a third-person target.
        n.settings.partner.owner_sender_ids = "123"
        return n

    def test_scheduled_push_gets_adaptive_buttons(self):
        from unittest.mock import MagicMock

        sent = {}

        class Gw:
            def status(self):
                return {"telegram-bot": {"running_in_session": True}}

            def send(self, platform, chat, text, **kw):
                sent.update(kw)
                m = MagicMock()
                m.ok = True
                return m

        n = self._notifier(Gw())
        # _deliver is exercised directly: publish() would hit the DB.
        out = n._deliver("schedule", "✅ scheduled: memory-consolidation",
                         "memory:\nmode: additive",
                         output_kind="scheduled",
                         output_meta={"job": "memory-consolidation",
                                      "ok": True})
        self.assertTrue(out.delivered)
        flat = {label: data for row in sent["buttons"]
                for label, data in row}
        self.assertEqual(flat["🧠 Recall"], "recall")
        self.assertEqual(flat["🔁 Re-run"],
                         "schedule run memory-consolidation")

    def test_push_without_kind_gets_family_buttons(self):
        from unittest.mock import MagicMock

        sent = {}

        class Gw:
            def status(self):
                return {"telegram-bot": {"running_in_session": True}}

            def send(self, platform, chat, text, **kw):
                sent.update(kw)
                m = MagicMock()
                m.ok = True
                return m

        n = self._notifier(Gw())
        n._deliver("briefing", "🔔 Morning briefing", "news here")
        # SUPERSEDED (slice 48): a push with no explicit
        # output_kind no longer ships explicit []. The kind map
        # (notifier._KIND_OUTPUT_KINDS) gives a briefing push its
        # own kind's strip even when the publisher passed no
        # output_kind — "a bare kind used to mean explicitly
        # buttonless (owner report 2026-12-07)". With no date/id
        # the briefing handler falls back to the family's
        # News/Digest + Home. The intent that survives: the
        # buttons come from the PUSH itself (its kind), never
        # from the last inbound command.
        self.assertEqual(sent.get("buttons"),
                         [[("🗞 News", "news"),
                           ("📋 Digest", "digest")],
                          [("🏠 Home", "menu")]])

    def test_redelivery_derives_job_from_title(self):
        from unittest.mock import MagicMock

        sent = {}

        class Gw:
            def status(self):
                return {"telegram-bot": {"running_in_session": True}}

            def send(self, platform, chat, text, **kw):
                sent.update(kw)
                m = MagicMock()
                m.ok = True
                return m

        n = self._notifier(Gw())
        # No output_kind (stored row) — the title names the job.
        n._deliver("schedule", "✅ scheduled: memory-consolidation",
                   "memory:\nmode: additive")
        flat = {label: data for row in sent["buttons"]
                for label, data in row}
        self.assertEqual(flat["🔁 Re-run"],
                         "schedule run memory-consolidation")


class TestAdapterNoStaleButtons(unittest.TestCase):
    def _adapter(self, owner_only=True):
        from nomorals.social.chat.telegram import TelegramBotAdapter

        # Built through the REAL constructor: the old __new__ mock
        # drifted behind __init__ (the F4 weaving state —
        # _weave_refused, custom_emoji_weave_source — never existed
        # on it), so send() died on a missing attribute and this
        # class's assertions ran against sends that never reached
        # the API (two vacuous passes, one silent failure on base).
        a = TelegramBotAdapter(token="123:fake", owner_only=owner_only)
        a._api = MagicMockApi()
        return a

    def test_explicit_empty_buttons_means_no_keyboard(self):
        a = self._adapter()
        a.send(MagicChat("1"), "✅ scheduled: memory-consolidation",
               buttons=[])
        self.assertNotIn("reply_markup", a._api.last_params)

    def test_chat_reply_gets_no_origin_buttons(self):
        a = self._adapter()
        # Owner typed /game trivia earlier, then chatted. The chat
        # reply must NOT inherit Retry for the old command.
        a._last_command["1"] = "/game trivia"
        a._last_inbound_was_command["1"] = False
        a.send(MagicChat("1"), "✅ got it, thanks!")
        self.assertNotIn("reply_markup", a._api.last_params)

    def test_command_result_gets_no_filler_strip(self):
        # Lane 4 (button audit F1): through the real adapter, a
        # command result whose text matches no content pattern ships
        # NO *filler* keyboard — the bare "🔁 Retry" re-running the
        # origin command was filler and the derivation that minted
        # it is deleted. (Before the harness repair in _adapter()
        # above this test failed on the base for an unrelated
        # reason: the hand-built mock's send never reached the API
        # at all.)
        #
        # SUPERSEDED (slice 48): "no keyboard" is no longer the
        # contract. The owner rule (2026-12-07, "buttons
        # everywhere") answers every command origin with the
        # command's OWN next actions via content_buttons_for —
        # the origin's bare-runnable usage verbs + related
        # commands + Home — pinned by
        # test_buttons_every_surface.test_every_command_origin_earns_a_strip.
        # For /game trivia that is Game List / Game Quit / Game
        # Join / List / Help / Home: every button a real routable
        # command, none of them a bare Retry of the origin.
        a = self._adapter()
        a._last_command["1"] = "/game trivia"
        a._last_inbound_was_command["1"] = True
        result = a.send(MagicChat("1"), "✅ done — Result: 3 points")
        self.assertTrue(result.ok)  # the send really happened
        params = a._api.last_params
        self.assertIn("chat_id", params)
        self.assertIn("reply_markup", params)
        rows = params["reply_markup"]["inline_keyboard"]
        datas = [c["callback_data"].split("|")[0]
                 for row in rows for c in row]
        self.assertEqual(datas, ["game list", "game quit",
                                 "game join", "list", "help", "menu"])
        self.assertNotIn("game trivia", datas)  # no bare origin re-run

    def test_scheduled_push_text_with_stale_command_gets_no_buttons(self):
        # The exact screenshot regression: a scheduled
        # memory-consolidation push arriving after the owner last
        # typed an unrelated command must NOT carry that command's
        # Retry/Expand/Next.
        a = self._adapter()
        a._last_command["1"] = "/game trivia"
        a._last_inbound_was_command["1"] = False
        a.send(MagicChat("1"),
               "✅ scheduled: memory-consolidation\n"
               "memory:\nmode: additive\nepisodes: 1")
        self.assertNotIn("reply_markup", a._api.last_params)


class MagicChat:
    def __init__(self, chat_id):
        self.chat_id = chat_id
        self.thread_id = None


class MagicApi:
    def __init__(self):
        self.last_params = {}

    def __call__(self, method, text=None, **params):
        self.last_params = params
        return {"message_id": "1"}


def MagicMockApi():
    return MagicApi()


class TestResponderNoOutputStyle(unittest.TestCase):
    def test_conversational_draft_not_restyled(self):
        import random

        from nomorals.partner.mood import MoodEngine
        from nomorals.partner.persona import default_persona
        from nomorals.partner.relationship import Relationship
        from nomorals.partner.responder import PartnerResponder

        class FakeRouter:
            def __init__(self, replies):
                self.replies = list(replies)

            def chat(self, messages, params=None, **kw):
                text = self.replies.pop(0) if self.replies else "mhm"
                from nomorals.partner.responder import LLMResponse

                return LLMResponse(text=text, model="fake")

        # format_reply would DROP the "----" divider line for a group
        # chat (sections off) and strip the 🎮 marker. The responder
        # must NOT do that to a normal chat: style is for outputs.
        draft = "🎮 GAMES\n----\nwe play mafia tonight"
        r = PartnerResponder(
            FakeRouter([draft]), default_persona(),
            MoodEngine(default_persona().baselines),
            Relationship(), None, None, rng=random.Random(0))
        bundle = r.respond(chat_platform="telegram",
                           user_text="what games?",
                           gate_mode="group")
        text = " ".join(bundle.parts)
        self.assertIn("mafia", text)
        self.assertIn("----", text)


if __name__ == "__main__":
    unittest.main()
