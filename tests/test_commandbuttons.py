"""Buttons on command outputs + hub surface + in-place progress
(gapfix144 commandbuttons, 2026-11-25).

Every test here FAILS on pristine bab23991 and PASSES with the fix —
except the guards, which pin behaviour that must NOT change
(WhatsApp hub still session-declared; an unknown platform still
gets the plain string; a one-shot answer stays session-less).

Coverage:
* toolhub: _hub_wrap declares session="hub" on Bot API surfaces
  (the ae8b3ddb regression — telegram-bot got a plain string).
* /competitor: competitor_buttons() rows for every verb, payloads
  inside the 47-byte budget, per-account sibling buttons, and
  progress milestones on the long verbs.
* /workspace: the hub render (buttons from live status, never
  hardcoded names), actions edit the same message, scale posts
  live progress that the final render replaces in place.
* command progress: the FUNNEL posts nothing where the
  surface cannot edit, posts one working message for every
  slow command (opt-out kinds excepted), and replaces it in
  place with the final render — no per-command wiring.
* the session batch: the 17 remainder sites declare their flow
  session (riddle / proposals / game / arena / cleanup / mine /
  rob / hit / sabotage / exchange / approve / rent / research).
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.marketing.competitor import (
    CompetitorStore,
    Post,
    control_competitor,
)
from nomorals.social.chat.base import ChatKind, SendResult
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.social.chat.hub import keyboard_for_screen
from nomorals.social.chat.tgbot_buttons import (
    ActionableMessage,
    check_callback_data,
)
from nomorals.storage.db import Database

GROUP_KEY = "telegram-bot:-1001"
DM_KEY = "telegram-bot:1"


# ── fakes (same shape as the explorebuttons lane's harness) ────────


class _FakeAdapter:
    def __init__(self, fail: bool = False):
        self.edits: list = []
        self.fail = fail

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode=""):
        self.edits.append((message_id, text, buttons))
        if self.fail:
            return None  # the bot adapter's failure shape
        return {"ok": True}


class _FakeGateway:
    def __init__(self, adapter, platform="telegram-bot"):
        self.adapters = {platform: adapter}
        self.sent: list = []

    def send(self, platform, chat, text, **kw):
        self.sent.append(text)
        return SendResult(ok=True, platform=platform, message_id="777")


def _live_runtime(adapter=None, platform="telegram-bot"):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(workspace_dir=".",
                                 typing_in_groups=False))
    rt.settings = SimpleNamespace(
        partner=SimpleNamespace(typing_in_groups=False))
    rt._typing_enabled = lambda chat: False
    rt._owner_chats = {DM_KEY}
    rt.gateway = _FakeGateway(adapter or _FakeAdapter(), platform)
    return rt


def _chat(key=DM_KEY, platform="telegram-bot", kind=ChatKind.DM):
    return SimpleNamespace(key=key, platform=platform, kind=kind)


def _msg(chat, text="/x", sender="u1", message_id="10", **kw):
    return SimpleNamespace(chat=chat, text=text, sender_id=sender,
                          sender=sender, message_id=message_id,
                          meta=kw.get("meta") or {},
                          reply_to=kw.get("reply_to") or "")


def _group_surface(tmp_path: Path) -> GroupSurface:
    store = GroupStore(tmp_path / "groups.json").load()
    return GroupSurface(store)


def _group_runtime(tmp_path: Path, adapter=None):
    """A runtime whose group surface is a real tmp surface, so the
    economy gates pass on a bot-platform group key."""
    rt = _live_runtime(adapter)
    rt._group_surface_obj = _group_surface(tmp_path)
    return rt


def _group_msg(sender="u1"):
    return _msg(_chat(GROUP_KEY, "telegram-bot", ChatKind.GROUP),
                "/mine", sender=sender)


def _posts():
    base = time.time()
    return [Post(
        platform="instagram", account="rival", post_id=f"p{i}",
        text=("lagos rent prices are rising fast, affordable flats "
              "in yaba " if i < 5 else
              "new video tour of lekki apartments, watch now "),
        format="video" if i % 2 == 0 else "image",
        posted_at=base - (8 - i) * 86400,
        likes=100 + i * 20, comments=10 + i * 2, shares=5 + i)
        for i in range(8)]


def _store():
    return CompetitorStore(db_path=tempfile.mktemp(suffix=".db"))


class _FakeVcpu:
    def __init__(self, name, status="idle", kind="balanced"):
        self.name = name
        self.status = status
        self.kind = kind
        self.paused = status == "paused"

    def pause(self):
        self.status = "paused"

    def resume(self):
        self.status = "idle"


class _FakeWorkspace:
    """A workspace organ with the verbs _control_workspace uses,
    over invented names (vcpu7/vcpu9 — never the real farm's)."""

    def __init__(self):
        self._vcpus = [_FakeVcpu("vcpu7", "paused"),
                       _FakeVcpu("vcpu9", "idle", "cpu")]
        self.scaled_to = None

    def status(self):
        return {
            "profile": {"kind": "vps", "detail": "test"},
            "vcpus": len(self._vcpus),
            "kinds": {"balanced": 1, "cpu": 1},
            "min_vcpus": 2,
            "target_vcpus": 4,
            "max_vcpus": 8,
            "fleet_busy": 0.0,
            "fleet_pressure": 0.0,
            "queued_total": 0,
            "autoscale": True,
            "last_scale": "",
            "scale_history": [],
            "stats": {"scaled_up": 0, "scaled_down": 0,
                      "dispatched": 0, "dispatch_errors": 0},
            "details": [{"id": v.name, "status": v.status,
                         "kind": v.kind, "load": 0.0, "queue": 0,
                         "stats": {"tasks_run": 0}}
                        for v in self._vcpus],
        }

    def summary_line(self):
        return "workspace: 2 vcpu(s) [1Idle 1Paused] busy 0%"

    def vcpus(self):
        return list(self._vcpus)

    def get(self, name):
        for v in self._vcpus:
            if v.name == name:
                return v
        return None

    def scale_to(self, n, **kw):
        self.scaled_to = n
        return n

    def scale_up(self, n=1, **kw):
        return len(self._vcpus) + n

    def scale_down(self, n=1, **kw):
        return None

    def add_vcpu(self, **kw):
        v = _FakeVcpu(f"vcpu{10 + len(self._vcpus)}",
                      kind=kw.get("kind", "balanced"))
        self._vcpus.append(v)
        return v

    def remove_vcpu(self, name, **kw):
        before = len(self._vcpus)
        self._vcpus = [v for v in self._vcpus if v.name != name]
        return len(self._vcpus) < before


class _SlowWorkspace(_FakeWorkspace):
    """A farm whose scale takes a while — the funnel's timer
    fires mid-command, so the working message posts."""

    def scale_to(self, n, **kw):
        time.sleep(0.3)
        return super().scale_to(n, **kw)


class HubWrapTests(unittest.TestCase):
    def _rt(self):
        return PartnerRuntime.__new__(PartnerRuntime)

    def test_hub_declared_on_telegram_bot(self):
        """Bot API surfaces get the authored session render —
        the defect itself (pristine returns a plain string)."""
        rt = self._rt()
        out = rt._hub_wrap("telegram-bot:1", "hub text", "hub")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "hub")
        self.assertTrue(out.session_edit)
        self.assertEqual(out.buttons, keyboard_for_screen("hub"))

    def test_hub_declared_on_telegram_personal(self):
        rt = self._rt()
        out = rt._hub_wrap("telegram-personal:1", "hub text", "hub")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "hub")
        self.assertTrue(out.session_edit)

    def test_hub_still_declared_on_whatsapp(self):
        """Guard: the surfaces the 2026-11-06 repair covered."""
        rt = self._rt()
        out = rt._hub_wrap("whatsapp:1", "hub text", "hub")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "hub")

    def test_hub_plain_string_off_platform(self):
        """Guard: a surface with no authored-keyboard path keeps
        the plain string (the derivation path owns its buttons)."""
        rt = self._rt()
        out = rt._hub_wrap("sms:1", "hub text", "hub")
        self.assertIsInstance(out, str)


