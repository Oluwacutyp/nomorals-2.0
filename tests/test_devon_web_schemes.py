"""Devon web tel/sms/ftp destinations.

Before: a phone or file link never linked or listed
in any form -- ``[call](tel:+15551234567)``,
``<tel:+15551234567>``, the HTML and reference forms
and every ``ftp://`` form rendered as literal words,
the reference definition itself showed raw, and an
angle tel/sms vanished from read-aloud entirely,
though mailto forms did all of it and speech already
treated ftp as an address.

After: tel/sms numbers and ftp destinations link,
list and speak in both UIs like mailto and http;
a credentialed ftp destination stands literal,
mints no email tail, and its password never lists
or speaks; javascript/data/file/vbscript/geo and
invalid numbers still refuse; code, spoiler-hidden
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
class SchemeDestTests(unittest.TestCase):
    def test_tel_sms_ftp_both_uis(self):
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
    telMd: "[call](tel:+1-555-123-4567) end",
    telAngle: "<tel:+15551234567> end",
    telHtml: '<a href="tel:+15551234567">call</a> end',
    telRef: "[call][id]\n\n[id]: tel:+15551234567",
    telSpaced: "[call](<tel:+1 555 123 4567>) end",
    telUpper: "[call](TEL:+15551234567) end",
    telEmpty: "[](tel:+15551234567) end",
    telHtmlEmpty: '<a href="tel:+15551234567"></a> end',
    smsMd: "[text](sms:+15551234567?&body=hi) end",
    smsAngle: "<sms:+15551234567> end",
    ftpMd: "[file](ftp://example.com/pub/f.txt) end",
    ftpAngle: "<ftp://example.com/pub/f.txt> end",
    ftpHtml: '<a href="ftp://example.com/f.txt">' +
      "file</a> end",
    ftpRef: "[file][id]\n\n[id]: ftp://example.com/f.txt",
    ftpBare: "get ftp://example.com/pub/f.txt now",
    ftpEmpty: "[](ftp://example.com/f.txt) end",
    ftpCred: "[file](ftp://user:secretpw@" +
      "example.com/f.txt) end",
    ftpCredAngle: "<ftp://user:secretpw@" +
      "example.com/f.txt> end",
    ftpCredEmpty: "[](ftp://user:secretpw@" +
      "example.com/f.txt) end",
    jsMd: "[x](javascript:alert(1)) end",
    dataMd: "[x](data:text/html;base64,SGVsbG8=) end",
    fileMd: "[x](file:///etc/passwd) end",
    geoMd: "[place](geo:37.7,-122.4) end",
    telInvalid: "[call](tel:abc) end",
    telShort: "[call](tel:12) end",
    spoiler: "||[call](tel:+15551234567)|| shown",
    code: "`[call](tel:+15551234567)` code",
    escaped: "\\<tel:+15551234567> end",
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
        for key in ("telMd", "telHtml", "telRef"):
            self.assertIn(
                o[key]["links"][0].split("|")[1], "call",
                key)
            self.assertTrue(
                o[key]["links"][0].startswith(
                    "link:tel:+"), key)
            self.assertTrue(
                o[key]["panel"][0].startswith("tel:+"),
                key)
        self.assertEqual(o["telMd"]["links"], [
            "link:tel:+1-555-123-4567|call"])
        self.assertEqual(o["telMd"]["panel"], [
            "tel:+1-555-123-4567|call"])
        for key in ("telAngle", "smsAngle"):
            self.assertEqual(len(o[key]["links"]), 1, key)
            self.assertEqual(len(o[key]["panel"]), 1, key)
            self.assertIn("+15551234567",
                          o[key]["speech"], key)
        self.assertEqual(o["telSpaced"]["links"], [
            "link:tel:+15551234567|call"])
        self.assertEqual(o["telSpaced"]["panel"], [
            "tel:+15551234567|call"])
        self.assertEqual(o["telUpper"]["links"], [
            "link:tel:+15551234567|call"])
        for key in ("telEmpty", "telHtmlEmpty"):
            self.assertEqual(o[key]["links"], [
                "link:tel:+15551234567|+15551234567"],
                key)
            self.assertEqual(o[key]["panel"], [
                "tel:+15551234567|+15551234567"], key)
            self.assertIn("+15551234567",
                          o[key]["speech"], key)
        self.assertEqual(o["smsMd"]["links"], [
            "link:sms:+15551234567?&body=hi|text"])
        self.assertEqual(o["smsMd"]["panel"], [
            "sms:+15551234567?&body=hi|text"])
        for key in ("ftpMd", "ftpHtml", "ftpRef"):
            self.assertEqual(len(o[key]["links"]), 1, key)
            self.assertTrue(
                o[key]["links"][0].startswith(
                    "link:ftp://example.com/"), key)
            self.assertEqual(len(o[key]["panel"]), 1, key)
        self.assertEqual(o["ftpAngle"]["links"], [
            "link:ftp://example.com/pub/f.txt|"
            "ftp://example.com/pub/f.txt"])
        self.assertEqual(o["ftpAngle"]["panel"], [
            "ftp://example.com/pub/f.txt|"
            "ftp://example.com/pub/f.txt"])
        self.assertIn("example.com/pub/f.txt",
                      o["ftpAngle"]["speech"])
        self.assertEqual(o["ftpBare"]["links"], [
            "link:ftp://example.com/pub/f.txt|"
            "ftp://example.com/pub/f.txt"])
        self.assertEqual(o["ftpBare"]["panel"], [
            "ftp://example.com/pub/f.txt|"
            "ftp://example.com/pub/f.txt"])
        self.assertIn("link", o["ftpBare"]["speech"])
        self.assertEqual(o["ftpEmpty"]["links"], [
            "link:ftp://example.com/f.txt|"
            "ftp://example.com/f.txt"])
        self.assertIn("example.com/f.txt",
                      o["ftpEmpty"]["speech"])
        for key in ("ftpCred", "ftpCredAngle",
                    "ftpCredEmpty"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
            self.assertNotIn("secretpw",
                             o[key]["speech"], key)
            self.assertNotIn("pw@example",
                             o[key]["speech"], key)
        for key in ("jsMd", "dataMd", "fileMd", "geoMd",
                    "telInvalid", "telShort",
                    "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("15551234567",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
