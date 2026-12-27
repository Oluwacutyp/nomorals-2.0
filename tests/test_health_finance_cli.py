"""Health/finance CLI: ``nm personal-health`` /
``nm personal-finance`` read-only doors over personal_query.

Fixture only — the composition is mocked, no store is touched.
The CLI doors must delegate to the #442 composition (identical
answers by construction, same as the HTTP doors and the #483
brain tools), refuse garbage / unknown actions / extra words
by name, surface writes as ``write_gate`` and money movement
as ``spend_gate``, and keep the cmdline exit contract (0 ok,
1 failed, 2 usage).  Distinct from ``nm health`` (write-capable
console) and ``nm finance`` (bank linking).
"""

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from nomorals.cmdline.commands.personal import (
    _cmd_personal_finance, _cmd_personal_health)
from nomorals.tools import personal_query


def _health(action="status", rest=(), **flags):
    base = {"personal_health_action": action,
            "personal_health_rest": list(rest),
            "days": None, "limit": None, "json": False}
    base.update(flags)
    return argparse.Namespace(**base)


def _finance(action="status", rest=(), **flags):
    base = {"personal_finance_action": action,
            "personal_finance_rest": list(rest),
            "period": None, "category": None, "query": None,
            "mandate_id": None, "days": None, "limit": None,
            "json": False}
    base.update(flags)
    return argparse.Namespace(**base)


def _run(fn, args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = fn(args, None)
    return code, out.getvalue(), err.getvalue()


class HealthHandlerTests(unittest.TestCase):
    def test_status_delegates_only_provided_params(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action,
                    "source": "health organ", "text": "all well"}

        with mock.patch.object(personal_query, "health_query",
                               fake):
            code, out, err = _run(_cmd_personal_health,
                                  _health())
        self.assertEqual(code, 0, err)
        self.assertEqual(seen, {"action": "status", "kw": {}})
        self.assertIn("all well", out)

    def test_search_words_and_flags_pass_through(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action, "rows": []}

        with mock.patch.object(personal_query, "health_query",
                               fake):
            code, out, _err = _run(
                _cmd_personal_health,
                _health("search", ("sleep", "quality"),
                        days="7", limit="5", json=True))
        self.assertEqual(code, 0)
        self.assertEqual(seen["kw"], {"text": "sleep quality",
                                      "days": 7, "limit": 5})
        self.assertTrue(json.loads(out)["ok"])

    def test_write_verb_refuses_write_gate_untouched(self):
        # Real composition: gate fires before any organ touch.
        code, out, _err = _run(
            _cmd_personal_health,
            _health("log", ("slept", "well"), json=True))
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["error_kind"], "write_gate")

    def test_unknown_and_extra_words_are_usage(self):
        code, _out, err = _run(_cmd_personal_health,
                               _health("teleport"))
        self.assertEqual(code, 2)
        self.assertIn("teleport", err)
        code, _out, err = _run(
            _cmd_personal_health,
            _health("status", ("extra",)))
        self.assertEqual(code, 2)
        self.assertIn("usage: nm personal-health", err)
        code, _out, _err = _run(
            _cmd_personal_health,
            _health("summary", ("extra",)))
        self.assertEqual(code, 2)

    def test_garbage_days_limit_refuse_named(self):
        for flags in ({"days": "1.5"}, {"days": "true"},
                      {"limit": "x"}):
            code, _out, err = _run(
                _cmd_personal_health,
                _health("summary", **flags))
            self.assertEqual(code, 2, flags)
            self.assertIn("must be an integer", err)

    def test_negative_days_is_composition_bad_input(self):
        code, out, _err = _run(
            _cmd_personal_health,
            _health("summary", days="-1", json=True))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["error_kind"],
                         "bad_input")


