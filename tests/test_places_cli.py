"""Places slice 4: ``nm places`` CLI door over places_query.

Fixture only — no network: live search is exercised through
the owner-policy-off refusal, never a real provider.  The CLI
door must delegate to the slice-1 composition (identical
answers by construction, same as the #428 HTTP door and the
#476 brain tool), refuse garbage / unknown actions / extra
words by name, surface booking as ``spend_gate``, and keep
the cmdline exit contract (0 ok, 1 failed, 2 usage).
"""

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from nomorals.cmdline.commands.places import _cmd_places


def _args(action="status", rest=(), **flags):
    base = {"places_action": action, "places_rest": list(rest),
            "category": None, "near": None, "limit": None,
            "offset": None, "json": False}
    base.update(flags)
    return argparse.Namespace(**base)


def _run(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = _cmd_places(args, None)
    return code, out.getvalue(), err.getvalue()


class HandlerTests(unittest.TestCase):
    def test_status_touches_nothing_and_names_unknowns(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            code, out, err = _run(_args())
        self.assertEqual(code, 0, err)
        self.assertIn("food/cafe/hotel", out)
        self.assertIn("unknown from OSM", out)

    def test_status_json_is_the_composition_payload(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            code, out, _err = _run(_args(json=True))
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action"], "status")
        self.assertIn("rating", payload["unknown_fields"])

    def test_policy_off_search_refuses_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            code, _out, err = _run(
                _args("food", near="Lekki"))
        self.assertEqual(code, 1)
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION", err)

    def test_policy_off_json_still_parseable(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            code, out, _err = _run(
                _args("hotel", near="Lagos", json=True))
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error_kind"],
                         "not_configured")

    def test_booking_refuses_spend_gate(self):
        code, _out, err = _run(
            _args("book", ("hotel", "in", "Lagos")))
        self.assertEqual(code, 1)
        self.assertIn("finance capability gate", err)

    def test_unknown_action_is_usage_named(self):
        code, _out, err = _run(_args("teleport", ("Lekki",)))
        self.assertEqual(code, 2)
        self.assertIn("teleport", err)

    def test_extra_words_after_status_refuse(self):
        code, _out, err = _run(_args("status", ("extra",)))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm places", err)

    def test_garbage_limit_offset_refuse_named(self):
        for flags in ({"limit": "1.5"}, {"limit": "true"},
                      {"offset": "x"}):
            code, _out, err = _run(
                _args("food", near="Lekki", **flags))
            self.assertEqual(code, 2, flags)
            self.assertIn("must be an integer", err)

    def test_out_of_range_limit_is_composition_bad_input(self):
        code, out, _err = _run(
            _args("food", near="Lekki", limit="0", json=True))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["error_kind"],
                         "bad_input")

    def test_search_without_query_or_near_no_default_city(self):
        code, out, _err = _run(_args("food", json=True))
        self.assertEqual(code, 2)
        payload = json.loads(out)
        self.assertEqual(payload["error_kind"], "bad_input")
        self.assertIn("no silent default city",
                      payload["error"])


class WiringTests(unittest.TestCase):
    def test_parser_index_alias_and_lazy_parse(self):
        from nomorals.cmdline.parser import (CLI_ALIASES,
                                             command_index,
                                             parse_cli_args)

        self.assertEqual(CLI_ALIASES["places"], [])
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(names.count("places"), 1)
        ns = parse_cli_args(
            ["places", "food", "--near", "Lekki",
             "--limit", "5"])
        self.assertEqual(ns.command, "places")
        self.assertEqual(ns.places_action, "food")
        self.assertEqual(ns.near, "Lekki")
        self.assertEqual(ns.limit, "5")

    def test_dispatch_spec_needs_no_context(self):
        from nomorals.cmdline.dispatch import _COMMANDS
        from nomorals.cmdline.parser import command_index

        self.assertIn("places", _COMMANDS)
        self.assertFalse(_COMMANDS["places"].needs_context)
        # Parser census == dispatch census for this command:
        # it is in both, exactly once.
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(
            sorted(set(names) - set(_COMMANDS)), [])
        self.assertIn("places", set(names) & set(_COMMANDS))


if __name__ == "__main__":
    unittest.main()
