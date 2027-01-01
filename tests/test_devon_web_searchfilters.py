"""Devon web transcript search filters in both UIs.

Before: transcript search was text-only — finding Devon's
media, your saved messages, or pinned entries meant
scrolling. After: role (everyone / mine / Devon's),
with-media, saved-only and pinned-only filters compose
with the text query in both UIs; filters alone browse
the retained window; counts name the active filters and
stay honest about the retained window; Clear search
resets query and filters. Pure client logic over entries
and visible saved/pin ids already in the browser; no
server change, no new route.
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
        block_app = _extract(JS, "search-filters")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "search-filters")
        self.assertEqual(block_app, block_con)
        script = _extract(JS, "transcript-search") + \
            block_app + r"""
const assert = require("assert");
const E = [
  {id:"a", role:"you", text:"hello cat"},
  {id:"b", role:"devon", text:"hello dog"},
  {id:"c", role:"user", text:"photo time",
   attachments:[{name:"cat.png", caption:"a cat"}]},
  {id:"d", role:"devon", text:"",
   media:{name:"song.mp3"}},
  {id:"e", role:"devon", text:"hello again"},
  {role:"you", text:"hello no id"},
];
const saved = [{id:"b"}, {id:"d"}];
const pinned = ["c", "e"];
const ids = ms => ms.map(m => m.id);
// No query, no filters: no search.
assert.deepStrictEqual(
  findFilteredMatches(E, "", {}, saved, pinned), []);
assert.deepStrictEqual(
  findFilteredMatches(E, "  ", null, saved, pinned), []);
// Text only still works, incl. caption/name fields.
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "hello", {}, saved, pinned)), ["a", "b", "e", null]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "cat", {}, saved, pinned)), ["a", "c"]);
// Role filters; "user" normalizes to mine.
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "hello", {role:"you"}, saved, pinned)), ["a", null]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "hello", {role:"devon"}, saved, pinned)),
  ["b", "e"]);
// Filter-only browsing.
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "", {media:true}, saved, pinned)), ["c", "d"]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "", {saved:true}, saved, pinned)), ["b", "d"]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "", {pinned:true}, saved, pinned)), ["c", "e"]);
assert.strictEqual(findFilteredMatches(
  E, "", {media:true}, saved, pinned)[0].field,
  "filter");
// Composition is AND across query + every filter.
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "hello", {role:"devon", saved:true},
  saved, pinned)), ["b"]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "", {role:"devon", media:true, saved:true},
  saved, pinned)), ["d"]);
assert.deepStrictEqual(ids(findFilteredMatches(
  E, "hello", {pinned:true}, saved, pinned)), ["e"]);
// Id-less entries can never be saved/pinned.
assert.strictEqual(entryMatchesSearchFilters(
  E[5], {saved:true}, saved, pinned), false);
// Junk shapes read as no filter, never throw.
assert.deepStrictEqual(cleanSearchFilters("junk"),
  {role:"all", media:false, saved:false, pinned:false,
   date:"all", from:"", to:""});
assert.deepStrictEqual(
  cleanSearchFilters({role:"admin", media:"yes"}),
  {role:"all", media:false, saved:false, pinned:false,
   date:"all", from:"", to:""});
assert.strictEqual(searchFiltersActive({}), false);
assert.strictEqual(
  searchFiltersActive({role:"you"}), true);
assert.strictEqual(searchFilterLabel(
  {role:"devon", media:true, saved:true}),
  "from Devon, with media, saved only");
assert.strictEqual(searchFilterLabel({}), "");
// Honest status naming filters + retained window.
let s = searchFilterStatusText(
  "", {saved:true}, 2, 6);
assert.ok(s.startsWith(
  "2 matching message(s) for saved only."));
assert.ok(s.includes("retained transcript window"));
s = searchFilterStatusText(
  "hello", {role:"you"}, 0, 6);
assert.ok(s.startsWith(
  "No matches for \"hello\" (from you)."));
assert.strictEqual(
  searchFilterStatusText("hello", {}, 3, 6),
  searchStatusText("hello", 3, 6));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("findFilteredMatches(", source)
            self.assertIn("currentSearchFilters(", source)
            self.assertIn("searchFilterStatusText(", source)
            self.assertIn("visibleSaved(", source)
            self.assertIn("visiblePins(", source)
            # No new server route: filters are client-only.
            self.assertNotIn("/console/search", source)
        index = (ROOT / "web/vercel/index.html").read_text()
        for label in ("With media", "Saved only",
                      "Pinned only"):
            self.assertIn(label, index)
            self.assertIn(label, web_mod._CONSOLE_PAGE)
        for element_id in ("chat-search-role",
                           "chat-search-media",
                           "chat-search-saved",
                           "chat-search-pinned"):
            self.assertIn(f'id="{element_id}"', index)
            self.assertIn(element_id, JS)
        for element_id in ("searchrole", "searchmedia",
                           "searchsaved", "searchpinned"):
            self.assertIn(f'id="{element_id}"',
                          web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
