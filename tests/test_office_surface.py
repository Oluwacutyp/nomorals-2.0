import unittest

from nomorals.agents.office_surface import (
    bind_feed, live_office, office_scene, render_office_html, walk_to)
from nomorals.agents.office_truth import OfficeTruthError, floor_layout

NOW = 10_000
ROSTER = ["striker", "merlin", "vrede", "anu"]
CLAIM = {"claim_title": "3D office slice2", "claim_head_sha": "5bbe4c6b",
         "claimed_at_s": NOW - 600, "board_log": 655}


def landed(agent="striker", at=NOW - 60, **kw):
    return {"agent_id": agent, "source": "board", "kind": "landed",
            "at_s": at, "performer": agent, "head_sha": "5bbe4c6b",
            **CLAIM, **kw}


class FeedTests(unittest.TestCase):
    def test_proven_desk_working_animated(self):
        out = live_office(ROSTER, [landed()], now_s=NOW)
        self.assertEqual(out["scene"]["animated_desks"], ["striker"])
        self.assertIn("desk animated", out["html"])
        self.assertEqual(out["floor"]["counts"]["unknown"], 3)

    def test_asserted_busy_no_receipt_fake_still(self):
        events = [{"agent_id": "merlin", "source": "board",
                   "asserted_status": "busy"}]
        out = live_office(ROSTER, events, now_s=NOW)
        room = [r for r in out["scene"]["rooms"]
                if r["agent_id"] == "merlin"][0]
        self.assertEqual(room["state"], "fake_activity")
        self.assertFalse(room["animated"])
        self.assertIn("fake activity", out["html"])

    def test_receipt_without_performer_no_proof(self):
        event = landed()
        del event["performer"]
        out = live_office(ROSTER, [event], now_s=NOW)
        self.assertIn({"agent_id": "striker",
                       "finding": "receipt_without_performer"},
                      out["feed_findings"])
        self.assertEqual(out["scene"]["animated_desks"], [])

    def test_relayed_never_performer(self):
        out = live_office(ROSTER, [landed(relayed_by="vrede")],
                          now_s=NOW)
        card = walk_to(out["floor"], "striker")
        self.assertEqual(card["verified_performer"], "striker")
        self.assertEqual(card["relayed_by"], "vrede")
        self.assertTrue(card["animated"])

    def test_unknown_agent_named_not_invented(self):
        out = live_office(ROSTER, [landed(agent="ghost")], now_s=NOW)
        self.assertIn({"agent_id": "ghost",
                       "finding": "unknown_agent"},
                      out["feed_findings"])
        self.assertEqual(len(out["floor"]["rooms"]), 4)

    def test_latest_receipt_wins_stale_named(self):
        out = live_office(
            ROSTER, [landed(at=NOW - 5000), landed(at=NOW - 60)],
            now_s=NOW)
        self.assertEqual(out["scene"]["animated_desks"], ["striker"])
        stale = live_office(ROSTER, [landed(at=NOW - 5000)], now_s=NOW)
        room = [r for r in stale["scene"]["rooms"]
                if r["agent_id"] == "striker"][0]
        self.assertIn(room["state"], ("stale", "fake_activity"))
        self.assertFalse(room["animated"])


class SceneTests(unittest.TestCase):
    def floor(self):
        return floor_layout(
            [{"agent_id": "striker", "asserted_status": "busy",
              "claim": {"title": "t", "head_sha": "5bbe4c6b",
                        "claimed_at_s": NOW - 600, "board_log": 655},
              "receipt": {"kind": "landed", "at_s": NOW - 60,
                          "performer": "striker",
                          "head_sha": "5bbe4c6b"}},
             {"agent_id": "<script>x</script>"}], now_s=NOW)

    def test_scene_walk_inspect(self):
        scene = office_scene(self.floor())
        self.assertEqual(scene["inspect_target"], "striker")
        card = walk_to(self.floor(), "striker")
        self.assertEqual([p["at"] for p in card["path"]],
                         ["corridor", "door:glass-1", "desk:striker"])
        self.assertEqual(walk_to(self.floor(), "nobody")["findings"],
                         ["no_such_desk"])

    def test_html_escaped_no_script(self):
        page = render_office_html(self.floor())
        self.assertNotIn("<script>x</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(page.count("desk animated"), 1)

    def test_garbage_bad_input_no_echo(self):
        for call in (
                lambda: bind_feed(ROSTER, [{"agent_id": "striker",
                                            "source": "chat"}]),
                lambda: bind_feed([], []),
                lambda: office_scene({"verdict": "nope"}),
                lambda: live_office(
                    ROSTER, [landed(note="api_key=hunter2secret")],
                    now_s=NOW)):
            with self.assertRaises(OfficeTruthError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "bad_input")
            self.assertNotIn("hunter2secret", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
