"""Devon web linked images: [![alt](img)](url).

Before: a reply carrying the standard linked-image form
-- a chart thumbnail or badge that opens its report --
rendered garbled in both UIs: a link labelled "![chart"
pointing at the image file, literal "](" words, then the
real destination as a bare link and a trailing ")". The
links panel listed the image file under that broken label
plus the destination separately.

After: [![alt](https://img)](https://dest) is one
linked-image token in both UIs: the same tap-to-load
button as a plain markdown image (nothing fetched until
tapped, no referrer), and once loaded, tapping the image
opens the destination, not the image file. Titles on
either half are honoured, reference-style halves resolve,
the links panel lists the destination under the alt text
once, and unsafe destinations never become links.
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
class LinkedImageTests(unittest.TestCase):
    def _run(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function appendRichInline",
                      "function copyCodeBlockText")
                .replace("function copyCodeBlockText", ""),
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
        self.assertEqual(
            _grab(JS, "function appendRichInline",
                  "function copyCodeBlockText"),
            _grab(CONSOLE, "function appendRichInline",
                  "function copyCodeBlockText"),
            "appendRichInline must be identical")
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText," +
    " appendRichInline};")();
  const linked =
    "[![chart](https://img.example/c.png)]" +
    "(https://example.com/report)";
  return {
    basic: f.parseRichInline("See " + linked + " now"),
    titled: f.parseRichInline(
      "[![alt](https://i.example/x.png \"cap\")]" +
      "(https://example.com \"Report\")"),
    angle: f.parseRichInline(
      "[![a](<https://i.example/x.png>)]" +
      "(<https://example.com/r>)"),
    parenPath: f.parseRichInline(
      "[![a](https://i.example/x_(1).png)]" +
      "(https://example.com/r_(2))"),
    emptyAlt: f.parseRichInline(
      "[![](https://i.example/x.png)]" +
      "(https://example.com)"),
    jsOuter: f.parseRichInline(
      "[![a](https://i.example/x.png)]" +
      "(javascript:alert(1))"),
    httpImg: f.parseRichInline(
      "[![a](http://i.example/x.png)]" +
      "(https://example.com)"),
    codeSpan: f.parseRichInline("`" + linked + "`"),
    inBold: f.parseRichInline("**" + linked + "**"),
    refBoth: f.parseRichInline(f.parseRichBlocks(
      "[![chart][img]][rep]\n\n" +
      "[img]: https://img.example/c.png\n" +
      "[rep]: https://example.com/report")[0].text),
    refOuter: f.parseRichInline(f.parseRichBlocks(
      "[![chart](https://img.example/c.png)][rep]\n\n" +
      "[rep]: https://example.com/report")[0].text),
    refInner: f.parseRichInline(f.parseRichBlocks(
      "[![chart][img]](https://example.com/report)\n\n" +
      "[img]: https://img.example/c.png")[0].text),
    panel: f.extractEntryLinks(
      "See " + linked + " and https://shown.example/x"),
    panelRef: f.extractEntryLinks(
      "[![chart][img]][rep]\n\n" +
      "[img]: https://img.example/c.png\n" +
      "[rep]: https://example.com/report"),
    speech: f.readAloudSpeechText("See " + linked + " now"),
    dom: (function () {
      const made = [];
      global.document = {
        createElement: function (tag) {
          const el = { tag: tag, children: [],
            attrs: {}, listeners: {},
            setAttribute: function (k, v) {
              this.attrs[k] = v; },
            addEventListener: function (k, fn) {
              this.listeners[k] = fn; },
            appendChild: function (c) {
              this.children.push(c); c.parentNode = this; },
            replaceChild: function (n, o) {
              const i = this.children.indexOf(o);
              this.children[i] = n; n.parentNode = this; } };
          made.push(el);
          return el;
        },
        createTextNode: function (t) {
          return { text: t }; }
      };
      const parent = { children: [],
        appendChild: function (c) {
          this.children.push(c); c.parentNode = this; },
        replaceChild: function (n, o) {
          const i = this.children.indexOf(o);
          this.children[i] = n; n.parentNode = this; } };
      f.appendRichInline(parent,
        f.parseRichInline(linked), "rich-", "code", null);
      const btn = parent.children[0];
      const before = { tag: btn.tag, text: btn.textContent,
        aria: btn.attrs["aria-label"] || "" };
      btn.listeners.click();
      const wrap = parent.children[0];
      const img = wrap.children[0];
      return { before: before, wrapTag: wrap.tag,
        wrapHref: wrap.href, imgSrc: img.src,
        imgAlt: img.alt, referrer: img.referrerPolicy };
    })()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        # read-aloud differs between UIs in unrelated ways;
        # everything else must agree exactly.
        speech = [r.pop("speech") for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_linked_image_both_uis(self):
        r = self._run()
        self.assertEqual(r["basic"], [
            {"type": "text", "text": "See "},
            {"type": "linked-image",
             "href": "https://example.com/report",
             "src": "https://img.example/c.png",
             "alt": "chart"},
            {"type": "text", "text": " now"}])
        self.assertEqual(r["titled"], [
            {"type": "linked-image",
             "href": "https://example.com",
             "src": "https://i.example/x.png",
             "alt": "alt", "title": "Report"}])
        self.assertEqual(r["angle"][0]["type"],
                         "linked-image")
        self.assertEqual(r["angle"][0]["href"],
                         "https://example.com/r")
        self.assertEqual(r["parenPath"][0]["src"],
                         "https://i.example/x_(1).png")
        self.assertEqual(r["parenPath"][0]["href"],
                         "https://example.com/r_(2)")
        self.assertEqual(r["emptyAlt"][0]["alt"], "")
        hrefs = [t.get("href", "") for t in r["jsOuter"]]
        self.assertFalse(
            any(h.startswith("javascript:") for h in hrefs),
            r["jsOuter"])
        self.assertNotIn("linked-image",
                         [t["type"] for t in r["httpImg"]])
        self.assertEqual(r["codeSpan"][0]["type"], "code")
        self.assertEqual(r["inBold"][0]["type"], "strong")
        self.assertEqual(
            r["inBold"][0]["children"][0]["type"],
            "linked-image")
        for key in ("refBoth", "refOuter", "refInner"):
            toks = r[key][0].get("tokens") or \
                r[key][0].get("children") or []
            flat = json.dumps(r[key])
            self.assertIn('"linked-image"', flat, key)
            self.assertIn("https://example.com/report",
                          flat, key)
            self.assertNotIn("![chart", flat, key)
        self.assertEqual(r["panel"], [
            {"href": "https://example.com/report",
             "label": "chart"},
            {"href": "https://shown.example/x",
             "label": "https://shown.example/x"}])
        self.assertEqual(r["panelRef"], [
            {"href": "https://example.com/report",
             "label": "chart"}])
        for speech in r["speech"]:
            self.assertIn("Image: chart", speech)
            self.assertNotIn("img.example", speech)
            self.assertNotIn("](", speech)

    def test_linked_image_dom_tap_to_load(self):
        r = self._run()
        dom = r["dom"]
        self.assertEqual(dom["before"]["tag"], "button")
        self.assertIn("Load image: chart",
                      dom["before"]["text"])
        self.assertIn("img.example", dom["before"]["text"])
        self.assertIn("Nothing was fetched yet",
                      dom["before"]["aria"])
        self.assertIn("example.com", dom["before"]["aria"])
        self.assertEqual(dom["wrapTag"], "a")
        self.assertEqual(dom["wrapHref"],
                         "https://example.com/report")
        self.assertEqual(dom["imgSrc"],
                         "https://img.example/c.png")
        self.assertEqual(dom["imgAlt"], "chart")
        self.assertEqual(dom["referrer"], "no-referrer")


if __name__ == "__main__":
    unittest.main()
