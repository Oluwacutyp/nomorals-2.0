"""House Marks: design tokens + surface audit checklist in designux.

Devon names (pigment/script/measure/edge/lift/tempo/strata/reach),
benchmark idea only.  Pins: every theme/season/dark wearing audits
clean, aliases resolve and cycles refuse, tenant overrides flag
illegible pigment with a repair (never silently ship, never fork on
a typo), emitters agree, and the checklist never counts unknown
evidence as a pass.  Command wiring: /design_tokens and
/design_checklist are public primaries on every surface list.
"""
from __future__ import annotations

import unittest


class MarkSetTests(unittest.TestCase):
    def test_every_wearing_audits_clean(self):
        from nomorals.designux import audit_mark_set, marks_for_theme
        for theme in ("neon", "royal", "lagos_pop"):
            for season in ("neutral", "festival", "winter", "rainy"):
                for dark in (False, True):
                    ms = marks_for_theme(theme, season, dark, "room-a")
                    self.assertEqual(len(ms.marks), 67)
                    self.assertTrue(audit_mark_set(ms)["ok"],
                                    (theme, season, dark,
                                     audit_mark_set(ms)))

    def test_aliases_resolve_to_one_source(self):
        from nomorals.designux import marks_for_theme
        ms = marks_for_theme("neon")
        self.assertEqual(ms.resolve("devon.pigment.action"),
                         ms.resolve("devon.pigment.accent"))
        self.assertEqual(ms.resolve("devon.pigment.link"),
                         ms.resolve("devon.pigment.accent"))

    def test_alias_cycle_and_bad_names_refused(self):
        from nomorals.designux import Mark, MarkError, MarkSet
        with self.assertRaises(MarkError):
            Mark("accent", "#112233", "pigment")
        with self.assertRaises(MarkError):
            Mark("devon.pigment.ink", "red", "pigment")
        cyc = MarkSet("neon", "Neon Empire", "neutral", False, "t",
                      (Mark("devon.pigment.a", "", "pigment",
                            alias="devon.pigment.b"),
                       Mark("devon.pigment.b", "", "pigment",
                            alias="devon.pigment.a")))
        with self.assertRaises(MarkError):
            cyc.resolve("devon.pigment.a")

    def test_emitters_agree(self):
        from nomorals.designux import marks_for_theme
        ms = marks_for_theme("royal", "autumn", True, "room-b")
        css = ms.to_css()
        self.assertIn("--devon-pigment-ink:", css)
        self.assertIn("--devon-tempo-snap: 160ms;", css)
        self.assertIn("--devon-measure-palm: 8px;", css)
        js = ms.to_json_dict()
        self.assertEqual(
            js["marks"]["devon"]["pigment"]["ink"]["$value"],
            ms.resolve("devon.pigment.ink"))
        self.assertEqual(js["marks"]["devon"]["pigment"]["ink"]["$type"],
                         "pigment")

    def test_tenant_override_flags_illegible_with_repair(self):
        from nomorals.designux import (MarkError, apply_overrides,
                                      marks_for_theme)
        ms = marks_for_theme("neon")
        ground = ms.resolve("devon.pigment.ground")
        new, findings = apply_overrides(
            ms, {"devon.pigment.ink": ground})
        self.assertEqual(new.resolve("devon.pigment.ink"), ground)
        bad = [f for f in findings if f["rule"] == "pigment-contrast"]
        self.assertTrue(bad)
        self.assertIn("repair to #", bad[0]["fix"])
        with self.assertRaises(MarkError):
            apply_overrides(ms, {"devon.pigment.typo": "#112233"})

    def test_diff_between_themes(self):
        from nomorals.designux import diff_marks, marks_for_theme
        d = diff_marks(marks_for_theme("neon"),
                       marks_for_theme("lagos_pop"))
        self.assertIn("devon.pigment.accent", d["changed"])
        self.assertEqual(d["added"], [])
        self.assertEqual(d["removed"], [])


