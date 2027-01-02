"""Devon web markdown link forms: title, parens, angle.

Before: a reply carrying [docs](https://... "Title"), a
Wikipedia-style [wiki](https://.../Foo_(bar)) link, an
angle destination [docs](<https://...>) or an angle
autolink <https://...> rendered as literal brackets and
angle marks around a raw URL in both UIs -- the words
Devon chose as the link text were never the link.

After: those forms become one clean link token (title
kept for the rendered anchor), https images with a
parenthesised path segment load the same way, and the
links panel lists the chosen label. javascript:/data:/
credential forms and code-span copies stay literal, and
a credential angle autolink never leaks an authority.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class MdLinkFormsTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_link_forms_both_uis(self):
        rich = [self._extract(JS, "rich-render"),
                self._extract(CONSOLE, "rich-render")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        panel = [self._extract(JS, "links-panel"),
                 self._extract(CONSOLE, "links-panel")]
        self.assertEqual(panel[0], panel[1],
                         "links-panel block must be identical")
        script = """
const payload = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const rich = payload[0];
const panel = payload[1];
const out = rich.map(function (block, idx) {
  const f = new Function(block +
    ";return {parseRichInline};")();
  const T = function (s) { return f.parseRichInline(s); };
  const kinds = function (ts) {
    return ts.map(function (t) {
      return {type: t.type, href: t.href || "",
        title: t.title || "", text: t.text || "",
        kids: (t.children || []).map(function (c) {
          return c.text || ""; }).join("")};
    });
  };
  const g = new Function(block + panel[idx] +
    ";return {extractEntryLinks};")();
  return {
    titled: kinds(T('[docs](https://example.com/d "The Docs") here')),
    singleTitle: kinds(T("[docs](https://example.com/d 'Docs')")),
    parenTitle: kinds(T("[docs](https://example.com/d (Docs))")),
    wiki: kinds(T("[wiki](https://en.wikipedia.org/wiki/Foo_(bar)) here")),
    angleDest: kinds(T("[docs](<https://example.com/d>) here")),
    angleAuto: kinds(T("see <https://example.com/docs> now")),
    angleMail: kinds(T("mail <help@example.com> please")),
    imgParen: kinds(T("![kite](https://cdn.example.com/a_(1).png)")),
    js: kinds(T('[x](javascript:alert(1) "t")')),
    data: kinds(T("[x](data:text/html,hi)")),
    cred: kinds(T("[x](https://user:pass@example.com/d)")),
    credAngle: kinds(T("see <https://user:pass@cred.example/d> end")),
    code: kinds(T('`[docs](https://example.com/d "T")`')),
    plain: kinds(T("[docs](https://example.com/d)")),
    panelTitled: g.extractEntryLinks(
      '[docs](https://example.com/d "The Docs")'),
    panelWiki: g.extractEntryLinks(
      "[wiki](https://en.wikipedia.org/wiki/Foo_(bar))"),
    panelAngle: g.extractEntryLinks(
      "[docs](<https://example.com/d>)")
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps([rich, panel]),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            def links(key):
                return [t for t in got[key]
                        if t["type"] == "link"]
            self.assertEqual(links("titled"), [{
                "type": "link",
                "href": "https://example.com/d",
                "title": "The Docs", "text": "",
                "kids": "docs"}])
            self.assertEqual(
                [t["text"] for t in got["titled"]
                 if t["type"] == "text"], [" here"])
            self.assertEqual(
                links("singleTitle")[0]["title"], "Docs")
            self.assertEqual(
                links("parenTitle")[0]["title"], "Docs")
            self.assertEqual(links("wiki"), [{
                "type": "link",
                "href":
                    "https://en.wikipedia.org/wiki/Foo_(bar)",
                "title": "", "text": "", "kids": "wiki"}])
            self.assertEqual(
                [t["text"] for t in got["wiki"]
                 if t["type"] == "text"], [" here"])
            self.assertEqual(
                links("angleDest")[0]["href"],
                "https://example.com/d")
            self.assertEqual(
                links("angleAuto")[0]["href"],
                "https://example.com/docs")
            self.assertEqual(
                "".join(t["text"] for t in got["angleAuto"]
                        if t["type"] == "text"), "see  now")
            self.assertEqual(
                links("angleMail")[0]["href"],
                "mailto:help@example.com")
            self.assertEqual(
                "".join(t["text"] for t in got["angleMail"]
                        if t["type"] == "text"),
                "mail  please")
            imgs = [t for t in got["imgParen"]
                    if t["type"] == "image"]
            self.assertEqual(
                [t["href"] for t in imgs],
                ["https://cdn.example.com/a_(1).png"])
            for key in ("js", "data", "cred", "code"):
                self.assertEqual(links(key), [], key)
            self.assertEqual(links("credAngle"), [])
            self.assertEqual(
                links("plain")[0]["href"],
                "https://example.com/d")
            self.assertEqual(got["panelTitled"], [{
                "href": "https://example.com/d",
                "label": "docs"}])
            self.assertEqual(got["panelWiki"], [{
                "href":
                    "https://en.wikipedia.org/wiki/Foo_(bar)",
                "label": "wiki"}])
            self.assertEqual(got["panelAngle"], [{
                "href": "https://example.com/d",
                "label": "docs"}])

    def test_title_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue("a.title = t.title" in source)


if __name__ == "__main__":
    unittest.main()
