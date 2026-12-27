"""Pagination W1 hub wiring: >10 dynamic menus walk pages.

Landed direct-main in the branch drain (PR390 head eabdb2a1):
hub/binding/dispatch wiring + session serde; core engine
pagination already in main via PR383 drain.  Nothing
live-proven: Stephanie TG+WA Next/Back walk is still owed.
"""
from __future__ import annotations

import json
import threading
import unittest

NOW = 1_700_000_000.0


def _actions(n=25):
    return [{"id": f"leaf_{i:02d}", "label": f"Leaf {i}",
             "command": "arena_home", "args": str(i),
             "handler": "command"} for i in range(n)]


def _hub():
    from nomorals.arena.departments import DepartmentHub

    hub = DepartmentHub.__new__(DepartmentHub)
    hub._sessions = {}
    hub._lock = threading.RLock()
    hub._op_receipts = {}
    hub._save_sessions = lambda: None
    hub._save_books = lambda tenant="": None
    hub.ran = []
    hub._run_action = (
        lambda action, tenant, member, **kw:
        hub.ran.append(action) or {
            "ok": True, "command": "arena_home",
            "result": {"ok": True}, "reply": "ran",
            "notify": []})
    return hub


class SerdeTests(unittest.TestCase):
    def test_round_trip_schema_v1(self):
        from nomorals.arena.menu_pagination import (
            SESSION_SCHEMA, PaginatedMenuSession,
            session_from_dict, session_to_dict)
        from nomorals.arena.menus import Menu, MenuAction

        actions = _actions()
        menu = Menu(id="dyn", title="Dyn", body="b", actions=[
            MenuAction(a["id"], a["label"], a["command"])
            for a in actions])
        session = PaginatedMenuSession.open(
            menu, tenant="t", room="t", member="m", now=NOW)
        session.current_page = 2
        data = session_to_dict(session, actions=actions)
        self.assertEqual(data["schema"], SESSION_SCHEMA)
        json.dumps(data)  # JSON-safe
        back = session_from_dict(data)
        self.assertEqual(back.current_page, 2)
        self.assertEqual(back.actions[12]["args"], "12")
        self.assertEqual(back.paginated.total, 3)

    def test_unknown_schema_refused_by_name(self):
        from nomorals.arena.menu_pagination import (
            session_from_dict)

        with self.assertRaisesRegex(ValueError, "unknown.*schema"):
            session_from_dict({"schema": "v99", "actions": []})
        with self.assertRaisesRegex(ValueError, "unknown.*schema"):
            session_from_dict({"actions": []})