# ── 2. /competitor buttons ──────────────────────────────────────────


def _competitor_buttons(tail):
    from nomorals.marketing.competitor import competitor_buttons

    return competitor_buttons(tail)


def _all_payloads(rows):
    return [data for row in rows for _, data in row]


class CompetitorButtonTests(unittest.TestCase):
    VERBS = ("track", "report", "insights", "top", "hashtags",
             "besttime", "gaps", "digest", "failures", "list",
             "untrack", "vs")

    def test_usage_carries_every_subcommand(self):
        rows = _competitor_buttons("")
        payloads = _all_payloads(rows)
        for verb in self.VERBS:
            self.assertIn(f"competitor {verb}", payloads)
        self.assertIn("workspace", payloads)

    def test_usage_payloads_fit_the_budget(self):
        for row in _competitor_buttons(""):
            for _, data in row:
                check_callback_data(data)  # raises past 47 bytes

    def test_bare_verb_asks_instead_of_guessing(self):
        """A tap on Track with no account returns the organ's ask
        text — the button is the bare verb, never an invented
        account."""
        rows = _competitor_buttons("track")
        self.assertIn("competitor track", _all_payloads(rows))
        out = control_competitor("track", store=_store())
        self.assertIn("track who", out)

    def test_per_account_sibling_buttons(self):
        rows = _competitor_buttons("report rival")
        payloads = _all_payloads(rows)
        for verb in ("report", "insights", "top", "hashtags",
                     "besttime", "gaps"):
            self.assertIn(f"competitor {verb} rival", payloads)
        for data in payloads:
            check_callback_data(data)

    def test_vs_buttons_name_both_brands(self):
        rows = _competitor_buttons("vs rival mybrand")
        payloads = _all_payloads(rows)
        self.assertIn("competitor vs rival mybrand", payloads)
        self.assertIn("competitor report rival", payloads)

    def test_long_handle_drops_only_its_own_buttons(self):
        """A 30-char handle overflows the budget for per-account
        buttons — those drop, the nav buttons stay, the text
        still names the account."""
        rows = _competitor_buttons("report " + "x" * 30)
        payloads = _all_payloads(rows)
        self.assertNotIn("competitor report " + "x" * 30, payloads)
        self.assertIn("competitor", payloads)


