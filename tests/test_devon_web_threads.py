"""Devon web reply threads in both UIs.

Before: a quote showed only its immediate parent label —
following a conversation meant scrolling and guessing.
After: any quoted or quoting entry carries a Thread button
in both UIs opening a panel with the whole reply chain
(ancestors + descendants, branches kept, transcript order)
built from this browser's retained window, jump-to-entry
per row, and honest words for a parent that was deleted,
is no longer synced, or aged out of the window. Pure
client logic over the server-resolved quote ids; no new
server route, no words invented.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SECRET = "thread-secret"


def _extract(source, marker):
    m = re.search(
        r"/\* " + marker + r":start.*?/\* " + marker +
        r":end \*/", source, re.S)
    assert m is not None, marker
    return m.group(0)


class ThreadChainHttpTests(unittest.TestCase):
    def test_real_quote_chain_builds_thread(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        with tempfile.TemporaryDirectory() as home:
            adapter = WebAdapter(host="127.0.0.1", port=0,
                                 token=SECRET)

            def handler(message):
                adapter.send(message.chat,
                             "reply to " + message.text)

            self.assertTrue(adapter.start(handler))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not adapter.port:
                time.sleep(0.05)
            self.addCleanup(adapter.stop)

            def post(body):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{adapter.port}"
                    "/console/message",
                    data=json.dumps(body).encode(),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-Console-Token": SECRET})
                try:
                    with urllib.request.urlopen(
                            req, timeout=5) as resp:
                        return resp.status, json.loads(resp.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read())

            status, _ = post({"text": "root question",
                              "session_id": "tab-1"})
            self.assertEqual(status, 200)
            # t-1 yours, t-2 Devon's reply; quote Devon's.
            status, payload = post(
                {"text": "follow up", "session_id": "tab-1",
                 "reply_to": "t-2"})
            self.assertEqual(status, 200, payload)
            entries = adapter.transcript()["entries"]
            quoted = [e for e in entries if e.get("quote")]
            self.assertEqual(len(quoted), 1, entries)
            self.assertEqual(quoted[0]["quote"]["id"], "t-2")
            script = (
                _extract(JS, "reply-quote") +
                _extract(JS, "thread") +
                "\nconst assert = require('assert');\n"
                "const entries = " + json.dumps(entries) + ";\n"
                "const focus = entries.find(e => e.quote);\n"
                "assert.strictEqual(hasThread(entries, focus),"
                " true);\n"
                "const parent = entries.find("
                "e => e.id === 't-2');\n"
                "assert.strictEqual(hasThread(entries, parent),"
                " true);\n"
                "const root = entries.find(e => e.id === 't-1');\n"
                "assert.strictEqual(hasThread(entries, root),"
                " false);\n"
                "const thread = buildThread(entries, focus.id);\n"
                "assert.deepStrictEqual("
                "thread.items.map(i => i.id),"
                " ['t-2', focus.id]);\n"
                "assert.deepStrictEqual("
                "thread.items.map(i => i.relation),"
                " ['ancestor', 'focus']);\n"
                "const fromParent = buildThread(entries, 't-2');\n"
                "assert.deepStrictEqual("
                "fromParent.items.map(i => i.relation),"
                " ['focus', 'descendant']);\n"
                "console.log('ok');\n")
            out = subprocess.run(
                ["node", "-e", script], capture_output=True,
                text=True, timeout=20)
            self.assertEqual(out.returncode, 0, out.stderr)


class UiLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = _extract(JS, "thread")
        block_con = _extract(web_mod._CONSOLE_PAGE, "thread")
        self.assertEqual(block_app, block_con)
        script = _extract(JS, "reply-quote") + block_app + r"""
