"""Devon web recent-places coherence.

Before: panels, messages, threads, Settings and
selections deep-linked, breadcrumbs said where
you were and Back stepped where you had been,
but nothing listed the places visited lately to
jump straight back to one — returning meant
stepping Back through every intermediate state
or reopening panels by hand. The only recents
in either UI were emoji.

After: a Recent bar under the breadcrumbs lists
recently visited places in this browser, most
recent first, capped at eight, duplicates moved
to the front; the current place is marked
aria-current, the rest link straight there, and
Clear forgets the others. A stored place is the
canonical composed hash rebuilt from the
breadcrumb trail, never the raw address, with
the Search crumb left out — search words are
never persisted and the label never claims a
search the link does not restore; Settings over
a search survives by rebuilding on the
pre-search base. Stored entries are revalidated
against that rebuild, so forged, junk or
search-carrying entries are dropped, never
echoed. Identical pure logic both UIs; no
server change. Landed not live.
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
        "breadcrumbs", "recents"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class RecentsLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "recents"),
            _extract(CONSOLE, "recents"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {entry: recentEntry," +
    " clean: cleanRecents, next: nextRecents," +
    " note: recentsNoteText, cap: RECENTS_CAP};");
  const p = fn();
  const show = function (list) {
    return list.map(function (e) {
      return e.label + " @ " + e.hash;
    }).join(" | ");
  };
  let list = [];
  list = p.next(list, "#/chat");
  list = p.next(list, "#/chat/panel/home,pending");
  list = p.next(list, "#/status/part/tools");
  list = p.next(list, "#/chat/panel/home,pending");
  let many = [];
  ["#/chat", "#/status", "#/browser", "#/pair",
   "#/chat/panel/home", "#/chat/panel/saved",
   "#/chat/panel/stats", "#/status/part/health",
   "#/status/part/tools", "#/pair/account/" +
   "whatsapp~personal"].forEach(function (h) {
    many = p.next(many, h);
  });
  return {
    plain: p.entry("#/chat"),
    empty: p.entry(""),
    junk: p.entry("#/bogus/panel/home"),
    panels: p.entry("#/chat/panel/home,pending"),
    deep: p.entry("#/chat/panel/home/msg/abc123" +
      "/thread/def456/search/hello%20world" +
      "/settings/token"),
    searchOnly: p.entry("#/chat/search/secretwords"),
    filtersOnly: p.entry(
      "#/chat/search/~role-you,media"),
    status: p.entry("#/status/part/tools" +
      "/settings/mode"),
    browser: p.entry(
      "#/browser/session/My%20Session"),
    sessionSearch: p.entry(
      "#/browser/session/Search"),
    pair: p.entry("#/pair/account/whatsapp~personal"),
    junkPanel: p.entry("#/chat/panel/bogus,home"),
    credSearch: p.entry(
      "#/chat/search/token%3Dabc123"),
    typeNull: p.entry(null),
    visited: show(list),
    manyCount: many.length,
    manyFirst: many[0].label,
    manyLast: many[many.length - 1].label,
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
        self.assertEqual(web["plain"], {
            "label": "Chat", "hash": "#/chat"})
        self.assertEqual(web["empty"], web["plain"])
        self.assertEqual(web["junk"], web["plain"])
        self.assertEqual(web["panels"], {
            "label": "Chat › Home › Pending",
            "hash": "#/chat/panel/home,pending"})
        # Search words never stored; Settings over
        # the search kept on the pre-search base.
        self.assertEqual(web["deep"], {
            "label": "Chat › Home › Message › Thread"
                     " › Settings: Token",
            "hash": "#/chat/panel/home/msg/abc123"
                    "/thread/def456/settings/token"})
        self.assertNotIn("hello", json.dumps(web))
        self.assertEqual(web["searchOnly"],
                         web["plain"])
        self.assertEqual(web["filtersOnly"],
                         web["plain"])
        self.assertNotIn("secretwords",
                         json.dumps(web))
        self.assertEqual(web["status"], {
            "label": "Status › Tools › Settings: Mode",
            "hash": "#/status/part/tools/settings/mode"})
        self.assertEqual(web["browser"], {
            "label": "Browser › My Session",
            "hash": "#/browser/session/My%20Session"})
        # A session actually named Search is a
        # place, not a search crumb.
        self.assertEqual(web["sessionSearch"], {
            "label": "Browser › Search",
            "hash": "#/browser/session/Search"})
        self.assertEqual(web["pair"], {
            "label": "Pairing › WhatsApp: personal",
            "hash": "#/pair/account/whatsapp~personal"})
        self.assertEqual(web["junkPanel"], {
            "label": "Chat › Home",
            "hash": "#/chat/panel/home"})
        self.assertEqual(web["credSearch"],
                         web["plain"])
        self.assertEqual(web["typeNull"], web["plain"])
        # Most recent first; revisiting moves the
        # place to the front without duplicating.
        self.assertEqual(
            web["visited"],
            "Chat › Home › Pending @ "
            "#/chat/panel/home,pending | "
            "Status › Tools @ #/status/part/tools | "
            "Chat @ #/chat")
        self.assertEqual(web["cap"], 8)
        self.assertEqual(web["manyCount"], 8)
        self.assertEqual(
            web["manyFirst"],
            "Pairing › WhatsApp: personal")
        self.assertEqual(web["manyLast"], "Browser")
        # Forged, search-carrying, junk and
        # duplicate stored entries dropped.
        self.assertEqual(
            web["cleaned"],
            "Chat › Home @ #/chat/panel/home | "
            "Chat @ #/chat")
        self.assertEqual(web["cleanedBad"], [])
        self.assertIn("Recent places", web["note"])
        self.assertIn("never stored", web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                'document.getElementById("recents")',
                source)
            self.assertIn("nextRecents(", source)
            self.assertIn(
                '"devon.web.recents.v1"', source)
            self.assertIn(
                'cur.setAttribute("aria-current", '
                '"page")', source)
            self.assertIn("a.href = entry.hash", source)
            self.assertIn(
                "cur.textContent = entry.label", source)
            self.assertIn(
                "a.textContent = entry.label", source)
            self.assertIn(
                "nav.hidden = list.length < 2", source)
            self.assertIn("recentsClear", source)
            self.assertIn(
                "recentsQueue({hash: entry.hash, "
                "clear: true})", source)
            self.assertIn("recentsNoteSync(", source)
            # Recorded wherever breadcrumbs render:
            # every hash write and route/panel apply.
            self.assertGreaterEqual(
                source.count("recentsRender();"), 2)
            self.assertNotIn("innerHTML", _extract(
                source, "recents"))
        self.assertIn(
            '<nav id="recents" class="recents" '
            'aria-label="Recent places" hidden></nav>',
            INDEX)
        self.assertIn(".recents[hidden]", CSS)
        self.assertIn(
            '<nav id="recents" '
            'aria-label="Recent places" hidden></nav>',
            CONSOLE)
        self.assertIn("#recents[hidden]", CONSOLE)


if __name__ == "__main__":
    unittest.main()
