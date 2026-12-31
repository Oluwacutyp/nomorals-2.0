"""ux-session2: cross-process browser session feed.

API and runtime are separate processes sharing one home; each
publishes a heartbeat snapshot, readers merge fresh other-process
tabs labelled process/age, stale/corrupt excluded.
"""
import json
import os
import pathlib
import tempfile
import time
import unittest

from nomorals.browser import sessions as S

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Feed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.path = pathlib.Path(S.feed_path(self.home))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(
            {"version": 1, "processes": entries}))

    def entry(self, pid, label, beat, rows):
        return {"pid": pid, "label": label, "heartbeat": beat,
                "sessions": rows}

    def row(self, name="main", url="https://example.com"):
        return {"service": "svc", "session": name, "display": name,
                "tab_id": "t1", "url": url, "title": "T",
                "kind": "rendered"}

    def test_fresh_remote_merged_stale_excluded(self):
        now = time.time()
        self.write([self.entry(999001, "runtime", now - 5,
                               [self.row()]),
                    self.entry(999002, "old", now - 3600,
                               [self.row("ghost")])])
        feed = S.read_feed(self.home, now=now)
        self.assertEqual(feed["fresh_processes"], 1)
        self.assertEqual(feed["stale_processes"], 1)
        self.assertEqual([r["session"] for r in feed["sessions"]],
                         ["main"])
        self.assertEqual(feed["sessions"][0]["process"], "runtime")
        self.assertTrue(feed["sessions"][0]["remote"])

    def test_own_pid_not_double_counted(self):
        now = time.time()
        self.write([self.entry(os.getpid(), "api", now,
                               [self.row()])])
        self.assertEqual(S.read_feed(self.home, now=now)["sessions"],
                         [])

    def test_corrupt_and_hostile_feed_safe(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{nope")
        feed = S.read_feed(self.home)
        self.assertTrue(feed["corrupt"])
        self.assertEqual(feed["sessions"], [])
        self.write([{"pid": "x"}, {"pid": 999003,
                     "heartbeat": "soon", "sessions": "no"},
                    self.entry(999004, "runtime", time.time(),
                               [{"session": ""}, "junk",
                                self.row("ok")])])
        rows = S.read_feed(self.home)["sessions"]
        self.assertEqual([r["session"] for r in rows], ["ok"])

    def test_publish_preserves_other_fresh_process(self):
        now = time.time()
        self.write([self.entry(999001, "runtime", now,
                               [self.row()])])
        self.assertTrue(S.publish_feed(self.home, label="api",
                                       now=now))
        entries = json.loads(self.path.read_text())["processes"]
        self.assertEqual({e["label"] for e in entries},
                         {"runtime", "api"})

    def test_live_view_scope_and_remote_label(self):
        now = time.time()
        self.write([self.entry(999001, "runtime", now,
                               [self.row()])])
        view = S.live_view(home=self.home, label="api")
        self.assertEqual(view["scope"], "cross-process")
        remote = [r for r in view["sessions"] if r["remote"]]
        self.assertEqual(remote[0]["process"], "runtime")
        self.assertIn("runtime", view["live"])

    def test_no_home_is_process_local(self):
        old = os.environ.pop("NM_HOME", None)
        old_feed = os.environ.pop("NM_BROWSER_SESSION_FEED", None)
        try:
            self.assertEqual(S.feed_path(None), "")
            self.assertFalse(S.publish_feed(None))
            self.assertEqual(S.live_view()["scope"], "api-process")
        finally:
            if old is not None:
                os.environ["NM_HOME"] = old
            if old_feed is not None:
                os.environ["NM_BROWSER_SESSION_FEED"] = old_feed

    def test_wiring(self):
        server = (ROOT / "nomorals/api/server.py").read_text()
        runtime = (ROOT / "nomorals/agents/partner/runtime.py"
                   ).read_text()
        js = (ROOT / "web/vercel/app.js").read_text()
        self.assertIn('live_view(home=home or None, label="api")',
                      server)
        self.assertIn('publish_feed(self.settings.home, '
                      'label="runtime")', runtime)
        self.assertIn('r.scope === "cross-process"', js)


if __name__ == "__main__":
    unittest.main()
