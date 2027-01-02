"""Devon web proto-id map guard 3 (viewer/edit/cache).

Protomaps/protomaps2 made the stats, panel, sync and
mark id maps null-prototype, and consol76 did the
live-arrival media cleaner, but plain-object id maps
remained in the lightbox, edit-box, panel-cache,
clear-confirmation and search-current pure blocks.
A synced id "constructor" (likewise "__proto__" or
"toString", all valid ids) read as already seen:
its image never entered the lightbox, its unsaved
edit box was neither kept nor dropped (the words
vanished silently), its cached panel was pruned
while the attachment was live, a stale cached
"toString" panel was never pruned, clearing never
named its unsaved edit, and the current search
match never followed it across a rebuild.

After: every id-keyed map in those blocks is
null-prototype in both UIs; proto ids behave like
any other id. Landed not live.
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
NAMES = ("clearconfirm", "searchcurrent", "lightbox",
         "inlineplayer", "editbox", "panelcache")

SCRIPT = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
const mode = process.argv[1];
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {images: lightboxImages," +
    " refresh: lightboxRefreshPlan," +
    " edit: editBoxPlan," +
    " clearCount: clearUnsavedEditCount," +
    " cachePlan: panelCachePlan," +
    " cacheLive: panelCacheLive," +
    " search: searchCurrentPlan," +
    " adopt: inlinePlayerAdoptPlan};")();
  if (mode === "lightbox") {
    const entries = [
      {id: "m-1", role: "you", attachments: [
        {id: "constructor", kind: "image",
         name: "ctor.png", caption: "ctor"},
        {id: "__proto__", kind: "image",
         name: "proto.png", caption: "proto"},
        {id: "toString", kind: "image",
         name: "ts.png", caption: "ts"},
        {id: "constructor", kind: "image",
         name: "dup.png", caption: "dup"},
        {id: "a-1", kind: "image",
         name: "a.png", caption: "a"}]}];
    assert.deepStrictEqual(
      p.images(entries).map(function (x) {
        return x.id; }),
      ["constructor", "__proto__", "toString",
       "a-1"]);
    // Current image gone: its cached copy prunes,
    // the surviving image stays cached.
    assert.deepStrictEqual(
      p.refresh("constructor", 0,
        [{id: "a-1"}], ["constructor", "a-1"]),
      {action: "move", index: 0,
       prune: ["constructor"]});
    // Current proto image present: keep its place.
    assert.deepStrictEqual(
      p.refresh("__proto__", 0,
        [{id: "a-1"}, {id: "__proto__"}],
        ["__proto__", "toString"]),
      {action: "keep", index: 1,
       prune: ["toString"]});
  } else if (mode === "edit") {
    const plan = p.edit([
      {id: "constructor", text: "unsaved ctor",
       base: "old ctor"},
      {id: "__proto__", text: "unsaved proto",
       base: "old proto"},
      {id: "constructor", text: "dup",
       base: "old ctor"},
      {id: "toString", text: "unsaved gone",
       base: "old gone"}],
      [{id: "constructor", role: "you",
        text: "old ctor"},
       {id: "__proto__", role: "you",
        text: "old proto"}]);
    assert.deepStrictEqual(
      plan.keep.map(function (x) { return x.id; }),
      ["constructor", "__proto__"]);
    assert.deepStrictEqual(
      plan.drop.map(function (x) {
        return [x.id, x.reason]; }),
      [["toString", "gone"]]);
    // Clearing names the unsaved proto edit, once,
    // unless its entry survives the clear queued.
    const box = [{id: "constructor",
      text: "unsaved", base: "old"},
      {id: "constructor", text: "dup",
       base: "old"},
      {id: "__proto__", text: "unsaved2",
       base: "old2"}];
    assert.strictEqual(p.clearCount(box, [
      {id: "constructor", role: "you"},
      {id: "__proto__", role: "you"}]), 2);
    assert.strictEqual(p.clearCount(box, [
      {id: "constructor", role: "you",
       queued: true},
      {id: "__proto__", role: "you",
       sending: true}]), 0);
  } else if (mode === "cache") {
    const entries = [
      {id: "m-1", role: "you", seq: 5,
       attachments: [
         {id: "constructor", kind: "image"},
         {id: "__proto__", kind: "image"},
         {id: "a-1", kind: "image"}]}];
    assert.strictEqual(
      p.cacheLive("constructor", entries, 0),
      true);
    assert.strictEqual(
      p.cacheLive("__proto__", entries, 0), true);
    assert.strictEqual(
      p.cacheLive("toString", entries, 0), false);
    assert.deepStrictEqual(
      p.cachePlan(
        ["constructor", "__proto__", "toString",
         "constructor"], entries, 0),
      {keep: ["constructor", "__proto__"],
       prune: ["toString"]});
  } else if (mode === "search") {
    function m(ids) {
      return ids.map(function (id) {
        return {id: id}; });
    }
    assert.strictEqual(p.search(
      m(["m-1", "constructor", "m-3"]), 1,
      m(["m-3", "m-1", "constructor"])), 2);
    assert.strictEqual(p.search(
      m(["gone", "__proto__"]), 0,
      m(["m-1", "__proto__"])), 1);
    assert.strictEqual(p.search(
      m(["m-1", "toString"]), 1,
      m(["toString", "m-1"])), 0);
    // Prefixed player keys already worked; the
    // guard must not regress duplicate collapse.
    assert.deepStrictEqual(p.adopt(
      ["audio:constructor", "audio:constructor",
       "audio:toString"],
      [{id: "m-1", attachments: [
        {id: "constructor", kind: "audio"}]}]),
      {keep: ["audio:constructor"],
       drop: ["audio:toString"]});
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ProtoMaps3Tests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_lightbox_proto_ids(self):
        self._run("lightbox")

    def test_edit_and_clear_proto_ids(self):
        self._run("edit")

    def test_panel_cache_proto_ids(self):
        self._run("cache")

    def test_search_current_proto_ids(self):
        self._run("search")


if __name__ == "__main__":
    unittest.main()
