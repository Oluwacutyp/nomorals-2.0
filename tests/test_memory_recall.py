import json
import unittest

from nomorals.tools.memory_recall import memory_recall

E = [
    {"id": "old", "text": "decision use sqlite memory store",
     "scope": "public", "kind": "decision", "session_id": "s1",
     "turn": 1, "timestamp": "2026-12-01"},
    {"id": "new", "text": "decision use lance memory store",
     "scope": "public", "kind": "decision", "session_id": "s2",
     "turn": 1, "timestamp": "2025-01-01", "supersedes": ["old"]},
    {"id": "dm1", "text": "memory secret plan dm only", "scope": "dm",
     "owner": "anu", "session_id": "s3", "turn": 1},
    {"id": "g1", "text": "memory group plan team", "scope": "group",
     "group_id": "team", "session_id": "s4", "turn": 1},
]


def call(**kw):
    kw.setdefault("entries", json.dumps(E))
    return memory_recall(**kw)


class MemoryRecallTests(unittest.TestCase):
    def test_status_gating_false(self):
        out = memory_recall()
        self.assertTrue(out["ok"])
        self.assertFalse(out["gating_authorized"])

    def test_graph_not_timestamp(self):
        out = call(action="graph", audience='{"kind":"public"}')
        self.assertEqual(out["graph"]["current"], ["new"])
        self.assertEqual(out["graph"]["superseded"], ["old"])
        self.assertEqual(out["graph"]["successor_chain"]["old"], ["new"])

    def test_recall_filters_superseded_default(self):
        out = call(action="recall", query="memory store",
                   audience='{"kind":"public"}')
        self.assertEqual([h["id"] for h in out["hits"]], ["new"])
        self.assertEqual(out["receipt"]["filtered_superseded"], 1)
        self.assertEqual(out["receipt"]["silent_drops"], 0)
        self.assertEqual(out["receipt"]["accounted"], 4)

    def test_include_superseded_ranked_below_current(self):
        out = call(action="recall", query="memory store",
                   audience='{"kind":"public"}',
                   include_superseded=True)
        self.assertEqual([h["id"] for h in out["hits"]], ["new", "old"])
        self.assertEqual(out["hits"][1]["status"], "superseded")

    def test_timestamp_shuffle_same_order(self):
        shuffled = [dict(e, timestamp="1999-01-01") for e in E]
        out = memory_recall(action="recall", query="memory store",
                            entries=json.dumps(shuffled),
                            audience='{"kind":"public"}',
                            include_superseded=True)
        self.assertEqual([h["id"] for h in out["hits"]], ["new", "old"])

    def test_dm_invisible_to_group(self):
        out = call(action="recall", query="memory plan",
                   audience='{"kind":"group","group_id":"team"}',
                   include_superseded=True)
        ids = [h["id"] for h in out["hits"]]
        self.assertIn("g1", ids)
        self.assertNotIn("dm1", ids)
        self.assertNotIn("dm1", json.dumps(out["receipt"]))

    def test_group_invisible_to_dm_and_dm_owner_sees_own(self):
        out = call(action="recall", query="memory plan",
                   audience='{"kind":"dm","owner":"anu"}',
                   include_superseded=True)
        ids = [h["id"] for h in out["hits"]]
        self.assertIn("dm1", ids)
        self.assertNotIn("g1", ids)

    def test_other_dm_owner_sees_nothing_private(self):
        out = call(action="get", entry_id="dm1",
                   audience='{"kind":"dm","owner":"other"}')
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

    def test_get_current_with_provenance(self):
        out = call(action="get", entry_id="new",
                   audience='{"kind":"public"}')
        self.assertEqual(out["status"], "current")
        self.assertEqual(out["entry"]["session_id"], "s2")

    def test_stale_chain(self):
        out = call(action="stale", audience='{"kind":"public"}')
        self.assertEqual(out["stale"][0]["current_successor"], "new")

    def test_cycle_refused(self):
        bad = [dict(E[0], supersedes=["new"]), E[1]]
        out = memory_recall(action="ingest", entries=json.dumps(bad))
        self.assertFalse(out["ok"])

    def test_dangling_named(self):
        out = memory_recall(action="ingest", entries=json.dumps(
            [dict(E[1], supersedes=["ghost"])]))
        self.assertEqual(out["graph"]["dangling_supersedes"], ["ghost"])

    def test_secret_refused_no_echo(self):
        bad = [{"id": "x", "text": "api_key='supersecretvalue123'",
                "scope": "public"}]
        out = memory_recall(action="ingest", entries=json.dumps(bad))
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_caps_refused_not_clamped(self):
        self.assertFalse(call(action="recall", query="memory",
                              limit=51)["ok"])
        many = [{"id": str(i), "text": "x", "scope": "public"}
                for i in range(501)]
        self.assertFalse(memory_recall(
            action="ingest", entries=json.dumps(many))["ok"])

    def test_canary_precision_recall_fixture(self):
        out = memory_recall(action="canary")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertEqual(out["stale_detection"]["precision"], 1.0)
        self.assertEqual(out["stale_detection"]["recall"], 1.0)
        self.assertEqual(out["scope_leaks"], [])
        self.assertFalse(out["gating_authorized"])

    def test_plain_words(self):
        out = memory_recall(query="run the memory canary")
        self.assertTrue(out["fixture"])
        out = call(query="memory store", audience='{"kind":"public"}')
        self.assertEqual(out["hits"][0]["id"], "new")

    def test_private_supersession_does_not_filter_group(self):
        entries = E + [{"id": "dm2", "text": "memory store dm override",
                        "scope": "dm", "owner": "anu",
                        "supersedes": ["new"]}]
        out = memory_recall(action="recall", query="memory store",
                            entries=json.dumps(entries),
                            audience='{"kind":"group","group_id":"team"}')
        self.assertIn("new", [h["id"] for h in out["hits"]])


if __name__ == "__main__":
    unittest.main()
