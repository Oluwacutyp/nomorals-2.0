"""Devon /status lacks format (owner, 2026-12-06 03:41 MST) + the
All-errors button (owner, 2026-12-06 03:45 MST).

The owner's screenshot: the /status reply renders as plain text —
literal ``**`` markers, quoted labels, plain numbers — and the
failures block dumps 5 IDENTICAL raw lines. The fix:

* the card renders through the design system (double-struck header,
  monospace section titles, double-struck digits);
* the failures block dedupes identical failures to one ×N line and
  speaks plain words;
* the send path converts the canonical dialect to Telegram HTML
  BEFORE the stamp lands (the stamp's ``<i>`` used to flip
  parse_mode to HTML and bypass the F1 conversion, shipping the
  ``**`` markers literally);
* a ⚠️ All errors button drills into the full ledger, paginated,
  with a 📊 Status button back.

Every test here FAILS on pristine f45442f1 and PASSES with the fix.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents import power as power_mod
from nomorals.agents.partner.failures import (
    clear_failures,
    failure_count,
    format_failures,
    record_failure,
)
from nomorals.agents.partner.runtime_meta import RuntimeMetaMixin
from nomorals.social.chat.design import (
    surface_digits as design_digits,
)
from nomorals.social.chat.design import (
    surface_header as design_header,
)
from nomorals.social.chat.design import (
    surface_number as design_number,
)
from nomorals.social.chat.design import (
    surface_section as design_section,
)
from nomorals.social.chat.tgbot_buttons import personal_buttons_for

BAILEYS_MSG = ("Baileys safety guard held this send — burst guard: "
               "5 sends in 60s — pacing, not blasting; slow down, "
               "try again shortly")


def _seed_ledger():
    """5 identical Baileys failures + 1 distinct one."""
    for _ in range(5):
        record_failure("runtime_provision.status_reactor",
                       RuntimeError(BAILEYS_MSG))
    record_failure("runtime.test", ValueError("boom"))


def _status_instance():
    """A bare RuntimeMetaMixin, as test_partner_failures builds it."""
    inst = object.__new__(RuntimeMetaMixin)
    mood = SimpleNamespace(label="calm", values={"affection": 56,
                                                 "energy": 66,
                                                 "frustration": 7})
    rel = SimpleNamespace(stage="getting_to_know", trust=65,
                          milestones=[1, 2], fights=[1])
    inst.brain = SimpleNamespace(mood=SimpleNamespace(current=lambda: mood),
                                 relationship=rel)
    inst._autonomy = None
    inst.gateway = SimpleNamespace(status=lambda: {})
    inst.context = SimpleNamespace()
    inst._stats_snapshot = lambda: {"messages": 28, "replies": 0,
                                    "errors": 0, "controls": 1}
    inst._degradation_status = lambda: {"degraded": []}
    inst._model_status_line = lambda: (
        "openrouter (chain: openrouter, groq, ocr)")
    return inst


def _status_out(inst):
    with mock.patch.object(
            power_mod, "power_mode_for",
            lambda ctx: SimpleNamespace(active=False)):
        return inst._control_status()


class FailuresBlockTests(unittest.TestCase):
    def setUp(self):
        clear_failures()
        self.addCleanup(clear_failures)

    def test_identical_five_collapse_to_one_plain_words_line(self):
        _seed_ledger()
        self.assertEqual(failure_count(), 6)
        out = format_failures(limit=5)
        # the total still reads (styled digits; plain() reads the fact)
        from nomorals.social.chat.design import plain as design_plain

        self.assertIn(design_number("status", 6), out)
        self.assertIn("6 total", design_plain(out))
        # the identical five are ONE line, with the count
        # (styled digits — "×5" reads through plain())
        self.assertEqual(out.count("status_reactor"), 1)
        self.assertIn("×5", design_plain(out))
        # plain words, no raw exception prefix, no raw jargon
        self.assertNotIn("RuntimeError:", out)
        self.assertIn("burst guard", out)
        self.assertIn("pacing, not blasting", out)
        # the distinct failure still shows, in full
        self.assertIn("runtime.test", out)
        self.assertIn("boom", out)

    def test_empty_ledger_stays_honest(self):
        self.assertEqual(format_failures(),
                         "no partner failures recorded.")


class StatusCardDesignTests(unittest.TestCase):
    def setUp(self):
        clear_failures()
        self.addCleanup(clear_failures)

    def test_card_wears_the_design(self):
        _seed_ledger()
        out = _status_out(_status_instance())
        # the status surface's own fonts: serif-bold header,
        # sans-bold sections, serif-bold digits — never the games map
        self.assertIn(design_header("status", "Devon — status"), out)
        self.assertIn(design_section("status", "State"), out)
        self.assertIn(design_section("status", "Traffic"), out)
        self.assertIn(design_number("status", 28), out)
        self.assertIn(design_number("status", 6), out)  # the failures total
        # the facts survive, styled digits and all
        self.assertIn(design_digits(
            "status",
            "😌 calm (affection 56, energy 66, frustration 7)"), out)
        # the deduped failures block rides the card
        # (the ×5 count is styled digits — read it via plain())
        from nomorals.social.chat.design import plain as design_plain

        self.assertIn("×5", design_plain(out))
        self.assertNotIn("RuntimeError:", out)
        # healthy card carries no failures block
        clear_failures()
        healthy = _status_out(_status_instance())
        self.assertNotIn("partner failures", healthy)

    def test_rendered_telegram_text_has_no_literal_markers(self):
        """The canonical render, through the gateway conversion the
        send path now guarantees before the stamp: no literal ``**``
        or backticks, the designed glyphs intact."""
        from nomorals.social.chat.gateway import present_outbound

        _seed_ledger()
        out = _status_out(_status_instance())
        text, parse_mode = present_outbound("telegram-bot", out)
        self.assertEqual(parse_mode, "HTML")
        self.assertNotIn("**", text)
        self.assertNotIn("`28`", text)
        self.assertIn("<b>", text)
        self.assertIn(design_header("status", "Devon — status"), text)
        self.assertIn(design_number("status", 28), text)


class SendPathConversionTests(unittest.TestCase):
    """The send path itself converts the dialect before the stamp —
    proven end to end through _send_control_reply on the funnel
    harness (fake gateway records the sent text + parse_mode)."""

    def test_status_send_has_no_literal_markers(self):
        from nomorals.social.chat.base import SendResult
        from tests.test_command_progress_funnel import (
            _owner_msg,
            _rt,
        )

        class _RecordingGateway:
            def __init__(self):
                self.adapters = {}
                self.sent = []  # (text, kwargs)

            def send(self, platform, chat, text, **kw):
                self.sent.append((str(text or ""), dict(kw)))
                return SendResult(ok=True, platform=platform,
                                  message_id="777")

        clear_failures()
        try:
            _seed_ledger()
            reply = _status_out(_status_instance())
            gw = _RecordingGateway()
            rt = _rt(None, gw, delay=0.5)
            msg = _owner_msg()
            rt._send_control_reply(msg, reply)
            self.assertTrue(gw.sent, "nothing was sent")
            text, kw = gw.sent[-1]
            self.assertNotIn("**", text)
            self.assertNotIn("`28`", text)
            self.assertEqual(kw.get("parse_mode"), "HTML")
            self.assertIn("<b>", text)
            self.assertIn(design_header("status", "Devon — status"), text)
            from nomorals.social.chat.design import plain as design_plain

            self.assertIn("×5", design_plain(text))
        finally:
            clear_failures()


class StatusErrorsDetailTests(unittest.TestCase):
    def setUp(self):
        clear_failures()
        self.addCleanup(clear_failures)

    def _seed_seven_groups(self):
        # distinct failures first, the Baileys run last — so the
        # ×5 group is the NEWEST and lands on page 1
        for i in range(5):
            record_failure(f"runtime.site{i}", ValueError(f"fault {i}"))
        _seed_ledger()  # 2 groups: Baileys ×5 + runtime.test

    def test_detail_lists_every_group_with_full_message(self):
        self._seed_seven_groups()
        # the card's summary is the deduped view; the detail is the
        # full ledger behind the button
        detail = _status_instance()._control_status("errors")
        from nomorals.social.chat.design import plain as design_plain

        self.assertIn("×5", design_plain(detail))
        # the FULL raw message, not the capped plain-words summary
        self.assertIn(BAILEYS_MSG, detail)
        self.assertIn("RuntimeError", detail)
        # page 1 holds the newest five groups: Baileys, boom, faults 4–2
        for i in (2, 3, 4):
            self.assertIn(f"runtime.site{i}", detail)
            self.assertIn(f"fault {i}", detail)
        # page 2 holds the rest
        page2 = _status_instance()._control_status("errors 2")
        for i in (0, 1):
            self.assertIn(f"runtime.site{i}", page2)
            self.assertIn(f"fault {i}", page2)
        # 7 groups at 5 per page: page 1 has no prev, has a next
        self.assertNotIn("← prev:", detail)
        self.assertIn("next → /status errors 2", detail)

    def test_detail_paging_walks_both_ways(self):
        self._seed_seven_groups()
        page2 = _status_instance()._control_status("errors 2")
        self.assertIn("← prev: /status errors 1", page2)
        self.assertNotIn("next →", page2)
        # page 2 still lists failures (the remaining groups)
        self.assertIn("runtime.site0", page2)
        self.assertIn("fault 0", page2)
        # an out-of-range page clamps instead of erroring
        last = _status_instance()._control_status("errors 99")
        self.assertIn("← prev: /status errors 1", last)

    def test_detail_empty_ledger_is_honest(self):
        out = _status_instance()._control_status("errors")
        self.assertIn("no partner failures recorded.", out)

    def test_status_spec_admits_the_errors_tail(self):
        from nomorals.social.chat.control import parse_control

        cmd = parse_control("/status errors 2")
        self.assertIsNotNone(cmd)
        assert cmd is not None
        self.assertEqual(cmd.kind, "status")
        self.assertEqual(cmd.tail, "errors 2")


class StatusErrorsButtonTests(unittest.TestCase):
    def setUp(self):
        clear_failures()
        self.addCleanup(clear_failures)

    def _flat(self, kb):
        return [(label, data) for row in (kb or [])
                for label, data in row]

    def test_card_with_failures_earns_the_all_errors_button(self):
        _seed_ledger()
        out = _status_out(_status_instance())
        flat = self._flat(personal_buttons_for(out, "/status"))
        # labels stay plain — color rides the real button style
        # in the adapter now, never an emoji marker (owner
        # correction, 2026-12-06); the ⚠️ is the button's own
        # domain icon, not a tone marker
        self.assertIn(("⚠️ All errors", "status errors"), flat)
        # the existing cross-links keep working
        self.assertIn(("⚡ Power status", "power status"), flat)
        self.assertIn(("📊 Providers", "providers"), flat)

    def test_healthy_card_earns_no_all_errors_button(self):
        out = _status_out(_status_instance())
        flat = self._flat(personal_buttons_for(out, "/status"))
        self.assertNotIn(("⚠️ All errors", "status errors"), flat)
        self.assertIn(("⚡ Power status", "power status"), flat)

    def test_detail_view_earns_paging_plus_back(self):
        for i in range(6):
            record_failure(f"runtime.site{i}", ValueError(f"fault {i}"))
        detail = _status_instance()._control_status("errors 2")
        flat = self._flat(
            personal_buttons_for(detail, "/status errors 2"))
        self.assertIn(("⬅️ Previous", "status errors 1"), flat)
        self.assertIn(("📊 Status", "status"), flat)


class PlatformsViewTests(unittest.TestCase):
    """The /platforms listing wears the design (owner, 2026-12-06 —
    the pasted output had no format at all: no design, no
    emoticons, nothing). Driven through handle_control on the
    funnel harness with a fixture gateway status."""

    def _platforms_reply(self):
        from tests.test_command_progress_funnel import (
            PERSONAL_KEY,
            _owner_msg,
            _QueueAdapter,
            _QueueGateway,
            _rt,
        )

        class _FixtureGateway(_QueueGateway):
            def __init__(self, adapter):
                super().__init__(adapter)
                self._status = {
                    "telegram": {"running_in_session": True,
                                 "running": True, "connected": True},
                    "telegram-bot": {"running_in_session": True,
                                     "running": True},
                    "telegram-personal": {"running_in_session": True,
                                          "running": True},
                    "whatsapp": {"running_in_session": True,
                                 "running": True, "connected": True,
                                 "bridge_program": "gobridge/1.0.0",
                                 "bridge_build": {
                                     "program": "gobridge/1.0.0",
                                     "commit": "99fb54ce",
                                     "built": "2026-11-23T22:37:31Z"}},
                }
                self._known = [
                    "telegram", "telegram-bot", "telegram-personal",
                    "whatsapp", "discord", "local", "sms", "web",
                    "webhook"]

            def status(self):
                return dict(self._status)

            def known_platforms(self):
                return list(self._known)

        gw = _FixtureGateway(_QueueAdapter())
        rt = _rt(_QueueAdapter(), gw, delay=0.5)
        return rt.handle_control("/platforms", PERSONAL_KEY,
                                 message=_owner_msg())

    def test_platforms_listing_wears_the_design(self):
        from nomorals.social.chat.design import liveness_mark, surface_header, surface_name
        from nomorals.social.chat.design import plain as design_plain

        reply = self._platforms_reply()
        # the platforms surface's own fonts: sans-bold header,
        # sans-bold-italic names — never the games map
        self.assertIn(surface_header("platforms", "Platforms"), reply)
        self.assertIn(liveness_mark(True), reply)
        self.assertIn(liveness_mark(False), reply)
        self.assertIn(surface_name("platforms", "whatsapp"), reply)
        # the facts survive — state words, bridge build, start verb
        plain = design_plain(reply)
        self.assertIn("whatsapp: running", plain)
        self.assertIn("commit 99fb54ce", plain)
        self.assertIn("built 2026-11-23T22:37:31Z", plain)
        self.assertIn("discord: not running — start with /start discord",
                      plain)
        # the /start way back stays plain ASCII — the reader types it
        self.assertIn("/start discord", reply)
        self.assertNotIn("**", reply)


class ButtonStyleTests(unittest.TestCase):
    """Real colored buttons (owner correction, 2026-12-06): the
    phase-1 emoji-circle tone markers are REJECTED — "you putting
    emojis like the circle blue emoji, the yellow circle emoji,
    that's what you are doing, that's not what I asked you to do."
    Color rides Telegram Bot API 9.4 ``style`` (primary blue /
    success green / danger red), derived from the callback's action
    verb in the adapter — the labels stay exactly as authored.
    The 4 tone classes collapse onto the 3 styles Telegram offers
    (warning joins primary: there is no yellow style)."""

    def test_style_comes_from_the_action_verb(self):
        from nomorals.social.chat.design import button_style

        self.assertEqual(button_style("power status"), "primary")
        self.assertEqual(button_style("power off"), "danger")
        self.assertEqual(button_style("status errors"), "danger")
        self.assertEqual(button_style("status errors 2"), "danger")
        self.assertEqual(button_style("game join"), "success")
        self.assertEqual(button_style("game quit"), "danger")
        self.assertEqual(button_style("play pause"), "primary")
        self.assertEqual(button_style("research approve latest"),
                         "success")
        self.assertEqual(button_style("checkpoints"), "primary")
        # the ACTION verb wins over the command noun: "quit
        # confirm" confirms (go), it does not quit (stop)
        self.assertEqual(button_style("quit confirm"), "success")
        self.assertEqual(button_style("quit cancel"), "danger")

    def test_builders_emit_plain_labels(self):
        from nomorals.social.chat.adaptive_buttons import _btn
        from nomorals.social.chat.tgbot_buttons import buttons_for_text

        # the domain icon stays; no tone marker leads the label
        btn = _btn("⚔️ Attack", "game attack")
        assert btn is not None
        self.assertEqual(btn, ("⚔️ Attack", "game attack"))
        btn = _btn("🎮 Join", "game join")
        assert btn is not None
        self.assertEqual(btn, ("🎮 Join", "game join"))
        # the shared text patterns keep their rows plain too
        kb = buttons_for_text("🎵 “Lagos Nights”\nby Someone")
        assert kb is not None
        labels = [label for row in kb for label, _ in row]
        self.assertEqual(labels, ["⏸️ Pause", "⏭️ Next"])
        for label in labels:
            self.assertFalse(label.startswith(
                ("🟢", "🔴", "🔵", "🟡", "⚪")), label)

    def test_personal_buttons_are_plain(self):
        _seed_ledger()
        out = _status_out(_status_instance())
        kb = personal_buttons_for(out, "/status")
        assert kb is not None
        for row in kb:
            for label, data in row:
                self.assertFalse(
                    label.startswith(("🟢", "🔴", "🔵", "🟡", "⚪")),
                    f"button still wears a tone marker: {label!r} "
                    f"({data})")
        # the domain icons stay — only the tone marker is gone
        flat = [(label, data) for row in kb for label, data in row]
        self.assertIn(("⚡ Power status", "power status"), flat)
        self.assertIn(("⚠️ All errors", "status errors"), flat)

    def test_signal_and_mood_vocabulary(self):
        from nomorals.social.chat.design import mood_mark, signal

        self.assertEqual(signal("success"), "✅")
        self.assertEqual(signal("warning"), "⚠️")
        self.assertEqual(signal("error"), "❌")
        self.assertEqual(signal("bogus-kind"), "")
        self.assertEqual(mood_mark("calm"), "😌")
        self.assertEqual(mood_mark("angry"), "😡")
        self.assertEqual(mood_mark("warm"), "")  # not a real label


class FormatSweepRegistryTests(unittest.TestCase):
    """The sweep's guard (owner order, 2026-12-06): every output
    surface audited so far renders designed, and every producer
    module has a RECORDED verdict — so the next unformatted
    output fails a test instead of waiting for the owner to paste
    it. Verdicts: "designed-surface" = a surface in this module
    is rendered + asserted below (not a claim the whole module
    is designed); "spot-check" = the module imports design
    somewhere, individual replies unverified; "plain-known" =
    the backlog, recorded in
    ~/workspace/devon-status-format-verify/INVENTORY.md;
    "cannot-wear-frame" = the module's outputs cannot ride the
    command frame by design (Card/preset renders, scheduler-tick
    posts, game surfaces, or the render machinery itself) — the
    reason is recorded per module in
    ~/workspace/devon-format-sweep-phase2-verify/INVENTORY.md."""

    PRODUCER_VERDICTS = {
        # designed surfaces rendered + asserted below
        "nomorals/agents/partner/runtime.py": "designed-surface",
        "nomorals/agents/partner/runtime_meta.py": "designed-surface",
        "nomorals/social/chat/control.py": "designed-surface",
        "nomorals/agents/partner/runtime_anime.py": "designed-surface",
        "nomorals/agents/partner/runtime_build.py": "designed-surface",
        "nomorals/agents/partner/runtime_camwall.py": "designed-surface",
        "nomorals/agents/partner/runtime_chatops.py": "designed-surface",
        "nomorals/agents/partner/runtime_env.py": "designed-surface",
        "nomorals/agents/partner/runtime_expression.py": "designed-surface",
        "nomorals/agents/partner/runtime_fonts.py": "designed-surface",
        "nomorals/agents/partner/runtime_fun.py": "designed-surface",
        "nomorals/agents/partner/runtime_grill.py": "designed-surface",
        "nomorals/agents/partner/runtime_intel.py": "designed-surface",
        "nomorals/agents/partner/runtime_live.py": "designed-surface",
        "nomorals/agents/partner/runtime_makers.py": "designed-surface",
        "nomorals/agents/partner/runtime_media.py": "designed-surface",
        "nomorals/agents/partner/runtime_memory.py": "designed-surface",
        "nomorals/agents/partner/runtime_mission.py": "designed-surface",
        "nomorals/agents/partner/runtime_mocap.py": "designed-surface",
        "nomorals/agents/partner/runtime_mock_screens.py": "designed-surface",
        "nomorals/agents/partner/runtime_plan.py": "designed-surface",
        "nomorals/agents/partner/runtime_provision.py": "designed-surface",
        "nomorals/agents/partner/runtime_reach.py": "designed-surface",
        "nomorals/agents/partner/runtime_robot.py": "designed-surface",
        "nomorals/agents/partner/runtime_schedule.py": "designed-surface",
        "nomorals/agents/partner/runtime_search.py": "designed-surface",
        "nomorals/agents/partner/runtime_smarthome.py": "designed-surface",
        "nomorals/agents/partner/runtime_system.py": "designed-surface",
        "nomorals/agents/partner/runtime_voice.py": "designed-surface",
        "nomorals/agents/partner/runtime_wisdom.py": "designed-surface",
        "nomorals/agents/partner/runtime_workflow.py": "designed-surface",
        "nomorals/goals/surface.py": "designed-surface",
        # import design somewhere; replies not all verified
        "nomorals/agents/partner/runtime_cognition.py": "spot-check",
        "nomorals/agents/partner/runtime_games.py": "spot-check",
        "nomorals/agents/partner/runtime_group.py": "spot-check",
        # cannot ride the command frame by design — see INVENTORY.md
        "nomorals/agents/group_rhythm.py": "cannot-wear-frame",
        "nomorals/anime/present.py": "cannot-wear-frame",
        "nomorals/games/table.py": "cannot-wear-frame",
        "nomorals/security/cards.py": "cannot-wear-frame",
        "nomorals/social/chat/group_surface.py": "cannot-wear-frame",
        "nomorals/social/chat/living_cards.py": "cannot-wear-frame",
        "nomorals/social/chat/packs.py": "cannot-wear-frame",
        "nomorals/social/chat/typography.py": "cannot-wear-frame",
        "nomorals/community/economy_jobs.py": "cannot-wear-frame",
        # plain-known backlog (wave-40 census): funnel frames their
        # multi-line replies; no surface asserted yet
        "nomorals/agents/partner/runtime_hardware_mesh.py": "plain-known",
        "nomorals/agents/partner/runtime_storage.py": "plain-known",
    }

    def test_audited_surfaces_wear_the_design(self):
        from nomorals.social.chat.control import list_catalog
        from nomorals.social.chat.design import divider as design_divider
        from nomorals.social.chat.design import liveness_mark
        from nomorals.social.chat.design import surface_header as design_header

        clear_failures()
        try:
            _seed_ledger()
            status = _status_out(_status_instance())
            self.assertIn(design_header("status", "Devon — status"), status)
            # the house divider rule between the sections, and the
            # mood mark on the mood line
            self.assertIn(design_divider(), status)
            self.assertIn("😌 calm", status)
            detail = _status_instance()._control_status("errors")
            self.assertIn(design_header("errors", "Partner failures"), detail)
            self.assertIn(design_divider(), detail)
            platforms = PlatformsViewTests()._platforms_reply()
            self.assertIn(design_header("platforms", "Platforms"), platforms)
            self.assertIn(liveness_mark(True), platforms)
            self.assertIn(design_divider(), platforms)
            catalog = list_catalog()
            self.assertIn(design_header("help", "Devon — commands"), catalog)
        finally:
            clear_failures()

    def test_every_producer_module_has_a_recorded_verdict(self):
        import re as _re
        from pathlib import Path as _Path

        root = _Path(__file__).resolve().parent.parent
        producers = {
            str(p.relative_to(root))
            for p in (root / "nomorals/agents/partner").glob("runtime*.py")
        }
        for path in (root / "nomorals").rglob("*.py"):
            if "test" in path.parts:
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"Card(" in data and _re.search(
                    rb"\bCard\(", data):
                producers.add(str(path.relative_to(root)))
        missing = sorted(producers - set(self.PRODUCER_VERDICTS))
        self.assertEqual(
            missing, [],
            "producer modules with no format verdict — record one "
            "in PRODUCER_VERDICTS (and INVENTORY.md) before shipping")


# ── phase 2: the command frame ─────────────────────────────────────
# Owner order 2026-12-06 — every output wears the design. The frame
# is applied once, in _send_control_reply (the one funnel): a
# qualifying multi-line control reply opens with its command name as
# the design header plus the house divider. Everything else passes
# through byte-identical.


class CommandReplyFrameTests(unittest.TestCase):
    def test_multi_line_plain_reply_gets_the_frame(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_command_reply
        from nomorals.social.chat.design import surface_header as design_header

        out = frame_command_reply("first line\nsecond line", "balance")
        self.assertEqual(
            out,
            f"{design_header('balance', 'balance')}\n{divider()}\n"
            "first line\nsecond line")

    def test_single_line_ack_passes_through_unchanged(self):
        from nomorals.social.chat.design import frame_command_reply

        self.assertEqual(frame_command_reply("muted.", "mute"), "muted.")
        self.assertEqual(frame_command_reply("", "mute"), "")

    def test_already_designed_head_is_never_framed_twice(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_command_reply
        from nomorals.social.chat.design import header as design_header

        headed = f"{design_header('status')}\n{divider()}\nState  ok"
        self.assertEqual(frame_command_reply(headed, "status"), headed)
        divider_led = f"{divider()}\n{design_header('music pick')}\n1. Song"
        self.assertEqual(frame_command_reply(divider_led, "play"),
                         divider_led)
        card = "<b>Title</b>\nplain body line\nsecond line"
        self.assertEqual(frame_command_reply(card, "status"), card)

    def test_game_replies_keep_their_settled_design(self):
        from nomorals.social.chat.design import frame_command_reply

        self.assertEqual(
            frame_command_reply("first\nsecond", "trivia", game=True),
            "first\nsecond")

    def test_no_title_means_no_frame(self):
        from nomorals.social.chat.design import frame_command_reply

        self.assertEqual(frame_command_reply("first\nsecond", ""),
                         "first\nsecond")
        self.assertEqual(frame_command_reply("first\nsecond", "   "),
                         "first\nsecond")

    def test_looks_designed_spots_the_music_pick_list_head(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import header as design_header
        from nomorals.social.chat.design import looks_designed

        pick = (f"{divider()}\n{design_header('music pick')}\n"
                "1. Song — Artist")
        self.assertTrue(looks_designed(pick))
        self.assertFalse(looks_designed("plain first\nplain second"))

    def test_looks_designed_ignores_a_plain_body(self):
        from nomorals.social.chat.design import looks_designed

        self.assertFalse(looks_designed("no variables with prefix 'NM_'\n"
                                        "  NM_FOO=bar"))


class RefusalFrameTests(unittest.TestCase):
    # Format sweep phase 4: a refusal wears the command frame even
    # as a single line. The one-line rule is about acks — framing a
    # one-word confirmation is noise, and frame_command_reply still
    # passes those through (pinned by
    # test_single_line_ack_passes_through_unchanged above). A refusal
    # is a terminal answer naming the refused command, so it gets
    # the same head as every other control reply.
    def test_single_line_refusal_gets_the_frame(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_refusal
        from nomorals.social.chat.design import surface_header

        out = frame_refusal(
            "stacks can't include games — send one game command per "
            "message. Nothing ran.", "game")
        self.assertEqual(
            out,
            f"{surface_header('game', 'game')}\n{divider()}\n"
            "stacks can't include games — send one game command per "
            "message. Nothing ran.")

    def test_multi_line_refusal_gets_the_same_frame(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_refusal
        from nomorals.social.chat.design import surface_header

        out = frame_refusal("first line\nsecond line", "status")
        self.assertEqual(
            out,
            f"{surface_header('status', 'status')}\n{divider()}\n"
            "first line\nsecond line")

    def test_refusal_frame_passes_through_without_a_title(self):
        from nomorals.social.chat.design import frame_refusal

        self.assertEqual(frame_refusal("denied.", ""), "denied.")
        self.assertEqual(frame_refusal("denied.", "   "), "denied.")

    def test_refusal_frame_passes_through_an_empty_body(self):
        from nomorals.social.chat.design import frame_refusal

        self.assertEqual(frame_refusal("", "status"), "")
        self.assertEqual(frame_refusal("   ", "status"), "   ")

    def test_refusal_frame_keeps_game_replies_alone(self):
        from nomorals.social.chat.design import frame_refusal

        self.assertEqual(
            frame_refusal("Games are turned off in this chat.", "games",
                          game=True),
            "Games are turned off in this chat.")

    def test_refusal_frame_is_never_applied_twice(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_refusal
        from nomorals.social.chat.design import surface_header

        headed = (f"{surface_header('status', 'status')}\n{divider()}\n"
                  "that one's owner-only.")
        self.assertEqual(frame_refusal(headed, "status"), headed)

    def test_ack_rule_is_untouched_refusals_only(self):
        # The distinction, pinned in one place: the same one-line
        # text stays plain through frame_command_reply (an ack) and
        # gains the frame through frame_refusal (a refusal). The
        # one-line rule was never widened — refusals take the new
        # helper instead.
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import frame_command_reply
        from nomorals.social.chat.design import frame_refusal
        from nomorals.social.chat.design import surface_header

        self.assertEqual(frame_command_reply("muted.", "mute"), "muted.")
        self.assertEqual(
            frame_refusal("muted.", "mute"),
            f"{surface_header('mute', 'mute')}\n{divider()}\nmuted.")


class _FrameFakeAdapter:
    def __init__(self):
        self.edits: list = []

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode=""):
        self.edits.append((message_id, text, buttons))
        return {"ok": True}


class _FrameFakeGateway:
    def __init__(self, adapter, platform="telegram-bot"):
        self.adapters = {platform: adapter}
        self.sent: list = []

    def send(self, platform, chat, text, **kw):
        self.sent.append(text)
        from nomorals.social.chat.base import SendResult

        return SendResult(ok=True, platform=platform, message_id="777")


def _frame_runtime(platform="telegram-bot"):
    """A live PartnerRuntime with a capturing gateway (same shape as
    test_commandbuttons._live_runtime), plus the stats the dispatch
    tail bumps."""
    import threading

    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.storage.db import Database

    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(
        db=db, extras={},
        settings=SimpleNamespace(workspace_dir=".",
                                 typing_in_groups=False))
    rt.settings = SimpleNamespace(
        partner=SimpleNamespace(typing_in_groups=False))
    rt._typing_enabled = lambda chat: False
    rt._owner_chats = {"telegram-bot:1"}
    rt.gateway = _FrameFakeGateway(_FrameFakeAdapter(), platform)
    rt._stats_lock = threading.Lock()
    rt.stats = {}
    return rt


def _frame_chat(key="telegram-bot:1", platform="telegram-bot"):
    from nomorals.social.chat.base import ChatKind

    return SimpleNamespace(key=key, platform=platform, kind=ChatKind.DM)


def _frame_msg(chat, text="/env list", **kw):
    return SimpleNamespace(chat=chat, text=text, sender_id="u1",
                           sender="u1", message_id="10", incoming=True,
                           media=[], meta=kw.get("meta") or {},
                           reply_to=kw.get("reply_to") or "", ts=0)


class CommandReplyFrameFunnelTests(unittest.TestCase):
    def test_funnel_frames_a_multi_line_plain_reply(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/balance")
        rt._send_control_reply(msg, "first line\nsecond line",
                               command_kind="balance")
        sent = rt.gateway.sent[-1]
        self.assertTrue(
            sent.startswith(
                f"{design_header('balance', 'balance')}\n{divider()}\n"
                "first line\nsecond line"),
            f"frame missing from funnel send: {sent!r}")

    def test_funnel_leaves_game_replies_alone(self):
        from nomorals.social.chat.design import header as design_header

        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/trivia")
        rt._send_control_reply(msg, "first\nsecond",
                               command_kind="trivia", output_kind="game")
        sent = rt.gateway.sent[-1]
        self.assertNotIn(design_header("trivia"), sent)
        self.assertTrue(sent.startswith("first\nsecond"))

    def test_funnel_leaves_untitled_replies_alone(self):
        from nomorals.social.chat.design import divider

        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/stop")
        rt._send_control_reply(msg, "first\nsecond")
        sent = rt.gateway.sent[-1]
        self.assertNotIn(divider(), sent)
        self.assertTrue(sent.startswith("first\nsecond"))

    def test_funnel_leaves_single_line_acks_alone(self):
        from nomorals.social.chat.design import divider

        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/mute")
        rt._send_control_reply(msg, "muted.", command_kind="mute")
        sent = rt.gateway.sent[-1]
        self.assertNotIn(divider(), sent)

    def test_dispatch_threads_the_command_kind(self):
        """End to end: /env list through _run_control_command lands
        framed — the dispatch tail, not just the funnel, names the
        frame's title."""
        import os

        from nomorals.social.chat.control import parse_control
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-personal")
        msg = _frame_msg(
            _frame_chat("telegram-personal:1", "telegram-personal"),
            text="/env list", meta={"is_owner": True})
        with mock.patch.dict(os.environ, {"NM_TEST_FRAME": "1"}):
            rt._run_control_command(msg, parse_control("/env list"))
        framed = [s for s in rt.gateway.sent if "NM_TEST_FRAME" in s]
        self.assertEqual(len(framed), 1)
        self.assertTrue(
            framed[0].startswith(
                f"{design_header('env', 'env')}\n{divider()}\n"),
            f"frame missing from dispatched /env list: {framed[0]!r}")


