"""Devon web transcript search date filter in both UIs.

Before: search filters covered role/media/saved/pinned
but not when — finding today's or last week's messages
meant scrolling. After: When (Any time / Today /
Yesterday / Last 7 days / Custom range from-to) in both
UIs composes AND with the text query and every other
filter; dates are calendar days in the chat timezone
the server reports, else this browser's timezone, and
the status line says which; entries with no recorded
time or no sequence number never match a date filter
and the status line names that; Clear search resets
the date controls too. Pure client logic; no server
change, no new route.
"""
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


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
// Fixed "now": 2027-01-08T12:00:00Z. Chat tz UTC unless
// stated, so calendar days are exact.
const NOW = Date.UTC(2027, 0, 8, 12) / 1000;
const ts = (d, h) => Date.UTC(2027, 0, d, h || 12) / 1000;
const E = [
  {id:"today", seq:5, role:"you", text:"hello",
   ts:ts(8, 1)},
  {id:"yday", seq:4, role:"devon", text:"hello",
   ts:ts(7, 23)},
  {id:"week", seq:3, role:"devon", text:"hello",
   ts:ts(2, 0)},
  {id:"old", seq:2, role:"you", text:"hello",
   ts:ts(1, 23)},
  {id:"notime", seq:6, role:"you", text:"hello"},
  {id:"noseq", role:"you", text:"hello", ts:ts(8, 2)},
  {id:"badts", seq:7, role:"you", text:"hello",
   ts:"soon"},
];
const ids = ms => ms.map(m => m.id);
const find = (q, f, tz) => ids(findFilteredMatches(
  E, q, f, [], [], NOW, tz || "UTC"));
// Presets, filter-only browsing.
assert.deepStrictEqual(find("", {date:"today"}),
  ["today"]);
assert.deepStrictEqual(find("", {date:"yesterday"}),
  ["yday"]);
assert.deepStrictEqual(find("", {date:"week"}),
  ["today", "yday", "week"]);
assert.deepStrictEqual(find("", {date:"all"}), []);
// Custom ranges: both ends, open ends, swapped ends.
assert.deepStrictEqual(find("", {date:"custom",
  from:"2027-01-02", to:"2027-01-07"}),
  ["yday", "week"]);
assert.deepStrictEqual(find("", {date:"custom",
  from:"2027-01-07"}), ["today", "yday"]);
assert.deepStrictEqual(find("", {date:"custom",
  to:"2027-01-02"}), ["week", "old"]);
assert.deepStrictEqual(find("", {date:"custom",
  from:"2027-01-07", to:"2027-01-02"}),
  ["yday", "week"]);
// Custom with no valid day is no filter, never a trap.
assert.strictEqual(searchFiltersActive(
  {date:"custom"}), false);
assert.strictEqual(searchFiltersActive(
  {date:"custom", from:"2027-02-30"}), false);
assert.strictEqual(cleanSearchDay("2027-02-30"), "");
assert.strictEqual(cleanSearchDay("2027-1-8"), "");
assert.strictEqual(cleanSearchDay(20270108), "");
// No recorded time / no sequence / junk ts never match
// a date filter, but still match plain text search.
assert.deepStrictEqual(find("hello", {}),
  ["today", "yday", "week", "old", "notime", "noseq",
   "badts"]);
assert.strictEqual(entryMatchesSearchDate(
  E[4], {date:"today"}, NOW, "UTC"), false);
assert.strictEqual(entryMatchesSearchDate(
  E[5], {date:"today"}, NOW, "UTC"), false);
// Composition is AND with query + other filters.
assert.deepStrictEqual(find("hello",
  {date:"week", role:"devon"}), ["yday", "week"]);
assert.deepStrictEqual(find("hello",
  {date:"today", role:"devon"}), []);
// Chat timezone decides the calendar day: 2027-01-08
// 01:00Z is still 2027-01-07 in America/Denver, and
// "now" 12:00Z is 2027-01-08 there.
assert.deepStrictEqual(
  find("", {date:"today"}, "America/Denver"), []);
assert.deepStrictEqual(
  find("", {date:"yesterday"}, "America/Denver"),
  ["today", "yday"]);
// Junk timezone falls back, never throws.
assert.ok(Array.isArray(find("", {date:"today"},
  "Not/AZone")));
// Labels + honest status naming zone and exclusions.
assert.strictEqual(searchFilterLabel({date:"week"}),
  "last 7 days");
assert.strictEqual(searchFilterLabel({date:"custom",
  from:"2027-01-02", to:"2027-01-07"}),
  "2027-01-02 to 2027-01-07");
let s = searchFilterStatusText(
  "", {date:"today"}, 1, 7, "UTC");
assert.ok(s.startsWith(
  "1 matching message(s) for today."));
assert.ok(s.includes("chat timezone (UTC)"));
assert.ok(s.includes("no recorded time"));
assert.ok(s.includes("no sequence number"));
s = searchFilterStatusText(
  "hello", {date:"yesterday"}, 0, 7, "");
assert.ok(s.startsWith(
  'No matches for "hello" (yesterday).'));
assert.ok(s.includes("this browser's timezone"));
console.log("searchdates node ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=60)
        self.assertEqual(out.returncode, 0,
                         out.stdout + out.stderr)
        self.assertIn("searchdates node ok", out.stdout)

    def test_controls_wired_both_uis_no_new_route(self):
        for needle in ('id="chat-search-date"',
                       'id="chat-search-from"',
                       'id="chat-search-to"',
                       "Last 7 days", "Custom range"):
            self.assertIn(needle, HTML)
        for needle in ('$("chat-search-date")',
                       '"chat-search-from"',
                       "Date.now() / 1000, chatTimezone"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="searchdate"', 'id="searchfrom"',
                       'id="searchto"', "Last 7 days",
                       "Custom range",
                       'getElementById("searchdate")',
                       "Date.now()/1000,tzName"):
            self.assertIn(needle, page)
        self.assertNotIn("/console/search", JS)
        self.assertNotIn("/console/search", page)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        scripts = re.findall(
            r"<script[^>]*>(.*?)</script>",
            web_mod._CONSOLE_PAGE, re.S)
        self.assertTrue(scripts)
        for body in scripts:
            out = subprocess.run(
                ["node", "-e",
                 "new Function(require('fs')"
                 ".readFileSync(0, 'utf8'))"],
                input=body, capture_output=True, text=True,
                timeout=60)
            self.assertEqual(out.returncode, 0,
                             out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
