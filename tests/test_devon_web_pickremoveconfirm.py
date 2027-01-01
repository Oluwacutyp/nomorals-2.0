"""Devon web pasted-attachment Remove confirm.

Before: picks did not even remember where they came from, and
Remove destroyed any pick on one click. A pasted screenshot's
only copy lives in this browser (the clipboard may no longer
hold it), so one stray click beside the voice checkbox lost
it with no undo. Files chosen or dropped exist on disk and
can be attached again, so they must stay one-click.
After: picks remember their source; removing a pasted pick
asks first, naming the file, its size and the only-copy fate;
selection/drop/junk-source removes stay instant.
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
        block_app = _extract(JS, "pickremove")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "pickremove")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Pasted pick: confirm names file, size, only copy, no undo.
let text = pickRemoveConfirmText(
  { name: "pasted-file.png", source: "paste",
    file: { name: "blob", size: 204800 } });
assert.ok(text.includes("pasted-file.png"), text);
assert.ok(text.includes("200 KB"), text);
assert.ok(text.includes("only copy"), text);
assert.ok(text.includes("cannot be undone"), text);
// Name falls back to the file's own name.
text = pickRemoveConfirmText(
  { source: "paste",
    file: { name: "shot.png", size: 1024 } });
assert.ok(text.includes("shot.png"), text);
assert.ok(text.includes("1 KB"), text);
// Junk name/size degrade, never crash or invent.
text = pickRemoveConfirmText(
  { name: 42, source: "paste", file: { size: "big" } });
assert.ok(text.includes("pasted file"), text);
assert.ok(!text.includes("NaN"), text);
// On-disk sources stay one-click: no confirm text.
for (const source of ["selection", "drop", "", "junk",
                      undefined, null]) {
  assert.strictEqual(pickRemoveConfirmText(
    { name: "a.png", source,
      file: { name: "a.png", size: 10 } }), "");
}
// Junk item: nothing to confirm.
for (const item of [null, undefined, 42, "x"]) {
  assert.strictEqual(pickRemoveConfirmText(item), "");
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_source_tracked_and_remove_asks(self):
        # Vercel: addPickedFiles remembers the source and the
        # Remove handler confirms before splicing.
        j = JS.index("function addPickedFiles(files, source)")
        seg = JS[j:j + 1600]
        self.assertIn("source: source", seg)
        j = JS.index("function renderPicked()")
        seg = JS[j:j + 1600]
        self.assertIn("pickRemoveConfirmText(item)", seg)
        self.assertIn("confirm(", seg)
        self.assertLess(seg.index("confirm("),
                        seg.index("pickedFiles.splice"))
        # Console: same shape, compact style.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function addPickedFiles(files,source)")
        seg = con[k:k + 1200]
        self.assertIn("source:source", seg)
        k = con.index("function renderPicked()")
        seg = con[k:k + 1200]
        self.assertIn("pickRemoveConfirmText(item)", seg)
        self.assertIn("confirm(", seg)
        self.assertLess(seg.index("confirm("),
                        seg.index("pickedFiles.splice"))


if __name__ == "__main__":
    unittest.main()
