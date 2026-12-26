"""Health/finance chat: /personal_health + /personal_finance.

Fixture only — the composition is mocked for reads, real for
gate/bad_input refusals; no store is touched.  The chat doors
must delegate to the #442 composition (identical answers to
the HTTP #442 / brain #483 / CLI #495 doors), refuse garbage /
unknown verbs and flags / extra words by name, surface writes
as ``write_gate`` and money movement as ``spend_gate`` before
any store, and stay owner-only (absent from PUBLIC_COMMANDS,
personal scope, private-lane reply).  The owner's write doors
(/health log/meal/exercise, /spend, /budget) and the market
door (/finance) are unchanged and separate; path/exercise
never ride this door; tracking only, never diagnosis.
"""

import unittest
from unittest import mock

from nomorals.agents.partner.runtime_live import RuntimeLiveMixin
from nomorals.social.chat.control import (
    COMMAND_DETAILS, CONTROL_COMMANDS, LIST_GROUPS,
    LIST_ONELINERS, PUBLIC_COMMANDS, command_scope,
    private_reply_required)
from nomorals.tools import personal_query


class _Runtime(RuntimeLiveMixin):
    pass


class RegistrationTests(unittest.TestCase):
    def test_registered_owner_only_private_lane(self):
        for kind in ("personal_health", "personal_finance"):
            self.assertIn(kind, CONTROL_COMMANDS)
            self.assertNotIn(kind, PUBLIC_COMMANDS)
            self.assertEqual(command_scope(kind), "personal")
            self.assertTrue(private_reply_required(kind))
            self.assertIn(kind, COMMAND_DETAILS)
            self.assertIn(kind, LIST_ONELINERS)
            grouped = [k for _g, kinds in LIST_GROUPS
                       for k in kinds if k == kind]
            self.assertEqual(grouped, [kind], kind)
        # Existing doors untouched: /health writes and the
        # /finance market door keep their own verbs.
        self.assertIn("health", CONTROL_COMMANDS)
        self.assertIn("finance", CONTROL_COMMANDS)


class HealthChatTests(unittest.TestCase):
    def setUp(self):
        self.rt = _Runtime()

    def test_bare_and_summary_delegate_only_provided(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action,
                    "source": "health organ", "text": "all well"}

        with mock.patch.object(personal_query, "health_query",
                               fake):
            out = self.rt._control_personal(
                "", kind="personal_health")
        self.assertEqual(seen, {"action": "status", "kw": {}})
        self.assertIn("health organ", out)
        self.assertIn("all well", out)
        with mock.patch.object(personal_query, "health_query",
                               fake):
            self.rt._control_personal(
                "summary --days 7 --limit 5",
                kind="personal_health")
        self.assertEqual(seen["action"], "summary")
        self.assertEqual(seen["kw"], {"days": 7, "limit": 5})

    def test_search_words_become_text(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action, "rows": []}

        with mock.patch.object(personal_query, "health_query",
                               fake):
            out = self.rt._control_personal(
                "search sleep quality --days 14",
                kind="personal_health")
        self.assertEqual(seen["kw"],
                         {"text": "sleep quality", "days": 14})
        self.assertIn('"rows": []', out)

    def test_write_verbs_refuse_write_gate_untouched(self):
        # Real composition: gate fires before any organ touch,
        # whatever words (incl. a path) follow the verb.
        for tail in ("log slept well", "meal /tmp/photo.jpg",
                     "form analyze /tmp/v.mp4 squat",
                     "exercise thought_record x=1",
                     "route headache", "visited doctor said rest"):
            out = self.rt._control_personal(
                tail, kind="personal_health")
            self.assertIn("write_gate", out, tail)

    def test_garbage_unknown_and_extra_refuse_named(self):
        for tail in ("teleport", "status extra",
                     "status --days 7", "summary extra",
                     "summary --days 1.5", "summary --days true",
                     "summary --bogus 1", "summary --days",
                     "summary --days 7 --days 8", "search",
                     "ask", "summary --path /tmp/x"):
            out = self.rt._control_personal(
                tail, kind="personal_health")
            self.assertIn("usage", out, tail)
        out = self.rt._control_personal(
            "teleport", kind="personal_health")
        self.assertIn("teleport", out)

    def test_negative_days_is_composition_bad_input(self):
        out = self.rt._control_personal(
            "summary --days -1", kind="personal_health")
        self.assertIn("bad_input", out)


class FinanceChatTests(unittest.TestCase):
    def setUp(self):
        self.rt = _Runtime()

    def test_summary_and_budgets_delegate(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action,
                    "source": "personal finance ledger",
                    "text": "ledger answer"}

        with mock.patch.object(
                personal_query, "personal_finance_query", fake):
            out = self.rt._control_personal(
                "summary --period week --category food",
                kind="personal_finance")
        self.assertEqual(seen["kw"], {"period": "week",
                                      "category": "food"})
        self.assertIn("personal finance ledger", out)
        with mock.patch.object(
                personal_query, "personal_finance_query", fake):
            self.rt._control_personal(
                "budgets", kind="personal_finance")
        self.assertEqual(seen, {"action": "budgets", "kw": {}})

    def test_search_mandate_recurring_delegate(self):
        seen = {}

        def fake(action, **kw):
            seen.update(action=action, kw=kw)
            return {"ok": True, "action": action, "rows": []}

        cases = (("search fuel station --limit 3",
                  {"query": "fuel station", "limit": 3}),
                 ("mandate m-1", {"mandate_id": "m-1"}),
                 ("recurring --days 14", {"days": 14}),
                 ("subscriptions", {}))
        for tail, kw in cases:
            with mock.patch.object(
                    personal_query, "personal_finance_query",
                    fake):
                self.rt._control_personal(
                    tail, kind="personal_finance")
            self.assertEqual(seen["kw"], kw, tail)

    def test_write_and_spend_gates_untouched(self):
        for tail, kind_name in (
                ("log 5k transport", "write_gate"),
                ("set food 50k", "write_gate"),
                ("digest", "write_gate"),
                ("balances", "write_gate"),
                ("send 5k to Ada", "spend_gate"),
                ("trade BTC", "spend_gate"),
                ("unlock vault", "spend_gate"),
                ("issue mandate", "spend_gate")):
            out = self.rt._control_personal(
                tail, kind="personal_finance")
            self.assertIn(kind_name, out, tail)

    def test_garbage_unknown_and_extra_refuse_named(self):
        for tail in ("teleport", "status extra",
                     "budgets extra", "budgets --days 7",
                     "summary --days 7", "recurring --days 1.5",
                     "recurring --days true", "search",
                     "mandate", "mandate m-1 m-2",
                     "summary --bogus x"):
            out = self.rt._control_personal(
                tail, kind="personal_finance")
            self.assertIn("usage", out, tail)

    def test_zero_days_is_composition_bad_input(self):
        # Falsy window never widens (composition guard).
        out = self.rt._control_personal(
            "recurring --days 0", kind="personal_finance")
        self.assertIn("bad_input", out)


if __name__ == "__main__":
    unittest.main()
