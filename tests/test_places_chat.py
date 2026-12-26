"""Places chat door: /places /food /hotels over places_query.

The handler delegates to the composition (identical answers to
the HTTP/brain/CLI doors); these tests pin the chat parsing,
the owner-only scope, and that booking/policy refusals surface
unchanged. Provider is never touched: status and refusals run
before any provider construction, and search cases monkeypatch
the composition seam.
"""

from __future__ import annotations

import unittest
from unittest import mock

from nomorals.agents.partner.runtime_live import RuntimeLiveMixin
from nomorals.social.chat import control
from nomorals.tools import places as places_mod


class _Runtime(RuntimeLiveMixin):
    pass


class TestPlacesChat(unittest.TestCase):
    def setUp(self):
        self.rt = _Runtime()

    def test_registered_owner_only(self):
        for kind in ("places", "food", "hotels"):
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertNotIn(kind, control.PUBLIC_COMMANDS)
            self.assertEqual(control.command_scope(kind),
                             "personal")
            self.assertFalse(control.caller_may_run(kind, False))
            self.assertTrue(control.caller_may_run(kind, True))
            page = control.COMMAND_DETAILS[kind]
            for key in ("what", "usage", "example"):
                self.assertTrue(page[key].strip(), (kind, key))
            self.assertTrue(
                control.LIST_ONELINERS[kind].strip())
        grouped = [k for _t, kinds in control.LIST_GROUPS
                   for k in kinds]
        for kind in ("places", "food", "hotels"):
            self.assertEqual(grouped.count(kind), 1)

    def test_status_and_home_touch_nothing(self):
        for tail in ("", "status", "home"):
            out = self.rt._control_places(tail)
            self.assertIn("places:", out)
            self.assertIn("booking not wired", out)

    def test_status_extra_words_refuse(self):
        out = self.rt._control_places("status please")
        self.assertIn("takes no arguments", out)

    def test_booking_spend_gate(self):
        out = self.rt._control_places("book a hotel in Lagos")
        self.assertIn("finance capability gate", out)

    def test_category_search_delegates(self):
        seen = {}

        def fake(action="status", **kw):
            seen.update(action=action, **kw)
            return {"ok": True, "action": action,
                    "category": action, "query": kw["query"],
                    "near": kw["near"], "search_text": "x",
                    "rows": [], "count": 0, "has_more": False,
                    "offset": 0, "source": "s", "rung": "r"}

        with mock.patch.object(places_mod, "places_query",
                               fake):
            out = self.rt._control_places("food suya in Lekki")
        self.assertEqual(seen["action"], "food")
        self.assertEqual(seen["query"], "suya")
        self.assertEqual(seen["near"], "Lekki")
        self.assertIn("empty", out)

    def test_alias_doors_bare_tail_is_near(self):
        seen = {}

        def fake(action="status", **kw):
            seen.update(action=action, **kw)
            return {"ok": False, "error": "nope"}

        with mock.patch.object(places_mod, "places_query",
                               fake):
            self.rt._control_places("Lekki", kind="food")
            self.assertEqual(
                (seen["action"], seen["query"], seen["near"]),
                ("food", "", "Lekki"))
            self.rt._control_places("Eko in Lagos",
                                    kind="hotels")
            self.assertEqual(
                (seen["action"], seen["query"], seen["near"]),
                ("hotel", "Eko", "Lagos"))

    def test_free_text_and_flags(self):
        seen = {}

        def fake(action="status", **kw):
            seen.update(action=action, **kw)
            return {"ok": False, "error": "nope"}

        with mock.patch.object(places_mod, "places_query",
                               fake):
            self.rt._control_places(
                "Eko Hotel in Lagos --limit 5 --offset 2")
        self.assertEqual(seen["action"], "search")
        self.assertEqual(seen["query"], "Eko Hotel")
        self.assertEqual(seen["near"], "Lagos")
        self.assertEqual((seen["limit"], seen["offset"]),
                         (5, 2))

    def test_garbage_flags_refuse_named(self):
        self.assertIn("unknown flag",
                      self.rt._control_places(
                          "food in Lekki --bogus 1"))
        self.assertIn("--limit needs a whole number",
                      self.rt._control_places(
                          "food in Lekki --limit 1.5"))


if __name__ == "__main__":
    unittest.main()