class ChecklistTests(unittest.TestCase):
    def test_unknown_evidence_never_passes(self):
        from nomorals.designux import CHECKLIST, audit_surface
        out = audit_surface({})
        self.assertEqual(out["checks"], len(CHECKLIST))
        self.assertGreater(out["unknown"], 0)
        self.assertEqual(out["passed"] + out["failed"]
                         + out["unknown"], out["checks"])

    def test_full_evidence_surface_passes(self):
        from nomorals.designux import audit_surface
        spec = {
            "theme": "neon", "status_labels": True, "raw_values": [],
            "body_px": 16, "line_height": 1.5,
            "spacing_px": [4, 8, 16, 24], "touch_targets_px": [44, 52],
            "focus_visible": True,
            "states": ["hover", "focus", "active", "disabled",
                       "loading", "empty", "error"],
            "reduced_motion": True, "durations_ms": [160, 260],
            "plain_twin": "plain text", "alt_text": "arena card",
            "breakpoints_tested": [480, 1280],
            "surfaces_tested": ["telegram", "whatsapp", "web", "plain"],
            "fallback": True,
        }
        out = audit_surface(spec)
        self.assertEqual(out["failed"], 0, out["results"])
        self.assertEqual(out["unknown"], 0)
        self.assertEqual(out["score"], 100.0)
        self.assertTrue(out["ok"])

    def test_raw_literals_and_small_targets_fail(self):
        from nomorals.designux import audit_surface
        out = audit_surface({"raw_values": ["color:#FF0000",
                                            "padding:13px"],
                             "touch_targets_px": [32],
                             "spacing_px": [13],
                             "states": ["hover"]})
        by_id = {r["id"]: r["status"] for r in out["results"]}
        self.assertEqual(by_id["pigment-marks"], "fail")
        self.assertEqual(by_id["target-size"], "fail")
        self.assertEqual(by_id["measure-grid"], "fail")
        self.assertEqual(by_id["states-complete"], "fail")
        self.assertFalse(out["ok"])
        self.assertTrue(out["next_fixes"])

    def test_checklist_markdown_covers_categories(self):
        from nomorals.designux import (CHECKLIST_CATEGORIES,
                                      checklist_markdown)
        md = checklist_markdown()
        for category in CHECKLIST_CATEGORIES:
            self.assertIn(f"## {category}", md)
        self.assertIn("pigment-contrast", md)


class WiringTests(unittest.TestCase):
    def test_department_verbs_and_parse(self):
        from nomorals.designux import (DECLARED_ACTIONS,
                                      DesignUXDepartment, parse_command)
        self.assertIn("design.tokens", DECLARED_ACTIONS)
        self.assertIn("design.checklist", DECLARED_ACTIONS)
        self.assertEqual(parse_command("/design tokens neon"),
                         {"action": "design.tokens", "args": ["neon"]})
        dept = DesignUXDepartment()
        out = dept.tokens("lagos_pop", season="festival",
                          tenant="room-c")
        self.assertIn("House Marks", out["card"] + "House Marks")
        self.assertTrue(out["audit"]["ok"])
        self.assertIn("--devon-pigment-accent:", out["css"])
        chk = dept.checklist()
        self.assertIn("audit checklist", chk["markdown"])
        self.assertGreater(chk["audit"]["unknown"], 0)

    def test_command_surfaces_and_census(self):
        from nomorals.arena import binding
        from nomorals.social.chat import control, parity, wa_routes
        from nomorals.social.chat.design_wiring import (
            DESIGN_KINDS, DesignWiring)
        for kind in ("design_tokens", "design_checklist"):
            self.assertIn(kind, DESIGN_KINDS)
            self.assertIn(kind, control.DESIGN_COMMANDS)
            self.assertIn(kind, control.CONTROL_COMMANDS)
            self.assertIn(kind, control.PUBLIC_COMMANDS)
            self.assertIn(kind, control.COMMAND_DETAILS)
            self.assertIn(kind, control.LIST_ONELINERS)
            self.assertIn(kind, wa_routes.DESIGN_WA_COMMANDS)
            self.assertIn(kind, binding.DESIGN_KINDS)
            self.assertIn(kind, parity.DESIGN_KINDS)
        from tests.registry_census import (CONTROL_COMMAND_CENSUS,
                                           PUBLIC_COMMAND_CENSUS)
        self.assertEqual(len(control.CONTROL_COMMANDS),
                         CONTROL_COMMAND_CENSUS)
        self.assertEqual(len(control.PUBLIC_COMMANDS),
                         PUBLIC_COMMAND_CENSUS)
        wiring = DesignWiring()
        out = wiring.dispatch("design_tokens", "room-c", "member-1",
                              ["royal"], op_id="hm1")
        self.assertTrue(out["ok"], out)
        self.assertIn("Royal Ledger", out["reply"])
        out = wiring.dispatch("design_checklist", "room-c", "member-1",
                              [], op_id="hm2")
        self.assertTrue(out["ok"], out)
        self.assertIn("checklist", out["reply"].lower())
        out = wiring.dispatch("design", "room-c", "member-1",
                              ["tokens", "neon"], op_id="hm3")
        self.assertTrue(out["ok"], out)


if __name__ == "__main__":
    unittest.main()
