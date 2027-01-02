"""Devon web footnote markers inside rich containers.

Before: a sourced claim inside a <details> fold (or a
quote, an alert, or a definition) -- "Claim.[^1]" in the
fold, "[^1]: source" after it -- rendered with the marker
degraded to a plain digit glued to the sentence
("Claim.1") and no superscript jump button, while the
note still collected at the end of the reply. The marker
was extracted at the top level, then the recursive render
of the container stripped its sentinel.

After: the marker survives recursive rendering as a real
superscript jump button in every container, nested folds
included, and the note's back button reopens a closed
fold to reveal the marker it returns to. A raw sentinel
copy in the reply words still cannot spoof a marker, and
a footnote defined locally inside a quote still resolves.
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
class FootnoteContainerTests(unittest.TestCase):
    def test_footnote_markers_in_containers_both_uis(self):
        rich = [_grab(JS, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(CONSOLE, "/* rich-render:start",
                      "/* rich-render:end */")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        dom = [_grab(JS, "function appendRichBlocks",
                     "\n}\n"),
               _grab(CONSOLE, "function appendRichBlocks",
                     "\n}\n")]
        self.assertEqual(dom[0], dom[1],
                         "appendRichBlocks must be identical")
        sources = []
        for source in (JS, CONSOLE):
            dom_start = source.index(
                "function copyCodeBlockText")
            dom_end = source.index(
                "\n}\n",
                source.index("function appendRichBlocks")) + 3
            sources.append(
                _grab(source, "/* code-render:start",
                      "/* code-render:end */") + "\n" +
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */") + "\n" +
                _grab(source, "function appendRichInline",
                      "\n}\n") + "\n" +
                source[dom_start:dom_end])
        script = r"""
