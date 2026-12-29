"""Census/reachability pins: declared surfaces must stay reachable.

Lane C audit at main 39a40941 (Wave 224). These pins tie the
declared census (tests/registry_census.py) to the live catalogs
and to the last-mile renderers where declared actions used to
die silently:

* arena dynamic ids (seasonal_join_<observance> is 34 bytes)
  bust the 47-byte signed Telegram callback budget in their
  plain form; bound menus must ride by indirection and keep
  every button;
* native ``seasonal:`` payloads must pass both the binding
  prefix list and the control callback gate (wave-56 they were
  wired in binding/hub but gated out at runtime);
* the plain-word parity matrix must cover exactly the control
  census across every surface, with no missing cells in the
  declared model;
* media declared surface counts (module tree) are pinned so a
  silent deletion/rename shows up as a census move, not drift.

Counts move only as deliberate, evidenced pin updates in the
same change that moves the surface.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Declared census recounted at main 8d0f72fe (drain rebase of
# Wave 224 lane, originally 39a40941 / TOOL_CENSUS 1187), mirrored from
# tests/registry_census.py so a pin edit there without a
# reachability re-check fails here.
EXPECTED_TOOL_CENSUS = 1223
EXPECTED_CONTROL_CENSUS = 1344  # +7 skilldoctor stack owner commands (skilldoctor/intake/xread/vidprompt/promptgallery/calldesk/fakecall), recounted activelearn landing
EXPECTED_PUBLIC_CENSUS = 877
EXPECTED_SURFACES = 13
EXPECTED_MEDIA_PY = 549  # +director/vidprompt.py +director/promptgallery.py +director/talkthrough.py
SIGNED_CALLBACK_LIMIT = 47


class CensusPinTests(unittest.TestCase):
    def test_registry_census_constants(self):
        from tests.registry_census import (
            CONTROL_COMMAND_CENSUS,
            PUBLIC_COMMAND_CENSUS,
            TOOL_CENSUS,
        )

        self.assertEqual(TOOL_CENSUS, EXPECTED_TOOL_CENSUS)
        self.assertEqual(CONTROL_COMMAND_CENSUS,
                         EXPECTED_CONTROL_CENSUS)
        self.assertEqual(PUBLIC_COMMAND_CENSUS,
                         EXPECTED_PUBLIC_CENSUS)
        self.assertLessEqual(PUBLIC_COMMAND_CENSUS,
                             CONTROL_COMMAND_CENSUS)

    def test_control_catalog_matches_census(self):
        from nomorals.social.chat import control

        self.assertEqual(len(control.CONTROL_COMMANDS),
                         EXPECTED_CONTROL_CENSUS)
        self.assertEqual(len(control.PUBLIC_COMMANDS),
                         EXPECTED_PUBLIC_CENSUS)
        self.assertTrue(
            set(control.PUBLIC_COMMANDS)
            <= set(control.CONTROL_COMMANDS))


class ArenaReachabilityTests(unittest.TestCase):
    def test_bound_long_ids_keep_every_tg_button(self):
        from nomorals.arena.menus import (
            Menu,
            MenuAction,
            bind_menu,
            render_telegram,
        )

        long_ids = [
            "seasonal_join_orthodox_good_friday",
            "seasonal_equip_orthodox_good_friday",
            "carnival_ball_guest_pick_long_name_x",
        ]
        menu = Menu(
            id="census",
            title="Census",
            actions=[MenuAction(id=i, label=i, command="arena_home")
                     for i in long_ids],
        )
        bound = bind_menu(menu, tenant="t", room="r", member="m",
                          platform="telegram")
        rendered = render_telegram(menu, bound=bound)
        buttons = [b for row in rendered["keyboard"] for b in row]
        self.assertEqual(len(buttons), len(long_ids))
        for button in buttons:
            self.assertLessEqual(
                len(button["callback_data"].encode("utf-8")),
                SIGNED_CALLBACK_LIMIT,
                button,
            )

    def test_declared_menus_render_bound_within_budget(self):
        from nomorals.arena.menus import (
            MENUS,
            bind_menu,
            build_menu,
            render_telegram,
        )

        for menu_id in MENUS:
            menu = build_menu(menu_id)
            if not menu.actions:
                continue
            bound = bind_menu(menu, tenant="t", room="r",
                              member="m", platform="telegram")
            rendered = render_telegram(menu, bound=bound)
            buttons = [b for row in rendered["keyboard"]
                       for b in row]
            # WA list cap truncates the bound spec at 10; TG must
            # never silently lose a declared action at or under
            # that cap, and every emitted payload fits signed.
            self.assertEqual(
                len(buttons), min(len(menu.actions), 10), menu_id)
            for button in buttons:
                self.assertLessEqual(
                    len(button["callback_data"].encode("utf-8")),
                    SIGNED_CALLBACK_LIMIT,
                    (menu_id, button),
                )

    def test_seasonal_native_payload_not_gated_out(self):
        from nomorals.arena.binding import (
            _DEPARTMENT_PAYLOAD_PREFIXES,
        )
        from nomorals.social.chat.control import callback_may_run

        self.assertIn("seasonal:", _DEPARTMENT_PAYLOAD_PREFIXES)
        self.assertTrue(
            callback_may_run("seasonal:seasonal_next", False))
        self.assertTrue(callback_may_run(
            "arena:seasonal_join_orthodox_good_friday", False))


class PlainWordParityTests(unittest.TestCase):
    def test_matrix_covers_control_census_all_surfaces(self):
        from nomorals.social.chat.parity import (
            SURFACES,
            build_matrix,
        )

        self.assertEqual(len(SURFACES), EXPECTED_SURFACES)
        matrix = build_matrix()
        self.assertEqual(len(matrix.commands),
                         EXPECTED_CONTROL_CENSUS)
        self.assertEqual(len(matrix.cells),
                         EXPECTED_CONTROL_CENSUS
                         * EXPECTED_SURFACES)
        self.assertEqual(matrix.completeness_errors(), ())
        self.assertEqual(matrix.counts()["missing"], 0)


class MediaReachabilityTests(unittest.TestCase):
    def test_media_module_tree_census(self):
        media_py = list((ROOT / "nomorals" / "media").rglob("*.py"))
        self.assertEqual(len(media_py), EXPECTED_MEDIA_PY)

    def test_media_entry_surfaces_exist(self):
        for rel in (
            "nomorals/cmdline/commands/media.py",
            "nomorals/agents/partner/runtime_media.py",
            "nomorals/community/media_tools.py",
            "nomorals/media/PARITY.md",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)


if __name__ == "__main__":
    unittest.main()