# One command kind per swept handler module (phase 2 probe,
# prove/probe.json + probe2.json): the funnel frames a multi-line
# body under every one of these kinds, so every multi-line reply
# from these modules wears the frame — whether or not the module's
# own representative reply happens to be multi-line today.
PHASE2_FRAMED_KINDS = (
    "genre", "py", "catalog", "env", "emoji", "fonts", "riddle",
    "grill-me", "cipher", "tz", "qr", "music", "recall", "mission",
    "mocap", "mock", "plan", "keys", "tempmail", "robot", "task",
    "searchhist", "smarthome", "workspace", "voice", "wisdom",
    "workflow", "goals", "camwall",
)


class CommandReplyFrameKindsTests(unittest.TestCase):
    def test_every_swept_kind_frames_a_multi_line_body(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/x")
        for kind in PHASE2_FRAMED_KINDS:
            with self.subTest(kind=kind):
                before = len(rt.gateway.sent)
                rt._send_control_reply(msg, "first line\nsecond line",
                                       command_kind=kind)
                sent = rt.gateway.sent[before:]
                self.assertEqual(len(sent), 1)
                self.assertTrue(
                    sent[0].startswith(
                        f"{design_header(kind, kind)}\n{divider()}\n"
                        "first line\nsecond line"),
                    f"kind {kind!r} did not frame: {sent[0]!r}")


def _dispatched_text(rt, command, env=None):
    """One command through _run_control_command on the personal
    surface (owner), returning the final text — an edit wins over
    a send, because slow commands answer by editing the working
    message in place."""
    import os

    from nomorals.social.chat.control import parse_control

    msg = _frame_msg(
        _frame_chat("telegram-personal:1", "telegram-personal"),
        text=command, meta={"is_owner": True})
    adapter = rt.gateway.adapters["telegram-personal"]
    # Snapshot BEFORE the dispatch: slow commands answer by editing
    # the working message, fast ones by a fresh send — taking
    # edits[-1]/sent[-1] blindly would read the PREVIOUS command's
    # answer when this one took the other path.
    edits_before = len(adapter.edits)
    sent_before = len(rt.gateway.sent)
    if env:
        with mock.patch.dict(os.environ, env):
            rt._run_control_command(msg, parse_control(command))
    else:
        rt._run_control_command(msg, parse_control(command))
    if len(adapter.edits) > edits_before:
        return adapter.edits[-1][1]
    if len(rt.gateway.sent) > sent_before:
        return rt.gateway.sent[-1]
    return ""


def _content_lines(text):
    """Non-empty lines minus the stamp (its own last line, styled)."""
    return [ln for ln in str(text or "").splitlines()
            if ln.strip() and not ln.strip().startswith("<i>")]


# Phase 2 guard: one live surface per swept handler module (probe,
# prove/probe.json + probe2.json). Framed = the dispatch lands with
# the command header + divider. Already-designed = the module wears
# its own <b> title, which the frame correctly never doubles.
# Single-line = the module's representative reply is a one-line
# ack/usage/redirect/error, which the frame correctly leaves alone
# (the kinds test above proves the frame reaches its kind).
FRAMED_SURFACES = [
    ("nomorals/agents/partner/runtime_camwall.py", "/camwall", "camwall",
     None),
    ("nomorals/agents/partner/runtime_env.py", "/env list", "env",
     {"NM_TEST_FRAME": "1"}),
    ("nomorals/agents/partner/runtime_intel.py",
     "/cipher enc hello with secret", "cipher", None),
    ("nomorals/agents/partner/runtime_media.py", "/music", "music", None),
    ("nomorals/agents/partner/runtime_plan.py", "/plan build a treehouse",
     "plan", None),
    ("nomorals/agents/partner/runtime_provision.py", "/keys", "keys", None),
    ("nomorals/agents/partner/runtime_reach.py", "/tempmail", "tempmail",
     None),
    ("nomorals/agents/partner/runtime_robot.py", "/robot", "robot", None),
    ("nomorals/agents/partner/runtime_system.py", "/workspace", "workspace",
     None),
    ("nomorals/agents/partner/runtime_voice.py", "/voice", "voice", None),
    ("nomorals/agents/partner/runtime_wisdom.py", "/wisdom", "wisdom", None),
    # wave-40: brain note / expanded usage made these multi-line
    # framed reports (they wear the frame; verified live above)
    ("nomorals/agents/partner/runtime_mission.py", "/mission list",
     "mission", None),
    ("nomorals/agents/partner/runtime_schedule.py", "/task list",
     "task", None),
    ("nomorals/agents/partner/runtime_workflow.py", "/workflow list",
     "workflow", None),
]

ALREADY_DESIGNED_SURFACES = [
    ("nomorals/agents/partner/runtime_anime.py", "/genres",
     "🎌 <b>Anime</b>"),
    ("nomorals/agents/partner/runtime_fonts.py", "/fonts",
     "🔤 <b>Font library</b>"),
    ("nomorals/agents/partner/runtime_mock_screens.py", "/mock",
     "📱 <b>Mock screens"),
    ("nomorals/goals/surface.py", "/goals", "🏆 <b>Goals</b>"),
    # /py usage refusal wears the refusal frame (ERROR head)
    ("nomorals/agents/partner/runtime_build.py", "/py", "🅔🅡🅡🅞🅡"),
]

SINGLE_LINE_SURFACES = [
    ("nomorals/agents/partner/runtime_chatops.py", "/gstatus"),
    ("nomorals/agents/partner/runtime_expression.py", "/emoji"),
    ("nomorals/agents/partner/runtime_fun.py", "/riddle"),
    ("nomorals/agents/partner/runtime_grill.py",
     "/grill-me finish the treehouse"),
    ("nomorals/agents/partner/runtime_live.py", "/tz list"),
    ("nomorals/agents/partner/runtime_makers.py", "/qr hello"),
    ("nomorals/agents/partner/runtime_mocap.py", "/mocap status"),
    ("nomorals/agents/partner/runtime_search.py", "/searchhist"),
    ("nomorals/agents/partner/runtime_smarthome.py", "/smarthome list"),
]


class FramedSurfacesTests(unittest.TestCase):
    def test_framed_surfaces_open_with_the_command_frame(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-personal")
        for module, command, kind, env in FRAMED_SURFACES:
            with self.subTest(module=module):
                text = _dispatched_text(rt, command, env=env)
                self.assertTrue(
                    text.startswith(
                        f"{design_header(kind, kind)}\n{divider()}\n"),
                    f"{module} {command!r} did not frame: "
                    f"{text[:120]!r}")

    def test_recall_with_records_is_framed(self):
        """memory.py: a recall that finds records is a multi-line
        list, so the frame lands. The harness has no memory store,
        so one record is faked in."""
        import time

        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-personal")
        rec = SimpleNamespace(
            kind="note", tags="", content="the treehouse plan",
            created_at=time.time(), score=0.9, id="abcdef123456")
        rt.context.memory = SimpleNamespace(
            recall=lambda query, limit=5, scope="":
            SimpleNamespace(records=[rec]))
        text = _dispatched_text(rt, "/recall treehouse")
        self.assertTrue(
            text.startswith(
                f"{design_header('recall', 'recall')}\n{divider()}\nfrom memory:"),
            f"/recall did not frame: {text[:120]!r}")

    def test_already_designed_surfaces_are_never_framed_twice(self):
        from nomorals.social.chat.design import looks_designed

        rt = _frame_runtime("telegram-personal")
        for module, command, head in ALREADY_DESIGNED_SURFACES:
            with self.subTest(module=module):
                text = _dispatched_text(rt, command)
                self.assertTrue(looks_designed(text),
                                f"{module} lost its design: {text[:80]!r}")
                self.assertTrue(text.startswith(head),
                                f"{module} head changed: {text[:80]!r}")

    def test_single_line_surfaces_stay_exactly_as_they_were(self):
        from nomorals.social.chat.design import divider

        rt = _frame_runtime("telegram-personal")
        for module, command in SINGLE_LINE_SURFACES:
            with self.subTest(module=module):
                text = _dispatched_text(rt, command)
                content = _content_lines(text)
                self.assertEqual(
                    len(content), 1,
                    f"{module} {command!r} is multi-line but unframed — "
                    f"the frame missed it: {content!r}")
                self.assertNotIn(divider(), text)


# Phase 3 guard: the bypass paths — self-sending handlers that return
# "" after sending through _send_long_checked, and the direct
# gateway.send refusals. The shared mechanism is the helper's
# frame_title (the command kind, the same head the funnel uses);
# the registry below pins every _send_long_checked call site, so a
# new bypass path without a title fails a test instead of shipping
# plain.
class LongCheckedFrameTests(unittest.TestCase):
    def _sent_text(self, rt):
        return "\n".join(rt.gateway.sent)

    def test_frame_title_frames_a_multi_line_plain_report(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime()
        chat = _frame_chat()
        rt._send_long_checked("telegram-bot", chat,
                              "first line\nsecond line",
                              intent="inline", frame_title="swarm")
        sent = self._sent_text(rt)
        self.assertTrue(
            sent.startswith(
                f"{design_header('swarm', 'swarm')}\n{divider()}\n"
                "first line\nsecond line"),
            f"frame_title did not frame: {sent!r}")

    def test_no_frame_title_means_no_frame(self):
        from nomorals.social.chat.design import divider

        rt = _frame_runtime()
        chat = _frame_chat()
        rt._send_long_checked("telegram-bot", chat,
                              "first line\nsecond line",
                              intent="inline")
        sent = self._sent_text(rt)
        self.assertNotIn(divider(), sent)
        self.assertTrue(sent.startswith("first line\nsecond line"))

    def test_frame_title_leaves_single_line_and_designed_alone(self):
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime()
        chat = _frame_chat()
        rt._send_long_checked("telegram-bot", chat, "one line ack",
                              intent="inline", frame_title="swarm")
        headed = (f"{design_header('vision', 'vision')}\n{divider()}\n"
                  "first\nsecond")
        rt._send_long_checked("telegram-bot", chat, headed,
                              intent="inline", frame_title="vision")
        sent = self._sent_text(rt)
        self.assertIn("one line ack", sent)
        self.assertEqual(sent.count(divider()), 1,
                         f"designed text was framed twice: {sent!r}")

    def test_funnel_long_path_never_wears_a_control_reply_head(self):
        """The funnel itself calls _send_long_checked with
        title="control reply" for over-long replies — that is a
        delivery label, not a command name. A long game reply
        through the funnel must stay exactly as it was (no frame
        at all), and a long plain reply keeps the command head the
        funnel put on upstream, never a second "control reply"
        head."""
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        body = "line one\n" + "filler text here\n" * 300
        self.assertGreater(len(body), 4096)
        rt = _frame_runtime()
        msg = _frame_msg(_frame_chat(), text="/trivia")
        rt._send_control_reply(msg, body, command_kind="trivia",
                               output_kind="game")
        sent = self._sent_text(rt)
        self.assertNotIn(divider(), sent)
        self.assertNotIn(design_header("control reply", "control reply"), sent)
        # The long path routes through the reader (the intro names
        # the delivery "control reply" in plain text), so the body
        # is inside the reader view, not at the head of the send.
        self.assertIn("line one\n", sent)
        rt2 = _frame_runtime()
        msg2 = _frame_msg(_frame_chat(), text="/balance")
        rt2._send_control_reply(msg2, body, command_kind="balance")
        sent2 = self._sent_text(rt2)
        self.assertIn(design_header("balance", "balance"), sent2,
                      f"long plain reply lost its frame: {sent2[:200]!r}")
        self.assertIn(divider(), sent2)
        self.assertEqual(sent2.count(design_header("control reply", "control reply")), 0)


class SearchReportBodyTests(unittest.TestCase):
    def test_source_lists_wear_the_section_header(self):
        from nomorals.agents.partner.runtime_search import RuntimeSearchMixin
        from nomorals.social.chat.design import surface_section as design_section

        report = {"pages_read": ["a", "b"], "sub_queries": [],
                  "summary": "the gist",
                  "sources": [{"n": 1, "title": "First",
                               "url": "https://example.test/1"}]}
        out = RuntimeSearchMixin._format_search_report(
            report, "query", "deep", 3.0)
        self.assertIn(design_section("search", "sources"), out)
        report2 = {"pages_read": [], "sub_queries": [],
                   "summary": "the gist",
                   "results": [{"title": "First",
                                "url": "https://example.test/1"}]}
        out2 = RuntimeSearchMixin._format_search_report(
            report2, "query", "quick", 1.0)
        self.assertIn(design_section("search", "main sources"), out2)


# (module, enclosing function) -> verdict for every
# _send_long_checked call site in the runtime mixins + runtime.py.
# "framed" = the call carries title + frame_title (the command kind);
# "cannot-wear" = the text is game settled design (/arena digests),
# story prose (/novel chapters/scenes), or the funnel's own long
# path (it frames upstream — runtime._send_control_reply).
BYPASS_VERDICTS = {
    ("nomorals/agents/partner/runtime_build.py", "_control_swarm"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_swarm_board"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_swarm_research"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_swarm_build"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_code"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_py"):
        "framed",
    ("nomorals/agents/partner/runtime_build.py", "_control_evolve"):
        "framed",
    ("nomorals/agents/partner/runtime_games.py", "_control_arena"):
        "cannot-wear",
    ("nomorals/agents/partner/runtime_group.py", "_control_glog_deleted"):
        "framed",
    ("nomorals/agents/partner/runtime_intel.py", "_control_osint"):
        "framed",
    ("nomorals/agents/partner/runtime_live.py", "_control_web_research"):
        "framed",
    ("nomorals/agents/partner/runtime_media.py", "_control_video_brief"):
        "framed",
    ("nomorals/agents/partner/runtime_media.py", "_control_video_watch"):
        "framed",
    ("nomorals/agents/partner/runtime_media.py", "_control_vision"):
        "framed",
    ("nomorals/agents/partner/runtime_meta.py", "_control_devon"):
        "framed",
    ("nomorals/agents/partner/runtime_meta.py", "_control_devon_deep"):
        "framed",
    ("nomorals/agents/partner/runtime_meta.py", "_control_devon_redigest"):
        "framed",
    ("nomorals/agents/partner/runtime_meta.py", "_control_think"):
        "framed",
    ("nomorals/agents/partner/runtime_schedule.py", "_control_task"):
        "framed",
    ("nomorals/agents/partner/runtime_search.py", "_control_search"):
        "framed",
    ("nomorals/agents/partner/runtime_search.py", "_novel_chapter_reply"):
        "cannot-wear",
    ("nomorals/agents/partner/runtime_search.py", "_control_novel"):
        "cannot-wear",
    ("nomorals/agents/partner/runtime_search.py",
     "_novel_engine_chapter_reply"): "cannot-wear",
    ("nomorals/agents/partner/runtime_search.py",
     "_novel_write_background"): "cannot-wear",
    ("nomorals/agents/partner/runtime_search.py",
     "_control_novel_engine"): "cannot-wear",
    ("nomorals/agents/partner/runtime_search.py",
     "_control_novel_house"): "cannot-wear",
    ("nomorals/agents/partner/runtime_system.py", "_control_proxy"):
        "framed",
    ("nomorals/agents/partner/runtime_system.py", "_control_macro"):
        "framed",
    ("nomorals/agents/partner/runtime_system.py", "_control_data"):
        "framed",
    ("nomorals/agents/partner/runtime_voice.py", "_control_look"):
        "framed",
    ("nomorals/agents/partner/runtime_wisdom.py", "_control_wisdom_read"):
        "framed",
    ("nomorals/agents/partner/runtime_wisdom.py",
     "_control_wisdom_traditions"): "framed",
    ("nomorals/agents/partner/runtime_wisdom.py", "_control_wisdom_seeds"):
        "framed",
    ("nomorals/agents/partner/runtime_wisdom.py", "_control_wisdom_ask"):
        "framed",
    ("nomorals/agents/partner/runtime_wisdom.py",
     "_control_wisdom_timeline"): "framed",
    ("nomorals/agents/partner/runtime_wisdom.py",
     "_control_wisdom_compare"): "framed",
    ("nomorals/agents/partner/runtime_wisdom.py",
     "_control_wisdom_lineage"): "framed",
    ("nomorals/agents/partner/runtime_wisdom.py", "_oral_chat_read"):
        "framed",
    ("nomorals/agents/partner/runtime.py", "_send_control_reply"):
        "cannot-wear",
    ("nomorals/agents/partner/runtime.py", "_tool_reply"):
        "framed",
}


class BypassFrameRegistryTests(unittest.TestCase):
    def test_every_long_send_site_has_a_recorded_verdict(self):
        """A _send_long_checked call with no verdict in
        BYPASS_VERDICTS (and INVENTORY.md) fails — a new bypass
        path cannot ship plain by accident."""
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        missing = []
        for rel, func in self._long_send_sites(root):
            if (rel, func) not in BYPASS_VERDICTS:
                missing.append(f"{rel}:{func}")
        self.assertEqual(missing, [])

    def test_framed_sites_carry_a_frame_title(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        bad = []
        for rel, func in self._long_send_sites(root):
            if BYPASS_VERDICTS.get((rel, func)) != "framed":
                continue
            for node in self._call_nodes(root / rel, func):
                keywords = {kw.arg for kw in node.keywords}
                if "frame_title" not in keywords:
                    bad.append(f"{rel}:{func}:{node.lineno}")
        self.assertEqual(bad, [])

    def test_cannot_wear_sites_carry_no_frame_title(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        bad = []
        for rel, func in self._long_send_sites(root):
            if BYPASS_VERDICTS.get((rel, func)) != "cannot-wear":
                continue
            for node in self._call_nodes(root / rel, func):
                keywords = {kw.arg for kw in node.keywords}
                if "frame_title" in keywords:
                    bad.append(f"{rel}:{func}:{node.lineno}")
        self.assertEqual(bad, [])

    @staticmethod
    def _long_send_sites(root):
        import ast

        files = sorted((root / "nomorals/agents/partner").glob("runtime*.py"))
        files.append(root / "nomorals/agents/partner/runtime.py")
        for path in files:
            tree = ast.parse(path.read_text())
            rel = str(path.relative_to(root))
            # Top-level methods only: a call inside a nested closure
            # (e.g. _control_vision's _send helper, _control_novel's
            # _wstart) belongs to its enclosing method, not to the
            # closure's own name.
            methods = []
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    methods.extend(
                        item for item in node.body
                        if isinstance(item, ast.FunctionDef))
                elif isinstance(node, ast.FunctionDef):
                    methods.append(node)
            for node in methods:
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "_send_long_checked"):
                        yield rel, node.name
                        break

    @staticmethod
    def _call_nodes(path, func_name):
        import ast
        from pathlib import Path

        tree = ast.parse(Path(path).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "_send_long_checked"):
                        yield sub


class DirectRefusalFrameTests(unittest.TestCase):
    # Format sweep phase 4: the direct-send refusals wear the
    # refusal frame — the same head the funnel gives a control
    # reply — even as single lines. The phase-2 one-line rule
    # stands for acks (pinned by
    # test_single_line_ack_passes_through_unchanged); refusals are
    # terminal answers naming the refused command, not
    # confirmations, so they take the new frame_refusal helper
    # instead of passing through frame_command_reply plain. The
    # expected texts below are DELIBERATE pin updates: the plain
    # refusal is now header + divider + body (phase 4).
    def test_public_bot_gate_refusal_is_sent(self):
        """A stranger's owner-only command on the public bot gets
        the gate refusal through _process_inner — framed."""
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-bot")
        chat = _frame_chat("telegram-bot:999", "telegram-bot")
        msg = _frame_msg(chat, text="/status")
        rt._process_inner(msg)
        sent = [s for s in rt.gateway.sent
                if "just for the owner" in s]
        self.assertEqual(len(sent), 1, f"gate refusal missing: "
                         f"{rt.gateway.sent!r}")
        self.assertEqual(
            sent[0],
            f"{design_header('status', 'status')}\n{divider()}\n"
            "that one's just for the owner — public commands and "
            "games work here: /help shows what's on, or just talk "
            "to me.")

    def test_public_bot_owner_command_is_not_refused(self):
        """The owner's own command on the public bot RUNS (identity
        authorizes on every surface, 2026-12-22) — no owner-variant
        redirect exists anymore."""
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-bot")
        rt._owner_sender_ids = {"u1"}
        chat = _frame_chat("telegram-bot:999", "telegram-bot")
        msg = _frame_msg(chat, text="/status")
        rt._process_inner(msg)
        joined = "\n".join(rt.gateway.sent)
        self.assertNotIn("doesn't run here", joined)
        self.assertNotIn("personal controls stay off", joined)
        self.assertTrue(rt.gateway.sent,
                        "owner /status on public bot must answer")

    def test_stack_refusal_is_sent(self):
        """Two stacked game commands are refused directly through
        _process_inner — \"/game\\n/trivia\" parses as a game stack
        (\"/trivia\\n/trivia\" parses as one malformed /trivia and
        never reaches the stack check)."""
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-bot")
        chat = _frame_chat("telegram-bot:999", "telegram-bot")
        msg = _frame_msg(chat, text="/game\n/trivia")
        rt._process_inner(msg)
        sent = [s for s in rt.gateway.sent
                if "stacks can't include games" in s]
        self.assertEqual(len(sent), 1, f"stack refusal missing: "
                         f"{rt.gateway.sent!r}")
        self.assertEqual(
            sent[0],
            f"{design_header('game', 'game')}\n{divider()}\n"
            "stacks can't include games — send one game command per "
            "message. Nothing ran.")

    def test_group_gate_refusal_is_framed(self):
        """A stranger's owner-only command in a userbot group gets
        the honest owner denial — framed (unified claim branch)."""
        from nomorals.social.chat.base import ChatKind
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram")
        chat = SimpleNamespace(key="telegram:999", platform="telegram",
                               kind=ChatKind.GROUP)
        msg = _frame_msg(chat, text="/status")
        rt._process_inner(msg)
        sent = [s for s in rt.gateway.sent
                if "just for the owner" in s]
        self.assertEqual(len(sent), 1, f"group-gate refusal missing: "
                         f"{rt.gateway.sent!r}")
        self.assertEqual(
            sent[0],
            f"{design_header('status', 'status')}\n{divider()}\n"
            "that one's just for the owner — public commands and "
            "games work here: /help shows what's on, or just talk "
            "to me.")

    def test_stale_notice_is_framed(self):
        """A stale operator command (arrived while away, no answer
        claimed yet) gets the one honest line — framed with the
        command word, the kind the site derives itself."""
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        rt = _frame_runtime("telegram-personal")
        chat = _frame_chat("telegram-personal:1", "telegram-personal")
        msg = _frame_msg(chat, text="/status",
                         meta={"is_owner": True, "stale_replay": True})
        rt._process_inner(msg)
        sent = [s for s in rt.gateway.sent
                if "arrived while I was away" in s]
        self.assertEqual(len(sent), 1, f"stale notice missing: "
                         f"{rt.gateway.sent!r}")
        self.assertEqual(
            sent[0],
            f"{design_header('status', 'status')}\n{divider()}\n"
            "that command arrived while I was away, so I didn't run "
            "it — send it again and I'll pick it up.")

    def test_games_off_refusal_is_framed(self):
        """A game command in a games-off chat gets the honest
        refusal — framed with the refused command's kind. The
        chat-modes store is a tmp file (NOMORALS_CHAT_MODES_PATH),
        never the real store."""
        import os
        import tempfile

        from nomorals.partner import chat_modes
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        tmp = tempfile.TemporaryDirectory(prefix="nm-p4-gamesoff-")
        old = os.environ.get("NOMORALS_CHAT_MODES_PATH")
        os.environ["NOMORALS_CHAT_MODES_PATH"] = os.path.join(
            tmp.name, "chat_modes.json")
        try:
            chat_modes.set_chat_mode("telegram-bot:999", "games_off")
            rt = _frame_runtime("telegram-bot")
            chat = _frame_chat("telegram-bot:999", "telegram-bot")
            msg = _frame_msg(chat, text="/trivia")
            rt._process_inner(msg)
            sent = [s for s in rt.gateway.sent
                    if "Games are turned off" in s]
            self.assertEqual(len(sent), 1, f"games-off refusal "
                             f"missing: {rt.gateway.sent!r}")
            self.assertEqual(
                sent[0],
                f"{design_header('trivia', 'trivia')}\n{divider()}\n"
                "Games are turned off in this chat — game commands "
                "don't run here. The owner can turn them back on "
                "with /chatmode games-on.")
        finally:
            if old is None:
                os.environ.pop("NOMORALS_CHAT_MODES_PATH", None)
            else:
                os.environ["NOMORALS_CHAT_MODES_PATH"] = old
            tmp.cleanup()

    def test_games_off_move_refusal_is_framed(self):
        """A move in a games-off chat gets the same refusal — framed
        with the feature name ("games"). The router is stubbed: this
        test pins the replacement site, not the router. Real move
        replies are untouched (the frame lands only on the disabled
        replacement)."""
        import os
        import tempfile

        from nomorals.partner import chat_modes
        from nomorals.social.chat.design import divider
        from nomorals.social.chat.design import surface_header as design_header

        tmp = tempfile.TemporaryDirectory(prefix="nm-p4-gamesoff-")
        old = os.environ.get("NOMORALS_CHAT_MODES_PATH")
        os.environ["NOMORALS_CHAT_MODES_PATH"] = os.path.join(
            tmp.name, "chat_modes.json")
        try:
            chat_modes.set_chat_mode("telegram-bot:999", "games_off")
            rt = _frame_runtime("telegram-bot")
            rt._route_game_move = lambda *a, **k: "a move happened"
            rt._game_player = lambda message: "u1"
            # Plain text reaches the voice-note typed-intent path
            # (self.brain._spoken_command) before the move branch;
            # the harness has no brain — stub the collaborator the
            # test does not exercise.
            rt.brain = SimpleNamespace(_spoken_command=lambda m: "")
            chat = _frame_chat("telegram-bot:999", "telegram-bot")
            msg = _frame_msg(chat, text="rock")
            rt._process_inner(msg)
            sent = [s for s in rt.gateway.sent
                    if "Games are turned off" in s]
            self.assertEqual(len(sent), 1, f"games-off move refusal "
                             f"missing: {rt.gateway.sent!r}")
            self.assertEqual(
                sent[0],
                f"{design_header('games', 'games')}\n{divider()}\n"
                "Games are turned off in this chat — game commands "
                "don't run here. The owner can turn them back on "
                "with /chatmode games-on.")
        finally:
            if old is None:
                os.environ.pop("NOMORALS_CHAT_MODES_PATH", None)
            else:
                os.environ["NOMORALS_CHAT_MODES_PATH"] = old
            tmp.cleanup()

    def test_direct_refusal_sites_are_wired_to_the_frame(self):
        """Each direct-send refusal text reaches gateway.send only
        through a frame_refusal call — so the refusal helper, not
        a plain send, owns it. The games-off text lives in
        chat_modes.py behind a call, so the AST walk cannot resolve
        it here; the games-off behavioral tests above pin it
        instead. The owner-only game denial (:2517) is unreachable
        by construction today (the branch's grant makes
        caller_may_run True for every kind that reaches it) — it
        is wired here so the frame is already there the day the
        grant changes."""
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        tree = ast.parse((root / "nomorals/agents/partner"
                          / "runtime.py").read_text())

        def literals(node):
            return "".join(
                n.value for n in ast.walk(node)
                if isinstance(n, ast.Constant)
                and isinstance(n.value, str))

        # What each assigned name can hold — so the gate site's
        # `refusal` arg resolves
        # through its assignments, not just through literals. A value
        # that is itself a name (``refusal = _PUBLIC_BOT_NOT_AVAILABLE``)
        # resolves one more step, to the module constant.
        assigned = {}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)):
                assigned.setdefault(node.targets[0].id, []).append(
                    node.value)

        def resolve(arg, _depth=0):
            if isinstance(arg, ast.Name) and _depth < 3:
                out = []
                for value in assigned.get(arg.id, []):
                    if isinstance(value, ast.Name):
                        out.extend(resolve(value, _depth + 1))
                    else:
                        out.append(literals(value))
                return out
            return [literals(arg)]

        framed = []
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in ("_frame_refusal", "_frame_notice")
                    and node.args):
                for text in resolve(node.args[0]):
                    framed.append(" ".join(text.split()))
        refusals = (
            "that one's just for the owner — public commands",
            "stacks can't include games",
            "that command arrived while I was away",
            "that one's just for the owner.",
        )
        missing = [r for r in refusals
                   if not any(r in f for f in framed)]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
