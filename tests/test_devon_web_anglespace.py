"""Devon web whitespace inside angle destinations.

Before: whitespace inside an angle autolink broke
the whole construct -- ``<https://example.com/a b>``
linked and listed only the truncated head
``https://example.com/a`` (the wrong address),
``<mailto:user name@example.com>`` linked the tail
address, ``<tel:+1 555 123 4567>`` and
``<geo:37.7, -122.4>`` never linked, an HTML href
with a space rendered literal, and every angle
form vanished from read-aloud entirely, though the
markdown angle form already percent-encoded its
spaces and linked whole.

After: space, tab and a soft line break inside an
angle destination ride whole in both UIs --
percent-encoded in the href, listed in the panel,
spoken in read-aloud; a spaced tel number dials
with the spaces stripped and a geo space after the
comma drops, exactly as their markdown forms do.
Credentialed angle forms with whitespace still
stand literal whole, never leaking a tail link or
the password into panel or speech; code,
spoiler-hidden and escaped forms stay literal or
hidden, and unknown schemes still refuse.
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
class AngleSpaceDestTests(unittest.TestCase):
    def test_angle_space_both_uis(self):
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
    angle: "<https://example.com/a b> end",
    angleTab: "<https://example.com/a\tb> end",
    angleWrap: "<https://example.com/a\nb> end",
    angleFtp: "<ftp://example.com/a b> end",
    angleMail: "<mailto:user name@example.com> end",
    angleBareMail: "<user name@example.com> end",
    angleTel: "<tel:+1 555 123 4567> end",
    angleGeo: "<geo:37.7, -122.4> end",
    html: '<a href="https://example.com/a b">' +
      "docs</a> end",
    htmlMail: '<a href="mailto:user name@example.com">' +
      "mail</a> end",
    htmlGeo: '<a href="geo:37.7, -122.4">map</a> end',
    mdTel: "[call](<tel:+1 555 123 4567>) end",
    mdGeo: "[map](<geo:37.7, -122.4>) end",
    mdMail: "[mail](<mailto:user name@example.com>) end",
    table: "| a |\n|---|\n" +
      "| <https://example.com/a b> |",
    cred: "<https://user:secretpass@example.com/a b> end",
    credSpace:
      "<https://user:secret pass@example.com/a> end",
    spoiler: "||<https://example.com/a b>|| shown",
    code: "`<https://example.com/a b>` code",
    escaped: "\\<https://example.com/a b> end",
    unknown: "<javascript:alert(1) > end",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          const texts = [];
          if (b.text) texts.push(b.text);
          (b.header || []).forEach(function (c) {
            texts.push(c); });
          (b.rows || []).forEach(function (row) {
            row.forEach(function (c) {
              texts.push(c); }); });
          texts.forEach(function (cell) {
            links(f.parseRichInline(cell), acc); });
          return acc;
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
        self.assertEqual(o["angle"]["links"], [
            "link:https://example.com/a%20b|"
            "https://example.com/a%20b"])
        self.assertEqual(o["angle"]["panel"], [
            "https://example.com/a%20b|"
            "https://example.com/a%20b"])
        self.assertIn("example.com/a b",
                      o["angle"]["speech"])
        self.assertEqual(o["angleTab"]["links"], [
            "link:https://example.com/a%09b|"
            "https://example.com/a%09b"])
        self.assertEqual(o["angleTab"]["panel"], [
            "https://example.com/a%09b|"
            "https://example.com/a%09b"])
        self.assertIn("example.com/a",
                      o["angleTab"]["speech"])
        self.assertEqual(o["angleWrap"]["links"], [
            "link:https://example.com/a%0Ab|"
            "https://example.com/a%0Ab"])
        self.assertEqual(o["angleWrap"]["panel"], [
            "https://example.com/a%0Ab|"
            "https://example.com/a%0Ab"])
        self.assertIn("example.com/a",
                      o["angleWrap"]["speech"])
        self.assertEqual(o["angleFtp"]["links"], [
            "link:ftp://example.com/a%20b|"
            "ftp://example.com/a%20b"])
        self.assertEqual(o["angleFtp"]["panel"], [
            "ftp://example.com/a%20b|"
            "ftp://example.com/a%20b"])
        self.assertIn("example.com/a b",
                      o["angleFtp"]["speech"])
        for key in ("angleMail", "angleBareMail"):
            self.assertEqual(o[key]["links"], [
                "link:mailto:user%20name@example.com|"
                "user name@example.com"], key)
            self.assertEqual(o[key]["panel"], [
                "mailto:user%20name@example.com|"
                "user name@example.com"], key)
            self.assertIn("user name@example.com",
                          o[key]["speech"], key)
        self.assertEqual(o["angleTel"]["links"], [
            "link:tel:+15551234567|+15551234567"])
        self.assertEqual(o["angleTel"]["panel"], [
            "tel:+15551234567|+15551234567"])
        self.assertIn("555", o["angleTel"]["speech"])
        self.assertEqual(o["angleGeo"]["links"], [
            "link:geo:37.7,-122.4|37.7,-122.4"])
        self.assertEqual(o["angleGeo"]["panel"], [
            "geo:37.7,-122.4|37.7,-122.4"])
        self.assertIn("37.7", o["angleGeo"]["speech"])
        self.assertEqual(o["html"]["links"], [
            "link:https://example.com/a%20b|docs"])
        self.assertEqual(o["html"]["panel"], [
            "https://example.com/a%20b|docs"])
        self.assertEqual(o["htmlMail"]["links"], [
            "link:mailto:user%20name@example.com|mail"])
        self.assertEqual(o["htmlMail"]["panel"], [
            "mailto:user%20name@example.com|mail"])
        self.assertEqual(o["htmlGeo"]["links"], [
            "link:geo:37.7,-122.4|map"])
        self.assertEqual(o["htmlGeo"]["panel"], [
            "geo:37.7,-122.4|map"])
        self.assertEqual(o["mdTel"]["links"], [
            "link:tel:+15551234567|call"])
        self.assertEqual(o["mdTel"]["panel"], [
            "tel:+15551234567|call"])
        self.assertEqual(o["mdGeo"]["links"], [
            "link:geo:37.7,-122.4|map"])
        self.assertEqual(o["mdGeo"]["panel"], [
            "geo:37.7,-122.4|map"])
        self.assertEqual(o["mdMail"]["links"], [
            "link:mailto:user%20name@example.com|mail"])
        self.assertEqual(o["mdMail"]["panel"], [
            "mailto:user%20name@example.com|mail"])
        self.assertEqual(o["table"]["links"], [
            "link:https://example.com/a%20b|"
            "https://example.com/a%20b"])
        self.assertEqual(o["table"]["panel"], [
            "https://example.com/a%20b|"
            "https://example.com/a%20b"])
        self.assertIn("example.com/a b",
                      o["table"]["speech"])
        for key in ("cred", "credSpace", "code",
                    "escaped", "unknown"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        for key in ("cred", "credSpace"):
            self.assertNotIn("secret", o[key]["speech"],
                             key)

        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
