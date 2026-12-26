"""Calendar slice 5: chat /gcal read verbs over calendar_query.

Fixture only — no vault/network: delegation is exercised
through a mocked composition and a fake chat connector.
Reads must delegate to the slice-1 composition (identical
answers to the HTTP/brain/CLI doors), refuse garbage /
unknown flags / status arguments by name, surface non-add
writes as ``write_gate``, and keep ``add`` as the owner's
explicit connector write.  /gcal stays owner-only (absent
from PUBLIC_COMMANDS); /calendar remains the content
calendar.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_system import (
    RuntimeSystemMixin, _ConnectorsChatError)
from nomorals.social.chat.control import (
    CONTROL_COMMANDS, PUBLIC_COMMANDS)


class _Runtime(RuntimeSystemMixin):
    def __init__(self):
        self.context = SimpleNamespace(settings=None)
        self.connector = object()
        self.added = None

    def _chat_connector(self, connector_id):
        assert connector_id == "gcalendar"
        return self.connector

    def _gcal_add(self, rest):
        self.added = rest
        return "added:" + rest


def _payload(action="agenda"):
    return {"ok": True, "action": action, "rows": [],
            "has_more": False}


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.rt = _Runtime()

    def test_registered_owner_only(self):
        self.assertIn("gcal", CONTROL_COMMANDS)
        self.assertNotIn("gcal", PUBLIC_COMMANDS)

    def test_status_touches_nothing_names_stacks(self):
        with mock.patch.object(
                _Runtime, "_chat_connector",
                side_effect=AssertionError("vault touched")):
            out = self.rt._control_gcal("status")
        self.assertIn("gcalendar", out)
        self.assertIn("content_calendar", out)
        self.assertIn("household", out)
        from nomorals.tools.calendar_query import calendar_query
        self.assertIn("chat /gcal read verbs wired",
                      calendar_query("status")["doors"])

    def test_status_with_args_refuses(self):
        self.assertIn("takes no arguments",
                      self.rt._control_gcal("status extra"))
        self.assertIn("takes no arguments",
                      self.rt._control_gcal("calendars --limit 2"))

    def test_bare_and_agenda_delegate_today_window(self):
        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                return_value=_payload()) as query:
            out = self.rt._control_gcal("")
        self.assertIn("nothing on the calendar", out)
        args, kw = query.call_args
        self.assertEqual(args, ("agenda",))
        self.assertIs(kw.pop("connector"), self.rt.connector)
        self.assertEqual(kw.pop("days"), 1)
        self.assertEqual(kw.pop("now").hour, 0)
        self.assertEqual(kw, {})
        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                return_value=_payload()) as query:
            self.rt._control_gcal("agenda 3 --limit 5")
        _args, kw = query.call_args
        self.assertEqual((kw["days"], kw["limit"]), (3, 5))

    def test_search_calendars_get_delegate(self):
        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                return_value=_payload("search")) as query:
            self.rt._control_gcal("search dentist visit --days 14")
        self.assertEqual(query.call_args[0], ("search",))
        self.assertEqual(query.call_args[1]["query"],
                         "dentist visit")
        self.assertEqual(query.call_args[1]["days"], 14)
        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                return_value={"ok": True, "action": "calendars",
                              "rows": [{"id": "primary",
                                        "name": "Me",
                                        "primary": True}],
                              "count": 1}) as query:
            out = self.rt._control_gcal("calendars")
        self.assertEqual(query.call_args[0], ("calendars",))
        self.assertIn("Me (primary)", out)
        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                return_value={"ok": True, "action": "get",
                              "row": {"id": "e1",
                                      "title": "Dentist",
                                      "start": "2026-12-27",
                                      "all_day": True,
                                      "location": None}}) as query:
            out = self.rt._control_gcal("get e1")
        self.assertEqual(query.call_args[1]["event_id"], "e1")
        self.assertIn("Dentist", out)

    def test_garbage_and_unknown_flags_refuse_named(self):
        for tail in ("agenda 1.5", "agenda true", "agenda 3 4",
                     "agenda --limit x", "agenda --bogus 1",
                     "search", "get", "get e1 e2",
                     "get e1 --days 2", "teleport"):
            out = self.rt._control_gcal(tail)
            self.assertIn("usage", out, tail)

    def test_out_of_range_days_is_composition_bad_input(self):
        out = self.rt._control_gcal("agenda 99")
        self.assertIn("days must be between 1 and 31", out)

    def test_non_add_writes_write_gate_add_preserved(self):
        for verb in ("delete", "update", "cancel", "create"):
            out = self.rt._control_gcal(verb + " e1")
            self.assertIn("confirm-gated", out, verb)
        out = self.rt._control_gcal(
            "add Dentist | 2026-10-10 14:00 | 60")
        self.assertEqual(
            out, "added:Dentist | 2026-10-10 14:00 | 60")

    def test_not_connected_named_not_empty_agenda(self):
        with mock.patch.object(
                _Runtime, "_chat_connector",
                side_effect=_ConnectorsChatError(
                    "gcalendar is not connected")):
            out = self.rt._control_gcal("agenda")
        self.assertIn("not connected", out)
        self.assertNotIn("nothing on", out)


if __name__ == "__main__":
    unittest.main()
