"""Gapfix round: the three missing per-item commands + the census tail.

Covers the feat/inline-buttons-wide gapfix (the three recorded gaps
from the contextual round, plus the producer-kind census re-run):

* ``/watcher`` — the per-watcher pause/resume chat command the
  watcher alert buttons were waiting on (pause/resume lived only
  on the ``nm watch`` CLI). Registered, owner-only, routable, and
  the push buttons target the watcher that fired.
* ``/briefing`` — per-briefing open/mark-read for the stored
  morning briefing (no read state existed at all). Opening marks
  read; marking read without opening dismisses it.
* health per-metric open — no new command: the drift push threads
  its headline signal kind and the button opens THAT metric
  through the existing ``/health`` verbs (``ask`` for sleep/hrv/
  activity, ``patterns`` for mood, which has no coach intent).
* the census tail — every producer kind that can reach
  ``Notifier.publish`` now maps (``price_history`` / ``backup`` /
  ``inbox`` / ``delegation`` / ``geofence`` / ``ops`` /
  ``presence_watch`` / ``triage`` / ``trigger`` / ``captcha`` to
  the system family; ``upgrade_proposal`` to the new proposal
  strip; ``commitment`` to the new commitment strip), and the
  scheduler's raw ``"message"`` kind stays unmapped by design (it
  is a literal chat message, not an alert screen). The ``novel``
  push no longer bypasses its own map with ``output_kind="novel"``.
"""
from __future__ import annotations

import tempfile
import unittest
from types import SimpleNamespace
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
from nomorals.social.chat.base import (
    ChatKind,
    ChatMessage,
    ChatRef,
)
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    PUBLIC_COMMANDS,
    caller_may_run,
    parse_control,
)
from nomorals.social.chat.tgbot_buttons import check_callback_data


def _msg(text: str, *, chat_key: str = "telegram:999",
         owner: bool = True) -> ChatMessage:
    platform, _, chat_id = chat_key.partition(":")
    return ChatMessage(
        chat=ChatRef(platform=platform or "telegram",
                     chat_id=chat_id or "999", kind=ChatKind.DM),
        incoming=True, text=text,
        sender="owner" if owner else "stranger",
        sender_id="5478650254" if owner else "999",
        meta={"is_owner": True} if owner else {},
    )


class _RecordingGateway:
    adapters: dict = {}

    def __init__(self) -> None:
        self.sent: list = []

    def status(self) -> dict:
        return {}

    def set_rate_limit(self, *a: Any, **k: Any) -> None:
        pass

    def typing(self, *a: Any, **k: Any) -> None:
        pass

    def send(self, platform: str, chat: Any, text: str,
             **kwargs: Any) -> SimpleNamespace:
        self.sent.append((platform, text))
        return SimpleNamespace(ok=True, error="")


def _datas(keyboard):
    return [cb for row in (keyboard or [])
            for _label, cb in row]


