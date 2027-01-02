"""Devon web scheme parameters.

Before: a phone link carrying an extension never
linked or listed in any form --
``[call](tel:+15551234567;ext=89)``, the angle, HTML
and reference forms rendered as literal words, the
reference definition itself showed raw, and an angle
tel with an extension vanished from read-aloud
entirely; a geo link carrying its coordinate system
(``geo:37.7,-122.4;crs=wgs84``) failed alike, though
the bare tel and geo forms did all of it.

After: tel extensions and phone-context and geo
crs parameters link, list and speak in both UIs
under tight grammars; a non-numeric extension, a
tel query, an sms extension and a colon-bearing
crs still refuse; code and spoiler-hidden forms
stay literal or hidden.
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
class SchemeParamsTests(unittest.TestCase):
    def test_scheme_params_both_uis(self):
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
    telExt: "[call](tel:+1-555-123-4567;ext=89) end",
    telExtAngle: "<tel:+15551234567;ext=89> end",
    telExtHtml:
      '<a href="tel:+15551234567;ext=89">call</a> end',
    telExtRef:
      "[call][id]\n\n[id]: tel:+15551234567;ext=89",
    telExtEmpty: "[](tel:+15551234567;ext=89) end",
    telExtTitle:
      '[call](tel:+15551234567;ext=89 "Desk") end',
    telCtx:
      "[call](tel:5551234;phone-context=example.com) end",
    telCtxExt:
      "[call](tel:5551234;ext=89;" +
      "phone-context=+1-555) end",
    telBadExt: "[call](tel:+15551234567;ext=abc) end",
    telEmptyExt: "[call](tel:+15551234567;ext=) end",
    telQuery: "[call](tel:+15551234567?x=1) end",
    smsExt: "[text](sms:+15551234567;ext=89) end",
    geoCrs: "[place](geo:37.7,-122.4;crs=wgs84) end",
    geoCrsU:
      "[place](geo:37.7,-122.4;crs=wgs84;u=10) end",
    geoUCrs:
      "[place](geo:37.7,-122.4;u=10;crs=wgs84) end",
    geoCrsAngle: "<geo:37.7,-122.4;crs=wgs84> end",
    geoCrsRef:
      "[place][id]\n\n[id]: geo:37.7,-122.4;crs=wgs84",
    geoBadCrs:
      "[place](geo:37.7,-122.4;crs=epsg:4326) end",
    spoiler:
      "||[call](tel:+15551234567;ext=89)|| shown",
    code: "`[call](tel:+15551234567;ext=89)` code",
    escaped: "\\<tel:+15551234567;ext=89> end",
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
        tel = "tel:+1-555-123-4567;ext=89"
        for key in ("telExt",):
            self.assertEqual(o[key]["links"],
                             ["link:" + tel + "|call"], key)
            self.assertEqual(o[key]["panel"],
                             [tel + "|call"], key)
        tel2 = "tel:+15551234567;ext=89"
        for key in ("telExtHtml", "telExtRef",
                    "telExtTitle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + tel2 + "|call"], key)
            self.assertEqual(o[key]["panel"],
                             [tel2 + "|call"], key)
        self.assertEqual(o["telExtAngle"]["links"], [
            "link:" + tel2 + "|+15551234567;ext=89"])
        self.assertEqual(o["telExtAngle"]["panel"], [
            tel2 + "|+15551234567;ext=89"])
        self.assertIn("15551234567",
                      o["telExtAngle"]["speech"])
        self.assertEqual(o["telExtEmpty"]["links"], [
            "link:" + tel2 + "|+15551234567;ext=89"])
        self.assertEqual(o["telExtEmpty"]["panel"], [
            tel2 + "|+15551234567;ext=89"])
        self.assertIn("15551234567",
                      o["telExtEmpty"]["speech"])
        ctx = "tel:5551234;phone-context=example.com"
        self.assertEqual(o["telCtx"]["links"],
                         ["link:" + ctx + "|call"])
        self.assertEqual(o["telCtx"]["panel"],
                         [ctx + "|call"])
        ctx2 = ("tel:5551234;ext=89;"
                "phone-context=+1-555")
        self.assertEqual(o["telCtxExt"]["links"],
                         ["link:" + ctx2 + "|call"])
        self.assertEqual(o["telCtxExt"]["panel"],
                         [ctx2 + "|call"])
        geo = "geo:37.7,-122.4;crs=wgs84"
        for key in ("geoCrs", "geoCrsRef"):
            self.assertEqual(o[key]["links"],
                             ["link:" + geo + "|place"], key)
            self.assertEqual(o[key]["panel"],
                             [geo + "|place"], key)
        for key in ("geoCrsU", "geoUCrs"):
            self.assertEqual(o[key]["links"], [
                "link:" + geo + ";u=10|place"], key)
            self.assertEqual(o[key]["panel"], [
                geo + ";u=10|place"], key)
        self.assertEqual(o["geoCrsAngle"]["links"], [
            "link:" + geo + "|37.7,-122.4;crs=wgs84"])
        self.assertEqual(o["geoCrsAngle"]["panel"], [
            geo + "|37.7,-122.4;crs=wgs84"])
        self.assertIn("37.7", o["geoCrsAngle"]["speech"])
        for key in ("telBadExt", "telEmptyExt",
                    "telQuery", "smsExt", "geoBadCrs",
                    "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("15551234567",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