class CompetitorProgressTests(unittest.TestCase):
    def test_long_verbs_report_real_milestones(self):
        seen: list = []
        s = _store()
        out = control_competitor(
            "report rival", store=s,
            scrape_fn=lambda a, p: _posts(),
            progress=seen.append)
        self.assertIn("competitor intel", out)
        self.assertTrue(seen, "no progress milestone was reported")
        self.assertTrue(all(isinstance(x, str) and x for x in seen))

    def test_progress_is_optional(self):
        """Guard: the organ works exactly as before with no
        progress callback."""
        s = _store()
        out = control_competitor("report rival", store=s,
                                 scrape_fn=lambda a, p: _posts())
        self.assertIn("competitor intel", out)

    def test_short_verbs_report_no_milestones(self):
        seen: list = []
        s = _store()
        control_competitor("track rival", store=s, progress=seen.append)
        self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()


# ── 3. /workspace hub + in-place progress ───────────────────────────


def _workspace_hub_buttons(st):
    from nomorals.agents.partner.runtime_system import (
        workspace_hub_buttons,
    )

    return workspace_hub_buttons(st)


class WorkspaceHubTests(unittest.TestCase):
    def _rt(self, adapter=None):
        rt = _live_runtime(adapter)
        rt.context.workspace = _FakeWorkspace()
        return rt

    def test_buttons_come_from_live_state(self):
        """Per-vcpu buttons name the farm's own vcpus (vcpu7 /
        vcpu9 — invented here, never the real farm's) and follow
        their live status; scale-to skips the current count."""
        st = _FakeWorkspace().status()
        rows = _workspace_hub_buttons(st)
        payloads = _all_payloads(rows)
        self.assertIn("workspace resume vcpu7", payloads)
        self.assertIn("workspace pause vcpu9", payloads)
        self.assertNotIn("workspace pause vcpu7", payloads)
        self.assertNotIn("workspace scale 2", payloads)  # current
        self.assertIn("workspace scale 4", payloads)  # target
        self.assertIn("workspace scale 8", payloads)  # max
        for data in payloads:
            check_callback_data(data)

    def test_bare_workspace_is_a_session_render(self):
        rt = self._rt()
        out = rt._control_workspace("", message=_msg(_chat()),
                                    chat_key=DM_KEY)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "workspace")
        self.assertTrue(out.session_edit)
        payloads = _all_payloads(out.buttons)
        self.assertIn("workspace resume vcpu7", payloads)
        self.assertIn("workspace up", payloads)
        self.assertIn("competitor", payloads)

    def test_pause_action_edits_the_same_session(self):
        rt = self._rt()
        out = rt._control_workspace("pause vcpu9",
                                    message=_msg(_chat()),
                                    chat_key=DM_KEY)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "workspace")
        self.assertTrue(out.session_edit)
        self.assertEqual(rt.context.workspace.get("vcpu9").status,
                         "paused")
        self.assertIn("workspace resume vcpu9",
                      _all_payloads(out.buttons))

    def test_unknown_vcpu_stays_on_the_hub(self):
        rt = self._rt()
        out = rt._control_workspace("pause vcpu99",
                                    message=_msg(_chat()),
                                    chat_key=DM_KEY)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(out.session, "workspace")
        self.assertIn("no core named", out.text)