class FinanceHandlerTests(unittest.TestCase):
    def test_summary_flags_pass_only_provided(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action,
                    "source": "personal finance ledger"}

        with mock.patch.object(personal_query,
                               "personal_finance_query", fake):
            code, _out, err = _run(
                _cmd_personal_finance,
                _finance("summary", period="week",
                         category="food"))
        self.assertEqual(code, 0, err)
        self.assertEqual(seen["kw"], {"period": "week",
                                      "category": "food"})

    def test_search_words_become_query(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action, "rows": []}

        with mock.patch.object(personal_query,
                               "personal_finance_query", fake):
            code, _out, _err = _run(
                _cmd_personal_finance,
                _finance("search", ("fuel",), limit="3"))
        self.assertEqual(code, 0)
        self.assertEqual(seen["kw"],
                         {"query": "fuel", "limit": 3})

    def test_mandate_word_and_conflict_refusal(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action}

        with mock.patch.object(personal_query,
                               "personal_finance_query", fake):
            code, _out, _err = _run(
                _cmd_personal_finance,
                _finance("mandate", ("m-1",)))
        self.assertEqual(code, 0)
        self.assertEqual(seen["kw"], {"mandate_id": "m-1"})
        code, _out, _err = _run(
            _cmd_personal_finance,
            _finance("mandate", ("m-1",), mandate_id="m-2"))
        self.assertEqual(code, 2)

    def test_write_and_spend_gates_untouched(self):
        for action, kind in (("log", "write_gate"),
                             ("digest", "write_gate"),
                             ("send", "spend_gate"),
                             ("trade", "spend_gate"),
                             ("unlock", "spend_gate")):
            code, out, _err = _run(
                _cmd_personal_finance,
                _finance(action, json=True))
            self.assertEqual(code, 1, action)
            self.assertEqual(json.loads(out)["error_kind"],
                             kind, action)

    def test_unknown_extra_and_garbage_are_usage(self):
        code, _out, err = _run(_cmd_personal_finance,
                               _finance("teleport"))
        self.assertEqual(code, 2)
        self.assertIn("teleport", err)
        code, _out, _err = _run(
            _cmd_personal_finance,
            _finance("budgets", ("extra",)))
        self.assertEqual(code, 2)
        code, _out, err = _run(
            _cmd_personal_finance,
            _finance("recurring", days="1.5"))
        self.assertEqual(code, 2)
        self.assertIn("must be an integer", err)

    def test_zero_days_is_composition_bad_input(self):
        # Falsy window never widens (composition guard).
        code, out, _err = _run(
            _cmd_personal_finance,
            _finance("recurring", days="0", json=True))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["error_kind"],
                         "bad_input")


class WiringTests(unittest.TestCase):
    def test_parser_index_alias_and_lazy_parse(self):
        from nomorals.cmdline.parser import (CLI_ALIASES,
                                             command_index,
                                             parse_cli_args)

        self.assertEqual(CLI_ALIASES["personal-health"], [])
        self.assertEqual(CLI_ALIASES["personal-finance"], [])
        names = [name for name, _a, _h in command_index()]
        self.assertEqual(names.count("personal-health"), 1)
        self.assertEqual(names.count("personal-finance"), 1)
        ns = parse_cli_args(
            ["personal-health", "search", "sleep",
             "--days", "7"])
        self.assertEqual(ns.command, "personal-health")
        self.assertEqual(ns.personal_health_action, "search")
        self.assertEqual(ns.personal_health_rest, ["sleep"])
        self.assertEqual(ns.days, "7")
        ns = parse_cli_args(
            ["personal-finance", "search", "fuel",
             "--limit", "3", "--json"])
        self.assertEqual(ns.command, "personal-finance")
        self.assertEqual(ns.personal_finance_action, "search")
        self.assertEqual(ns.personal_finance_rest, ["fuel"])
        self.assertTrue(ns.json)

    def test_dispatch_specs_need_no_context_and_census(self):
        from nomorals.cmdline.dispatch import _COMMANDS
        from nomorals.cmdline.parser import command_index

        for name in ("personal-health", "personal-finance"):
            self.assertIn(name, _COMMANDS)
            self.assertFalse(_COMMANDS[name].needs_context)
        index = command_index()
        names = [name for name, _a, _h in index]
        # Deliberate census: 254 -> 258 commands (calendar +
        # places + personal-health/finance landed together),
        # aliases unchanged at 131.
        self.assertEqual(len(names), 258)
        self.assertEqual(
            sum(len(a) for _n, a, _h in index), 131)
        self.assertEqual(len(_COMMANDS), 258)
        self.assertEqual(
            sorted(set(names) - set(_COMMANDS)), [])
        self.assertEqual(
            sorted(set(_COMMANDS) - set(names)), [])


if __name__ == "__main__":
    unittest.main()
