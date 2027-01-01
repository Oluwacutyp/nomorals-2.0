"""Devon web panel blob-cache prune in both UIs.

Before: the gallery/voice/documents/images/video panels each
kept a blob-URL cache that was only ever added to. Deleting a
message, clearing this browser, or clearing everywhere dropped
the panel rows but never revoked or dropped the cached bytes,
so deleted/cleared media stayed in page memory for the whole
session (unbounded as panels were browsed); a fetch that
resolved after its entry was deleted still cached and used
the bytes. The lightbox already pruned (audit18); panels did
not. After: a pure identical panelcache plan prunes every
panel cache against the live retained media on each rebuild,
and a late fetch for a no-longer-live id is revoked unused.
"""
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()


def _extract(source, marker):
    m = re.search(
        r"/\* " + marker + r":start.*?/\* " + marker +
        r":end \*/", source, re.S)
    assert m is not None, marker
    return m.group(0)


class UiLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = _extract(JS, "panelcache")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "panelcache")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const E = (id, seq, media, extra) => Object.assign(
  {id: id, seq: seq, role: "you", media: media}, extra || {});
const entries = [
  E("e1", 1, {id: "m1", kind: "image"}),
  E("e2", 2, null, {attachments: [
    {id: "m2", kind: "audio"}, {id: "m3", kind: "video"}]}),
  E("e3", 3, {id: "m4", kind: "image"}, {deleted: true}),
  E("e4", 4, {id: "m5", kind: "document"},
    {undelivered: true}),
  E("e5", 5, {id: "m6", kind: "image"}, {queued: true}),
  {id: "e6", seq: 6, role: "devon",
   media: {id: "m7", kind: "image"}},
  {id: "e7", seq: 7, role: "system",
   media: {id: "m8", kind: "image"}},
];
// Live = retained, non-deleted, delivered, you/devon rows.
assert.deepStrictEqual(
  panelCachePlan(["m1", "m2", "m4", "m5", "m6", "m8", "zz"],
    entries, 0),
  {keep: ["m1", "m2"],
   prune: ["m4", "m5", "m6", "m8", "zz"]});
// A this-browser clear floor prunes at/under it; newer stays.
assert.deepStrictEqual(
  panelCachePlan(["m1", "m2", "m3", "m7"], entries, 2),
  {keep: ["m7"], prune: ["m1", "m2", "m3"]});
// Clear everywhere (no entries) prunes everything; junk and
// duplicate cached ids are named once, never kept.
assert.deepStrictEqual(
  panelCachePlan(["m1", "m1", "", null, "a b"], [], 0),
  {keep: [], prune: ["m1", "", null, "a b"]});
assert.deepStrictEqual(panelCachePlan(null, entries, 0),
  {keep: [], prune: []});
// Late-fetch guard: only a still-live id may be cached/used.
assert.strictEqual(panelCacheLive("m3", entries, 0), true);
assert.strictEqual(panelCacheLive("m4", entries, 0), false);
assert.strictEqual(panelCacheLive("m1", entries, 2), false);
assert.strictEqual(panelCacheLive("zz", entries, 0), false);
assert.strictEqual(panelCacheLive("", entries, 0), false);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source, caches in (
                (JS, ["chatGalleryUrls", "chatVoiceUrls",
                      "chatDocumentsUrls", "chatImagesUrls",
                      "chatVideoUrls"]),
                (web_mod._CONSOLE_PAGE,
                 ["galleryUrls", "voiceUrls",
                  "documentsUrls", "imagesUrls",
                  "videoUrls"])):
            for cache in caches:
                self.assertIn(cache, source)
            # One prune over every panel cache, revoking.
            self.assertIn("prunePanelCaches", source)
            self.assertRegex(
                source,
                r"panelCachePlan\(Object\.keys\(")
            self.assertIn("URL.revokeObjectURL(", source)
            # Late fetches are guarded before caching/using.
            self.assertGreaterEqual(
                source.count("panelCacheLive("), 5)


if __name__ == "__main__":
    unittest.main()
