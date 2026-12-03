"""Mission buttons: the /update gate refusal carries Cancel + View
missions; /mission list paginates with Next/Prev and shows full
details, not just brief labels.

The owner's screenshot (2026-12-03): /update refused with a plain
text message and NO buttons — he had to type /mission cancel by
hand, with no way to see the mission or tap anything.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.missions import MissionStatus, MissionStore
from nomorals.social.chat.tgbot_buttons import check_callback_data
from nomorals.social.chat.update_control import ChatUpdateController
from nomorals.storage.db import Database

# ── harness (mirrors tests/test_mission_control.py) ──────────────────────

def make_ctx(test=None):
    tmp = tempfile.mkdtemp(prefix="mission-buttons-")
    if test is not None:
        test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    db = Database(os.path.join(tmp, "test.db"))
    db.migrate()
    partner = SimpleNamespace(
        owner_chats="telegram:111", proactive_enabled=True,
        proactive_briefing=True, proactive_watchers=True,
        quiet_start=0, quiet_end=0, timezone="UTC")
    settings = SimpleNamespace(workspace_dir=tmp, partner=partner)
    ctx = SimpleNamespace(db=db, settings=settings, extras={})
    return ctx, tmp


def make_mission(store, name="m1", goal="test goal",
                 plan_names=("a", "b", "c")):
    mission = store.create_new(goal, name=name)
    mission.state["plan"] = [
        {"name": n, "goal": f"do {n}", "role": "execution",
         "kind": "io", "depends_on": []}
        for n in plan_names
    ]
    store.save(mission)
    return mission


class _RuntimeStub:
    """Drives _control_mission without building a full PartnerRuntime."""

    def __init__(self, ctx):
        self.context = ctx
        self._control_mission = PartnerRuntime._control_mission.__get__(self)
        self._find_mission = PartnerRuntime._find_mission
        self._mission_template_spec = PartnerRuntime._mission_template_spec
        self._release_db_thread = PartnerRuntime._release_db_thread.__get__(self)


def _buttons(out):
    """Keyboard rows off a reply (ActionableMessage or plain string)."""
    return list(getattr(out, "buttons", None) or [])


def _flat_buttons(out):
    return [b for row in _buttons(out) for b in (row or ())]


def _text(out):
    return out.text if hasattr(out, "text") else out


# ── controller: the refusal carries buttons ───────────────────────────────

class GateRefusalButtonsTests(unittest.TestCase):
    def test_gate_refusal_carries_cancel_and_view_missions(self):
        ctx, _ = make_ctx(self)
        store = MissionStore(ctx.db)
        m = make_mission(store, name="automatic-training",
                         goal="train the model")
        ctl = ChatUpdateController(mission_store=store)
        out = ctl.execute("update")
        self.assertFalse(out["ok"])
        self.assertIn("automatic-training", out["message"])
        rows = out.get("buttons") or []
        flat = [b for row in rows for b in (row or ())]
        callbacks = [c for _label, c in flat]
        self.assertIn(f"mission cancel {m.id}", callbacks)
        self.assertIn("mission list", callbacks)
        for _label, cb in flat:
            check_callback_data(cb)  # every callback inside the 47-byte budget

    def test_gate_refusal_one_cancel_per_live_mission(self):
        ctx, _ = make_ctx(self)
        store = MissionStore(ctx.db)
        m1 = make_mission(store, name="first")
        m2 = make_mission(store, name="second")
        ctl = ChatUpdateController(mission_store=store)
        out = ctl.execute("update")
        flat = [b for row in (out.get("buttons") or [])
                for b in (row or ())]
        cancels = [c for _label, c in flat if c.startswith("mission cancel ")]
        self.assertEqual(sorted(cancels),
                         sorted([f"mission cancel {m1.id}",
                                 f"mission cancel {m2.id}"]))

    def test_gate_clear_carries_no_buttons(self):
        ctx, _ = make_ctx(self)
        store = MissionStore(ctx.db)
        # gate clear + an up-to-date tree: the execute succeeds and
        # carries no buttons (nothing to act on).
        report = SimpleNamespace(ok=True, from_sha="a", to_sha="a",
                                 steps=[], render=lambda: "up to date")
        ctl = ChatUpdateController(
            mission_store=store, update_runner=lambda pull: report)
        out = ctl.execute("update")
        self.assertTrue(out["ok"])
        self.assertIsNone(out.get("buttons"))

    def test_no_store_refusal_carries_no_buttons(self):
        ctl = ChatUpdateController(mission_store=None)
        out = ctl.execute("update")
        self.assertFalse(out["ok"])
        self.assertIsNone(out.get("buttons"))

    def test_lock_refusal_carries_retry_button(self):
        from nomorals.os.update import UpdateReport

        ctx, _ = make_ctx(self)
        store = MissionStore(ctx.db)
        rep = UpdateReport(ok=False)
        rep.record("lock", False, "another update is already running")
        ctl = ChatUpdateController(
            mission_store=store, update_runner=lambda pull: rep)
        out = ctl.execute("update")
        self.assertFalse(out["ok"])
        self.assertIn("already running", out["message"])
        flat = [b for row in (out.get("buttons") or [])
                for b in (row or ())]
        self.assertIn(("↻ Retry /update", "update"), flat)

    def test_cancel_button_actually_cancels_then_gate_clears(self):
        # The full owner flow through the real store: refusal →
        # tap Cancel → the mission is cancelled → the gate passes.
        ctx, _ = make_ctx(self)
        store = MissionStore(ctx.db)
        m = make_mission(store, name="automatic-training")
        ctl = ChatUpdateController(mission_store=store)
        out = ctl.execute("update")
        self.assertFalse(out["ok"])
        cancel_cb = next(
            c for _label, c in _flat_buttons_from_dict(out)
            if c.startswith("mission cancel "))
        rt = _RuntimeStub(ctx)
        with patch("nomorals.missions.wired_runner"):
            # The button callback is the full command ("mission cancel
            # <id>"); the command pipeline strips the "mission" kind
            # before _control_mission sees the tail — the harness does
            # the same strip here.
            reply = rt._control_mission(cancel_cb[len("mission "):])
        self.assertIn("cancelled", _text(reply))
        self.assertEqual(store.get(m.id).status, MissionStatus.CANCELLED)
        ok, _live, _msg = ctl.gate()
        self.assertTrue(ok)


def _flat_buttons_from_dict(out):
    return [b for row in (out.get("buttons") or [])
            for b in (row or ())]


# ── /mission list: pagination + details ──────────────────────────────────

class MissionListTests(unittest.TestCase):
    def setUp(self):
        self.ctx, _ = make_ctx(self)
        self.store = MissionStore(self.ctx.db)
        self.rt = _RuntimeStub(self.ctx)

    def call(self, tail, chat_key="telegram:9"):
        return self.rt._control_mission(tail, chat_key=chat_key)

    def _make_many(self, n, prefix="m"):
        made = []
        for i in range(n):
            made.append(make_mission(
                self.store, name=f"{prefix}-{i:02d}",
                goal=f"do thing {i:02d}"))
        return made

    def test_twelve_active_missions_page_three_of_five(self):
        self._make_many(12)
        out = self.call("list")
        text = _text(out)
        self.assertIn("page 1/3", text)
        self.assertIn("12 active", text)
        # 5 detailed entries on the page, each with the full fields.
        self.assertEqual(text.count("🎯 "), 5)
        for field in ("id ", "started ", "progress ", "waiting on:"):
            self.assertIn(field, text)
        flat = _flat_buttons(out)
        callbacks = [c for _label, c in flat]
        self.assertIn("mission list 2", callbacks)
        self.assertNotIn("mission list 0", callbacks)
        # every callback inside the budget
        for _label, cb in flat:
            check_callback_data(cb)
        # the list opens a live session; page taps continue it
        self.assertEqual(getattr(out, "session", ""), "missions")
        self.assertFalse(getattr(out, "session_edit", False))

    def test_page_two_has_prev_and_next_page_three_only_prev(self):
        self._make_many(12)
        out2 = self.call("list 2")
        self.assertIn("page 2/3", _text(out2))
        callbacks2 = [c for _label, c in _flat_buttons(out2)]
        self.assertIn("mission list 1", callbacks2)
        self.assertIn("mission list 3", callbacks2)
        self.assertTrue(getattr(out2, "session_edit", False))
        out3 = self.call("list 3")
        self.assertIn("page 3/3", _text(out3))
        callbacks3 = [c for _label, c in _flat_buttons(out3)]
        self.assertIn("mission list 2", callbacks3)
        self.assertNotIn("mission list 4", callbacks3)
        # all 12 names surface across the three pages
        seen = "\n".join(_text(self.call(f"list {p}")) for p in (1, 2, 3))
        for i in range(12):
            self.assertIn(f"m-{i:02d}", seen)

    def test_page_out_of_range_clamps_to_last_page(self):
        self._make_many(12)
        out = self.call("list 99")
        self.assertIn("page 3/3", _text(out))

    def test_entry_shows_waiting_on_for_stalled_mission(self):
        m = make_mission(self.store, name="stuck-one")
        m.state["stall"] = {"code": "provider",
                            "message": "waiting on provider X"}
        self.store.save(m)
        out = self.call("list")
        text = _text(out)
        self.assertIn("stuck-one", text)
        self.assertIn("waiting on: [provider]", text)
        self.assertIn("waiting on provider X", text)

    def test_entry_shows_kind_and_goal(self):
        m = make_mission(self.store, name="research stars",
                         goal="Research black holes")
        m.metadata = {"template": "research"}
        self.store.save(m)
        out = self.call("list")
        text = _text(out)
        self.assertIn("research", text)
        self.assertIn("Research black holes", text)

    def test_history_scope_lists_finished_missions(self):
        make_mission(self.store, name="live-one")
        done = make_mission(self.store, name="done-one")
        self.store.set_status(done.id, MissionStatus.DONE)
        out = self.call("list history")
        text = _text(out)
        self.assertIn("history", text)
        self.assertIn("done-one", text)
        self.assertIn("finished ", text)
        self.assertNotIn("live-one", text)
        flat = _flat_buttons(out)
        callbacks = [c for _label, c in flat]
        self.assertIn("mission list", callbacks)
        # no Cancel buttons on finished missions
        self.assertFalse([c for c in callbacks
                          if c.startswith("mission cancel ")])

    def test_empty_active_offers_history_button(self):
        done = make_mission(self.store, name="done-one")
        self.store.set_status(done.id, MissionStatus.DONE)
        out = self.call("list")
        self.assertIn("no active missions", _text(out))
        flat = _flat_buttons(out)
        self.assertIn("mission list history",
                      [c for _label, c in flat])

    def test_empty_everything_is_plain_text(self):
        out = self.call("list")
        self.assertIsInstance(out, str)
        self.assertIn("no missions", out)

    def test_list_cancel_button_cancels_that_mission(self):
        m = make_mission(self.store, name="to-cancel")
        out = self.call("list")
        cancel_cb = next(
            c for _label, c in _flat_buttons(out)
            if c.startswith("mission cancel "))
        self.assertIn(m.id, cancel_cb)
        with patch("nomorals.missions.wired_runner"):
            # as above: the pipeline strips the "mission" kind first
            reply = self.call(cancel_cb[len("mission "):])
        self.assertIn("cancelled", _text(reply))
        self.assertEqual(self.store.get(m.id).status,
                         MissionStatus.CANCELLED)

    def test_cancel_reply_carries_retry_update_and_view_missions(self):
        m = make_mission(self.store, name="to-cancel")
        with patch("nomorals.missions.wired_runner"):
            reply = self.call(f"cancel {m.id}")
        self.assertIn("cancelled", _text(reply))
        flat = _flat_buttons(reply)
        self.assertIn(("↻ Retry update", "update"), flat)
        self.assertIn(("📋 Active missions", "mission list"), flat)


if __name__ == "__main__":
    unittest.main()