const sources = JSON.parse(require("fs").readFileSync(0, "utf8"));
function makeNode(tag) {
  return { tag: tag, children: [], style: {},
    className: "", textContent: "", type: "", id: "",
    open: false, parentNode: null, listeners: {},
    appendChild: function (c) {
      c.parentNode = this; this.children.push(c); },
    setAttribute: function (n, v) { this[n] = v; },
    addEventListener: function (n, fn) {
      this.listeners[n] = fn; },
    scrollIntoView: function () { this.scrolled = true; },
    focus: function () { this.focused = true; } };
}
const out = sources.map(function (src, idx) {
  const byId = {};
  const document = {
    createElement: makeNode,
    createTextNode: function (t) {
      return { tag: "#text", text: t, children: [],
        textContent: t, parentNode: null }; },
    getElementById: function (id) {
      return byId[id] || null; } };
  const f = new Function("document", src +
    ";function applyTextDir() {}" +
    ";return appendRichBlocks;")(document);
  const prefix = idx === 0 ? "chat-rich-" : "rich";
  const codeClass = idx === 0 ? "chat-inline-code"
    : "inlinecode";
  function render(msg) {
    const root = makeNode("div");
    f(root, msg, prefix, codeClass);
    const nodes = [];
    (function walk(node, depth) {
      nodes.push({ node: node, depth: depth });
      if (node.id) byId[node.id] = node;
      (node.children || []).forEach(function (c) {
        walk(c, depth + 1); });
    })(root, 0);
    return nodes;
  }
  function shape(nodes) {
    return nodes.map(function (e) {
      return { tag: e.node.tag, depth: e.depth,
        className: e.node.className || "",
        text: e.node.tag === "#text" ? e.node.text
          : (e.node.children.length ? ""
            : e.node.textContent || "") }; });
  }
  const cases = {
    details: "Intro\n\n<details>\n" +
      "<summary>Depth</summary>\n\n" +
      "Claim inside fold.[^1]\n\n</details>\n\n" +
      "[^1]: Source note",
    quote: "Intro\n\n> Quoted claim.[^1]\n\n" +
      "[^1]: Source note",
    alert: "> [!WARNING]\n> Careful claim.[^1]\n\n" +
      "[^1]: Source note",
    deflist: "Term\n: Meaning claim.[^1]\n\n" +
      "[^1]: Source note",
    nested: "<details>\n<summary>Outer</summary>\n\n" +
      "<details>\n<summary>Inner</summary>\n\n" +
      "Deep claim.[^1]\n\n</details>\n\n</details>\n\n" +
      "[^1]: Source note",
    plain: "Claim.[^1]\n\n[^1]: Source note",
    spoof: "Fake \uE0001\uE001 marker\n\n" +
      "Real.[^1]\n\n[^1]: Source note",
    quoteLocal: "> Quoted.[^1]\n> [^1]: Local note",
    defInside: "<details>\n<summary>D</summary>\n\n" +
      "Claim.[^1]\n\n[^1]: Inside note\n\n</details>"
  };
  const got = {};
  Object.keys(cases).forEach(function (k) {
    got[k] = shape(render(cases[k])); });
  /* Back-button reveal: render the fold case, close the
   * fold as a reader would, then tap the note's back
   * button -- it must reopen the fold and land on the
   * marker. */
  const nodes = render(cases.details);
  const det = nodes.map(function (e) { return e.node; })
    .filter(function (n) { return n.tag === "details"; })[0];
  const back = nodes.map(function (e) { return e.node; })
    .filter(function (n) {
      return (n.className || "").indexOf(
        "footnote-back") !== -1; })[0];
  const ref = nodes.map(function (e) { return e.node; })
    .filter(function (n) {
      return (n.className || "").indexOf(
        "footnote-ref") !== -1; })[0];
  let reveal = { hasRef: !!ref, hasBack: !!back };
  if (det && back && back.listeners.click) {
    det.open = false;
    back.listeners.click();
    reveal.openAfterBack = !!det.open;
    reveal.refScrolled = !!(ref && ref.scrolled);
    reveal.refFocused = !!(ref && ref.focused);
  }
  got.reveal = reveal;
  return got;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(sources),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            for key in ("details", "quote", "alert",
                        "deflist", "nested", "plain",
                        "defInside"):
                tree = got[key]
                refs = [n for n in tree
                        if "footnote-ref" in n["className"]]
                self.assertEqual(
                    len(refs), 1,
                    key + ": one superscript jump button")
                self.assertEqual(refs[0]["text"], "1", key)
                texts = [n["text"] for n in tree]
                self.assertFalse(
                    any(t.endswith("claim.1") or
                        t.endswith("Claim.1")
                        for t in texts),
                    key + ": marker not glued to sentence")
                self.assertTrue(
                    any("note" in t for t in texts),
                    key + ": note still collected")
            # The fold marker sits inside the details,
            # deeper than the summary.
            tree = got["details"]
            tags = [n["tag"] for n in tree]
            ref_at = [i for i, n in enumerate(tree)
                      if "footnote-ref" in
                      n["className"]][0]
            self.assertGreater(ref_at, tags.index("summary"))
            self.assertGreater(
                tree[ref_at]["depth"],
                tree[tags.index("details")]["depth"])
            # A raw sentinel in the reply words cannot
            # spoof a second marker; only the real one
            # becomes a button.
            spoof_refs = [n for n in got["spoof"]
                          if "footnote-ref" in
                          n["className"]]
            self.assertEqual(len(spoof_refs), 1,
                             "sentinel copy stays inert")
            # A footnote defined locally inside a quote
            # still resolves with its note.
            local_refs = [n for n in got["quoteLocal"]
                          if "footnote-ref" in
                          n["className"]]
            self.assertEqual(len(local_refs), 1)
            self.assertTrue(any(
                "Local note" in n["text"]
                for n in got["quoteLocal"]))
            # Back button reopens the closed fold and
            # lands on the marker.
            self.assertTrue(got["reveal"]["hasRef"])
            self.assertTrue(got["reveal"]["hasBack"])
            self.assertTrue(got["reveal"]["openAfterBack"],
                            "back reopens the fold")
            self.assertTrue(got["reveal"]["refScrolled"])
            self.assertTrue(got["reveal"]["refFocused"])
    def test_footnote_container_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "function extractRichFootnotes(text, "
                "keepMarkers)", source)
            self.assertIn(
                "function parseRichBlocks(text, keepMarkers)",
                source)
            self.assertIn("parseRichBlocks(text, keepMarkers)",
                          source)
            # Every recursive container render passes the
            # already-extracted marker through.
            self.assertGreaterEqual(
                source.count("fnCtx, true)"), 4)


if __name__ == "__main__":
    unittest.main()
