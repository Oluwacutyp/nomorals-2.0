"""Devon web tel pause/wait post-dial separators.

Before: a conference-style number carrying a pause
(``[call](tel:+15551234567,89)`` -- dial, pause, then
the PIN) or a wait (``;89``) never linked or listed
in any form -- markdown, angle, HTML and reference
forms rendered as literal words, the reference
definition itself showed raw, and an angle tel with a
pause vanished from read-aloud entirely; the bare tel
and ``;ext=`` forms did all of it.

After: tel pause/wait post-dial digit groups link,
list and speak in both UIs under a tight grammar
(a ``#`` in the group percent-encodes so the dialer
sees it whole, never as a fragment); sms pauses,
letter groups and a trailing separator still refuse;
code and spoiler-hidden forms stay literal or hidden.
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
class TelPauseTests(unittest.TestCase):
    def test_tel_pause_both_uis(self):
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
    pause: "[call](tel:+15551234567,89) end",
    wait: "[call](tel:+15551234567;89) end",
    multi: "[call](tel:+18005551234,,1234#) end",
    angle: "<tel:+15551234567,89> end",
    mdAngle: "[call](<tel:+1 555-123-4567,89>) end",
    html: '<a href="tel:+15551234567,89">call</a> end',
    ref: "[call][id]\n\n[id]: tel:+15551234567,89",
    empty: "[](tel:+15551234567,89) end",
    title: '[call](tel:+15551234567,89 "Desk") end',
    extPause: "[call](tel:+15551234567,89;ext=12) end",
    smsPause: "[text](sms:+15551234567,89) end",
    letters: "[call](tel:+15551234567,abc) end",
    trailComma: "[call](tel:+15551234567,) end",
    trailSemi: "[call](tel:+15551234567;) end",
    spoiler: "||[call](tel:+15551234567,89)|| shown",
    code: "`[call](tel:+15551234567,89)` code",
    escaped: "\\<tel:+15551234567,89> end",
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
        tel = "tel:+15551234567,89"
        for key in ("pause", "html", "ref", "title"):
            self.assertEqual(o[key]["links"],
                             ["link:" + tel + "|call"], key)
            self.assertEqual(o[key]["panel"],
                             [tel + "|call"], key)
        wait = "tel:+15551234567;89"
        self.assertEqual(o["wait"]["links"],
                         ["link:" + wait + "|call"])
        self.assertEqual(o["wait"]["panel"],
                         [wait + "|call"])
        multi = "tel:+18005551234,,1234%23"
        self.assertEqual(o["multi"]["links"],
                         ["link:" + multi + "|call"])
        self.assertEqual(o["multi"]["panel"],
                         [multi + "|call"])
        self.assertEqual(o["angle"]["links"], [
            "link:" + tel + "|+15551234567,89"])
        self.assertEqual(o["angle"]["panel"], [
            tel + "|+15551234567,89"])
        self.assertIn("15551234567",
                      o["angle"]["speech"])
        self.assertIn("89", o["angle"]["speech"])
        dashed = "tel:+1555-123-4567,89"
        self.assertEqual(o["mdAngle"]["links"],
                         ["link:" + dashed + "|call"])
        self.assertEqual(o["mdAngle"]["panel"],
                         [dashed + "|call"])
        self.assertEqual(o["empty"]["links"], [
            "link:" + tel + "|+15551234567,89"])
        self.assertEqual(o["empty"]["panel"], [
            tel + "|+15551234567,89"])
        ext = "tel:+15551234567,89;ext=12"
        self.assertEqual(o["extPause"]["links"],
                         ["link:" + ext + "|call"])
        self.assertEqual(o["extPause"]["panel"],
                         [ext + "|call"])
        for key in ("smsPause", "letters", "trailComma",
                    "trailSemi", "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("15551234567",
                         o["spoiler"]["speech"])
