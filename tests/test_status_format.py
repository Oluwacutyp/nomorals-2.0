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
    digits as design_digits,
)
from nomorals.social.chat.design import (
    header as design_header,
)
from nomorals.social.chat.design import (
    number as design_number,
)
from nomorals.social.chat.design import (
    section as design_section,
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

        self.assertIn(design_number(6), out)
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
        # double-struck header, monospace sections, double-struck digits
        self.assertIn(design_header("Devon — status"), out)
        self.assertIn(design_section("State"), out)
        self.assertIn(design_section("Traffic"), out)
        self.assertIn(design_number(28), out)
        self.assertIn(design_number(6), out)  # the failures total
        # the facts survive, styled digits and all
        self.assertIn(design_digits(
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
        self.assertIn(design_header("Devon — status"), text)
        self.assertIn(design_number(28), text)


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
            self.assertIn(design_header("Devon — status"), text)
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
        # buttons wear their tone (owner, 2026-12-06): 🟡 warning
        # for the errors drill-in, 🔵 info for status/providers
        self.assertIn(("🟡 All errors", "status errors"), flat)
        # the existing cross-links keep working
        self.assertIn(("🔵 ⚡ Power status", "power status"), flat)
        self.assertIn(("🔵 📊 Providers", "providers"), flat)

    def test_healthy_card_earns_no_all_errors_button(self):
        out = _status_out(_status_instance())
        flat = self._flat(personal_buttons_for(out, "/status"))
        self.assertNotIn(("🟡 All errors", "status errors"), flat)
        self.assertIn(("🔵 ⚡ Power status", "power status"), flat)

    def test_detail_view_earns_paging_plus_back(self):
        for i in range(6):
            record_failure(f"runtime.site{i}", ValueError(f"fault {i}"))
        detail = _status_instance()._control_status("errors 2")
        flat = self._flat(
            personal_buttons_for(detail, "/status errors 2"))
        self.assertIn(("🟡 ⬅️ Previous", "status errors 1"), flat)
        self.assertIn(("🔵 📊 Status", "status"), flat)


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
        from nomorals.social.chat.design import header as design_header
        from nomorals.social.chat.design import liveness_mark
        from nomorals.social.chat.design import name as design_name
        from nomorals.social.chat.design import plain as design_plain

        reply = self._platforms_reply()
        # double-struck header, liveness marks, script names
        self.assertIn(design_header("Platforms"), reply)
        self.assertIn(liveness_mark(True), reply)
        self.assertIn(liveness_mark(False), reply)
        self.assertIn(design_name("whatsapp"), reply)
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


class ButtonToneTests(unittest.TestCase):
    """Colored inline buttons (owner, 2026-12-06): no platform
    carries a native button color (Telegram/WhatsApp: label +
    callback only; the Discord adapter drops buttons entirely),
    so color rides as the leading tone marker — 🟢 go, 🔴 stop,
    🔵 info, 🟡 warning, ⚪ neutral — derived from the callback's
    action verb through the shared builders, never hand-picked
    per button."""

    def test_tone_comes_from_the_action_verb(self):
        from nomorals.social.chat.design import button_tone, tone_label

        self.assertEqual(button_tone("power status"), "🔵")
        self.assertEqual(button_tone("power off"), "🔴")
        self.assertEqual(button_tone("status errors"), "🟡")
        self.assertEqual(button_tone("status errors 2"), "🟡")
        self.assertEqual(button_tone("game join"), "🟢")
        self.assertEqual(button_tone("game quit"), "🔴")
        self.assertEqual(button_tone("play pause"), "🟡")
        self.assertEqual(button_tone("research approve latest"), "🟢")
        self.assertEqual(button_tone("checkpoints"), "⚪")
        # the ACTION verb wins over the command noun: "quit
        # confirm" confirms (go), it does not quit (stop)
        self.assertEqual(button_tone("quit confirm"), "🟢")
        self.assertEqual(button_tone("quit cancel"), "🔴")
        self.assertEqual(tone_label("✅ Confirm", "quit confirm"),
                         "🟢 Confirm")

    def test_tone_label_is_idempotent_and_swaps_equivalents(self):
        from nomorals.social.chat.design import tone_label

        self.assertEqual(tone_label("Power status", "power status"),
                         "🔵 Power status")
        # a domain icon stays, the tone leads
        self.assertEqual(tone_label("⚡ Power status", "power status"),
                         "🔵 ⚡ Power status")
        # a tone-equivalent emoji is swapped for its circle
        self.assertEqual(tone_label("⚠️ All errors", "status errors"),
                         "🟡 All errors")
        self.assertEqual(tone_label("✅ Approve", "approve"), "🟢 Approve")
        self.assertEqual(tone_label("❌ Cancel", "cancel"), "🔴 Cancel")
        # already toned — second pass changes nothing
        self.assertEqual(tone_label("🔵 Power status", "power status"),
                         "🔵 Power status")

    def test_personal_buttons_all_wear_a_tone(self):
        from nomorals.social.chat.design import tone_label

        _seed_ledger()
        out = _status_out(_status_instance())
        kb = personal_buttons_for(out, "/status")
        assert kb is not None
        for row in kb:
            for label, data in row:
                self.assertTrue(
                    label.startswith(("🟢", "🔴", "🔵", "🟡", "⚪")),
                    f"untoned button: {label!r} ({data})")
                # the tone matches the verb, not the old icon
                self.assertEqual(label, tone_label(label, data))

    def test_game_and_text_buttons_wear_a_tone(self):
        from nomorals.social.chat.adaptive_buttons import _btn
        from nomorals.social.chat.tgbot_buttons import buttons_for_text

        btn = _btn("⚔️ Attack", "game attack")
        assert btn is not None
        self.assertTrue(btn[0].startswith("🔴"))
        btn = _btn("🎮 Join", "game join")
        assert btn is not None
        self.assertTrue(btn[0].startswith("🟢"))
        # the shared text patterns tone their rows too
        kb = buttons_for_text("🎵 “Lagos Nights”\nby Someone")
        assert kb is not None
        labels = [label for row in kb for label, _ in row]
        self.assertTrue(all(
            label.startswith(("🟢", "🔴", "🔵", "🟡", "⚪"))
            for label in labels), labels)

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
    ~/workspace/devon-status-format-verify/INVENTORY.md."""

    PRODUCER_VERDICTS = {
        # designed surfaces rendered + asserted below
        "nomorals/agents/partner/runtime.py": "designed-surface",
        "nomorals/agents/partner/runtime_meta.py": "designed-surface",
        "nomorals/social/chat/control.py": "designed-surface",
        # import design somewhere; replies not all verified
        "nomorals/agents/partner/runtime_games.py": "spot-check",
        "nomorals/agents/partner/runtime_group.py": "spot-check",
        # the backlog — recorded, not yet designed
        "nomorals/agents/group_rhythm.py": "plain-known",
        "nomorals/agents/partner/runtime_anime.py": "plain-known",
        "nomorals/agents/partner/runtime_build.py": "plain-known",
        "nomorals/agents/partner/runtime_camwall.py": "plain-known",
        "nomorals/agents/partner/runtime_chatops.py": "plain-known",
        "nomorals/agents/partner/runtime_env.py": "plain-known",
        "nomorals/agents/partner/runtime_expression.py": "plain-known",
        "nomorals/agents/partner/runtime_fonts.py": "plain-known",
        "nomorals/agents/partner/runtime_fun.py": "plain-known",
        "nomorals/agents/partner/runtime_grill.py": "plain-known",
        "nomorals/agents/partner/runtime_intel.py": "plain-known",
        "nomorals/agents/partner/runtime_live.py": "plain-known",
        "nomorals/agents/partner/runtime_makers.py": "plain-known",
        "nomorals/agents/partner/runtime_media.py": "plain-known",
        "nomorals/agents/partner/runtime_memory.py": "plain-known",
        "nomorals/agents/partner/runtime_mission.py": "plain-known",
        "nomorals/agents/partner/runtime_mocap.py": "plain-known",
        "nomorals/agents/partner/runtime_mock_screens.py": "plain-known",
        "nomorals/agents/partner/runtime_plan.py": "plain-known",
        "nomorals/agents/partner/runtime_provision.py": "plain-known",
        "nomorals/agents/partner/runtime_reach.py": "plain-known",
        "nomorals/agents/partner/runtime_robot.py": "plain-known",
        "nomorals/agents/partner/runtime_schedule.py": "plain-known",
        "nomorals/agents/partner/runtime_search.py": "plain-known",
        "nomorals/agents/partner/runtime_smarthome.py": "plain-known",
        "nomorals/agents/partner/runtime_system.py": "plain-known",
        "nomorals/agents/partner/runtime_voice.py": "plain-known",
        "nomorals/agents/partner/runtime_wisdom.py": "plain-known",
        "nomorals/agents/partner/runtime_workflow.py": "plain-known",
        "nomorals/anime/present.py": "plain-known",
        "nomorals/games/table.py": "plain-known",
        "nomorals/goals/surface.py": "plain-known",
        "nomorals/security/cards.py": "plain-known",
        "nomorals/social/chat/group_surface.py": "plain-known",
        "nomorals/social/chat/living_cards.py": "plain-known",
        "nomorals/social/chat/packs.py": "plain-known",
        "nomorals/social/chat/typography.py": "plain-known",
    }

    def test_audited_surfaces_wear_the_design(self):
        from nomorals.social.chat.control import list_catalog
        from nomorals.social.chat.design import divider as design_divider
        from nomorals.social.chat.design import header as design_header
        from nomorals.social.chat.design import liveness_mark

        clear_failures()
        try:
            _seed_ledger()
            status = _status_out(_status_instance())
            self.assertIn(design_header("Devon — status"), status)
            # the house divider rule between the sections, and the
            # mood mark on the mood line
            self.assertIn(design_divider(), status)
            self.assertIn("😌 calm", status)
            detail = _status_instance()._control_status("errors")
            self.assertIn(design_header("Partner failures"), detail)
            self.assertIn(design_divider(), detail)
            platforms = PlatformsViewTests()._platforms_reply()
            self.assertIn(design_header("Platforms"), platforms)
            self.assertIn(liveness_mark(True), platforms)
            self.assertIn(design_divider(), platforms)
            catalog = list_catalog()
            self.assertIn(design_header("Devon — commands"), catalog)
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
                text = path.read_text(encoding="utf-8",
                                      errors="replace")
            except OSError:
                continue
            if _re.search(r"\bCard\(", text):
                producers.add(str(path.relative_to(root)))
        missing = sorted(producers - set(self.PRODUCER_VERDICTS))
        self.assertEqual(
            missing, [],
            "producer modules with no format verdict — record one "
            "in PRODUCER_VERDICTS (and INVENTORY.md) before shipping")


if __name__ == "__main__":
    unittest.main()