# ── 3. funnel progress: automatic, system-wide ─────────────────────
# The funnel (handle_control + _send_control_reply) provides
# progress for EVERY slow control command — no per-command
# wiring. These tests drive the whole funnel: a slow command
# posts one working message and its final render edits that
# same message; a fast command posts nothing; a surface that
# cannot edit gets nothing; kinds with their own progress
# (toolhub / webshot / webrec) opt out; milestones reported
# through the shared channel land on the working message.


class FunnelProgressTests(unittest.TestCase):
    def _slow_rt(self, adapter=None, delay=0.05, platform="telegram-bot"):
        # /workspace is owner-only (caller_may_run); identity
        # authorizes the owner on every surface.
        rt = _live_runtime(adapter, platform)
        rt._command_progress_delay_s = delay
        rt.context.workspace = _SlowWorkspace()
        return rt

    def _owner_msg(self, key="telegram-personal:1"):
        return _msg(_chat(key, "telegram-personal"),
                    meta={"is_owner": True})

    def test_slow_command_posts_progress_then_edits_it(self):
        """One message for the whole command: the working post,
        then the final render editing it in place."""
        adapter = _FakeAdapter()
        rt = self._slow_rt(adapter, platform="telegram-personal")
        key = "telegram-personal:1"
        msg = self._owner_msg(key)
        reply = rt.handle_control("/workspace scale 4", key,
                                  message=msg)
        self.assertIsInstance(reply, ActionableMessage)
        self.assertTrue(
            any("⏳ workspace scale" in s for s in rt.gateway.sent),
            "no progress was posted for the slow command")
        rt._send_control_reply(msg, reply)
        self.assertEqual(adapter.edits[-1][0], "777")
        self.assertIn("farm resized to 4 vcpu(s)",
                      adapter.edits[-1][1])
        self.assertIn("🖥", adapter.edits[-1][1])
        self.assertEqual(len(rt.gateway.sent), 1)

    def test_fast_command_posts_no_progress(self):
        adapter = _FakeAdapter()
        # Delay far beyond any command runtime: under campaign
        # load a 0.5s delay legitimately fires mid-command (the
        # command IS slow then), so wall-clock premises flake.
        # Deterministic form: capture the armed timer, send, then
        # fire it late by hand — the zombie guard must post
        # nothing (the 2026-12-03 live defect).
        rt = self._slow_rt(adapter, delay=30.0,
                           platform="telegram-personal")
        key = "telegram-personal:1"
        msg = self._owner_msg(key)
        reply = rt.handle_control("/workspace", key, message=msg)
        state = rt._command_progress_turns().get(key)
        self.assertIsNotNone(state, "progress turn was not armed")
        timer = state["timer"]
        rt._send_control_reply(msg, reply)
        self.assertFalse(any("⏳" in s for s in rt.gateway.sent))
        self.assertEqual(adapter.edits, [])  # fresh send, no edit
        self.assertEqual(rt._command_progress_turns(), {})
        timer.function()  # late fire after the answer: no zombie
        self.assertFalse(any("⏳" in s for s in rt.gateway.sent))
        self.assertEqual(rt._command_progress_turns(), {})

    def test_no_progress_where_the_surface_cannot_edit(self):
        rt = self._slow_rt(platform="sms")
        msg = _msg(_chat(DM_KEY, "sms"), meta={"is_owner": True})
        reply = rt.handle_control("/workspace scale 4", DM_KEY,
                                  message=msg)
        self.assertFalse(any("⏳" in s for s in rt.gateway.sent))
        self.assertIsInstance(reply, ActionableMessage)

    def test_opted_out_kinds_arm_nothing(self):
        from nomorals.social.chat.control import parse_control

        rt = _live_runtime()
        msg = _msg(_chat())
        for text in ("/toolhub proxy run",
                     "/webshot https://example.com",
                     "/webrec https://example.com"):
            cmd = parse_control(text)
            self.assertIsNotNone(cmd, text)
            self.assertIsNone(
                rt._begin_command_progress(msg, DM_KEY, cmd), text)
        cmd = parse_control("/workspace scale 4")
        self.assertIsNotNone(
            rt._begin_command_progress(msg, DM_KEY, cmd))
        rt._take_command_progress(DM_KEY)  # disarm the timer

    def test_milestones_reach_the_working_message(self):
        from nomorals.social.chat.control import parse_control

        adapter = _FakeAdapter()
        rt = self._slow_rt(adapter)
        msg = _msg(_chat())
        state = rt._begin_command_progress(
            msg, DM_KEY, parse_control("/workspace scale 4"))
        self.assertIsNotNone(state)
        deadline = time.monotonic() + 2.0
        while state.get("message_id") is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(state.get("message_id"))
        rt._note_command_progress(DM_KEY, "draining the farm")
        self.assertTrue(
            any("draining the farm" in e[1] for e in adapter.edits),
            "the milestone never reached the working message")
        rt._take_command_progress(DM_KEY)
        if state.get("reporter") is not None:
            state["reporter"].stop()

    def test_competitor_report_flows_through_the_funnel(self):
        """The organ's milestones ride the shared channel: the
        branch builds no reporter, the funnel posts the working
        message, the final render edits it and adopts it as the
        flow's live message."""
        from unittest import mock

        import nomorals.marketing.competitor as comp

        adapter = _FakeAdapter()
        rt = _live_runtime(adapter, "telegram-personal")
        rt._command_progress_delay_s = 0.05
        key = "telegram-personal:1"
        store = _store()
        orig_analyze = comp.CompetitorStore.analyze

        def slow_analyze(self, account, platform="instagram",
                         scrape_fn=None):
            time.sleep(0.3)
            return orig_analyze(self, account, platform,
                                scrape_fn=scrape_fn)

        msg = _msg(_chat(key, "telegram-personal"),
                   meta={"is_owner": True})
        with mock.patch.object(comp, "_store", store), \
                mock.patch.object(comp.CompetitorStore, "analyze",
                                  slow_analyze):
            reply = rt.handle_control("/competitor report rival",
                                      key, message=msg)
        self.assertIsInstance(reply, ActionableMessage)
        self.assertEqual(reply.session, "competitor")
        self.assertTrue(
            any("⏳ competitor report" in s for s in rt.gateway.sent),
            "no progress was posted for the slow report")
        rt._send_control_reply(msg, reply)
        self.assertEqual(adapter.edits[-1][0], "777")
        self.assertIn("competitor intel", adapter.edits[-1][1])
        self.assertEqual(len(rt.gateway.sent), 1)
        self.assertEqual(
            rt._live_session_registry().lookup(key, "competitor"),
            "777")


