"""Devon web favourite-places coherence.

Before: recents listed places visited lately,
but they evict past eight and Clear forgets
them, so a place returned to daily could not
be kept; the only favourite in either UI was
an emoji keyword.

After: a Favourites bar under the Recent bar
pins the current place until unpinned, most
recently pinned first, capped at twelve with
a full list refusing new pins in words rather
than silently evicting one; the current
favourite is marked aria-current, the rest
link straight there, and each can be unpinned
in place. A favourite is the same canonical
place recents store — rebuilt from the
breadcrumb trail, never the raw address, with
search words never persisted. Stored entries
are revalidated against that rebuild, so
forged, junk or search-carrying entries are
dropped, never echoed. Identical pure logic
both UIs; no server change. Landed not live.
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
INDEX = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE

DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents", "favourites"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class FavouritesLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "favourites"),
            _extract(CONSOLE, "favourites"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanFavourites," +
    " is: isFavourite, toggle: toggleFavourite," +
    " note: favouritesNoteText," +
    " cap: FAVOURITES_CAP};");
  const p = fn();
  const show = function (list) {
    return list.map(function (e) {
      return e.label + " @ " + e.hash;
    }).join(" | ");
  };
  let r = p.toggle([], "#/chat/panel/home,pending");
  const pinned1 = r.pinned;
  r = p.toggle(r.list, "#/status/part/tools");
  const order = show(r.list);
  const isHome = p.is(r.list,
    "#/chat/panel/home,pending");
  const isChat = p.is(r.list, "#/chat");
  r = p.toggle(r.list, "#/chat/panel/home,pending");
  const unpinned = r.pinned;
  const afterDrop = show(r.list);
  // Search words never pinned; Settings over a
  // search kept on the pre-search base.
  const deep = p.toggle([], "#/chat/panel/home" +
    "/msg/abc123/thread/def456" +
    "/search/hello%20world/settings/token");
  const searchOnly = p.toggle([],
    "#/chat/search/secretwords");
  // Full list refuses, evicting nothing.
  let many = [];
  ["#/chat", "#/status", "#/browser", "#/pair",
   "#/chat/panel/home", "#/chat/panel/saved",
   "#/chat/panel/stats", "#/chat/panel/links",
   "#/status/part/health", "#/status/part/tools",
   "#/status/part/pages",
   "#/pair/account/whatsapp~personal"
  ].forEach(function (h) {
    many = p.toggle(many, h).list;
  });
  const overflow = p.toggle(many,
    "#/browser/session/My%20Session");
  const stillUnpin = p.toggle(many, "#/chat");
  return {
    pinned1: pinned1, order: order,
    isHome: isHome, isChat: isChat,
    unpinned: unpinned, afterDrop: afterDrop,
    deep: show(deep.list),
    searchOnly: show(searchOnly.list),
    manyCount: many.length,
    overflowPinned: overflow.pinned,
    overflowFull: overflow.full,
    overflowCount: overflow.list.length,
    overflowKept: show(overflow.list) ===
      show(many),
    stillUnpinCount: stillUnpin.list.length,
    cleaned: show(p.clean([
      {label: "Chat › Home",
       hash: "#/chat/panel/home"},
      {label: "Forged label",
       hash: "#/chat/panel/home"},
      {label: "Chat › Search",
       hash: "#/chat/search/secretwords"},
      {label: "Chat", hash: "#/bogus"},
      {label: "Chat", hash: "#/chat"},
      {label: "Chat", hash: "#/chat"},
      {label: 7, hash: "#/status"},
      "junk", null])),
    cleanedBad: p.clean("nope"),
    cap: p.cap,
    note: p.note()
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertTrue(web["pinned1"])
        # Most recently pinned first.
        self.assertEqual(
            web["order"],
            "Status › Tools @ #/status/part/tools | "
            "Chat › Home › Pending @ "
            "#/chat/panel/home,pending")
        self.assertTrue(web["isHome"])
        self.assertFalse(web["isChat"])
        self.assertFalse(web["unpinned"])
        self.assertEqual(
            web["afterDrop"],
            "Status › Tools @ #/status/part/tools")
        self.assertEqual(
            web["deep"],
            "Chat › Home › Message › Thread"
            " › Settings: Token @ "
            "#/chat/panel/home/msg/abc123"
            "/thread/def456/settings/token")
        self.assertNotIn("hello", json.dumps(web))
        self.assertEqual(web["searchOnly"],
                         "Chat @ #/chat")
        self.assertNotIn("secretwords",
                         json.dumps(web))
        self.assertEqual(web["cap"], 12)
        self.assertEqual(web["manyCount"], 12)
        self.assertFalse(web["overflowPinned"])
        self.assertTrue(web["overflowFull"])
        self.assertEqual(web["overflowCount"], 12)
        self.assertTrue(web["overflowKept"])
        self.assertEqual(web["stillUnpinCount"], 11)
        self.assertEqual(
            web["cleaned"],
            "Chat › Home @ #/chat/panel/home | "
            "Chat @ #/chat")
        self.assertEqual(web["cleanedBad"], [])
        self.assertIn("Pinned places", web["note"])
        self.assertIn("never stored", web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                'document.getElementById("favourites")',
                source)
            self.assertIn("toggleFavourite(", source)
            self.assertIn(
                '"devon.web.favourites.v1"', source)
            self.assertIn(
                'cur.setAttribute("aria-current", '
                '"page")', source)
            self.assertIn("a.href = entry.hash", source)
            self.assertIn(
                "cur.textContent = entry.label", source)
            self.assertIn(
                "a.textContent = entry.label", source)
            self.assertIn('"Pin this place"', source)
            self.assertIn('"Unpin this place"', source)
            self.assertIn('"Unpin " + entry.label',
                          source)
            self.assertIn("toggle.disabled = full",
                          source)
            # Re-rendered wherever recents render:
            # every hash write and route/panel apply.
            self.assertGreaterEqual(
                source.count("favouritesRender();"), 2)
            self.assertNotIn("innerHTML", _extract(
                source, "favourites"))
        self.assertIn(
            '<nav id="favourites" class="favourites" '
            'aria-label="Favourite places"></nav>',
            INDEX)
        self.assertIn(".favourite-current", CSS)
        self.assertIn(
            '<nav id="favourites" '
            'aria-label="Favourite places"></nav>',
            CONSOLE)
        self.assertIn(".favourite-current", CONSOLE)


if __name__ == "__main__":
    unittest.main()
