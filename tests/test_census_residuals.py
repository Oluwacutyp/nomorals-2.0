"""Census residuals R1/R2: 47-byte bound check, >10 truncation named.

Lane C follow-up to the census/reachability audit at main
39a40941 (Wave 224), separate test file so it does not overlap
PR #370's tests/test_census_reachability.py:

* R1: menus.render_telegram checked Telegram's raw 64-byte
  callback ceiling, so a 48-64 byte payload passed the render
  and then bust the adapter's 47-byte signed budget (64 minus
  the 17-byte HMAC stamp), sinking the whole keyboard.  The
  bound check is now 47 and over-budget buttons are omitted
  by name, never silently.
* R2: the bound interactive spec truncates at WA_LIST_MAX=10
  actions; actions past 10 are not registered, so they cannot
  ride wire-id indirection and have no tap authority.  They
  are now named in the spec meta and in every render's
  omitted/gaps, with the numbered fallback carrying them.
* docs/SURFACE_PARITY.md: the wave-26 805x13 matrix is
  relabelled historical; the live matrix is 1016x13.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIGNED_CALLBACK_LIMIT = 47


def _menu(ids):
    from nomorals.arena.menus import Menu, MenuAction

    return Menu(
        id="census-residuals",
        title="Census residuals",
        actions=[MenuAction(id=i, label=f"Go {n}",
                            command="arena_home")
                 for n, i in enumerate(ids)],
    )


class SignedBudgetTests(unittest.TestCase):
    def test_tg_callback_max_is_signed_budget(self):
        from nomorals.arena import menus
        from nomorals.social.chat import interactive as ix

        self.assertEqual(menus.TG_CALLBACK_MAX,
                         SIGNED_CALLBACK_LIMIT)
        self.assertEqual(ix.CALLBACK_PAYLOAD_LIMIT,
                         SIGNED_CALLBACK_LIMIT)

    def test_unbound_48_to_64_byte_payload_omitted_named(self):
        from nomorals.arena.menus import render_telegram

        # arena:<42 chars> = 48 bytes: passed the old 64 check,
        # busts the 47-byte signed budget.
        long_id = "x" * 42
        menu = _menu(["home", long_id])
        rendered = render_telegram(menu)
        buttons = [b for row in rendered["keyboard"] for b in row]
        self.assertEqual(len(buttons), 1)
        self.assertEqual(rendered["omitted"], [long_id])
        self.assertEqual(
            rendered["omitted_details"][0]["reason"],
            "over_signed_budget")
        self.assertTrue(any(long_id in gap
                            for gap in rendered["gaps"]))

    def test_bound_long_ids_still_keep_every_button(self):
        from nomorals.arena.menus import bind_menu, render_telegram

        ids = ["seasonal_join_orthodox_good_friday",
               "seasonal_equip_orthodox_good_friday"]
        menu = _menu(ids)
        bound = bind_menu(menu, tenant="t", room="r", member="m",
                          platform="telegram")
        rendered = render_telegram(menu, bound=bound)
        buttons = [b for row in rendered["keyboard"] for b in row]
        self.assertEqual(len(buttons), len(ids))
        self.assertEqual(rendered["omitted"], [])
        for button in buttons:
            self.assertLessEqual(
                len(button["callback_data"].encode("utf-8")),
                SIGNED_CALLBACK_LIMIT, button)


class TruncationNamedTests(unittest.TestCase):
    IDS = [f"seasonal_join_observance_{n:02d}_long"
           for n in range(12)]

    def test_spec_meta_names_truncated_ids(self):
        from nomorals.arena.menus import (
            WA_LIST_MAX,
            menu_interactive_spec,
            truncated_action_ids,
        )

        menu = _menu(self.IDS)
        self.assertEqual(truncated_action_ids(menu),
                         self.IDS[WA_LIST_MAX:])
        spec = menu_interactive_spec(menu)
        self.assertEqual(len(spec.all_actions()), WA_LIST_MAX)
        self.assertEqual(
            list(spec.meta["truncated_action_ids"]),
            self.IDS[WA_LIST_MAX:])

    def test_bound_telegram_omits_past_cap_by_name(self):
        from nomorals.arena.menus import (
            WA_LIST_MAX,
            bind_menu,
            render_telegram,
        )

        menu = _menu(self.IDS)
        bound = bind_menu(menu, tenant="t", room="r", member="m",
                          platform="telegram")
        rendered = render_telegram(menu, bound=bound)
        buttons = [b for row in rendered["keyboard"] for b in row]
        self.assertEqual(len(buttons), WA_LIST_MAX)
        self.assertEqual(rendered["omitted"],
                         self.IDS[WA_LIST_MAX:])
        for detail in rendered["omitted_details"]:
            self.assertIn("past_bound_spec_cap",
                          detail["reason"])
        for action_id in self.IDS[WA_LIST_MAX:]:
            self.assertTrue(any(action_id in gap
                                for gap in rendered["gaps"]))
            # Numbered fallback still carries the action.
            self.assertIn(f"Go {self.IDS.index(action_id)}",
                          rendered["text"])
        for button in buttons:
            self.assertLessEqual(
                len(button["callback_data"].encode("utf-8")),
                SIGNED_CALLBACK_LIMIT, button)

    def test_bound_short_id_past_cap_not_emitted_unregistered(self):
        from nomorals.arena.menus import bind_menu, render_telegram

        ids = [f"a{n}" for n in range(11)]
        menu = _menu(ids)
        bound = bind_menu(menu, tenant="t", room="r", member="m",
                          platform="telegram")
        rendered = render_telegram(menu, bound=bound)
        buttons = [b for row in rendered["keyboard"] for b in row]
        # a10 would fit 47 bytes in plain form but is not in the
        # registered spec: no tap authority, omitted by name.
        self.assertEqual(len(buttons), 10)
        self.assertEqual(rendered["omitted"], ["a10"])

    def test_whatsapp_render_names_truncation(self):
        from nomorals.arena.menus import WA_LIST_MAX, render_whatsapp

        menu = _menu(self.IDS)
        rendered = render_whatsapp(menu)
        self.assertEqual(len(rendered["rows"]), WA_LIST_MAX)
        self.assertEqual(rendered["omitted"],
                         self.IDS[WA_LIST_MAX:])
        self.assertTrue(rendered["gaps"])


class SurfaceParityDocTests(unittest.TestCase):
    def test_doc_relabels_wave26_matrix_historical(self):
        text = (ROOT / "docs" / "SURFACE_PARITY.md").read_text(
            encoding="utf-8")
        self.assertIn("1016 commands x 13 surfaces", text)
        self.assertIn("13,208", text)
        self.assertIn("Historical snapshot (wave-26", text)
        self.assertNotIn("Current declared matrix (wave-26", text)


if __name__ == "__main__":
    unittest.main()
