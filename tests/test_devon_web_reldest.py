"""Devon web relative destinations.

Before: a relative link never linked or listed in
any form -- ``[docs](/guide/start)``, ``guide.html``,
``./``/``../`` paths, query and path-plus-fragment
forms, the angle, HTML and reference forms rendered
as literal markdown soup, and the reference
definition itself showed raw, though read-aloud
already spoke the label as a link and absolute,
tel, sms, geo and mailto forms did all of it.

After: relative destinations link, list and speak
in both UIs under a tight grammar (no scheme, no
protocol-relative host, no raw backslash, no spaces or
quotes); a relative image still degrades to plain
"Image: alt" words and never lists, dangerous
schemes still refuse, and code, spoiler-hidden and
escaped forms stay literal or hidden.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class RelDestTests(unittest.TestCase):
    def test_relative_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  function links(toks, acc) {
    acc = acc || [];
    toks.forEach(function (t) {
      if (t.type === "link" || t.type === "image" ||
          t.type === "linked-image" ||
          t.type === "anchor")
        acc.push(t.type + ":" +
          (t.href || ("#" + t.target)) + "|" +
          (t.alt !== undefined ? t.alt
            : (t.children || []).map(function (c) {
                return c.text || ""; }).join("")));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const cases = {
    relPath: "[docs](/guide/start) end",
    relFile: "[docs](guide.html) end",
    relDot: "[docs](./guide) end",
    relUp: "[docs](../guide) end",
    relQuery: "[docs](?page=2) end",
    relFrag: "[docs](guide#install) end",
    relAngle: "[docs](</guide start>) end",
    relHtml: '<a href="/guide">docs</a> end',
    relRef: "[docs][id]\n\n[id]: /guide",
    relTitle: '[docs](/guide "Guide") end',
    relEmpty: "[](/guide) end",
    relLinked: "[![alt](/img/x.png)](/guide) end",
    relImg: "![chart](/images/c.png) end",
    relHtmlImg: '<img src="/images/c.png" ' +
      'alt="chart"> end',
    protoRel: "[docs](//example.com/x) end",
    backslash: "[docs](\\\\example.com/x) end",
    jsMd: "[x](javascript:alert(1)) end",
    dataMd: "[x](data:text/html,hi) end",
    driveMd: "[x](C:/guide) end",
    escBang: "\\![alt](/guide) end",
    spoiler: "||[docs](/guide)|| shown",
    code: "`[docs](/guide)` code",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          return b.text
            ? links(f.parseRichInline(b.text), acc)
            : acc;
        }, []),
      panel: f.extractEntryLinks(cases[k])
        .map(function (l) {
          return l.href + "|" + l.label; }),
      speech: f.readAloudSpeechText(cases[k]),
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]
        for key, href in (
                ("relPath", "/guide/start"),
                ("relFile", "guide.html"),
                ("relDot", "./guide"),
                ("relUp", "../guide"),
                ("relQuery", "?page=2"),
                ("relFrag", "guide#install"),
                ("relAngle", "/guide%20start"),
                ("relHtml", "/guide"),
                ("relRef", "/guide"),
                ("relTitle", "/guide")):
            self.assertEqual(o[key]["links"], [
                "link:" + href + "|docs"], key)
            self.assertEqual(o[key]["panel"], [
                href + "|docs"], key)
            self.assertIn("docs", o[key]["speech"], key)
            self.assertNotIn("[docs]", o[key]["speech"],
                             key)
        self.assertEqual(o["relEmpty"]["links"], [
            "link:/guide|/guide"])
        self.assertEqual(o["relEmpty"]["panel"], [
            "/guide|/guide"])
        self.assertIn("/guide", o["relEmpty"]["speech"])
        self.assertEqual(o["relLinked"]["links"], [
            "link:/guide|alt"])
        self.assertEqual(o["relLinked"]["panel"], [
            "/guide|alt"])
        # An escaped backslash rides percent-encoded,
        # never raw where a browser reads it as a
        # slash into a protocol-relative host.
        self.assertEqual(o["backslash"]["links"], [
            "link:%5Cexample.com/x|docs"])
        self.assertEqual(o["backslash"]["panel"], [
            "%5Cexample.com/x|docs"])
        self.assertEqual(o["escBang"]["links"], [
            "link:/guide|alt"])
        self.assertEqual(o["escBang"]["panel"], [
            "/guide|alt"])
        for key in ("relImg", "relHtmlImg", "protoRel",
                    "jsMd", "dataMd",
                    "driveMd", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertIn("Image: chart",
                      o["relImg"]["speech"])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("docs", o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
