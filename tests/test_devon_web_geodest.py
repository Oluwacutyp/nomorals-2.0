"""Devon web geo destinations.

Before: a maps link never linked or listed in any
form -- ``[place](geo:37.7,-122.4)``, the angle, HTML
and reference forms rendered as literal words, the
reference definition itself showed raw, and an angle
geo vanished from read-aloud entirely, though tel,
sms and mailto forms did all of it.

After: geo coordinates link, list and speak in both
UIs like tel/sms, under a tight coordinate grammar
(latitude/longitude ranges, optional altitude,
uncertainty and query); invalid coordinates and
dangerous schemes still refuse; code, spoiler-hidden
and escaped forms stay literal or hidden.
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
class GeoDestTests(unittest.TestCase):
    def test_geo_both_uis(self):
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
    geoMd: "[place](geo:37.7,-122.4) end",
    geoAngle: "<geo:37.7,-122.4> end",
    geoHtml: '<a href="geo:37.7,-122.4">place</a> end',
    geoRef: "[place][id]\n\n[id]: geo:37.7,-122.4",
    geoUpper: "[place](GEO:37.7,-122.4) end",
    geoEmpty: "[](geo:37.7,-122.4) end",
    geoQuery: "[cafe](geo:0,0?q=cafe) end",
    geoAltU: "[peak](geo:46.5,8.0,1200;u=35) end",
    geoTitle: '[place](geo:37.7,-122.4 "SF") end',
    geoBadLat: "[place](geo:999,-122.4) end",
    geoBadLng: "[place](geo:37.7,-999) end",
    geoWords: "[place](geo:home) end",
    geoBare: "meet geo:37.7,-122.4 now",
    jsMd: "[x](javascript:alert(1)) end",
    spoiler: "||[place](geo:37.7,-122.4)|| shown",
    code: "`[place](geo:37.7,-122.4)` code",
    escaped: "\\<geo:37.7,-122.4> end",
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
        for key in ("geoMd", "geoHtml", "geoRef",
                    "geoUpper", "geoTitle"):
            self.assertEqual(o[key]["links"], [
                "link:geo:37.7,-122.4|place"], key)
            self.assertEqual(o[key]["panel"], [
                "geo:37.7,-122.4|place"], key)
        self.assertEqual(o["geoAngle"]["links"], [
            "link:geo:37.7,-122.4|37.7,-122.4"])
        self.assertEqual(o["geoAngle"]["panel"], [
            "geo:37.7,-122.4|37.7,-122.4"])
        self.assertIn("37.7", o["geoAngle"]["speech"])
        self.assertEqual(o["geoEmpty"]["links"], [
            "link:geo:37.7,-122.4|37.7,-122.4"])
        self.assertEqual(o["geoEmpty"]["panel"], [
            "geo:37.7,-122.4|37.7,-122.4"])
        self.assertIn("37.7", o["geoEmpty"]["speech"])
        self.assertEqual(o["geoQuery"]["links"], [
            "link:geo:0,0?q=cafe|cafe"])
        self.assertEqual(o["geoQuery"]["panel"], [
            "geo:0,0?q=cafe|cafe"])
        self.assertEqual(o["geoAltU"]["links"], [
            "link:geo:46.5,8.0,1200;u=35|peak"])
        self.assertEqual(o["geoAltU"]["panel"], [
            "geo:46.5,8.0,1200;u=35|peak"])
        for key in ("geoBadLat", "geoBadLng",
                    "geoWords", "geoBare", "jsMd",
                    "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("37.7", o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
