"""Calendar slice 4: ``nm calendar`` CLI door over calendar_query.

Fixture only — no vault/network: live reads are exercised
through a mocked composition (delegation + context identity)
and the write/usage refusals, never a real provider.  The
CLI door must delegate to the slice-1 composition (identical
answers by construction, same as the #437 HTTP door and the
#477 brain tool), refuse garbage / unknown actions / extra
words by name, surface writes as ``write_gate``, and keep
the cmdline exit contract (0 ok, 1 failed, 2 usage).
"""

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from nomorals.cmdline.commands.calendar import _cmd_calendar


def _args(action="status", rest=(), **flags):
    base = {"calendar_action": action,
            "calendar_rest": list(rest), "days": None,
            "limit": None, "offset": None,
            "calendar_id": None, "json": False}
    base.update(flags)
    return argparse.Namespace(**base)


def _run(args, context=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = _cmd_calendar(args, context)
    return code, out.getvalue(), err.getvalue()


class HandlerTests(unittest.TestCase):
    def test_status_touches_nothing_and_names_stacks(self):
        code, out, err = _run(_args())
        self.assertEqual(code, 0, err)
        self.assertIn("gcalendar", out)
        self.assertIn("content_calendar", out)
        self.assertIn("household", out)

    def test_status_json_is_the_composition_payload(self):
        code, out, _err = _run(_args(json=True))
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action"], "status")
        self.assertIn("nm calendar", payload["doors"])

    def test_write_refuses_write_gate(self):
        code, _out, err = _run(
            _args("add", ("dentist", "tomorrow")))
        self.assertEqual(code, 1)
        self.assertIn("confirm-gated", err)

    def test_unknown_action_is_usage_named(self):
        code, _out, err = _run(_args("teleport"))
        self.assertEqual(code, 2)
        self.assertIn("teleport", err)

    def test_extra_words_after_status_refuse(self):
        code, _out, err = _run(_args("status", ("extra",)))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm calendar", err)

    def test_status_with_flags_refuses_not_laundered(self):
        code, _out, err = _run(_args("status", days="7"))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm calendar", err)

    def test_garbage_days_limit_offset_refuse_named(self):
        for flags in ({"days": "1.5"}, {"days": "true"},
                      {"limit": "x"}, {"offset": "1e3"}):
            code, _out, err = _run(_args("agenda", **flags))
            self.assertEqual(code, 2, flags)
            self.assertIn("must be an integer", err)

    def test_out_of_range_days_is_composition_bad_input(self):
        code, out, _err = _run(
            _args("agenda", days="99", json=True))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["error_kind"],
                         "bad_input")

    def test_search_without_query_refuses(self):
        code, out, _err = _run(_args("search", json=True))
        self.assertEqual(code, 2)
        payload = json.loads(out)
        self.assertEqual(payload["error_kind"], "bad_input")
        self.assertIn("search needs a query",
                      payload["error"])

    def test_agenda_delegates_with_context_identity(self):
        sentinel = object()
        payload = {"ok": True, "action": "agenda",
                   "rows": [], "has_more": False}
        with mock.patch(
                "nomorals.tools.calendar_query"
                ".calendar_query",
                return_value=payload) as query:
            code, out, err = _run(
                _args("agenda", days="3", limit="5"),
                context=sentinel)
        self.assertEqual(code, 0, err)
        query.assert_called_once_with(
            "agenda", context=sentinel, days=3, limit=5)
        self.assertIn("nothing on the calendar", out)

    def test_search_words_and_get_id_delegate(self):
        payload = {"ok": False, "action": "search",
                   "error_kind": "not_configured",
                   "error": "calendar not configured: locked"}
        with mock.patch(
                "nomorals.tools.calendar_query"
                ".calendar_query",
                return_value=payload) as query:
            code, out, _err = _run(
                _args("search", ("dentist", "visit"),
                      json=True))
        self.assertEqual(code, 1)
        query.assert_called_once_with(
            "search", context=None, query="dentist visit")
        self.assertEqual(json.loads(out)["error_kind"],
                         "not_configured")
        with mock.patch(
                "nomorals.tools.calendar_query"
                ".calendar_query",
                return_value={"ok": True, "action": "get",
                              "row": {"id": "e1",
                                      "title": "Dentist",
                                      "start": "2026-12-27",
                                      "all_day": True,
                                      "location": None}}) \
                as query:
            code, out, err = _run(_args("get", ("e1",)))
        self.assertEqual(code, 0, err)
        query.assert_called_once_with(
            "get", context=None, event_id="e1")
        self.assertIn("Dentist", out)


class WiringTests(unittest.TestCase):
    def test_parser_index_alias_and_lazy_parse(self):
        from nomorals.cmdline.parser import (CLI_ALIASES,
                                             command_index,
                                             parse_cli_args)

        self.assertEqual(CLI_ALIASES["calendar"], [])
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(names.count("calendar"), 1)
        ns = parse_cli_args(
            ["calendar", "agenda", "--days", "3"])
        self.assertEqual(ns.command, "calendar")
        self.assertEqual(ns.calendar_action, "agenda")
        self.assertEqual(ns.days, "3")

    def test_dispatch_spec_needs_context_for_vault(self):
        from nomorals.cmdline.dispatch import _COMMANDS
        from nomorals.cmdline.parser import command_index

        self.assertIn("calendar", _COMMANDS)
        # Vault resolves from context, like the bridge/brain.
        self.assertTrue(_COMMANDS["calendar"].needs_context)
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(
            sorted(set(names) - set(_COMMANDS)), [])
        self.assertIn("calendar", set(names) & set(_COMMANDS))


if __name__ == "__main__":
    unittest.main()
