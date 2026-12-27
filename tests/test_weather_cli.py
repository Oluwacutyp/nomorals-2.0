"""Weather CLI door over weather_query (places/calendar pattern).

Fixture only — no network: the composition is mocked and the
refusals are exercised directly.  The CLI must delegate to
``weather_query`` (identical honesty to chat/HTTP/brain), never
answer for a silent default city, refuse garbage by field
without echoing it, and keep the cmdline exit contract
(0 ok, 1 failed, 2 usage/bad_input).
"""

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from nomorals.cmdline.commands.weather import _cmd_weather


def _args(action="status", rest=(), **flags):
    base = {"weather_action": action,
            "weather_rest": list(rest), "days": None,
            "units": None, "json": False}
    base.update(flags)
    return argparse.Namespace(**base)


def _run(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = _cmd_weather(args, None)
    return code, out.getvalue(), err.getvalue()


class HandlerTests(unittest.TestCase):
    def test_status_json_names_default_state(self):
        payload = {"ok": True, "action": "status",
                   "text": "weather sources (all keyless)"}
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch(
                    "nomorals.agents.weather.weather_query",
                    return_value=payload) as query:
            code, out, err = _run(_args(json=True))
        self.assertEqual(code, 0, err)
        query.assert_called_once_with("status")
        body = json.loads(out)
        self.assertIsNone(body["default_place"])
        self.assertEqual(body["default_place_source"],
                         "none configured")

    def test_no_place_no_default_refuses_no_silent_city(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch(
                    "nomorals.agents.weather.weather_query") as q:
            code, out, _err = _run(_args("now", json=True))
        self.assertEqual(code, 2)
        q.assert_not_called()
        body = json.loads(out)
        self.assertEqual(body["error_kind"], "bad_input")
        self.assertIn("no silent default city", body["error"])

    def test_env_default_place_named_not_silent(self):
        payload = {"ok": True, "action": "now",
                   "text": "Lagos: sunny"}
        with mock.patch.dict(
                os.environ,
                {"DEVON_WEATHER_PLACE": "Lagos"}, clear=True), \
                mock.patch(
                    "nomorals.agents.weather.weather_query",
                    return_value=payload) as query:
            code, out, err = _run(_args("now"))
        self.assertEqual(code, 0, err)
        query.assert_called_once_with(
            "now", place="Lagos", days=3, units="imperial")
        self.assertIn("default place from env", out)

    def test_multiword_place_and_forecast_flags_delegate(self):
        payload = {"ok": True, "action": "forecast",
                   "text": "New York outlook"}
        with mock.patch(
                "nomorals.agents.weather.weather_query",
                return_value=payload) as query:
            code, _out, err = _run(_args(
                "forecast", ("New", "York"), days="5",
                units="metric"))
        self.assertEqual(code, 0, err)
        query.assert_called_once_with(
            "forecast", place="New York", days=5,
            units="metric")

    def test_garbage_days_units_refuse_without_echo(self):
        for flags in ({"days": "99"}, {"days": "1.5"},
                      {"days": "true"}, {"units": "kelvin-SECRET"}):
            with mock.patch(
                    "nomorals.agents.weather.weather_query") as q:
                code, _out, err = _run(_args(
                    "forecast", ("Lagos",), **flags))
            self.assertEqual(code, 2, flags)
            q.assert_not_called()
            self.assertIn("bad_input:", err)
            self.assertNotIn("SECRET", err)

    def test_unknown_action_and_extra_words_refuse(self):
        code, _out, err = _run(_args("teleport-SECRET", ("Lagos",)))
        self.assertEqual(code, 2)
        self.assertIn("bad_input: action", err)
        self.assertNotIn("SECRET", err)
        code, _out, err = _run(_args("status", ("extra",)))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm weather", err)
        code, _out, err = _run(_args("now", ("Lagos",), days="3"))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm weather", err)

    def test_alerts_coverage_and_upstream_exit_codes(self):
        payload = {"ok": True, "action": "alerts",
                   "coverage": "none",
                   "text": "alert source covers the US only"}
        with mock.patch(
                "nomorals.agents.weather.weather_query",
                return_value=payload):
            code, out, _err = _run(_args("alerts", ("Lagos",)))
        self.assertEqual(code, 0)
        self.assertIn("US only", out)
        payload = {"ok": False, "error_kind": "upstream",
                   "error": "every weather source is down",
                   "text": "weather: every weather source is down"}
        with mock.patch(
                "nomorals.agents.weather.weather_query",
                return_value=payload):
            code, _out, err = _run(_args("now", ("Lagos",)))
        self.assertEqual(code, 1)
        self.assertIn("source is down", err)

    def test_tz_garbage_refuses_without_echo(self):
        code, _out, err = _run(_args(
            "tz", ("SECRETWHEN", "UTC", "Europe/London")))
        self.assertEqual(code, 2)
        self.assertIn("bad_input: when", err)
        self.assertNotIn("SECRETWHEN", err)
        code, _out, err = _run(_args(
            "tz", ("2026-12-27", "15:00", "Nope/Zone", "UTC")))
        self.assertEqual(code, 2)
        self.assertIn("bad_input: from_zone", err)
        self.assertNotIn("Nope/Zone", err)

    def test_tz_convert_date_time_tokens(self):
        code, out, err = _run(_args(
            "tz", ("2026-12-27", "15:00", "UTC",
                   "Europe/London")))
        self.assertEqual(code, 0, err)
        self.assertIn("UTC", out)
        self.assertIn("15:00 GMT", out)


class WiringTests(unittest.TestCase):
    def test_parser_index_alias_and_lazy_parse(self):
        from nomorals.cmdline.parser import (CLI_ALIASES,
                                             command_index,
                                             parse_cli_args)

        self.assertEqual(CLI_ALIASES["weather"], ["wx"])
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(names.count("weather"), 1)
        ns = parse_cli_args(
            ["weather", "forecast", "New", "York",
             "--days", "5", "--units", "metric", "--json"])
        self.assertEqual(ns.command, "weather")
        self.assertEqual(ns.weather_action, "forecast")
        self.assertEqual(ns.weather_rest, ["New", "York"])
        self.assertEqual(ns.days, "5")
        self.assertEqual(ns.units, "metric")
        self.assertTrue(ns.json)

    def test_dispatch_spec_needs_no_context(self):
        from nomorals.cmdline.dispatch import _COMMANDS
        from nomorals.cmdline.parser import command_index

        self.assertIn("weather", _COMMANDS)
        self.assertFalse(_COMMANDS["weather"].needs_context)
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(
            sorted(set(names) - set(_COMMANDS)), [])


if __name__ == "__main__":
    unittest.main()
