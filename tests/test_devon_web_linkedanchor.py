"""Devon web linked images to in-message anchors.

Before: a plain contents jump ([Install](#install))
worked, but the same destination on a linked image --
[![chart](https://img)](#results), the thumbnail that
jumps to its section -- silently dropped the destination
in both UIs: the tap-to-load image stood alone, tapping
it after loading opened the image file, a non-https
image half lost the jump entirely instead of degrading
to a labelled jump, and the links panel listed the
image file the reader was never offered. Reference and
HTML-wrapped forms dropped it the same way.

After: the anchor rides the linked-image token
(href "#results", target "results"); once loaded,
tapping jumps to the heading in the same message
(router hash untouched, details opened, focus moved,
exactly as a plain anchor). A non-https image half
degrades to an anchor jump labelled with the alt text.
The panel lists nothing for the in-message destination,
matching a plain anchor. Unsafe destinations still
never link; code/spoiler forms stay literal/hidden.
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
class LinkedAnchorTests(unittest.TestCase):
    def test_linked_anchor_both_uis(self):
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
        img = "https://img.example/c.png"
        cases = {
            "basic": "[![chart](%s)](#results) end" % img,
            "titled": '[![chart](%s)](#results "Go") end'
                      % img,
            "angle": "[![chart](%s)](<#results>) end" % img,
            "refOuter": "[![chart](%s)][d] end\n\n"
                        "[d]: #results" % img,
            "refBoth": "[![chart][i]][d] end\n\n"
                       "[i]: %s\n[d]: #results" % img,
            "htmlWrap": '<a href="#results"><img src="%s" '
                        'alt="chart"></a> end' % img,
            "relImg": "[![chart](/img/c.png)](#results) end",
            "httpImg": "[![chart](http://img.example/c.png)]"
                       "(#results) end",
            "htmlRelImg": '<a href="#results"><img '
                          'src="/img/c.png" alt="chart">'
                          '</a> end',
            "jsOuter": "[![chart](%s)]"
                       "(javascript:alert(1)) end" % img,
            "spoiler": "||[![chart](%s)](#results)|| end"
                       % img,
            "code": "`[![chart](%s)](#results)` end" % img,
            "table": "| a |\n| --- |\n| [![chart](%s)]"
                     "(#results) |" % img,
            "plain": "[jump](#results) end",
        }
        script = r"""
const input = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = input.blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText," +
    " appendRichInline};")();
  function simp(toks) {
    return toks.map(function (t) {
      const o = { type: t.type };
      if (t.text !== undefined) o.text = t.text;
      if (t.href) o.href = t.href;
      if (t.src) o.src = t.src;
      if (t.alt !== undefined) o.alt = t.alt;
      if (t.title) o.title = t.title;
      if (t.target) o.target = t.target;
      if (t.children) o.children = simp(t.children);
      return o;
    });
  }
  const o = {};
  Object.keys(input.cases).forEach(function (k) {
    const blocks = f.parseRichBlocks(input.cases[k]);
    o[k] = {
      toks: blocks.flatMap(function (b) {
        const acc = b.text
          ? simp(f.parseRichInline(b.text)) : [];
        (b.rows || []).forEach(function (row) {
          row.forEach(function (cell) {
            simp(f.parseRichInline(cell))
              .forEach(function (t) { acc.push(t); });
          });
        });
        return acc;
      }),
      panel: f.extractEntryLinks(input.cases[k]),
      speech: f.readAloudSpeechText(input.cases[k]),
    };
  });
  o.dom = (function () {
    const jumped = [];
    const dest = { parentNode: null,
      scrollIntoView: function () {
        jumped.push("scroll"); },
      focus: function () { jumped.push("focus"); } };
    global.document = {
      createElement: function (tag) {
        return { tag: tag, children: [], attrs: {},
          listeners: {},
          setAttribute: function (k, v) {
            this.attrs[k] = v; },
          addEventListener: function (k, fn) {
            this.listeners[k] = fn; },
          appendChild: function (c) {
            this.children.push(c); c.parentNode = this; },
          replaceChild: function (n, old) {
            const i = this.children.indexOf(old);
            this.children[i] = n; n.parentNode = this; } };
      },
      createTextNode: function (t) { return { text: t }; },
      getElementById: function (id) {
        jumped.push(id);
        return id === "msg1-h-results" ? dest : null; }
    };
    const parent = { children: [],
      appendChild: function (c) {
        this.children.push(c); c.parentNode = this; },
      replaceChild: function (n, old) {
        const i = this.children.indexOf(old);
        this.children[i] = n; n.parentNode = this; } };
    f.appendRichInline(parent, f.parseRichInline(
      input.cases.basic), "rich-", "code",
      { id: "msg1" });
    const btn = parent.children[0];
    const aria = btn.attrs["aria-label"] || "";
    btn.listeners.click();
    const wrap = parent.children[0];
    const imgEl = wrap.children[0];
    if (wrap.listeners && wrap.listeners.click)
      wrap.listeners.click();
    return { aria: aria, wrapTag: wrap.tag,
      wrapType: wrap.type || "",
      wrapHref: wrap.href || "",
      imgSrc: imgEl.src, jumped: jumped };
  })();
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(
                {"blocks": blocks, "cases": cases}),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]
        for key in ("basic", "titled", "angle", "refOuter",
                    "refBoth", "htmlWrap", "table"):
            linked = [t for t in o[key]["toks"]
                      if t["type"] == "linked-image"]
            self.assertEqual(len(linked), 1, (key, o[key]))
            self.assertEqual(linked[0]["href"], "#results",
                             (key, o[key]))
            self.assertEqual(linked[0]["target"], "results",
                             (key, o[key]))
            self.assertEqual(linked[0]["src"], img,
                             (key, o[key]))
            self.assertEqual(o[key]["panel"], [],
                             (key, o[key]))
        self.assertEqual(
            [t for t in o["titled"]["toks"]
             if t["type"] == "linked-image"][0]["title"],
            "Go", o["titled"])
        for key in ("relImg", "httpImg", "htmlRelImg"):
            anchors = [t for t in o[key]["toks"]
                       if t["type"] == "anchor"]
            self.assertEqual(len(anchors), 1, (key, o[key]))
            self.assertEqual(anchors[0]["target"], "results",
                             (key, o[key]))
            self.assertEqual(
                anchors[0]["children"],
                [{"type": "text", "text": "chart"}],
                (key, o[key]))
            self.assertEqual(o[key]["panel"], [],
                             (key, o[key]))
        self.assertFalse(
            any("javascript:" in json.dumps(t)
                for t in o["jsOuter"]["toks"]),
            o["jsOuter"])
        self.assertEqual(o["spoiler"]["panel"], [],
                         o["spoiler"])
        self.assertIn("Spoiler hidden",
                      o["spoiler"]["speech"], o["spoiler"])
        self.assertEqual(o["code"]["toks"][0]["type"],
                         "code", o["code"])
        self.assertEqual(o["code"]["panel"], [], o["code"])
        self.assertEqual(o["plain"]["panel"], [], o["plain"])
        self.assertIn("Image: chart", o["basic"]["speech"],
                      o["basic"])
        dom = o["dom"]
        self.assertIn("jumps to section results",
                      dom["aria"], dom)
        self.assertEqual(dom["wrapTag"], "button", dom)
        self.assertEqual(dom["wrapHref"], "", dom)
        self.assertEqual(dom["imgSrc"], img, dom)
        self.assertEqual(
            dom["jumped"],
            ["msg1-h-results", "scroll", "focus"], dom)


if __name__ == "__main__":
    unittest.main()