const assert = require("assert");
const E = [
  {id:"a", role:"you", text:"root"},
  {id:"b", role:"devon", text:"answer",
   quote:{id:"a", role:"you", text:"root"}},
  {id:"c", role:"you", text:"branch one",
   quote:{id:"b", role:"devon", text:"answer"}},
  {id:"d", role:"you", text:"branch two", edited:true,
   quote:{id:"b", role:"devon", text:"answer"}},
  {id:"e", role:"devon", text:"deep",
   quote:{id:"c", role:"you", text:"branch one"}},
  {id:"f", role:"you", text:"unrelated"},
  {id:"g", role:"you", text:"orphan",
   quote:{id:"gone", role:"devon", text:"old"}},
  {id:"h", role:"you", text:"deleted parent",
   quote:{id:"gone2", deleted:true}},
  {id:"i", role:"you", text:"unresolved parent",
   quote:{id:"gone3", unresolved:true}},
  {id:"j", role:"devon", text:"", deleted:true,
   quote:{id:"b", role:"devon", text:"answer"}},
  {id:"k", role:"you", text:"queued child", queued:true,
   quote:{id:"a", role:"you", text:"root"}},
  {id:"l", role:"you", text:"self quote",
   quote:{id:"l", role:"you", text:"self quote"}},
  {id:"m", role:"you", text:"cycle one",
   quote:{id:"n", role:"you", text:"cycle two"}},
  {id:"n", role:"you", text:"cycle two",
   quote:{id:"m", role:"you", text:"cycle one"}},
  {id:"o", role:"devon", text:"",
   attachments:[{name:"cat.png", path:"/secret"}],
   quote:{id:"a", role:"you", text:"root"}},
];
let t = buildThread(E, "c");
assert.deepStrictEqual(t.items.map(i => i.id),
  ["a", "b", "c", "e"]);
assert.deepStrictEqual(t.items.map(i => i.relation),
  ["ancestor", "ancestor", "focus", "descendant"]);
assert.deepStrictEqual(t.items.map(i => i.depth),
  [0, 1, 2, 3]);
assert.strictEqual(t.missing, null);
t = buildThread(E, "b");
assert.deepStrictEqual(t.items.map(i => i.id),
  ["a", "b", "c", "d", "j", "e"]);
assert.strictEqual(threadLabel(t.items[3]),
  "↳ ↳ you: branch two (edited)");
assert.strictEqual(threadLabel(t.items[4]),
  "↳ ↳ This message was deleted.");
t = buildThread(E, "a");
assert.ok(!t.items.some(i => i.id === "k"),
  "queued child excluded");
assert.ok(t.items.some(i => i.id === "o"));
const media = t.items.find(i => i.id === "o");
assert.strictEqual(media.attachment_name, "cat.png");
assert.strictEqual("path" in media, false);
assert.ok(threadLabel(media).endsWith("Devon: [cat.png]"));
t = buildThread(E, "g");
assert.strictEqual(t.items[0].relation, "missing");
assert.strictEqual(t.items[0].missing, "aged-out");
assert.ok(threadLabel(t.items[0]).includes(
  "no longer in this browser's retained window"));
assert.strictEqual(buildThread(E, "h").items[0].missing,
  "deleted");
assert.ok(threadLabel(buildThread(E, "h").items[0])
  .includes("was deleted"));
assert.strictEqual(buildThread(E, "i").items[0].missing,
  "unresolved");
t = buildThread(E, "m");
assert.strictEqual(t.items[0].missing, "cycle");
assert.strictEqual(buildThread(E, "l").items.length, 1);
assert.strictEqual(buildThread(E, "nope"), null);
assert.strictEqual(buildThread(E, "bad id!"), null);
assert.strictEqual(buildThread(null, "a"), null);
assert.strictEqual(hasThread(E, E[0]), true);
assert.strictEqual(hasThread(E, E[5]), false);
assert.strictEqual(hasThread(E, E[10]), false);
assert.strictEqual(hasThread(E, {role:"you"}), false);
assert.strictEqual(threadTitle(buildThread(E, "c")),
  "Reply thread — 4 messages in this browser's " +
  "retained window");
assert.ok(threadLabel(buildThread(E, "c").items[2])
  .includes("● you: branch one"));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("buildThread(", source)
            self.assertIn("hasThread(", source)
            self.assertIn("threadLabel(item)", source)
            self.assertIn("threadTitle(thread)", source)
            self.assertIn("openThread(", source)
            self.assertIn("threadButton(", source)
            self.assertIn("Close thread", source)
            self.assertIn("data-thread-id", source)
        self.assertIn("chat-thread-bar", JS)
        index = (ROOT / "web/vercel/index.html").read_text()
        self.assertIn('id="chat-thread-bar"', index)
        self.assertIn('id="threadbar"', web_mod._CONSOLE_PAGE)
        styles = (ROOT / "web/vercel/styles.css").read_text()
        self.assertIn(".chat-thread-bar", styles)
        self.assertIn("#threadbar", web_mod._CONSOLE_PAGE)
        # No new server route: threads are client-only.
        self.assertNotIn("/console/thread", JS)
        self.assertNotIn("/console/thread",
                         web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
