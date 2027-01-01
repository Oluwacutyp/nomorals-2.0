"""Devon web thread proto-id crash guard.

Before: buildThread(entries, "__proto__") (reachable
via a #thread=__proto__ deep link, likewise
constructor/toString) read Object.prototype through
the plain-object byId map, treated it as a found
entry, and crashed in the children walk instead of
showing the missing-message door. After: thread maps
are null-prototype, proto-shaped focus ids with no
entry return null, and a real entry whose id is
__proto__ still threads. Landed not live.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ThreadProtoTests(unittest.TestCase):
    def test_proto_focus_both_uis(self):
        self.assertEqual(_extract(JS, "thread"),
                         _extract(CONSOLE, "thread"))
        names = ("reply-quote", "placevisibility",
                 "timestamps", "thread", "threads-panel")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m) for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {build: buildThread," +
    " panel: buildThreadsPanel};")();
  const now = 1700000000;
  const entries = [
    {id: "t-1", role: "you", text: "ship it",
     ts: now, seq: 1},
    {id: "__proto__", role: "you", text: "proto",
     ts: now, seq: 2,
     quote: {id: "t-1", role: "you",
       text: "ship it"}},
    {id: "t-3", role: "you", text: "reply",
     ts: now, seq: 3,
     quote: {id: "__proto__", role: "you",
       text: "proto"}}];
  return {
    missingProto: p.build([entries[0]],
      "__proto__", []),
    missingCtor: p.build(entries,
      "constructor", []),
    missingToString: p.build(entries,
      "toString", []),
    protoFocus: p.build(entries, "__proto__", [])
      .items.map(function (i) {
        return i.id + ":" + i.relation; }),
    panelThreads: p.panel(entries, 0, "",
      "UTC", []).threads.length
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertIsNone(web["missingProto"])
        self.assertIsNone(web["missingCtor"])
        self.assertIsNone(web["missingToString"])
        self.assertEqual(
            web["protoFocus"],
            ["t-1:ancestor", "__proto__:focus",
             "t-3:descendant"])
        self.assertGreaterEqual(web["panelThreads"], 1)


if __name__ == "__main__":
    unittest.main()
