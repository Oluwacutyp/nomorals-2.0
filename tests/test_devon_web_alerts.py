"""Devon web GitHub-style alert callouts.

Before: a reply carrying an alert the way models commonly
emit it -- "> [!WARNING]" then quoted body lines -- rendered
as a plain quote with the literal "[!WARNING]" marker as its
first line in both UIs, so a warning looked like ordinary
quoted words and the marker was never a heading.

After: the five alert kinds (NOTE/TIP/IMPORTANT/WARNING/
CAUTION, case-insensitive, marker alone or with same-line
words) become a real alert block with a titled heading and
the body rendered as rich blocks inside. Unknown markers,
markers that are not the first quoted line, and code-span
copies stay literal quote words.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class AlertTests(unittest.TestCase):
    def test_alert_blocks_both_uis(self):
        rich = [_grab(JS, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(CONSOLE, "/* rich-render:start",
                      "/* rich-render:end */")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        script = r"""
const rich = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = rich.map(function (block) {
  const f = new Function(block +
    ";return {parseRichBlocks, parseRichInline};")();
  const shape = function (blocks) {
    return blocks.map(function (b) {
      return {type: b.type, text: b.text || "",
        kind: b.kind || "", title: b.title || ""};
    });
  };
  const warn = f.parseRichBlocks(
    "Intro\n\n> [!WARNING]\n> Disk is **full**.\n" +
    "> - delete logs\n> - rotate\n\nDone");
  const alert = warn.filter(function (b) {
    return b.type === "alert"; })[0] || {};
  return {
    warn: shape(warn),
    warnBody: shape(f.parseRichBlocks(alert.text || "")),
    kinds: ["NOTE", "tip", "Important", "CAUTION"].map(
      function (k) {
        return shape(f.parseRichBlocks(
          "> [!" + k + "]\n> body words"))[0];
      }),
    sameLine: shape(f.parseRichBlocks(
      "> [!NOTE] Heads up **now**\n> more body")),
    markerOnly: shape(f.parseRichBlocks("> [!TIP]")),
    unknown: shape(f.parseRichBlocks(
      "> [!FOO]\n> body words")),
    notFirst: shape(f.parseRichBlocks(
      "> quoted words\n> [!WARNING]\n> body")),
    code: shape(f.parseRichBlocks(
      "> `[!WARNING]` shown as code")),
    plain: shape(f.parseRichBlocks("> just a quote")),
    nested: shape(f.parseRichBlocks(
      "> outer\n> > [!CAUTION]\n> > inner body")),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(rich),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            self.assertEqual(
                [b["type"] for b in got["warn"]],
                ["paragraph", "alert", "paragraph"],
                "alert is one block between paras")
            alert = got["warn"][1]
            self.assertEqual(alert["kind"], "warning")
            self.assertEqual(alert["title"], "Warning")
            self.assertNotIn("[!WARNING]", alert["text"])
            self.assertIn("Disk is **full**.", alert["text"])
            self.assertEqual(
                [b["type"] for b in got["warnBody"]],
                ["paragraph", "list"],
                "alert body renders as rich blocks")

            self.assertEqual(
                [(b["type"], b["kind"], b["title"])
                 for b in got["kinds"]],
                [("alert", "note", "Note"),
                 ("alert", "tip", "Tip"),
                 ("alert", "important", "Important"),
                 ("alert", "caution", "Caution")],
                "all kinds, case-insensitive")

            same = got["sameLine"][0]
            self.assertEqual(same["type"], "alert")
            self.assertEqual(same["kind"], "note")
            self.assertIn("Heads up **now**", same["text"])
            self.assertIn("more body", same["text"])
            self.assertNotIn("[!NOTE]", same["text"])

            only = got["markerOnly"][0]
            self.assertEqual(only["type"], "alert")
            self.assertEqual(only["kind"], "tip")
            self.assertEqual(only["text"], "")

            for name in ("unknown", "notFirst", "code",
                         "plain"):
                self.assertEqual(
                    got[name][0]["type"], "quote",
                    name + " stays a plain quote")
            self.assertIn("[!FOO]", got["unknown"][0]["text"])
            self.assertIn("[!WARNING]",
                          got["notFirst"][0]["text"])
            self.assertIn("`[!WARNING]`",
                          got["code"][0]["text"])

            outer = got["nested"][0]
            self.assertEqual(outer["type"], "quote")
            self.assertIn("> [!CAUTION]", outer["text"],
                          "nested marker survives for the "
                          "recursive render")

    def test_alert_dom_and_css_both_uis(self):
        for source, prefix in ((JS, "chat-rich-"),
                               (CONSOLE, "rich")):
            self.assertIn('b.type === "alert"', source)
            self.assertIn('prefix + "alert"', source)
            self.assertIn('prefix + "alert-title"', source)
            self.assertIn('prefix + "alert-" + b.kind',
                          source)
            self.assertIn("appendRichBlocks(box, b.text",
                          source)
        for kind in ("note", "tip", "important",
                     "warning", "caution"):
            self.assertIn(".chat-rich-alert-" + kind, CSS)
            self.assertIn(".richalert-" + kind, CONSOLE)
        self.assertIn(".chat-rich-alert-title", CSS)
        self.assertIn(".richalert-title", CONSOLE)


if __name__ == "__main__":
    unittest.main()