# ── 4. the session batch: 17 remainder sites ────────────────────────


def _session_of(reply):
    return str(getattr(reply, "session", "") or "")


class RiddleSessionTests(unittest.TestCase):
    def test_no_open_riddle_declares_riddle(self):
        rt = _live_runtime()
        rt._fun_service = lambda: SimpleNamespace(
            riddle_answer=lambda room: {"ok": False})
        out = rt._fun_riddle("answer", _msg(_chat()))
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "riddle")
        self.assertTrue(out.session_edit)


class ProposalsSessionTests(unittest.TestCase):
    def test_proposals_list_declares_proposals(self):
        rt = _live_runtime()
        rt._proposals_command = lambda arg: None
        rt.proposals = lambda: [
            {"id": "upg_01", "queue": "upgrade", "title": "t"},
            {"id": "p2", "queue": "ops", "kind": "spend",
             "platform": "tg", "chat_id": "1", "content": "c"},
        ]
        msg = _msg(_chat("telegram:1", "telegram"),
                   meta={"is_owner": True})
        out = rt._handle_control_inner("/proposals", "telegram:1",
                                       message=msg)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "proposals")
        self.assertFalse(out.session_edit)


class ResearchSessionTests(unittest.TestCase):
    def test_empty_proposals_declares_research(self):
        rt = _live_runtime()
        out = rt._control_research("ideas", DM_KEY,
                                   _msg(_chat()))
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "research")
        self.assertFalse(out.session_edit)


