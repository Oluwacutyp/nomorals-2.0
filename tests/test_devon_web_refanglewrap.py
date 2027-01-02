"""Devon web soft-break angle destinations.

Before: an angle destination wrapped over a soft
line break broke by form. In a reference definition
(``[d]: </guide/`` then ``start>``) it never
registered: the definition stood literal, the links
panel labelled the entry with the href instead of
``docs``, read-aloud spoke the raw definition, and
a spoiler-hidden use still listed in the panel.
A standalone angle autolink split in speech
(``<https://example.com/a`` / ``b>`` spoke as two
sentences), tel/geo forms vanished from speech,
and a mailto angle form linked only its tail
address.

After: the wrapped angle destination registers,
links, lists and speaks whole in both UIs --
reference, quote, destination-on-next-line, title,
image, table and spoiler forms included -- while
a blank line, a fence, code and a credentialed
destination still refuse with no leak.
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
class RefAngleWrapTests(unittest.TestCase):
    def test_soft_break_angle_both_uis(self):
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
                return c.text || ""; }).join("")) +
          "|" + (t.title || ""));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const cases = {
    refRel: "[docs][d] end\n\n[d]: </guide/\nstart>",
    refAbs: "[docs][d] end\n\n" +
      "[d]: <https://example.com/\na>",
    refSpace: "[docs][d] end\n\n[d]: </guide/my\npage>",
    refNext: "[docs][d] end\n\n[d]:\n</guide/\nstart>",
    refQuote: "> [docs][d] end\n>\n" +
      "> [d]: </guide/\n> start>",
    refTitle: "[docs][d] end\n\n" +
      "[d]: </guide/\nstart> \"Title\"",
    refImg: "![alt][i] end\n\n" +
      "[i]: <https://example.com/\nx.png>",
    refTable: "| a |\n|---|\n| [docs][d] |\n\n" +
      "[d]: </guide/\nstart>",
    refSpoiler: "||[docs][d]|| shown\n\n" +
      "[d]: </guide/\nstart>",
    refBlank: "[docs][d] end\n\n[d]: </guide/\n\nstart>",
    refCred: "[docs][d] end\n\n" +
      "[d]: <https://user:pass@\nexample.com>",
    refFence: "[docs][d] end\n\n```\n" +
      "[d]: </guide/\nstart>\n```",
    refCode: "`[docs][d]` end\n\n[d]: </guide/\nstart>",
    angleAbs: "<https://example.com/a\nb> end",
    angleRel: "</guide/my\npage> end",
    telSoft: "<tel:+1 555\n123 4567> end",
    geoSoft: "<geo:37.7,\n-122.4> end",
    mailSoft: "<mailto:user\nname@example.com> end",
    mailBare: "<user\nname@example.com> end",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const bl = f.parseRichBlocks(cases[k]);
    o[k] = {
      links: bl.reduce(function (acc, b) {
        if (b.text)
          links(f.parseRichInline(b.text), acc);
        (b.rows || []).forEach(function (row) {
          row.forEach(function (cell) {
            links(f.parseRichInline(cell), acc);
          });
        });
        return acc;
      }, []),
      panel: f.extractEntryLinks(cases[k])
        .map(function (l) {
          return l.href + "|" + l.label; }),
      speech: f.readAloudSpeechText(cases[k]),
      blocks: JSON.stringify(bl),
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
                ("refRel", "/guide/%0Astart"),
                ("refAbs", "https://example.com/%0Aa"),
                ("refSpace", "/guide/my%0Apage"),
                ("refNext", "/guide/%0Astart"),
                ("refQuote", "/guide/%0Astart"),
                ("refTable", "/guide/%0Astart")):
            self.assertEqual(o[key]["links"], [
                "link:" + href + "|docs|"], key)
            self.assertEqual(o[key]["panel"], [
                href + "|docs"], key)
            self.assertNotIn("[d]:", o[key]["speech"], key)
            self.assertNotIn("[d]:", o[key]["blocks"], key)
        self.assertEqual(o["refRel"]["speech"], "docs end.")
        self.assertEqual(o["refTitle"]["links"], [
            "link:/guide/%0Astart|docs|Title"])
        self.assertEqual(o["refTitle"]["panel"], [
            "/guide/%0Astart|docs"])
        self.assertEqual(o["refImg"]["links"], [
            "image:https://example.com/%0Ax.png|alt|"])
        self.assertEqual(o["refSpoiler"]["panel"], [])
        self.assertNotIn("/guide",
                         o["refSpoiler"]["speech"])
        self.assertNotIn("docs",
                         o["refSpoiler"]["speech"])
        for key in ("refBlank", "refCred", "refFence"):
            self.assertEqual(o[key]["links"], [], key)
        # A use inside code never consumes the
        # definition: both stand literal whole.
        self.assertIn("[d]:", o["refCode"]["blocks"])
        self.assertIn("[docs][d]",
                      o["refCode"]["speech"])
        self.assertEqual(o["refCred"]["panel"], [])
        self.assertNotIn("pass", o["refCred"]["speech"])
        self.assertEqual(o["angleAbs"]["links"], [
            "link:https://example.com/a%0Ab|" +
            "https://example.com/a%0Ab|"])
        self.assertEqual(o["angleAbs"]["speech"],
                         "example.com/a b end")
        self.assertEqual(o["angleRel"]["speech"],
                         "/guide/my page end")
        self.assertEqual(o["telSoft"]["links"], [
            "link:tel:+15551234567|+15551234567|"])
        self.assertEqual(o["telSoft"]["speech"],
                         "+1 555 123 4567 end")
        self.assertEqual(o["geoSoft"]["speech"],
                         "37.7,-122.4 end")
        for key in ("mailSoft", "mailBare"):
            self.assertEqual(o[key]["links"], [
                "link:mailto:user%0Aname@example.com|" +
                "user name@example.com|"], key)
            self.assertEqual(o[key]["panel"], [
                "mailto:user%0Aname@example.com|" +
                "user name@example.com"], key)
            self.assertEqual(o[key]["speech"],
                             "user name@example.com end",
                             key)


if __name__ == "__main__":
    unittest.main()
