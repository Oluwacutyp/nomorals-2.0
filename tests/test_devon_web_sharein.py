"""Devon web share-in target (audit104).

Before: audit99 made both UIs installable and audit103
let entries share out, but neither manifest declared a
share_target and nothing read title/text/url query
params, so Devon never appeared in another app's share
sheet -- sharing a link or passage to Devon meant copy,
switch apps, paste.

After: both manifests declare a GET share_target and
one identical sharein block in both UIs turns the
shared title/text/url into composer words at boot --
merged after any restored draft, never replacing it,
never auto-sent, capped like every composer write.
Only those three params are read (a token or any other
param is never carried into the composer), and the
share params are stripped from the URL so a reload
does not apply them twice or leave shared words in
the address bar.
"""
import json
import pathlib
import re
import shutil
import subprocess
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class ShareInTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* sharein:start.*?"
            r"/\* sharein:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure sharein block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = [];
for (const block of blocks) {
  const f = new Function(block +
    ";return {shareInPlan, shareInMerge};")();
  out.push({
    full: f.shareInPlan(
      "?title=Hello%20there&text=read+this" +
      "&url=https%3A%2F%2Fexample.com%2Fa"),
    textOnly: f.shareInPlan("?text=just%20words"),
    urlInText: f.shareInPlan(
      "?text=see https://example.com/a" +
      "&url=https%3A%2F%2Fexample.com%2Fa"),
    titleInText: f.shareInPlan(
      "?title=Hello&text=Hello%20world"),
    otherKept: f.shareInPlan(
      "?view=chat&text=words&token=SECRET"),
    tokenOnly: f.shareInPlan("?token=SECRET"),
    empty: f.shareInPlan("?text=%20%20&url="),
    none: f.shareInPlan(""),
    junk: f.shareInPlan(null),
    badEscape: f.shareInPlan("?text=%E0%A4%A"),
    long: f.shareInPlan(
      "?text=" + "x".repeat(25000)).text.length,
    mergeEmpty: f.shareInMerge("", "shared"),
    mergeDraft: f.shareInMerge("my draft", "shared"),
    mergeDup: f.shareInMerge("a shared b", "shared"),
    mergeJunk: f.shareInMerge(null, "shared"),
    mergeCap: f.shareInMerge(
      "y".repeat(19999), "shared").length});
}
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["full"], {
            "text": "Hello there\n\nread this\n\n"
                    "https://example.com/a",
            "clean": ""})
        self.assertEqual(r["textOnly"],
                         {"text": "just words", "clean": ""})
        # No part repeats what another part already says.
        self.assertEqual(
            r["urlInText"]["text"],
            "see https://example.com/a")
        self.assertEqual(r["titleInText"]["text"],
                         "Hello world")
        # Only title/text/url are read; other params stay
        # in the URL and never reach the composer.
        self.assertEqual(r["otherKept"], {
            "text": "words",
            "clean": "?view=chat&token=SECRET"})
        self.assertNotIn("SECRET", r["otherKept"]["text"])
        self.assertIsNone(r["tokenOnly"])
        # Empty share params still clean off the URL.
        self.assertEqual(r["empty"],
                         {"text": "", "clean": ""})
        self.assertIsNone(r["none"])
        self.assertIsNone(r["junk"])
        self.assertEqual(r["badEscape"]["text"], "%E0%A4%A")
        self.assertEqual(r["long"], 20000)
        # A restored draft is kept; shared words append.
        self.assertEqual(r["mergeEmpty"], "shared")
        self.assertEqual(r["mergeDraft"],
                         "my draft\n\nshared")
        self.assertEqual(r["mergeDup"], "a shared b")
        self.assertEqual(r["mergeJunk"], "shared")
        self.assertEqual(r["mergeCap"], 20000)

    def test_wiring_both_uis(self):
        manifest = json.loads(
            (ROOT / "web/vercel/manifest.webmanifest")
            .read_text())
        target = manifest["share_target"]
        self.assertEqual(target["method"], "GET")
        self.assertEqual(target["params"], {
            "title": "title", "text": "text", "url": "url"})
        console_manifest = json.loads(
            web_mod._CONSOLE_MANIFEST)
        ctarget = console_manifest["share_target"]
        self.assertEqual(ctarget["action"], "/console")
        self.assertEqual(ctarget["method"], "GET")
        self.assertEqual(ctarget["params"], {
            "title": "title", "text": "text", "url": "url"})
        for source in (JS, CONSOLE):
            self._extract(source)
            self.assertIn("applyShareIn", source)
            self.assertIn("shareInPlan(location.search)",
                          source)
            self.assertIn("replaceState", source)
            self.assertIn("Nothing was sent", source)
        # The console page itself serves under share
        # params, and a credential in the query is still
        # refused outright.
        adapter = WebAdapter(
            host="127.0.0.1", port=0,
            token="sharein-test-token")
        self.assertTrue(adapter.start(lambda message: None))
        self.addCleanup(adapter.stop)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{adapter.port}"

        def status(path):
            try:
                with urllib.request.urlopen(
                        base + path, timeout=5) as resp:
                    resp.read()
                    return resp.status
            except urllib.error.HTTPError as exc:
                exc.read()
                return exc.code

        self.assertEqual(
            status("/console?title=T&text=words"
                   "&url=https%3A%2F%2Fexample.com"), 200)
        self.assertNotEqual(
            status("/console?token=sharein-test-token"), 200)


if __name__ == "__main__":
    unittest.main()