class GameSessionTests(unittest.TestCase):
    def _rt(self):
        rt = _live_runtime()
        engine = GameEngine(
            SimpleNamespace(db=rt.context.db),
            send=lambda chat, text: None)
        rt._game_engine = lambda: engine
        rt._delete_pending.clear()
        self.engine = engine
        return rt

    def _player(self):
        return Player(key="local:u1", platform="local", name="T")

    def test_delete_expired_declares_game(self):
        rt = self._rt()
        rt._delete_pending["local:u1"] = time.time() - 10
        out = rt._control_game("delete confirm", "local:r1",
                               player=self._player(), kind="dm")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "game")
        self.assertTrue(out.session_edit)

    def test_delete_prompt_declares_game(self):
        rt = self._rt()
        prof = SimpleNamespace(games_played=5, coins=10, xp=100,
                               wins=2, losses=3, name="T")
        self.engine.store.get_for = lambda p: prof
        out = rt._control_game("delete", "local:r1",
                               player=self._player(), kind="dm")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "game")
        self.assertTrue(out.session_edit)

    def test_unknown_game_declares_game(self):
        rt = self._rt()
        out = rt._control_game("frob", "local:r1",
                               player=self._player(), kind="dm")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "game")
        self.assertTrue(out.session_edit)


class ArenaSessionTests(unittest.TestCase):
    def _rt(self):
        rt = _live_runtime()
        rt._arena = SimpleNamespace(
            digests=lambda n: [], stream=lambda n: [])
        return rt

    def test_digest_empty_declares_arena(self):
        out = self._rt()._control_arena("digest", "local:r1")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "arena")
        self.assertTrue(out.session_edit)

    def test_run_off_declares_arena(self):
        from unittest import mock

        rt = self._rt()
        with mock.patch(
                "nomorals.agents.features.feature_enabled",
                return_value=False):
            out = rt._control_arena("run", "local:r1")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "arena")
        self.assertTrue(out.session_edit)

    def test_stream_empty_declares_arena(self):
        out = self._rt()._control_arena("stream", "local:r1")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "arena")
        self.assertTrue(out.session_edit)


class GroupSessionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_cleanup_remove_off_declares_cleanup(self):
        rt = _live_runtime()
        rt._group_surface_obj = SimpleNamespace(
            cleanup_cfg=lambda k: {"enabled": False},
            claim_state=lambda k: {"claimed": True})
        rt._group_admin_ok = lambda m: True
        out = rt._cleanup_remove(_group_msg(), which="deleted")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "cleanup")
        self.assertTrue(out.session_edit)

    def test_mine_nothing_declares_mine(self):
        rt = _group_runtime(self.tmp_path)
        msg = _group_msg()
        rt._control_mine(msg)  # exhaust any first claim
        out = rt._control_mine(msg)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "mine")
        self.assertTrue(out.session_edit)

    def test_rob_jailed_declares_rob(self):
        rt = _group_runtime(self.tmp_path)
        rt._rob_target = lambda *a: "victim1"
        rt._group_surface_obj.rob = (
            lambda key, actor, target, rng=None: {
                "ok": False, "reason": "jailed",
                "jail": {"bail": 50}})
        out = rt._control_rob("@victim1", _group_msg())
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "rob")
        self.assertTrue(out.session_edit)

    def test_hit_success_declares_hit(self):
        rt = _group_runtime(self.tmp_path)
        rt._conflict_target = lambda *a: ("victim1", "Victim")
        rt._group_surface_obj.crime_verb = (
            lambda key, actor, target, verb, rng=None: {
                "ok": True, "success": True, "take": 100,
                "odds": 0.6})
        out = rt._control_hit_verb("@victim1", _group_msg(), "shoot")
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "hit")
        self.assertTrue(out.session_edit)

    def test_sabotage_success_declares_sabotage(self):
        rt = _group_runtime(self.tmp_path)
        rt._conflict_target = lambda *a: ("victim1", "Victim")
        rt._group_surface_obj.crime_sabotage = (
            lambda key, actor, target, rng=None: {
                "ok": True, "success": True,
                "property": "cottage", "bill": 200})
        out = rt._control_sabotage("@victim1", _group_msg())
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "sabotage")
        self.assertTrue(out.session_edit)

    def test_exchange_quote_declares_exchange(self):
        rt = _group_runtime(self.tmp_path)
        quote = {
            "pool": {"remaining": 500, "capacity": 1000},
            "closed": False, "enabled": True, "rate": 90,
            "reverse_rate_coins": 110, "allowance_left": 500,
            "allowance": 1000, "skim_gang": "", "skim_pct": 0,
            "sparks": 50, "min_coins": 10,
        }
        wallet = SimpleNamespace(balance=lambda: 500)
        out = rt._exchange_quote_card(
            _group_msg(), rt._group_surface_obj, quote, wallet)
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "exchange")
        self.assertTrue(out.session_edit)

    def test_approve_list_declares_approve(self):
        rt = _group_runtime(self.tmp_path)
        rt._group_admin_ok = lambda m: True
        rt._group_surface_obj.open_proposals = lambda key: {
            "p1": {"kind": "spend", "payload": {"amount": 100}}}
        out = rt._control_approve("", _group_msg())
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "approve")
        self.assertFalse(out.session_edit)

    def test_cleanup_scan_carries_actions_and_session(self):
        """The scan lists its actions as text — the buttons carry
        them (removals only for non-empty findings, paging only
        past page one), and the scan edits in place."""
        rt = _group_runtime(self.tmp_path)
        rt._group_admin_ok = lambda m: True
        surface = rt._group_surface_obj
        rt._group_surface_obj = SimpleNamespace(
            cleanup_cfg=lambda k: {"enabled": True,
                                   "inactive_days": 30},
            claim_state=lambda k: {"claimed": True},
            store=surface.store)
        deleted = [{"label": f"deleted {i}"} for i in range(12)]
        inactive = [{"label": f"quiet {i}", "days_inactive": 40,
                     "basis": "ledger"} for i in range(3)]
        findings = {"deleted": deleted, "inactive": inactive,
                    "unknown": [], "protected": [],
                    "coverage": {"scanned": 15, "bots_skipped": 0}}
        roster = {"source": "ledger", "truncated": False,
                  "member_count": 15, "admins_known": True}
        rt._cleanup_scan = lambda *a: (findings, roster)
        out = rt._control_cleanup("", _group_msg())
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "cleanup")
        self.assertTrue(out.session_edit)
        payloads = [data for row in out.buttons
                    for _, data in row]
        self.assertIn("rmdeleted", payloads)
        self.assertIn("rminactive", payloads)
        self.assertIn("cleanup 2", payloads)
        self.assertNotIn("cleanup 0", payloads)

    def test_rent_jailed_declares_rent(self):
        rt = _group_runtime(self.tmp_path)
        rt._group_surface_obj.estate_collect_rent = (
            lambda key, user_id: {"ok": False, "reason": "jailed"})
        out = rt._control_rent(_group_msg())
        self.assertIsInstance(out, ActionableMessage)
        self.assertEqual(_session_of(out), "rent")
        self.assertTrue(out.session_edit)
