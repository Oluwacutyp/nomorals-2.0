"""Devon web draft timestamp unit tail.

The composer stamps its draft with Date.now()
(milliseconds), but cleanDraft in both UIs and
the server cleaner bounded ts by the seconds
2100 bound, so every honest draft time was
dropped: the legacy newest-draft seed compared
two missing times and always picked the console
key, however stale. A planted future-seconds
value was kept and outranked every honest draft
forever, and a future-milliseconds value in the
store was never healed out of it.

After: draft ts is milliseconds, honest recent
times stand in both UIs and server-side, a
far-future time reads as unknown, and the
cleaned store persists.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
FUTURE_MS = 4102444799000


class DraftTsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now_ms = int(time.time() * 1000)

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="<redacted>",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    @unittest.skipUnless(shutil.which("node"),
                         "node required")
    def test_js_honest_ms_kept_future_dropped(self):
        def extract(source, name):
            match = re.search(
                r"/\* " + name + r":start.*?"
                r"/\* " + name + r":end \*/",
                source, re.S)
            self.assertIsNotNone(match, name)
            return match.group(0)
        pairs = [
            extract(source, "reply-quote") + "\n" +
            extract(source, "draft")
            for source in (JS, CONSOLE)]
        self.assertEqual(
            extract(JS, "draft"),
            extract(CONSOLE, "draft"))
        script = """
const blocks = JSON.parse(process.argv[1]);
const nowMs = Number(process.argv[2]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanDraft, buildDraft};")();
  return {
    honest: f.buildDraft("newer", null, 0, nowMs),
    older: f.buildDraft("older", null, 0,
      nowMs - 60000),
    futureMs: f.buildDraft("future", null, 0,
      4102444799000),
    skew: f.buildDraft("skew", null, 0,
      nowMs + 60000),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(pairs),
             str(self.now_ms)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["honest"]["ts"], self.now_ms)
        self.assertGreater(
            r["honest"]["ts"], r["older"]["ts"])
        self.assertNotIn("ts", r["futureMs"])
        self.assertEqual(
            r["skew"]["ts"], self.now_ms + 60000)

    def test_server_honest_ms_kept_future_dropped(self):
        adapter = self._adapter()
        status, payload = adapter.set_draft(
            {"text": "half-written", "attach": 0,
             "ts": self.now_ms}, 0)
        self.assertEqual(status, 200)
        self.assertEqual(
            payload["composer_draft"]["draft"]["ts"],
            self.now_ms)
        status, payload = adapter.set_draft(
            {"text": "future words", "attach": 0,
             "ts": FUTURE_MS}, 1)
        self.assertEqual(status, 200)
        self.assertNotIn(
            "ts", payload["composer_draft"]["draft"])
        stored = (self.dir /
                  "transcript.json").read_text()
        self.assertNotIn(str(FUTURE_MS), stored)

    def test_persisted_future_ms_heals_and_persists(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["composer_draft"] = {
            "rev": 3,
            "draft": {"text": "future words",
                      "attach": 0, "ts": FUTURE_MS}}
        path.write_text(json.dumps(store))
        healed = self._adapter()
        draft = healed.transcript()[
            "composer_draft"]["draft"]
        self.assertEqual(draft["text"], "future words")
        self.assertNotIn("ts", draft)
        self.assertNotIn(str(FUTURE_MS),
                         path.read_text())
        # An honest persisted ms time stands.
        store = json.loads(path.read_text())
        store["composer_draft"] = {
            "rev": 4,
            "draft": {"text": "recent words",
                      "attach": 0, "ts": self.now_ms}}
        path.write_text(json.dumps(store))
        reloaded = self._adapter().transcript()
        self.assertEqual(
            reloaded["composer_draft"]["draft"]["ts"],
            self.now_ms)


if __name__ == "__main__":
    unittest.main()