class _RuntimeHarness(unittest.TestCase):
    """A real PartnerRuntime over a temp home, like
    test_artifact_command's harness."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-gapfix-btns-")
        settings = load_settings(overrides={
            "home": self.tmp.name,
            "partner.platforms": "local",
            "chat.local_enabled": "true",
            "partner.owner_chats": "5478650254",
            "partner.owner_sender_ids": "5478650254",
        })
        self.context = build_context(settings, with_executor=False,
                                     with_tools=False)

        class _Router:
            def chat(self, *a: Any, **k: Any) -> Any:
                raise AssertionError("test must not call the model")

        self.context.router = _Router()
        self.runtime = PartnerRuntime(self.context,
                                      gateway=_RecordingGateway())

    def tearDown(self) -> None:
        try:
            self.runtime.stop()
        except Exception:
            pass
        self.context.close()
        self.tmp.cleanup()

    def _run(self, text: str, *, owner: bool = True,
             chat_key: str = "telegram:999") -> str:
        return self.runtime.handle_control(
            text, chat_key, message=_msg(text, chat_key=chat_key,
                                         owner=owner))


class WatcherRegistrationTests(unittest.TestCase):
    def test_registered_everywhere(self) -> None:
        self.assertIn("watcher", CONTROL_COMMANDS)
        self.assertIn("watcher", COMMAND_DETAILS)
        self.assertIn("watcher", LIST_ONELINERS)
        grouped = [c for _, cs in LIST_GROUPS for c in cs]
        self.assertEqual(grouped.count("watcher"), 1)
        self.assertIn("/watcher pause",
                      COMMAND_DETAILS["watcher"]["usage"])
        self.assertIn("/watcher resume",
                      COMMAND_DETAILS["watcher"]["usage"])

    def test_owner_only(self) -> None:
        self.assertNotIn("watcher", PUBLIC_COMMANDS)
        self.assertFalse(caller_may_run("watcher", False))
        self.assertTrue(caller_may_run("watcher", True))

    def test_parse_control(self) -> None:
        cmd = parse_control("/watcher pause wabcdef123456")
        self.assertIsNotNone(cmd)
        assert cmd is not None
        self.assertEqual(cmd.kind, "watcher")
        self.assertEqual(cmd.arg, "pause")
        self.assertEqual(cmd.tail, "pause wabcdef123456")
        self.assertIsNotNone(parse_control("/watcher"))
        self.assertIsNotNone(parse_control("/watcher list"))


class BriefingRegistrationTests(unittest.TestCase):
    def test_registered_everywhere(self) -> None:
        self.assertIn("briefing", CONTROL_COMMANDS)
        self.assertIn("briefing", COMMAND_DETAILS)
        self.assertIn("briefing", LIST_ONELINERS)
        grouped = [c for _, cs in LIST_GROUPS for c in cs]
        self.assertEqual(grouped.count("briefing"), 1)
        self.assertIn("/briefing open",
                      COMMAND_DETAILS["briefing"]["usage"])
        self.assertIn("/briefing read",
                      COMMAND_DETAILS["briefing"]["usage"])

    def test_owner_only(self) -> None:
        self.assertNotIn("briefing", PUBLIC_COMMANDS)
        self.assertFalse(caller_may_run("briefing", False))
        self.assertTrue(caller_may_run("briefing", True))

    def test_parse_control(self) -> None:
        cmd = parse_control("/briefing open 2026-12-10")
        self.assertIsNotNone(cmd)
        assert cmd is not None
        self.assertEqual(cmd.kind, "briefing")
        self.assertEqual(cmd.arg, "open")
        self.assertEqual(cmd.tail, "open 2026-12-10")
        self.assertIsNotNone(parse_control("/briefing"))
        self.assertIsNotNone(parse_control("/briefing list"))


class WatcherCommandTests(_RuntimeHarness):
    def setUp(self) -> None:
        super().setUp()
        from nomorals.agents.watchers import WatcherAgent

        agent = WatcherAgent(self.context)
        res = agent.add("tell me if BTC drops below $60000")
        self.assertTrue(res.get("ok"), res)
        self.watcher = res["watcher"]
        self.wid = self.watcher["id"]

    def test_list_shows_the_watcher(self) -> None:
        out = self._run("/watcher list")
        self.assertIn(self.wid, out)
        self.assertIn("BTC", out)
        out = self._run("/watcher")
        self.assertIn(self.wid, out)

    def test_pause_and_resume_by_id(self) -> None:
        out = self._run(f"/watcher pause {self.wid}")
        self.assertIn("paused", out)
        self.assertIn(self.wid, out)
        from nomorals.agents.watchers import WatcherAgent

        self.assertEqual(
            WatcherAgent(self.context).list()[0]["state"], "paused")
        out = self._run(f"/watcher resume {self.wid}")
        self.assertIn("resumed", out)
        self.assertEqual(
            WatcherAgent(self.context).list()[0]["state"], "active")

    def test_pause_by_name(self) -> None:
        out = self._run(f"/watcher pause {self.watcher['name']}")
        self.assertIn("paused", out)

    def test_unknown_ref_is_honest(self) -> None:
        out = self._run("/watcher pause no-such-watcher")
        self.assertIn("no watcher matching", out)
        self.assertIn("/watcher list", out)

    def test_missing_ref_is_usage(self) -> None:
        out = self._run("/watcher pause")
        self.assertIn("usage", out)

    def test_unknown_verb_is_usage(self) -> None:
        out = self._run("/watcher frobnicate")
        self.assertIn("usage", out)

    def test_history(self) -> None:
        out = self._run(f"/watcher history {self.wid}")
        # No checks yet: the honest empty-history reply, not a
        # fabricated history block.
        self.assertIn("no checks recorded yet", out)
        out = self._run("/watcher history no-such-watcher")
        self.assertIn("no watcher matching", out)

    def test_non_owner_is_refused(self) -> None:
        out = self._run("/watcher list", owner=False)
        self.assertEqual(out, "that one's just for the owner.")

    def test_empty_list_is_honest(self) -> None:
        from nomorals.agents.watchers import WatcherAgent

        WatcherAgent(self.context).remove(self.wid)
        out = self._run("/watcher list")
        self.assertIn("no watchers", out)


class BriefingCommandTests(_RuntimeHarness):
    def setUp(self) -> None:
        super().setUp()
        from nomorals.agents import morning_briefing as mb

        self.mb = mb
        self.b1 = mb.Briefing(
            id="briefing_01TESTAAAAAAAABBBBBBBBCCCC",
            date="2026-12-10",
            sections=[mb.BriefingSection(
                name="news", title="News", priority=10,
                lines=["• story one", "• story two"])],
            generated_at=1_700_000_000.0, generation_ms=12.0)
        self.b2 = mb.Briefing(
            id="briefing_01TESTAAAAAAAABBBBBBBBDDDD",
            date="2026-12-09",
            sections=[mb.BriefingSection(
                name="news", title="News", priority=10,
                lines=["• yesterday's story"])],
            generated_at=1_699_900_000.0, generation_ms=11.0)
        mb.store_briefing(self.context, self.b1)
        mb.store_briefing(self.context, self.b2)

    def test_bare_briefing_opens_today(self) -> None:
        out = self._run("/briefing")
        self.assertIn("Morning briefing — 2026-12-10", out)
        self.assertIn("story one", out)
        self.assertTrue(self.mb.is_briefing_read(
            self.context, self.b1.id))

    def test_open_by_date(self) -> None:
        out = self._run("/briefing open 2026-12-09")
        self.assertIn("Morning briefing — 2026-12-09", out)
        self.assertIn("yesterday's story", out)

    def test_open_by_id(self) -> None:
        out = self._run(f"/briefing open {self.b2.id}")
        self.assertIn("Morning briefing — 2026-12-09", out)

    def test_bare_date_opens(self) -> None:
        out = self._run("/briefing 2026-12-09")
        self.assertIn("yesterday's story", out)

    def test_read_marks_without_opening(self) -> None:
        out = self._run("/briefing read 2026-12-09")
        self.assertIn("marked read", out)
        self.assertIn("2026-12-09", out)
        self.assertTrue(self.mb.is_briefing_read(
            self.context, self.b2.id))
        self.assertFalse(self.mb.is_briefing_read(
            self.context, self.b1.id))

    def test_list_shows_read_marks(self) -> None:
        self._run("/briefing read 2026-12-09")
        out = self._run("/briefing list")
        self.assertIn("2026-12-10", out)
        self.assertIn("2026-12-09", out)
        self.assertIn("✓ read", out)
        self.assertIn("unread", out)

    def test_unknown_ref_is_honest(self) -> None:
        out = self._run("/briefing open 2026-01-01")
        self.assertIn("no stored briefing matching", out)
        self.assertIn("/briefing list", out)

    def test_missing_ref_is_usage(self) -> None:
        out = self._run("/briefing open")
        self.assertIn("usage", out)

    def test_unknown_verb_is_usage(self) -> None:
        out = self._run("/briefing frobnicate")
        self.assertIn("usage", out)

    def test_non_owner_is_refused(self) -> None:
        out = self._run("/briefing list", owner=False)
        self.assertEqual(out, "that one's just for the owner.")

    def test_empty_store_is_honest(self) -> None:
        self.context.db.execute("DELETE FROM briefings")
        out = self._run("/briefing")
        self.assertIn("no briefing stored yet", out)


class PushButtonTests(unittest.TestCase):
    def test_watcher_push_pauses_that_watcher(self) -> None:
        kb = adaptive_buttons_for(
            output_kind="watcher",
            payload={"watcher_id": "wabcdef123456",
                     "watcher_name": "price-watch",
                     "severity": "urgent"})
        datas = _datas(kb)
        self.assertIn("watcher pause wabcdef123456", datas)
        self.assertIn("recall price-watch", datas)
        self.assertIn("menu", datas)
        check_callback_data("watcher pause wabcdef123456")

    def test_watcher_paused_notice_resumes_it(self) -> None:
        kb = adaptive_buttons_for(
            output_kind="watcher",
            payload={"watcher_id": "wabcdef123456",
                     "watcher_name": "price-watch",
                     "notice": "paused"})
        datas = _datas(kb)
        self.assertIn("watcher resume wabcdef123456", datas)
        self.assertNotIn("watcher pause wabcdef123456", datas)

    def test_watcher_without_id_keeps_family_strip(self) -> None:
        kb = adaptive_buttons_for(output_kind="watcher", payload={})
        self.assertIn("status", _datas(kb))
        self.assertIn("schedule list", _datas(kb))

    def test_briefing_push_opens_and_marks_that_briefing(self) -> None:
        kb = adaptive_buttons_for(
            output_kind="briefing",
            payload={"briefing_id": "briefing_01TEST",
                     "date": "2026-12-10"})
        datas = _datas(kb)
        self.assertIn("briefing open 2026-12-10", datas)
        self.assertIn("briefing read 2026-12-10", datas)
        self.assertIn("menu", datas)
        check_callback_data("briefing read 2026-12-10")

    def test_briefing_without_ref_keeps_family_strip(self) -> None:
        kb = adaptive_buttons_for(output_kind="briefing", payload={})
        datas = _datas(kb)
        self.assertIn("news", datas)
        self.assertIn("digest", datas)

    def test_health_push_opens_that_metric(self) -> None:
        cases = {
            "sleep_debt": "health ask sleep",
            "sleep_decline": "health ask sleep",
            "chronic_sleep_debt": "health ask sleep",
            "hrv_decline": "health ask hrv",
            "activity_drop": "health ask activity",
            "mood_drop": "health patterns",
            "chronic_mood_slide": "health patterns",
        }
        for metric, expected in cases.items():
            with self.subTest(metric=metric):
                kb = adaptive_buttons_for(
                    output_kind="health", payload={"metric": metric})
                datas = _datas(kb)
                self.assertIn(expected, datas)
                self.assertIn("health", datas)
                self.assertIn("health readiness", datas)
                self.assertIn("menu", datas)
                check_callback_data(expected)

    def test_health_without_metric_keeps_family_strip(self) -> None:
        kb = adaptive_buttons_for(output_kind="health", payload={})
        datas = _datas(kb)
        self.assertEqual(sorted(datas),
                         ["health", "health readiness", "menu"])

    def test_proposal_push_decides_that_proposal(self) -> None:
        pid = "upg_01JFXABCDEF1234567890ABCD"
        kb = adaptive_buttons_for(
            output_kind="proposal",
            payload={"proposal_id": pid, "decided": False})
        datas = _datas(kb)
        self.assertIn(f"proposals show {pid}", datas)
        self.assertIn(f"approve {pid}", datas)
        self.assertIn(f"deny {pid}", datas)
        self.assertIn("menu", datas)
        for cb in datas:
            check_callback_data(cb)
        decided = adaptive_buttons_for(
            output_kind="proposal",
            payload={"proposal_id": pid, "decided": True})
        decided_datas = _datas(decided)
        self.assertIn(f"proposals show {pid}", decided_datas)
        self.assertNotIn(f"approve {pid}", decided_datas)
        self.assertNotIn(f"deny {pid}", decided_datas)
        bare = adaptive_buttons_for(output_kind="proposal", payload={})
        self.assertIn("proposals", _datas(bare))

    def test_commitment_push_opens_the_due_list(self) -> None:
        kb = adaptive_buttons_for(output_kind="commitment", payload={})
        datas = _datas(kb)
        self.assertIn("commitments due", datas)
        self.assertIn("status", datas)
        self.assertIn("menu", datas)

    def test_every_new_button_callback_is_routable(self) -> None:
        routable = set(CONTROL_COMMANDS) | {"remember", "searchdeep"}
        cases = [
            ("watcher", {"watcher_id": "wabcdef123456",
                         "watcher_name": "price-watch"}),
            ("briefing", {"date": "2026-12-10"}),
            ("health", {"metric": "sleep_debt"}),
            ("proposal", {"proposal_id": "upg_01JFXABCDEF1234567890ABCD",
                          "decided": False}),
            ("commitment", {}),
        ]
        for kind, payload in cases:
            kb = adaptive_buttons_for(output_kind=kind, payload=payload)
            self.assertIsNotNone(kb, f"{kind} earned no keyboard")
            for label, cb in [(l, c) for row in kb for l, c in row]:
                self.assertTrue(label.strip())
                self.assertIn(cb.split()[0], routable,
                              f"{kind}: {cb!r} is not routable")
                check_callback_data(cb)


class DriftThreadingTests(unittest.TestCase):
    def test_drift_tick_threads_the_headline_metric(self) -> None:
        from nomorals.health.drift import (
            DriftReport,
            DriftSignal,
            IllnessWatch,
            run_health_drift_tick_once,
        )

        published: list[dict] = []

        class _Notifier:
            def publish(self, kind, title="", body="", **kw):
                published.append({"kind": kind, "title": title,
                                  "body": body, **kw})
                return {"delivered": True}

        class _Monitor:
            def check(self, now=None):
                return DriftReport(
                    severity="act",
                    signals=[DriftSignal(
                        "sleep_debt",
                        "your last 3 nights averaged 5.8h sleep "
                        "(target 7–9h)", value=5.8)])

            def illness_watch_check(self, now=None):
                return IllnessWatch(active=False)

            def maybe_notify(self, report, send, now=None):
                send(report.format())
                return True

            def escalation_note(self, now=None):
                return ""

        out = run_health_drift_tick_once(
            monitor=_Monitor(), notifier=_Notifier())
        self.assertTrue(out["ok"])
        self.assertEqual(len(published), 1)
        push = published[0]
        self.assertEqual(push["kind"], "health-drift")
        self.assertEqual(push["output_kind"], "health")
        self.assertEqual(push["output_meta"]["metric"], "sleep_debt")
        self.assertEqual(push["output_meta"]["kinds"], ["sleep_debt"])

    def test_derive_push_meta_from_drift_body(self) -> None:
        from nomorals.agents.notifier import _derive_push_meta

        body = ("🟠 worth acting on: the trend isn't great\n"
                "• mood has averaged 2.1/5 over the last 3 days")
        self.assertEqual(
            _derive_push_meta("health-drift", "health", "Health drift",
                              body),
            {"metric": "mood_drop"})
        body = ("🔶 heads-up: I'm seeing some drift\n"
                "• your recovery signal (HRV) is running about "
                "20% below baseline")
        self.assertEqual(
            _derive_push_meta("health-drift", "health", "Health drift",
                              body),
            {"metric": "hrv_decline"})


class NotifierDeliverTests(unittest.TestCase):
    def _deliver(self, kind, title, body, **kw):
        from nomorals.agents.notifier import Notifier

        sent: list[dict] = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, buttons=None, **kw2):
                sent.append({"platform": platform, "text": text,
                             "buttons": buttons})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        n._deliver(kind, title, body, **kw)
        return sent

    def test_watcher_push_end_to_end(self) -> None:
        sent = self._deliver(
            "watcher", "👁 BTC dropped below $60000", "BTC is now 59,000",
            output_kind="watcher",
            output_meta={"watcher_id": "wabcdef123456",
                         "watcher_name": "price-watch",
                         "severity": "urgent"})
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("watcher pause wabcdef123456", datas)
        self.assertIn("menu", datas)

    def test_briefing_push_end_to_end(self) -> None:
        sent = self._deliver(
            "briefing", "☀️ morning briefing — 2026-12-10",
            "news lines here",
            output_kind="briefing",
            output_meta={"briefing_id": "briefing_01TEST",
                         "date": "2026-12-10"})
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("briefing open 2026-12-10", datas)
        self.assertIn("briefing read 2026-12-10", datas)

    def test_health_drift_push_derives_its_metric(self) -> None:
        sent = self._deliver(
            "health-drift", "Health drift",
            "🟠 worth acting on: the trend isn't great\n"
            "• your last 3 nights averaged 5.8h sleep (target 7–9h)")
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("health ask sleep", datas)
        self.assertIn("menu", datas)

    def test_upgrade_proposal_push_end_to_end(self) -> None:
        pid = "upg_01JFXABCDEF1234567890ABCD"
        sent = self._deliver(
            "upgrade_proposal", f"new upgrade proposal: faster arena",
            "rationale here",
            output_kind="proposal",
            output_meta={"proposal_id": pid, "decided": False})
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn(f"proposals show {pid}", datas)
        self.assertIn(f"approve {pid}", datas)
        self.assertIn("menu", datas)

    def test_novel_push_earns_media_buttons(self) -> None:
        sent = self._deliver(
            "novel", "📚 my-vampire-system", "chapter text",
            output_kind="media",
            output_meta={"slug": "my-vampire-system",
                         "title": "my-vampire-system"})
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("novel read my-vampire-system", datas)
        self.assertIn("novel continue my-vampire-system", datas)

    def test_census_tail_kinds_earn_the_system_strip(self) -> None:
        for kind in ("price_history", "backup", "inbox", "delegation",
                     "geofence", "ops", "presence_watch", "triage",
                     "trigger", "captcha"):
            with self.subTest(kind=kind):
                sent = self._deliver(kind, f"{kind} event", "body text")
                self.assertEqual(len(sent), 1, kind)
                datas = _datas(sent[0]["buttons"])
                self.assertIn("status", datas, kind)
                self.assertIn("menu", datas, kind)

    def test_commitment_push_end_to_end(self) -> None:
        sent = self._deliver(
            "commitment", "Commitment due: call Ada", "reminder text")
        self.assertEqual(len(sent), 1)
        datas = _datas(sent[0]["buttons"])
        self.assertIn("commitments due", datas)
        self.assertIn("menu", datas)


class CensusTests(unittest.TestCase):
    def test_every_producer_kind_maps(self) -> None:
        from nomorals.agents.notifier import _KIND_OUTPUT_KINDS

        for producer in (
                "price_history", "backup", "inbox", "delegation",
                "geofence", "ops", "presence_watch", "triage",
                "trigger", "captcha", "commitment",
                "upgrade_proposal"):
            with self.subTest(producer=producer):
                self.assertIn(producer, _KIND_OUTPUT_KINDS)
                kind = _KIND_OUTPUT_KINDS[producer]
                kb = adaptive_buttons_for(output_kind=kind, payload={})
                self.assertIsNotNone(
                    kb, f"{producer} (kind {kind}) earned no keyboard")
                self.assertIn("menu", _datas(kb))

    def test_message_kind_stays_unmapped_by_design(self) -> None:
        # The scheduler's raw "message" kind is a literal chat
        # message the owner scheduled (scheduler._run_message) —
        # not an alert screen — so it earns no strip, by design.
        from nomorals.agents.notifier import _KIND_OUTPUT_KINDS

        self.assertNotIn("message", _KIND_OUTPUT_KINDS)


if __name__ == "__main__":
    unittest.main()