class HubWiringTests(unittest.TestCase):
    def test_open_wide_menu_page1_inside_cap(self):
        hub = _hub()
        opened = hub._open_menu(
            "t", "m", "dyn", "body", NOW,
            actions=_actions(), title="Dyn")
        self.assertEqual(opened["pagination"]["page"], 1)
        self.assertEqual(opened["pagination"]["total"], 3)
        # page actions: 9 items + Next, inside the cap
        self.assertEqual(len(opened["menu_actions"]), 10)
        self.assertEqual(
            opened["menu_actions"][-1]["id"], "menuPage2")
        self.assertLessEqual(
            len(opened["whatsapp"].get("rows") or []), 10)
        for row in opened["telegram"]["keyboard"]:
            for button in row:
                self.assertLessEqual(
                    len(button["callback_data"].encode()), 47)
        stored = hub._sessions["t|m"]
        self.assertEqual(len(stored["actions"]), 25)
        self.assertEqual(
            stored["pagination"]["schema"],
            "menu-pagination-session/v1")

    def test_nav_walk_and_past10_leaf(self):
        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        out = hub.handle_menu_text(
            "arena:menuPage2", "t", "m", op_id="op1", now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(
            out["result"]["pagination"]["page"], 2)
        self.assertIn("10. Leaf 9", out["reply"])
        # digit printed on page 2 dispatches stored leaf
        out = hub.handle_menu_text(
            "12", "t", "m", op_id="op2", now=NOW)
        self.assertEqual(hub.ran[-1]["id"], "leaf_11")
        self.assertEqual(hub.ran[-1]["args"], "11")

    def test_wrong_page_digit_not_claimed(self):
        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        out = hub.handle_menu_text(
            "20", "t", "m", op_id="op1", now=NOW)
        self.assertIsNone(out)
        self.assertEqual(hub.ran, [])

    def test_duplicate_nav_stands_down(self):
        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        hub.handle_menu_text(
            "arena:menuPage2", "t", "m", op_id="op1", now=NOW)
        out = hub.handle_menu_text(
            "arena:menuPage2", "t", "m", op_id="op1", now=NOW)
        self.assertTrue(out.get("duplicate"))
        stored = hub._sessions["t|m"]["pagination"]
        self.assertEqual(stored["current_page"], 2)

    def test_expired_nav_named_refusal_never_leaf(self):
        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        out = hub.handle_menu_text(
            "arena:menuPage2", "t", "m", op_id="op1",
            now=NOW + 99999)
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["reason"], "stale_action")
        self.assertEqual(hub.ran, [])

    def test_unknown_schema_session_refused(self):
        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        hub._sessions["t|m"]["pagination"]["schema"] = "v99"
        out = hub.handle_menu_text(
            "arena:menuPage2", "t", "m", op_id="op1", now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(
            out["result"]["reason"], "unknown_session_schema")
        self.assertEqual(hub.ran, [])

    def test_small_menu_legacy_shape(self):
        hub = _hub()
        opened = hub._open_menu(
            "t", "m", "dyn", "body", NOW,
            actions=_actions(5), title="Dyn")
        self.assertNotIn("pagination", opened)
        self.assertEqual(len(opened["menu_actions"]), 5)
        self.assertIn("1. Leaf 0", opened["numbered"])

    def test_long_id_tg_omitted_by_name_pre371(self):
        hub = _hub()
        actions = _actions(12)
        actions[0] = dict(actions[0], id="x" * 60)
        opened = hub._open_menu(
            "t", "m", "dyn", "body", NOW,
            actions=actions, title="Dyn")
        telegram = opened["telegram"]
        for row in telegram["keyboard"]:
            for button in row:
                self.assertLessEqual(
                    len(button["callback_data"].encode()), 47)
        self.assertIn("x" * 60, telegram.get("omitted") or [])


class BindingPeekTests(unittest.TestCase):
    def test_claims_nav_and_current_page_only(self):
        from nomorals.arena.binding import _hub_session_claims

        hub = _hub()
        hub._open_menu("t", "m", "dyn", "body", NOW,
                       actions=_actions(), title="Dyn")
        session = hub._sessions["t|m"]
        self.assertTrue(
            _hub_session_claims(session, "arena:menuPage2"))
        self.assertTrue(_hub_session_claims(session, "3"))
        self.assertFalse(_hub_session_claims(session, "20"))
        self.assertFalse(
            _hub_session_claims(session, "arena:menuPage9"))


if __name__ == "__main__":
    unittest.main()


def _wide_menu(menu_id="wide", theme=None, body=""):
    from nomorals.arena.menus import Menu, MenuAction
    return Menu(id="wide", title="Wide", body=body, actions=[
        MenuAction(f"leaf_{i:02d}", f"Leaf {i}",
                   "arena_home",
                   "day" if i == 11 else "any")
        for i in range(25)])


def _arena(tmp):
    from nomorals.arena.engine import Arena
    return Arena(data_dir=f"{tmp}/arena",
                 economy_dir=f"{tmp}/econ")


# Core (Arena.open_menu/handle_menu_reply) pagination landed in
# main via the PR383 drain with its own shape (page/pages/
# nav_action_ids) and is covered by WiringTests in
# tests/test_menu_pagination.py; the branch W2 core session
# shape was superseded there, so its CoreWiringTests are not
# carried.  Hub/binding/dispatch wiring below is the W1 slice.


class DispatchPageTests(unittest.TestCase):
    def test_opened_page_never_delegates(self):
        from nomorals.arena.commands import (
            dispatch_menu_reply)

        class Stub:
            def handle_menu_reply(self, *a, **kw):
                return {"ok": True, "opened_page": 2,
                        "action": "menuPage2",
                        "numbered": "page two"}

        out = dispatch_menu_reply(Stub(), "t", "m",
                                  "arena:menuPage2", now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["opened_page"], 2)
        self.assertIsNone(out["command"])
        self.assertEqual(out["reply"], "page two")

    def test_menu_page_command_never_delegates(self):
        from nomorals.arena.commands import (
            dispatch_menu_reply)

        class Stub:
            def handle_menu_reply(self, *a, **kw):
                return {"ok": True, "command": "menu_page",
                        "action": "menuPage2"}

        out = dispatch_menu_reply(Stub(), "t", "m",
                                  "arena:menuPage2", now=NOW)
        self.assertFalse(out["ok"])
        self.assertIsNone(out["command"])
        self.assertNotIn("delegate", out)
