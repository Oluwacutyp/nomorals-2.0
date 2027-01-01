"""Devon web breadcrumb coherence.

Before: panels, threads, search, Settings and
selections all deep-linked and stepped with
Back/Forward, but nothing on screen said where
you were — deep in Home > Pending with a thread
and Settings open, the only address was the
hash itself, and going back up meant closing
things one by one or editing the URL.

After: a breadcrumb trail under the header (web)
and intro (console) reads the composed hash in
words — view, each open panel in stack order,
then message, thread, search and Settings (or
the Status section, browser session or pairing
account, then Settings). Every crumb but the
last links to the hash trimmed to that level,
so choosing one closes exactly the deeper
state; the last crumb is current, aria-current,
never a link to itself. A plain view shows no
trail. Labels come only from the deep-link
whitelists and cleaners — search words, message
words, ids, numbers, codes and credentials
never appear; junk earns no crumb. Identical
pure logic both UIs; no server change. Landed
not live.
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
        "breadcrumbs"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class BreadcrumbLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "breadcrumbs"),
            _extract(CONSOLE, "breadcrumbs"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {trail: breadcrumbTrail," +
    " note: breadcrumbNoteText};");
  const p = fn();
  const labels = function (h) {
    return p.trail(h).map(function (c) {
      return c.label; }).join(" > ");
  };
  const hashes = function (h) {
    return p.trail(h).map(function (c) {
      return c.hash; }).join(" | ");
  };
  const currents = function (h) {
    return p.trail(h).map(function (c) {
      return c.current ? "1" : "0"; }).join("");
  };
  return {
    plain: labels("#/chat"),
    plainHash: hashes("#/chat"),
    empty: labels(""),
    junkView: labels("#/bogus/panel/home"),
    panels: labels("#/chat/panel/home,pending"),
    panelHashes: hashes(
      "#/chat/panel/home,pending"),
    panelCurrent: currents(
      "#/chat/panel/home,pending"),
    deep: labels("#/chat/panel/home/msg/abc123" +
      "/thread/def456/search/hello%20world" +
      "/settings/token"),
    deepHashes: hashes(
      "#/chat/panel/home/msg/abc123" +
      "/thread/def456/search/hello%20world" +
      "/settings/token"),
    searchOnly: labels("#/chat/search/secretwords"),
    filtersOnly: labels(
      "#/chat/search/~role-you,media"),
    status: labels("#/status/part/tools" +
      "/settings/mode"),
    statusHashes: hashes("#/status/part/tools" +
      "/settings/mode"),
    browser: labels(
      "#/browser/session/My%20Session"),
    browserHashes: hashes(
      "#/browser/session/My%20Session" +
      "/settings/connection"),
    pair: labels(
      "#/pair/account/whatsapp~personal"),
    pairHashes: hashes(
      "#/pair/account/telegram~work" +
      "/settings/token"),
    junkPanel: labels("#/chat/panel/bogus,home"),
    dupPanel: labels("#/chat/panel/home,home"),
    junkSettings: labels("#/chat/settings/bogus"),
    credSearch: labels(
      "#/chat/search/token%3Dabc123"),
    typeNull: labels(null),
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
        self.assertEqual(web["plain"], "Chat")
        self.assertEqual(web["plainHash"], "#/chat")
        self.assertEqual(web["empty"], "Chat")
        self.assertEqual(web["junkView"], "Chat")
        self.assertEqual(
            web["panels"], "Chat > Home > Pending")
        self.assertEqual(
            web["panelHashes"],
            "#/chat | #/chat/panel/home | "
            "#/chat/panel/home,pending")
        self.assertEqual(web["panelCurrent"], "001")
        self.assertEqual(
            web["deep"],
            "Chat > Home > Message > Thread > "
            "Search > Settings: Token")
        self.assertNotIn("hello", web["deep"])
        self.assertNotIn("abc123", web["deep"])
        self.assertEqual(
            web["deepHashes"],
            "#/chat | #/chat/panel/home | "
            "#/chat/panel/home/msg/abc123 | "
            "#/chat/panel/home/msg/abc123"
            "/thread/def456 | "
            "#/chat/panel/home/msg/abc123"
            "/thread/def456/search/hello%20world | "
            "#/chat/panel/home/msg/abc123"
            "/thread/def456/search/hello%20world"
            "/settings/token")
        self.assertEqual(
            web["searchOnly"], "Chat > Search")
        self.assertNotIn(
            "secretwords", web["searchOnly"])
        self.assertEqual(
            web["filtersOnly"], "Chat > Search")
        self.assertEqual(
            web["status"],
            "Status > Tools > Settings: Mode")
        self.assertEqual(
            web["statusHashes"],
            "#/status | #/status/part/tools | "
            "#/status/part/tools/settings/mode")
        self.assertEqual(
            web["browser"], "Browser > My Session")
        self.assertEqual(
            web["browserHashes"],
            "#/browser | "
            "#/browser/session/My%20Session | "
            "#/browser/session/My%20Session"
            "/settings/connection")
        self.assertEqual(
            web["pair"], "Pairing > WhatsApp: personal")
        self.assertEqual(
            web["pairHashes"],
            "#/pair | #/pair/account/telegram~work | "
            "#/pair/account/telegram~work"
            "/settings/token")
        self.assertEqual(
            web["junkPanel"], "Chat > Home")
        self.assertEqual(
            web["dupPanel"], "Chat > Home")
        self.assertEqual(web["junkSettings"], "Chat")
        self.assertNotIn("abc123", web["credSearch"])
        self.assertEqual(web["typeNull"], "Chat")
        self.assertIn("Breadcrumbs", web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                'document.getElementById("breadcrumbs")',
                source)
            self.assertIn("breadcrumbTrail(", source)
            self.assertIn(
                'cur.setAttribute("aria-current", '
                '"page")', source)
            self.assertIn("a.href = crumb.hash", source)
            self.assertIn("cur.textContent = crumb.label",
                          source)
            self.assertIn("a.textContent = crumb.label",
                          source)
            self.assertIn("nav.hidden = trail.length < 2",
                          source)
            # Re-render after hash writes and applies.
            self.assertGreaterEqual(
                source.count("breadcrumbRender();"), 3)
            self.assertNotIn("innerHTML", _extract(
                source, "breadcrumbs"))
        self.assertIn(
            '<nav id="breadcrumbs" class="breadcrumbs" '
            'aria-label="Breadcrumb" hidden></nav>',
            INDEX)
        self.assertIn(".breadcrumbs[hidden]", CSS)
        self.assertIn(
            '<nav id="breadcrumbs" '
            'aria-label="Breadcrumb" hidden></nav>',
            CONSOLE)
        self.assertIn("#breadcrumbs[hidden]", CONSOLE)


if __name__ == "__main__":
    unittest.main()
