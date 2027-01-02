"""Devon web proto-id map guard 4 (runtime caches).

Protomaps 1-3 made the pure-block id maps
null-prototype, but the DOM runtime caches keyed by
raw entry/media id stayed plain objects in one or
both UIs: openEditBoxes, the edit-stash byId, the
lightbox url cache, the console media/gallery/
voice/document/image/video url caches, the console
mergeServer known set, dropRefusedLegacy ids and
anchorSeen. A synced id "constructor" or "toString"
read as already cached/known: its image showed
"Media unavailable: undefined" and never fetched,
its lightbox src was set to the inherited function,
its entry never merged from sync, and an honest
"toString" entry was dropped when a refused legacy
import was cleaned up. Its unsaved
edit state also survived delete.

After: every runtime id cache is null-prototype in
both UIs; proto ids behave like any other id.
Landed not live.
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

CACHES = ("openEditBoxes", "longMsgExpanded",
          "inlinePlayerStash", "navFocusStash",
          "markFocusStash")
CONSOLE_CACHES = CACHES + (
    "mediaCache", "galleryUrls", "voiceUrls",
    "documentsUrls", "imagesUrls", "videoUrls")

SCRIPT = r"""
const payload = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
const mode = process.argv[1];
payload.forEach(function (item) {
  if (mode === "caches") {
    const names = item.names;
    const decls = item.decls.join("\n");
    const maps = new Function(decls +
      "; return {" + names.map(function (n) {
        return n + ": " + n; }).join(",") +
      ", lightboxUrls: lightboxState.urls};")();
    Object.keys(maps).forEach(function (name) {
      const m = maps[name];
      // Absent proto ids must not read as cached.
      assert.strictEqual(m["constructor"], undefined,
        name + " constructor absent");
      assert.strictEqual(m["toString"], undefined,
        name + " toString absent");
      m["constructor"] = {v: 1};
      m["__proto__"] = {v: 2};
      m["toString"] = {v: 3};
      m["a-1"] = {v: 4};
      assert.deepStrictEqual(
        Object.keys(m).sort(),
        ["__proto__", "a-1", "constructor",
         "toString"], name + " keys");
      assert.strictEqual(m["__proto__"].v, 2, name);
      delete m["__proto__"];
      delete m["constructor"];
      assert.strictEqual(m["__proto__"], undefined,
        name + " proto deleted");
      assert.strictEqual(m["constructor"], undefined,
        name + " ctor deleted");
      assert.strictEqual(m["toString"].v, 3, name);
    });
  } else if (mode === "legacy") {
    const run = new Function(
      "var transcript = [{id: '__proto__'}," +
      " {id: 'toString'}, {id: 'a-1'}];" +
      "var chatTranscript = transcript;" +
      "function saveTranscript() {}" +
      "function saveChatState() {}" +
      "function renderAll() {}" +
      "function renderChatAll() {}" +
      item.fn + "\n" +
      "dropRefusedLegacy([{id: '__proto__'}]);" +
      "return " + item.varname +
      ".map(function (e) { return e.id; });");
    assert.deepStrictEqual(run(),
      ["toString", "a-1"]);
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


def _decls(source, names):
    out = []
    for name in names:
        match = re.search(
            r"var " + name + r"\s*=\s*[^;]+;", source)
        assert match, name
        out.append(match.group(0))
    match = re.search(
        r"var lightboxState\s*=\s*\{.*?\};", source,
        re.S)
    assert match, "lightboxState"
    out.append(match.group(0))
    return out


def _legacy_fn(source):
    start = source.index("function dropRefusedLegacy")
    depth = 0
    for i in range(source.index("{", start),
                   len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
    raise AssertionError("dropRefusedLegacy")


class ProtoMaps4Tests(unittest.TestCase):
    def _run(self, mode, payload):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(payload),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_runtime_caches_proto_ids(self):
        self._run("caches", [
            {"names": list(CACHES),
             "decls": _decls(JS, CACHES)},
            {"names": list(CONSOLE_CACHES),
             "decls": _decls(CONSOLE, CONSOLE_CACHES)}])

    def test_refused_legacy_proto_ids(self):
        self._run("legacy", [
            {"fn": _legacy_fn(JS),
             "varname": "chatTranscript"},
            {"fn": _legacy_fn(CONSOLE),
             "varname": "transcript"}])

    def test_inline_maps_null_prototype(self):
        # Maps inside functions: merge known set,
        # edit-stash byId, anchor occurrence counter
        # and the undelivered drop index.
        for source in (JS, CONSOLE):
            self.assertNotRegex(
                source, r"var known\s*=\s*\{\}")
            self.assertNotRegex(
                source, r"var byId\s*=\s*\{\}")
            self.assertNotRegex(
                source, r"var anchorSeen\s*=\s*\{\}")
            self.assertNotRegex(
                source, r"var dropIdx\s*=\s*\{\}")
            self.assertNotRegex(
                source, r"inlinePlayerStash\s*=\s*\{\}")
            self.assertNotRegex(
                source, r"urls:\s*\{\}")
            self.assertNotRegex(
                source, r"urls:\{\}")


if __name__ == "__main__":
    unittest.main()
